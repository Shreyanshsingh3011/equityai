"""Validate archived NSE bulk and block trades, discard client identifiers and form lagged signals."""

import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from math import isfinite

ARCHIVE = '1b9eb352ed1246f0b858ba0a85a569ecc8251afac810e5d240d6bc61263badde'
REFERENCE = '430c79604256879d06a692decd8335e6c3245e009c264ffce99c301d6960f197'
FIRST, LAST = date(2024, 4, 19), date(2026, 4, 17)
FUND = re.compile(r'\b(?:FUND|FUNDS|PENSION|INSURANCE|ETF)\b')


def identity(day, symbol, client, side, quantity, price):
    side = side.strip().upper()
    name = ' '.join(client.upper().split())
    qty = int(str(quantity).replace(',', ''))
    px = float(str(price).replace(',', ''))
    if not symbol.strip() or not name or side not in ('BUY', 'SELL') or qty <= 0 or not isfinite(px) or px <= 0:
        raise ValueError('Invalid disclosure')
    return day, symbol.strip(), name, side, qty, round(px * 100)


def snapshots(path, reference):
    if hashlib.sha256(path.read_bytes()).hexdigest() != ARCHIVE or hashlib.sha256(reference.read_bytes()).hexdigest() != REFERENCE:
        raise ValueError('Unrecognized disclosure inputs')
    records = {'bulk': set(), 'block': set()}
    for row in json.loads(path.read_text(encoding='utf-8')):
        if not row['date'] or row['type'] not in records:
            continue
        day = datetime.strptime(row['date'], '%d-%m-%Y').date()
        if FIRST <= day <= LAST:
            records[row['type']].add(identity(day, row['symbol'], row['client'], row['buy_sell'],
                                              row['quantity'], row['price']))
    cross = set()
    with reference.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.reader(f)
        next(reader)
        for d, symbol, _, client, side, qty, px, _ in reader:
            day = datetime.strptime(d.strip(), '%d-%b-%Y').date()
            if day <= LAST:
                cross.add(identity(day, symbol, client, side, qty, px))
    begin = min(cross)[0] if cross else LAST
    if not cross or {r for r in records['bulk'] if r[0] >= begin} != cross:
        raise ValueError('Inconsistent overlapping bulk disclosures')
    return records, len(cross)


def ranges(files):
    import duckdb

    with duckdb.connect(config={'threads': 3}) as db:
        db.read_parquet([str(p) for p in files], union_by_name=True).create_view('quotes')
        data = db.execute("""SELECT date, symbol, min(low), max(high)
            FROM quotes WHERE series='EQ' AND date BETWEEN ? AND ?
            AND regexp_full_match(isin, 'INE[A-Z0-9]{9}') AND low>0 AND high>=low AND turnover>0
            GROUP BY date, symbol HAVING count(*)=1""", [FIRST, LAST]).fetchall()
    return {(d, s): (lo, hi) for d, s, lo, hi in data}


def aggregate(records, quotes):
    # Net by account before assigning direction. One client's intraday round trip is not a position.
    totals = defaultdict(Counter)
    evidence = Counter()
    for kind, rows in records.items():
        evidence[kind] = len(rows)
        for day, symbol, name, side, qty, px in rows:
            interval = quotes.get((day, symbol))
            if interval is None:
                evidence['no_unique_quote'] += 1
                continue
            if not interval[0] * .98 <= px / 100 <= interval[1] * 1.02:
                evidence['price_mismatch'] += 1
                continue
            totals[day, symbol][name] += qty if side == 'BUY' else -qty
            evidence['accepted'] += 1
    flows = {}
    for key, accounts in totals.items():
        # Use signed and gross net quantities on each day. Ratios avoid adding across stock splits.
        values = list(accounts.values())
        fund = [q for name, q in accounts.items() if FUND.search(name)]
        flows[key] = (sum(values), sum(map(abs, values)), sum(fund), sum(map(abs, fund)))
    return flows, dict(evidence)


def build(path, reference, files, sessions):
    records, matched = snapshots(path, reference)
    days = {d for d in sessions if FIRST <= d <= LAST}
    if days != {r[0] for r in records['bulk']}:
        raise ValueError('Gap in bulk archive')
    flows, evidence = aggregate(records, ranges(files))
    evidence.update(matched_bulk=matched, sessions=len(days), issuer_days=len(flows))
    return flows, evidence


def signal(flows, sessions, i, symbol, lookback):
    # Ignore issue day and the immediately preceding exchange session.
    if i < lookback + 1 or sessions[i-2] > LAST or sessions[i-lookback-1] < FIRST:
        return None
    entries = [flows.get((d, symbol)) for d in sessions[i-lookback-1:i-1]]
    result = []
    for j in (0, 2):
        active = [(age, r) for age, r in enumerate(reversed(entries)) if r and r[j+1]]
        if not active:
            result.append(None)
            continue
        # One vote per issuer day, decaying over half a horizon. Preserve weak signals as weak.
        weights = [2 ** (-2*age/lookback) for age, _ in active]
        result.append(sum(w*r[j]/r[j+1] for w, (_, r) in zip(weights, active)) / max(1., sum(weights)))
    return tuple(result)
