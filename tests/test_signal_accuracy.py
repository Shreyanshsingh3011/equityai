import hashlib
import json
from math import exp
from datetime import date, datetime, timedelta
from importlib import import_module
from pathlib import Path
import sys
from uuid import uuid4

import pytest
from alpha.data import DATASET_VERSION
from alpha.signal_calibration import SettledCall, walk_forward
from alpha.signal_outcomes import action_accuracy
from alpha.signal_confirmation import confirmation, confirmation_summary
from alpha.signal_parameter_model import ParameterCall, context_qualifies, select_model, walk_forward_parameters
from alpha.signal_parameters import SNAPSHOT_VERSION, market_inputs, parameter_snapshot, stock_inputs
from alpha.signal_two_stage import TwoStageCase, calibrate_movement, decide, evaluate_two_stage
from alpha.stock_chat import ChatRequest, explain, verified_receipt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
validation = import_module("scripts.validate_signal_accuracy")
daily = import_module("scripts.daily_signal_report")
capture = import_module("scripts.capture_signal_receipts")
adjusted = import_module("scripts.build_adjusted_closes")
replay = import_module("scripts.replay_market_accuracy")


def test_replay_forecast_inputs_exclude_future_closes_and_keep_the_next_close_entry():
    sessions = [date(2024, 1, 1) + timedelta(days=index) for index in range(310)]
    bars = {
        day: {"date": day.isoformat(), "close": 100 + index / 10, "raw_close": 100 + index / 10}
        for index, day in enumerate(sessions)
    }
    signal_day = sessions[260]
    _, earlier, details, _, _ = replay.resolve_period({"TCS": bars}, "example", signal_day, signal_day, "swing", sessions)
    later = {day: bar | {"close": bar["close"] * (2 if day > sessions[261] else 1)} for day, bar in bars.items()}
    _, repeated, _, _, _ = replay.resolve_period({"TCS": later}, "example", signal_day, signal_day, "swing", sessions)
    first = earlier[0]
    assert first.inputs == repeated[0].inputs
    assert first.patterns == repeated[0].patterns
    assert first.stock_return != repeated[0].stock_return
    assert details[id(first)]["entry_on"] == sessions[261]
    assert first.settled_on == sessions[281]


def sign(payload):
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return {**payload, "evidence_hash": digest}


def test_prospective_capture_preserves_first_real_receipts_and_skips_stale_sources(tmp_path, monkeypatch):
    now = datetime(2026, 12, 3, 17, tzinfo=capture.EXCHANGE_TIME)
    today = now.date().isoformat()
    cohort = ["TCS"]
    monkeypatch.setattr(capture.market, "state", lambda: {"mode": "demo", "status": "simulated"})
    assert capture.capture(tmp_path, cohort, now)["status"] == "real_market_source_inactive"

    source = {"mode": "upstox_internal", "status": "end_of_day", "version": "provider:v1"}
    stocks = {
        "TCS": {"sector": "IT", "price_as_of": today, "data_status": "end_of_day"},
        "INFY": {"sector": "IT", "price_as_of": "2026-12-02", "data_status": "end_of_day"},
    }
    monkeypatch.setattr(capture.market, "state", lambda: source)
    monkeypatch.setattr(capture, "universe", lambda cutoff, version: stocks)
    assert capture.capture(tmp_path, cohort, now)["status"] == "closing_prices_not_ready"
    assert list(tmp_path.iterdir()) == []
    stocks["INFY"]["price_as_of"] = today
    assert capture.capture(tmp_path, cohort, now.replace(hour=15))["status"] == "before_capture_window"

    def forecast(request, version, cutoff):
        assert version == "provider:v1" and cutoff == today
        return sign({
            "symbol": request.symbol,
            "generated_at": now.isoformat(),
            "as_of": cutoff,
            "data_status": "end_of_day",
            "illustrative": False,
            "source_snapshot_id": "snapshot",
            "policy_version": validation.POLICY,
            "view": "bullish",
            "score": {"model_version": validation.MODEL_VERSION, "coverage": 1},
            "parameters": {
                "horizon": request.horizon,
                "bullish_above": 65,
                "bearish_below": 35,
                "minimum_coverage": 0.7,
            },
        })

    monkeypatch.setattr(capture, "explain", forecast)
    assert capture.capture(tmp_path, cohort, now)["receipts"] == 2
    path = tmp_path / f"shadow-{today}.json"
    original = path.read_bytes()
    with pytest.raises(FileExistsError):
        capture.publish(path, {"replacement": True})
    assert capture.capture(tmp_path, cohort, now)["status"] == "already_captured"
    assert path.read_bytes() == original
    with pytest.raises(ValueError, match="different capture cohort"):
        capture.capture(tmp_path, ["INFY"], now)
    signals, _ = validation.read_signals([path], "swing", validation.MODEL_VERSION, now.date(), now.date())
    assert len(signals) == 1 and signals[0].generated_at == now


def test_daily_audit_uses_separate_benchmark_and_rejects_conflicting_closes(tmp_path):
    headers = "symbol,date,adjusted_close\n"
    (tmp_path / daily.BENCHMARK_EXPORT).write_text(
        headers + "NIFTY500TRI,2026-12-02,100\nNIFTY500TRI,2026-12-04,101\n", encoding="utf-8"
    )
    as_of = date(2026, 12, 3)
    report = daily.daily_report(tmp_path, as_of, daily.DEFAULT_BENCHMARK, 20)
    assert report["status"] == "missing_market_inputs"
    assert report["benchmark_file"] == {"sessions": 1, "latest_session": "2026-12-02"}
    (tmp_path / "receipts").mkdir()
    (tmp_path / "receipts/calls.json").write_text("[]", encoding="utf-8")
    (tmp_path / "adjusted-closes.csv").write_text(
        headers + "NIFTY500TRI,2026-12-02,103\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="closes disagree"):
        daily.daily_report(tmp_path, as_of, daily.DEFAULT_BENCHMARK, 20)


@pytest.fixture
def adjusted_inputs(tmp_path):
    paths = {key: tmp_path / f"{key}.csv" for key in ("closes", "actions", "review", "calendar", "output")}
    paths["closes"].write_text(
        "symbol,date,unadjusted_close\n"
        "TCS,2025-10-01,100\nTCS,2025-10-03,98\nTCS,2025-10-06,49\n"
        "TCS,2025-10-07,32\nTCS,2025-10-08,33\n",
        encoding="utf-8",
    )
    paths["actions"].write_text(
        "symbol,ex_date,kind,share_factor,cash_per_prior_share\n"
        "TCS,2025-10-03,dividend,1,2\nTCS,2025-10-06,split,2,0\n"
        "TCS,2025-10-07,share_change_and_dividend,3/2,1\n",
        encoding="utf-8",
    )
    paths["review"].write_text(
        "symbol,reviewed_from,reviewed_through,price_source,action_source\n"
        "TCS,2025-10-01,2025-10-08,example-price-export,example-exchange-actions\n",
        encoding="utf-8",
    )
    paths["calendar"].write_text(
        "symbol,date,adjusted_close\n"
        "NIFTY500TRI,2025-10-01,100\nNIFTY500TRI,2025-10-03,100\n"
        "NIFTY500TRI,2025-10-06,100\nNIFTY500TRI,2025-10-07,100\nNIFTY500TRI,2025-10-08,100\n",
        encoding="utf-8",
    )
    return paths


def test_adjusted_prices_chain_split_bonus_and_dividend_returns(adjusted_inputs):
    report = adjusted.build(**adjusted_inputs)
    assert report["corporate_actions"] == 3
    assert len(report["input_sha256"]["actions"]) == 64
    output = adjusted_inputs["output"]
    original = output.read_bytes()
    prices = validation.read_prices(output)["TCS"]
    assert list(prices.values()) == [100, 100, 100, 100, 103.125]
    with pytest.raises(FileExistsError):
        adjusted.build(**adjusted_inputs)
    assert output.read_bytes() == original


def test_daily_run_builds_reviewed_prices_privately(adjusted_inputs):
    directory = adjusted_inputs["output"].parent
    for key, destination in daily.RAW_PRICE_INPUTS.items():
        (directory / destination).write_bytes(adjusted_inputs[key].read_bytes())
    now = datetime(2025, 10, 8, 17, tzinfo=daily.EXCHANGE_TIME)
    status = daily.run_daily(directory, now.date(), daily.DEFAULT_BENCHMARK, 20, now)
    assert status["required"] == ["receipts/*.json"]
    assert status["preparation"]["prices"]["corporate_actions"] == 3
    assert status["preparation"]["prices"]["status"] == "built"
    assert not list(directory.glob("daily-prices-*"))
    assert not (directory / "adjusted-closes.csv").exists()
    later_days = [now.date() + timedelta(days=i) for i in range(1, 22)]
    for name, values in (
        ("raw-closes.csv", [f"TCS,{day},{34 + i}\n" for i, day in enumerate(later_days)]),
        (daily.BENCHMARK_EXPORT, [f"NIFTY500TRI,{day},100\n" for day in later_days]),
    ):
        with (directory / name).open("a", encoding="utf-8") as stream:
            stream.writelines(values)
    review = directory / "price-review.csv"
    review.write_text(
        review.read_text(encoding="utf-8").replace("2025-10-08", later_days[-1].isoformat()),
        encoding="utf-8",
    )
    receipts = directory / "receipts"
    receipts.mkdir()
    accepted = sign({
        "symbol": "TCS",
        "generated_at": "2025-10-01T17:00:00+05:30",
        "as_of": "2025-10-01",
        "data_status": "end_of_day",
        "illustrative": False,
        "view": "bullish",
        "score": {"model_version": validation.MODEL_VERSION, "coverage": 1.0},
        "policy_version": validation.POLICY,
        "parameters": {
            "horizon": "swing",
            "bullish_above": 65,
            "bearish_below": 35,
            "minimum_coverage": 0.7,
        },
    })
    (receipts / "archive.json").write_text(json.dumps(accepted), encoding="utf-8")
    result = daily.run_daily(directory, later_days[-1], daily.DEFAULT_BENCHMARK, 20, now)
    assert result["status"] == "evaluated"
    swing = result["cohorts"]["recent_market"]["horizons"]["swing"]
    assert swing["buy_sell_hold"]["stock_return"]["by_action"]["buy"]["correct"] == 1
    assert not list(directory.glob("daily-prices-*"))


def test_opt_in_capture_uses_current_date_and_frozen_cohort(tmp_path, monkeypatch):
    now = datetime(2026, 12, 3, 18, 30, tzinfo=daily.EXCHANGE_TIME)
    calls = []

    def record(directory, symbols, observed_at):
        calls.append((directory, symbols, observed_at))
        return {"status": "captured", "receipts": 4}

    monkeypatch.setattr(daily, "capture", record)
    assert daily.capture_status(tmp_path, now.date(), now)["status"] == "no_capture_cohort"
    (tmp_path / daily.CAPTURE_COHORT).write_text(
        json.dumps({"symbols": ["tcs", " INFY ", "TCS"]}), encoding="utf-8"
    )
    prior = now.date() - timedelta(days=1)
    assert daily.capture_status(tmp_path, prior, now)["status"] == "report_only_for_other_date"
    assert not calls
    assert daily.capture_status(tmp_path, now.date(), now)["status"] == "captured"
    assert calls == [(tmp_path / "receipts", ["INFY", "TCS"], now)]


def test_capture_configuration_failure_keeps_existing_audit_available(tmp_path):
    now = datetime(2026, 12, 3, 18, 30, tzinfo=daily.EXCHANGE_TIME)
    (tmp_path / daily.CAPTURE_COHORT).write_text('{"symbols":[1]}', encoding="utf-8")
    report = daily.run_daily(tmp_path, now.date(), daily.DEFAULT_BENCHMARK, 20, now)
    assert report["status"] == "missing_market_inputs"
    assert report["preparation"]["capture"]["status"] == "invalid_capture_cohort"
    assert report["preparation"]["prices"]["status"] == "waiting_for_stock_prices"


@pytest.mark.parametrize(("key", "before", "after", "message"), [
    ("closes", "TCS,2025-10-03,98\n", "", "previous exchange session"),
    ("actions", "split,2,0", "demerger,2,0", "unsupported or invalid corporate action"),
    ("review", "2025-10-08", "2025-10-07", "review across its full price history"),
])
def test_adjusted_price_export_refuses_incomplete_evidence(adjusted_inputs, key, before, after, message):
    path = adjusted_inputs[key]
    path.write_text(path.read_text(encoding="utf-8").replace(before, after), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        adjusted.build(**adjusted_inputs)
    assert not adjusted_inputs["output"].exists()


def test_holdout_excludes_demo_duplicates_and_other_settings(tmp_path):
    receipt = {
        "symbol": "TCS",
        "generated_at": "2026-06-12T19:00:00+00:00",
        "as_of": "2026-06-12",
        "data_status": "end_of_day",
        "illustrative": False,
        "view": "bullish",
        "score": {"model_version": validation.MODEL_VERSION, "coverage": 1.0},
        "parameter_snapshot": {
            "version": SNAPSHOT_VERSION,
            "price_as_of": "2026-06-12",
            "values": {"01-01": 16.0},
        },
        "policy_version": validation.POLICY,
        "parameters": {
            "horizon": "swing",
            "bullish_above": 65.0,
            "bearish_below": 35.0,
            "minimum_coverage": 0.7,
        },
    }

    path = tmp_path / "receipts.json"
    entries = [
        sign(receipt),
        sign(receipt),
        sign({**receipt, "data_status": "simulated", "illustrative": True}),
        sign({**receipt, "parameters": {**receipt["parameters"], "bullish_above": 70}}),
    ]
    path.write_text(json.dumps({"items": entries}), encoding="utf-8")
    start = end = date(2026, 6, 13)
    signals, excluded = validation.read_signals(
        [path], "swing", validation.MODEL_VERSION, start, end
    )
    assert len(signals) == 1
    assert signals[0].coverage == 1.0
    assert signals[0].inputs == {"01-01": 16.0}
    assert signals[0].generated_at.date() == start
    assert excluded == {
        "excluded_duplicate_receipts": 1,
        "excluded_non_market_receipts": 1,
        "excluded_other_model_or_settings": 1,
    }
    entries[0]["view"] = "bearish"
    path.write_text(json.dumps(entries), encoding="utf-8")
    with pytest.raises(ValueError, match="evidence hash failed"):
        validation.read_signals([path], "swing", validation.MODEL_VERSION, start, end)


def test_paired_outcomes_momentum_cutoff_costs_and_sample_losses():
    dates = [date(2024, 1, 1) + timedelta(days=index) for index in range(276)]
    benchmark = dict.fromkeys(dates, 100.0)
    benchmark[dates[274]] = 110.0
    # Including the signal day's close would turn the momentum vote bearish.
    trend = {dates[0]: 90, dates[126]: 92, dates[252]: 100, dates[253]: 80, dates[254]: 100, dates[274]: 105}
    rebound = {dates[0]: 80, dates[126]: 90, dates[252]: 100, dates[254]: 100, dates[274]: 98}
    sell = {dates[0]: 120, dates[126]: 110, dates[252]: 100, dates[254]: 100, dates[274]: 99.5}

    def signal(symbol, view, heard=253, as_of=253):
        return validation.Signal(
            datetime.combine(dates[heard], datetime.min.time(), validation.EXCHANGE_TIME),
            symbol, dates[as_of], view, f"{symbol}-{heard}",
        )

    signals = sorted([
        signal("TREND", "bullish"),
        signal("TREND", "bullish", heard=254),
        signal("REBOUND", "bearish"),
        signal("SELL", "bearish"),
        signal("MISSING", "bullish"),
        signal("MIXED", "mixed"),
        signal("PENDING", "bullish", heard=275),
        signal("STALE", "bullish", as_of=251),
        validation.Signal(
            datetime(2023, 12, 31, tzinfo=validation.EXCHANGE_TIME),
            "TREND",
            date(2023, 12, 31),
            "bullish",
            "incomplete-market-history",
        ),
    ])
    results = validation.evaluate(
        signals, {"INDEX": benchmark, "TREND": trend, "REBOUND": rebound, "SELL": sell, "STALE": trend},
        "INDEX", 20, 100,
    )
    assert results["eligible_receipts"] == 9
    assert results["sample"] == {
        "mixed": 1,
        "nonoverlapping_directional_calls": 6,
        "missing_stock_endpoint": 1,
        "momentum_disagreement": 1,
        "kept": 2,
        "missing_momentum_history": 1,
        "overlapping_directional_receipts": 1,
        "unmatured_or_benchmark_history_ends": 1,
        "benchmark_history_starts_after_receipt": 1,
    }
    assert results["candidate_retained_pct"] == 50
    assert results["current_model"]["all"]["price_direction_accuracy_pct"] == 75
    assert results["current_model"]["all"]["benchmark_relative_accuracy_pct"] == 50
    candidate = results["momentum_confirmed_candidate"]
    assert candidate["bullish"]["price_direction_accuracy_pct"] == 100
    assert candidate["bullish"]["benchmark_relative_accuracy_pct"] == 0
    assert candidate["bearish"]["price_direction_accuracy_pct"] == 0
    assert candidate["bearish"]["benchmark_relative_accuracy_pct"] == 100
    strict = results["volatility_confirmed_candidate"]
    assert strict["coverage"]["all"]["eligible_calls"] == 4
    assert strict["coverage"]["all"]["issued_calls"] == 0
    assert strict["coverage"]["all"]["abstained_calls"] == 4
    assert strict["on_issued_calls"]["all"]["price_direction_accuracy_pct"] is None


def test_directional_confirmation_checks_both_trends_and_only_available_prices():
    days = [date(2025, 1, 1) + timedelta(days=index) for index in range(254)]
    benchmark = dict.fromkeys(days, 100.0)
    rising = {
        day: 100 * exp(0.001 * index + (0.002 if index % 2 else 0))
        for index, day in enumerate(days)
    }
    falling = {day: 10_000 / price for day, price in rising.items()}
    available = days[252]

    rising[days[-1]] = 1.0
    assert confirmation("bullish", 0.80, rising, benchmark, days, available) == "kept"
    assert confirmation("bearish", 0.95, falling, benchmark, days, available) == "kept"
    assert confirmation("mixed", 0.95, falling, benchmark, days, available) == "no_directional_view"
    assert confirmation("bullish", 0.79, rising, benchmark, days, available) == "low_factor_coverage"
    assert confirmation("bearish", 0.95, rising, benchmark, days, available) == "weak_or_conflicting_momentum"
    assert confirmation("bullish", 0.95, benchmark, benchmark, days, available) == "unusable_relative_volatility"

    weak = {
        day: 100 * exp(0.0001 * index + (0.02 if index % 2 else 0))
        for index, day in enumerate(days)
    }
    assert confirmation("bullish", 0.95, weak, benchmark, days, available) == "weak_or_conflicting_momentum"
    del rising[days[10]]
    assert confirmation("bullish", 0.95, rising, benchmark, days, available) == "missing_aligned_price_history"


def test_confirmation_coverage_reports_eligible_calls_by_side():
    stats = confirmation_summary([
        ("bullish", "kept"),
        ("bullish", "weak_or_conflicting_momentum"),
        ("bearish", "missing_aligned_price_history"),
    ])
    assert stats["coverage"]["bullish"]["retained_pct"] == 50
    assert stats["coverage"]["bearish"]["issued_calls"] == 0
    assert stats["coverage"]["all"]["abstained_calls"] == 2


def test_walk_forward_qualifies_by_side_without_future_outcomes():
    def call(issued, settled, value, view="bullish", confirmed=False):
        rules = {"incumbent", "volatility_confirmed"} if confirmed else {"incumbent"}
        return SettledCall(issued, settled, (view, value, 0.0), frozenset(rules))

    start = date(2025, 1, 1)
    archive = [
        call(start + timedelta(days=index), date(2025, 3, 28), 0.02, confirmed=True)
        for index in range(30)
    ] + [
        call(start + timedelta(days=index), date(2025, 3, 28), -0.02)
        for index in range(30)
    ] + [
        call(start + timedelta(days=index), date(2025, 4, 15), -0.02, confirmed=True)
        for index in range(30)
    ]
    test_date = date(2025, 4, 10)
    test_end = date(2025, 5, 20)
    test_calls = [
        call(test_date, test_end, 0.02, confirmed=True),
        call(test_date, test_end, 0.02),
        call(test_date, test_end, -0.02, view="bearish", confirmed=True),
    ]
    outcomes, stats = walk_forward(test_calls, archive, 0.002)
    assert outcomes == [test_calls[0].outcome]
    assert stats["decisions"] == {
        "volatility_confirmed": 1,
        "selected_rule_abstained": 1,
        "no_qualified_rule": 1,
    }
    assert stats["retained_pct"] == 33.33


def test_walk_forward_rejects_perfect_but_single_date_sample():
    past = SettledCall(date(2025, 1, 1), date(2025, 2, 1), ("bullish", 0.10, 0.0), frozenset({"incumbent"}))
    holdout = SettledCall(date(2025, 3, 1), date(2025, 4, 1), ("bullish", 0.10, 0.0), frozenset({"incumbent"}))
    issued, summary = walk_forward([holdout], [past] * 30, 0.002)
    assert issued == []
    assert summary["decisions"] == {"no_qualified_rule": 1}


def test_parameter_snapshot_excludes_invalid_or_unattributed_data():
    snap = parameter_snapshot({
        "01-01": {"validity_status": "valid", "source_refs": ["file:1"], "value": 16.0},
        "03-01": {"validity_status": "valid", "source_refs": [], "value": 20.0},
        "05-13": {"validity_status": "unavailable", "source_refs": ["file:2"], "value": 50.0},
        "09-01": {"validity_status": "valid", "source_refs": ["file:3"], "value": float("inf")},
    }, "2026-03-02")
    assert snap["values"] == {"01-01": 16.0}
    assert snap["version"] == SNAPSHOT_VERSION

    session = date(2026, 3, 2)
    before_close = datetime(2026, 3, 2, 12, tzinfo=validation.EXCHANGE_TIME)
    after_close = datetime(2026, 3, 2, 16, tzinfo=validation.EXCHANGE_TIME)
    receipt = {"parameter_snapshot": snap}
    assert validation.saved_parameters(receipt, before_close, session) == {}
    assert validation.saved_parameters(receipt, after_close, session) == {"01-01": 16.0}
    with pytest.raises(ValueError, match="follows the analysis cutoff"):
        validation.saved_parameters(receipt, after_close, session - timedelta(days=1))


def test_research_receipt_hash_covers_broader_parameter_snapshot():
    request = ChatRequest(
        conversation_id=uuid4(),
        symbol="TCS",
        question="Why a buy case?",
        dataset_version=DATASET_VERSION,
    )
    result = explain(request, DATASET_VERSION, "2026-11-10")
    saved = verified_receipt(json.dumps(result))
    inputs = saved["parameter_snapshot"]["values"]
    assert len(inputs) > len(saved["score"]["metric_details"])
    assert saved["parameter_snapshot"]["price_as_of"] == "2026-11-10"
    assert saved["parameter_snapshot"]["peer_symbols"] == ["HCLTECH", "INFY", "TCS"]
    assert "subject to market risk" in saved["disclaimer"]


def test_market_inputs_cannot_see_later_benchmark_prices():
    dates = [date(2026, 1, 1) + timedelta(days=index) for index in range(22)]
    benchmark = {day: 100 + index for index, day in enumerate(dates)}
    known = market_inputs(benchmark, dates, dates[20])
    benchmark[dates[21]] *= 50
    assert market_inputs(benchmark, dates, dates[20]) == known
    assert set(known) == {"market_return_20", "market_volatility_20"}


def test_sector_percentiles_share_ties_and_ignore_missing_peer_values():
    def metric(value, valid=True):
        return {"01-01": {"value": value, "validity_status": "valid" if valid else "unavailable", "source_refs": ["filing:1"]}}

    subject = metric(2.0)
    peers = [subject, metric(1.0), metric(2.0), metric(100.0, valid=False)]
    snapshot = parameter_snapshot(subject, "2026-01-05", peers)
    assert snapshot["sector_percentiles"] == {"01-01": pytest.approx(2 / 3)}
    assert parameter_snapshot(subject, "2026-01-05", peers[:2])["sector_percentiles"] == {}
    assert validation.saved_peer_inputs({"parameter_snapshot": snapshot}, {"01-01": 2.0}) == {
        "peer_01-01": pytest.approx(2 / 3)
    }
    with pytest.raises(ValueError, match="invalid sector percentiles"):
        validation.saved_peer_inputs({"parameter_snapshot": {"sector_percentiles": {"01-01": 1.5}}}, {"01-01": 2.0})


def test_stock_context_uses_aligned_prices_before_cutoff():
    dates = [date(2026, 1, 1) + timedelta(days=i) for i in range(22)]
    benchmark = {day: 100 + i + (i % 2) for i, day in enumerate(dates)}
    stock = {day: 100 + 2 * i for i, day in enumerate(dates)}
    cutoff = dates[20]
    inputs = stock_inputs(stock, benchmark, dates, cutoff)
    assert inputs["stock_log_drawdown_20"] == 0
    assert inputs["stock_relative_return_20"] > 0
    assert "stock_beta_20" in inputs
    stock[dates[21]] = 1
    assert stock_inputs(stock, benchmark, dates, cutoff) == inputs
    del stock[dates[5]]
    assert stock_inputs(stock, benchmark, dates, cutoff) == {}


def test_stock_aware_model_pairs_predictions_and_falls_back_without_context():
    realized = (0.12, -0.12, 0.0)

    def row(issued, settled, label, has_context=True):
        inputs = {f"metric_{i}": float(i // 8 == label) for i in range(24)}
        context = {f"stock_test_{i}": float(i // 2 == label) for i in range(6)} if has_context else {}
        return ParameterCall(issued, settled, "mixed", realized[label], inputs, context)

    history = [
        row(date(2026, 1, day), date(2026, 2, 15), label)
        for day in range(1, 31)
        for label in range(3)
    ]
    calls = [
        row(date(2026, 3, 1), date(2026, 4, 1), 0),
        row(date(2026, 3, 1), date(2026, 4, 1), 1, has_context=False),
    ]
    report = walk_forward_parameters(calls, history, 2)
    result = report["stock_aware_candidate"]
    assert result["decisions"] == {"issued_with_stock_context": 1, "issued_with_adaptive_fallback": 1}
    assert result["paired_with_adaptive_on_context_calls"]["stock_aware"]["overall"]["calls"] == 1
    assert "stock_test_0" in result["active_parameter_ids"]
    validated = report["validated_stock_context_candidate"]
    assert validated["monthly_selection"]["2026-03-01"]["selected"] == "adaptive"
    assert validated["on_issued_calls"]["overall"]["calls"] == 2


def test_context_selection_requires_a_clear_lift_on_settled_matched_calls():
    dates = {date(2026, 1, day) for day in (1, 2, 3)}
    assert not context_qualifies({"context": 46, "adaptive": 40}, 47, dates)
    assert not context_qualifies({"context": 46, "adaptive": 40}, 48, {min(dates)})
    assert not context_qualifies({"context": 81, "adaptive": 80}, 100, dates)
    assert context_qualifies({"context": 82, "adaptive": 80}, 100, dates)


def test_broad_parameter_model_compares_same_calls_without_future_outcomes():
    actions = ("bullish", "bearish", "mixed")
    returns = (0.10, -0.10, 0.0)

    def inputs(label):
        return {f"param_{index}": float(index // 8 == label) for index in range(24)}

    archive = [
        ParameterCall(
            date(2026, 1, 1) + timedelta(days=index),
            date(2026, 2, 1),
            "mixed",
            returns[label],
            inputs(label),
        )
        for index in range(30)
        for label in range(3)
    ]
    later_outcomes = [
        ParameterCall(call.issued_on, date(2026, 3, 20), "mixed", -call.stock_return, call.inputs)
        for call in archive
    ] * 3
    holdout = [
        ParameterCall(date(2026, 3, 4), date(2026, 4, 8), "mixed", returns[label], inputs(label))
        for label in range(3)
    ]
    holdout.append(ParameterCall(date(2026, 3, 4), date(2026, 4, 8), "mixed", 0.0, {}))
    report = walk_forward_parameters(holdout, archive + later_outcomes, 2.0)
    assert report["monthly_training"]["2026-03-01"] == {"trained_calls": 90, "active_inputs": 24}
    assert report["candidate_on_issued_calls"]["overall"]["correct"] == 3
    assert report["incumbent_on_same_calls"]["overall"] == {"calls": 3, "correct": 1, "accuracy_pct": 33.33}
    assert report["decisions"] == {"issued": 3, "missing_test_inputs": 1}
    adaptive = report["adaptive_candidate"]
    assert adaptive["monthly_selection"]["2026-03-01"]["selected_model"] == "linear"
    assert adaptive["paired_with_linear"]["adaptive"]["overall"]["correct"] == 3
    two_stage = report["two_stage_candidate"]
    assert two_stage["on_issued_calls"]["overall"]["correct"] == 3
    assert two_stage["paired_with_adaptive"]["two_stage"]["overall"]["calls"] == 3
    assert two_stage["decisions"] == {"issued": 3, "missing_test_inputs": 1}
    empty = walk_forward_parameters(holdout, later_outcomes, 2.0)
    assert empty["decisions"] == {"insufficient_training_evidence": 4}


def test_adaptive_model_switch_requires_paired_count_dates_and_uplift():
    dates = {date(2026, 2, day) for day in (1, 2, 3)}
    hits = {"linear": 35, "nonlinear": 39, "blend": 40}
    assert select_model(hits, 47, dates) == "linear"
    assert select_model(hits, 48, {min(dates)}) == "linear"
    assert select_model(hits, 48, dates) == "blend"
    assert select_model({"linear": 49, "nonlinear": 50, "blend": 50}, 100, dates) == "linear"


def test_two_stage_abstains_when_move_or_direction_is_uncertain():
    assert decide(0.40, 0.99) == ("mixed", "issued")
    assert decide(0.60, 0.60) == ("bullish", "issued")
    assert decide(0.80, 0.40) == ("bearish", "issued")
    assert decide(0.50, 0.99) == (None, "uncertain_move_size")
    assert decide(0.95, 0.50) == (None, "uncertain_direction")


def test_two_stage_audit_compares_matched_calls_and_scores_abstentions():
    issued = date(2026, 1, 1)
    settled = date(2026, 2, 1)
    cases = [
        TwoStageCase(0.06, "mixed", "bullish", 0.80, 0.80, issued, settled),
        TwoStageCase(0.01, "bullish", None, 0.20, 0.80, issued, settled),
        TwoStageCase(-0.05, "bearish", "mixed", 0.90, 0.50, issued, settled),
    ]
    report = evaluate_two_stage(cases, {"missing_test_inputs": 1}, 4, 2.0)
    assert report["coverage_pct"] == 50
    assert report["on_issued_calls"]["overall"] == {"correct": 2, "calls": 2, "accuracy_pct": 100}
    assert report["paired_with_adaptive"]["adaptive"]["overall"]["calls"] == 1
    assert report["decisions"] == {"issued": 2, "uncertain_direction": 1, "missing_test_inputs": 1}
    assert report["brier_scores"]["move_size"] == {"calls": 3, "score": 0.03}
    assert report["brier_scores"]["direction_given_move"] == {"calls": 2, "score": 0.145}


def test_movement_calibration_waits_for_prior_forecasts_to_settle():
    archive = [
        TwoStageCase(
            0.06 if i % 2 else 0.0, "mixed", None, 0.80, 0.75,
            date(2026, 1, 1 + i // 4), date(2026, 3, 1),
        )
        for i in range(60)
    ]
    test = [
        TwoStageCase(-0.08, "mixed", None, 0.80, 0.75, date(2026, 3, 4), date(2026, 5, 1)),
        TwoStageCase(0.09, "mixed", None, 0.80, 0.75, date(2026, 4, 4), date(2026, 5, 1)),
    ]
    calibrated, months = calibrate_movement(test, archive, 2.0)
    assert months["2026-03-01"] == {"settled_calls": 0, "fitted": False}
    assert months["2026-04-01"] == {"settled_calls": 60, "fitted": True}
    assert calibrated[0].move == 0.8
    assert calibrated[1].move == pytest.approx(0.5)
    assert calibrated[1].up_given_move == 0.75


def test_adaptive_selection_metrics_wait_for_settlement_before_test_month():
    values = (0.10, -0.10, 0.0)

    def make_call(issued, settled, label):
        features = {f"parameter_{i}": float(i // 8 == label) for i in range(24)}
        context = {f"stock_test_{i}": float(i // 2 == label) for i in range(6)}
        return ParameterCall(issued, settled, "mixed", values[label], features, context)

    archive = [
        make_call(date(2026, 1, day), date(2026, 2, 10), label)
        for day in range(1, 31)
        for label in range(3)
    ]
    observed = [
        make_call(date(2026, 3, day), date(2026, 4, 1), label)
        for day in range(1, 17)
        for label in range(3)
    ]
    calls = observed + [
        make_call(date(2026, 4, 7), date(2026, 6, 30), 0),
        make_call(date(2026, 5, 7), date(2026, 6, 30), 0),
    ]
    report = walk_forward_parameters(calls, archive, 2.0)
    result = report["adaptive_candidate"]
    assert result["monthly_selection"]["2026-04-01"]["prior_settled_paired_calls"] == 0
    assert result["monthly_selection"]["2026-05-01"]["prior_settled_paired_calls"] == 48
    context = report["validated_stock_context_candidate"]["monthly_selection"]
    assert context["2026-04-01"]["prior_settled_paired_calls"] == 0
    assert context["2026-05-01"]["prior_settled_paired_calls"] == 48


def test_price_csv_rejects_duplicate_prices(tmp_path):
    path = tmp_path / "prices.csv"
    path.write_text(
        "symbol,date,adjusted_close\nTCS,2026-06-10,2500\nTCS,2026-06-10,2550\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate price for TCS"):
        validation.read_prices(path)


def test_three_way_accuracy_distinguishes_hold_and_per_side_baselines():
    results = action_accuracy(
        [("bullish", 0.03), ("bearish", -0.05), ("mixed", 102 / 100 - 1), ("mixed", -0.04)],
        2,
    )
    assert results["by_action"]["hold"] == {"correct": 1, "calls": 2, "accuracy_pct": 50}
    assert results["confusion_matrix_predicted_by_observed"]["hold"]["sell"] == 1
    assert results["constant_action_baseline_pct"]["sell"] == 50
    assert results["overall"]["accuracy_pct"] == 75


def test_daily_status_and_future_prices(tmp_path):
    reported_on = date(2026, 12, 3)
    assert daily.daily_report(tmp_path, reported_on, "INDEX", 20)["status"] == "missing_market_inputs"

    receipts = tmp_path / "receipts"
    receipts.mkdir()
    older = date(2026, 8, 1)
    recent = date(2026, 11, 30)

    def receipt(issued, view):
        return sign({
            "symbol": "TCS",
            "generated_at": issued.isoformat() + "T12:00:00+05:30",
            "as_of": issued.isoformat(),
            "data_status": "end_of_day",
            "illustrative": False,
            "view": view,
            "score": {"model_version": validation.MODEL_VERSION},
            "policy_version": validation.POLICY,
            "parameters": {
                "horizon": "swing",
                "bullish_above": 65,
                "bearish_below": 35,
                "minimum_coverage": 0.7,
            },
        })

    (receipts / "calls.json").write_text(
        json.dumps([receipt(older, "mixed"), receipt(recent, "bullish")]), encoding="utf-8"
    )
    days = [older + timedelta(days=index) for index in range((reported_on - older).days + 30)]
    prices = "\n".join(f"{symbol},{day},100" for day in days for symbol in ("INDEX", "TCS"))
    (tmp_path / "adjusted-closes.csv").write_text(
        "symbol,date,adjusted_close\n" + prices, encoding="utf-8"
    )
    report = daily.daily_report(tmp_path, reported_on, "INDEX", 20)
    older_swing = report["cohorts"]["older_market"]["horizons"]["swing"]
    recent_swing = report["cohorts"]["recent_market"]["horizons"]["swing"]
    assert report["status"] == "evaluated"
    assert older_swing["buy_sell_hold"]["stock_return"]["by_action"]["hold"]["correct"] == 1
    gated = older_swing["baseline_gated_decision_candidate"]
    assert gated["eligible_calls"] == 1
    assert gated["decisions"] == {"no_validated_model": 1}
    assert gated["gated"]["accuracy"]["overall"]["accuracy_pct"] is None
    probabilities = older_swing["probability_forecast_candidate"]
    assert probabilities["eligible_calls"] == 1
    assert probabilities["matched_probabilities"] == 0
    assert probabilities["models"]["return_distribution"]["confidence_thresholds"]["90"]["accuracy_pct"] is None
    assert older_swing["market_data_last_session"] == reported_on.isoformat()
    assert recent_swing["status"] == "no_resolved_market_calls"
    assert recent_swing["buy_sell_hold"]["sample"]["unmatured_or_benchmark_history_ends"] == 1


def test_private_daily_audit_scores_paper_forecasts_without_chat_receipts(tmp_path):
    from scripts.prospective_probability import BLEND_MODEL, BLEND_POLICY, KIND

    issued = date(2026, 1, 2)
    paper = tmp_path / "prospective-probabilities"
    paper.mkdir()
    batch = {
        "kind": KIND, "blend_policy": BLEND_POLICY, "generated_at": "2026-01-02T16:15:00+05:30",
        "horizons": {"swing": {
            "holding_sessions": 20, "hold_band_pct": 2,
            "items": {"TCS": {"experimental_view": "bullish", "probabilities": {
                BLEND_MODEL: {"buy": .92, "sell": .04, "hold": .04}
            }}},
        }},
    }
    (paper / "2026-01-02.json").write_text(json.dumps(batch), encoding="utf-8")
    no_prices = daily.daily_report(tmp_path, issued, "INDEX", 20)
    assert no_prices["paper_forecasts"]["status"] == "waiting_for_adjusted_stock_prices"
    assert no_prices["paper_forecasts"]["batches"]["2026-01-02"]["swing"]["forecasts"] == 1
    prices = ["symbol,date,adjusted_close"]
    for index in range(22):
        day = issued + timedelta(days=index)
        prices.extend([f"TCS,{day},{100 + index}", f"INDEX,{day},100"])
    (tmp_path / "adjusted-closes.csv").write_text("\n".join(prices), encoding="utf-8")
    pending = daily.daily_report(tmp_path, issued + timedelta(days=20), "INDEX", 20)
    assert pending["paper_forecasts"]["status"] == "awaiting_outcomes"
    scored = daily.daily_report(tmp_path, issued + timedelta(days=21), "INDEX", 20)
    assert scored["status"] == "missing_market_inputs"
    assert scored["required"] == ["receipts/*.json"]
    assert scored["paper_forecasts"]["status"] == "evaluated"
    results = scored["paper_forecasts"]["batches"]["2026-01-02"]["swing"]
    assert results["at_90_accuracy"]["correct"] == 1
