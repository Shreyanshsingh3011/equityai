# Architecture

The product is a modular monolith with a separate web process and durable ingestion worker. The first-run universe is deterministic synthetic data. The owner may connect the read-only Upstox adapter for internal development. No execution request is made.

## Boundaries

`alpha/data.py` owns source adapters, synthetic OHLCV/statements, provenance, validation and publication-time snapshots. `alpha/metrics.py` owns metric definitions and numerical functions. `alpha/scoring.py` owns cached batch calculations, sector peer normalization and versioned strategy weights. `alpha/research.py` retrieves typed observations and produces deterministic grounded reports. `alpha/backtest.py` simulates price-only momentum strategies. `alpha/portfolio.py` accounts for manual transactions and returns. `alpha/store.py` owns persistence, sessions and append-only audit. `alpha/main.py` exposes versioned contracts, ownership checks, usage limits and operating gates.

The Next.js app proxies API requests through a same-origin route. The proxy resolves the API host at runtime, forwards session cookies and origin headers, limits upload bodies and keeps sensitive responses out of shared caches. The browser cannot choose a proxy destination.

## Deliberate defaults

- SQLite WAL removes infrastructure prerequisites for a developer. Docker uses PostgreSQL. Redis and S3 are deferred because the demo has no workload that justifies them. Database-backed jobs provide idempotent ingestion and three-attempt dead lettering.
- Two strategy weight vectors are implemented. Intraday scoring returns unavailable because entitled intraday data is absent.
- Peer values are winsorized at the 5th/95th percentiles. A median/MAD robust z-score maps through a logistic function to 0–100. Raw ascending/direction-adjusted midrank percentiles remain distinct from component scores. Components require 50% coverage; aggregate scores require 60% available model weight. Missing components are reweighted explicitly.
- The deterministic provider remains the default. The optional AI Gateway provider retrieves a bounded set of metric observations, requests structured qualitative claims, validates citation IDs and rejects model-supplied digits. The owner must explicitly authorize external sharing and billable requests before enabling it.
- Monetary statements are in INR millions, share counts in millions, per-share values in INR and market capitalization in INR millions. Traded value uses INR, not USD. Annual statements are the latest reported fiscal twelve-month window; no quarterly TTM series is interpolated.
- PWA metadata and an offline notice are included. Account and financial API results are never put in the service-worker cache.

## Performance design

The registry is evaluated once per symbol and publication cutoff. A bounded LRU caches the resulting universe; screen rules run against these results instead of making a request for every metric cell. Score calculations reuse cached raw values. The frontend splits research views into dynamic bundles, uses small SVG charts, requests independent resources concurrently, and serves licensed font files locally without a remote font dependency. Secondary company-data tabs fetch their additional payloads when opened.

This is not a distributed cache. Cache invalidation for a connected vendor requires a new dataset version, transactional snapshot activation and a cache-clear event in each API replica. Uploaded OHLCV records are staged and do not silently become research data.

## Historical integrity

Source rows are immutable. Snapshot selection filters publication timestamps before choosing the latest known version for each effective period. A late restatement cannot change an earlier snapshot. The backtest price signal uses the previous close and fills at the following available synthetic session open, with prior-session volume limits, fractional shares, cash-only funding and two-sided costs.

The synthetic calendar contains weekdays and omits exchange holidays. The fixture does not include delistings, symbol changes or actual corporate actions. A split-adjustment primitive is tested, but real corporate-action ingestion and a survivorship-complete universe are release blockers. Backtests use a synthetic equal-weight universe benchmark, never an authorized NIFTY index.

## Storage and schema

SQLAlchemy creates the initial schema on first run. Tables include users, hashed sessions, user-owned resources, audit records, immutable observations and durable jobs. This initial alpha does not include a production schema-upgrade migration chain. Before an existing shared database is upgraded, introduce Alembic migrations, backups, a tested rollback plan and explicit deployment sequencing.

Audit/source immutability is enforced in the ORM and in the hosted database. The private schema uses RLS and a dedicated role with no public-table read access. A database owner can still alter schema objects; backup/restore and operator procedures remain necessary.

## Sources consulted for framework behavior

- [Next.js deployment documentation](https://nextjs.org/docs/app/getting-started/deploying)
- [FastAPI container deployment](https://fastapi.tiangolo.com/deployment/docker/)
