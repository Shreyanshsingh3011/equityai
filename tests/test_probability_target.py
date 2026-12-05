from datetime import date, timedelta
from importlib import import_module
from pathlib import Path
import sys

import pytest

from alpha.signal_outcomes import HOLD_BAND_PCT
from alpha.signal_probabilities import BLEND_MODEL, BLEND_POLICY, POLICY

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
target = import_module("scripts.verify_probability_target")


def batch(issued, symbols):
    return {
        "kind": target.KIND, "policy": POLICY, "blend_policy": BLEND_POLICY,
        "generated_at": f"{issued}T15:30:00+05:30",
        "price_data_through": (issued - timedelta(days=1)).isoformat(),
        "horizons": {
            horizon: {
                "holding_sessions": holding, "hold_band_pct": HOLD_BAND_PCT[horizon],
                "prepared": len(symbols),
                "items": {
                    symbol: {
                        "experimental_view": "bullish",
                        "probabilities": {BLEND_MODEL: {"buy": confidence, "sell": 0, "hold": 1 - confidence}},
                    }
                    for symbol, confidence in symbols.items()
                },
            }
            for horizon, holding in target.HORIZONS.items()
        },
    }


def test_target_does_not_treat_same_date_stocks_as_independent():
    issued = date(2026, 1, 1)
    days = [issued + timedelta(days=index) for index in range(74)]
    symbols = {f"TEST-{index}": .95 for index in range(100)}
    histories = {symbol: {day: {"close": 100 + index} for index, day in enumerate(days)} for symbol in symbols}
    result = target.verify_target([batch(issued, symbols)], histories, days)
    for outcome in result["horizons"].values():
        assert outcome["scored_calls"] == outcome["correct"] == 100
        assert outcome["scored_non_overlapping_windows"] == 1
        assert outcome["status"] == "insufficient_forward_evidence"
        assert outcome["date_balanced_lower_bound_pct"] < 90


def test_target_tracks_overlap_missing_endpoints_and_abstentions():
    issued = date(2026, 1, 1)
    days = [issued + timedelta(days=index) for index in range(70)]
    symbols = {"NO-CALL": .65, "WITH-PRICE": .95, "MISSING": .90}
    histories = {"WITH-PRICE": {day: {"close": 100 + index} for index, day in enumerate(days)}}
    result = target.verify_target([batch(issued, symbols), batch(days[1], symbols)], histories, days)
    swing = result["horizons"]["swing"]
    assert swing["status"] == "missing_outcomes"
    assert swing["coverage_pct"] == 66.67
    assert swing["scored_calls"] == swing["missing_endpoints"] == swing["overlapping_batches_skipped"] == 1


def test_target_keeps_unsettled_cases_out_of_accuracy_and_rejects_chronology_errors():
    issued = date(2026, 1, 1)
    early = batch(issued, {"TCS": .95})
    pending = target.verify_target([early], {}, [issued])
    assert pending["horizons"]["swing"]["call_accuracy_pct"] is None
    assert pending["horizons"]["swing"]["status"] == "awaiting_forward_evidence"
    assert pending["horizons"]["swing"]["pending_qualifying_calls"] == 1
    early["price_data_through"] = issued.isoformat()
    with pytest.raises(ValueError, match="before issuance"):
        target.verify_target([early], {}, [issued])


def test_time_uniform_bound_requires_many_complete_blocks_for_a_strong_claim():
    assert target.anytime_lower_bound([1] * 10) < .90
    assert target.anytime_lower_bound([1] * 100) > .90
    assert target.anytime_lower_bound([.90] * 100) < .90
