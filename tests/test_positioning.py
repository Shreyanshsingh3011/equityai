from datetime import date, timedelta
from zipfile import ZipFile

import numpy as np
import pytest

from scripts.build_positioning_inputs import MARKET, STOCK, archive_url, dated, market_vector, read_bhav
from scripts.replay_positioning import Observation, fit, predictions, settled


def test_cash_and_positions_exclude_unavailable_dates():
    days = [date(2023, 2, 1) + timedelta(days=i) for i in range(140)]
    positions = {d: [i / 100] * 5 for i, d in enumerate(days)}
    foreign = {d: i for i, d in enumerate(days)}
    domestic = foreign.copy()
    inputs = (positions, foreign, domestic)
    original = market_vector(inputs, days, 135)
    assert original.shape == (len(MARKET),)
    positions[days[135]] = [99.] * 5
    foreign[days[135]] = -1e9
    domestic.update({d: -1e9 for d in days[133:]})
    np.testing.assert_array_equal(original, market_vector(inputs, days, 135))
    del positions[days[134]]
    assert market_vector(inputs, days, 135) is None


def test_duplicate_flow_dates_fail_closed():
    with pytest.raises(ValueError, match='Duplicate'):
        dated([('2025-01-01', 5), ('2025-01-01', 9)])


def test_exchange_layouts_and_contract_expiry(tmp_path):
    day = date(2025, 3, 26)
    assert '20250326' in archive_url(day)
    assert 'fo27MAR2023' in archive_url(date(2023, 3, 27))
    path = tmp_path / '2025-03-26.zip'
    header = 'TradDt,FinInstrmTp,TckrSymb,XpryDt,OptnTp,StrkPric,ClsPric,TtlTradgVol,OpnIntrst,ChngInOpnIntrst'
    body = '''2025-03-26,STO,ABC,2025-04-24,CE,100,4,10,100,10
2025-03-26,STO,ABC,2025-04-24,PE,100,3,30,300,50
2025-03-26,STF,ABC,2025-04-24,,,100,30,100,20
2025-03-26,STO,ABC,2025-03-26,CE,100,4,10,900,10'''
    with ZipFile(path, 'w') as z:
        z.writestr('daily.csv', header + '\n' + body)
    actual = read_bhav(path)['ABC']
    assert len(actual) == len(STOCK)
    np.testing.assert_allclose(actual[:4], [.5, .5, .1, .2])
    assert actual[-1] == 1
    legacy = tmp_path / '2023-03-27.zip'
    old = 'TIMESTAMP,INSTRUMENT,SYMBOL,EXPIRY_DT,OPTION_TYP,STRIKE_PR,CLOSE,CONTRACTS,OPEN_INT,CHG_IN_OI'
    with ZipFile(legacy, 'w') as z:
        z.writestr('daily.csv', old + '\n' + body.replace('2025-03-26', '27-MAR-2023')
                   .replace('2025-04-24', '25-APR-2023').replace('STO,', 'OPTSTK,').replace('STF,', 'FUTSTK,'))
    np.testing.assert_allclose(actual, read_bhav(legacy)['ABC'])
    invalid = tmp_path / '2023-03-28.zip'
    invalid.write_bytes(legacy.read_bytes())
    with pytest.raises(ValueError, match='Unexpected trade date'):
        read_bhav(invalid)


def test_no_future_labels_at_monthly_fit():
    cutoff = date(2025, 7, 1)
    rows = [Observation(cutoff - timedelta(days=40), cutoff + timedelta(days=d), np.zeros(2), np.zeros(3))
            for d in (-1, 0, 1)]
    assert settled(rows, cutoff) == rows[:1]
    a, b, audit = fit(rows, [], cutoff)
    assert a is b is None
    assert audit['latest_exit'] == '2025-06-30'


def test_ranking_preserves_decision_and_missing_evidence_falls_back():
    anchor = np.array([.4, .35, .25])
    votes = predictions(anchor, None, None, None, None)
    assert set(votes.values()) == {(0, .4)}
    effect = np.tile([-.1, .1, 0.], (len(STOCK), 1))
    votes = predictions(anchor, None, np.ones(len(STOCK)), None, effect)
    assert votes['rank_only'][0] == 0
    assert votes['combined'][0] == 1
    assert votes['cash'] == votes['participant'] == (0, .4)


def test_peer_followup_never_changes_prior_action():
    from scripts.replay_positioning import peer_scores

    source = {'selector': np.array([.4, .35, .25])}
    peer = np.array([0., .04, -.04]), np.array([.25, .55, .2])
    fit = np.tile([-.1, .1, 0.], (len(STOCK), 1))
    for horizon, expected in [('swing', 0), ('long_term', 1)]:
        scores = peer_scores(source, peer, horizon, np.ones(len(STOCK)), fit)
        assert scores['previous_peer'][0] == scores['peer_plus_stock'][0] == expected
        missing = peer_scores(source, peer, horizon, None, fit)
        assert missing['previous_peer'] == missing['peer_plus_stock']
