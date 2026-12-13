from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from scripts import regime_specialists as spec
from scripts import replay_regime_specialists as replay
from scripts.replay_liquidity_pool import Panel


def fixture():
    rng = np.random.default_rng(22)
    shape = (220, 151)
    sessions = tuple(date(2025, 1, 1) + timedelta(days=i) for i in range(shape[0]))
    names = tuple(f'S{i:03}' for i in range(shape[1]))
    prices = rng.normal(0, .01, size=shape).cumsum(axis=0)
    tape = np.stack([rng.uniform(1, 100, size=shape), rng.normal(0, .01, size=shape),
                     rng.uniform(-1, 1, size=shape)], axis=-1)
    panel = Panel(sessions, names, prices, np.exp(rng.normal(size=shape)), np.zeros(len(sessions)))
    return panel, tape, np.arange(shape[1]) >= 120


def test_issue_and_future_tape_are_excluded():
    panel, tape, held = fixture()
    original = spec.section(panel, tape, held, 130)
    panel.log_prices[130:] += 7.
    panel.turnover[130:] *= 100
    tape[130:] = np.nan
    later = spec.section(panel, tape, held, 130)
    np.testing.assert_array_equal(original.columns, later.columns)
    np.testing.assert_allclose(original.x, later.x)
    np.testing.assert_allclose(original.market, later.market)
    assert spec.section(panel, tape, held, 126) is None


def test_reserved_names_cannot_affect_training_or_peer_inputs():
    panel, tape, held = fixture()
    s = spec.section(panel, tape, held, 130)
    assert not held[s.columns[s.train]].any()
    assert held[s.columns[s.check]].all()
    panel.log_prices[:, held] = np.sin(panel.log_prices[:, held] * 40)
    panel.turnover[:, held] *= 1000
    tape[:, held] = np.nan
    other = spec.section(panel, tape, held, 130)
    np.testing.assert_allclose(s.x[s.train], other.x[other.train])
    np.testing.assert_allclose(s.market, other.market)
    assert np.isfinite(other.x).all()
    assert spec.reserved('14') and not spec.reserved('15')


def test_labels_use_next_close_and_strict_hold_band():
    panel, tape, held = fixture()
    s = spec.section(panel, tape, held, 130)
    panel.log_prices[130] = 5.
    panel.log_prices[131] = 0.
    panel.log_prices[151] = np.log1p(.02)
    panel.log_prices[151, s.columns[s.train[:2]]] = np.log1p([.021, -.021])
    batch = spec.training_batch(panel, 130, s, 'swing')
    assert batch.exit == panel.sessions[151]
    assert [spec.ACTIONS[i] for i in batch.y[:3].argmax(axis=1)] == ['buy', 'sell', 'hold']


def test_each_fit_is_purged_and_probabilities_are_finite():
    pytest.importorskip('sklearn')
    from threadpoolctl import threadpool_limits

    cutoff = spec.quarter(date(2025, 6, 4))
    assert cutoff == date(2025, 4, 1)
    rng = np.random.default_rng(5)
    x = rng.normal(size=(100, 3))
    y = np.eye(3)[rng.integers(0, 3, 100)]
    batches = [spec.Batch(cutoff - timedelta(days=80+i), cutoff - timedelta(days=i),
                          np.ones(2), x, y) for i in range(41)]
    assert spec.fit(batches[:-1], cutoff)[0] is None
    with threadpool_limits(limits=1):
        model, stats = spec.fit(batches, cutoff)
        assert stats == dict(dates=40, observations=4000, latest_exit='2025-03-31')
        snap = SimpleNamespace(x=x, market=np.ones(2))
        for output in spec.predict(snap, model):
            assert (output > 0).all()
            np.testing.assert_allclose(output.sum(axis=1), 1.)


def test_reservation_uses_non_overlapping_returns_and_charges_unresolved_calls():
    panel, tape, held = fixture()
    dates = sorted(replay.challenge_dates(panel.sessions, 20))
    assert dates[0] == 0 and all(b-a == 21 for a, b in zip(dates, dates[1:]))
    s = spec.section(panel, tape, held, 130)
    choices = np.tile(np.eye(3)[spec.ACTIONS.index('buy')], (len(s.columns), 1))
    panel.log_prices[151] = panel.log_prices[131] + .2
    panel.log_prices[151, s.columns[s.check[0]]] = np.nan
    results = replay.reserved_result(panel, s, [choices]*3, 130, 'swing')
    for value in results.values():
        assert value['calls'] == 7 and value['eligible'] == 31
        assert value['correct'] == 6 and value['missing'] == 1


def test_decision_and_coverage_comparisons_are_separate():
    r = SimpleNamespace(action=0, prior=np.array([.7, .2, .1]))
    assert set(replay.variants(r, .4, None).values()) == {(0, .4)}
    prediction = (np.array([.1, .8, .1]),)*3
    opts = replay.variants(r, .4, prediction)
    assert opts['rank_only'][0] == r.action
    assert opts['specialists'] == (1, .4)
    day = date(2025, 7, 1)
    controls = dict.fromkeys(replay.base.BASELINES, 0)
    day_rows = {day: [(str(j), opts, controls, 1, True) for j in range(5)]}
    score = replay.evaluate(day_rows, 'specialists', 5, {day: 1})
    assert score['above_90_at_20'] and score['same_stock_prior'] == 0
    assert score['changed'] == 1 and score['correct'] == 1
    assert not replay.evaluate(day_rows, 'specialists', 6, {day: 1})['above_90_at_20']


def test_tape_excludes_duplicates_and_nonmembers(tmp_path):
    duckdb = pytest.importorskip('duckdb')
    panel, _, _ = fixture()
    path = tmp_path / 'quotes.parquet'
    with duckdb.connect() as con:
        con.execute("""COPY (SELECT DATE '2025-01-01' AS date, 'EQ' AS series, 'INE123456789' AS isin,
                       120 AS adj_close, 400 AS turnover, 8 AS trades, 100 AS low, 125 AS high,
                       120 AS close, 110 AS open, symbol
                       FROM (VALUES ('S001'), ('S002'), ('S002'), ('S001Z'), ('Z')) AS t(symbol))
                       TO ? (FORMAT PARQUET)""", [str(path)])
    tape = spec.tape_inputs(panel, [path])
    np.testing.assert_allclose(tape[0, 1], [8., np.log(120 / 110), .6], rtol=1e-6)
    assert np.isfinite(tape).sum() == 3
