"""Build a separate historical test cohort using Q4 2019 turnover ranks 51–150 or 151–250."""

import argparse
from pathlib import Path


def build(partitions, destination, *, offset=50):
    if offset not in (50, 150):
        raise ValueError("Expected cohort start at rank 51 or 151")
    import duckdb

    files = [partitions / f'nse_{year}.parquet' for year in range(2019, 2027)]
    with duckdb.connect(config={'threads': 3}) as con:
        con.read_parquet([str(p) for p in files], union_by_name=True).create_view('quotes')
        con.execute("""
            CREATE TEMP TABLE cohort AS
            SELECT symbol FROM quotes
            WHERE series = 'EQ' AND date BETWEEN DATE '2019-10-01' AND DATE '2019-12-31'
                  AND turnover > 0 AND isfinite(turnover)
            GROUP BY symbol HAVING count(DISTINCT date) >= 55
            ORDER BY median(turnover) DESC, symbol LIMIT 100 OFFSET ?
        """, [offset])
        if con.execute('SELECT count(*) FROM cohort').fetchall()[0][0] != 100:
            raise ValueError('Incomplete turnover cohort')
        con.execute("""
            CREATE TEMP TABLE daily AS
            SELECT date, symbol, open * (adj_close / close) AS open,
                   high * (adj_close / close) AS high, low * (adj_close / close) AS low,
                   close AS raw_close, volume, adj_close AS adjusted_close
            FROM quotes JOIN cohort USING (symbol)
            WHERE series = 'EQ' AND date <= DATE '2026-12-03' AND close > 0 AND adj_close > 0
                  AND isfinite(close) AND isfinite(adj_close)
        """)
        if con.execute('SELECT count(*) - count(DISTINCT (symbol, date)) FROM daily').fetchall()[0][0]:
            raise ValueError('Duplicate quotes')
        destination.parent.mkdir(parents=True, exist_ok=True)
        con.sql('SELECT * FROM daily ORDER BY symbol, date').write_csv(str(destination))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('partitions', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--offset', type=int, choices=(50, 150), default=50)
    args = parser.parse_args()
    build(args.partitions, args.output, offset=args.offset)
