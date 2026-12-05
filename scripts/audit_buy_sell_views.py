"""Measure the current chat view logic against the synthetic demo only."""

import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/api"))

from alpha.chart_patterns import pattern_inputs
from alpha.data import DATASET_VERSION, FIXTURE_CATALOG, FixtureAdapter
from alpha.signal_confirmation import DIRECTION, confirmation, confirmation_summary
from alpha.signal_outcomes import ACTION_BY_VIEW, HOLD_BAND_PCT, action_accuracy
from alpha.signal_parameter_model import ParameterCall, walk_forward_parameters
from alpha.signal_parameters import PEER_PREFIX, market_inputs, stock_inputs
from alpha.stock_chat import ChatRequest, explain

OUTCOME_WINDOW = 504
HORIZONS = {"long_term": 63, "swing": 20}


def accuracy(correct, count):
    return round(100 * correct / count, 2) if count else None


def synthetic_benchmark(closes, dates):
    benchmark = {dates[0]: 100.0}
    for previous, day in zip(dates, dates[1:]):
        gross_return = sum(series[day] / series[previous] for series in closes.values())
        benchmark[day] = benchmark[previous] * gross_return / len(closes)
    return benchmark


def run(mode, sessions, bars_by_symbol, dates, closes, benchmark):
    # Align each mode to the most recent complete, nonoverlapping windows.
    window_count = OUTCOME_WINDOW // sessions
    first_entry = len(dates) - window_count * sessions
    views = Counter()
    hits = Counter()
    confirmed_hits = Counter()
    decisions = []
    parameter_calls = []
    metric_ids = set()
    cohorts = {"older_fixture": [], "recent_fixture": []}
    recent_from = dates[-127]
    positive_directional_outcomes = 0
    defaults = ChatRequest(
        conversation_id=uuid4(),
        symbol=next(iter(bars_by_symbol)),
        question="Explain the applied parameters",
        horizon=mode,
        dataset_version=DATASET_VERSION,
    )
    for start in range(first_entry, len(dates), sessions):
        signal_date = dates[start - 1]
        issued_on = date.fromisoformat(signal_date)
        settled_on = date.fromisoformat(dates[start + sessions - 1])
        market = market_inputs(benchmark, dates, signal_date)
        for symbol, bars in bars_by_symbol.items():
            request = defaults.model_copy(update={"symbol": symbol})
            signal = explain(request, DATASET_VERSION, signal_date)
            view = signal["view"]
            views[view] += 1
            if view not in ACTION_BY_VIEW:
                continue
            entry = bars[start]["open"]
            exit_close = bars[start + sessions - 1]["close"]
            cohort = "recent_fixture" if signal_date >= recent_from else "older_fixture"
            stock_return = exit_close / entry - 1
            cohorts[cohort].append((view, stock_return))
            metrics = signal["parameter_snapshot"]["values"]
            metric_ids.update(metrics)
            sector = {
                PEER_PREFIX + name: rank
                for name, rank in signal["parameter_snapshot"]["sector_percentiles"].items()
            }
            context = sector | stock_inputs(closes[symbol], benchmark, dates, signal_date)
            patterns = pattern_inputs(closes[symbol], dates, signal_date)
            parameter_calls.append(ParameterCall(
                issued_on, settled_on, view, stock_return, metrics | market, context, patterns
            ))
            if view == "mixed":
                continue
            positive_directional_outcomes += exit_close > entry
            correct = exit_close > entry if view == "bullish" else exit_close < entry
            hits[view] += correct
            decision = confirmation(
                view, signal["score"]["coverage"], closes[symbol], benchmark, dates, signal_date
            )
            decisions.append((view, decision))
            if decision == "kept":
                confirmed_hits[view] += correct

    directional = views["bullish"] + views["bearish"]
    total_hits = hits["bullish"] + hits["bearish"]
    strict = confirmation_summary(decisions)
    strict["on_issued_calls"] = {
        side: {
            "correct": sum(confirmed_hits.values()) if side == "all" else confirmed_hits[side],
            "calls": strict["coverage"][side]["issued_calls"],
        }
        for side in ("all", *DIRECTION)
    }
    for result in strict["on_issued_calls"].values():
        result["accuracy_pct"] = accuracy(result["correct"], result["calls"])
    return {
        "mode": mode,
        "holding_sessions": sessions,
        "windows": window_count,
        "first_signal_date": dates[first_entry - 1],
        "last_exit_date": dates[-1],
        "total_observations": sum(views.values()),
        "view_counts": dict(views),
        "buy_sell_hold": {
            "recent_from": recent_from,
            "all_fixture": action_accuracy(
                cohorts["older_fixture"] + cohorts["recent_fixture"], HOLD_BAND_PCT[mode]
            ),
            **{
                cohort: action_accuracy(rows, HOLD_BAND_PCT[mode])
                for cohort, rows in cohorts.items()
            },
        },
        "buy": {
            "correct": hits["bullish"],
            "calls": views["bullish"],
            "accuracy_pct": accuracy(hits["bullish"], views["bullish"]),
        },
        "sell": {
            "correct": hits["bearish"],
            "calls": views["bearish"],
            "accuracy_pct": accuracy(hits["bearish"], views["bearish"]),
        },
        "directional_total": {
            "correct": total_hits,
            "calls": directional,
            "accuracy_pct": accuracy(total_hits, directional),
        },
        "volatility_confirmed_candidate": strict,
        "broad_parameter_candidate": {
            "unique_source_backed_metrics": len(metric_ids),
            **walk_forward_parameters(parameter_calls, (), HOLD_BAND_PCT[mode]),
        },
        "always_up_on_same_calls_accuracy_pct": accuracy(
            positive_directional_outcomes, directional
        ),
        "settings": {
            "bullish_score_at_least": defaults.bullish_above,
            "bearish_score_at_most": defaults.bearish_below,
            "minimum_coverage": defaults.minimum_coverage,
        },
    }


def main():
    fixture = FixtureAdapter()
    bars = {item[0]: fixture.load(item[0]).bars for item in FIXTURE_CATALOG}
    dates = [row["date"] for row in next(iter(bars.values()))]
    assert all([row["date"] for row in rows] == dates for rows in bars.values())
    closes = {
        symbol: {row["date"]: row["close"] for row in history}
        for symbol, history in bars.items()
    }
    benchmark = synthetic_benchmark(closes, dates)
    results = {
        "dataset": DATASET_VERSION,
        "evidence": "Synthetic demo only",
        "company_count": len(bars),
        "entry": "Next synthetic session open after the score cutoff",
        "exit": "Close of the last session of each holding window",
        "definition": "Directional-only uses the sign of the price change. Three-way maps mixed to Hold for the audit and tests Buy, Sell and Hold against the declared flat band. Insufficient evidence is unscored.",
        "limitations": [
            "The prices and fundamentals are deliberately generated, with deterministic patterns and a known fixture universe.",
            "The holding periods are audit assumptions rather than product return forecasts.",
            "These are hit rates excluding trading costs.",
            "The confirmation candidate uses an equal-weight benchmark made from the same synthetic stock set.",
        ],
        "modes": [],
    }
    for mode, sessions in HORIZONS.items():
        result = run(mode, sessions, bars, dates, closes, benchmark)
        results["modes"].append(result)
        print(json.dumps({
            "mode": mode,
            "first_signal_date": result["first_signal_date"],
            "last_exit_date": result["last_exit_date"],
            "recent_from": result["buy_sell_hold"]["recent_from"],
            "older": result["buy_sell_hold"]["older_fixture"]["by_action"],
            "recent": result["buy_sell_hold"]["recent_fixture"]["by_action"],
            "directional_total": result["directional_total"],
            "volatility_confirmed_candidate": result["volatility_confirmed_candidate"],
            "broad_parameter_candidate": {
                key: result["broad_parameter_candidate"][key]
                for key in ("unique_source_backed_metrics", "eligible_calls", "coverage_pct", "decisions")
            },
        }), flush=True)
    (ROOT / "evidence/buy-sell-synthetic-audit.json").write_text(
        json.dumps(results, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
