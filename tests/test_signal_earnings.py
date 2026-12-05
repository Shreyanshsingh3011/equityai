from datetime import date, timedelta

import pytest

from alpha.signal_earnings import EarningsFiling, earnings_event_inputs, earnings_snapshot, read_earnings, walk_forward_earnings
from alpha.signal_parameter_model import ParameterCall


def test_earnings_use_publication_date_and_latest_known_revision():
    prior = EarningsFiling(date(2024, 6, 30), date(2024, 7, 15), 100, -5)
    original = EarningsFiling(date(2025, 6, 30), date(2025, 7, 20), 120, 10)
    revised = EarningsFiling(date(2025, 6, 30), date(2025, 8, 1), 115, 4)
    filings = [prior, original, revised]
    assert earnings_snapshot(filings, original.announced) == (None, {})
    source, inputs = earnings_snapshot(filings, revised.announced)
    assert source == original
    assert inputs["filing_income_growth_yoy"] == pytest.approx(.20)
    assert inputs["filing_profit_change_to_prior_income"] == pytest.approx(.15)
    assert inputs["filing_margin_change_yoy"] == pytest.approx(10 / 120 + .05)
    assert earnings_snapshot(filings, date(2025, 8, 4))[0] == revised
    assert earnings_snapshot(filings, date(2025, 12, 31)) == (None, {})


def test_filing_reader_excludes_standalone_and_rejects_ambiguous_same_date(tmp_path):
    path = tmp_path / "filings.csv"
    header = "symbol,period_end,announce_date,consolidated,total_income_cr,pat_cr\n"
    rows = (
        "TCS,2025-06-30,2025-07-15,Non-Consolidated,10,1\n"
        "TCS,2025-06-30,2025-07-15,Consolidated,20,2\n"
    )
    path.write_text(header + rows)
    assert read_earnings(path)["TCS"][0].total_income == 20
    path.write_text(header + rows + "TCS,2025-06-30,2025-07-15,Consolidated,25,2\n")
    with pytest.raises(ValueError, match="Conflicting same-day"):
        read_earnings(path)


def test_matched_training_waits_until_a_whole_new_month(monkeypatch):
    def call(issue, settlement):
        return ParameterCall(issue, settlement, "mixed", 0, {"price_factor": 1}, {"filing_age_days": 20})

    earlier = call(date(2025, 5, 1), date(2025, 7, 1))
    july = call(date(2025, 7, 13), date(2025, 8, 14))
    august = call(date(2025, 8, 20), date(2025, 9, 21))
    samples = []

    def check_training(rows, inputs, band):
        samples.append(list(rows))
        return None

    monkeypatch.setattr("alpha.signal_earnings.training_design", check_training)
    result = walk_forward_earnings([july, august], [earlier], 2.0)
    assert samples == [[], [earlier]]
    assert result["matched"]["calls"] == 0


def test_event_prices_use_completed_closes_and_exclude_issuer_from_peers():
    days = [date(2025, 7, 14) + timedelta(days=offset) for offset in range(5)]
    filing = EarningsFiling(date(2025, 6, 30), days[1], 100, 10)
    prices = {
        "TCS": dict(zip(days, [100, 170, 110, 115, 126])),
        "INFY": dict(zip(days, [100, 132, 105, 106, 109])),
        "TECHM": dict(zip(days, [100, 145, 103, 106, 110])),
        "HCLTECH": {days[2]: 110},
    }
    benchmark = dict(zip(days, [100, 107, 102, 104, 106]))
    assert earnings_event_inputs(filing, "TCS", prices, benchmark, days, days[1]) == {}
    early = earnings_event_inputs(filing, "TCS", prices, benchmark, days, days[2])
    assert early == pytest.approx({
        "event_market_relative_reaction": .08,
        "event_sector_peer_relative_reaction": .06,
    })
    later = earnings_event_inputs(filing, "TCS", prices, benchmark, days, days[4])
    assert later["event_market_relative_follow_through"] == pytest.approx(126 / 110 - 106 / 102)
    del prices["TCS"][days[2]]
    assert earnings_event_inputs(filing, "TCS", prices, benchmark, days, days[4]) == {}


def test_verified_source_replaces_only_the_matching_publication(tmp_path):
    header = "symbol,period_end,announce_date,consolidated,total_income_cr,pat_cr,source_url,source_locator\n"
    original = tmp_path / "original.csv"
    original.write_text(header + "INFY,2025-06-30,2025-07-23,Consolidated,80,,,\n"
                        "INFY,2025-06-30,2025-08-01,Consolidated,120,8,,\n")
    verified = tmp_path / "verified.csv"
    verified.write_text(header + "INFY,2025-06-30,2025-07-23,Consolidated,100,10,https://www.infosys.com/filing.pdf,Page 13\n")
    first, revision = read_earnings(original, verified=verified)["INFY"]
    assert (first.total_income, first.profit, first.source_locator) == (100, 10, "Page 13")
    assert (revision.announced.day, revision.total_income) == (1, 120)
    verified.write_text(header + "INFY,2025-06-30,2025-07-23,Consolidated,100,10,,\n")
    with pytest.raises(ValueError, match="complete source evidence"):
        read_earnings(original, verified=verified)
