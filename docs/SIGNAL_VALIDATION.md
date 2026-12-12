# Measuring EquityAI’s buy and sell accuracy

EquityAI’s default chat view is bullish at scores of 65 or more and bearish at 35 or less, with at least 70% factor coverage. The score ranks evidence against peers. The validation tool measures the resulting calls by two outcomes, whether the stock moved in the expected direction and whether its return beat or lagged a specified benchmark in the expected direction.

## Market research

| Evidence                                                                                                                                                                                                                                                                                 | Decision for EquityAI                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| IIM Ahmedabad researchers found historical value and momentum premiums in Indian stocks. NSE Indices uses 6- and 12-month returns, adjusted for volatility, in Nifty200 Momentum 30.                                                                                                     | Test one fixed 126- and 252-session benchmark-relative confirmation rule first. Keep both lookbacks fixed across the holdout. [IIM Ahmedabad four-factor study](https://web.iima.ac.in/~iffm/Indian-Fama-French-Momentum/four-factors-India-90s-onwards-IIM-WP-Version.pdf) · [NSE Indices momentum methodology](https://www.niftyindices.com/indices/equity/strategy-indices/nifty200-momentum-30)                                                                                                               |
| International studies document value and momentum across eight markets and asset classes, and quality premiums across multiple equity markets. NSE’s quality methodology combines profitability, earnings stability and leverage, with different leverage treatment for financial firms. | Test sector-specific quality and value separately once filings have reliable original publication timestamps. Keep bank evidence on comparable metrics. [Value and Momentum Everywhere](https://www.aqr.com/Insights/Research/Journal-Article/Value-and-Momentum-Everywhere) · [Quality Minus Junk](https://www.aqr.com/-/media/AQR/Documents/Insights/Working-Papers/Quality-Minus-Junk.pdf) · [Nifty100 Quality 30 methodology](https://www.niftyindices.com/Methodology/Method_Nifty100_Quality_30.pdf#page=4) |
| In the November 2026 NSE Indices dashboard, Nifty200 Momentum 30 returned −3.26% over one year and 10.09% annualized over five years. Nifty100 Quality 30 returned 2.36% and 10.75%, respectively. These are total-return index results at different horizons.                           | Report call accuracy across separate market periods. Index portfolio returns measure a different outcome from individual stock calls. [NSE Indices November 2026 dashboard](https://www.niftyindices.com/Index_Dashboard/Index_Dashboard_NOV2026.pdf#page=1)                                                                                                                                                                                                                                                      |
| TradingView exposes the technical rating’s component votes and timeframes. Seeking Alpha exposes sector-relative factor grades. TipRanks publishes the horizon, success rate, average return and statistical significance used in its expert rankings.                                   | Keep the score inputs visible in chat. Publish a dated track record with the denominator, horizon and benchmark after securing real data. [TradingView Technical Ratings](https://www.tradingview.com/support/solutions/43000614331-technical-ratings/) · [Seeking Alpha Quant Ratings](https://help.seekingalpha.com/premium/quant-ratings-and-factor-grades-faq) · [TipRanks expert ranking methodology](https://www.tipranks.com/experts/how-experts-ranked)                                                   |

## Run the evaluation privately

1. Before collecting results, record the model version, benchmark, holding period, round-trip cost hurdle and holdout dates. Use a fixed research schedule across a defined stock universe if you need a model-wide estimate. Chat receipts generated only for stocks people searched for measure that selected sample.
2. In **Analysis chat**, use **Download this answer’s evidence** to save the original receipt. The evaluator also accepts the raw server response from a saved conversation or account export. Keep the JSON bytes or their original numeric types intact. The digest checks consistency with the saved payload, and the operator is responsible for the source and collection history.
3. Prepare a private `symbol,date,adjusted_close` CSV. Include every exchange session for the selected benchmark, at least 252 sessions before the first signal, and enough later sessions to settle the last calls. Use a consistent INR total-return adjustment basis across stocks and benchmark. Verify splits, dividends, symbol changes, suspensions, delistings and the historical universe when collecting data. Preserve missing observations for review. Upstox permits internal backtesting under its usage policy. [Upstox API usage policy](https://upstox.com/developer/api-documentation/api-usage-policy/)
4. Run the command once for each horizon. This example uses swing and a 20-basis-point hurdle. Set the dates and the benchmark symbol to those agreed for your data.

```powershell
python scripts/validate_signal_accuracy.py --receipts ./receipts/answer-1.json ./receipts/answer-2.json --prices ./market/adjusted-closes.csv --benchmark NIFTY500TRI --horizon swing --holdout-from 2026-12-03 --holdout-through 2027-03-31 --cost-bps 20
```

The tool evaluates one model, one horizon, and the default view thresholds per run. It accepts end-of-day non-illustrative receipts and reports exclusions. It evaluates a predetermined starting close on the first exchange session after the receipt was generated in India time, then uses the close exactly 20 sessions later for swing or 63 for long term. It counts only the first directional call per stock in a holding window and reports missing endpoints, unsettled calls, mixed evidence and insufficient evidence. Prices are used only for their specified dates.

The candidate retains a call when the stock’s past return relative to the same benchmark agrees with the call across both 126 and 252 exchange sessions. It uses closes dated on or before the analysis cutoff and strictly before the generation day. The candidate shares the incumbent’s entry, exit and cost hurdle. The report shows accuracy and call counts overall and by direction, with always-up and always-outperform baselines on each model’s own sample. Review the retained share alongside any change in the hit rate. A sell hit means the stock fell by more than the hurdle for price direction, or lagged the benchmark by more than the hurdle for relative direction.

## Daily Buy, Sell and Hold report

The daily report evaluates the last 90 calendar days of calls and the earlier archive separately. In the three-way test, bullish maps to Buy, bearish to Sell and mixed evidence to Hold. The first eligible call for a stock reserves its outcome window across all three actions. An outcome counts as Hold within ±2% for swing or ±5% for long term, including the boundaries. A return above or below that band counts as Buy or Sell. Apply the same rule to stock return and benchmark-relative return separately. The confusion matrix and always-Buy, always-Sell and always-Hold baselines show whether accuracy is driven by the largest class. The existing directional-only report uses its own cost hurdle and retains its original denominator.

Put the adjusted close file at `.private/signal-validation/adjusted-closes.csv` and original market receipts in `.private/signal-validation/receipts/`. The default benchmark symbol is `NIFTY500TRI`. Keep these files private. Run the report from the project folder.

This command also prepares reviewed prices and can capture the current session. A supplied `adjusted-closes.csv` takes priority. Otherwise, place `raw-closes.csv`, `reviewed-actions.csv`, and `price-review.csv` in the same private directory alongside `nifty500tri.csv`. The report will build a temporary adjusted-price series, include the input fingerprints, and leave the supplied files intact.

To opt in to automatic capture, place `capture-cohort.json` in that directory with a fixed symbol list. The initial pilot uses HCLTECH, HDFCBANK, ICICIBANK, INFY, SBIN, and TCS for three banks and three IT companies. Sync all six so the scorer has sector peers. The runtime running the report must have access to the same trusted database as the activated Upstox workspace. Once the source is active and all relevant closing quotes are available, the existing daily command can save the current session's forecasts. Archived owner receipts can also be supplied privately. A report for a different date uses the available archive.

The audit also reads `.private/signal-validation/nifty500tri.csv` for the default benchmark. The initial file contains 290 official Nifty 500 gross total-return closes from October 1, 2025 through December 3, 2026. Continue the series as new sessions settle. Put authorized stock-level, corporate-action-adjusted closes in `adjusted-closes.csv`. A combined file can include index rows if they agree with the separate export on overlapping dates. [NSE Indices historical total-return reports](https://www.niftyindices.com/reports/historical-data)

### Building adjusted stock closes from raw inputs

Use a reviewed, already adjusted total-return export directly when one is available. For raw closes, build the gross stock series locally from these three authorized or manually reviewed files.

| Input | Columns |
| --- | --- |
| Raw stock closes | `symbol,date,unadjusted_close` |
| Corporate actions | `symbol,ex_date,kind,share_factor,cash_per_prior_share` |
| Coverage review | `symbol,reviewed_from,reviewed_through,price_source,action_source` |

Use ISO dates and INR amounts. The review file covers the entire price period for each stock, including periods when no events occurred. Supply one reviewed row per stock and ex-date. Use a share factor of 1 and a positive cash amount for a dividend, 2 for a two-for-one split or a one-for-one bonus, or a factor below 1 for a consolidation. Use `share_change_and_dividend` only when the ratio and cash are both expressed per pre-event share. The builder requires the ex-date close and the previous exchange session's close. Rights, demergers, mergers, and other unsupported events require a reviewed total-return series from an authorized source. [NSE corporate actions](https://www.nseindia.com/companies-listing/corporate-filings-actions)

```powershell
python scripts/build_adjusted_closes.py --closes .private/raw-closes.csv --actions .private/reviewed-actions.csv --review .private/price-review.csv --output .private/signal-validation/adjusted-closes.csv
```

The output compounds the value of the post-event shares and gross cash relative to the previous close. It preserves missing quote dates and reports input fingerprints for reproducibility. It writes a new output file only after validation. Keep the input exports and the review file with the resulting series. The exchange website restricts automated collection. Use your authorized provider or eligible manual exports for the raw inputs. [NSE website terms](https://www.nseindia.com/static/nse-terms-of-use)

For a forward test, use the collector from a trusted EquityAI environment with the owner-authorized Upstox source activated. Run it after 4 p.m. India time once the day's closes have been synchronized. Choose a fixed cohort of real symbols for the pilot. The example below assumes all four symbols and their scoring peers are available in the activated universe.

```powershell
python scripts/capture_signal_receipts.py --symbols TCS INFY HDFCBANK ICICIBANK
```

The collector checks both horizons for each symbol, records the actual issue time and pins one source version. It refuses demo data, missing cohort members, and prior-session closes. Repeating the same cohort and date preserves the first record. The output stays local and uses the same hash-checked receipt format as the audit. The collector creates forward forecasts from the current session. An archived application export can supply older genuinely issued calls. These two sources can be evaluated separately by passing the applicable files to the validation command. [Internal owner setup and provider activation](INTERNAL_RELEASE.md)

```powershell
python scripts/daily_signal_report.py
```

The report uses the India calendar date and excludes prices after that date. A call remains unresolved until the full 20- or 63-session holding period has elapsed and both endpoint prices exist. Missing inputs or an empty settled sample produce a status with no accuracy estimate. Historical prices alone cannot establish the historical accuracy of this model. That also requires archived signals or enough point-in-time data to reconstruct them. [NSE Indices historical data](https://www.niftyindices.com/reports/historical-data)

## Evidence required before changing the live model

The `volatility-confirmed-v1` shadow rule requires at least 80% factor coverage. Both the 126- and 252-session benchmark-relative trends must support the existing direction with normalized momentum of at least 0.50. For each lookback, divide cumulative relative log return by the standard deviation of daily relative log returns times the square root of the number of sessions. Apply the sign of the proposed call. The threshold measures the strength of the historical trend, without a probability interpretation. Missing closes, unusable volatility or a weak trend cause the candidate to abstain. The evaluator keeps abstentions separate from Hold.

The candidate uses the same settled Buy and Sell windows as the current model and reports the percentage retained by side. Its issued-call hit rate describes the selected sample. Compare it with the incumbent’s full result, with always-up and always-outperform on the selected sample, and with the proportion of calls the candidate actually kept. The daily audit reports it alongside the earlier momentum rule.

The daily audit also reports `walk-forward-directional-v1`. On the first day of each test month, it chooses separately for Buy and Sell among the incumbent, momentum agreement and volatility-confirmed rules. Only earlier calls with outcomes already settled before that month may qualify a rule. The rule must have at least 30 settled calls across at least 10 call dates, retain at least 20% of eligible calls, and reach a 90% observed price-direction hit rate after the cost hurdle in calibration. Among qualifying rules, the audit chooses the one with the broadest coverage. The choice stays fixed for that month, and a side can abstain if no rule qualifies. Its subsequent hit rate is measured separately. These pilot requirements are screening criteria.

## Broad-parameter model

New research receipts include a versioned snapshot of the valid, source-backed numerical inputs available from the 270-metric registry at analysis time. Older receipts remain readable. The daily audit adds prior-session 20-, 63- and 126-session benchmark returns and volatility when the authorized price file supports them. An intraday receipt cannot contribute same-day final-close inputs. Unsupported inputs, including event, macro and ownership metrics with missing sources, stay unavailable.

`broad-parameters-ridge-v1` fits a class-balanced, regularized Buy/Sell/Hold model each month from earlier calls whose outcomes had already settled. It estimates its input medians and scales from that training period, uses only sufficiently observed and varying inputs, and uses the training median for individual missing values. It abstains when inputs or training support fall short or the two leading model scores are too close. Its scores are uncalibrated. The audit compares its issued calls against the incumbent on the exact same windows and publishes how much of the eligible sample it covered.

`adaptive-parameter-ensemble-v1` evaluates the linear model, a regularized nonlinear variant, and their equal blend. The nonlinear variant uses squared terms and a limited set of feature interactions selected within the training window, with a one-year weight half-life. Each month starts with the linear model as the fallback. A different model is selected only if it leads by at least two percentage points in earlier out-of-sample predictions on 48 or more settled common calls across at least three dates. Selection stays fixed for the test month. The audit also reports an experimental 0.20 score-margin tier, its coverage and the incumbent's result on the same calls. A score margin is a difference in model scores and has no probability interpretation.

`two-stage-move-direction-v1` tests two regularized logistic models with the same timestamped inputs and monthly training boundary. The first predicts whether the return will end outside the existing Hold band. The second predicts an upward move among historical outcomes outside that band. The candidate issues Hold when estimated movement probability is at most 0.40. It issues Buy or Sell when estimated movement probability is at least 0.60 and the corresponding conditional direction reaches 0.60. The other cases abstain. The fixed thresholds define the experiment. The audit reports coverage, uncertainty counts, per-action accuracy, and a comparison with the adaptive model on the same calls. Brier scores measure the squared probability error for move size and for direction on realized moves, including cases where the candidate abstained. The audit has yet to validate probability estimates on real market data.

`two-stage-calibrated-move-v1` fits a logistic recalibration of the movement score on prior out-of-sample forecasts that settled before the test month. It requires 60 settled forecasts spanning at least four signal dates and 12 outcomes of each kind, inside and outside the Hold band. Until those requirements are met, it uses the raw movement estimate. Both variants use the same action thresholds and directional estimates.

### Stock and sector inputs

`stock-and-sector-context-v1` tests the original model alongside a contextual model. Each original research receipt keeps its valid, source-backed raw metrics. New receipts also store per-metric percentiles among companies in the same sector and source with the same price date. A metric needs three valid observations, including the company itself. Ties share a rank. The supported metrics depend on the stock and the source.

| Input group | What the candidate can use |
| --- | --- |
| Company metrics | Supported source-backed metrics from the 270-entry registry. These cover profitability and cash flow, growth, valuation, leverage and resilience, technical trends, liquidity, ownership, market context, risk, and events. A category may have no usable observations. |
| Sector context | Midrank percentiles of those individual metrics in the eligible contemporary sector peer group. The model learns the effect of the ranks from settled calls. |
| Stock price history | 20-, 63-, 126-, and 252-session adjusted log returns, excess log returns versus the benchmark, daily log-return volatility, peak-to-trough log drawdown, and beta from aligned daily changes. Incomplete windows remain unavailable. |
| Broad market | Prior-session benchmark returns and volatility over 20, 63, and 126 sessions. |

The contextual candidate fits class-balanced ridge scores monthly using settled outcomes before the test month. It shrinks contextual coefficients twice as strongly as original inputs to limit the effect of correlated features. It averages the contextual scores with the existing adaptive scores. Training must support at least four varying contextual columns. Each forecast needs at least half of its active inputs and half of its contextual inputs. If contextual evidence is sparse, the audit falls back to the adaptive model. A small score gap causes abstention. Hold still means a return inside the previously defined band. Each receipt saves its sector and the peer pool. The audit lists all active parameter IDs, forecast counts with and without context, coverage, and the same-call comparison with the adaptive model. The registry defines the company-level formulas. [NSE Indices momentum methodology](https://www.niftyindices.com/indices/equity/strategy-indices/nifty200-momentum-30)

The `validated-stock-context-v1` variant selects the contextual model for a month only when its prior out-of-sample accuracy exceeds the adaptive model by at least two percentage points on 48 or more common, settled calls across at least three signal dates. The selection uses outcomes settled before the test month and runs separately per horizon. Otherwise it selects the adaptive model. Both variants are evaluated offline.

### Daily chart patterns

The stock chart scans 65 daily closes using only prices available at the stated cutoff. It tracks bull and bear flags and pennants, double and triple tops and bottoms, both head and shoulders directions, rising and falling wedges, ascending, descending and symmetric triangles, rectangles, both cup and handle directions, 20-day breaks and failed breaks in both directions. Flags and pennants require an earlier impulse followed by a tight channel or convergence. Reversals use extrema confirmed by the subsequent observations already available at the cutoff. Each chart tag shows a date, a reference price, and the opposite boundary. The chart uses labelled demo prices until verified corporate-action-adjusted exchange history is available in the app. [TradingView pattern catalog](https://www.tradingview.com/support/solutions/43000706927-all-chart-patterns/) · [Lo, Mamaysky and Wang](https://www.nber.org/papers/w7613)

`daily-chart-patterns-shadow-v1` adds confirmed and failed pattern directions to the company, stock and sector inputs. Forming tags appear on the chart. The candidate needs six events across at least three decision dates and six observed absences before fitting a pattern. A missing history stays unavailable. Both versions use the same monthly training calls, with outcomes settled before the test month, and the same adaptive blend. The comparison reports Buy, Sell and Hold accuracy on calls where an eligible pattern fired and both versions cleared the existing margin. It also lists fitted pattern IDs, match coverage and changed calls. This is an offline experiment.

### Historical price replay

`scripts/replay_market_accuracy.py` evaluates the existing adaptive and chart-pattern candidates on adjusted daily stock prices. Its input CSV accepts `symbol,date,adjusted_close` or `symbol,date,tr_close`. Optional `open,high,low` are on the same adjusted basis, `raw_close` is the published closing price, and `volume` contains observed shares traded. The price inputs use only rows up to the signal day. Price-level features are rebased to the published close on the signal day, or to 100 when the source supplies only adjusted closes, so later adjustment factors do not affect that price scale. The internal market series compounds the available returns of the replay cohort at equal weight. The replay uses no historical financial statement estimates.

For each horizon the replay issues a scheduled batch of stock forecasts, uses the next session's adjusted close as entry and audits the adjusted close after 20 or 63 sessions. It uses the same ±2% and ±5% Hold bands as the prospective audit. Windows for a stock share no holding sessions. Each test month uses only forecasts that settled before that month for training and model selection. Results include hit rate by call type, coverage, always-Buy and always-Sell rates, same-horizon trailing momentum on the same calls, and a matched comparison of the chart features. Scheduled dates whose outcome has yet to mature and stock windows missing price endpoints are counted separately. Discontinued symbols are retained through their available history. The realized returns exclude trading costs.

The primary cohort is the 50 NSE EQ symbols ranked highest by median reported turnover from October through December 2019, requiring at least 55 sessions with valid turnover before ranking. The pinned TejHQ revision used for the replay is `6a1e7a4`. Use its 2019 through 2026 adjusted partitions. To make the input CSV, join the selected symbols to the EQ rows in those partitions, use `adj_close` as `adjusted_close`, multiply open, high and low by `adj_close / close`, keep `close` as `raw_close` and carry through observed volume. The robustness check uses the separate public Finance-broski sample with its `tr_close` column. It covers a different set of names and a shorter end date. [TejHQ adjusted data](https://huggingface.co/datasets/tejhq/indian-markets/tree/6a1e7a4/prices_adjusted) · [Finance-broski public data sample](https://github.com/Finance-broski/pit-data-sample)

```powershell
python scripts/replay_market_accuracy.py .private/signal-validation/real-replay/tejhq-top-50.csv --source "TejHQ NSE adjusted bhavcopy 6a1e7a4" --through 2026-12-03 --output .private/signal-validation/real-replay/tejhq-results
```

This measures the price-based research candidate on real historical outcomes. Measuring the full live Buy/Sell/Hold experience requires replayable historical company disclosures or archived original calls and independently reviewed prices.

### Test price structure and participation

```sh
python scripts/replay_market_accuracy.py ../pit-data-sample/sample_data/prices_sample.csv --source Finance-broski-2bfc036 --through 2026-06-10 --chart-structure-from 2025-01-01 --output .private/signal-validation/chart-structure
```

The [Finance-broski sample](https://github.com/Finance-broski/pit-data-sample/tree/2bfc0364ebc0f1323bb3fff19174535aac3cc4c2) provides total-return closes and delivery percentages under CC BY 4.0. For archives with observation timestamps, include participation observations only when they were available by the after-close forecast deadline. The replay uses a consecutive exchange-session window for chart features. It measures the slope of log prices, directional efficiency, the distance to prior range boundaries, compression, and confirmed or rejected retests. An archive can supply `deliv_pct` on a 0–100 scale and adjusted OHLCV for additional features. The sample has no OHLCV. Optional inputs stay missing until supported by the archive.

The replay compares the existing horizon-specific model, the same model fitted with chart inputs, and an equal-weight blend on identical stock calls. It chooses among those variants by balanced accuracy on earlier settled outcomes, then reports the locked choice's accuracy, class recall, coverage, and probability tiers alongside all matched alternatives. Monthly fits use outcomes settled before the fit month. The original 20- and 63-session windows and ±2% and ±5% Hold bands apply. This command runs a historical research comparison. Use new prospective outcomes to establish live performance.

### Give Hold its own forecast and measure breakout events

```sh
python scripts/replay_hold_accuracy.py adjusted-closes.csv --source Finance-broski-2bfc036 --through 2026-06-10 --output .private/signal-validation/hold-close
python scripts/replay_hold_accuracy.py adjusted-ohlcv.csv --source "Reviewed research panel" --through 2026-12-03 --breakouts --output .private/signal-validation/hold-ohlcv
```

The Hold specialist starts with the mass inside the original Hold band under a zero-drift Normal distribution. The standard deviation is trailing 20-session daily volatility scaled by the square root of the holding horizon. A date-weighted logistic correction learns from earlier settled stock, market and volatility observations. The remaining probability keeps the incumbent's relative Buy and Sell odds. The replay publishes results for the incumbent, the specialist's maximum-probability decision, and a Hold threshold chosen on development dates to improve balanced accuracy while preserving overall development accuracy.

The decision policy then tests an issuance threshold for each action on development forecasts. Every threshold needs 30 scored calls over six decision windows and over 90% correct both per call and with equal weight per window. Actions without a supported threshold abstain. The final report shows issued precision, coverage, and the lower bound across non-overlapping windows. The historical target requires the 20% coverage floor and a lower bound above 90%. A prospective paper trial requires future confirmations.

The breakout replay checks actual daily issue dates for a first confirmed retest within five sessions of a break beyond the prior 20-session range by 0.25 ATR. The breakout candle needs at least 1.5 times preceding median volume and prior ATR in the lower quartile of its preceding range. The event report gives results with an equal-weight sample market alignment filter, matched momentum comparisons, and counts from the first non-overlapping entry-to-exit windows. For candle archives, put adjusted open, high, low and close on the same price basis, retain observed volume, and leave unavailable candles empty. A stock with missing candle fields cannot generate a full-candle event.

### Compare market, sector and stock direction

```sh
python scripts/replay_sector_direction.py adjusted-ohlcv.csv nse-index-closes.csv --source "Reviewed stock research panel" --index-source "Reviewed NSE price indices" --through 2026-12-03 --output .private/signal-validation/sector-direction
```

The index CSV uses `symbol,date,adjusted_close`. Supply `NIFTY_50` or pass an explicit market symbol and include the sector indices to compare. The replay estimates each stock's market exposure over its latest 126 sessions, removes the market component from each candidate sector index, and chooses the strongest positive residual association observed in both trailing halves. This is an estimated exposure, so the replay can use it without relying on a current constituent list. The same cutoff applies to the market, sector and stock observations. The candidate Hold model combines current systematic variance with longer-window residual variance before estimating mass inside the original Hold band.

At each monthly cutoff the direction models fit only previously settled returns outside the Hold band. The market-only comparison uses its broader matched sample. The sector comparison fits every candidate on the same subset with usable sector evidence. Its variants add sector direction, stock residual direction, and a factor-based Hold estimate. The equal-side-weight challengers test whether reducing the training imbalance helps Sell, and the sector comparison includes a fixed equal blend with the incumbent. Scores from the reweighted fits require empirical evaluation before they can be interpreted as confidence.

Selection requires both higher three-class accuracy and higher Sell recall on development windows. The later historical report includes matched coverage, recall and precision by action, and the issuance policy's coverage against the 20% floor. It preserves the same Hold bands, holding windows and next-session adjusted close entry used in the previous replay.

### Compare boosted models on sparse and staggered training dates

```sh
python -m pip install scikit-learn==1.8.0
python scripts/replay_boosted_signals.py adjusted-ohlcv.csv --source "Reviewed stock research panel" --through 2026-12-03 --vix-csv india-vix.csv --output .private/signal-validation/boosted-signals
```

This offline replay fits shallow boosted trees on the existing non-overlapping schedule and on a five-session staggered schedule. Each holding-length block carries equal weight and each monthly fit uses outcomes that settled before that month. Test dates, price labels and the prior HOLD specialist are shared across the comparisons. A separate equal-side direction model trains on settled moves and keeps the HOLD specialist's probability for staying inside the band. The report also includes a fixed equal blend of the staggered three-class model and the HOLD specialist.

The optional India VIX CSV contains `date,index_close`. That comparison adds the close, five-session change, and implied-to-realized volatility measurements to the same staggered tree fit. Features use exact observed session closes. Missing measurements remain missing. The India VIX input reflects option-implied volatility and is evaluated as an input to the model. The development selection still requires improvement in both three-class accuracy and Sell recall. The report includes a later matched historical comparison and issued-signal coverage. [NSE India VIX methodology](https://www.nseindia.com/static/products-services/indices-indiavix-index)

### Replay direction with longer Nifty history

```sh
python scripts/replay_market_transfer.py adjusted-ohlcv.csv nifty50-market-input.csv \
  --source "Reviewed stock research panel" --market-source "Pinned Nifty 50 history" \
  --through 2026-12-03 --output .private/signal-validation/market-transfer
```

The market CSV uses `symbol,date,adjusted_close`. The replay compares a five-year index fit with all available prior index history and a bearish-only adjustment. Fits use Nifty observations staggered by five sessions, balance their holding-period blocks, and require settlement before each monthly training cutoff. An equity's trailing market exposure limits the adjustment to Buy versus Sell odds. The incumbent Hold probability, label bands, and evaluation dates stay fixed.

The historical runs used 4,711 Nifty 50 closes from September 2007 to December 2026 from [this pinned archive](https://huggingface.co/datasets/vishnun0027/nifty50/commit/8ad0c0fd8f2847812be969817b295883631dbd94). The long fit left 63-session accuracy unchanged at 44.55% on the recent full-candle stock panel and reduced it from 36.51% to 36.08% on the early panel. The 20-session results ranged from 41.93% to 41.87% on the early panel to 41.66% to 42.54% on the recent close-only panel. None of the three runs issued a call with the existing 90% confidence target. The experiment remains offline.

### Combine broad daily metrics with Price Zones

```sh
python -m pip install scikit-learn==1.8.0
python scripts/replay_price_zone_signals.py adjusted-ohlcv.csv --source "Reviewed NSE price panel" \
  --indices adjusted-index-closes.csv --vix india-vix.csv \
  --filings as-reported-earnings.csv --verified-filings docs/verified-earnings-pilot.csv \
  --through 2026-12-03 --output .private/signal-validation/price-zone-signals
```

The broad model uses every registry formula supported by the dated price fields, the established stock and market measurements, chart-pattern and range features, and submitted index, implied-volatility and as-reported earnings history. Sector exposures use trailing return associations. Price Zones add the strongest bullish and bearish zones, distance and width relative to price, displacement, age, retests, invalidations, liquidity levels, wick sweeps and peer breadth. Stock-level zone fields require valid historical candles. Breadth counts each ready peer by its strongest zone and uses the information available at the forecast date, even when that peer has no later exit price.

The replay compares the previous Hold specialist, the existing staggered boosted model, the expanded metrics, the same model with Price Zones, and an equal blend of the Hold specialist and the zone model. A month trains on earlier settled returns from the previous four years. Five-session training dates share weight within each holding block. Every comparison uses the same forecast dates, entry and exit prices, and Hold bands of ±2% at 20 sessions and ±5% at 63 sessions. Selection requires an accuracy and Sell recall improvement in development. Evaluation reports all variants, per-class precision and recall, Brier score, momentum and always Buy, and issued-call coverage.

A close-only file runs the broad comparison without candle or volume fields. Optional indices use `symbol,date,adjusted_close` and include `NIFTY_50`. India VIX uses `date,index_close`. Fundamentals require an original announcement date strictly before the forecast session. The report records matched input coverage and file hashes. The paper publication policy remains separate from this replay.

### Baseline-gated decision experiment

`baseline-gated-decisions-v1` compares two ridge classifiers on the same inputs and penalty. One gives each outcome class equal weight and the other gives each observation equal weight. A third candidate estimates the chance of a move beyond the Hold band and then estimates the direction of that move. Both ridge classifiers require support from the move model to issue Hold. In every candidate, weak evidence can return No call. Accuracy and coverage are reported together.

The selector uses only forecasts settled before the evaluation month, within a rolling two-year issue window. A candidate needs at least 96 matched calls, six distinct decision dates, and 25% coverage. On its issued calls it must lead each comparator by at least two percentage points and win at least as many dates as it loses against each comparator. The comparators are always Buy, trailing same-horizon momentum, and the majority outcome across the eight most recent settled issue dates. With no qualifying model, the selector issues No call. The reported hold bands and decision dates stay fixed across variants. [Research on selective classification and coverage](https://proceedings.neurips.cc/paper/2017/hash/4a8423d5e91fda00bb7e46540e2b0cf1-Abstract.html)

Add `--decision-policy-only` to the replay command above and use a distinct output directory. The report includes each candidate, the weighting comparison on their common calls, and the gated output. The prospective receipt evaluator also includes the experiment in its private report.

### Date-stamped earnings experiment

Add `--earnings-filings path/to/fundamentals_sample.csv` to the historical replay command and use a new output directory. The filing export must include `symbol,period_end,announce_date,consolidated,total_income_cr,pat_cr`. This experiment uses consolidated quarterly figures already published before the signal date. A date-only release is usable starting on the following session. A later reported correction applies only after its own announcement date. Same-day conflicts are rejected when the ordering is unknowable.

The experiment adds year-over-year total-income growth, the change in profit scaled by prior-year total income, current profit margin, year-over-year margin change, and days since announcement. It requires the same quarter from the preceding year, the latest result within 120 calendar days of announcement, and a period end within 210 days. Both ridge models use identical training and evaluation rows, where comparable filings and the necessary price history are available. The report compares all paired predictions and the subset within 30 calendar days of the release. This is a retrospective pilot based on a small public filing sample. It has no analyst expectations or complete financial statements. [Public as-reported filing sample](https://github.com/Finance-broski/pit-data-sample) · [NSE financial filings](https://www.nseindia.com/companies-listing/corporate-filings-financial-results)

### Probability and confidence experiment

Add `--probability-only` to a historical replay and choose its own output directory. The return-distribution candidate predicts a forward log return in units of recent stock volatility. The training loss gives equal total weight to each decision date. It converts the return estimate to Buy, Sell and Hold probabilities using the distribution of prior forecast errors, with original forecasts made out of sample and outcomes settled before the test month. It requires 90 such errors across six decision dates in the preceding two years. The comparable models are the two-stage move-and-direction fit and a smoothed outcome frequency from the eight most recent settled issue dates.

On the exact same supported calls, the report scores three-way accuracy and the multiclass Brier score, where lower is better. At 50%, 60%, 70%, 80%, and 90% minimum model probability it shows the number of calls, the number of decision dates, observed accuracy and coverage of all eligible decisions. A 90% model probability is an estimate. A tier with no calls has an undefined hit rate. The prospective receipt audit includes this offline comparison. [Proper scoring rules for probability forecasts](https://sites.stat.washington.edu/raftery/Research/PDF/Gneiting2007jasa.pdf)

The `settled-brier-pool-v1` blend uses a fixed grid of nonnegative weights in 25-point increments. Before each decision month, it selects weights with the lowest date-balanced Brier score on the three models' previously issued, settled forecasts. Until there are 90 matched forecasts across six decision dates, it uses settled outcome frequencies. Historical blend results are provisional and the ensemble remains a private research tool. [Research on combining probability forecasts](https://academic.oup.com/jrsssb/article/72/1/71/7076442)

### Freeze forward paper forecasts

```powershell
python scripts/prospective_probability.py capture .private/signal-validation/real-replay/tejhq-top-50.csv --source "TejHQ NSE adjusted bhavcopy" --output .private/signal-validation/prospective-probabilities
python scripts/prospective_probability.py score .private/signal-validation/real-replay/tejhq-top-50.csv .private/signal-validation/prospective-probabilities/2026-12-04.json
```

Capture uses the latest available close before the exchange date of issuance and writes one file per date without replacing an existing batch. The file includes the exact issue time, input checksum, model identifiers, and each model's original probabilities. Scoring waits for the close 20 or 63 sessions after the first session close following issuance. Use an updated, consistently adjusted price history to score settled calls. Missing stock endpoints are counted separately. The files are private paper forecasts and are not trade instructions. For assurance across market regimes, measure many forward batches after the policy has been frozen.

### Test the 90% accuracy target

The research replay's `--regime-tree-only` option evaluates shallow trees with market trend and volatility at their roots. Stock momentum, relative performance, volatility, drawdown, and beta split the stock groups. Each historical decision date contributes one unit of weight and thin groups fall back toward broader probabilities. The model uses only outcomes settled before the test month. The output reports ordinary Buy/Sell/Hold accuracy, a same-call constant-Buy baseline, and coverage and hit rates at the predeclared probability levels. This challenger is measured separately from the previously frozen forward policy.

```powershell
python scripts/verify_probability_target.py .private/signal-validation/adjusted-closes.csv .private/signal-validation/prospective-probabilities/2026-12-04.json --calendar .private/signal-validation/nifty500tri.csv
```

Pass all frozen batches for the same policy in chronological evaluation. The verifier uses an official exchange-session calendar and the same entry, exit, and Hold definitions. It retains the earliest non-overlapping holding windows from the frozen batches, including windows where the 90% probability tier abstains. It reports coverage against eligible stock windows and keeps unresolved endpoints visible. For uncertainty it weights each scored holding window equally and reports a one-sided, time-uniform 95% lower bound for the average conditional accuracy across those windows. This treats correlated stocks within one batch as one observation for the bound and permits repeated checks. A batch with no qualifying forecasts has no measured tier accuracy. The bound describes accumulated forward evidence for the specified tier, horizon, policy, and sample. [Time-uniform confidence sequences](https://projecteuclid.org/journals/annals-of-statistics/volume-49/issue-2/Time-uniform-nonparametric-nonasymptotic-confidence-sequences/10.1214/20-AOS1991.full)

### Test exchange-wide market breadth

The `exchange-breadth-ablation-v1` comparison uses the exchange-wide share of advancing stocks, the share with positive 20-session returns, and the interquartile range of daily stock returns. It adds trailing participation and dispersion and fixed interactions with individual stock momentum and beta. To avoid survivor selection, the export uses each session's traded NSE EQ records portfolio-wide. Returns pair matching ISINs on the exact comparison sessions. Forecasts are after-close and require completed exchange data for that session.

```powershell
python scripts/build_market_breadth.py --input-dir .private/signal-validation/real-replay --through 2026-12-03 --output .private/signal-validation/real-replay/nse-breadth.csv
python scripts/replay_market_accuracy.py .private/signal-validation/real-replay/tejhq-top-50.csv --source "TejHQ NSE adjusted bhavcopy" --through 2026-12-03 --market-breadth .private/signal-validation/real-replay/nse-breadth.csv --output .private/signal-validation/real-replay/tejhq-breadth
```

The two fits use identical inputs apart from the breadth columns, identical training and evaluation rows, and equal weight per decision date in training. Buy, Sell and Hold definitions stay fixed. The report shows the matched accuracy, Brier score, rates at the fixed confidence thresholds, and how gains or losses are distributed across signal dates. The secondary price panel uses the same NSE breadth calendar, so the two runs are robustness checks on overlapping market periods. [TejHQ archive](https://huggingface.co/datasets/tejhq/indian-markets) · [Research on market breadth](https://www.sciencedirect.com/science/article/pii/S0264999319312982)

### Train the compact market Transformer

```powershell
python scripts/replay_stock_transformer.py .private/signal-validation/real-replay/tejhq-top-50.csv --source "TejHQ NSE adjusted bhavcopy" --through 2026-12-03 --breadth .private/signal-validation/real-replay/nse-breadth.csv --filings .private/signal-validation/real-replay/fundamentals_sample.csv --output .private/signal-validation/real-replay/tejhq-transformer
```

This numerical attention model learns from eight consecutive five-session tokens. It takes in price changes, volume where available, volatility, market and stock indicators, exchange breadth, chart tags, and earnings available before each token's cutoff. The final token also contains the existing validated price-metric snapshot. Missing observations are represented explicitly. Earnings coverage is limited to the dated filing pilot, and the price-only secondary archive has no observed volume to supply. The model has a small trained attention block and Buy/Sell/Hold output head.

The model refits quarterly using outcomes settled before the quarter. Its normalization is fitted on the same earlier data. The report compares its predictions with a linear snapshot model and constant-Buy outcomes on identical evaluation rows. It records the number of usable feature channels, model size, all lookback and hold settings, input hashes, and accuracy and coverage for the fixed confidence levels. Each NPZ checkpoint is the last fitted fold and can be loaded with the private research model loader. The experiments stay offline. [Time-series Transformers with patch tokens](https://openreview.net/forum?id=Jbdc0vTOcol)

### Pretrain across a broader NSE sample

The `disjoint-nse-pretraining-v1` experiment initializes the same attention model on earlier resolved outcomes from stocks outside the evaluation cohort. The archive builder ranks NSE EQ stocks by median positive turnover from October through December 2019 and requires at least 55 sessions in that selection window. It exports the top 200 names through 2022. The replay removes every stock symbol in the original target cohort from that source. Both the archived price rows and the pretraining outcomes precede the first evaluation date.

Use `scripts/build_training_universe.py --help` for the archive command. Add `--pretraining-prices .private/signal-validation/real-replay/tejhq-pretraining-200.csv` to the Transformer replay command and use a new output directory. The optional `--horizon swing` or `--horizon long_term` runs one horizon. Each quarterly fit starts from the same pretrained checkpoint with a fresh optimizer and keeps the original feature normalization. The model then trains on the target cohort's resolved history while keeping the original forecast dates and Buy/Sell/Hold definitions. Compare the original and pretrained versions on matching symbol, issue, entry, and exit dates. These historical periods have been used in earlier research and the forward validation remains separate. [Time-series pretraining research](https://www.amazon.science/publications/chronos-learning-the-language-of-time-series)

The demo audit used generated stock data and next-open entries. Its results apply to that fixture and evaluation convention. Prospective live accuracy remains unmeasured. A higher candidate hit rate on fewer calls can reflect coverage selection. Compare the benchmark-relative hit rate, absolute hit rate, retained coverage and return of both sides across held-out periods. Review dependence among stocks and market regimes before interpreting uncertainty. Set enough data aside for a prospective test, and keep the production thresholds fixed until the independent results have been reviewed. [CFA Institute Investment Model Validation](https://rpc.cfainstitute.org/research/foundation/2024/investment-model-validation) · [Probability of Backtest Overfitting](https://escholarship.org/uc/item/4w1110bb)

### Recalibrate move size and direction

Run `scripts/recalibrate_stock_forecasts.py <horizon-calls.csv> --horizon swing --output <private-output>` on archived Transformer and linear-model predictions. The comparison fits separate move-size and conditional direction probabilities using only saved predictions that settled before the test month. Each training date contributes equal total weight. The audit uses the original Hold band and includes a fixed 60% paper-research tier, with explicit No call outcomes and baselines on identical calls. It measures both classification accuracy and probability error. The recalibrator remains offline. [Probabilistic recalibration research](https://repository.library.noaa.gov/view/noaa/57494)

The private daily report also checks frozen paper forecasts independently from the chat receipt archive. It uses the official benchmark session calendar and the same reviewed adjusted stock closes as the live-receipt audit when that export is available. It reports pending horizons and missing inputs before any settled accuracy becomes available.

### Load a separate private paper-market snapshot

```powershell
python scripts/import_paper_market.py .private/signal-validation/real-replay/tejhq-top-50.csv --calendar .private/signal-validation/nifty500tri.csv --batch .private/signal-validation/prospective-probabilities/2026-12-04.json --as-of 2026-12-04 --source "TejHQ NSE adjusted bhavcopy, private personal research" --revision 6a1e7a4
python scripts/daily_signal_report.py --as-of 2026-12-04
```

The importer reads vendor-adjusted closes for the frozen paper cohort and checks them against the supplied benchmark sessions. It stores an immutable snapshot and a provenance manifest with input checksums, date coverage and stock counts. Missing closes stay missing. For future refreshes, use a dated adjusted export on a consistent basis and the corresponding benchmark calendar. Repeat the import to register it. A snapshot that ends before the registered data is rejected. The daily audit verifies the snapshot's checksum and uses it only for paper forecasts when the independently reviewed stock export is absent.

The initial sample is scoped to private personal research under the source terms. The production receipt audit still uses the approved `adjusted-closes.csv` workflow and original receipts. Record the vendor revision and calendar when refreshing. [TejHQ source terms](https://tejhq.dev/data-terms) · [NSE Indices historical data](https://www.niftyindices.com/reports/historical-data)

### Register the paper forecast before evaluating it

```powershell
python scripts/prospective_probability.py register .private/signal-validation/prospective-probabilities/2026-12-04.json --ledger .private/signal-validation/paper-ledger
```

Registration writes an immutable record of the original file hash, issue time, price cutoff, probabilities' model policy, and the action counts under the frozen 90% research threshold. A later registration is recorded at its actual time. Raw factor values absent from the original batch remain unavailable. New captures save the numeric inputs used for each forecast, the individual probabilities, the fixed decision, and a trace checksum. Add `--ledger .private/signal-validation/paper-ledger` to the capture command to register new files automatically and to the target verifier to require registered originals. The daily report checks registrations when present and displays No call counts alongside pending paper forecasts.

### Sprint 3 — Verify earnings and test the market reaction

The [verified earnings manifest](verified-earnings-pilot.csv) records ten quarterly observations across Infosys, TCS, HDFC Bank and ICICI Bank with period end, publication date, source page and amounts in ₹ crore. The technology companies' consolidated profit is before attribution to minority interests. The banks use the consolidated net profit rows after minority interests. Each year-over-year comparison uses the same company's reporting basis. The overlay replaces the same issuer, period and publication date when primary evidence corrects the archive. Later publications retain their own dates.

```powershell
python scripts/replay_market_accuracy.py .private/signal-validation/real-replay/tejhq-top-50.csv --source "TejHQ 50 stock NSE adjusted history" --through 2026-12-03 --earnings-filings .private/signal-validation/real-replay/fundamentals_sample.csv --verified-filings docs/verified-earnings-pilot.csv --earnings-events --output .private/signal-validation/real-replay/tejhq-sprint3-earnings-events
```

The candidate adds the close-to-close reaction relative to the replay's market proxy, the next two sessions of market-relative follow-through, and the initial reaction relative to the fixed IT and bank peer groups where at least two other stocks have matching closes. A date-only filing uses the last close strictly before the publication date and the first close strictly after it. The replay only uses price intervals complete by the forecast cutoff. Both fits retain the same filing features and use the same training and test rows. The report includes the prior 30 calendar days as a subset. Most historical observations in this experiment come from the secondary archive.

| Adjusted price archive | Horizon | Paired calls | Filings and prices | With reaction |
| --- | ---: | ---: | ---: | ---: |
| TejHQ through December 3, 2026 | 20 sessions | 338 | 36.69% | 37.57% |
| TejHQ through December 3, 2026 | 63 sessions | 107 | 37.38% | 36.45% |
| Finance-broski through June 10, 2026 | 20 sessions | 351 | 36.47% | 36.75% |
| Finance-broski through June 10, 2026 | 63 sessions | 110 | 41.82% | 42.73% |

### Sprint 4 — Test separate Sell and Hold decisions

```powershell
python scripts/replay_action_specialists.py .private/signal-validation/real-replay/tejhq-top-50.csv .private/signal-validation/real-replay/tejhq-blended --output .private/signal-validation/real-replay/tejhq-sprint4-specialists
```

The move-size fit combines the original probability of leaving the Hold band with trailing 20-session volatility, scaled to the holding period and compared with the width of the band. The direction fit combines the original probability of a rise conditional on a move with volatility-adjusted trailing momentum. The historical prices must match the original replay input hash. The fit uses forecasts with outcomes settled before each test month and weights training dates equally.

The paper decision gate learns a separate probability threshold for each action from prior settled specialist forecasts. A tier needs at least 48 comparable cases across six decision dates, at least 55% date-weighted precision and at least three percentage points of lift over trailing momentum. Sell and Hold also need the same lift over always Buy. A missing tier or a forecast below its threshold gives No call. The report compares the specialists, the original blend, always Buy and trailing momentum on identical cases. It also scores the calibration and precision of each action's probability at fixed levels, including cases where another action has the highest probability. The decision gate is a historical experiment. The frozen 90% prospective target has its own audit.

| Adjusted price archive | Horizon | Specialist accuracy | Original blend | Always Buy | Paired calls |
| --- | ---: | ---: | ---: | ---: | ---: |
| TejHQ through December 3, 2026 | 20 sessions | 43.92% | 42.06% | 44.32% | 1,769 |
| TejHQ through December 3, 2026 | 63 sessions | 43.59% | 38.46% | 37.73% | 273 |
| Finance-broski through June 10, 2026 | 20 sessions | 42.53% | 38.88% | 42.57% | 2,464 |
| Finance-broski through June 10, 2026 | 63 sessions | 38.26% | 44.05% | 37.94% | 311 |

The gate issued 48 TejHQ 20-session Buy calls on one date and matched 28 outcomes. It issued zero Sell or Hold calls across both data sets and zero calls of any kind in the other three tests. This yields 2.28% coverage for that one experiment. The 58.33% precision equals the original blend and always Buy on those same calls. The two archives overlap in time and provide a robustness comparison. These results leave the 90% prospective accuracy target unverified.

### Sprint 5 — Lock and compare a candidate forward

The candidate selection used 1,035 settled TejHQ 20-session forecasts across 23 dates, ending on December 31, 2024. Each date contributed equal weight. The strongest of the four archived probability models used frequencies from recent settled outcomes and reached 44.06%. The original blend reached 41.35%, always Buy reached 47.34%, and trailing momentum reached 37.39% on the identical historical cases. The comparison is a private paper trial.

```powershell
python scripts/paper_signal_trial.py --trial-dir .private/signal-validation/paper-trial lock .private/signal-validation/real-replay/tejhq-blended .private/signal-validation/prospective-probabilities/2026-12-04.json
python scripts/paper_signal_trial.py --trial-dir .private/signal-validation/paper-trial pair .private/signal-validation/prospective-probabilities/2026-12-04.json .private/signal-validation/paper-ledger .private/signal-validation/real-replay/tejhq-top-50.csv
python scripts/daily_signal_report.py --as-of 2026-12-04
```

The locked protocol fixes the model family, cohort, Hold bands, 90% probability tier, 20% minimum coverage, and window selection rule. The first register pairs the stored forecasts and both baselines for 45 stocks on December 4, 2026. Its timestamp records when the comparisons were frozen. It checks the original ledger and computes each momentum benchmark from the exact original price archive. Future pairing waits for a confirmed trading date and the previous trading session's adjusted prices. The existing daily audit reads the private price archive and benchmark calendar as supplied. It reports a stale feed when those files need a refresh.

The daily report scores the candidate, original blend, always Buy and same-horizon momentum against identical realized outcomes. It reports results for all matched forecasts and the subset where the candidate qualified, with equal weight for independent, non-overlapping holding windows. Reports show pending windows, missing prices, abstentions and coverage against the locked cohort. The high-confidence accuracy milestone requires the coverage floor and a time-uniform 95% lower accuracy bound above 90%. Any change in live publication requires separate review of forward baseline performance.

### Train stock-level probability challengers

```powershell
$data = ".private/signal-validation/real-replay"
python scripts/train_stock_factors.py "$data/tejhq-top-50.csv" "$data/tejhq-blended" --secondary-prices "$data/prices_sample.csv" --secondary-baseline "$data/pit-blended" --pretraining-prices "$data/tejhq-pretraining-200.csv" --output "$data/stock-factors"
python scripts/train_stock_factors.py "$data/tejhq-top-50.csv" "$data/tejhq-blended" --secondary-prices "$data/prices_sample.csv" --secondary-baseline "$data/pit-blended" --stack --output "$data/stock-probability-stack"
```

The factor experiment uses trailing risk relative to the Hold band, volatility change, drawdown, downside frequency, peer-relative momentum and market participation. It trains separate adjustments for move size and direction. Its broader archive contributes observations from 137 symbols outside both evaluation panels through December 2022. The configuration for each horizon was chosen on earlier outcomes settled through December 2024. The factor experiment failed to beat the strongest existing comparators in the later replay. [Research on momentum and volatility as predictive features](https://www.nber.org/papers/w25398)

The stacking experiment reuses the original out-of-sample probabilities from the return-distribution and two-stage stock models. It tests a regularized two-head calibration using the models' disagreement, volatility, relative momentum and market trend. It also fits a single mixing weight to minimize Brier loss, with the fit drawn toward a 50/50 blend, and reports that blend separately. Monthly fits see only forecasts settled before the month begins and give each issue date equal weight. The output includes probabilities on the exact matched calls and the latest monthly model weights. The primary December 2026 swing fit used 2,110 settled forecast rows through November 9.

| Historical evaluation from January 2025 | Matched calls | Locked paper model | Learned blend | Always Buy | Stronger existing stock model |
| --- | ---: | ---: | ---: | ---: | ---: |
| TejHQ, 20 sessions | 960 | 32.40% | 44.38% | 44.69% | 45.00% |
| TejHQ, 63 sessions | 273 | 37.73% | 42.12% | 37.73% | 45.05% |
| Finance-broski, 20 sessions | 1,253 | 25.14% | 40.30% | 39.27% | 40.94% |
| Finance-broski, 63 sessions | 311 | 37.94% | 43.73% | 37.94% | 45.02% |

The calibrated two-head variant scored 43.44% on the primary 20-session calls and 42.12% on the primary 63-session calls. No new model forecast reached 90% probability on either panel. These panels overlap and their history has been used in previous research, so they provide retrospective evidence. The challengers are private research models.

### Stagger training and audit call confidence

```powershell
$data = ".private/signal-validation/real-replay"
python scripts/replay_dense_training.py "$data/tejhq-top-50.csv" "$data/tejhq-blended" --secondary-prices "$data/prices_sample.csv" --secondary-baseline "$data/pit-blended" --breadth "$data/nse-breadth.csv" --learned-blend "$data/stock-probability-stack" --trade-partitions "$data" --output "$data/staggered-training"
python scripts/replay_call_reliability.py "$data/tejhq-top-50.csv" "$data/tejhq-blended" --output "$data/staggered-training/tejhq-reliability.json"
python scripts/replay_call_reliability.py "$data/prices_sample.csv" "$data/pit-blended" --output "$data/staggered-training/pit-reliability.json"
```

The staggered fit trains every five sessions and scores on the original non-overlapping decisions. It uses only training outcomes settled before the test month and shares each holding-length block's training weight across its dates. The comparison tests exchange turnover, number of trades and average trade size relative to their trailing baselines. It also tests separate estimates for market return and each stock's excess return, then recombines them against the absolute Hold boundaries. Its prediction-error distribution uses earlier out-of-sample forecasts that have already settled. [Overlapping returns and predictability](https://www.nber.org/papers/w11841) · [Cross-sectional return prediction](https://onlinelibrary.wiley.com/doi/full/10.1111/jofi.13199)

| Evaluation panel | Horizon | Calls | Prior learned blend | Staggered fit | With trade activity | Market and stock split |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| TejHQ | 20 sessions | 960 | 44.38% | 44.69% | 44.69% | 43.33% |
| TejHQ | 63 sessions | 273 | 42.12% | 37.73% | 37.73% | 36.63% |
| Finance-broski | 20 sessions | 1,253 | 40.30% | 39.19% | 39.11% | 39.03% |
| Finance-broski | 63 sessions | 311 | 43.73% | 37.94% | 37.94% | 47.91% |

The final primary 20-session staggered fit used 9,141 training rows across 47 holding-length blocks. The sparse fit used 2,167 rows across 46 blocks. Their classification accuracy equalled always Buy in this sample. Trade-activity inputs were available on all paired rows. The split model's secondary 63-session gain reversed in the primary sample.

The reliability audit keeps the proposed Buy, Sell, or Hold action fixed and learns when the two-model consensus is likely to be right. It measures confidence against past mistakes, model disagreement, price volatility, relative momentum and market trend. On the primary 20-session sample, the raw 55% tier was right on 92 of 155 calls that cleared the threshold, or 59.35%, at 16.15% coverage. Always Buy was right on 88 of those same calls, and either of the stock models was right on 92. The learned reliability tier was right on 21 of 40 calls and had 4.17% coverage. Confidence calibration results varied across the archives. There were zero qualifying calls at the 90% reliability tier.

### Verify earnings surprises before testing their value

The [verified filing manifest](verified-earnings-pilot.csv) covers 18 quarterly disclosures across six issuers. The [preview manifest](earnings-preview-pilot.csv) records 11 dated estimates for TCS, Infosys, HCLTech and Tech Mahindra during the September quarters of 2024 to 2026. Every pair uses consolidated revenue from operations in ₹ crore. Each estimate is a single broker's published estimate. The replay requires a date strictly before the original announcement and uses the original result. It rejects mismatched periods or reporting bases, duplicates and same-day estimates. [BOBCAPS 2024 preview](https://www.barodaetrade.com/Reports/ITServices-Q2FY25Preview10Oct24-Research.pdf) · [JM Financial 2025 preview](https://jmflresearch.com/JMnew/JMCRM/analystreports/pdf/ITServices_Preview_2QFY26_1Oct25.pdf#page=2) · [JM Financial 2026 preview](https://jmflresearch.com/Download?DownloadType=show&ReportId=22593#page=3)

```powershell
$data = ".private/signal-validation/real-replay"
python scripts/replay_earnings_surprises.py "$data/tejhq-top-50.csv" "$data/tejhq-blended" --verified-filings docs/verified-earnings-pilot.csv --previews docs/earnings-preview-pilot.csv --output "$data/tejhq-earnings-surprise"
python scripts/replay_earnings_surprises.py "$data/prices_sample.csv" "$data/pit-blended" --verified-filings docs/verified-earnings-pilot.csv --previews docs/earnings-preview-pilot.csv --output "$data/pit-earnings-surprise"
```

Each pair forecasts after the first market close strictly later than the announcement date, with entry at the next session close. The underlying probability model sees price and technical inputs, including volume where observed, and fits only already settled historical forecasts. The second arm changes Buy and Sell probability weights symmetrically with a fixed, bounded function of the percentage revenue surprise. Both arms use identical observed holding windows and the existing Hold bands. The secondary price input has no observed trading volume. The pilot explores the value of a revenue surprise and has few independent results seasons.

| Adjusted price archive | Horizon | Paired calls | Baseline accuracy | With revenue surprise |
| --- | ---: | ---: | ---: | ---: |
| TejHQ through December 3, 2026 | 20 sessions | 11 | 36.36% | 36.36% |
| TejHQ through December 3, 2026 | 63 sessions | 7 | 57.14% | 57.14% |
| Finance-broski through June 10, 2026 | 20 sessions | 5 | 60.00% | 60.00% |
| Finance-broski through June 10, 2026 | 63 sessions | 5 | 40.00% | 40.00% |

The adjustment changed probabilities and produced the same Buy, Sell and Hold labels in every pair. Probability error decreased in three comparisons and increased slightly in the primary 20-session comparison. The primary 63-session replay still had four pending exits. The two archives include overlapping issuer events.

### Require fresh evidence for each selective action

```powershell
python scripts/paper_signal_trial.py --trial-dir .private/signal-validation/paper-trial lock-actions
python scripts/daily_signal_report.py --as-of 2026-12-05
```

The existing daily paper report checks Buy, Sell and Hold independently at the locked 90% probability threshold. It counts original forecasts issued and paired after the action policy was locked. Each action needs at least 5% coverage across all eligible stocks, 20% of that action's proposals, 30 scored calls and eight non-overlapping windows. Missing qualifying outcomes block approval. Buy must beat trailing momentum. Sell and Hold must beat both trailing momentum and Always Buy. The audit compares identical stock calls, gives equal weight to each holding window, requires at least three percentage points of observed lift, and requires its time-uniform 95% lower bound on lift to exceed zero across the tested action comparisons. The private report also shows whether all three actions have passed for each horizon.

### Replay reported profit against dated expectations

The [profit-preview manifest](earnings-profit-preview-pilot.csv) adds ten pre-announcement estimates for consolidated earnings attributable to owners. The [filing manifest](verified-earnings-pilot.csv) stores that measure separately from total consolidated profit. Coverage uses the same issuer, quarter and reporting basis across the forecast and original filing. The TCS September 2026 profit estimate is absent from the joint test because the broker report's prior-quarter profit reference and the reported owners' profit had different bases. That event remains in the revenue-only pilot. [JM Financial 2026 preview](https://jmflresearch.com/Download?DownloadType=show&ReportId=22593#page=3) · [TCS consolidated quarterly results](https://www.tcs.com/content/dam/tcs/pdf/discover-tcs/investor-relations/corporate-actions/2026-27/financial-results-qtr-sep-30-2026.pdf#page=8)

```powershell
$data = ".private/signal-validation/real-replay"
python scripts/replay_earnings_surprises.py "$data/tejhq-top-50.csv" "$data/tejhq-blended" --verified-filings docs/verified-earnings-pilot.csv --previews docs/earnings-preview-pilot.csv --profit-previews docs/earnings-profit-preview-pilot.csv --output "$data/tejhq-profit-surprise"
python scripts/replay_earnings_surprises.py "$data/prices_sample.csv" "$data/pit-blended" --verified-filings docs/verified-earnings-pilot.csv --previews docs/earnings-preview-pilot.csv --profit-previews docs/earnings-profit-preview-pilot.csv --output "$data/pit-profit-surprise"
```

The joint replay compares four forecasts on the same stock dates and outcomes. It uses the baseline price model, then tests revenue alone, owners' profit alone and both together. A five-percent profit surprise is the scale of the bounded profit adjustment. The joint response averages the two log weights and retains the same cap used by each separate response. The report shows changes from the revenue-only action and tracks opposing revenue and profit surprises. All four forecasts are measured on the subset with both estimates and settled prices. The private daily action policy scores its own frozen, prospective forecasts independently.

| Adjusted price archive | Horizon | Paired calls | Baseline accuracy | Revenue only | Profit only | Revenue and profit |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| TejHQ through December 3, 2026 | 20 sessions | 10 | 30.00% | 30.00% | 30.00% | 30.00% |
| TejHQ through December 3, 2026 | 63 sessions | 7 | 57.14% | 57.14% | 57.14% | 57.14% |
| Finance-broski through June 10, 2026 | 20 sessions | 5 | 60.00% | 60.00% | 20.00% | 60.00% |
| Finance-broski through June 10, 2026 | 63 sessions | 5 | 40.00% | 40.00% | 0.00% | 40.00% |

On the primary 20-session sample, revenue and owners' profit surprises had opposite signs in six of ten calls. Adding profit to revenue changed one call and produced the same number of correct outcomes. The other paired samples had no combined-action changes. The joint adjustment's probability error improved relative to revenue alone in the primary 20-session sample and worsened in the other three comparisons. The panel counts overlap across the two archives. These results support keeping profit evidence separate from the production decision until a larger forward comparison is available.

### Inspect quarterly evidence in Research

The stock Brief displays reviewed quarterly estimates and original results for TCS, Infosys, HCLTech and Tech Mahindra. Each covered quarter shows the metric basis, expected and reported values, the difference, and both source dates and links. The Research page opens the most recent reviewed quarter and lets users select an earlier one. An issuer-only view remains available when that stock has no quote in the current dataset. Missing comparable profit stays unavailable. The API excludes filings on or after an explicit historical cutoff.

**Ask about this quarter** sends the selected period to a source-only answer in Analysis chat. Its receipt saves the original report and broker preview. The signal accuracy audit excludes those receipts from its Buy, Sell and Hold samples.

Regenerate the bundled quarterly catalog after reviewing changes to the public manifests. The generator packages only the reviewed source files in this directory.

```powershell
python scripts/build_issuer_quarterly_catalog.py
python scripts/build_issuer_quarterly_catalog.py --check
```

### Learn when to switch between stock models

```powershell
$data = ".private/signal-validation/real-replay"
python scripts/replay_stock_selector.py "$data/tejhq-top-50.csv" "$data/tejhq-blended" --output "$data/tejhq-stock-selector"
python scripts/replay_stock_selector.py "$data/prices_sample.csv" "$data/pit-blended" --output "$data/pit-stock-selector"
```

The selector starts with the existing two-stage model at 20 sessions and the existing return-distribution model at 63 sessions. Both arms use the same dated forecasts and adjusted-price outcomes. When their actions differ, the selector estimates the historical accuracy gain from switching. Its inputs are the proposed actions, differences in the models' probabilities, volatility relative to the Hold band, changes in volatility, relative stock momentum, market trend, and recent downside frequency. Monthly fits use at most 1,096 days of issue history, require outcomes settled before the first of the month, and give each issue date equal total training weight. A switch requires at least 70 disagreements in training, at least 24 examples of its action pair over four issue dates, and an estimated gain of three percentage points or more. A separate adaptive probability blend minimizes Brier loss. [Adaptive mixtures of local experts](https://www.cs.toronto.edu/~hinton/absps/jjnh91.pdf)

| Historical evaluation from January 2025 | Paired calls | Existing model | Selector | Adaptive blend | Switched calls | Net additional correct calls |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| TejHQ, 20 sessions | 960 | 45.00% | 45.31% | 44.48% | 8 | 3 |
| TejHQ, 63 sessions | 273 | 45.05% | 45.42% | 41.76% | 13 | 1 |
| Finance-broski, 20 sessions | 1,253 | 40.94% | 41.26% | 41.18% | 19 | 4 |
| Finance-broski, 63 sessions | 311 | 45.02% | 45.02% | 44.05% | 0 | 0 |

Switches occurred on three dates in each comparison with a positive gain. The primary 20-session model improved on two of those dates and tied on the third. The primary 63-session model improved on two and worsened on one. The secondary 20-session model improved on one, worsened on one and tied on one. The secondary 63-session market-and-stock split from the staggered replay still had the higher historical score of 47.91%. No selector forecast reached 90% probability. The overlapping archives and small number of changed dates make this preliminary evidence. The replay saves the feature order and coefficients for the latest monthly fit, the paired calls, and date-level switch counts. This experiment runs in private research. The prospective score continues to come from the separately frozen paper trial.

### Replay volatility-scaled historical analogues

The experiment estimates Buy, Sell, and Hold probabilities from the distribution of settled historical returns. It scales each return using volatility measured at the original issue date and converts it back using the forecast stock's current volatility. The volatility estimate pools 5-, 20-, and 63-session daily returns. The regime model weights historical cases by broad market trend and risk, stock relative momentum, and volatility rank. The exchange version also uses NSE participation, cross-sectional dispersion, and India VIX from the forecast session. The Hold adjustment averages the estimated and selector Hold probabilities and preserves the selector's relative Buy and Sell odds.

The feature choices draw on research into [momentum, liquidity, and volatility](https://www.nber.org/papers/w25398), [multi-horizon volatility](https://doi.org/10.1093/jjfinec/nbp001), and [forecast combinations](https://doi.org/10.1093/rfs/hhp063). Those studies measure different outcomes. The three-way labels and results below belong to this replay.

Use `replay_market_accuracy.py --probability-only` to generate the original probability archives with the same adjusted-price files and source cutoffs. The primary and secondary archives use the default chronology and end on 3 December 2026 and 10 June 2026 respectively. The earlier Finance-broski archive uses `--history-from 2012-01-01 --train-from 2013-02-01 --holdout-from 2015-01-01 --through 2018-12-31`. The primary input uses [TejHQ revision `6a1e7a4`](https://huggingface.co/datasets/tejhq/indian-markets/tree/6a1e7a4/prices_adjusted) and the previously defined 50-stock cohort. The secondary and earlier samples use [`prices_sample.csv` from Finance-broski revision `2bfc036`](https://github.com/Finance-broski/pit-data-sample/tree/2bfc0364ebc0f1323bb3fff19174535aac3cc4c2). Generate breadth with `build_market_breadth.py` using the 2013–2026 NSE partitions at the same TejHQ revision. Export `date` and `close` from the [pinned India VIX series](https://huggingface.co/datasets/vishnun0027/indian-market-historical-ohlcv/blob/8ad0c0fd8f2847812be969817b295883631dbd94/indices/INDIA_VIX.parquet) as `date,index_close`.

```sh
python scripts/replay_regime_analogues.py tejhq-top-50.csv tejhq-blended \
  --secondary-prices prices_sample.csv --secondary-baseline pit-blended \
  --earlier-prices prices_sample.csv --earlier-baseline pit-earlier \
  --breadth nse-breadth.csv --vix india-vix.csv --output analogue-research.json
```

The replay trains on five-session-spaced issue dates from the preceding four years. Each monthly fit uses returns that settled strictly before that month and shares weight across overlapping cases in each holding-length block. Predictions use the original issue dates, next-session adjusted close entry, and Hold bands. The report records input hashes, coverage, paired changes in correct calls, Brier scores and exploratory intervals that resample groups of adjacent issue dates. The intervals are descriptive because there are few issue dates, particularly for the 63-session horizon.

| Historical panel | Horizon | Matched calls / dates | Stock selector | Exchange Hold adjustment | Primary-development selection | Always Buy |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| TejHQ, 2025–2026 | 20 sessions | 960 / 21 | 45.31% | 45.52% | 44.17% | 44.69% |
| TejHQ, 2025–2026 | 63 sessions | 273 / 6 | 45.42% | 43.96% | 41.39% | 37.73% |
| Finance-broski, 2025–2026 | 20 sessions | 1,253 / 16 | 41.26% | 41.42% | 40.46% | 39.27% |
| Finance-broski, 2025–2026 | 63 sessions | 311 / 4 | 45.02% | 46.30% | 44.37% | 37.94% |
| Finance-broski, 2016–2018 | 20 sessions | 3,176 / 34 | 40.68% | 40.65% | 42.82% | 43.42% |
| Finance-broski, 2016–2018 | 63 sessions | 838 / 9 | 30.55% | 30.07% | 35.44% | 42.36% |

On the two recent 20-session panels, the exchange Hold adjustment made two additional correct calls per panel and lowered Brier scores from 0.6416 to 0.6406 and from 0.6404 to 0.6361. The periods overlap. The adjustment made one fewer correct 20-session call on the earlier panel, and 63-session results varied across panels. The existing fixed Hold decision was rerun as a reference. It measured 45.21% and 44.32% on the primary 20- and 63-session panels, and 41.66% and 50.80% on the secondary panels.

Selecting by primary-development accuracy weighted equally by issue date chose the regime distribution at 20 sessions and the exchange direction adjustment at 63 sessions. Both underperformed the selector on the two later panels. The earlier slice is a stress test from a previously researched archive. No new model reached 90% probability on a scored final call. There is insufficient evidence to promote a challenger into published forecasts.

The fixed-coverage audit retains about 20% of calls on each issue date, ranked by the model’s highest class probability. It scores the selector, Always Buy, and same-horizon momentum on the exact calls retained by the blend. The selector also receives the same call budget using its own ranking. Coverage uses matched historical calls with realized outcomes. The retained score is a historical hit rate, and the 20% budget is distinct from a probability cutoff.

| 63-session sample | Retained calls / dates | Blend on its retained calls | Selector on those same calls | Always Buy on those same calls |
| --- | ---: | ---: | ---: | ---: |
| TejHQ, 2025–2026 | 54 / 6 | 55.56% | 53.70% | 40.74% |
| Finance-broski, 2025–2026 | 62 / 4 | 59.68% | 59.68% | 37.10% |
| Finance-broski, 2016–2018 | 167 / 9 | 39.52% | 37.72% | 46.11% |

On the blend’s retained 63-session calls, changing the action produced one additional correct call on TejHQ and zero on recent Finance-broski. The earlier results fell below Always Buy and momentum. For 20 sessions, giving each model its own call ranking produced 44.44% versus 48.15% for the selector on TejHQ and 42.80% versus 43.60% on the recent Finance-broski panel. These retrospective results support measuring ranking and action separately in a forward test.

### Train on a broader NSE liquidity cohort

This replay tests whether a wider pool can learn Sell and Hold patterns missed by the selector. Every tenth NSE session, it ranks names with 63 consecutive observed daily prices by their trailing 20-session median traded value and takes up to 350 stocks. It builds a price-only forecast and an otherwise identical forecast with turnover rank, turnover change, illiquidity, and a liquidity–momentum interaction. The feature design draws on research on [stock return predictors](https://www.nber.org/papers/w25398) and [liquidity and momentum in Indian equities](https://doi.org/10.1016/j.pacfin.2023.102193). The training cohort and its features use only observations through the decision date.

Each quarterly fit uses the prior four years and only trains on outcomes that settled strictly before the quarter. Training weights reduce the influence of overlapping holding windows. The comparison keeps the original 20- and 63-session issue dates, next-session adjusted close entry, absolute Hold bands and outcome archive for each panel. The cohort blend learns separate weights for Hold and Sell given a move using earlier matched predictions. The market-relative variants remove the broad model’s average probability for the date before adding its stock-level odds to the selector. That daily average uses the liquidity-ranked universe visible on the date, including names whose future outcomes are unavailable.

```sh
python -m pip install duckdb scikit-learn==1.8.0
python scripts/replay_liquidity_pool.py --nse-partitions nse-adjusted \
  --primary tejhq-top-50.csv tejhq-blended \
  --secondary prices_sample.csv pit-blended \
  --earlier prices_sample.csv pit-earlier --output liquidity-pool.json
```

Use the 2013–2026 NSE adjusted Parquet files from [TejHQ revision `6a1e7a4`](https://huggingface.co/datasets/tejhq/indian-markets/tree/6a1e7a4/prices_adjusted) and the same original probability archives as the volatility-scaled replay. Each fit had up to 34,126 settled rows. Forecasts matched all final evaluation calls in all three panels. The report records the input hashes, the cutoff and training counts for each fit, the paired change in correct calls, recall for each action, and balanced accuracy. Balanced accuracy is the mean of the Buy, Sell and Hold recall rates.

| Historical panel | Horizon | Calls | Selector | Broader price-only | Primary-development choice |
| --- | ---: | ---: | ---: | ---: | ---: |
| TejHQ, 2025–2026 | 20 sessions | 960 | 45.31% | 43.12% | 44.69% |
| Finance-broski, 2025–2026 | 20 sessions | 1,253 | 41.26% | 33.60% | 41.66% |
| Finance-broski, 2016–2018 | 20 sessions | 3,176 | 40.68% | 46.38% | 42.00% |
| TejHQ, 2025–2026 | 63 sessions | 273 | 45.42% | 40.66% | 38.10% |
| Finance-broski, 2025–2026 | 63 sessions | 311 | 45.02% | 48.87% | 50.48% |
| Finance-broski, 2016–2018 | 63 sessions | 838 | 30.55% | 36.99% | 29.83% |

On the main 20-session panel, the broader price-only classifier caught 149 of 315 Sell outcomes versus 43 for the selector. Sell recall increased from 13.65% to 47.30%, while Sell precision fell from 38.74% to 36.43%. Balanced accuracy increased from 35.16% to 36.66%. Overall accuracy fell by 21 correct calls. The older price-only result beat Always Buy at 43.42%, but the exploratory date-block interval for its lift over the selector spans zero. Adding liquidity did not improve 20-session accuracy on either recent panel.

Primary development favored the market-relative pool for 20 sessions and the equal-weight liquidity blend for 63 sessions. The 20-session pool gained five correct calls on the recent secondary sample and 42 on the earlier sample, but lost six on the recent primary sample. The 63-session blend gained 17 correct calls on the recent secondary sample and lost 20 on the recent primary sample. The recent samples overlap in time and the price forecasts use the same broad NSE features. These are retrospective comparisons with continued evaluation on previously researched periods. No challenger reached the 90% probability tier on a recent final call, and the evidence is insufficient to replace the published decision policy.

### Test dated earnings events against the stock selector

The expanded manifests record 31 original filings, 25 pre-release revenue estimates, 16 comparable owners' profit estimates, and three constant-currency revenue guidance revisions. The added estimates come from dated [Mirae Asset Sharekhan previews](https://www.sharekhan.com/MediaGalary/Equity/Q4FY25_Results_Preview-Apr09_2025.pdf), the [June 2025 IDBI Capital preview](https://idbicapital.com/InstitutionReports/Uploads/Q1FY26_Earning_Preview_09072025.pdf), and the [December 2025 Sharekhan preview](https://www.sharekhan.com/MediaGalary/docs/Q3FY2026_IT_Preview-Jan06_2026-202601071001110235442.pdf). All matched rows cite their issuer's original result and the broker table. A row eligible for a forecast has a report available before the forecast session and an estimate dated before the issuer's original result. Date-only releases first enter the model on the following exchange session. The archive uses one broker per company-quarter, and additional coverage is concentrated in five IT companies. Three guidance changes are from Infosys alone. Where only rounded revenue was available in a release, the locator identifies that precision.

```sh
python scripts/replay_selector_earnings.py tejhq-top-50.csv tejhq-blended \
  --filings docs/earnings-forward-filings.csv \
  --revenue-previews docs/earnings-forward-revenue-previews.csv \
  --profit-previews docs/earnings-forward-profit-previews.csv \
  --guidance docs/earnings-forward-guidance.csv --output selector-earnings
```

Repeat with `prices_sample.csv pit-blended` for the second panel. The replay uses the selector's archived issue dates and applies each earnings input independently for up to 20 confirmed trading sessions after release. The reaction input compares the stock and sample market from the last session before publication to the first session after publication. Each arm is scored against the selector, Always Buy, and momentum on the same calls. Error slices use trailing market direction, trailing traded-value terciles, the manually classified IT and bank cohorts, and proximity to a reviewed earnings release. The sector and filing slices cover only reviewed names and releases. The 20-session selector accuracy ranged from 43.11% in mixed markets to 46.41% in rising markets. It scored 50.77% in the lower traded-value tercile and 41.08% in the upper tercile. Both terciles are within this historically liquid cohort.

| 20-session input | TejHQ selector → challenger | Finance-broski selector → challenger |
| --- | ---: | ---: |
| Revenue surprise | 9/16 → 8/16 | 6/14 → 6/14 |
| Owners' profit surprise | 7/10 → 7/10 | 5/9 → 6/9 |
| Market-relative first reaction | 10/19 → 8/19 | 7/16 → 7/16 |
| Guidance midpoint revision | 1/3 → 1/3 | 1/3 → 1/3 |
| Revenue and profit together | 7/10 → 6/10 | 5/9 → 6/9 |

No reviewed event fell inside the 20-session freshness window on the archived 63-session decision dates. In the separate event-date replay, the primary 20-session combined test tied at 7/16 and the 63-session test tied at 5/13 against the original price-and-volume blend. The existing separate Hold decision scored 45.21% across the 960 primary 20-session calls, compared with 45.31% for the selector on those same calls. Hold recall increased from 0.93% to 6.02%. Both earnings archives overlap in time. The samples provide no consistent reason to promote an earnings adjustment or a different Hold model.

### Run the frozen earnings paper trial

The first baseline paper batch was registered on December 12, 2026, against NSE adjusted prices through December 11. The baseline and frozen selector each generated 45 private forecasts per horizon. The first issue had zero fresh reviewed earnings signals and zero forecasts at the baseline's 90% issue threshold. The forecast outcomes have yet to settle.

For each new issue, confirm the latest completed NSE session and use a single pinned TejHQ revision for every annual adjusted partition. Run `build_paper_nse_archive.py` with `--through` set to that confirmed close. It reproduces the original 50-name selection from late-2019 traded value. Use `prospective_probability.py capture`, register it, and run `paper_signal_trial.py pair` using the exact same input file. Run `paper_earnings_trial.py capture` with that registered batch and the reviewed earnings manifests. Each immutable record saves the model probabilities, its parent hashes, the original release and preview sources, and the evidence file hashes.

The locked selector uses the December training snapshot. The A/B score counts independent, non-overlapping windows for each arm and reports accuracy and class precision and recall. The first release milestone needs at least three percentage points of observed lift over the strongest paired comparator and a positive lower lift bound across the registered comparisons. The separate high-confidence track continues to use the locked 90% probability threshold and 20% coverage floor. Settle outcomes against independently confirmed exchange sessions and keep missing endpoints and pending calls visible.

### Test lagged delivery and global market inputs

The delivery replay uses 410,262 valid stock-session observations from the [TejHQ NSE delivery archive at `83542cb`](https://huggingface.co/datasets/tejhq/indian-markets/tree/83542cb1645916952cc371ce3f677394c3f7fcff/delivery/nse). It joins by NSE EQ symbol and exchange date, omits conflicting records, and uses the observed fraction of traded volume marked for delivery. Delivery records on the issue date are excluded so the replay does not assume they were published before the existing forecast deadline. The lagged delivery features measure the stock's normal delivery fraction, recent deviations and their association with past price moves. Delivery fraction does not identify which side initiated the trade. [Exchange delivery data fields](https://github.com/tejhq/tej-bazaar#7-delivery-deliverynse-deliverybse)

The global market replay uses [USD/INR and crude closes](https://huggingface.co/datasets/vishnun0027/indian-market-historical-ohlcv/tree/8ad0c0fd8f2847812be969817b295883631dbd94) and the [Nasdaq Composite daily close](https://fred.stlouisfed.org/series/NASDAQCOM), each observed strictly before the forecast date. It tests five- and 20-session changes plus stock-specific sensitivities estimated from trailing 126-session returns relative to the sample market. Missing and nonpositive source levels remain unavailable for log returns. The [NSE spillover paper](https://nsearchives.nseindia.com/content/research/Paper39.pdf) motivates the lag, and its outcome was an overnight index return. The EquityAI replay tests 20- and 63-session stock calls.

Both experiments preserve the original selector's issue, entry and exit dates and outcome bands. Monthly fits separate Hold probability from Sell probability conditional on a move. Each comparison trains with settled outcomes on identical cases, with a price-only recalibration alongside the added data. A later, narrower diagnostic applies just the extra input's coefficients to the selector. The models fall back to the selector when training or input coverage fails. Candidate selection uses the primary development slice. The narrow follow-up arms are reported for research and did not enter that selection.

```sh
python scripts/replay_delivery_calibration.py --delivery nse-delivery \
  --primary tejhq-top-50.csv tejhq-blended --secondary prices_sample.csv pit-blended \
  --earlier prices_sample.csv pit-earlier --output delivery-calibration.json

python scripts/replay_macro_calibration.py --usdinr USDINR.parquet --crude CRUDE_OIL.parquet \
  --nasdaq nasdaqcom.csv --primary tejhq-top-50.csv tejhq-blended \
  --secondary prices_sample.csv pit-blended --earlier prices_sample.csv pit-earlier \
  --output macro-calibration.json
```

Use annual delivery partitions from 2013–2026 and the previously documented price replays. Export Nasdaq observations between 1 January 2012 and 3 December 2026. Record each input hash. For an additional quote refresh, regenerate the corresponding price replay and pass `--settled-after YYYY-MM-DD` to report a separate slice without changing the model's development window.

| Panel, 20 sessions | Calls | Selector | Price-only recalibration | Delivery recalibration | Global market recalibration |
| --- | ---: | ---: | ---: | ---: | ---: |
| Main 2025–2026 | 960 | 45.31% | 44.38% | 44.27% | 45.31% |
| Second 2025–2026 | 1,253 | 41.26% | 39.27% | 39.35% | 38.87% |
| 2016–2018 | 3,176 | 40.68% | 40.90% | 40.96% | 41.94% |

The 20-session delivery-only follow-up scored 45.21%, 41.26% and 40.87%. The global-data-only direction adjustment lowered the main Brier score from 0.6416 to 0.6372 while lowering decision accuracy to 44.90%. The older global market result trailed Always Buy at 43.42%. In the 63-session main sample, the full delivery and global recalibrations scored 40.29% and 39.93% against 45.42% for the selector. The predeclared fit minimum prevented application on all 838 earlier 63-session calls. These samples overlap or reuse previously researched time periods. The frozen paper comparison retains its existing rules.

A separate primary replay using the refreshed adjusted archive through 11 December 2026 and `--settled-after 2026-12-03` added 45 settled 20-session calls on the 9 November issue date. The selector, delivery and global market arms, Always Buy and trailing momentum each got 21 of 45 (46.67%) right. The refreshed slice had no additional settled 63-session calls. This remains a historical replay.

### Test selective calls with a cumulative coverage floor

This replay holds the selector's Buy, Sell and Hold decisions fixed and changes which calls are issued. It compares ranking by the selector's raw confidence, learned correctness, expected improvement over the two simple comparators, and learned correctness with dated filing inputs. Monthly fits use only outcomes settled before the fit month. The filing variant shrinks estimates trained on a small issuer sample toward the broader fit. The [Finance-broski filing sample](https://github.com/Finance-broski/pit-data-sample/tree/2bfc0364ebc0f1323bb3fff19174535aac3cc4c2/sample_data) and reviewed issuer filings supplied evidence for 118 of the 960 main 20-session calls and 33 of the 273 main 63-session calls. The older stress test had no comparable filing inputs.

```sh
python scripts/replay_selective_reliability.py \
  --primary tejhq-top-50.csv tejhq-blended \
  --secondary prices_sample.csv pit-blended --earlier prices_sample.csv pit-earlier \
  --filings fundamentals_sample.csv --verified-filings docs/verified-earnings-pilot.csv \
  --output selective-reliability.json
```

Compare budgets of 20%, 35% and 50% per date on the matched historical cohort. The causal threshold uses the equally weighted score distributions of up to 12 previous forecast dates. The observed outcomes of those score distributions do not select the threshold. The cumulative-floor follow-up permits higher coverage on dates with stronger scores and issues enough of the highest-ranked current calls to reach 20% coverage to date. The cap for a single issue date is half its cohort, rounded up to a whole call. Always Buy and momentum are measured on the exact same retained calls. The cohort already excludes historical calls lacking realized endpoints. Issuance coverage in a forward trial should use all eligible original forecasts before any outcomes are known. This is an application of the [accuracy–coverage trade-off](https://www.jmlr.org/papers/v11/el-yaniv10a.html).

| Replay with cumulative floor, raw-confidence ranking | Horizon | Retained / eligible | Issue dates | Selector | Strongest same-call baseline | Lift |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Main recent sample | 20 sessions | 206 / 960 (21.46%) | 20 | 50.00% | 48.06% | +1.94 pp |
| Second recent sample | 20 sessions | 267 / 1,253 (21.31%) | 15 | 47.19% | 45.32% | +1.87 pp |
| Main recent sample | 63 sessions | 55 / 273 (20.15%) | 5 | 54.55% | 49.09% | +5.46 pp |
| Second recent sample | 63 sessions | 63 / 311 (20.26%) | 4 | 50.79% | 39.68% | +11.11 pp |
| 2016–2018 stress test | 63 sessions | 168 / 838 (20.05%) | 9 | 38.10% | 44.64% | −6.54 pp |

The stricter learned correctness threshold reached 75.86% on the main 63-session sample, with 29 calls, four issue dates and 10.62% coverage. The cumulative floor increased coverage to 20.15% and lowered accuracy to 54.55%. Its second recent 63-session result under learned correctness was 52.38% at 20.26% coverage. The earlier panel underperformed the strongest baseline, and raw confidence also underperformed on both recent development samples. The periods in the two recent archives overlap. The tests do not establish a robust cross-period improvement or support changing the original forward paper model.

The primary quote refresh to 11 December 2026 and the separate `--settled-after 2026-12-03` readout added one 20-session issue date with 45 calls. On the 23 calls retained by the raw-confidence floor, the selector, Always Buy and momentum all got 10 correct. There were zero new settled 63-session calls. The coverage floor is preserved across the full issue sequence and the refreshed slice reports only its own observed coverage.

### Test peer ranking at matched coverage

The previous 75.86% result came from 22 correct 63-session calls out of 29. The 27 March 2025 issue alone contributed 19 correct Buy calls out of 24. That issue used the raw fallback because fewer than eight prior dates had settled before the fit month. The remaining three issue dates contributed three correct calls out of five. Always Buy got 21 of the same 29 correct.

This experiment asks whether ranking each stock against liquid NSE peers can spread useful calls across dates. It draws on [volatility-adjusted six- and twelve-month momentum](https://www.niftyindices.com/indices/equity/strategy-indices/nifty200-momentum-30) and [residual momentum](https://doi.org/10.1016/j.jempfin.2011.01.003). The simplified residual removes a single equal-weight market factor. The outcomes remain absolute adjusted returns from the next close, with the existing ±2% and ±5% Hold bands.

Every tenth exchange session, take up to 350 EQ names by trailing 20-session median turnover among those with 253 consecutive prices. Rank fourteen inputs against this group, including trend, market-adjusted returns, volatility, turnover and distance to a one-year high. Missing future labels drop out after membership is fixed. Fit a ridge regression on within-date differences in class indicators over the preceding five years, with equal date weights and at least 24 dates settled before the fit month. The largest fit contained 42,840 overlapping stock observations. A missing feature set leaves the selector in place.

The reranker uses the adjusted score of the existing decision. The overlay can change the decision. The standalone peer model uses the training frequency as its starting point. The blend averages the peer and selector scores equally. These scores have no claim to probability calibration. The report compares all calls, the top fifth rounded up on each date, the earlier raw-confidence policy's exact daily counts, and the unchanged set retained by the strict reliability threshold.

Use the three original probability archives and the 2013–2026 TejHQ partitions described above. The bridge test covers calls issued from January 2019 onward and settled before January 2023. The separate turnover cohort takes ranks 51–150 in Q4 2019. Its 100 symbols have zero overlap with the primary 50 and ten with the Finance-broski sample. The recent dates overlap and earlier observations of these stocks may appear in the training pool.

```sh
python scripts/replay_market_accuracy.py prices_sample.csv --source "Finance-broski 2bfc036 bridge" \
  --history-from 2014-01-01 --train-from 2015-02-01 --holdout-from 2018-01-01 \
  --through 2024-12-31 --probability-only --output pit-bridge
python scripts/build_peer_cohort.py nse-adjusted next100.csv
python scripts/replay_market_accuracy.py next100.csv --source "TejHQ 6a1e7a4 next 100" \
  --through 2026-12-03 --probability-only --output next100-replay
python scripts/replay_peer_ranking.py --nse-partitions nse-adjusted \
  --primary tejhq-top-50.csv tejhq-blended --secondary prices_sample.csv pit-blended \
  --earlier prices_sample.csv pit-earlier --bridge prices_sample.csv pit-bridge \
  --next100 next100.csv next100-replay --output peer-ranking.json
```

| 20 sessions, top fifth per date | Retained / matched | Selector | Reranked | Always Buy on reranked calls | Settled frequency on reranked calls |
| --- | ---: | ---: | ---: | ---: | ---: |
| Primary 2025–2026 | 197 / 960 | 95 (48.22%) | 101 (51.27%) | 94 | 69 |
| Secondary 2025–2026 | 259 / 1,253 | 114 (44.02%) | 114 (44.02%) | 90 | 70 |
| Next 100, 2025–2026 | 357 / 1,781 | 165 (46.22%) | 165 (46.22%) | 144 | 126 |
| 2019–2022 | 765 / 3,725 | 372 (48.63%) | 388 (50.72%) | 338 | 347 |
| 2016–2018 | 646 / 3,176 | 264 (40.87%) | 286 (44.27%) | 261 | 291 |

For the primary 20-session sample, nine dates improved, three worsened and nine tied. A descriptive 95% interval for mean improvement across dates, resampling pairs of adjacent dates, ranged from −1.64 to +7.20 percentage points. Keeping the previous raw-confidence floor's daily counts gave 107/206 versus 103/206 on the primary sample and 188/357 versus 190/357 on the next 100. The reranker changes only the order, so all-call primary accuracy stays at 435/960 (45.31%). The all-call blend got 442/960 (46.04%) but fell from 41.26% to 39.98% on the secondary sample.

The original development comparison favored standalone peers at both horizons. That choice fell to 45.18% and 32.14% on the respective primary top-fifth tests, below the selector at 48.22% and 42.86%. The ranking and blend comparisons are exploratory. With the prior raw-confidence floor's date counts, the 63-session blend improved the primary score from 30/55 to 31/55 (56.36%) but fell from 146/289 to 143/289 over 2019–2022. The blend got 109/273 (39.93%) on all primary long calls versus 124/273 (45.42%) for the selector.

On the same 29 strict long calls, the overlay and blend each tied the original 22 correct, and standalone peers got 21. Applying the original strict policy to the next 100 produced 32/50 at 9.82% coverage. The bridge result was 49/124 at 11.09% coverage. Neither replicated the main hit rate. Historical coverage uses only the archived cases with known outcomes. Keep the forward trial unchanged. The next useful comparison is a separately frozen 20-session reranking test with identical daily budgets, eligibility recorded before outcomes and paired results grouped by date.

### Add institutional flow and individual equity derivatives

This historical experiment keeps the same 20- and 63-session absolute Buy, Sell and Hold outcomes. A call qualifies as a historical result above target only when more than 90% of the issued calls are correct and at least 20% of the matched opportunities are covered. The check uses counts before rounding. A historical pass alone cannot verify the forward target. The rankings are uncalibrated scores and cannot be used as 90% probabilities.

**Sources and timing**

- The [NSE derivatives archive](https://www.nseindia.com/all-reports-derivatives) supplies a previous-session equity derivatives report for each requested issue date. [The manifest](positioning-inputs.csv) records the dates, URLs and checksums. Save each ZIP as `YYYY-MM-DD.zip`. The parser verifies trade dates, reads both legacy and UDiFF files, and excludes expiring and expired contracts.
- FII Markets compiled [NSE participant open interest](https://fii.markets/data/oi.json), [NSDL equity flows](https://fii.markets/data/daily.json) and [NSE domestic institutional cash activity](https://fii.markets/data/fiidii.json). Save the three JSON files under their original names. The daily foreign series uses report dates. The DII series covers the NSE categories in the compiler's daily file, available from January 2023. Its trade dates receive two extra sessions of lag. An unavailable DII history contributes a zero feature before centering. Both other series stop at the previous exchange session. The source snapshot can reflect retrospective revisions, and the historical data cannot certify exact publication times.
- Use the same 2013–2026 TejHQ adjusted EQ partitions and five probability archives as in the peer-ranking test. The historical denominator contains archived forecasts with observed returns. The recent cohorts share dates. The earlier periods are retrospective stress tests.

**Model and controls**

Every fifth exchange session the market model measures the realized class mix for up to 350 stocks chosen by trailing 20-session median turnover. It fits a joint ridge regression on foreign and domestic flows plus futures and index option positioning. Cash and participant variants apply their respective coefficient groups from this joint fit. The stock model uses within-date deviations across eligible F&O names. It controls for volatility and two return horizons while applying only derivatives terms. Those include put versus call open interest, volume and changes, futures positioning and term structure, and the price of a traded near-the-money call and put pair relative to its futures price. This last feature is a premium measure. It does not estimate implied volatility.

Each monthly refit uses up to five years of observations with exits strictly before that month. The minimum histories are 60 market and 12 stock-report dates. Missing evidence leaves the associated adjustment at zero. The combined model adds the three contributions and caps the change in each class score at 0.15 before normalization. The ranking-only version retains the original action. Each model receives the prior selector's daily call counts under the cumulative 20% floor. The report also includes the top fifth each date, all forecasts and the unchanged strict subset. Each model's retained names are scored against the original selector and three simple controls on those same names.

```sh
python scripts/build_positioning_inputs.py bhav stock.json
python scripts/replay_positioning.py --nse nse-adjusted --inputs flows --stock stock.json \
  --primary tejhq-top-50.csv tejhq-blended --secondary prices_sample.csv pit-blended \
  --earlier prices_sample.csv pit-earlier --bridge prices_sample.csv pit-bridge \
  --next100 next100.csv next100-replay --output positioning.json
```

**Historical results**

The builder reproduced 41,073 stock-date feature records from 220 reports in 2016–2026. Eleven earlier reports requested for 2015 were unavailable. The earliest stock model therefore starts with less training history and falls back to the original scores until its minimum is met. On the primary panel, stock adjustments were available on 918/960 short and 261/273 long calls. The aggregate series covered all primary forecasts. The [complete results](positioning-results.csv) include every experimental variant and same-subset comparator.

The main development period favored stock derivatives alone at 20 sessions and the combined model at 63 sessions, with ties broken by the listed model order. The latter tied the ranking-only variant in development. The following comparison uses the previous cumulative floor's daily counts.

| Sample | 20-session selector | 20-session stock | 63-session selector | 63-session combined |
| --- | ---: | ---: | ---: | ---: |
| Primary | 103/206 | 104/206 | 30/55 | 30/55 |
| Secondary | 126/267 | 125/267 | 32/63 | 34/63 |
| Next 100 | 190/357 | 188/357 | 47/102 | 51/102 |
| 2019–2022 | 412/764 | 415/764 | 146/289 | 144/289 |
| 2016–2018 | 282/703 | 279/703 | 64/168 | 66/168 |

In the next 100, the 63-session combined model correctly classified four more calls across six dates. The existing selector also got 51/102 when restricted to those new names, so selection accounted for the net gain. On all primary stocks, the development choices scored 436/960 (45.42%) and 119/273 (43.59%), versus 435/960 and 124/273. Every variant tied at 22/29 on the original strict 63-session subset, which covered only 10.62%.

A follow-up fixed the earlier peer actions (20-session reranking and 63-session blend) and added the stock derivatives adjustment for that action to its ranking score. This exploratory test stayed out of development selection. At the prior floor, the main 20-session result rose from 107/206 to 109/206 (51.94% to 52.91%), and the secondary result from 127/267 to 129/267. The main interval for mean improvement by date, resampling two adjacent dates at a time, was −3.72 to +4.05 percentage points. The next 100 fell from 188/357 to 180/357, and the primary daily top fifth fell from 101/197 to 98/197. The main 63-session floor result remained 31/55 (56.36%).

No method cleared 90% accuracy with at least 20% coverage. The historical tests do not justify changing the production policy or the locked paper trial.


Investments in securities are subject to market risk.
