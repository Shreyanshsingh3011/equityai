# Investor workspace

The expanded EquityAI workspace uses the existing accounts, sources and analytics. It does not enable live feeds, intraday research, payments or broker execution.

## Investor journey

The overview is available without owner provisioning. A personal welcome card links to stock discovery, analysis and saved reasoning. Signed-in investors see their watchlist, note and alert counts, recent conversations and recent notes with review dates. Continuing research reopens the original conversation and restores its parameters.

`/compare` compares two to four distinct companies, using either the long-term or swing model. Raw closes, change, market capitalization, P/E, ROE, revenue growth, metric coverage and reporting cutoffs are displayed separately from factor scores. Each factor shows its contribution and effective weight. The whole comparison uses one captured source version. Cross-sector results include an explicit comparability warning. The CSV includes source status, version and risk notice. Null observations remain unavailable.

`/journal` keeps user-authored theses and counter-cases, optional review dates and exploring/reviewing/archived states. A stock-chat answer can be attached directly. Saving checks account ownership, matching company and the original answer digest. The note retains a pointer, source version, cutoff and digest; it does not recalculate the original evidence. Inspecting that link reopens the saved answer. A digest verifies stored-content consistency, not independent financial accuracy.

Notes can be searched, filtered, edited, archived, exported or explicitly deleted. Review dates are organizational reminders displayed in the journal; they do not schedule email or push delivery. Notes have a current revision and append-only audit events, not a historical content-version browser. Conflicting saves and stale deletes return 409. Reloading the saved note is an explicit action so unsaved text is not silently replaced.

## Storage and API

The private `resources` table stores `research_note` records. Existing account exports and account deletion include them. No schema migration, new table or public grant is required. Journal text is rendered as text by React, never as HTML. Audit entries contain record IDs and revision metadata rather than thesis bodies.

| Endpoint | Behavior |
|---|---|
| `GET /api/v1/workspace` | Authenticated, grouped resource counts, five recent notes and SQL-projected conversation summaries |
| `GET /api/v1/journal` | Authenticated, maximum 200 owned notes |
| `POST /api/v1/journal` | Validated note and optional verified evidence; atomic 200-note quota |
| `PUT /api/v1/journal/{id}` | Owned note and expected revision; SQL compare-and-update prevents lost edits |
| `DELETE /api/v1/journal/{id}?revision=N` | Owned note, expected revision, audit record and released quota |
| `POST /api/v1/research/compare` | Two to four distinct companies, explicit model and bounded cutoff; existing owner-only guard applies to internal Upstox observations |

## Performance and verification

The browser coalesces concurrent GETs without retaining resolved data. Mutations invalidate that request-sharing generation. Private queries identify their account and path and hide earlier data immediately when either changes. Verified public sample observations stay stable when a guest starts a demo, so the first chat answer is not lost. Internal source reads wait for the account lookup and remain scoped to that account. Initial protected actions also await the session lookup. Comparison and journal pages use separate dynamic imports. Comparison responses omit unused per-metric detail; company and chat views retain evidence inspection.

`tests/test_workspace.py` verifies ownership, quotas, concurrent revisions, stale deletion, receipt tampering, source restrictions and score consistency. `tests/client-requests.mjs` verifies concurrent-read sharing and invalidation. The baseline browser test intentionally delays the session lookup before running a backtest. `tests/browser-workspace.mjs` exercises comparison, exports, evidence-linked notes, reopening conversations, account isolation, mobile layout and sampled accessibility. Browser tools resolve the declared project dependencies and honor `CHROME_PATH`.

`scripts/benchmark_workspace.py` uses a temporary local SQLite database and 24 synthetic companies. Results in `evidence/workspace-performance.json` are local warm-cache API measurements. They exclude real-source, public-network and production-concurrency latency.
