from datetime import date, timedelta
from types import SimpleNamespace

from scripts.replay_selective_reliability import (
    RANKERS, learned_threshold, retain, retain_with_floor, settled_training,
)


def row(day, symbol, value):
    record = SimpleNamespace(case=SimpleNamespace(issued_on=day, symbol=symbol))
    return record, dict.fromkeys(RANKERS, value)


def test_rolling_threshold_gives_each_previous_issue_date_equal_weight():
    day = date(2025, 1, 1)
    history = [[row(day + timedelta(days=i), str(n), .1 if i < 4 else .9) for n in range(1 if i < 4 else 20)]
               for i in range(5)]
    assert learned_threshold(history)['raw'] == .1


def test_causal_coverage_floor_does_not_count_future_candidates():
    first = date(2025, 1, 1)
    second = first + timedelta(days=21)
    third = second + timedelta(days=21)
    dates = {
        first: {'rows': [row(first, str(i), .9) for i in range(10)], 'thresholds': {'raw': .8}},
        second: {'rows': [row(second, str(i), .4) for i in range(10)], 'thresholds': {'raw': .8}},
        third: {'rows': [row(third, str(i), .4) for i in range(10)], 'thresholds': {'raw': .8}},
    }
    issued = retain_with_floor(dates, 'raw')
    assert [r.case.issued_on for r, _ in issued] == [first] * 5 + [third]
    assert len(retain(dates, 'raw', None)) == 5
    assert len(issued) == 6
    assert [pair[0].case.issued_on for pair in retain_with_floor({first: dates[first]}, 'raw')] == [first] * 5


def test_training_waits_until_after_an_outcome_settles():
    cutoff = date(2026, 1, 1)
    before = SimpleNamespace(case=SimpleNamespace(issued_on=cutoff - timedelta(days=24),
                                                  settled_on=cutoff - timedelta(days=1)))
    on_cutoff = SimpleNamespace(case=SimpleNamespace(issued_on=cutoff - timedelta(days=21), settled_on=cutoff))
    assert settled_training([before, on_cutoff], cutoff) == [before]
