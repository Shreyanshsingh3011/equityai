"""Rebuild the dated primary NSE paper price input from one pinned partition revision."""

import argparse
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile


def build(partitions, through, destination):
    import duckdb

    files = [partitions / f'nse_{year}.parquet' for year in range(2019, through.year + 1)]
    if any(not path.is_file() for path in files):
        raise ValueError('The pinned archive must supply each NSE year from 2019 through the cutoff')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(config={'threads': 3}) as con:
        con.read_parquet([str(path) for path in files], union_by_name=True).create_view('quotes')
        latest = con.execute("SELECT max(date) FROM quotes WHERE series = 'EQ' AND date <= ?", [through]).fetchall()[0][0]
        if latest != through:
            raise ValueError(f'Confirmed close {through} is missing from the pinned exchange data')
        con.execute('''
            CREATE TEMP TABLE cohort AS
            SELECT symbol
            FROM quotes
            WHERE series = 'EQ' AND date >= DATE '2019-10-01' AND date <= DATE '2019-12-31'
              AND turnover > 0 AND isfinite(turnover)
            GROUP BY symbol HAVING count(DISTINCT date) >= 55
            ORDER BY median(turnover) DESC, symbol LIMIT 50
        ''')
        count = con.execute('SELECT count(*) FROM cohort').fetchall()[0][0]
        if count != 50:
            raise ValueError('Cannot reconstruct the original 50-stock research cohort')
        con.execute('''
            CREATE TEMP TABLE daily AS
            SELECT symbol, date, case when open > 0 then open * (adj_close / close) end AS open,
                   case when high > 0 then high * (adj_close / close) end AS high,
                   case when low > 0 then low * (adj_close / close) end AS low,
                   volume, close AS raw_close, adj_close AS adjusted_close
            FROM quotes JOIN cohort USING (symbol)
            WHERE series = 'EQ' AND date <= ? AND close > 0 AND adj_close > 0
              AND isfinite(close) AND isfinite(adj_close)
        ''', [through])
        duplicates, active = con.execute('''
            SELECT count(*) - count(DISTINCT (symbol, date)), count(*) FILTER (WHERE date = ?)
            FROM daily
        ''', [through]).fetchall()[0]
        if duplicates or not active:
            raise ValueError('Duplicate symbol/session or missing eligible closes at the cutoff')
        with NamedTemporaryFile(dir=destination.parent, suffix='.csv', delete=False) as file:
            temporary = Path(file.name)
        try:
            con.sql('SELECT * FROM daily ORDER BY symbol, date').write_csv(str(temporary))
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)
    return count, active


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('partitions', type=Path)
    parser.add_argument('--through', required=True, type=date.fromisoformat, help='Independently confirmed prior NSE close')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    total, active = build(args.partitions, args.through, args.output)
    print(f'{total} original cohort names, {active} observed on {args.through}')


if __name__ == '__main__':
    main()
