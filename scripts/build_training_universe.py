"""Build a fixed, pre-holdout NSE price universe from the local adjusted archive."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory


TRAINING_YEARS = tuple(range(2019, 2023))
COHORT_SIZE = 200
MIN_SELECTION_SESSIONS = 55


def build_training_universe(input_dir, output):
    import duckdb

    partitions = [input_dir / f"nse_{year}.parquet" for year in TRAINING_YEARS]
    missing = [path.name for path in partitions if not path.is_file()]
    if missing:
        raise ValueError(f"Missing price partitions: {', '.join(missing)}")

    with duckdb.connect(config={"threads": 4}) as connection:
        connection.read_parquet([str(path) for path in partitions]).create_view("market")
        connection.execute(
            """
            create temp view tradable as
            select *
            from market
            where series = 'EQ' and symbol is not null and trim(symbol) <> ''
              and date between '2019-01-01' and '2022-12-31'
              and isfinite(adj_close) and adj_close > 0
              and isfinite(close) and close > 0
              and isfinite(open) and open > 0
              and isfinite(high) and high > 0
              and isfinite(low) and low > 0
              and volume >= 0
            """
        )
        connection.execute(
            """
            create temp table cohort as
            select symbol, median(turnover) as median_turnover
            from tradable
            where date between '2019-10-01' and '2019-12-31'
              and isfinite(turnover) and turnover > 0
            group by symbol
            having count(distinct date) >= ?
            order by median_turnover desc, symbol
            limit ?
            """,
            [MIN_SELECTION_SESSIONS, COHORT_SIZE],
        )
        export = connection.sql(
            """
            select p.symbol, p.date, p.adj_close as adjusted_close,
                   p.open * (p.adj_close / p.close) as open,
                   p.high * (p.adj_close / p.close) as high,
                   p.low * (p.adj_close / p.close) as low,
                   p.volume, p.close as raw_close
            from tradable p join cohort using (symbol)
            order by symbol, date
            """
        )
        export.create_view("training_prices")
        rows, unique_quotes, symbols, first, last = connection.sql(
            "select count(*), count(distinct (symbol, date)), count(distinct symbol), "
            "min(date), max(date) from training_prices"
        ).fetchone()
        if rows != unique_quotes:
            raise ValueError("Training price export contains duplicate symbol and session pairs")
        if symbols != COHORT_SIZE:
            raise ValueError(f"Expected {COHORT_SIZE} training symbols and found {symbols}")

        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=output.parent) as staging:
            temporary = Path(staging) / output.name
            export.write_csv(str(temporary), header=True)
            temporary.replace(output)
    return {
        "rows": rows, "symbols": symbols, "first_session": first.isoformat(), "last_session": last.isoformat(),
        "cohort_selected_through": "2019-12-31", "minimum_selection_sessions": MIN_SELECTION_SESSIONS,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build_training_universe(args.input_dir, args.output), indent=2))


if __name__ == "__main__":
    main()
