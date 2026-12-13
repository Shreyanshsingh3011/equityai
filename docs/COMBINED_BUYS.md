# Combining Buy signals and testing their timing

**Keep the existing paper trial fixed.** This research did not establish 90% precision. See [three-way predictions](STOCK_ACTIONS.md) for the runnable Buy, Sell and Hold engine. That engine uses price features and has its own results. The additional datasets below support a separate retrospective experiment.

A Buy succeeds when the adjusted close rises by more than 2% in 20 sessions or more than 5% in 63 sessions from the next closing price. Each candidate needed more than 90% hits at a minimum 20% share of eligible stock-dates. No variant met both requirements. All returns exclude costs.

| Main historical panel | 20-session hits | Negative returns | 63-session hits | Negative returns |
| --- | ---: | ---: | ---: | ---: |
| Previous adaptive Buy ranking | 115/210 | 69 | 33/60 | 18 |
| Combined ranking with prior daily counts | 117/210 | 68 | 30/60 | 18 |
| Combined ranking with new daily counts | 109/210 | 75 | 30/60 | 18 |

The small 20-session improvement at matched counts failed to repeat. On the two follow-up schedules, the prior hit 98/210 and 118/231. The combined ranker hit 97/210 and 117/231. Requiring scores above the previous 99th percentile produced only 10/16 main short hits and no main long calls. The main 63-session schedule could have found at most 47 winners in its 60 slots even with perfect stock choices on each date. That schedule needed 55. This upper bound depends on the dates and counts.

## Design and limitations

- Fit separate ridge models for market timing and stock selection on the errors of the [prior Buy ranking](BUY_RANKING.md). Equalize date weights, center stocks within each date, and fit date averages separately. Scale features with a floor of 0.08, clip standardized inputs to ±3 and add a ridge penalty of 2. Halve corrections after clipping to ±0.16 for stocks and ±0.20 for dates. The defensive variant deducts one quarter each of the Sell score and vote dispersion.
- Use selector and peer scores, specialist deviations, volatility and momentum, positioning, [minute bars](FORECAST_ERROR_FILTER.md), options, [lagged company news](COMPANY_NEWS.md) and [trade disclosures](DISCLOSED_TRADES.md). Missing optional feature blocks contribute zeros before centering. Availability varies materially by stock and period. The new sample of 100 stocks uses Q4 2019 turnover ranks 151–250. The upstream market models can include these names.
- Use earlier and bridge samples from their prior cutoffs plus primary and next100. Deduplicate by issue and symbol. Fit annual models only on outcomes settled strictly before the year and freeze the combination coefficients at January 2025. The final fit used 10,046 observations across 103 issue dates for swing and 2,769 across 29 for long term. Upstream rolling estimators continue updating on settled outcomes.
- The first run used the existing derivatives files. After finding limited coverage on the added calendars we included 99 [previous-session reports](combined-buy-reports.csv) for evaluation features only. Before filling the gaps, matched short hits were 104/226, 122/231 and 148/340 on new12, new20 and broad. The two follow-up dates use February 3 and 16 starts. The top-50 calendars use distinct issue dates across the same horizon but share stocks, months and return windows. These are retrospective sensitivity tests. Missing endpoints, delistings and archive revisions can bias results.
- [All combinations](combined-buy-results.csv) include the original daily counts, independent adaptive counts and optional thresholds over the preceding 12 dates with at least four prior dates. A percentile is a relative score cutoff. It has no probability interpretation. The final five feature counts are availability among eligible observations. Negative counts all declines. Downside counts only declines beyond the Hold band. Mean returns are simple per-call averages. Lift intervals resample paired two-date blocks against prior adaptive, with 5,000 draws and no adjustment for repeated comparisons.

## Reproduce

Use a private working directory outside Git. Follow [prior instructions](BUY_RANKING.md#reproduction). Under the data root use nse/ for adjusted partitions, top.csv, pit.csv, next.csv and the six original replay directories named in scripts/build_combined_inputs.py. Put sessions.json, stock.json, extra.json, daily.json, oi.json, fiidii.json, vamsi.json and karan.csv at the root. The last two are the original deals and cross-check archives. Put original wings.json and offset.json under buys/. Put the two pinned news CSVs in joint/ and the supplemental ZIPs in joint/reports/ named YYYY-MM-DD.zip. Verify all report hashes. From the repo root run the following commands with D set to the data root.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python scripts/build_peer_cohort.py "$D/nse" "$D/joint/new.csv" --offset 150
python scripts/build_option_wings.py "$D/joint/reports" "$D/joint/wings.json"
python scripts/build_positioning_inputs.py "$D/joint/reports" "$D/joint/stock.json"
for pair in new12:12 new20:20 final03:03 final16:16 broad:12 validation27:27
do
  prices="$D/top.csv"
  if [ "$pair" = broad:12 ]; then prices="$D/joint/new.csv"; fi
  python scripts/replay_market_accuracy.py "$prices" --source "TejHQ 6a1e7a4" \
    --train-from "2020-02-${pair#*:}" --through 2026-12-03 --probability-only --output "$D/joint/${pair%:*}"
done
python scripts/build_combined_inputs.py "$D"
python scripts/replay_combined_buys.py "$D/joint" "$D/combined-buy-results.csv"
python scripts/evaluate_stock_actions.py "$D" "$D/stock-action-results.csv"
```
