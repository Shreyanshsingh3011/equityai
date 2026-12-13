from datetime import date

import numpy as np
import pytest

from scripts import build_peer_cohort
from scripts import replay_combined_buys as combo
from scripts.replay_combined_buys import base, buy


def test_training_uses_unique_settled_examples_only():
    def row(panel, symbol, end='2024-12-31'):
        return dict(day='2024-10-01', exit=end, symbol=symbol, panel=panel)

    primary = row('primary', 'A')
    rows = [row('next100', 'A'), primary, row('primary', 'B', '2025-01-01'),
            row('final03', 'C'), row('new12', 'D'), row('secondary', 'E'), row('broad', 'F')]
    assert combo.training(rows, base.FINAL_FROM) == {'2024-10-01': [primary]}
    with pytest.raises(ValueError):
        combo.training(rows, date(2026, 1, 1))


def test_timing_is_shared_and_cannot_change_within_date_rank():
    x = np.zeros((3, 20))
    x[:, 0] = [.45, .4, .3]
    score = combo.score(x, (lambda z: np.array([[-.2, 0], [.2, 0], [0, 0]]),
                            lambda z: np.array([.7, -.2])))
    assert np.allclose(score['timing_only'] - score['prior_buy'], .1)
    assert np.allclose(score['joint'] - score['stock_only'], .1)
    assert score['prior_buy'].argmax() == 0
    assert score['joint'].argmax() == 1


def test_warm_history_and_abstention_do_not_use_current_outcomes():
    day = base.FINAL_FROM
    block = [buy.Candidate('A', base.BUY, 0, 0., {'joint': .71}, False),
             buy.Candidate('B', base.SELL, 0, 0., {'joint': .80}, False)]
    assert combo.selective_counts({day: block}, [[.7]]*4, 99) == {day: 2}
    assert combo.selective_counts({day: block}, [[.8]]*4, 99) == {day: 0}
    assert combo.selective_counts({day: block}, [], 99) == {day: 0}


def test_matched_budget_and_losses_are_audited_even_when_confident_arm_abstains():
    d = base.FINAL_FROM
    block = [buy.Candidate(str(i), base.SELL if i == 0 else base.BUY, 0, 0.,
                           {k: -i if k == 'prior_buy' else i for k in combo.ARMS}, False)
             for i in range(10)]
    s = combo.evaluate({d: block}, {(d, str(i)): -.04 if i == 0 else .08 for i in range(10)})
    assert s['prior_buy/adaptive']['negative'] == s['prior_buy/adaptive']['downside'] == 1
    assert s['joint/matched']['calls'] == s['prior_buy/adaptive']['calls'] == 2
    assert s['joint/matched']['correct'] == 2
    assert s['joint/above_p99']['accuracy_pct'] is None
    assert not s['joint/above_p99']['above_90_at_20']


def test_fixed_sample_fit_stable_with_flat_features():
    data = {i: [dict(x=[.4, .3]+[0.]*14, actual=label) for label in (0, 1, 2)] for i in range(16)}
    models = combo.fit(data)
    assert np.isfinite(combo.score(np.zeros((4, 16)), models)['joint']).all()


def test_cohort_offset_is_restricted(tmp_path):
    with pytest.raises(ValueError):
        build_peer_cohort.build(tmp_path, tmp_path/'x.csv', offset=57)


def test_features_are_unchanged_if_only_future_outcomes_change():
    from types import SimpleNamespace

    from scripts.build_combined_inputs import pack

    r = SimpleNamespace(day=date(2025, 1, 1), exit=date(2025, 2, 1), symbol='X', actual=0,
                        prior=np.array([.5, .2, .3]), intraday=None, core=np.arange(19))
    source = dict.fromkeys(('selector', 'two_stage', 'return_distribution', 'settled_frequency', 'momentum'),
                           r.prior)
    args = ('primary', r, source, np.ones((3, 3))/3, None, None, None, None, None, None, None)
    win = pack(*args, .1)
    r.actual = 1
    loss = pack(*args, -.1)
    assert win['x'] == loss['x']
    assert win['present'] == loss['present'] == [False]*5
    assert win['x'][:3] == pytest.approx([.5, .2, .3])
    assert win['actual'] != loss['actual']


def test_future_labels_cannot_change_frozen_estimates():
    rows = [dict(panel='primary', day=f'{y}-{m:02d}-01', exit=f'{y}-{m:02d}-26',
                 x=[.45, .2, .35]+[.1*m]*17, symbol=str(i), actual=(m+i) % 3)
            for y in (2023, 2024, 2025) for m in range(1, 13) for i in range(3)]
    def estimate():
        models = combo.fit(combo.training(rows, base.FINAL_FROM))
        return combo.score(np.ones((4, 20)), models)['joint']
    before = estimate()
    for r in rows:
        if r['day'] >= '2025':
            r['actual'] = 1
    np.testing.assert_array_equal(before, estimate())
