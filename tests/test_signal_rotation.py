import csv
import gzip
import json
from datetime import date, datetime, timedelta

import numpy as np
import pytest

from alpha import signal_rotation as m
from scripts import replay_rotation as replay
from scripts.build_rotation_indices import IST, decode


def levels():
    x = np.random.default_rng(8).normal(0, .01, (1120, len(m.INDEX_NAMES)))
    return np.exp(x.cumsum(axis=0))*100


def test_history_uses_only_observed_closes():
    x = levels()
    before = m.context(x, 150)
    x[151:] *= 17
    for left, right in zip(before, m.context(x, 150), strict=True):
        np.testing.assert_array_equal(left, right)
    x[125, 2] = np.nan
    with pytest.raises(ValueError):
        m.context(x, 150)


def test_market_fit_does_not_use_post_cutoff_prices():
    x = levels()
    days = [date(2020, 1, 1)+timedelta(days=i) for i in range(len(x))]
    cutoff = days[950]
    fit = m.fit_context(days, x.copy(), 'long_term', cutoff)
    # Last eligible training issue is determined by the exit, not the entry.
    changed = x.copy()
    changed[950:960] *= 4
    other = m.fit_context(days, changed, 'long_term', cutoff)
    for a, b in zip(fit(1100), other(1100), strict=True):
        np.testing.assert_array_equal(a, b)
    with pytest.raises(ValueError):
        fit(949)
    with pytest.raises(ValueError):
        m.fit_context(days, x, 'swing', date(2026, 1, 1))


@pytest.mark.parametrize('hz', ('swing', 'long_term'))
def test_targets_are_from_next_close_with_sector_relative_returns(hz):
    x = np.full_like(levels(), 100.)
    x[10, :] = 150.
    x[11 + m.HORIZONS[hz], 0] = 100 + m.HOLD_BAND_PCT[hz]
    x[11 + m.HORIZONS[hz], 4] = 109.
    market, sector = m.outcome(x, 10, hz)
    assert market[m.HOLD] == 1 and sector.sum() == sector[0] == 1


def test_sector_requires_consistency_across_halves():
    rng = np.random.default_rng(12)
    stock = rng.normal(0, .01, 126)
    market = rng.normal(0, .01, 126)
    closes = np.exp(np.r_[0., stock.cumsum()])
    sectors = stock[:, None].copy()
    assert m.exposure(closes, market, sectors)[1] == 0
    sectors[63:] *= -1
    assert m.exposure(closes, market, sectors)[1] is None


def test_error_model_excludes_unsettled_labels_and_repeated_dates():
    info = m.Evidence('ABC', 'hold', None, .4, 0., 0., np.ones(3))
    start = date(2024, 1, 1)
    blocks = [(start+timedelta(days=i), start+timedelta(days=i+40), [(info, 'hold')]) for i in range(20)]
    excluded = (date(2024, 12, 1), m.FREEZE, [(info, 'sell')])
    predict, audit = m.fit_errors(blocks+[excluded])
    assert audit == dict(training_dates=20, training_calls=20)
    assert predict(info.features) == pytest.approx(.6)
    with pytest.raises(ValueError):
        m.fit_errors(blocks+[blocks[0]])


def test_prior_combination_uses_symbol_scores_and_ties_break_by_name():
    stock = {'A': {'scores': {'buy': .4}}, 'B': {'scores': {'buy': .8}}}
    issued = [m.Evidence(s, 'buy', None, .5, 0, 0, np.ones(3)) for s in ('B', 'A')]
    scores = m.rank(issued, stock, lambda x: 0.)
    assert m.choose(scores, 1, 'previous') == ['B']
    assert m.choose(scores, 1, 'raw') == ['A']
    with pytest.raises(ValueError):
        m.choose(scores, 3, 'combined')


def test_indian_trading_day_and_delta_direction(tmp_path):
    path = tmp_path/'test.gzip'
    stamp = int(datetime(2025, 1, 3, tzinfo=IST).timestamp()*1000)
    data = [[stamp, 86400000], [1, 2], [1, 2], [1, 2], [12105, -45], [0, 0]]
    with gzip.open(path, 'wt') as f:
        json.dump(data, f)
    assert list(decode(path, 2025)) == [(date(2025, 1, 3), 121.05), (date(2025, 1, 2), 121.50)]
    with pytest.raises(ValueError):
        list(decode(path, 2026))


def test_report_reproduces_all_prior_controls_and_equal_budgets():
    with (replay.ROOT/'docs/rotation-results.csv').open() as f:
        rows = list(csv.DictReader(f))
    budgets = {}
    for r in rows:
        for k in ('eligible', 'calls', 'correct', 'buy', 'sell', 'hold', 'buy_hits', 'sell_hits', 'hold_hits'):
            r[k] = int(r[k])
        assert r['calls'] == budgets.setdefault((r['horizon'], r['panel']), r['calls'])
        assert r['correct'] == sum(r[a+'_hits'] for a in m.ACTIONS)
        assert r['calls'] == sum(r[a] for a in m.ACTIONS)
    replay.validate_controls(rows)
