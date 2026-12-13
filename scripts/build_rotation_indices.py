"""Decode pinned daily index candles and cross-check five official NSE daily reports."""
import argparse
import csv
import gzip
import hashlib
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'apps/api'))

from alpha.signal_rotation import INDEX_NAMES

IST = timezone(timedelta(hours=5, minutes=30))
CHECK_DATES = ('27012021', '02122024', '03122026')
LAST = date(2026, 12, 3)


def decode(path, year):
    with gzip.open(path, 'rt') as f:
        columns = json.load(f)
    if len(columns) != 6 or len(set(map(len, columns))) != 1:
        raise ValueError(f'Unexpected candles in {path.name}')
    stamp = price = 0
    for i, (t, c) in enumerate(zip(columns[0], columns[4], strict=True)):
        if not isinstance(t, int) or not isinstance(c, int) or t <= 0:
            raise ValueError('Invalid delta encoding')
        stamp = stamp-t if i else t
        price = price-c if i else c
        day = datetime.fromtimestamp(stamp/1000, IST).date()
        if day.year != year or price <= 0:
            raise ValueError(f'Invalid price or date in {path.name}')
        if date(2019, 1, 1) <= day <= LAST:
            yield day, price/100


def build(folder, manifest, output):
    with manifest.open() as f:
        hashes = {r['file']: r['sha256'] for r in csv.DictReader(f)}

    def checked(name):
        path = folder/name
        if hashlib.sha256(path.read_bytes()).hexdigest() != hashes[name]:
            raise ValueError(f'Changed index file {name}')
        return path

    data = {}
    for name in INDEX_NAMES:
        for year in range(2019, LAST.year+1):
            for d, value in decode(checked(f'{name}-{year}.json.gzip'), year):
                series = data.setdefault(d, {})
                if name in series:
                    raise ValueError('Duplicate index close')
                series[name] = value
    for stamp in (*CHECK_DATES, '02072019', '07012020'):
        d = datetime.strptime(stamp, '%d%m%Y').date()
        with checked(stamp+'.csv').open(encoding='utf-8-sig') as f:
            official = {r['Index Name'].strip().lower(): r for r in csv.DictReader(f)}
        for name, title in INDEX_NAMES.items():
            row = official[title.lower()]
            if datetime.strptime(row['Index Date'], '%d-%m-%Y').date() != d:
                raise ValueError('NSE date mismatch')
            close = float(row['Closing Index Value'])
            original = data[d].get(name)
            if original is None or abs(original-close) > 1e-8:
                print(d, name, original, '->', close)
            data[d][name] = close
    with output.open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['date', *INDEX_NAMES], lineterminator='\n')
        writer.writeheader()
        for day in sorted(data):
            if set(data[day]) == INDEX_NAMES.keys():
                writer.writerow({'date': day, **data[day]})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    build(args.folder, ROOT/'docs/rotation-index-inputs.csv', args.output)
