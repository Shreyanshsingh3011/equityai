# EquityAI

EquityAI is the working name of the existing Sthapana Alpha product, using the same codebase, database, accounts and analytical engine. The updated [12-week roadmap](docs/ROADMAP_12_WEEKS.md) targets 130 independently source-validated release indicators while retaining all 270 definitions. The current 210 synthetic-data formula implementations are engineering progress, not evidence that the production validation gate has been met.

A working Indian equity research alpha with a public sample deployment and local development mode built with Next.js, React, TypeScript, FastAPI and SQLAlchemy. The first run uses clearly labelled synthetic prices, statements and ownership observations for 24 companies in eight sectors. No market-data credentials are required.

**This is an alpha, not a commercially cleared production platform.** It has 270 metric definitions and 210 implemented numerical formulas. Sixty definitions require additional sources or explicit scenario assumptions. Null values carry machine-readable reasons. Real trading and payments remain disabled.

## Public sample deployment

Home links to the **Issuer filings** pilot for four Indian companies. Stock briefs show audited annual figures, a prior-year comparison and the original PDF page. The **What changed?** inbox brings the review queue, research updates and alerts together. See [the filings pilot guide](docs/ISSUER_FILINGS_PILOT.md).

**More tools → Operating dashboards** records private IT-services and banking KPIs with exact source excerpts and personal review. Period comparisons require matching definitions and bases; incompatible or missing periods stay separate. See [the operating research guide](docs/OPERATING_DASHBOARDS.md).

**More tools → Order blocks** ranks active price zones across the loaded stock universe and displays sector breadth. Open a ranked stock to inspect its daily candle overlay, confirmation date, retest or invalidation, and estimated liquidity levels. A zone needs a close past a confirmed swing, at least one trailing 14-session average true range of displacement from the opposite candle's close, and a close outside that candle's range. Prices come from the synthetic fixture or the published provider snapshot. The ranking reflects price structure and makes no change to the Buy/Sell/Hold model.

Saved research boards now include **Review evidence changes**. New personal conclusions establish a compact baseline for later additions, corrections, withdrawals, removals and lost source eligibility. Older conclusions are explicitly unavailable for detailed comparison. See [the comparison and privacy rules](docs/EVIDENCE_CHANGE_REVIEW.md).

Open a saved research grid or moat notebook and choose **Research memo** for a cited report, single-company scope and printable HTML/Markdown/JSON exports. Reports preserve personal conclusions and evidence gaps without generating company claims. See [research memo behavior](docs/RESEARCH_MEMOS.md).

The private [research grids](https://equityai-internal.vercel.app/research-grids) and [moat notebook](https://equityai-internal.vercel.app/moat-notebook) compare source-backed personal interpretations, counter-evidence and research gaps. Reuse questions across companies, inspect exact citations and revisit dated conclusions when evidence changes. See [the workflow and limits](docs/RESEARCH_BOARDS.md).

Open [EquityAI](https://equityai-internal.vercel.app) without a Vercel account. Private features require EquityAI sign-in. Use the private local setup launcher to create your owner account, then connect Upstox from **Account → Data connections**. Keep the launcher private; it is excluded from the source archive.

The owner screen supports source imports/activation, company-event records, account security and optional model configuration. Until you connect and activate Upstox, data remains synthetic. Model calls are disabled until explicitly authorized. SMTP is unconfigured. See [the setup guide](docs/INTERNAL_RELEASE.md) and [verified implementation ledger](docs/IMPLEMENTATION.md) for exact behavior and remaining acceptance gates.

## Run with Docker

Requires Docker Desktop with Compose. From this directory:

```sh
docker compose up --build
```

Open [the workspace](http://localhost:3000) and [the API docs](http://localhost:8000/api/docs). Click **Start demo workspace** in Settings or save your first research idea to create an isolated demo account. PostgreSQL persists in a named Docker volume. This Compose configuration binds exposed ports to loopback and uses a local-only sample database password.

The manifests are supplied for reproducibility; see the implementation ledger for whether Docker was executed on the build machine.

## Run without Docker

Requires Python 3.12+, Node.js 24 and pnpm 10.11.0. These commands use SQLite and need no Redis, object store, vendor, merchant or AI service.

```sh
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -r apps/api/requirements.lock.txt
pnpm install --frozen-lockfile
python scripts/dev.py
```

If PowerShell script activation is restricted, invoke `.venv\Scripts\python.exe` directly instead of changing the machine policy. `scripts/dev.py` starts the API, web server and worker and stops them on Ctrl+C. `Start-Local.ps1` is a convenience launcher that detects a project virtual environment or the existing Codex runtime. The initial database schema is created on first run. Optional settings are documented in `.env.example`; the launcher loads `.env` if present.

For separate terminals, set `PYTHONPATH=apps/api` and run `python -m uvicorn alpha.main:app --host 127.0.0.1 --port 8000`, then `pnpm dev`. On PowerShell the environment syntax is `$env:PYTHONPATH='apps/api'`.

```sh
pnpm typecheck
pnpm build
pnpm --dir apps/web start
```

Docker enables Next.js standalone output. The normal Windows build avoids standalone filesystem junctions. The web proxy reads `API_INTERNAL_URL` at runtime, so one built application can target the configured API host.

## Free research pilot

Management statements at `/commitments` preserve source quotations, numeric targets and separate outcome reviews, with stale-evidence cues in your briefing. `/valuation-lab` provides explicit equity cash-flow assumptions, sensitivity, reverse DCF and private model snapshots. These use your sources and assumptions; no licensed feed or independently verified valuation is implied. See [the workflow guide](docs/GLOBAL_RESEARCH_WORKSPACE.md) and [global feature research](docs/GLOBAL_RESEARCH.md).

The earnings workspace at `/earnings` and the Results tab on company pages add private financial observations, explicit source review, versioned corrections, comparable reporting periods, earnings-quality review cues and bounded cited questions. Investor-supplied figures stay separate from shared market scores; a labelled synthetic exercise is available. See [the earnings guide](docs/EARNINGS_WORKSPACE.md).

Stock pages open with a compact cited brief. Use `/pdf-reader` for private PDF page extraction, original-page images, cited passage retrieval and figure review; `/briefing` for saved research changes, due notes and your own thesis conditions; `/feedback` for pilot tasks and ease-of-use feedback. Primary navigation is Home, Discover, Research and Portfolio.

This release uses free open-source libraries and existing hosting. No paid AI/data subscription was added. The public workspace still uses labelled sample data; actual source/email access requires private owner configuration. See [the pilot guide](docs/FREE_PILOT.md).

## Explore the application

- Open **Portfolio → Review exposure** to inspect company/sector concentration, set optional personal limits and preview hypothetical price moves without changing holdings. The bell opens a **Review centre** for due research notes, limit checks and stored alert history. These are in-app reviews, not outbound notifications or trade instructions.

- Keep original company-source links, dates and page excerpts in the private `/documents` room; search and export investor-added references. These are unverified references, separate from market observations.
- Compare two verified saved research answers at `/research-changes`; inspect numeric observations, reporting-period/source changes and edited parameters without fabricating history.
- Start at the personal overview to resume saved conversations and reach your watchlist, comparisons, journal and alerts.
- Compare two to four stocks at `/compare`, with long-term or swing factor contributions, raw observations, source cutoffs and CSV export.
- Save an answer to your private research journal. Write your own thesis and counter-case, choose a review date, and revisit the original verified answer. Conflicting edits cannot silently overwrite another window.

- Open a company and select **Analysis chat** to inspect the buy/sell case, opposing evidence, exact model weights, metric formulas and source references. Edit and apply parameter thresholds; every answer records its inputs and carries the market-risk disclosure. See [the chat guide](docs/STOCK_CHAT.md).
- Evaluate saved buy and sell calls against privately supplied market data with the [signal validation guide](docs/SIGNAL_VALIDATION.md).
- Search by company, ticker or demo ISIN; inspect charts, annual financials, factor contributions, peers and source provenance.
- Build nested AND/OR screens with numerical comparisons, ranges and raw sector percentiles. Save presets and export CSV.
- Keep private watchlists and in-app price, score and source-event alerts. Source switches pause earlier-source alerts; no live stream or outbound alert email is configured.
- Import manual portfolio transactions, view moving-average cost, realized/unrealized P&L, dividends, XIRR, close-flow TWR and concentration.
- Generate deterministic cited reports, or explicitly request a configured model explanation over retrieved metrics. Model figures and unknown citations are rejected; live model verification is still outstanding.
- Run momentum research backtests with previous-close signals, next-session-open fills, cash limits, liquidity ceilings, fees, slippage and spread assumptions.
- Use local signup/login, consent capture, account export/deletion, server-side quotas, test billing webhooks and operator-only admin diagnostics.
- Explore responsive mobile layouts, dark mode, PWA metadata and an offline notice. Sensitive API responses are never cached offline.

## Verification

```sh
# Set PYTHONPATH=apps/api:apps/worker on macOS/Linux;
# PowerShell: $env:PYTHONPATH='apps/api;apps/worker'
python -m pytest tests -q --junitxml=evidence/backend-tests.xml
python scripts/export_evidence.py
python scripts/benchmark.py
```

Run the browser journey with both servers running:

```sh
# First install Playwright's Chromium if a system Chrome is unavailable:
pnpm --dir apps/web exec playwright install chromium
node tests/browser.mjs
node tests/browser-workspace.mjs
node tests/client-requests.mjs
```

On Windows the browser script uses installed Chrome by default. Else it uses Playwright's browser; `CHROME_PATH` and `BASE_URL` override the defaults. It exercises real APIs without stubbing responses, and saves actual desktop/mobile screenshots and JSON results under `evidence/`.

The test suite includes a contract and missing-input case for every metric, stationary analytic references, recursive-indicator checks, sector exceptions, split invariants, publication cutoffs, late restatements, scoring bounds, account isolation, portfolio accounting, backtest causality, atomic usage counters, test webhook signatures and worker dead lettering. See [the implementation ledger](docs/IMPLEMENTATION.md) for observed results and limitations. Tests are engineering evidence, not independent financial-model validation.

## Operator workflows

Web registration never creates administrators. Set `PYTHONPATH=apps/api` and run `python scripts/create_admin.py` from a trusted local terminal. It prompts for a password without echo and refuses implicit elevation of an existing account.

The admin ingestion endpoint stages validated, entitlement-tagged CSV observations into an idempotent job. Run `python apps/worker/worker.py` with `PYTHONPATH=apps/api` to process jobs. The worker retries three times before dead lettering. Staged user observations do not replace the synthetic analytics universe; a reviewed vendor adapter activation remains necessary.

Test billing uses HMAC-SHA256 over the exact request body in `X-Alpha-Signature`, with `BILLING_TEST_WEBHOOK_SECRET`. Only `mode=test` events (`invoice.test`, `refund.test`, `subscription.cancel.test`) are accepted. IDs are idempotent. These events never mark a user as paid. Checkout returns an explicit unavailable response.

## Repository guide

| Path | Purpose |
|---|---|
| `apps/web/` | Next.js product, private workspace and admin views |
| `apps/api/alpha/` | Source adapters, analytics, API, auth and persistence |
| `apps/worker/` | Durable ingestion processor |
| `packages/metric-registry/` | Catalog and exported 270-spec registry |
| `packages/contracts/` | Generated OpenAPI and request DTOs; UI response types are in `apps/web/src/lib/types.ts` |
| `tests/` | Unit, integration, concurrency and real-browser journeys |
| `infra/` | Web/API container builds |
| `evidence/` | Actual test, performance, coverage and browser artifacts |
| `docs/` | Architecture, methodology decisions, security, runbooks and release gates |

## Before commercial use

Connect authorized market/fundamental/benchmark sources and validate their entitlement terms, trading calendars, corporate actions and historical membership. Complete financial-sector models, independent numerical review, realistic point-in-time backtests, production migrations, identity recovery/MFA, shared rate limiting, TLS, observability and restore drills. Configure merchant payments, a verified support/grievance contact and qualified legal/privacy/regulatory review.

See [architecture](docs/ARCHITECTURE.md), [metric interpretation decisions](docs/METRIC_CHANGELOG.md), [security](docs/SECURITY.md), and [commercial gates](docs/COMPLIANCE.md). Hosting, real feeds, real payments, broker approvals and legal clearance have not been supplied by running this demo.
