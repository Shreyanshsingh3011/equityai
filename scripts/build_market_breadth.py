"""Build point-in-time daily NSE breadth from locally reviewed adjusted Parquet."""

import argparse
import csv
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile


MIN_STOCKS = 200
FIELDS = (
    "date", "stock_count", "breadth_advancing_share", "breadth_positive_20_share",
    "breadth_dispersion", "breadth_advancing_share_mean20", "breadth_dispersion_mean20",
)


def calculate(files, through, *, minimum_stocks=MIN_STOCKS):
    import duckdb

    with duckdb.connect(config={"threads": 4}) as connection:
        connection.read_parquet([str(file) for file in files], union_by_name=True).create_view("files")
        return connection.execute(
            """
            with equity as materialized (
                select date, isin, min(adj_close) as adjusted
                from files
                where date <= ? and series = 'EQ' and volume > 0
                  and regexp_full_match(isin, 'INE[A-Z0-9]{9}')
                  and adj_close > 0 and isfinite(adj_close)
                group by date, isin
                -- Ambiguous duplicate closing prices are not a usable observation.
                having min(adj_close) = max(adj_close)
            ), days as materialized (
                select date, row_number() over (order by date) as session
                from (select distinct date from equity)
            ), quotes as materialized (
                select session, isin, ln(adjusted) as close_log
                from equity join days using (date)
            ), changes as (
                select today.session, today.close_log - yesterday.close_log as change_1,
                       today.close_log - previous.close_log as change_20
                from quotes as today
                left join quotes as yesterday
                    on today.isin = yesterday.isin and today.session = yesterday.session + 1
                left join quotes as previous
                    on today.isin = previous.isin and today.session = previous.session + 20
            ), daily as (
                select session, count(change_1) as stock_count,
                       avg((change_1 > 0)::double) as advancing,
                       count(change_20) as stock_count_20,
                       avg((change_20 > 0)::double) as positive_20,
                       quantile_cont(change_1, 0.75) - quantile_cont(change_1, 0.25) as dispersion
                from changes
                group by session
            ), fixed_days as (
                select days.date, daily.stock_count,
                       case when stock_count >= ? then advancing end as advancing,
                       case when stock_count_20 >= ? then positive_20 end as positive_20,
                       case when stock_count >= ? then dispersion end as dispersion
                from days join daily using (session)
            ), smoothed as (
                select date, stock_count, advancing, positive_20, dispersion,
                       avg(advancing) over window20 as advancing_mean,
                       avg(dispersion) over window20 as dispersion_mean,
                       count(advancing) over window20 as complete
                from fixed_days
                window window20 as (order by date rows between 19 preceding and current row)
            )
            select date, stock_count, advancing, positive_20, dispersion, advancing_mean, dispersion_mean
            from smoothed
            where complete = 20 and positive_20 is not null
            order by date
            """,
            [through, minimum_stocks, minimum_stocks, minimum_stocks],
        ).fetchall()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True, help="Directory containing nse_YYYY.parquet")
    parser.add_argument("--through", type=date.fromisoformat, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    files = sorted(args.input_dir.glob("nse_[0-9][0-9][0-9][0-9].parquet"))
    if not files:
        parser.error(f"No NSE yearly Parquet files in {args.input_dir}")
    rows = calculate(files, args.through)
    if not rows:
        parser.error("No dates have sufficient NSE breadth observations")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", newline="", encoding="utf-8", dir=args.output.parent, delete=False) as file:
        temporary = Path(file.name)
        writer = csv.writer(file)
        writer.writerow(FIELDS)
        writer.writerows(rows)
    try:
        temporary.replace(args.output)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"{len(rows)} sessions, {rows[0][0]} through {rows[-1][0]}")


if __name__ == "__main__":
    main()
