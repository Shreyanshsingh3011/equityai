# Private earnings and financial evidence

Open `/earnings?symbol=TCS`, or the Results tab on a company page. This release implements the next research workflow without adding paid models, data subscriptions or database tables.

## Source and review workflow

1. Add a private source reference with page excerpts in the document room, or upload a text PDF in the PDF reader.
2. Record a candidate observation with its exact supporting excerpt, page, reporting start/end, frequency, consolidated/standalone scope, currency and unit multiplier.
3. Review the original and explicitly confirm the value, sign, unit, period and reporting scope. Add a review note.
4. Only personally reviewed, current observations enter this account's earnings workspace. Candidates and rejected, superseded or withdrawn observations do not.

Six observations are supported: revenue, operating profit, net income, operating cash flow, closing trade receivables and closing inventory. INR and USD are kept separate; unit multipliers support units, thousands, lakhs, millions and crores. Decimal input is retained and converted to currency units without binary floating-point arithmetic. Tables display currency millions for readability.

The source excerpt must exactly match the saved page. This verifies a text relationship, not the correctness of the number entered by the investor. Source publisher identity and financial contents are not independently authenticated. A personal confirmation does not satisfy the independent indicator-validation gate. Existing ordinary PDF figure notes remain separate and do not silently become observations.

No server fetch, automatic filing feed, external language model, OCR or licensed-market-data redistribution is introduced. Bring sources you are entitled to use. These observations never feed shared market calculations, factor scores, existing buy/sell explanations or holdings.

## Corrections and integrity

Candidates are immutable in their financial contents. To correct an accepted figure, create a new candidate that explicitly names the current observation it replaces. The metric, reporting scope, currency, frequency, dates and evidence collection must match. Approval atomically supersedes the earlier observation and records the replacement. Conflicting approvals are rejected. Withdrawing or deleting a current observation does not revive its predecessor.

Every record has an integrity digest; reviews require the last observed digest. The original source hash and exact excerpt are checked when reading and reviewing. Integrity is distinct from source authenticity. Histories retain the decision, timestamp, method and reviewer note. An account lock serializes mutations and capacity checks on PostgreSQL and SQLite.

Source deletion removes its dependent financial observations. Account export includes these private resources; account deletion removes them under the existing account flow. Resource queries are account scoped. Capacity is 400 observations per account, including archived review states. The existing 100-reference and PDF limits also apply. No schema migration is required.

## Comparable reporting periods

The view separates supplied sources and synthetic example sources, INR/USD, consolidated/standalone and quarterly/annual reporting. No exchange-rate conversion or standalone/consolidated mixing occurs. Year-to-date candidates can be recorded but are excluded from quarterly and annual views; no quarter is derived from them.

Quarterly periods must span 70–105 days; annual periods 350–380 days; YTD periods 140–310 days. Sources must be published after the observation period and cannot have future publication dates. These bounded calendar periods do not cover every issuer's fiscal convention.

The current column is the latest reviewed period, not a promise that the latest company filing has been ingested. A sequential comparison requires a contiguous period with a duration within seven days of the current period. A year-ago comparison requires end dates 350–380 days apart and comparable duration. Missing quarters are not skipped and annual cash flows are never assigned to quarters. Percentage growth requires a positive baseline; absolute differences can still be represented for zero or negative baselines.

Dates, sources, units and periods remain inspectable for each value. Incompatible or missing observations stay unavailable. No consensus estimates, earnings surprises or causal explanation of share-price movements is asserted.

## Earnings-quality review cues

Four deterministic checks use the same reviewed period, scope, currency and evidence collection:

- Operating cash flow / positive net income: review cue below 0.80×.
- Closing receivables YoY growth minus revenue YoY growth: review cue above 10 percentage points.
- Closing inventory YoY growth minus revenue YoY growth: review cue above 10 percentage points.
- Operating profit / revenue margin: review cue for a YoY decline of at least two percentage points.

These are illustrative product thresholds, not independently validated accounting-fraud or trading indicators. They require seasonal, sector and accounting-policy interpretation. Negative denominators and unavailable inputs are handled explicitly. Current source-sector classifications containing bank, financial or insurance disable these non-financial-company rules; sector-specific bank/insurance checks are not delivered.

## Questions about reviewed statements

The earnings workspace can answer bounded questions about revenue, net income, cash conversion, margins, receivables, inventory and current review conditions. Answers preserve the selected evidence collection, scope, currency, reporting basis and source version. An outdated version is rejected before an answer is produced. Each answer returns exact source excerpts, a policy version, evidence digest and risk notice.

This is deterministic explanation over private observations, separate from saved global stock-chat conversations. Answers are not saved automatically. Buy/sell recommendations, target prices, forecasts and unsupported questions are explicitly unsupported. No external model receives uploaded content.

## Synthetic exercise

For TCS, the investor may explicitly add a private worked example containing 30 invented observations across three quarters and two annual periods, backed by five synthetic references. It is labelled as an exercise and does not represent TCS financial statements. The example uses its own evidence collection and never mixes into the default account-supplied view. Its preset acceptance is labelled `synthetic_worked_example`, not personal or independent review. Creation is idempotent and respects capacity limits.

The example demonstrates negative cash-conversion and margin review conditions, source navigation and comparisons without claiming real market access. The public platform continues to use labelled sample market data. Connecting an authorised real source, independently validating the required indicators and completing commercial acceptance remain outstanding.
