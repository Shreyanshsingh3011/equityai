from datetime import date, timedelta
from types import SimpleNamespace
from zipfile import ZipFile

import numpy as np
import pytest

from scripts import build_option_wings as wings
from scripts import replay_buy_ranking as buy


def test_old_and_new_exchanges_use_the_same_features_and_reject_bad_dates(tmp_path):
    legacy = tmp_path/'2023-04-10.zip'
    current = tmp_path/'2025-04-10.zip'
    with ZipFile(legacy, 'w') as f:
        f.writestr('one.csv', '''TIMESTAMP,INSTRUMENT,SYMBOL,EXPIRY_DT,OPTION_TYP,STRIKE_PR,CLOSE,CONTRACTS,OPEN_INT,CHG_IN_OI
10-APR-2023,FUTSTK,A,27-Apr-2023,XX,0,100,100,100,1
10-APR-2023,OPTSTK,A,27-Apr-2023,CE,105,2,100,80,5
10-APR-2023,OPTSTK,A,27-Apr-2023,PE,95,1,50,50,10
''')
    with ZipFile(current, 'w') as f:
        f.writestr('one.csv', '''TradDt,FinInstrmTp,TckrSymb,XpryDt,OptnTp,StrkPric,ClsPric,TtlTradgVol,OpnIntrst,ChngInOpnIntrst
2025-04-10,STF,A,2025-04-27,,,100,100,100,1
2025-04-10,STO,A,2025-04-27,CE,105,2,100,80,5
2025-04-10,STO,A,2025-04-27,PE,95,1,50,50,10
2025-04-10,STO,A,2025-04-27,PE,99,9,0,100,10
2025-04-10,STO,A,2025-04-11,CE,105,1,100,500,9
''')
    expected = wings.extract(legacy)
    assert expected == wings.extract(current)
    assert expected['A'][1] == pytest.approx(1/3)
    assert expected['A'][7] == 1
    with pytest.raises(ValueError, match='mismatch'):
        wings.extract(legacy.rename(tmp_path/'2023-04-11.zip'))


def test_only_traded_out_of_money_strikes():
    assert wings.wing_summary([('PE', 110, 1, 4, 5, 0)], 100, 20) is None
    values = wings.wing_summary([('CE', 105, 1, 4, 5, 0)], 100, 20)
    assert values[7] == values[4] == 0 and values[1] == 1


def test_pair_loss_equals_explicit_pairs():
    x = np.arange(20).reshape(5, 4) / 10
    hits = np.array([True, False, True, False, True])
    pairs = np.stack([a-b for a in x[hits] for b in x[~hits]])
    gram, mean = buy.pair_moments(x, hits)
    np.testing.assert_allclose(gram, pairs.T @ pairs / len(pairs))
    np.testing.assert_allclose(mean, pairs.mean(axis=0), atol=1e-12)


def test_fit_uses_only_prior_month_settlements():
    month = date(2024, 2, 1)
    batches = [buy.PairBatch(month - timedelta(days=30+i), month - timedelta(days=i),
                             np.eye(9), np.ones(9), 10) for i in range(25)]
    assert buy.fit(batches[:-1], month)[0] is None
    weights, info = buy.fit(batches, month)
    assert info == dict(dates=24, pairs=240, latest_exit='2024-01-31')
    assert [len(w) for w in weights] == [8, 9]


def test_issue_day_and_later_data_cannot_change_features():
    rng = np.random.default_rng(1)
    panel = SimpleNamespace(log_prices=rng.normal(size=(160, 50)), turnover=rng.uniform(1, 2, size=(160, 50)))
    columns = {str(i): i for i in range(50)}
    report = {s: rng.normal(size=len(wings.FIELDS)) for s in columns}
    x = buy.design(panel, 140, columns, report)[2]
    panel.log_prices[140:] = 33
    panel.turnover[140:] = 1000
    np.testing.assert_array_equal(x, buy.design(panel, 140, columns, report)[2])


def test_adaptive_budget_is_causal_and_can_abstain_after_strong_dates():
    history = [[.45]*10]*4
    assert buy.adaptive_count(history, [.9]*10, 0, 0) == 5
    assert buy.adaptive_count(history, [.1]*10, 10, 5) == 0
    assert buy.adaptive_count(history, [.1]*10, 20, 5) == 1
    assert buy.adaptive_count([], [.9]*11, 0, 0) == 3


def test_feasibility_is_measured_after_selection_and_includes_skipped_days():
    days = [date(2025, 1, 1), date(2025, 2, 1)]
    def block(actual):
        return [buy.Candidate(str(i), a, buy.base.BUY, -i, {'prior_buy': -i}, True)
                for i, a in enumerate(actual)]
    groups = {days[0]: block([1, 2, 0]), days[1]: block([0, 0])}
    result = buy.measure(groups, {days[0]: 2}, 'prior_buy', 'inherited')
    assert (result['correct'], result['downside'], result['ceiling'], result['available']) == (0, 1, 1, 3)
    assert result['eligible'] == 5 and result['dates'] == 1


def test_strict_target_requires_coverage_and_one_more_than_ninety_percent():
    def score(n, total):
        return buy.summary({'day': dict(correct=n, calls=10, eligible=total)})
    assert not score(9, 50)['above_90_at_20']
    assert score(10, 50)['above_90_at_20']
    assert not score(10, 51)['above_90_at_20']
