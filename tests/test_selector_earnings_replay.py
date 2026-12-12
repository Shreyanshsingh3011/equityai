from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np

from scripts.paper_earnings_trial import score_earnings
from scripts.replay_selector_earnings import evidence_weights, fresh_record, make_arms


def test_event_starts_after_the_release_date_and_expires_after_twenty_sessions():
    start = date(2026, 1, 1)
    sessions = [start + timedelta(days=i) for i in range(25)]
    event = SimpleNamespace(announced=sessions[2])

    assert fresh_record([event], sessions, 2) is None
    assert fresh_record([event], sessions, 3) is event
    assert fresh_record([event], sessions, 22) is event
    assert fresh_record([event], sessions, 23) is None


def test_unavailable_profit_does_not_create_a_combined_forecast():
    base = np.array([.4, .4, .2])
    weights = {'revenue': evidence_weights(.01, .01)}
    arms = make_arms(base, weights)

    assert set(arms) == {'revenue'}
    assert arms['revenue'][0] > base[0]
    np.testing.assert_allclose(arms['revenue'].sum(), 1)


def test_forward_challenger_and_baselines_use_the_same_event_and_window():
    origin = date(2026, 1, 1)
    sessions = [origin + timedelta(days=i) for i in range(24)]
    call = {'selector': 'buy', 'always_buy': 'buy', 'momentum': 'hold',
            'arms': {'revenue': {'action': 'sell'}}}
    no_event = {**call, 'arms': {}}
    policies = {'horizons': {'swing': 20}, 'hold_band_pct': {'swing': 2}, 'minimum_lift': .03}
    batches = [{'issued_on': sessions[i].isoformat(), 'horizons': {'swing': {'A': call, 'B': no_event}}}
               for i in (0, 1)]
    closes = {'A': {sessions[1]: 100, sessions[21]: 90}, 'B': {sessions[1]: 100, sessions[21]: 110}}

    report = score_earnings(policies, batches, closes, sessions)['swing']['revenue']

    assert report['matched_calls'] == 1
    assert report['settled_windows'] == 1
    assert report['accuracy_pct'] == 100
    assert report['recall_pct']['sell'] == 100
    assert report['baseline_pct'] == {'selector': 0, 'always_buy': 0, 'momentum': 0}
    assert not report['first_milestone_met']
