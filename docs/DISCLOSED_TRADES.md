# Large-trade disclosures and EquityAI accuracy

**Decision** — Keep the previous policy. No change to production forecasts or the private paper trial. The additional information touched too few incorrect calls to close the gap at the original coverage.

## Same dates and stocks

The comparator is the exploratory frequency-adjusted model (tilt) from the [market and stock specialists experiment](REGIME_SPECIALISTS.md). For the two update rules, keep exactly the same names on each date and adjust Buy and Sell scores using disclosed trades. The main test requires more than 90% accuracy on at least 20% of eligible calls. Results are retrospective. These samples have been examined in previous experiments.

| Horizon and sample | Prior | All accounts | Fund names | Coverage |
| --- | ---: | ---: | ---: | ---: |
| 20 primary | 110/206 | 110/206 | 110/206 | 21.46% |
| 20 secondary | 130/267 | 130/267 | 130/267 | 21.31% |
| 20 shifted dates | 109/227 | 109/227 | 109/227 | 22.54% |
| 20 next 100 | 180/357 | 180/357 | 180/357 | 20.04% |
| 63 primary | 33/55 | 33/55 | 33/55 | 20.15% |
| 63 secondary | 38/63 | 39/63 | 38/63 | 20.26% |
| 63 shifted dates | 39/67 | 39/67 | 38/67 | 20.94% |
| 63 next 100 | 46/102 | 46/102 | 46/102 | 20.04% |

Only nine of the 206 primary short calls had a qualifying disclosure, including three of the 96 misses. At 63 sessions 13 of 55 had disclosures, including six of 22 misses. Even perfect corrections confined to those errors without introducing any new ones would produce only 113/206 (54.85%) and 39/55 (70.91%). These are hypothetical bounds for fixed names on this sample. Exceeding 90% requires 186 and 50 hits respectively. The lower-coverage strict 63-session subset remained 22/29 (75.86%) at 10.62% coverage.

When issuing on every eligible primary name, the all-account update went from 437 to 438 hits in 960 short calls and 102 to 104 hits in 273 long calls. In an exploratory follow-up, changing the rankings while preserving daily call counts swapped one short and four long primary names with no net gain. It lost one hit on each shifted schedule. The [aggregate results](disclosed-trade-results.csv) retain losing variants, periods before coverage and simple controls.

## Source audit

Use the [NSE Deals Tracker snapshot](https://github.com/vamsi008/nse-deals-tracker/blob/dacbe0f81b3c6ab3166e9a9a18e8a9627759a8ff/public/deals.json) and [second bulk CSV](https://github.com/Karankp-07/NSE-Bulk-Deals-Analysis/blob/3e3f5d0201a3808ce66527c0b48813ce1e2133af/Bulk-Deals-24-04-2025-to-24-04-2026.csv). These are third-party snapshots. Both file digests are pinned. The two sources agreed on 21,514 distinct overlapping bulk records from April 24, 2025 through April 17, 2026. The second file contained 384 additional records across April 20–23 that the first archive lacked. Use only the continuous period from April 19, 2024 through April 17, 2026. All 495 sessions have bulk records. Block records have no second-source verification.

After deduplication, the snapshot contained 43,977 bulk and 3,224 block rows. The parser retained 34,673 rows on 9,331 issuer-days, excluding 11,975 without a unique qualifying NSE EQ quote and 553 with prices outside a 2% tolerance around the trading range. Some genuine block trades can fall outside that range. Each account's buys and sells are netted by symbol and trading day. Account names are discarded after aggregation. The fund subset uses explicit fund, pension, insurance or ETF words in account names. Classification errors and unobserved transactions remain possible.

## Timing and scoring

- Exclude the issue session and the previous session. Use the most recent 20 or 63 sessions before that gap. Outside full archive coverage the model keeps the prior call. There is no independent record of when the historical files were first published or revised.
- Measure net shares divided by gross absolute account positions per day, then weight each day with a half-life of half the forecast horizon. Divide by at least one to attenuate single old observations. Scores move by up to 0.08 in the signal direction. A separate direction rule follows fund signals with absolute strength of at least 0.5. A guard rule moves a contradictory directional forecast to Hold. The follow-up reranking applies the same 0.08 adjustment to ranking in the prior direction.
- The separate event study considers the first strong fund signal per symbol after the previous forecast has settled. Issue two exchange sessions after the trade, beginning in 2025. Measure from the following close through 20 or 63 sessions later. Missing returns count as misses for all controls. Following the apparent direction scored 109/325 versus 123 always-Buy and 113 momentum at 20 sessions, and 90/267 versus 102 always-Buy and 79 momentum at 63. Missing endpoints numbered 17 and 19. This event-only test has a different denominator and cannot establish the main target.

## Reproduction

Follow the [previous setup](REGIME_SPECIALISTS.md#reproduce) and the archive preparation steps it links to. The [updated checksum list](disclosure-replay-inputs.csv) records 19 original and five shifted derivatives ZIPs that differed from the earlier manifests on redownload. Both manifests remain unchanged. All 80 minute-file hashes matched. The rebuilt tilt comparator matched all 48 prior panel, horizon and selection combinations on eligible counts, issued counts, dates counted, hits, always-Buy hits and momentum hits. Matching aggregates cannot establish byte-for-byte identity or prove that individual names in earlier runs were identical.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python scripts/replay_disclosed_trades.py --nse nse-adjusted --sessions sessions.json \
  --inputs flows --stock stock.json --extra shift-reports.json \
  --primary tejhq-top-50.csv tejhq-blended --secondary prices_sample.csv pit-blended \
  --earlier prices_sample.csv pit-earlier --bridge prices_sample.csv pit-bridge \
  --next100 next100.csv next100-replay --shifted tejhq-top-50.csv shifted \
  --deals deals.json --crosscheck bulk.csv --output disclosed-trade-results.json
```

The JSON includes per-date hits, confusion matrices, input hashes and the separate event study. In the CSV, covered means a complete archive window. With-trades and with-fund counts require a positive gross quantity after netting. Blank change counts indicate a ranking comparison. Added and removed hits describe only the swapped names.

The [Buy-only follow-up](BUY_RANKING.md) tests how ranking, options activity and the number of suggestions per date affect Buy precision.
