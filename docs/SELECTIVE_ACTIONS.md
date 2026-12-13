# Can a shorter list of stock suggestions clear 70%?

**No tested rule cleared 70% at 20% coverage in any evaluation schedule.** Keep the [prior action engine](STOCK_ACTIONS.md) and the private paper trial unchanged. The shortlisting tool is an offline experiment. It keeps the earlier action on every selected stock.

A Buy needs an adjusted return over 2% in 20 sessions or over 5% in 63 sessions. A Sell needs a return below −2% or −5%. The remaining interval, including the boundaries, is Hold. Entry is the next session's close. Withholding a suggestion earns no credit. Coverage divides issued suggestions by stock-dates with 253 consecutive closes at issue. The test counts unresolved issued predictions as misses.

## Four additional schedules

The four verify schedules were held back until the ranking rule was fixed. Training starts were February 4, 10, 18 and 26, 2020. Counts pool all calls over nonidentical issue dates in 2025–26. Stocks and return windows overlap. These are historical sensitivity checks without independent forward validation.

| Rule | 20-session hits | Accuracy | Coverage | 63-session hits | Accuracy | Coverage |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Previous suggestions | 1,015/2,217 | 45.78% | 55.58% | 416/934 | 44.54% | 75.32% |
| Shortlist by previous score only | 386/817 | 47.25% | 20.48% | 117/257 | 45.53% | 20.73% |
| Shortlist with additional model | 386/817 | 47.25% | 20.48% | 119/257 | 46.30% | 20.73% |
| Separate three-way model | 363/822 | 44.16% | 20.61% | 112/257 | 43.58% | 20.73% |

The combined shortlist needed 572 and 180 hits respectively to exceed 70%. Of the apparent improvement over the prior suggestions, the new model accounted for zero extra correct calls over 20 sessions and two over 63 at matched counts. The rest came from selection. The paired 95% intervals for the improvement over the previous suggestions spanned −1.56 to +4.83 percentage points over 20 sessions and −0.46 to +4.27 over 63. Both include zero. The long shortlist was overwhelmingly Buy. Even always predicting Buy on those same 257 rows would have scored 116 hits.

| Combined shortlist | Buy | Sell | Hold | Eligible | Issue dates |
| --- | ---: | ---: | ---: | ---: | ---: |
| 20 sessions | 267/555 | 95/200 | 24/62 | 3,989 | 87 |
| 63 sessions | 114/248 | 4/6 | 1/3 | 1,240 | 27 |

The main historical panel also showed mixed effects. Over 20 sessions the combined shortlist scored 93/198 (46.97%) compared with 272/559 (48.66%). Over 63 it scored 30/57 (52.63%) compared with 89/187 (47.59%). The revision cannot be called a consistent gain.

## Experiment sequence

1. Rebuild point-in-time liquidity ranks from the existing adjusted NSE archive. Every fifth session use up to 300 liquid names with 127 observed prices and 63 positive turnover observations. Predict class deviations from the cross-sectional mean using a ridge regression and three histogram gradient boosting regressors. The stock features use volatility, market sensitivity, drawdown, turnover, return persistence, signed volume proxies and market-relative returns. Fit a separate market adjustment from date-level breadth, trend and dispersion. Give equal training weight to each date. Only labels settled before the year of prediction enter training. Freeze at January 1, 2025 with 564 and 556 overlapping training dates. The earlier upstream forecasts continue their usual chronological updates.
2. Compare 13 scoring variants and three allocation rules on the 2023–24 development portions of four calendars. Favor mean accuracy less half its across-calendar standard deviation. Preserve at least 20% coverage per development sample. Initially the stock-only policies selected only Buys on the primary development panel. For the three-way version require each class to represent at least 5% of pooled development calls. This was a research choice. The diverse allocation considers the leading clear forecast per class before ranking the remaining slots. It cannot change a predicted action to fill a quota. The frozen choices used standardized residuals with 25% and 50% of the historic class imbalance retained, respectively.
3. Test the three-way rule on three additional check calendars. Its short and long hit counts were 269/623 and 80/190. A fixed score floor of 0.60 sacrificed coverage. Scores are ranking measures, not probabilities of correctness.
4. After inspecting those results, restrict the original suggestions to at most the top fifth of eligible stocks per issue date, rounded up. Use 75% of the previous unadjusted action score and 25% of the stock model's score for that action. Missing stock-model inputs leave the earlier score unchanged. No backfill when fewer suggestions qualify. Stress-test this rule on the four verify calendars and compare with ranking by the previous unadjusted score alone.
5. The [complete results](selective-actions-results.csv) include all 39 development configurations, previous forecasts, both shortlist rules, the frozen three-way rule, all-call and strict diagnostics, and the original unconstrained choices. The [paired checks](selective-actions-results-paired.csv) compare combined lift with the two controls using 5,000 circular resamples of eight adjacent issue dates with stocks kept together. Intervals are descriptive, especially with just 27 long issue dates. No adjustment for multiple testing was applied.

The earlier archives can lack forecasts for stocks missing a later price. Such names remain in this experiment's eligibility denominator, with two missing endpoints per schedule and horizon. They cannot enter either retrospective shortlist without an archived suggestion. The standalone ranking includes these names when it has valid features. This difference and historical membership, missing securities, revised price adjustments and correlated returns limit inference. No profits, trading costs or execution quality are evaluated.

## Reproduce privately

Use the input layout in [the previous study](COMBINED_BUYS.md#reproduce) with D set to the private data root. Only the top.csv panel, adjusted NSE parquet partitions and the named replay folders are needed. This run used NumPy 2.3.5, DuckDB 2.0.1 and scikit-learn 1.8.0. These are research dependencies.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
for pair in check05:05 check13:13 check25:25 verify04:04 verify10:10 verify18:18 verify26:26
do
  python scripts/replay_market_accuracy.py "$D/top.csv" --source 'TejHQ 6a1e7a4' \
    --train-from "2020-02-${pair#*:}" --through 2026-12-03 --probability-only --output "$D/target/${pair%:*}"
done
python scripts/replay_selective_actions.py "$D" "$D/selective-actions-results.csv"
python scripts/shortlist_stock_actions.py .private/stock-actions-2026-12-03.json "$D/nse" .private/shortlist-2026-12-03.json
```

The last command reads a dated output of predict_stock_actions.py. Keep the input, adjusted exchange data and generated shortlist private. It does not publish signals, place orders or change the trial.

The [market, sector and error follow-up](ROTATION.md) tests three adjustments at matched shortlist sizes.
