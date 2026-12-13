from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from scripts.company_news import ALIASES, news_block, read_days, read_headlines, reported_move
from scripts.replay_company_news import ARMS, base, decisions, diagnose, fit


def test_issuer_match_rejects_previews_and_ambiguous_names():
    assert reported_move('Infosys Q4 net profit rises 5%') == ('INFY', 1)
    assert reported_move('Q2 SBI Life PAT down 20%') == ('SBILIFE', -1)
    assert reported_move('Asian Paints Q2 profit falls 11%') == ('ASIANPAINT', -1)
    for title in ['Q1 TCS and Infosys profit up', 'Infosys Q4 preview profit up 5%',
                  'Wipro Q1 profit up 4%?', 'ITC Q4 profit expected to rise', 'TCS profit falls',
                  'Q3 TITANIC profit rises', 'TCS Q1 profit up, profit falls at peers']:
        assert reported_move(title) is None


def test_duplicate_votes_do_not_break_tie(tmp_path):
    path = tmp_path / 'titles.csv'
    path.write_text('date,title\n' + '2025-01-02,ITC Q1 profit up\n' * 2 +
                    '2025-01-02,ITC Q1 profit down\n2025-01-03,ITC Q1 profit up\n')
    assert read_headlines(path) == {(date(2025, 1, 3), 'ITC'): 1}


def test_incomplete_archive_rejected(tmp_path):
    path = tmp_path / 'news.csv'
    row = '2025-01-02,ITC,1,0,0,0,1\n'
    header = 'Date,Symbol,direct_news_pos,direct_news_neg,sectoral_news_pos,sectoral_news_neg,direct_news_count\n'
    path.write_text(header + row)
    with pytest.raises(ValueError, match='Incomplete'):
        read_days(path, {})
    path.write_text(header + row * 2)
    with pytest.raises(ValueError, match='Duplicate'):
        read_days(path, {})


def test_news_gap_and_no_stale_fallback():
    day = date(2025, 1, 31)
    data = {day - timedelta(days=i): dict.fromkeys(ALIASES, (1, .5, .3, 0)) for i in range(30)}
    data[day - timedelta(days=2)]['ITC'] = (1, .5, .3, -1)
    before = news_block(data, day)['ITC']
    assert before[3] == -1 and before[4] == 1
    for i in (0, 1):
        data[day - timedelta(days=i)]['ITC'] = (100, 100, 100, 1)
    np.testing.assert_array_equal(news_block(data, day)['ITC'], before)
    del data[day - timedelta(days=2)]
    assert not news_block(data, day)


def test_training_requires_strictly_settled_outcomes():
    month = date(2025, 1, 1)
    data = [(month - timedelta(days=100+i), month - timedelta(days=i), np.ones((20, 14)), np.ones((20, 3)))
            for i in range(53)]
    assert not fit(data[:-1], month)[0]
    models, info = fit(data, month)
    assert set(models) == {'tone', 'with_results'}
    assert info == {'days': 52, 'latest_exit': '2024-12-31'}


def test_matching_and_no_news_preserve_prior():
    r = SimpleNamespace(action=base.BUY, prior=np.array([.51, .49, 0]))
    models = {'tone': ([0], np.ones(1), np.array([[-.1, .1, 0]]))}
    center = np.zeros(10)
    for vector in (None, np.zeros(10)):
        assert decisions(r, vector, center, models) == dict.fromkeys(ARMS, base.BUY)
    vector = np.array([1, 0, 0, -1, 1, 0, 0, 0, 0, 0])
    calls = decisions(r, vector, center, models)
    assert calls['tone'] == calls['profit_direction'] == base.SELL
    assert calls['previous'] == base.BUY


def test_strict_target_and_paired_errors():
    variants = {'previous': (0, .6), 'tone': (1, .6)}
    items = [('symbol', variants, {}, actual, True, False) for actual in [0] + [1]*9]
    s = diagnose(items, 'tone', dict(correct=9, calls=10, eligible=50))
    assert (s['repaired'], s['broken'], s['changed']) == (9, 1, 10)
    assert not s['above_90_at_20'] and s['target_hits'] == 10
    items[0] = items[1]
    assert diagnose(items, 'tone', dict(correct=10, calls=10, eligible=50))['above_90_at_20']
    assert not diagnose(items, 'tone', dict(correct=10, calls=10, eligible=51))['above_90_at_20']


def test_rerank_preserves_daily_limits_and_prior_actions():
    from scripts.replay_company_news import rerank

    def row(symbol, score, actual):
        variants = {'previous': (0, .5), 'rank_tone': (0, score)}
        return symbol, variants, dict.fromkeys(base.BASELINES, 0), actual, True, False

    day = date(2024, 1, 1)
    following = day + timedelta(days=1)
    a, b, c = row('A', .4, 1), row('B', .6, 0), row('C', .6, 1)
    days = {day: [a, c, b], following: [b]}
    result = rerank(days, {day: [a], following: []}, 'rank_tone', 4)
    assert result['replaced'] == result['added_hits'] == 1
    assert result['removed_hits'] == 0 and result['calls'] == 1
    assert list(result['date_results']) == [day.isoformat()]


def test_buy_review_uses_matured_buys_only_and_leaves_other_calls_alone():
    from scripts.replay_company_news import fit_buys, review_buy

    month = date(2025, 1, 1)

    def example(i, action, actual):
        return SimpleNamespace(day=month - timedelta(days=60+i), exit=month - timedelta(days=i),
                               action=action, actual=actual, prior=np.array([.55, .30, .15]),
                               core=np.zeros(3), intraday=None)

    buys = [example(i, base.BUY, base.SELL) for i in range(21) for _ in range(10)]
    holds = [example(i, base.HOLD, base.HOLD) for i in range(21)]
    model, stats = fit_buys(buys + holds, month)
    assert stats == dict(calls=200, dates=20, latest_exit='2024-12-31')
    assert review_buy(buys[0], model) == base.SELL
    assert review_buy(holds[0], model) == base.HOLD
    assert review_buy(buys[0], None) == base.BUY
    assert fit_buys(buys[:-1], month)[0] is None
    assert fit_buys(buys[:120] * 2, month)[0] is None
    assert fit_buys(buys[:130] * 2, month)[0] is not None
