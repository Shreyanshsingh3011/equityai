from datetime import date
from pathlib import Path
import sys

import numpy as np
import pytest

from alpha.signal_earnings import EarningsFiling
from alpha.signal_earnings_surprise import BUY, METRIC, PROFIT_METRIC, SELL, EarningsSurprise, read_surprises

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.replay_earnings_surprises import event_schedule, forecast_arms


HEADER = "symbol,period_end,published_on,metric,basis,expected_cr,publisher,source_url,source_locator\n"


def test_surprise_requires_prior_publication_and_the_original_result(tmp_path):
    period, issued = date(2025, 9, 30), date(2025, 10, 10)
    first = EarningsFiling(period, issued, 105, 5, "https://example.test/actual.pdf", "page 2", 100)
    later = EarningsFiling(period, date(2025, 10, 20), 125, 6, "https://example.test/revised.pdf", "page 2", 120)
    csv = tmp_path / "expectations.csv"
    data = "TCS,2025-09-30,{day},revenue_from_operations,{basis},{expected},Broker,https://example.test/expect.pdf,page 3\n"
    csv.write_text(HEADER + data.format(day="2025-10-09", basis="Consolidated", expected=98))
    surprise, = read_surprises(csv, {"TCS": [later, first]})
    assert surprise.filing == first
    assert surprise.fraction == pytest.approx(2 / 98)
    with pytest.raises(ValueError, match="original result"):
        surprise.effects(issued)
    weights = surprise.effects(date(2025, 10, 13))
    assert weights[BUY] > 1 > weights[SELL]
    assert np.prod(weights) == pytest.approx(1)
    csv.write_text(HEADER + data.format(day="2025-10-10", basis="Consolidated", expected=98))
    with pytest.raises(ValueError, match="late"):
        read_surprises(csv, {"TCS": [first]})
    csv.write_text(HEADER + data.format(day="2025-10-09", basis="Standalone", expected=98))
    with pytest.raises(ValueError, match="comparable"):
        read_surprises(csv, {"TCS": [first]})


def test_historical_event_decision_starts_on_first_later_close(tmp_path):
    period, issued = date(2025, 9, 30), date(2025, 10, 10)
    file = tmp_path / "expectations.csv"
    file.write_text(HEADER + "TCS,2025-09-30,2025-10-01,revenue_from_operations,Consolidated,98,Broker,https://example.test/preview.pdf,page 3\n")
    event, = read_surprises(file, {"TCS": [EarningsFiling(period, issued, 105, 5,
                                                         "https://example.test/actual.pdf", "page 2", 100)]})
    sessions = [issued, date(2025, 10, 13), date(2025, 10, 14), date(2025, 10, 15)]
    schedule, _, skipped = event_schedule([event], {"TCS": {}}, sessions, 1)
    assert schedule == {sessions[1]: {"TCS"}}
    assert not skipped
    _, _, pending = event_schedule([event], {"TCS": {}}, sessions[:-1], 1)
    assert pending == {"pending_exit": 1}


def test_owner_profit_preview_does_not_use_total_consolidated_profit(tmp_path):
    period, issued = date(2025, 9, 30), date(2025, 10, 10)
    original = EarningsFiling(period, issued, 108, 18, "https://example.test/actual.pdf", "page 2", 105, 14)
    preview = tmp_path / "profit.csv"
    preview.write_text(HEADER + "TCS,2025-09-30,2025-10-09,profit_attributable_to_owners,Consolidated,16,"
                       "Broker,https://example.test/estimate.pdf,page 3\n")
    profit, = read_surprises(preview, {"TCS": [original]}, metric=PROFIT_METRIC)
    assert (profit.reported, profit.fraction) == (14, -.125)
    missing = EarningsFiling(period, issued, 108, 18, "https://example.test/actual.pdf", "page 2", 105)
    with pytest.raises(ValueError, match="profit_attributable_to_owners"):
        read_surprises(preview, {"TCS": [missing]}, metric=PROFIT_METRIC)
    with pytest.raises(ValueError, match="revenue_from_operations"):
        read_surprises(preview, {"TCS": [original]})


def test_combination_limits_the_total_influence_and_preserves_the_baseline():
    period, issued, published = date(2025, 9, 30), date(2025, 10, 10), date(2025, 10, 9)
    original = EarningsFiling(period, issued, 110, 100, "https://example.test/actual.pdf", "page 2", 101, 95)
    revenue = EarningsSurprise("TCS", original, 100, published, "Broker", "https://example.test/preview.pdf", "page 3", METRIC)
    profit = EarningsSurprise("TCS", original, 100, published, "Broker", "https://example.test/preview.pdf", "page 3", PROFIT_METRIC)
    raw = np.array([.40, .30, .30])
    arms = forecast_arms(raw, revenue, date(2025, 10, 13), profit)
    assert np.allclose(arms["price_and_volume"], [.4, .3, .3])
    assert np.allclose(arms["with_revenue_and_profit"], raw)
    assert arms["with_revenue_surprise"][BUY] > raw[BUY] > arms["with_profit_surprise"][BUY]
