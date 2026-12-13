# Does company news improve EquityAI calls?

Research only. Production, the forward paper trial, the entry date and the Buy, Hold and Sell bands are unchanged. The primary historical comparison holds the previous daily number of calls fixed. The test requires strictly above 90% accuracy and at least 20% coverage. The dates have been examined in previous experiments, so even a positive result needs independent forward confirmation.

## Primary results

| Horizon | Eligible | Prior hits | Coverage | Issue dates | Hits needed | Calls with news | Errors with news |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 20 sessions | 960 | 109/206 (52.91%) | 21.46% | 20 | 186 | 54 | 22 of 97 |
| 63 sessions | 273 | 33/55 (60.00%) | 20.15% | 5 | 50 | 11 | 3 of 22 |

The comparators are the [previous experiment's](FORECAST_ERROR_FILTER.md) short peer-plus-derivatives policy and exploratory long selection-only policy. The replay checks every date's hits, denominators and controls against the previous code across six panels and four budgets at each horizon.

Adding sentiment or sentiment plus quarterly results left both primary counts unchanged. The profit-direction rule lost one short hit. On primary development data settled before 2025 the earlier policy won ties at both horizons. The long strict sample still had 22/29 correct and covered only 10.62%. When forced to issue every call, sentiment alone added one hit at each horizon to reach 436/960 and 110/273. The original selector still scored 124/273 on all long calls.

Even a perfect correction restricted to the existing calls with news, with zero damage elsewhere, would reach only 131/206 (63.59%) and 36/55 (65.45%). These are arithmetic bounds on this specific intervention. Other dates, sources or selections change the bounds. Twelve of the 22 long errors came after the archive ran out. Even without those dates, only three of ten remaining errors had usable company news.

## Selection follow-up

The reranking diagnostics retain the original actions and add the estimated change in the score of that action to its ranking. They can swap stocks within the same day. These diagnostics and the Buy review below were added after the initial comparisons and excluded from development selection.

| Panel | 20 prior | Tone | Tone + results | 63 prior | Tone | Tone + results |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Primary | 109/206 | 109 | 108 | 33/55 | 33 | 33 |
| Secondary | 129/267 | 130 | 130 | 37/63 | 37 | 37 |
| Shifted dates | 110/227 | 112 | 113 | 38/67 | 39 | 39 |
| Next 100 | 180/357 | 181 | 181 | 46/102 | 46 | 46 |
| 2019–2022 | 414/764 | 410 | 408 | 153/289 | 156 | 157 |

The shifted gains came from replacing 11 short and seven long names, adding eight and five hits while removing five and four. The panels share securities and market periods. Historical improvements on one schedule cannot establish a general gain.

## Follow-up on incorrect Buy decisions

The prior 63-session policy issued 51 Buys. Of those, 30 ended above the Buy band, 12 ended within Hold and nine ended below the Sell threshold. That accounts for 21 of 22 errors. Even perfectly identifying and fixing only the missed Holds among these Buys would give 45/55 (81.82%). To exceed 90%, the model must reach at least 50/55, a net gain of 17. Restricting changes to Buys would require correcting at least five of the nine Sell outcomes even with perfect Hold detection and no newly introduced errors. At 20 sessions, 185 Buys produced 97 Buy, 42 Hold and 46 Sell outcomes.

The separate Buy review fits a three-class ridge model on previously settled Buys, including eligible stocks below the selection threshold. It uses the prior class scores, the earlier model's price and disagreement features, and a minute-history flag with the intraday features zero-filled if unavailable. It weights dates equally and uses the preceding five years of the earlier experiment's training pool. A different class must exceed the Buy score by more than 0.05. This model uses no news.

The first version required 20 issue dates and 200 examples, leaving all five active primary long dates without an eligible model. Each had 16 training dates with 1,319 to 1,702 eligible stock observations. The exploratory rerun uses 12 dates, equivalent to about three years on a quarterly schedule, and the same 200 observations. The forecast horizons, outcome definitions, class margin and evaluation dates are unchanged. These observations share market shocks, so the number of independent periods remains small.

On the primary 20-session selection, the review changed one correct decision into an error (108/206). At 63 sessions it left all 55 selected calls unchanged. Across the full 273 long calls it changed 14 decisions, repairing four, breaking four and leaving six wrong. The earlier 2019–2022 long sample lost four hits. These results do not support deploying the review. The next data priority is contemporaneous estimates and verified release timestamps for the wider universe, followed by separate evaluation of missed Holds and missed Sells over fresh dates.

## Inputs and timing

The [research archive](https://huggingface.co/datasets/mveen3/Six_Year_Indian_Stock_Market_Dataset-News_and_Ticker/tree/7a03a7bd3cfe89da7788692a68045dd41a0a3236/dataset) includes 114,100 daily sentiment records across 50 stocks from January 2020 through March 2026. The reader verifies both file hashes. It reads only dates and titles for the earnings signal. A conservative pattern for quarter, single issuer and direction of profit change flags 604 issuer-days across 49 symbols. It filters common preview phrases and conflicting same-day directions. These are approximate media mentions. They lack verified exchange timestamps, independent analyst surprise estimates and protection against later text edits or historic membership bias. False matches, repeated reports and omissions remain possible.

Use exact symbols and a complete 28-calendar-day window ending two days before issue. Missing history preserves the prior action and score. The first seven days measured backwards and the preceding 21 days each provide log article count, signed direct tone, direct minus sector tone, net profit direction and event presence. Signed and relative scores are weighted by direct article count and shrunk using one neutral observation. The simple direction rule considers only the more recent seven days.

Every fifth NSE session supplies training examples with price controls through the previous session and outcomes measured from next close through 20 or 63 sessions later. Monthly ridge models require 52 training dates in five years, with all exits strictly before the fit month. The fit weights dates equally and centers features and labels within each training date. Only news terms adjust the three class scores, by at most 0.15 per class. A learned adjustment requires direct news. The simple earnings rule can use a matched title alone. These scores are uncalibrated.

## Reproduction

Use the existing [minute, positioning and price archives](FORECAST_ERROR_FILTER.md#reproduction) and download the two original CSVs from the pinned revision above. No article contents or individual forecasts are included here.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python scripts/replay_company_news.py --nse nse-adjusted --sessions sessions.json \
  --inputs flows --stock stock.json --extra shift-reports.json \
  --primary tejhq-top-50.csv tejhq-blended --secondary prices_sample.csv pit-blended \
  --earlier prices_sample.csv pit-earlier --bridge prices_sample.csv pit-bridge \
  --next100 next100.csv next100-replay --shifted tejhq-top-50.csv shifted \
  --news news_sentiment.csv --articles processed_news_dataset.csv --output company-news-results.json
```

The detailed JSON includes dates, controls, action breakdowns and fit cutoffs. The [aggregate CSV](company-news-results.csv) includes every comparison. For the same stocks, repaired and broken count changed correctness. For reranking, added and removed hits refer to the stocks that entered and left. Blank fields are inapplicable.

The [market and stock specialists experiment](REGIME_SPECIALISTS.md) tests independent class estimates and a separate group of stocks excluded from training.
