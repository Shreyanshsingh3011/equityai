from datetime import date, timedelta

import numpy as np

from scripts.replay_liquidity_pool import Panel
from scripts.replay_peer_ranking import (
    ARMS, BASELINES, FEATURES, alternatives, fit, peer_features, summarize, training_batch,
)


def sample():
    rng = np.random.default_rng(19)
    sessions = tuple(date(2016, 1, 1) + timedelta(days=i) for i in range(320))
    prices = np.cumsum(rng.normal(0, .012, (320, 60)), axis=0)
    return Panel(sessions, tuple(map(str, range(60))), prices, rng.uniform(1, 4, prices.shape), prices.mean(axis=1))


def test_features_ignore_future_and_center_liquid_ranks():
    panel = sample()
    section = peer_features(panel, 252)
    assert section.design.shape == (60, len(FEATURES))
    np.testing.assert_allclose(section.design[section.liquid].mean(axis=0), 0., atol=1e-10)
    panel.log_prices[253:] = np.nan
    panel.turnover[253:] = 0.
    np.testing.assert_array_equal(section.design, peer_features(panel, 252).design)


def test_peer_training_excludes_missing_endpoints_and_settlements_on_fit_date():
    panel = sample()
    section = peer_features(panel, 252)
    panel.log_prices[273, 1] = np.nan
    batch = training_batch(panel, section, 252, 20, .02)
    assert batch.count == 59
    assert batch.settled == panel.sessions[273]
    assert fit([batch], batch.settled)[1]['calls'] == 0
    assert fit([batch], panel.sessions[274])[1]['calls'] == 59
    np.testing.assert_allclose(batch.xty.sum(axis=1), 0., atol=1e-10)


def test_reranking_preserves_action_and_unmatched_rows_preserve_scores():
    source = {'selector': np.array([.4, .35, .25])}
    absent = alternatives(source, None)
    assert all(absent[name] == (0, .4) for name in ARMS)
    variants = alternatives(source, (np.array([-.1, .1, 0.]), np.array([.4, .3, .3])))
    assert variants['rerank'][0] == 0
    assert variants['overlay'][0] == 1
    assert variants['rerank'][1] < variants['selector'][1]


def test_daily_budget_rounds_up_and_scores_controls_on_exact_subset():
    def row(symbol):
        return str(symbol), {'candidate': (1, symbol / 10)}, dict.fromkeys(BASELINES, 0), int(symbol > 3)
    days = {date(2025, 1, 1): [row(i) for i in range(6)], date(2025, 4, 1): [row(i) for i in range(5)]}
    result = summarize(days, 'candidate')
    assert (result['eligible'], result['calls'], result['correct']) == (11, 3, 3)
    assert result['same_call_correct'] == dict.fromkeys(BASELINES, 0)


def test_reuse_floor_budget_without_refilling_skipped_dates():
    first, second = date(2025, 1, 1), date(2025, 2, 1)
    options = [(str(i), {'variant': (1, i / 10)}, dict.fromkeys(BASELINES, 0), int(i > 1))
               for i in range(5)]
    result = summarize({first: options, second: options}, 'variant', budget={second: 3})
    assert (result['eligible'], result['calls'], result['correct']) == (10, 3, 3)
    assert list(result['date_results']) == [second.isoformat()]


def test_strict_subset_uses_all_original_opportunities_for_coverage():
    rows = [('ABC', {'arm': (1, .5)}, dict.fromkeys(BASELINES, 0), 1)]
    days = {date(2025, 1, 1): rows, date(2025, 2, 1): []}
    result = summarize(days, 'arm', full=True, eligible=10)
    assert result['coverage_pct'] == 10.
    assert result['correct'] == 1
    assert len(result['date_results']) == 1
