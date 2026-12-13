# Market conditions and independent stock classifiers

This historical experiment separates the expected mix of Buy, Sell and Hold outcomes in the market from each stock's deviation from that mix. It leaves the product, the paper ledger and the fixed trial rules unchanged. The [full comparison](regime-specialists-results.csv) covers all six archived panels, the development set, four issuance rules and a separate test on reserved symbols.

## Decision

Keep the earlier comparator. No model exceeded 90% accuracy with 20% coverage. The best evidence for trying the new class-frequency adjustment on fresh dates is a small gain at a fixed set of stocks. The earlier comparison dates have been inspected repeatedly. Independent forward results are still required.

| Same names and daily counts | Previous | Frequency-adjusted prior (tilt) | Changed calls | Previous false Buys | New false Buys |
| --- | ---: | ---: | ---: | ---: | ---: |
| 20 primary | 109/206 (52.91%) | 110/206 (53.40%) | 1 | 88 | 87 |
| 20 secondary | 129/267 (48.31%) | 130/267 (48.69%) | 14 | 113 | 104 |
| 20 shifted dates | 110/227 (48.46%) | 109/227 (48.02%) | 1 | 110 | 110 |
| 63 primary | 33/55 (60.00%) | 33/55 (60.00%) | 0 | 21 | 21 |
| 63 secondary | 37/63 (58.73%) | 38/63 (60.32%) | 3 | 14 | 12 |
| 63 shifted dates | 38/67 (56.72%) | 39/67 (58.21%) | 1 | 27 | 26 |

The primary 20-session gain was a single Buy corrected to Hold. It occurred on one of 20 active dates. Changing to the daily top fifth removed the gain (98/197 for each). Main 63-session forecasts spanned only five active dates. Forcing issuance on every primary name raised the 20-session total from 435 to 437 of 960 and lowered the 63-session total from 109 to 102 of 273. Coverage under the previous cumulative budget was 21.46% and 20.15%. The earlier strict 63-session result remained 22/29 at 10.62% coverage with tilt.

Development selection used the most correct primary calls settled before January 2025 under the prior cumulative budget. Ties favor the first model, starting with the comparator. The stock-only model won at 20 sessions, 127/276 against 111/276, then fell to 107/206 on the primary test. The previous model won at 63 sessions. Frequency adjustments were exploratory after seeing the initial results and did not participate in this selection.

The ranking-only variant reached 46/67 on shifted long dates. All 67 calls were Buys and the always-Buy control tied it. It fell to 28/55 on the main dates. Using the relative scores alone on the same main long names cut false Buys from 21 to nine but reduced overall hits from 33 to 23. A lower count of incorrect Buys is insufficient if newly introduced errors offset the gain.

## Independent symbol check

Set aside symbols whose UTF-8 SHA-256 digest interpreted as an integer is divisible by five. They contribute no training labels, market measures, scaling or peer references to the new specialists. This restriction applies to the new model only. The archived comparator and hybrid variants can have historical exposure to those names, so they are excluded from this check. The split is by symbol and does not resolve changes of issuer name.

On each date, take the 75 most liquid eligible reserved names and issue the highest-scoring 15 before reading endpoints. Use the first NSE session in 2025 and advance by the horizon plus one session. Return windows do not overlap within each horizon. Each date remains a common market shock. Unresolved selected returns count as misses for every control and model that picked them.

| Horizon | Model | Hits | Always Buy on those names | Momentum on those names | Missing |
| --- | --- | ---: | ---: | ---: | ---: |
| 20 sessions, 22 dates | Market and stock | 142/330 | 145 | 138 | 1 |
| 20 sessions, 22 dates | Frequency adjusted | 155/330 | 120 | 142 | 3 |
| 63 sessions, 7 dates | Market and stock | 28/105 | 28 | 24 | 1 |
| 63 sessions, 7 dates | Frequency adjusted | 52/105 | 33 | 29 | 2 |

These are standalone models on their own selections. The frequency adjustment was added after the initial run, so this is exploratory evidence on excluded stocks in familiar market periods. Its 46.97% and 49.52% hit rates provide no support for a production release.

## Implementation

- Use the [same dated price, positioning, minute and probability archives](FORECAST_ERROR_FILTER.md#reproduction). A decision enters at the next adjusted close, with an inclusive ±2% Hold band over 20 sessions or ±5% over 63. The benchmark uses the prior short policy and the exploratory long selection-only ranking from the [company news comparison](COMPANY_NEWS.md). The replay checks all 48 prior combinations against the previous code.
- For the new signals, end the 127-close window on the session before issue. Select up to 300 non-reserved reference stocks by trailing 20-session median turnover. Every tenth session contributes training examples. Each quarterly fit needs at least 40 dates in the previous 2,190 days with exits strictly before the quarter. Overlapping labels are correlated. Each date has equal weight.
- Fit the broad outcome mix by ridge regression on breadth, returns, risk, downside and dispersion. Three independent gradient-boosted regressors learn each stock's deviation from that date's realized outcome fractions. The realized fractions enter training targets only. The stock-only variant uses average past fractions in place of the market regression.
- The 26 stock features include market sensitivity, risk, drawdown, turnover, overnight and intraday moves, location in the daily range, trade size and peer performance. Choose eight peers using correlations of market-adjusted moves from the older 106 daily returns, excluding self. Average trade size and closing pressure are proxies. They cannot identify institutional orders or order-book depth.
- The stock-only, specialists and equal-weight blend variants use the original stocks. Rank-only retains the previous actions. Combined uses the blend with a new ranking. Standalone scores and ranks using only specialists wherever supported. Missing features or immature fits preserve the previous score and action.
- For the three follow-ups, divide each specialist score by the corresponding trailing training frequency and normalize across outcomes. Relative chooses the largest ratio. Tilt multiplies those ratios by the earlier per-stock class scores and chooses the highest result. Relative rank also changes which names are issued. The scores are uncalibrated.
- The aggregate CSV includes the comparator's correct decisions on each variant's exact names. The JSON also includes confusion matrices with predicted rows and observed columns in Buy, Sell, Hold order, daily controls, hashes and latest training exits. Blank CSV fields are inapplicable.

## Reproduce

Use the research environment with DuckDB 2.0.1 and scikit-learn 1.8.0. Start from the input preparation in the earlier minute experiment. The new standalone experiment requires no additional news download.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python scripts/replay_regime_specialists.py --nse nse-adjusted --sessions sessions.json \
  --inputs flows --stock stock.json --extra shift-reports.json \
  --primary tejhq-top-50.csv tejhq-blended --secondary prices_sample.csv pit-blended \
  --earlier prices_sample.csv pit-earlier --bridge prices_sample.csv pit-bridge \
  --next100 next100.csv next100-replay --shifted tejhq-top-50.csv shifted \
  --output regime-specialists-results.json
```

The [disclosed-trades comparison](DISCLOSED_TRADES.md) tests bulk and block transactions against the frequency-adjusted forecasts.
