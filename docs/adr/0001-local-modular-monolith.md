# ADR 0001 Local modular monolith

Status: accepted for the research alpha.

Use Next.js/TypeScript and FastAPI/Python as separate processes. Use NumPy numerical functions, a declarative registry and a database-backed single worker. SQLite is the default local store; PostgreSQL is the supplied container target.

This preserves source, analytics and account boundaries while allowing an immediate first run without vendor or infrastructure accounts. Redis, TimescaleDB, distributed workers, object storage and external model providers are deferred until a real entitled dataset and operational workload justify their cost. Plain CSS with local fonts and small SVG charts avoids a large client component/chart dependency stack.

Consequences: local demo setup is small; numerical results are reproducible; external services stay behind adapters. Replicated deployments still need shared rate limiting, versioned snapshot activation, production migrations, monitoring and separate security verification. These omissions are recorded as partial work, not as configured services.
