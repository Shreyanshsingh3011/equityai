# Portfolio review and review centre

The portfolio review at `/portfolio-review` is private to the signed-in account. It values open quantities from the existing manual ledger using one captured source version. It reuses moving-average inventory accounting without recomputing historical XIRR or TWR. Existing portfolio accounting and transaction validation retain the same behavior.

The page shows marked value, company and sector weights, the combined weight of the three largest positions, HHI and its inverse (effective equally weighted positions). These describe allocation, not correlations or independently validated portfolio risk. Each available close retains its date. No company is silently dropped or assigned a zero price when a mark is unavailable.

## Personal limits

Optional company, sector and top-three percentage limits default to unset. They are user choices, not recommended allocations. Exceedances are current review cues, not trade instructions, persistent notifications or broker orders. Settings use the existing private resource store, are included in account exports/deletion, and carry an expected revision. A short account-row lock serializes changes; stale revisions return 409.

## Hypothetical sensitivity

The stress form takes a market move and supports overrides for multiple held sectors. An override replaces the market move for its sector. Each projected value equals its current marked value multiplied by one plus the assumed move divided by 100. The calculation uses fixed quantities and excludes fees, taxes, liquidity, rebalancing, correlations and second-order effects.

Sector impact shows each sector's contribution to the projected change. The market-only value applies the market move to every position. For each overridden sector, its additional effect equals its current marked value multiplied by the difference between the sector and market moves divided by 100. The export includes these values from the same holdings and price snapshot.

Pin up to three previews on the open page for side-by-side comparisons. Each column shows applied moves, portfolio value and sector contributions. Differences are measured from the first pin still in the comparison. When the holdings or price snapshot changes, the comparison requires fresh previews. The review export includes current pins and their full assumptions and results.

**Saved scenarios** keeps up to 20 named sets of market and sector moves per account. Run a preview to save its assumptions. Load those assumptions into the form and run a new preview against the current price and holdings snapshot. If an override has no matching holdings, the library names the sector and offers to load the available moves. The account export includes saved assumptions.

Moves are finite and bounded from −100% to +500%. Source and ledger fingerprints are checked before calculating a preview. If holdings, the source version or the valuation cutoff changed, the old preview is rejected and the page asks for a refresh. Source activation during calculation is also rejected. JSON exports retain observations, limits, assumptions, dates, source version and fingerprint.

## Review centre

`/reviews` combines three owner-scoped lists: active journal notes whose review date is due, current exceedances of the user's portfolio limits, and previously triggered alert records. The journal calendar uses India time (UTC+05:30), separately from the market-data cutoff. Archived and future-dated notes are excluded. A due-note link opens the exact owned note. Updating its review date or archiving it changes the next queue view.

The centre is calculated when opened or refreshed. It sends no email or push notifications, does not clear or reevaluate alerts, and does not represent unread-notification delivery. A previously triggered alert can remain in history after its original condition changes. Internal Upstox portfolio observations remain owner-only; a regular account can still see its own journal tasks while those observations are restricted.

## API and verification

- `GET /api/v1/portfolio-review`: authenticated exposure snapshot, source metadata and configured checks.
- `PUT /api/v1/portfolio-review/limits`: owned settings and expected revision.
- `POST /api/v1/portfolio-review/stress`: a version-checked read-only sensitivity preview.
- `GET /api/v1/review-centre`: owned journal tasks, stored triggers and available portfolio checks.

All database reads are account-filtered and bounded by the existing 10,000-transaction, 200-note and 50-alert limits. No new tables, schema grants or paid providers are introduced. Numeric reference, empty-book, account-isolation, concurrent-edit, source-change and India-calendar cases are in `tests/test_portfolio_review.py`. Browser journeys and sampled accessibility scans are recorded in `evidence/browser-review.json`. Synthetic tests do not establish independent financial accuracy or licensed live-data readiness.
