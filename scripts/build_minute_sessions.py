"""Reduce pinned one-minute NSE equity bars to comparable regular-session measurements."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]
from scripts.paper_forecast_ledger import file_digest

REVISION = 'fdad5c0686232eb49cf3f0036c575f67630bf744'
SOURCE = 'https://huggingface.co/datasets/BharathPESU/nifty50-1min-data/resolve/' + REVISION
FIELDS = ('opening', 'middle', 'closing', 'late_volume', 'realized_risk', 'late_pressure')


def session_rows(con, file):
    # Align to the same symbol and official session. Compare within-day ratios so split
    # adjustment differences between vendors do not create artificial returns.
    return con.execute("""
        WITH bars AS (
            SELECT date::DATE AS day, date::TIME AS t, open AS o, close AS c, volume AS v,
                   ln(close / lag(close) OVER (PARTITION BY date::DATE ORDER BY date)) AS r
            FROM read_csv(?, header=true, columns={'date':'TIMESTAMP','open':'DOUBLE','high':'DOUBLE',
                                                   'low':'DOUBLE','close':'DOUBLE','volume':'DOUBLE'})
            WHERE date::TIME BETWEEN TIME '09:15' AND TIME '15:29' AND second(date)=0
                AND open>0 AND close>0 AND volume>=0 AND isfinite(open) AND isfinite(close) AND isfinite(volume)
        ), daily AS (
            SELECT day, max(o) FILTER (t=TIME '09:15') AS start_price,
                max(c) FILTER (t=TIME '09:44') AS first_close, max(c) FILTER (t=TIME '14:59') AS last_start,
                max(c) FILTER (t=TIME '15:29') AS last_close,
                sum(v) FILTER (t>=TIME '15:00') / sum(v) AS late_share,
                sqrt(sum(r*r)) AS risk,
                sum(v*c) FILTER (t>=TIME '15:00') / nullif(sum(v) FILTER (t>=TIME '15:00'),0) AS late_mean
            FROM bars GROUP BY day
            HAVING count(*) BETWEEN 350 AND 375 AND count(DISTINCT t)=count(*) AND sum(v)>0
        )
        SELECT day, ln(first_close/start_price), ln(last_start/first_close), ln(last_close/last_start),
               late_share, risk, ln(last_close/late_mean)
        FROM daily JOIN official USING (day)
        WHERE symbol=? AND first_close>0 AND last_start>0 AND late_mean>0 AND risk BETWEEN .0001 AND .5
          AND abs(ln(last_close/start_price) - intraday) <= .01
        ORDER BY day
    """, [str(file), file.name.removesuffix('_minute.csv')]).fetchall()


def build_official(con, partitions):
    con.read_parquet([str(f) for f in partitions], union_by_name=True).create_view('quotes')
    con.execute("""
        CREATE TEMP TABLE official AS
        SELECT date AS day, symbol, min(ln(last/open)) AS intraday
        FROM quotes WHERE series='EQ' AND open>0 AND last>0 AND isfinite(last) AND isfinite(open)
        GROUP BY date, symbol HAVING count(*)=1
    """)


def main():
    import duckdb

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bars', type=Path)
    parser.add_argument('nse', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    partitions = sorted(args.nse.glob('nse_[0-9][0-9][0-9][0-9].parquet'))
    report = {'revision': REVISION, 'fields': FIELDS, 'symbols': {},
              'partitions': {f.name: file_digest(f) for f in partitions}}
    with duckdb.connect(config={'threads': 1}) as con:
        build_official(con, partitions)
        for path in sorted(args.bars.glob('*_minute.csv')):
            rows = session_rows(con, path)
            if not rows:
                raise ValueError(f'No verified sessions for {path.name}')
            report['symbols'][path.name.removesuffix('_minute.csv')] = {
                'sha256': file_digest(path), 'sessions': [[day.isoformat(), *values] for day, *values in rows]}
    if not report['symbols']:
        parser.error('No minute data found')
    args.output.write_text(json.dumps(report, allow_nan=False, sort_keys=True) + '\n')


if __name__ == '__main__':
    main()
