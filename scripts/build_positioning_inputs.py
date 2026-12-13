"""Aggregate dated NSE F&O reports and lag institutional activity for research."""

import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import date, datetime
from io import TextIOWrapper
from pathlib import Path
from zipfile import ZipFile

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from scripts.paper_forecast_ledger import file_digest

STOCK = ('put_call_oi', 'put_call_volume', 'put_call_change', 'futures_change', 'futures_curve',
         'atm_straddle', 'straddle_observed')
CASH = ('fpi_5', 'fpi_20', 'dii_5', 'dii_20')
POSITION = ('fii_index', 'fii_stock', 'fii_options', 'dii_index', 'client_index')
MARKET = CASH + POSITION + tuple('change_' + f for f in POSITION)


def archive_url(day):
    root = 'https://archives.nseindia.com/content/'
    if day >= date(2024, 7, 8):
        return root + f'fo/BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv.zip'
    month = day.strftime('%b').upper()
    return root + f'historical/DERIVATIVES/{day.year}/{month}/fo{day.day:02d}{month}{day.year}bhav.csv.zip'


def balance(a, b):
    return (a - b) / max(1., a + b)


def stock_vector(totals, futures, prices, day):
    call, put, cv, pv, dc, dp, oi, change = totals
    if min(call, put, cv, pv, oi) <= 0:
        return None
    curve = premium = present = 0.
    terms = sorted((exp, close) for exp, close in futures.items() if exp > day)
    if len(terms) > 1:
        curve = np.clip(100 * (terms[1][1] / terms[0][1] - 1), -2, 2)
    for exp, future in terms:
        days = (exp - day).days
        if not 8 <= days <= 45:
            continue
        strikes = prices.get(exp, {})
        pairs = [k for k, quotes in strikes.items() if len(quotes) == 2 and abs(k / future - 1) <= .025]
        if pairs:
            strike = min(pairs, key=lambda k: (abs(k - future), k))
            premium = np.clip(sum(strikes[strike].values()) / future * (30 / days) ** .5 * 10, 0, 2)
            present = 1.
            break
    return [balance(put, call), balance(pv, cv), np.clip((dp - dc) / (put + call), -1, 1),
            np.clip(change / oi, -1, 1), curve, premium, present]


def read_bhav(path):
    day = date.fromisoformat(path.stem)
    totals = defaultdict(lambda: [0.] * 8)
    futures = defaultdict(dict)
    quotes = defaultdict(lambda: defaultdict(lambda: defaultdict(dict)))
    with ZipFile(path) as z:
        if len(z.namelist()) != 1:
            raise ValueError('Expected a single exchange CSV')
        with TextIOWrapper(z.open(z.namelist()[0]), encoding='utf-8-sig', newline='') as stream:
            reader = csv.reader(stream)
            header = [name.strip() for name in next(reader)]
            modern = 'TradDt' in header
            fields = ('TradDt FinInstrmTp TckrSymb XpryDt OptnTp StrkPric ClsPric TtlTradgVol OpnIntrst ChngInOpnIntrst'
                      if modern else 'TIMESTAMP INSTRUMENT SYMBOL EXPIRY_DT OPTION_TYP STRIKE_PR CLOSE CONTRACTS OPEN_INT CHG_IN_OI')
            positions = [header.index(k) for k in fields.split()]
            stamp = day.isoformat() if modern else day.strftime('%d-%b-%Y').upper()
            expires = {}
            for row in reader:
                if not row:
                    continue
                observed, kind, symbol, raw, side, strike, close, volume, oi, delta = (row[i].strip() for i in positions)
                if observed.upper() != stamp:
                    raise ValueError(f'Unexpected trade date in {path.name}')
                if kind not in ('STF', 'STO', 'FUTSTK', 'OPTSTK'):
                    continue
                if raw not in expires:
                    expires[raw] = date.fromisoformat(raw) if modern else datetime.strptime(raw, '%d-%b-%Y').date()
                expiry = expires[raw]
                if expiry <= day:
                    continue
                o, v, d, price = map(float, (oi, volume, delta, close))
                if min(o, v) < 0:
                    raise ValueError('Negative open interest or volume')
                t = totals[symbol]
                if kind in ('STF', 'FUTSTK'):
                    t[6] += o
                    t[7] += d
                    if v > 0 and price > 0:
                        futures[symbol][expiry] = price
                elif side in ('CE', 'PE'):
                    j = int(side == 'PE')
                    t[j] += o
                    t[2 + j] += v
                    t[4 + j] += d
                    if v > 0 and price > 0:
                        quotes[symbol][expiry][float(strike)][side] = price
    results = {}
    for symbol, values in totals.items():
        vector = stock_vector(values, futures[symbol], quotes[symbol], day)
        if vector is not None:
            results[symbol] = vector
    if not results:
        raise ValueError(f'Empty F&O cross section for {day}')
    return results


def dated(records):
    result = {}
    for raw, values in records:
        day = date.fromisoformat(raw)
        if day in result:
            raise ValueError('Duplicate date in positioning archive')
        result[day] = values
    return result


def read_market(root):
    raw = json.loads((root / 'oi.json').read_text())
    positions = []
    for i, stamp in enumerate(raw['dates']):
        def ratio(who, long, short):
            return balance(raw[who][long][i], raw[who][short][i])
        fii = raw['fii']
        options = balance(fii['cl'][i] + fii['ps'][i], fii['pl'][i] + fii['cs'][i])
        positions.append((stamp, [ratio('fii', 'fil', 'fis'), ratio('fii', 'sfl', 'sfs'), options,
                                  ratio('dii', 'fil', 'fis'), ratio('client', 'fil', 'fis')]))
    cash = []
    for file, col in [('daily.json', 'equity'), ('fiidii.json', 'dii')]:
        data = json.loads((root / file).read_text())
        j = data['cols'].index(col) + 1
        cash.append(dated((r[0], r[j]) for r in data['rows'] if r[j] is not None))
    return dated(positions), *cash


def market_vector(inputs, sessions, i):
    # NSDL equity is indexed by report day. Leave two additional sessions for trade-dated DII.
    if i < 130:
        return None
    positions, foreign, domestic = inputs
    days = sessions[i - 126:i]
    series = np.asarray([positions[d] for d in days if d in positions])
    if len(series) < 110 or days[-1] not in positions:
        return None
    cash = []
    for source, lag in [(foreign, 0), (domestic, 2)]:
        window = sessions[i - 126 - lag:i - lag]
        values = np.asarray([source[d] for d in window if d in source])
        if len(values) < 100 or not any(d in source for d in window[-3:]):
            if not lag:
                return None
            cash.extend([0., 0.])
            continue
        scale = max(1., float(values.std()))
        cash.extend(values[-k:].mean() / scale for k in (5, 20))
    std = np.maximum(.03, series.std(axis=0))
    levels = (series[-1] - series.mean(axis=0)) / std
    change = (series[-1] - series[-6]) / std
    return np.clip(np.r_[cash, levels, change], -3, 3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archives', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = {'fields': STOCK, 'files': {}}
    for path in sorted(args.archives.glob('????-??-??.zip')):
        result['files'][path.stem] = {'sha256': file_digest(path), 'symbols': read_bhav(path)}
    if not result['files']:
        parser.error('No exchange reports supplied')
    args.output.write_text(json.dumps(result, allow_nan=False, sort_keys=True) + '\n')


if __name__ == '__main__':
    main()
