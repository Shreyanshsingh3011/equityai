# Metric interpretation decisions

All 270 catalog identifiers and category counts are preserved. No name has been replaced by a random or dummy observation.

- TTM labels use the latest published fiscal twelve-month statement in the annual fixture. The reporting period is visible; unavailable quarters are not interpolated or carried forward into a new reporting period.
- `01-12` stability means population standard deviation of three annual EBITDA margins; lower is steadier. `01-34` persistence means lag-one EPS correlation and remains contextual rather than a return forecast.
- `02-02` and `02-14` require seasonal-adjustment history/model diagnostics and return null; simple quarter growth is not mislabelled as seasonally adjusted growth.
- `03-24` through `03-26` need historically known valuation snapshots; today's statement is never backfilled through past prices. DCF metrics require explicit scenario assumptions.
- `05-43` uses a documented 200-session PSAR initialization, AF .02/.02/.20. It can differ from libraries seeded from the entire history. `05-44/45` treat the latest equal extremum as the most recent occurrence. Ichimoku cloud spans use values calculated 26 sessions earlier.
- `06-07` keeps the catalog name but computes INR traded-value variability, not USD liquidity. `06-10` converts million-share statement units into individual shares.
- `07-02/04/06/08` compare annual same-quarter snapshots four quarters apart. Governance scoring is explicitly pledge-only in the fixture, not a review of directors, auditors or regulatory compliance.
- `08-09`, `08-10`, `09-05`, `09-07`, `09-16/17/18` use an explicitly synthetic benchmark in demo mode. They are not observations of NIFTY performance.
- Historical VaR/CVaR use positive loss percentages; maximum drawdown uses negative percentages. Sharpe assumes 0% risk-free return; Sortino assumes a 0% minimum acceptable return. These assumptions appear in formulas and simulator results.
- `09-10` measures sessions strictly below a running peak, including an unfinished spell. Flat prices have zero underwater sessions.
- Sentiment and event metrics require attributable, reviewed source observations. The absence of a feed is not neutral sentiment or a zero event count.

Nonfinancial operating ratios return not-applicable for banks/NBFCs/insurers. Dedicated banking/insurance alternative models are still required for production; the remaining demo score is not a validated financial-sector model.
