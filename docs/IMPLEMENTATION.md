# Verified implementation ledger

Investor workspace and backend verification: 2 December 2026 (client date). EquityAI is the renamed Sthapana Alpha codebase. The public sample workspace is https://equityai-internal.vercel.app. Full commercial-product acceptance is not claimed.

## Delivered source behavior

- Private sector operating dashboards cover four IT-services and four banking metrics with explicit denominator/measurement variants, bounded Decimal values, exact document/page quotes and personal review. Candidates stay excluded; corrections supersede explicitly and withdrawals do not revive older revisions. Only adjacent, identically defined periods are subtracted; other bases, scopes, frequencies and source collections stay separate. Version-checked JSON/CSV exports, source cascades and account isolation reuse the existing resource store. There is no automatic peer ranking, public dataset, model call or independent financial validation. See `docs/OPERATING_DASHBOARDS.md`.

- Private evidence change review: new conclusion snapshots retain compact fingerprints without duplicating source text. Owned, version-checked comparisons distinguish additions, correction chains, withdrawals, removals and eligibility changes, preserve retained source context and identify history-only or unexplained differences. Legacy baselines are not fabricated. Briefing deep links, company filters and full-board JSON receipts are available. No automatic corporate-news feed, financial materiality ranking or model generation is asserted. See `docs/EVIDENCE_CHANGE_REVIEW.md`.

- Private research memos assemble active board notes into question/company sections with numbered, deduplicated exact citations, opposing evidence and explicit gaps. Company filtering retains the original board-wide conclusion scope. Version-checked, serialized readonly generation preserves stale-evidence warnings and produces escaped printable HTML, Markdown and JSON content receipts; late client responses are discarded. No new facts, paid model call, server-side PDF generator, source redistribution or saved resource is asserted. See `docs/RESEARCH_MEMOS.md`.

- Private qualitative research: reusable two-to-four-company question grids and one-to-four-company moat notebooks, exact page citations, supporting/challenging/context notes, reviewed financial observation links, immutable corrections, explicit gaps, dated conclusion snapshots, stale-evidence/briefing cues, source cascades and private JSON/CSV exports. Coverage is not a quality or moat score. No generated synthesis, independently authenticated company research, new paid service or shared-market mutation is asserted. See `docs/RESEARCH_BOARDS.md`.

- Global research workflows: private source-linked management statements and numeric targets, immutable personal outcome assessments, stale-evidence review cues in the briefing, source-deletion cascades, bounded equity cash-flow valuation, sensitivity, reverse DCF, private saved assumption snapshots and JSON receipts. Real calculation responses arriving after inputs change are discarded. No management honesty score, licensed transcript feed or independently verified company valuation is asserted. See `docs/GLOBAL_RESEARCH_WORKSPACE.md` and the sourced product review `docs/GLOBAL_RESEARCH.md`.

- Private earnings workspace: exact-source candidate observations, explicit personal review, decimal unit normalization, conflict-safe corrections/withdrawal, source deletion cascades, quarterly/annual comparisons, four sourced earnings-quality review cues and bounded source-versioned financial questions. Investor-supplied sources and a separate synthetic exercise remain private and never feed shared scores. No real-data validation or licensed public feed is asserted. See `docs/EARNINGS_WORKSPACE.md`.

- Free research pilot: compact cited stock brief, explicit fixed-revenue margin sensitivity, honest quarterly availability, plain-language chat, four primary navigation destinations, private PDF text/table extraction and original-page preview, user-confirmed figure notes, personal briefing/thesis checks, optional verified-email opt-in, pilot feedback aggregates and owner operational checks. A read-only private-schema backup restored into a new local SQLite database with sessions revoked. No paid service was enabled. See `docs/FREE_PILOT.md`.

- Private company-source references with immutable investor-added page excerpts, dates, literal passage search, provenance exports and deletion. Saved research comparisons verify both receipt hashes and separate parameter edits from changed numeric observations, periods and sources. The reference room does not fetch websites or verify publisher authenticity. Separate PDF extraction is described below. See `docs/RESEARCH_LIBRARY.md`.

- Private portfolio exposure review, optional personal concentration limits, non-mutating hypothetical stress previews and a review centre linking due journal notes, current limit exceedances and stored alert triggers. Snapshot fingerprints prevent previews against changed holdings or source versions. India-calendar review dates remain separate from market-data dates. See `docs/PORTFOLIO_REVIEW.md`.

- Personal investor overview, two-to-four-stock comparisons and a private research journal with verified chat evidence links, review dates, conflict-safe edits, exports and account isolation. Concurrent browser reads share work without caching resolved private data; startup actions await the initial session lookup. See `docs/INVESTOR_WORKSPACE.md` for API boundaries and limitations.

- Next.js, React, TypeScript and FastAPI application with responsive dashboards, search, stock detail, a 270-definition registry, nested screening, saved screens, CSV exports, watchlists and manual portfolios.
- Premium fintech interface with dark navigation, bold typography, lime accents, mobile shortcuts and a two-pane Research Studio. Company prices, ratios, long-term scores and recent closes sit beside the bounded chat surface. Company comparisons use a separate mode. Signed-in investors can open the overview while owner setup remains pending; backend source-access restrictions are unchanged. See `docs/DESIGN.md`.
- Stock-specific evidence chat explains buy/sell cases with counter-evidence, model weights, editable threshold rules, exact observations, formulas and source references. Every answer displays the market-risk notice, preserves its inputs and identifies synthetic data. Named metric questions are supported; unverified forecasts/news and personal allocations are explicitly unsupported. No external model call is needed. See `docs/STOCK_CHAT.md`.
- Saved stock conversations support account-isolated cursor pagination, parameter restoration, follow-up questions and evidence receipt downloads. Stored receipt digests are checked before reopening or retrying an answer. Integrity checks do not establish independent financial validation.
- 210 numerical formulas, rules-based long-term/swing scores, explicit factor contributions, coverage gating, missing-input reasons and financial-sector exceptions. Sixty definitions require additional sources or assumptions.
- Upstox internal-development adapter with encrypted credentials, owner-only access, bounded retries, immutable original responses, annual statements/ownership, daily candle imports and durable import jobs. No live vendor access was verified because the user's token is not connected yet.
- Version manifests pin each calculation to immutable source snapshots. Demo fixtures and imported observations use separate universes; source changes cannot change the inputs midway through a versioned batch.
- Account setup, scrypt login, hashed sessions, one-use expiring verification/reset links, session revocation, encrypted TOTP, replay protection and eight one-use recovery codes. SMTP delivery is implemented but unconfigured in the hosted environment.
- Saved score observations and factor changes, scoped to the account, model and source family. History is not retroactively fabricated.
- Price, score and company-event alerts. Owner-supplied announcements retain HTTPS source references and publication times, with explicit simulated/operator-supplied labels. Alerts are evaluated on creation, page refresh, event ingestion and worker runs. No automatic licensed news feed is claimed.
- Deterministic cited reports plus opt-in AI Gateway explanations over bounded metric retrieval. Model output must use known citations, cannot supply numerical figures, and fails closed on invalid output. The owner must authorize data sharing and billable calls; the default is disabled. Model HTTP behavior is tested with controlled responses; live model generation has not been verified.
- Price-only synthetic backtesting with prior-close signals, next-open fills, explicit costs, capacity and cash constraints. Provider backtests remain disabled pending publication/corporate-action review.
- Private Supabase schema with 13 RLS-enabled tables, a dedicated application role, database source/audit mutation protection, secure server configuration and a Vercel Services deployment with public sample access and protected preview/generated URLs. Services is Beta. The application role has no SELECT permission on any of the 50 existing public tables and no schema-create permission.
- Owner release checks record immutable, independently sourced metric comparisons, exact units/periods, bounded tolerances and calculation fingerprints. Withdrawals append records; they never revive superseded passes. Synthetic comparisons are practice and do not count toward the 130-indicator category quotas. Source independence is operator-attested, not automatically certified.
- Atomic PostgreSQL request counters share limits across API processes, with HMAC-hashed connection peers and fail-closed errors. Daily scheduled maintenance is configured to remove expired counters, sessions and account actions and retry up to two pending imports; automatic market refresh is not configured.

## Observed verification

- Backend: **1170 passing tests**, including all 270 metadata/missing-input contracts, analytic references, numerical recurrences, ownership, concurrency, account recovery/MFA, provider normalization, version pinning, alerts, model-output validation, shared request limits and immutable reference comparisons. See `evidence/backend-tests.xml`.
- Browser: **103 real journeys**, zero recorded runtime errors, including owner setup, authenticator enrollment/recovery login, score history, company-event alerts, private research and portfolio reviews. See `evidence/browser-results.json`, `evidence/browser-operations.json`, `evidence/browser-chat.json`, `evidence/browser-design.json`, `evidence/browser-workspace.json` and `evidence/browser-review.json` and `evidence/browser-library.json` and `evidence/browser-pilot.json`, plus `evidence/browser-earnings.json` and `evidence/browser-global.json` and `evidence/browser-boards.json` and `evidence/browser-memo.json` and `evidence/browser-evidence-changes.json` and `evidence/browser-operating.json`.
- Accessibility: zero automated A/AA violations on **111 checked screens**. This sampled automated check is not a manual accessibility certification.
- Optimized production build and TypeScript compilation pass. A fresh local output directory avoids Windows build-directory permissions; generated outputs are excluded from packaging.
- Python advisory scan: 38 pinned packages, zero returned vulnerability IDs after upgrading cryptography to 50.0.2. The current Node production audit covers 62 dependencies and reports zero advisories. These scans do not replace a penetration test.
- Docker and hosted GitHub CI were not executed on this build host. No real model credits, email delivery, payments or broker execution were used in verification.

## Recorded CPU benchmark

The following measurements were recorded on the earlier synthetic calculation engine, before the account/provider release work. They are not measurements of hosted vendor or model latency.


The NumPy engine uses cached per-context series and bounded vectorized exponential-recurrence blocks. Six long-series tests compare this implementation to a scalar recurrence. Raw metric batches and scores have bounded cross-request caches.

The recorded local benchmark evaluated **1,350,000 metric entries across 5,000 synthetic identities in 218.24 seconds**, including 1,050,000 implemented formula calls. A new calculation context is created for every identity; the workload reuses 24 deterministic path/statement shapes. This is not a licensed 5,000-company dataset or a live-feed capacity claim.

Screening 5,000 precomputed rows over 30 runs measured **38.34 ms median / 70.50 ms p95**. Cold calculation of the 24-stock universe measured 3.85 seconds. These CPU microbenchmarks exclude vendor latency, network load, realistic historical storage, distributed cache invalidation and production concurrency. See `evidence/performance.json`. A partial scalar baseline is retained separately and is not a controlled before/after study.



## Remaining acceptance gates

1. Connect the user's Upstox token privately, verify actual entitlements/response mappings, and independently validate at least 130 indicators with category quotas. Synthetic formula tests do not satisfy this source-validation gate.
2. Configure SMTP and verify actual email delivery. Enable AI Gateway only with authorized data sharing, account credits and a spending limit, then evaluate live responses.
3. Review corporate actions, original publication timestamps, exchange calendars, delistings and genuine benchmark/history data before enabling source backtests or making research-quality claims.
4. Complete production operations and commercial review: load-test shared request limits and ingress peer mapping, nonce-based CSP, monitoring, backups/restore drills, broader retention, support/privacy contacts, source display rights and applicable legal/regulatory review. Confirm actual scheduled maintenance executions. Real payments and broker execution remain disabled.

See [the internal release guide](INTERNAL_RELEASE.md) for setup and operational limits.
