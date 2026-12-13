from datetime import date, datetime, timedelta

import numpy as np
import pytest

from scripts.build_minute_sessions import session_rows
from scripts.replay_error_filter import Example, classify, fit_error, minute_inputs, training_pool


def example(i, symbol='ABC', actual=0, *, intraday=True):
    day = date(2023, 1, 1) + timedelta(days=i)
    return Example(day, day + timedelta(days=30), symbol, actual, {}, 0, .45, np.array([.45, .3, .25]),
                   np.array([1., 2.]), np.ones(14) if intraday else None)


def test_intraday_quality_uses_exchange_and_excludes_duplicate_timestamps(tmp_path):
    duckdb = pytest.importorskip('duckdb')
    path = tmp_path / 'ABC_minute.csv'
    start = datetime(2025, 1, 2, 9, 15)
    lines = ['date,open,high,low,close,volume']
    for i in range(375):
        lines.append(f'{start + timedelta(minutes=i)},100,101,99,{100 + i % 2 / 10},10')
    path.write_text('\n'.join(lines) + '\n')
    with duckdb.connect() as con:
        con.execute("CREATE TABLE official AS SELECT DATE '2025-01-02' AS day, 'ABC' AS symbol, 0.0::DOUBLE AS intraday")
        rows = session_rows(con, path)
        assert len(rows) == 1
        assert rows[0][4] == pytest.approx(30 / 375)
        con.execute("UPDATE official SET intraday = 0.02")
        assert session_rows(con, path) == []
        con.execute("UPDATE official SET intraday = 0")
        lines[15] = lines[16]
        path.write_text('\n'.join(lines) + '\n')
        assert session_rows(con, path) == []


def test_minute_features_never_use_issue_day_or_stale_sessions():
    sessions = [date(2024, 1, 1) + timedelta(days=i) for i in range(30)]
    data = {d: [.01, .01, .02, .1, .02, .003] for d in sessions}
    before = minute_inputs(data, sessions, 23)
    assert len(before) == 14
    data[sessions[23]] = [999] * 6
    np.testing.assert_array_equal(before, minute_inputs(data, sessions, 23))
    del data[sessions[22]]
    assert minute_inputs(data, sessions, 23) is None


def test_pool_excludes_offset_and_secondary_and_deduplicates():
    primary = example(0)
    panels = {'primary': [primary], 'next100': [example(0), example(1)], 'earlier': [], 'bridge': [],
              'shifted': [example(2)], 'secondary': [example(3)]}
    result = training_pool(panels)
    assert len(result) == 2 and result[0] is primary


def test_fit_excludes_exit_at_cutoff_and_later():
    pool = [example(i, str(j), j % 3) for i in range(10) for j in range(20)]
    cutoff = example(9).exit
    model, evidence = fit_error(pool, cutoff, 'joint')
    assert model is not None
    assert evidence == {'examples': 180, 'dates': 9, 'latest_exit': example(8).exit.isoformat()}
    altered, _ = fit_error(pool + [example(11, 'future', 1)], cutoff, 'joint')
    for a, b in zip(model, altered):
        np.testing.assert_array_equal(a, b)


def test_filter_adjusts_only_priority_and_preserves_missing_history():
    row = example(0)
    model = np.zeros(28), np.ones(28), np.ones((28, 1))
    action, score = classify(row, 'minutes', model)
    assert action == row.action and score == pytest.approx(.57)
    assert classify(example(1, intraday=False), 'minutes', model) == (row.action, row.score)
    assert classify(row, 'joint', None) == (row.action, row.score)


def test_switch_needs_clear_margin_and_keeps_previous_priority_on_missing_data():
    row = example(0)
    def model(weight):
        change = np.zeros((16, 3))
        change[0] = [-weight, weight, 0.]
        return np.zeros(16), np.ones(16), change
    assert classify(row, 'redecide', model(.09))[0] == row.action
    assert classify(row, 'redecide', model(.11))[0] == 1
    missing = example(1, intraday=False)
    assert classify(missing, 'redecide', model(.11)) == (missing.action, missing.score)
