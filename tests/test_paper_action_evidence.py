from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.paper_action_evidence import ACTION_BASELINES, REQUIREMENTS, action_evidence
from scripts.paper_signal_trial import PROTOCOL, TRIAL, fresh_action_report, lock_action_policy, save_record
from scripts.verify_probability_target import EXCHANGE_TIME


def test_action_evidence_requires_coverage_and_beating_a_baseline_with_fresh_sample_size():
    policy = {"requirements": REQUIREMENTS, "baselines": ACTION_BASELINES}
    buy = {"paper_action": "buy", "momentum": "sell", "always_buy": "buy"}
    good = [[(buy, .08)] for _ in range(120)]
    counts = Counter(buy=120)
    by_action = action_evidence(good, 600, counts, counts, Counter(), 2, policy)
    assert by_action["buy"]["status"] == "passed_forward_action_check"
    assert by_action["sell"]["status"] == "no_qualifying_calls"
    assert by_action["buy"]["scored_non_overlapping_windows"] == 120
    assert by_action["buy"]["within_same_calls"]["momentum"]["candidate_only_correct"] == 120
    assert by_action["buy"]["all_stock_coverage_pct"] == 20
    assert by_action["buy"]["proposal_coverage_pct"] == 100
    assert action_evidence(good, 3000, counts, counts, Counter(), 2, policy)["buy"]["status"] == "below_coverage"
    assert action_evidence([[(buy, .08)] * 120], 600, counts, counts, Counter(), 2, policy
                           )["buy"]["status"] == "insufficient_fresh_outcomes"
    tied = [[({**buy, "momentum": "buy"}, .08)] for _ in range(120)]
    assert action_evidence(tied, 600, counts, counts, Counter(), 2, policy)["buy"]["status"] == "below_baseline_lift"


def test_fresh_check_excludes_forecasts_issued_before_lock_even_when_paired_later(tmp_path):
    start = datetime(2026, 12, 4, 18, tzinfo=EXCHANGE_TIME)
    protocol = save_record(tmp_path / PROTOCOL, {
        "trial": TRIAL, "holding_sessions": {"swing": 20}, "cohort": ["TCS"],
        "hold_band_pct": {"swing": 2}, "minimum_coverage": .2,
    })
    lock_action_policy(tmp_path, now=lambda: start)
    provisional = {
        "issued_on": "2026-12-04", "paired_at": (start + timedelta(minutes=2)).isoformat(),
        "horizons": {"swing": {}},
    }
    earlier = {**provisional, "original_issued_at": (start - timedelta(minutes=1)).isoformat()}
    later = {**provisional, "original_issued_at": (start + timedelta(minutes=1)).isoformat()}
    as_of = date(2026, 12, 5)
    report = fresh_action_report(tmp_path, protocol, [earlier, later], {}, [], as_of)
    assert report["fresh_batches"] == 1
    assert report["horizons"]["swing"]["actions"]["buy"]["status"] == "awaiting_fresh_outcomes"
