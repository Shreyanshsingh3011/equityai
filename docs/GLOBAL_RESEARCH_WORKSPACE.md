# Management statements and equity valuation

This release adds `/commitments` and `/valuation-lab` under Research tools. Earnings pages link to both. All records are account-private, included in the existing account export/deletion flow, and reuse the private resource table. No new database tables, paid data/model subscriptions, broker execution or public source redistribution are introduced.

## Management statements

Add a source reference or text PDF first, then record an exact page excerpt with a speaker, label, statement date, review deadline and guidance/aspiration classification. Optional numeric targets support the same six statement metrics, currencies, scales, scope and reporting periods as reviewed financial observations. Target dates can be future dates; the reporting interval is still checked.

Statement dates cannot follow source publication. Numeric targets must end after the statement date and on or before the review deadline. Guidance cannot be recorded from a source published after the target period ended. These constraints do not independently authenticate the supplied dates, source publisher, speaker or statement contents.

Outcome reviews are separate immutable records, with a decision, reasoning, explicit personal confirmation and an exact quotation from a different, later-published document. Decisions are met, partially met, not met, changed or not assessable. Numeric met/not-met/partial decisions require the current matching reviewed observation and its original outcome source. Currency, scope, dates, frequency and illustrative/supplied evidence collection must match. Unit multipliers are normalized with Decimal arithmetic. Decisions inconsistent with the numeric target condition are rejected.

Comparing a threshold is separate from judging a management statement. No honesty score, management rating, fraud conclusion or independent verification is asserted. Users must distinguish aspirations, guidance, conditional statements and later revisions.

Changing or withdrawing a linked financial observation makes the earlier assessment visibly stale rather than rewriting its decision. Due/unresolved reviews and changed evidence appear in the personal briefing. Archive preserves history; removal deletes the statement and its assessments. Deleting an original source removes its statements and dependent assessments, including reviews quoting other sources; deleting an outcome source removes its associated reviews.

Limits: 100 statements per account, 20 assessments per statement, 500 assessments per account. Request IDs prevent duplicate creation on identical retries; changed payloads using a prior ID are rejected. Version checks cover the statement, assessment history and current numeric outcome. Account locks serialize decisions, capacity checks and deletion. Digests protect saved content integrity and do not certify financial accuracy.

## Equity cash-flow valuation lab

The lab is a simplified FCFE model with five- or ten-year constant forecast growth and a stable terminal-growth phase. Inputs are user-entered positive starting annual free cash flow to equity in currency millions, diluted shares in millions, forecast growth, cost of equity, terminal growth, currency, valuation date and a basis note. An explicit acknowledgement is required.

The model is equity valuation, not enterprise valuation. FCFE is not substituted with CFO or net income. Cost of equity is used rather than WACC. No additional net-debt/cash adjustment is added. Cash available to equity, financing, dilution, reinvestment and the share-count basis need defensible assumptions. Negative starting FCFE and variable financing/dilution paths are not supported.

Equity value is the sum of discounted yearly FCFE and discounted terminal equity value. Terminal value is final forecast-year FCFE × (1 + terminal growth) / (cost of equity − terminal growth). Equity value divided by diluted shares gives currency per share. Decimal calculations use a local 40-digit precision context; exact decimal strings are retained in the receipt. UI figures are rounded for display.

Bounds: forecast growth −50% to 100%; cost of equity 1% to 50%; terminal growth −5% to 8%; cost of equity must exceed terminal growth by at least 0.5 percentage points. Sensitivity varies forecast growth and discount rate by ±2 percentage points without silently clamping invalid cells. The terminal-value proportion is visible.

Reverse DCF solves the constant forecast growth required for the user-entered reference price with all other assumptions fixed. It uses a bounded 90-iteration monotonic bisection over the supported growth range. Out-of-range requests return an explicit unavailable result with bounds; they do not invent a solution. The reference price is not a live quote, forecast or recommendation.

Changing assumptions clears the old calculated result. Users can save up to 20 immutable snapshots across their account, compare assumptions in the same currency and download a JSON receipt. Saved models retain their policy version, input basis, calculation, limitations and evidence digest. Repeated saves with an identical request ID are idempotent. The model does not mutate holdings, shared market data, stock scores or stock-chat views.

## Research and remaining gates

See `GLOBAL_RESEARCH.md` for the sourced international feature review and next priorities. Provider descriptions are not independent head-to-head test results. This release does not include automatic guidance extraction, licensed transcripts, consensus estimates, predictive risk calibration or an independently reviewed real-company valuation dataset. Public market data remains labelled sample data. Existing source-validation and commercial acceptance requirements still apply.
