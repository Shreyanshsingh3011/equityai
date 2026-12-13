"""Extract previously traded stock-option activity from the two NSE derivatives formats."""
import argparse
import csv
import hashlib
import json
from collections import defaultdict
from datetime import date, datetime
from io import TextIOWrapper
from math import isfinite, log1p, sqrt
from pathlib import Path
from zipfile import ZipFile

FIELDS = ('activity', 'volume_balance', 'position_balance', 'new_position_balance', 'wing_price_balance',
          'distance_balance', 'concentration_balance', 'both_wings', 'wing_changes', 'wing_level')


def balance(a, b):
    return (a - b) / max(1e-10, abs(a) + abs(b))


def wing_summary(rows, forward, days):
    """Combine traded strikes between 1% and 10% out of the money at a common expiry."""
    sides = {s: [] for s in ('CE', 'PE')}
    for side, strike, price, volume, position, change in rows:
        gap = (strike / forward - 1) * (1 if side == 'CE' else -1)
        if .01 - 1e-9 <= gap <= .1 + 1e-9:
            sides[side].append((gap, price, volume, position, change))
    if not any(sides.values()):
        return None

    def measure(contracts):
        volume = sum(v for _, _, v, _, _ in contracts)
        position = sum(p for _, _, _, p, _ in contracts)
        change = sum(delta for _, _, _, _, delta in contracts)
        if not volume:
            return (0.,) * 6
        gap = sum(g*v for g, _, v, _, _ in contracts) / volume
        concentration = sum((v/volume)**2 for _, _, v, _, _ in contracts)
        closest = min(contracts, key=lambda r: (abs(r[0] - .05), -r[2], r[0]))
        premium = closest[1] / forward * sqrt(365 / days) if abs(closest[0] - .05) <= .025 else 0.
        return volume, position, change, gap, concentration, premium

    cv, co, cd, cg, cc, cp = measure(sides['CE'])
    pv, po, pd, pg, pc, pp = measure(sides['PE'])
    both = bool(cp and pp)
    return [log1p(cv + pv), balance(cv, pv), balance(co, po), (cd - pd) / max(1., co + po),
            balance(cp, pp) if both else 0., (cg - pg) if cv and pv else 0.,
            (cc - pc) if cv and pv else 0., float(both), (cd + pd) / max(1., co + po),
            (cp + pp) if both else 0.]


def extract(path):
    day = date.fromisoformat(path.stem)
    futures, options, expiries = defaultdict(dict), defaultdict(list), {}
    with ZipFile(path) as z:
        if len(z.namelist()) != 1:
            raise ValueError('Expected one CSV per day')
        with TextIOWrapper(z.open(z.namelist()[0]), encoding='utf-8-sig', newline='') as f:
            rows = csv.reader(f)
            header = [s.strip() for s in next(rows)]
            modern = 'TradDt' in header
            fields = ('TradDt FinInstrmTp TckrSymb XpryDt OptnTp StrkPric ClsPric TtlTradgVol OpnIntrst ChngInOpnIntrst'
                      if modern else 'TIMESTAMP INSTRUMENT SYMBOL EXPIRY_DT OPTION_TYP STRIKE_PR CLOSE CONTRACTS OPEN_INT CHG_IN_OI')
            indices = [header.index(k) for k in fields.split()]
            expected = day.isoformat() if modern else day.strftime('%d-%b-%Y').upper()
            for row in rows:
                if not row:
                    continue
                stamp, kind, symbol, raw, side, strike, close, volume, oi, change = (row[i].strip() for i in indices)
                if stamp.upper() != expected:
                    raise ValueError('Trade date mismatch')
                if kind not in ('FUTSTK', 'OPTSTK', 'STF', 'STO'):
                    continue
                if raw not in expiries:
                    expiry = date.fromisoformat(raw) if modern else datetime.strptime(raw, '%d-%b-%Y').date()
                    expiries[raw] = (expiry - day).days
                days = expiries[raw]
                if not 7 <= days <= 45:
                    continue
                price, v, position, delta = map(float, (close, volume, oi, change))
                if not all(map(isfinite, (price, v, position, delta))) or min(v, position) < 0:
                    raise ValueError('Invalid activity')
                if v <= 0 or price <= 0:
                    continue
                if kind in ('STF', 'FUTSTK'):
                    futures[symbol][days] = price
                elif side in ('CE', 'PE'):
                    options[symbol, days].append((side, float(strike), price, v, position, delta))
    results = {}
    for symbol, contracts in futures.items():
        for days in sorted(contracts):
            vector = wing_summary(options[symbol, days], contracts[days], days)
            if vector is not None:
                results[symbol] = vector
                break
    return results


def compile_reports(folder):
    data = {}
    for path in sorted(folder.glob('????-??-??.zip')):
        data[path.stem] = {'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'symbols': extract(path)}
    if not data:
        raise ValueError('Missing derivatives reports')
    return {'fields': FIELDS, 'files': data}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(compile_reports(args.folder), allow_nan=False, sort_keys=True) + '\n')
