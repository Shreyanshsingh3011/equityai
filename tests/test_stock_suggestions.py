from datetime import date

import pytest

from alpha.signal_probabilities import BLEND_MODEL
from alpha.signal_suggestions import suggest
from scripts.predict_stock_actions import predict


def values(buy, sell, hold):
    return dict(buy=buy, sell=sell, hold=hold)


def models(p):
    return {BLEND_MODEL: p, 'return_distribution': p, 'two_stage': p,
            'settled_frequency': values(1/3, 1/3, 1/3)}


@pytest.mark.parametrize('hz', ['swing', 'long_term'])
@pytest.mark.parametrize('action', ['buy', 'sell', 'hold'])
def test_each_suggestion_requires_agreement(hz, action):
    p = {a: .8 if a == action else .1 for a in ('buy', 'sell', 'hold')}
    decision = suggest(hz, models(p))
    assert decision['prediction'] == decision['suggestion'] == action
    assert sum(decision['decision_scores'].values()) == pytest.approx(1.)


def test_no_suggestion_is_distinct_from_hold():
    forecast = models(values(.7, .2, .1))
    forecast['two_stage'] = values(.2, .6, .2)
    decision = suggest('swing', forecast)
    assert decision['prediction'] == 'buy'
    assert decision['suggestion'] is None and decision['reason'] == 'models_disagree'
    assert suggest('long_term', models(values(.41, .40, .19)))['reason'] == 'small_margin'
    assert suggest('long_term', models(values(.4, .4, .2)))['prediction'] is None


def test_balance_changes_decision_without_relabelling_model_scores():
    forecast = models(values(.50, .20, .30))
    forecast['settled_frequency'] = values(.65, .25, .10)
    swing, long_term = [suggest(k, forecast) for k in ('swing', 'long_term')]
    assert swing['suggestion'] == 'hold' and long_term['suggestion'] == 'buy'
    assert swing['scores'] == long_term['scores']


@pytest.mark.parametrize('problem', [values(.9, .2, .2), values(float('nan'), .5, .5),
                                     values(-.1, .6, .5), {'buy': 1.}])
def test_invalid_models_never_issue_actions(problem):
    with pytest.raises(ValueError):
        suggest('swing', models(problem))


def test_missing_or_future_session_fails_before_forecast(tmp_path):
    path = tmp_path/'prices.csv'
    path.write_text('date,symbol,adjusted_close\n2024-12-31,TEST,100\n')
    with pytest.raises(ValueError, match='market sessions'):
        predict(path, 'test', date(2025, 1, 1))
    with pytest.raises(ValueError, match='nonfuture'):
        predict(path, 'test', date.max)
