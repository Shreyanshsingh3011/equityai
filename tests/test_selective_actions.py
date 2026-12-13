from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from alpha import signal_selective_actions as m
from scripts.replay_selective_actions import evaluate


def panel():
    rng = np.random.default_rng(111)
    days = tuple(date(2021, 1, 1)+timedelta(days=i) for i in range(230))
    return SimpleNamespace(sessions=days, log_prices=rng.normal(0, .02, (230, 120)).cumsum(axis=0),
                           turnover=np.exp(rng.normal(size=(230, 120))))


def test_snapshot_features_cannot_change_when_future_returns_change():
    p = panel()
    snap = m.snapshot(p, 126)
    p.log_prices[127:] = np.nan
    p.turnover[127:] = 10.
    other = m.snapshot(p, 126)
    np.testing.assert_array_equal(snap.market, other.market)
    np.testing.assert_array_equal(snap.features, other.features)
    assert m.snapshot(p, 125) is None


@pytest.mark.parametrize('hz', m.HORIZONS)
def test_labels_use_next_close_and_exact_band(hz):
    p = panel()
    snap = m.snapshot(p, 126)
    end = 127 + m.HORIZONS[hz]
    band = m.HOLD_BAND_PCT[hz]/100
    p.log_prices[127] = 1.
    p.log_prices[end] = 1. + np.log1p(band)
    p.log_prices[end, snap.columns[:3]] = 1. + np.log1p([band+.001, -band-.001, -band])
    b = m.targets(p, 126, snap, hz)
    assert b.exit == p.sessions[end]
    assert [m.ACTIONS[i] for i in b.labels.argmax(axis=1)[:4]] == ['buy', 'sell', 'hold', 'hold']
    assert m.targets(p, 220, snap, hz) is None


def test_training_excludes_exit_on_fit_day():
    day = date(2024, 1, 1)
    with pytest.raises(ValueError, match='Insufficient'):
        m.fit([SimpleNamespace(exit=day)]*90, day)


def test_ties_are_not_hold_and_missing_quotes_stay_in_denominator():
    pred = m.decisions(['A', 'B'], np.array([[.5, .5, 0.], [.8, .1, .1]]))
    assert pred['A']['prediction'] is None
    rows = {m.FIRST_TEST: (date(2025, 2, 1), {'stock': pred}, {'A': 'hold', 'B': None}, {})}
    s = evaluate(rows, 'stock', 'fifth', False)
    assert (s['eligible'], s['unresolved'], s['calls'], s['correct']) == (2, 1, 1, 0)
    assert s['accuracy'] == 0 and s['coverage'] == 50 and not s['above70']


def test_shortlist_only_reranks_prior_decisions():
    def item(verb, score):
        return dict(suggestion=verb, prediction=verb, scores={verb: score})
    old = {'AAA': item('sell', .51), 'BBB': item('buy', .5), 'CCC': item(None, .99)}
    new = {'AAA': item('sell', .25), 'BBB': item('buy', .6)}
    assert m.shortlist(old, new, 5, use_pool=False) == {'AAA': 'sell'}
    assert m.shortlist(old, new, 5) == {'BBB': 'buy'}
    assert m.shortlist(old, new, 15) == {'AAA': 'sell', 'BBB': 'buy'}


def test_diversity_cannot_invent_a_class():
    scores = m.decisions(list('ABCDEFGHIJK'), np.tile([.7, .2, .1], (11, 1)))
    assert m.issue(scores, 'diverse') == {'A': 'buy', 'B': 'buy', 'C': 'buy'}
    with pytest.raises(ValueError):
        m.decisions(['bad'], np.array([[np.nan, .1, .3]]))


def test_seventy_must_be_exceeded_before_rounding():
    predictions = m.decisions(list('ABCDEFGHIJ'), np.tile([.7, .2, .1], (10, 1)))
    actual = {s: 'buy' if i < 7 else 'sell' for i, s in enumerate(predictions)}
    rows = {m.FIRST_TEST: (date(2025, 2, 1), {'stock': predictions}, actual, {})}
    assert not evaluate(rows, 'stock', 'all', False)['above70']
    actual['H'] = 'buy'
    assert evaluate(rows, 'stock', 'all', False)['above70']


def test_paired_check_is_identical_for_unchanged_choices():
    from scripts.replay_selective_actions import VERIFY, paired_check

    panels = {}
    for i, k in enumerate(VERIFY):
        day = m.FIRST_TEST + timedelta(days=i)
        p = m.decisions(['A'], np.array([[.8, .1, .1]]))
        old = {'A': dict(p['A'], suggestion='buy')}
        panels[k] = {day: (day+timedelta(days=50), {'stock': p}, {'A': 'buy'}, old)}
    for result in paired_check(panels, 'swing'):
        assert result['lower_pp'] == result['lift_pp'] == result['upper_pp'] == 0


def test_snapshot_rejects_future_or_mixed_horizons():
    from scripts.shortlist_stock_actions import ORIGINAL, shortlist_snapshot

    with pytest.raises(ValueError):
        shortlist_snapshot(dict(policy=ORIGINAL, as_of='9999-12-31', horizons={}), None)
    with pytest.raises(ValueError):
        shortlist_snapshot(dict(policy=ORIGINAL, as_of='2025-01-01', horizons={'swing': {}}), None)
