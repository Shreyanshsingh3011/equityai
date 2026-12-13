"""Private research companion to predict_stock_actions. No trial or production writes."""
import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'apps/api')]

from alpha import signal_rotation as model
from alpha.signal_suggestions import POLICY as ORIGINAL
from scripts.paper_forecast_ledger import file_digest
from scripts.private_audit_io import write_once
from scripts.prospective_probability import EXCHANGE_TIME
from scripts.replay_rotation import ARMS, build_evidence, old, read_indices, train


def predict(root, index_path, snapshot_path):
    digest = file_digest(snapshot_path)
    snapshot = json.loads(snapshot_path.read_text())
    day = date.fromisoformat(snapshot['as_of'])
    if not model.FREEZE <= day <= datetime.now(EXCHANGE_TIME).date() or snapshot['policy'] != ORIGINAL:
        raise ValueError('Unsupported snapshot')
    if snapshot['prices_sha256'] != file_digest(root/'top.csv') or file_digest(snapshot_path) != digest:
        raise ValueError('Mismatched snapshot or prices')
    prices = old.load_prices(root/'top.csv', old.FIRST_HISTORY, day)
    dates = old.market_calendar(prices)
    if dates[-1] != day:
        raise ValueError('Missing issue session')
    levels = read_indices(index_path, dates)
    panel = old.load_panel(sorted((root/'nse').glob('nse_????.parquet')))
    hist, sections = old.fit_inputs(panel, set(prices), {day})
    summary = {}
    eligible = set(old.eligible(prices, dates, len(dates)-1))
    for hz, horizon in model.HORIZONS.items():
        saved = snapshot['horizons'][hz]
        legacy = saved['items']
        if saved['holding_sessions'] != horizon or not set(legacy).issubset(eligible):
            raise ValueError('Wrong horizon or unavailable name')
        output = old.forecast(hz, panel.symbols, hist, sections, set(prices), {day})[day.isoformat()]
        symbols = sorted(output)
        stock = old.model.decisions(symbols, np.array([output[s]['stock'] for s in symbols]).reshape(-1, 3))
        original = old.model.shortlist(legacy, stock, len(eligible))
        error_model, training = train(root, hz, prices, dates, levels)
        state = model.fit_context(dates, levels, hz, model.FREEZE)(len(dates)-1)
        evidence = build_evidence(legacy, prices, dates, len(dates)-1, state)
        scores = model.rank(evidence, stock, error_model)
        choices = {arm: model.choose(scores, len(original), arm) for arm in ARMS}
        if choices['previous'] != list(original):
            raise ValueError('Baseline mismatch')
        probs, _, sectors = state[:3]
        summary[hz] = dict(
            eligible=len(eligible), training=training, market_action=model.ACTIONS[int(probs.argmax())],
            market_scores=dict(zip(model.ACTIONS, probs.tolist())),
            sector_order=[tuple(model.SECTORS)[j] for j in np.argsort(-sectors, kind='stable')],
            ranked_symbols=choices, items={r.symbol: dict(action=r.action, exposure=r.sector,
                                                          rank_scores=scores[r.symbol]) for r in evidence})
    return dict(policy=model.POLICY, snapshot_sha256=digest, index_sha256=file_digest(index_path),
                as_of=day.isoformat(), generated_at=datetime.now(EXCHANGE_TIME).isoformat(),
                scope='Private research only. Scores are uncalibrated. No trading or publication.',
                horizons=summary)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('indices', type=Path)
    parser.add_argument('snapshot', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = predict(args.root, args.indices, args.snapshot)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_once(args.output, lambda f: json.dump(result, f, indent=2, allow_nan=False))
