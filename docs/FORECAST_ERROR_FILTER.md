# Testing forecast errors with intraday prices

The research question is whether learning from earlier mistakes improves selective Buy, Sell and Hold calls at equal coverage. The prior comparator is the peer ranking with the individual derivatives adjustment in [the positioning experiment](SIGNAL_VALIDATION.md). Results here are historical. The paper ledger, issuance rules and production service remain unchanged.

## Test design

The [minute archive](https://huggingface.co/datasets/BharathPESU/nifty50-1min-data/tree/fdad5c0686232eb49cf3f0036c575f67630bf744) provides 80 symbol matches across the existing samples. The builder kept 211,085 stock sessions from 2 February 2015 through 8 April 2026. It requires at least 350 distinct regular-session minutes and four boundary prices. It rejects duplicate times and a difference over 0.01 in log open-to-last return versus the NSE daily file. Using historical coverage for today's symbols can introduce selection bias. The denominator retains all matched historical calls, including stocks without minutes.

The model uses the previous session or earlier. It measures the first and last half-hour returns, mid-session return, late volume share, realized volatility and final price relative to late volume-weighted prices. It needs 16 of the past 20 sessions, four of the last five, and the most recent session. A missing minute history preserves the prior decision and score in each minute-dependent arm. The primary sample supplied recent minutes for 548/960 short and 148/273 long calls. All forecasts after the data runs out revert to the previous policy once the last observed session is stale.

The monthly ridge fits use at most five years of outcomes settled strictly before the fit month, at least eight issue dates and 150 examples. Each issue date has equal training weight. The response subtracts the mean error across stocks on that date. The training pool uses 2016–2018, 2019–2022, the primary and next-100 histories, with repeated symbol-date pairs counted once. The secondary and shifted replays contribute no rows to the error fits. Base forecasts still use each archive's own chronological fitting rules. Common securities and overlapping return windows mean these panels are correlated.

- **Disagreement** estimates errors from prior scores, model votes and price factors.
- **Minutes** uses session activity and its interaction with the forecast direction.
- **Joint** combines both sets of inputs.
- **Redecide** estimates residuals for all three actions and allows a switch only with a 0.05 score advantage.
- **Select only** is a follow-up diagnostic that preserves the Redecide ranking and restores the prior actions. It is excluded from model selection.

Development uses primary calls settled before 2025 and the prior cumulative floor's daily call counts. Equal counts preserve the opportunity to abstain. A second comparison takes the top fifth each date. All-call and original strict-subset results are reported separately. Scores are ranking signals, not calibrated probabilities. A descriptive target check requires more than 90% correct and at least 20% coverage before rounding. Verification still requires the separate forward trial.

## Reproduction

Use the five existing price and probability archives, the original institutional snapshots and stock report file, and the 2013–2026 TejHQ partitions from [the previous experiment](SIGNAL_VALIDATION.md). Use the [file hashes and source locations](error-filter-sources.csv) for the minute CSVs and the 58 offset-calendar ZIPs in separate directories. Keep the offset ZIPs out of the original stock training set. They supply previous-session measurements for the shifted forecasts only. Use DuckDB 2.0.1 with the research environment.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python scripts/build_minute_sessions.py minute-bars nse-adjusted sessions.json
python scripts/build_positioning_inputs.py shifted-bhav shift-reports.json
python scripts/replay_market_accuracy.py tejhq-top-50.csv --source "TejHQ 6a1e7a4 shifted start" \
  --train-from 2020-02-17 --through 2026-12-03 --probability-only --output shifted
python scripts/replay_error_filter.py --nse nse-adjusted --sessions sessions.json \
  --inputs flows --stock stock.json --extra shift-reports.json \
  --primary tejhq-top-50.csv tejhq-blended --secondary prices_sample.csv pit-blended \
  --earlier prices_sample.csv pit-earlier --bridge prices_sample.csv pit-bridge \
  --next100 next100.csv next100-replay --shifted tejhq-top-50.csv shifted --output results.json
```

The program writes the detailed JSON and a [summary CSV](error-filter-results.csv). The original five panels reproduce the prior comparator's per-date results at both horizons and under all four call budgets. The shifted panel has 22 short and seven long eligible issue dates in 2025–2026, with no exact date shared with the corresponding primary horizon. The two schedules still cover the same market period.

## Results at the previous cumulative floor

Development picked Minutes at 20 sessions and Joint at 63. The main 20-session result declined from 109 to 107 correct out of 206 (52.91% to 51.94%). The shifted 20-session result rose from 110/227 to 114/227. Minutes had no effect on all-call accuracy because it only changes ranking.

The table includes Redecide as an exploratory comparison after model selection. The same-subset Always Buy control uses the names retained by Redecide.

| 63 sessions | Prior | Development pick | Redecide | Always Buy | Retained |
| --- | ---: | ---: | ---: | ---: | ---: |
| Primary | 31/55 | 31/55 | 33/55 (60.00%) | 30/55 | 20.15% |
| Secondary | 34/63 | 33/63 | 37/63 (58.73%) | 25/63 | 20.26% |
| Shifted primary dates | 32/67 | 34/67 | 38/67 (56.72%) | 38/67 | 20.94% |
| Next 100 | 48/102 | 46/102 | 46/102 (45.10%) | 40/102 | 20.04% |
| 2019–2022 | 144/289 | 158/289 | 153/289 (52.94%) | 144/289 | 25.85% |
| 2016–2018 | 74/168 | 74/168 | 74/168 (44.05%) | 76/168 | 20.05% |

Restoring the prior actions on the newly selected names produced the same total correct on each of the six 63-session samples. The gain came from selection. Redecide called Buy 51 times out of 55 on the main sample. Only five dates contributed those 55 forecasts. On all 273 primary long calls, Redecide scored 110/273 (40.29%) and the earlier peer model 109/273 (39.93%). The original unmodified selector had 124/273 (45.42%). All variants remained at 22/29 (75.86%) on the original strict subset, covering 10.62%.

No model cleared the joint target. Repeated examination of historical panels and the small date count limit the conclusions. The ranking-only follow-up would require current minute coverage and a separately recorded forward comparison before any use in production.

The [company news follow-up](COMPANY_NEWS.md) compares changes to individual decisions and stock selection separately, then audits incorrect Buy decisions.
