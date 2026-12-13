"""Rerank private stock suggestions from predict_stock_actions without changing actions."""
import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from alpha import signal_selective_actions as model
from alpha.signal_suggestions import POLICY as ORIGINAL
from scripts.paper_forecast_ledger import file_digest
from scripts.private_audit_io import write_once
from scripts.prospective_probability import EXCHANGE_TIME
from scripts.replay_selective_actions import fit_inputs, forecast, load_panel


def shortlist_snapshot(snapshot, panel):
    d = date.fromisoformat(snapshot['as_of'])
    if snapshot['policy'] != ORIGINAL or not model.FIRST_TEST <= d <= datetime.now(EXCHANGE_TIME).date():
        raise ValueError('Unsupported snapshot or date')
    if set(snapshot['horizons']) != set(model.HORIZONS):
        raise ValueError('Incomplete horizon set')
    names = set()
    for hz, window in model.HORIZONS.items():
        record = snapshot['horizons'][hz]
        if record['holding_sessions'] != window or set(record['items']).intersection(record['unavailable']):
            raise ValueError('Inconsistent snapshot')
        names.update(record['items'])
    hist, sections = fit_inputs(panel, names, {d})
    results = {}
    for hz in model.HORIZONS:
        record = snapshot['horizons'][hz]
        eligible = len(record['items']) + sum(reason == 'insufficient_model_history'
                                               for reason in record['unavailable'].values())
        output = forecast(hz, panel.symbols, hist, sections, names, {d})[d.isoformat()]
        symbols = sorted(output)
        scores = np.asarray([output[s]['stock'] for s in symbols]).reshape(-1, 3)
        pooled = model.decisions(symbols, scores)
        selected = model.shortlist(record['items'], pooled, eligible)
        results[hz] = dict(eligible=eligible, original_calls=sum(
            r['suggestion'] is not None for r in record['items'].values()),
            selected=len(selected), holding_sessions=model.HORIZONS[hz],
            items={s: dict(suggestion=a, pooled_inputs=s in pooled) for s, a in selected.items()})
    return dict(policy=model.POLICY, as_of=d.isoformat(), horizons=results,
                generated_at=datetime.now(EXCHANGE_TIME).isoformat(),
                scope='Private retrospective research only. No live trading or publication.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot', type=Path)
    parser.add_argument('nse', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    digest = file_digest(args.snapshot)
    data = json.loads(args.snapshot.read_text())
    if digest != file_digest(args.snapshot):
        raise ValueError('Input changed')
    panel = load_panel(sorted(args.nse.glob('nse_????.parquet')))
    result = shortlist_snapshot(data, panel)
    result['snapshot_sha256'] = digest
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_once(args.output, lambda f: json.dump(result, f, allow_nan=False, indent=2))


if __name__ == '__main__':
    main()
