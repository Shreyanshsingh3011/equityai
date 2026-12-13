"""Prepare private, dated research inputs for replay_combined_buys. Never publish rows."""
import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from scripts import company_news as news
from scripts import disclosed_trades as trades
from scripts import replay_buy_ranking as buy
from scripts.replay_buy_ranking import base, previous, spec

PANELS = {'earlier': ('pit.csv', 'earlier'), 'bridge': ('pit.csv', 'bridge'),
          'primary': ('top.csv', 'primary'), 'next100': ('next.csv', 'next100'),
          'secondary': ('pit.csv', 'secondary'), 'shifted': ('top.csv', 'shifted'),
          'new12': ('top.csv', 'joint/new12'), 'new20': ('top.csv', 'joint/new20'),
          'broad': ('joint/new.csv', 'joint/broad'),
          'final03': ('top.csv', 'joint/final03'), 'final16': ('top.csv', 'joint/final16')}


def specialists(d, files, panel):
    tape = spec.tape_inputs(panel, files)
    held = np.array([spec.reserved(s) for s in panel.symbols])
    for hz in base.HORIZONS:
        rows = []
        for _, folder in PANELS.values():
            with (d / folder / (hz+'-calls.csv')).open() as f:
                rows.extend(SimpleNamespace(day=date.fromisoformat(r['issued_on']), symbol=r['symbol'])
                            for r in csv.DictReader(f))
        pred, _, _ = previous.forecast(panel, tape, hz, {'all': rows}, held)
        (d/'joint'/(hz+'.json')).write_text(json.dumps(
            [[day.isoformat(), s, [x.tolist() for x in a]] for (day, s), a in pred.items()], allow_nan=False))


def read_news(folder):
    daily, articles = folder/'news_sentiment.csv', folder/'processed_news_dataset.csv'
    if base.file_digest(daily) != news.SENTIMENT or base.file_digest(articles) != news.ARTICLES:
        raise ValueError('Unexpected news snapshot')
    return news.read_days(daily, news.read_headlines(articles))


def inputs(d, files, panel):
    archives = {k: base.archived_panel(d/p, d/a)[1] for k, (p, a) in PANELS.items()}
    requested = defaultdict(set)
    for archive in archives.values():
        for cases, _, _ in archive.values():
            for symbol, day in cases:
                requested[day].add(symbol)
    print('archives ready', flush=True)
    peers = base.build_forecasts(panel, requested)[0]
    print('peer scores ready', flush=True)
    reports, offset = (json.loads((d/p).read_text()) for p in ('stock.json', 'extra.json'))
    if any(v['fields'] != list(base.STOCK) for v in (reports, offset)):
        raise ValueError('Unexpected stock fields')
    features, markets, stocks = base.build_data(panel, base.read_market(d), reports['files'], requested)
    # Supplemental reports supply yesterday's features only, never additional training labels.
    supplement = json.loads((d/'joint/stock.json').read_text())
    with (ROOT/'docs/combined-buy-reports.csv').open() as f:
        expected = {r['day']: r['sha256'] for r in csv.DictReader(f)}
    if {k: v['sha256'] for k, v in supplement['files'].items()} != expected:
        raise ValueError('Supplemental derivatives archives differ')
    if supplement['fields'] != list(base.STOCK) or set(supplement['files']) & (
            set(reports['files']) | set(offset['files'])):
        raise ValueError('Unexpected supplemental reports')
    offset['files'].update(supplement['files'])
    columns = {s: j for j, s in enumerate(panel.symbols)}
    for day, (macro, names, stamp) in features.items():
        if stamp in offset['files'] and stamp not in reports['files']:
            section = base.stock_design(panel, panel.sessions.index(day), offset['files'][stamp]['symbols'], columns)
            if section is not None:
                names.update(zip(section[0], section[2]))
    regular = buy.check_inputs(d/'buys/wings.json', d/'stock.json')
    extra = buy.check_inputs(d/'buys/offset.json', d/'extra.json')
    extra.update(buy.check_inputs(d/'joint/wings.json', d/'joint/stock.json'))
    minute = json.loads((d/'sessions.json').read_text())
    if minute['revision'] != base.REVISION or minute['fields'] != list(base.FIELDS) or (
            minute['partitions'] != {p.name: base.file_digest(p) for p in files}):
        raise ValueError('Unexpected minute input')
    sessions = {s: {date.fromisoformat(row[0]): row[1:] for row in data['sessions']}
                for s, data in minute['symbols'].items()}
    flows, _ = trades.build(d/'vamsi.json', d/'karan.csv', files, panel.sessions)
    days = read_news(d/'joint')
    blocks = {day: news.news_block(days, day) for day in requested}
    print('auxiliary inputs ready', flush=True)
    for hz in base.HORIZONS:
        preds = {(date.fromisoformat(day), s): np.array(v)
                 for day, s, v in json.loads((d/'joint'/(hz+'.json')).read_text())}
        pairs = buy.pair_forecasts(panel, regular, extra, hz, requested)[0]
        fits = {}
        indices = {day: i for i, day in enumerate(panel.sessions)}
        rows = []
        for key, archive in archives.items():
            cases, stored, _ = archive[hz]
            for case, source in base.selector_forecasts(cases, stored, hz):
                if key == 'bridge' and case.settled_on >= date(2023, 1, 1):
                    continue
                day, s = case.issued_on, case.symbol
                i = indices.get(day, 0)
                month = day.replace(day=1)
                if month not in fits:
                    fits[month] = base.fit(markets[hz], stocks[hz], month)[:2]
                market_fit, stock_fit = fits[month]
                macro, names, _ = features.get(day, (None, {}, None))
                stock = names.get(s)
                r = base.make_example(case, source, hz, peers[hz].get((s, day)), stock, stock_fit,
                                      base.minute_inputs(sessions.get(s, {}), panel.sessions, i))
                rows.append(pack(key, r, source, preds.get((day, s)), pairs.get(day, {}).get(s),
                                 blocks[day].get(s), trades.signal(flows, panel.sessions, i, s, base.HORIZONS[hz]),
                                 macro, stock, market_fit, stock_fit, case.stock_return))
            print(hz, key, len(rows), flush=True)
        (d/'joint'/('rows-'+hz+'.json')).write_text(json.dumps(rows, allow_nan=False))


def pack(key, r, source, pred, pair, headlines, flow, macro, stock, market_fit, stock_fit, realized):
    prior = r.prior.copy()
    expert = np.zeros(4)
    if pred is not None:
        prior *= pred[2]
        prior /= prior.sum()
        expert = (pred[:2, :2] - r.prior[:2]).ravel()
    votes = [source[name][base.BUY] for name in ('selector', 'two_stage', 'return_distribution',
                                                'settled_frequency', 'momentum')]
    cash = specific = 0.
    if macro is not None and market_fit is not None:
        cash = ((macro - market_fit[0]) @ market_fit[1])[base.BUY]
    if stock is not None and stock_fit is not None:
        specific = (stock[-len(base.STOCK):] @ stock_fit)[base.BUY]
    flow = flow or (None, None)
    optional = [r.intraday, pair, headlines, *flow]
    x = np.r_[prior, votes, np.std(votes), expert, cash, specific, r.core,
              np.zeros(14) if r.intraday is None else r.intraday, np.zeros(2) if pair is None else pair,
              np.zeros(10) if headlines is None else headlines, [v or 0. for v in flow]]
    return dict(panel=key, day=r.day.isoformat(), exit=r.exit.isoformat(), symbol=r.symbol,
                actual=r.actual, realized=float(realized), x=x.tolist(), present=[v is not None for v in optional])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('data', type=Path)
    d = parser.parse_args().data
    files = sorted((d/'nse').glob('nse_????.parquet'))
    panel = base.load_panel(files)
    specialists(d, files, panel)
    inputs(d, files, panel)


if __name__ == '__main__':
    main()
