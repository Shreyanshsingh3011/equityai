from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from scripts import disclosed_trades as t
from scripts.replay_disclosed_trades import ARMS, base, decide, event_study, summarize


def test_trade_keys_are_consistent_between_archives():
    day = date(2025, 1, 10)
    args = (day, 'XYZ', 'A FUND', 'BUY', 100000, 101.2)
    assert t.identity(*args) == t.identity(day, ' XYZ ', 'a   fund', 'buy ', '1,00,000', '101.20')
    for bad in ['HOLD', '', 'B']:
        with pytest.raises(ValueError):
            t.identity(day, 'XYZ', 'Client', bad, 123, 40)
    with pytest.raises(ValueError):
        t.identity(day, 'XYZ', 'Client', 'BUY', 123, float('nan'))


def test_disclosure_file_digest_is_mandatory(tmp_path):
    path = tmp_path / 'disclosures.json'
    path.write_text('[]')
    with pytest.raises(ValueError, match='Unrecognized'):
        t.snapshots(path, path)


def test_round_trip_netting_and_quote_screen():
    day = date(2025, 1, 10)
    def row(name, side, quantity, price=100):
        return t.identity(day, 'XYZ', name, side, quantity, price)
    rows = {'bulk': {row('A FUND', 'BUY', 20), row('A FUND', 'SELL', 20),
                     row('Trader', 'SELL', 10), row('FUNDING', 'BUY', 7), row('Error', 'SELL', 1, 80)},
            'block': {row('B ETF', 'BUY', 5), t.identity(day, 'OFF', 'C ETF', 'BUY', 6, 100)}}
    flows, info = t.aggregate(rows, {(day, 'XYZ'): (99, 101)})
    assert info['accepted'] == 5 and info['no_unique_quote'] == info['price_mismatch'] == 1
    assert flows == {(day, 'XYZ'): (2, 22, 5, 5)}


def test_delay_lookback_weakening_and_end_of_archive():
    days = [date(2025, 1, 1) + timedelta(days=i) for i in range(25)]
    flows = {(days[i], 'X'): (1, 1, -1, 1) for i in (19, 20, 21)}
    assert t.signal(flows, days, 20, 'X', 20) is None
    assert t.signal(flows, days, 21, 'X', 20) == (1., -1.)
    for i in (20, 21):
        del flows[days[i], 'X']
    assert t.signal(flows, days, 21, 'X', 20) == (1., -1.)
    assert 0 < t.signal(flows, days, 22, 'X', 20)[0] < 1
    assert t.signal(flows, days, 21, 'Y', 20) == (None, None)
    assert t.signal({}, [d + timedelta(days=600) for d in days], 21, 'X', 20) is None


def test_mild_update_and_no_change_on_missing_or_net_zero_flow():
    r = SimpleNamespace(action=base.BUY, prior=np.array([.40, .35, .25]))
    before = r.prior.copy()
    for evidence in (None, (0, 0), (None, None)):
        assert decide(r, None, evidence) == dict.fromkeys(ARMS, base.BUY)
    actions = decide(r, np.ones(3), (0, -1))
    assert actions['fund_guard'] == base.HOLD
    assert actions['fund_update'] == actions['fund_direction'] == base.SELL
    assert actions['tilt'] == actions['all_update'] == base.BUY
    np.testing.assert_array_equal(r.prior, before)


def test_fixed_call_coverage_and_strict_threshold():
    rows = []
    for i in range(10):
        r = SimpleNamespace(day=date(2025, 3, 1), actual=base.SELL if i else base.BUY,
                            controls={'momentum': base.BUY})
        rows.append((r, .4, {'tilt': base.BUY, 'fund_update': base.SELL}, (1., -1.)))
    result = summarize(rows, 50, 'fund_update')
    assert (result['correct'], result['repaired'], result['broken']) == (9, 9, 1)
    assert result['accuracy_pct'] == 90 and not result['above_90_at_20']
    assert summarize(rows[1:], 45, 'fund_update')['above_90_at_20']
    assert not summarize(rows[1:], 46, 'fund_update')['above_90_at_20']


def test_event_schedule_counts_unresolved_and_skips_overlapping_repeats():
    days = [date(2025, 1, 1) + timedelta(days=i) for i in range(100)]
    prices = np.zeros((100, 1))
    panel = SimpleNamespace(sessions=days, symbols=['XYZ'], log_prices=prices)
    flows = {(days[i], 'XYZ'): (1, 1, 1, 1) for i in (20, 22, 65)}
    prices[43] = np.nan
    prices[88] = .25
    result = event_study(panel, flows, 'swing')['buy']
    assert (result['calls'], result['correct'], result['missing']) == (2, 1, 1)


def test_rerank_preserves_budget_and_favors_directional_agreement():
    from scripts.replay_disclosed_trades import rerank

    def make(symbol, action, flow):
        return SimpleNamespace(symbol=symbol), .5, {'tilt': action}, flow

    a = make('A', base.BUY, (-1., None))
    b = make('B', base.SELL, (-1., None))
    c = make('C', base.HOLD, None)
    assert rerank([a, b, c], 2) == [b, c]
    assert rerank([a, b, c], 0) == []
