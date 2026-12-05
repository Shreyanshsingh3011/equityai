import csv
from datetime import date, datetime, timedelta
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import paper_signal_trial as trial
from scripts.verify_probability_target import EXCHANGE_TIME


def test_selection_excludes_outcomes_after_cutoff(tmp_path):
    path = tmp_path / "calls.csv"
    scores = [f"{name}_{action}" for name in trial.CANDIDATES for action in trial.ACTIONS]
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["symbol", "issued_on", "settled_on", "actual", "realized_return",
                         "past_same_horizon_return", *scores])
        for month in range(1, 8):
            settled = date(2024, month, 24) if month < 7 else date(2025, 1, 1)
            actual = "sell" if month < 7 else "buy"
            values = [.8, .1, .1] * len(trial.CANDIDATES)
            member = trial.CANDIDATES.index("settled_frequency")
            values[3 * member:3 * member + 3] = [.1, .8, .1]
            writer.writerow(["TCS", date(2024, month, 1), settled, actual, -.1 if month < 7 else .1, .1, *values])
    winner, evidence = trial.select_candidate(path, {"TCS"})
    assert winner == "settled_frequency"
    assert evidence["calls"] == evidence["dates"] == 6
    assert evidence["date_weighted_accuracy_pct"][winner] == 100


def test_pair_report_uses_common_calls_and_excludes_overlapping_windows():
    day = date(2026, 1, 1)
    days = [day + timedelta(days=i) for i in range(40)]
    protocol = {
        "holding_sessions": {"swing": 20},
        "hold_band_pct": {"swing": 2},
        "cohort": ["A", "B", "C"],
        "minimum_coverage": .20,
    }
    qualified = {"candidate": "sell", "original_blend": "hold", "always_buy": "buy",
                 "momentum": "sell", "paper_action": "sell"}
    abstained = {**qualified, "candidate": "buy", "momentum": "hold", "paper_action": "no_call"}
    batches = [{"issued_on": days[i].isoformat(), "horizons": {"swing": {"A": qualified, "B": abstained, "C": qualified}}}
               for i in (0, 5, 25)]
    prices = {"A": {days[1]: 100, days[21]: 90}, "B": {days[1]: 100, days[21]: 110}}
    report = trial.score_trial(protocol, batches, prices, days)["swing"]
    assert report["scored_non_overlapping_windows"] == report["overlapping_batches_skipped"] == 1
    assert report["missing_price_endpoints"] == 1
    assert report["qualifying_coverage_pct"] == 66.67
    assert report["all_matched"]["candidate"]["overall"]["correct"] == 2
    assert all(row["overall"]["calls"] == 2 for row in report["all_matched"].values())
    assert all(row["overall"]["calls"] == 1 for row in report["on_same_qualifying_calls"].values())
    assert report["pending_windows"][0]["entry_session"] == days[26].isoformat()
    assert not report["target_verified"]


def test_trial_pair_registration_rejects_backfilling(tmp_path, monkeypatch):
    path = tmp_path / "2026-12-04.json"
    path.write_text("{}")
    trial.save_record(tmp_path / "trial" / trial.PROTOCOL, {"trial": trial.TRIAL})
    monkeypatch.setattr(trial, "batch_date", lambda _: date(2026, 12, 4))
    monkeypatch.setattr(trial, "verify_registration", lambda *_: True)
    with pytest.raises(ValueError, match="original forecast's exchange date"):
        trial.pair_forecasts(tmp_path / "trial", path, tmp_path, tmp_path,
                             now=lambda: datetime(2026, 12, 5, 1, tzinfo=EXCHANGE_TIME))


def test_daily_capture_waits_for_a_confirmed_session_and_fresh_price_archive(tmp_path, monkeypatch):
    trial.save_record(tmp_path / "paper-trial" / trial.PROTOCOL, {"trial": trial.TRIAL})
    issue = date(2026, 12, 7)
    now = lambda: datetime(2026, 12, 7, 18, 30, tzinfo=EXCHANGE_TIME)
    archive = tmp_path / trial.PAPER_ARCHIVE
    archive.parent.mkdir()
    archive.write_text("symbol,date,adjusted_close\nTCS,2026-12-03,100\n")
    monkeypatch.setattr(trial, "capture", lambda *args, **kwargs: pytest.fail("Captured using stale data"))
    assert trial.daily_pair_capture(tmp_path, issue, "NIFTY500TRI", now=now)["status"] == "waiting_for_confirmed_trading_session"
    (tmp_path / "nifty500tri.csv").write_text(
        "symbol,date,adjusted_close\nNIFTY500TRI,2026-12-04,100\nNIFTY500TRI,2026-12-07,101\n"
    )
    assert trial.daily_pair_capture(tmp_path, issue, "NIFTY500TRI", now=now) == {
        "status": "waiting_for_latest_adjusted_closes", "required_cutoff": "2026-12-04",
    }
