# Ranking Buy suggestions and choosing how many to issue

## Decision

Keep the live platform and the locked paper trial unchanged. No tested policy achieved more than 90% Buy precision at 20% or higher coverage. The adaptive 20-session policy merits a separate forward test. Its improvement on the main dates came with additional losses and substantial uncertainty.

A hit requires an adjusted closing return strictly above 2% after 20 sessions or 5% after 63 sessions, measured from the next close. Each suggestion is a Buy. A Hold or Sell outcome is a miss. Downside counts returns below −2% or −5% respectively. This metric differs from three-class accuracy, which also credits correct Sell and Hold decisions. The diagnostic counts price outcomes before trading costs.

## Main historical sample

| Horizon | Policy | Correct / Buys | Precision | Coverage | Downside |
| --- | --- | ---: | ---: | ---: | ---: |
| 20 | Previous Buy calls only | 97/184 | 52.72% | 19.17% | 46 |
| 20 | Buy ranking with old total call counts | 105/206 | 50.97% | 21.46% | 56 |
| 20 | Top fifth every date | 94/197 | 47.72% | 20.52% | 55 |
| 20 | Adaptive Buy count | 115/210 | 54.76% | 21.88% | 51 |
| 63 | Previous Buy calls only | 30/51 | 58.82% | 18.68% | 9 |
| 63 | Buy ranking with old total call counts | 29/55 | 52.73% | 20.15% | 13 |
| 63 | Top fifth every date | 26/56 | 46.43% | 20.51% | 16 |
| 63 | Adaptive Buy count | 33/60 | 55.00% | 21.98% | 12 |

There were 960 eligible short and 273 long stock-date pairs. The adaptive short method issued 26 more suggestions than the earlier Buy subset. Its lead was 2.04 percentage points. Resampling adjacent pairs of issue dates gave a descriptive 95% interval from −2.33 to +5.88 points. It needed 190 hits out of 210 to clear 90%, a further 75 hits. On the long horizon the adaptive count produced a 3.82-point decline. No candidate is validated for live use.

**Timing puts a limit on stock selection.** After scoring, the replay adds the smaller of the number of scheduled picks and the number of actual winners on each date. This calculation uses realized returns only for diagnosis. Repurposing the previous 55 total calls as Buy slots would have allowed at most 49 hits (89.09%), even with perfect foresight. On January 6, 2026, nine slots had only five winners. On April 13, 2026, 16 slots had 14 winners. The original 51 Buy calls alone had a different maximum of 46/51 and missed the coverage requirement. The new adaptive long schedule made the constraint worse, with a maximum of 47/60. These ceilings apply to specific dates and counts.

## Validation

Nine combinations of ranking and timing were compared. Development selection used only primary outcomes settled before January 2025, with a 20% minimum and ties resolved in declared order. The short winner used the original Buy score and old total counts. It scored 105/206 on the main evaluation. The long winner used option pairs and daily quotas and scored 25/56 (44.64%). Adaptive timing with the prior Buy score was an exploratory finding after comparing results.

The following checks fixed the adaptive policy and compared it with taking the top fifth on every forecast date. Two additional calendars shifted the training start to February 7 and February 24, 2020. Their evaluation issue dates do not overlap the initial or previously shifted issue dates at the corresponding horizon, or each other. They share securities, months and overlapping return windows, so these are retrospective sensitivity tests.

| New calendar | Horizon | Top fifth | Adaptive | Adaptive coverage |
| --- | ---: | ---: | ---: | ---: |
| February 7 start | 20 | 92/207 (44.44%) | 105/219 (47.95%) | 21.75% |
| February 24 start | 20 | 93/206 (45.15%) | 126/227 (55.51%) | 22.59% |
| February 7 start | 63 | 25/66 (37.88%) | 36/71 (50.70%) | 22.19% |
| February 24 start | 63 | 39/65 (60.00%) | 32/64 (50.00%) | 20.06% |

Additional short adaptive results were 134/268 on the secondary universe, 123/241 on the previously shifted dates and 177/357 on the next 100 stocks. The [complete results](buy-ranking-results.csv) include all 148 rows. The archived population requires observable outcomes and may underrepresent delistings or missing returns. Historical testing cannot establish forward accuracy.

## Methods

- Rank the [earlier frequency-adjusted model](REGIME_SPECIALISTS.md) by normalized Buy score. The previous Buy subset uses only its Buy decisions on the prior selection. The inherited policy fills its full daily budget with the highest Buy scores. Daily fifth rounds up on each date. Over the adaptive sample, maintain cumulative coverage of at least one fifth. Once four earlier dates exist, issue extra suggestions above the 80th percentile of the previous 12 dates' pooled scores, with a cap of half the current cohort rounded up. Earlier scores supply timing information without using their correctness. After a large issue, an entire date may be skipped.
- Rebuild 220 regular and 58 offset derivatives reports. For each symbol use the nearest expiry 7–45 calendar days away with a traded future and qualifying options. Use out-of-the-money strikes 1–10% away from the same-expiry futures close. Measure volume, open interest, daily changes, concentration and relative premiums near 5% out of the money. These features do not identify trade initiators or imply a calibrated probability.
- On every training date compare winners against all other stocks on that date. Exact first and second moments of pair differences avoid materializing every pair. Weight dates equally and fit ridge regression with unit penalty on at most five years of history. Require 24 dates and settlements strictly before the fit month. Use only regular reports for training. Inputs end on the preceding session. Compare eight price and turnover features with the same features plus the options inputs. Add at most 0.10 in either direction to the prior Buy score. Missing inputs preserve the prior. On the primary inherited short budget the options model scored 108/206 versus 106/206 for price pairs. With adaptive timing it scored 107/202 versus 109/204.
- In the CSV, available counts all eligible winners. Ceiling is the ex-post upper bound under each schedule. Needed is the minimum hit count strictly above 90%. Option matches count selected suggestions receiving the fitted options signal. Lift intervals use 5,000 paired circular two-date block resamples and recompute the ratio for each method. The comparator is the earlier Buy subset for the existing panels and the daily fifth for the two new calendars. Blank intervals indicate a comparator or fewer than six eligible dates. No adjustment for multiple comparisons was made.

## Reproduction

Use the [same adjusted prices, previous forecasts and feature inputs](DISCLOSED_TRADES.md#reproduction). The new extractors check the input report hashes against the prior positioning files. The research run reused the saved historical model outputs, verified earlier Buy totals and hits in all 12 panel and horizon combinations, and rebuilt both new calendars. The command below recomputes the inputs from the earlier archives.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python scripts/build_option_wings.py bhav wings.json
python scripts/build_option_wings.py shifted-bhav offset.json
for day in 07 24
do
  python scripts/replay_market_accuracy.py tejhq-top-50.csv --source "TejHQ 6a1e7a4 extra $day" \
    --train-from "2020-02-$day" --through 2026-12-03 --probability-only --output "extra$day"
done
python scripts/replay_buy_ranking.py --nse nse-adjusted --sessions sessions.json \
  --inputs flows --stock stock.json --extra shift-reports.json \
  --primary tejhq-top-50.csv tejhq-blended --secondary prices_sample.csv pit-blended \
  --earlier prices_sample.csv pit-earlier --bridge prices_sample.csv pit-bridge \
  --next100 next100.csv next100-replay --shifted tejhq-top-50.csv shifted \
  --wings wings.json --offset-wings offset.json --extra07 extra07 --extra24 extra24 \
  --output buy-ranking-results.json
```

See the [combined Buy experiment](COMBINED_BUYS.md) and the [private three-action predictor](STOCK_ACTIONS.md) for follow-up tests.
