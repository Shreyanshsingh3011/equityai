# Private Buy, Sell and Hold predictions

This research command reads an adjusted price panel and predicts a separate outcome for every eligible stock over 20 and 63 trading sessions. It also decides when to withhold a suggestion. It does not change any platform response, submit trades, update the paper ledger or publish forecasts.

## Run

From the repository root with the API dependencies available, supply a historical panel covering the universe from 2019 through a completed trading session. Include symbol, date and adjusted_close. Include adjusted open, high, low, raw_close and volume where available, using the same conventions as the [price replay](BUY_RANKING.md). Use point-in-time membership and check corporate actions before interpreting results. Keep the full cross-section when looking up one stock. The benchmark and model depend on the rest of the universe.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python scripts/predict_stock_actions.py /path/to/top.csv --source "TejHQ 6a1e7a4" \
  --through 2026-12-03 --output .private/stock-actions-2026-12-03.json
```

The as-of session must exist. Later price observations are excluded. The tool rejects future dates and existing output files. Use only completed sessions, as the tool cannot verify whether a vendor's daily bar is final. Missing history and insufficient model evidence are listed under unavailable for the relevant horizon. Keep the generated file private. The run on December 3 inputs produced 45 predictions per horizon out of 50 symbols. There were 16 suggestions over 20 sessions and 15 over 63.

## Interpretation

- Measure returns from the next session's adjusted close. Buy predicts strictly above +2% over 20 sessions or +5% over 63. Sell predicts below −2% or −5%. Hold includes both boundaries and the range between them.
- Use the existing chronological forecast engine. It trains using only outcomes settled before the fit month. Combine half of the blend selected by past Brier scores with one quarter each of the volatility-scaled return distribution and the two-stage movement and direction model. These components share data.
- For 20 sessions, divide each score by its recent class frequency floored at 0.10 and normalize. Use the same adjustment on each expert vote. This helps less common classes compete. Keep raw scores for 63 sessions. The short rule was chosen after seeing an unadjusted run produce zero Hold suggestions on the main sample. The longer rule was chosen after comparing both versions. These are exploratory choices.
- Prediction names the leading decision score. Withhold suggestions for ties, leads below five score points or disagreement with either expert. A null suggestion has a reason field and is excluded from issued accuracy. Hold is a positive range forecast. The scores and margins have no demonstrated probability calibration.
- For an existing in-memory model output, call alpha.signal_suggestions.suggest with the horizon and mapping of model names to normalized buy, sell and hold values. The required inputs are settled_brier_blend, return_distribution, two_stage and, for the frequency adjustment, settled_frequency.

## Historical validation

The default rules were fixed before checking a further February 27, 2020 schedule start. Its evaluation dates differ from the previous top-50 calendars at each horizon. Stocks and return windows overlap. This remains a historical test. The archive can omit missing and delisted outcomes.

| Schedule | Sessions | All predictions | Issued suggestions | Coverage | Earlier blend on identical issued rows |
| --- | ---: | ---: | ---: | ---: | ---: |
| Main | 20 | 421/960 | 272/559 (48.66%) | 58.23% | 216/559 |
| Main | 63 | 110/273 | 89/187 (47.59%) | 68.50% | 87/187 |
| Further dates | 20 | 367/960 | 233/552 (42.21%) | 57.50% | 271/552 |
| Further dates | 63 | 135/319 | 114/250 (45.60%) | 78.37% | 115/250 |

The new suggestions trailed the earlier blend on the further dates. At 20 sessions, Buy hit 172/324, Sell 30/76 and Hold 31/152. At 63 sessions, Buy hit 113/246, Sell 1/3 and Hold 0/1. The long rule concentrated almost entirely on Buy, leaving insufficient evidence for Sell and Hold. Do not deploy based on these results. Neither the overall nor the per-class evidence supports a 90% claim.

[Full results](stock-action-results.csv) include all 10 samples, both scoring modes and confusion counts. Each matrix column starts with the model action and ends with the realized action. Default rows are balanced_suggestion for swing and suggestion for long_term. For comparison, the [separate Buy-ranking study](COMBINED_BUYS.md) uses different coverage rules and additional historical inputs. Its hit rate does not describe this algorithm. Follow its reproduction steps to rebuild both evaluations.

The [follow-up test of selective actions](SELECTIVE_ACTIONS.md) compares the original suggestions with shorter lists at a target above 70%.
