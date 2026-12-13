# Market direction, sector rotation and suggestion errors

**Keep the previous rule.** Four new historical schedules yielded two extra correct short suggestions and seven fewer correct long suggestions when all three components were applied. The error model alone gained two and three hits, respectively. Its gains disappeared on two other 100-stock samples. No configuration cleared 70% accuracy with 20% coverage.

## Matched comparisons

The same number of original Buy, Sell and Hold suggestions is selected on each date by each rule. A rule can change which stocks enter the shortlist and therefore the mix of actions. It cannot change an underlying prediction or invent a suggestion. Hold includes returns exactly on the boundaries. Measure each adjusted return from the next closing price, with the existing ±2% band over 20 trading sessions and ±5% over 63. These are historical hit rates before costs.

| Ranking rule | 20 sessions, 87 dates | 63 sessions, 28 dates |
| --- | ---: | ---: |
| Previous shortlist | 354/818 (43.28%) | 133/267 (49.81%) |
| Original score only | 356/818 (43.52%) | 131/267 (49.06%) |
| Market adjustment | 357/818 (43.64%) | 122/267 (45.69%) |
| Sector adjustment | 354/818 (43.28%) | 129/267 (48.31%) |
| Error adjustment | 356/818 (43.52%) | 136/267 (50.94%) |
| Combined | 356/818 (43.52%) | 126/267 (47.19%) |

The four test schedules start training on February 6, 11, 19 and 28, 2020. They use distinct issue dates after January 1, 2025 within each horizon, separate from the prior calendars. The evaluation includes 3,989 and 1,287 eligible stock-dates, yielding 20.51% and 20.75% coverage. The long combined shortlist was still 261 Buys, four Sells and two Holds. Across schedules, securities, market regimes and return windows overlap. They do not constitute four independent forward tests.

For the error adjustment, paired 95% intervals for changes in percentage points were −0.50 to +1.00 over 20 sessions and −1.92 to +4.25 over 63. The combined intervals were −0.86 to +1.23 and −8.42 to +2.65. They use 5,000 circular resamples of eight adjacent issue dates and preserve stocks within each date. They are descriptive and unadjusted for multiple comparisons.

| Other stock groups by Q4 2019 turnover | Previous short → error model | Previous long → error model |
| --- | ---: | ---: |
| Ranks 51–150 | 162 → 157 of 358 | 44 → 43 of 99 |
| Ranks 151–250 | 141 → 137 of 352 | 44 → 43 of 112 |

The first group's long shortlist covered only 19.37% because too few previous suggestions qualified on some days. These groups test transfer of the error correction. Their stocks may contribute to the existing pooled stock estimator. The [full comparison](rotation-results.csv) includes the earlier panels and both controls. The original score and previous shortlist reproduce earlier hit counts, class mixes and eligible counts on all 12 older panels at both horizons. The table uses the new dates for both baseline and challengers, so the numbers differ from [the earlier study](SELECTIVE_ACTIONS.md).

## What changed

- **Market.** Estimate the Nifty 500's next Buy, Sell or Hold band from realized volatility, India VIX, drawdown, large-cap relative strength and sector breadth. Fit a regularized regression to three indicator targets, sampling every fifth session and keeping only settled labels. Market band accuracy was 26/87 and 5/28 compared with 26/87 and 4/28 for the most frequent training band. It did not reliably identify the market periods previously inferred in hindsight.
- **Sectors.** Estimate relative leadership for ten sector or thematic indices using excess moves, ranks, volatility and trend interactions. Each target indicates whether the index beat the Nifty 500, centered within the date. The leading three indices beat the market in 130/261 and 44/84 cases. All ten did so in 459/870 and 152/280 cases. Stock exposure is estimated by removing market returns and requiring at least 0.15 residual correlation in both trailing 63-session halves. Match rates were 1,682/2,138 and 782/975 issued candidates. No sector correction applies without a match. This measures price association, not actual fund flows or formal membership.
- **Errors.** Learn the difference between realized correctness and the original action score from previous issued suggestions, using class, margin, stock behavior, volatility, exposure and the two models' contextual signals. Train on 5,419 earlier short suggestions from 271 dates and 1,542 long suggestions from 61 dates. Each date has equal weight. Market and sector inputs to this training use earlier-year fits. The error-only adjustment still sees those contextual inputs. It omits the direct market and sector ranking bonuses.
- **Ranking.** Add 35% of a bounded market adjustment, 50% of the sector adjustment or half of the predicted error correction clipped to ±0.18. Combined adds all three to the previous score. The independent components can double count evidence, which is one reason to examine the separate results. None of the ranking scores are calibrated probabilities.

Inputs end at the issue close. New coefficients freeze before 2025. The older upstream model continues its own chronological updates. Only pre-2025 settlements from the original 12 schedules train the error detector. No additional model was tuned on the new test results. Historical prices may be revised, and the original archive can lack actions for stocks with missing future endpoints. Those stocks remain in the eligibility denominator but cannot enter a retrospective shortlist without an original suggestion. This experiment does not evaluate net profitability or give authorization to trade.

## Reproduction

Use the [previous replay layout](SELECTIVE_ACTIONS.md#reproduce-privately) including the original top.csv and NSE partitions. Include next.csv, next100/, joint/new.csv and joint/broad/ from [the combined study](COMBINED_BUYS.md#reproduce). Fetch the [pinned source manifest](rotation-index-inputs.csv) into a private directory using its file column. The decoder verifies all 112 compressed annual series files and five exchange reports by SHA-256. Use the 2019–2026 period because earlier files contained conflicting intraday and daily entries on the same dates. Daily candles use India time. Five dated NSE reports supply official closes, including two gaps in the bulk sources (India VIX on July 2, 2019 and Nifty 500 on January 7, 2020). The resulting matrix covers 1,965 stock sessions through December 3, 2026. The checks do not verify every other value independently.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
mkdir -p "$D/v2"
for day in 06 11 19 28
do
  python scripts/replay_market_accuracy.py "$D/top.csv" --source 'TejHQ 6a1e7a4' \
    --train-from "2020-02-$day" --through 2026-12-03 --probability-only --output "$D/v2/test$day"
done
python scripts/build_rotation_indices.py "$D/v2" "$D/v2/indices.csv"
python scripts/replay_rotation.py "$D" "$D/v2/indices.csv" "$D/v2/results.csv"
python scripts/predict_rotation.py "$D" "$D/v2/indices.csv" .private/stock-actions-2026-12-03.json .private/rotation-2026-12-03.json
```

The last command takes a [private prediction snapshot](STOCK_ACTIONS.md) and its original data. It writes a new private file containing market scores, sector order and side-by-side rankings. It does not promote a model, publish stock-level predictions, modify any paper trial or place orders.
