# EquityAI internal release

The hosted workspace is https://equityai-internal.vercel.app. The production address is publicly accessible as a labelled sample-data release. Vercel authentication protects preview and generated deployment URLs. EquityAI authentication protects private research, and owner authentication protects source credentials.

1. Open the private owner setup launcher supplied locally. Choose your email, name and password. The setup key cannot create another owner while an owner exists.
2. From Account, open Data connections. Enter an Upstox access token privately and confirm internal development use. The server verifies access and encrypts the credential; it never returns the saved token.
3. Sync a small group of NSE companies, review import results and activate Upstox internally. Until activation the application uses labelled synthetic fixtures. Source activation replaces the universe rather than blending it with demo observations.
4. Review Data & sources and each company's Sources tab. Missing financial inputs stay null. Price bars and statements retain their source snapshots and retrieval times.
5. Enable an authenticator under Account security and save the eight one-use recovery codes. SMTP configuration is required for email verification and password-reset delivery; the hosted app reports this requirement explicitly until configured.

## What is verified

The backend uses the dedicated `equityai_app` PostgreSQL role and the private `equityai` schema in the approved `finai-preview` Supabase project. The role has no schema-create permission and cannot read `public.users`. Browser roles have no schema access. Every application table has RLS, and immutable source/audit records have database mutation protection. Account ownership is enforced in the backend; this is a private server database connection, not browser access through Supabase REST.

Deployment uses Vercel Services (Beta) for Next.js and FastAPI, with encrypted server environment variables, secure HttpOnly session cookies and no secrets in the source payload. No existing public table or existing Vercel project was changed.

## Remaining product gates

- The user's Upstox token and source entitlements must be connected privately before real observations can be verified. No token was available during the build. HTTP and normalization tests use controlled responses; they do not establish successful live vendor access.
- Upstox statements lack original publication timestamps in the documented responses. Their availability is conservatively the retrieval time. Provider backtests are disabled until point-in-time history and corporate actions are independently reviewed.
- The registry contains 270 definitions and 210 implemented formulas. The updated MVP requires 130 independently source-validated indicators with category quotas. Synthetic tests do not meet that gate.
- Research has a deterministic cited provider and an optional grounded AI Gateway provider. The model path is off by default; it requires explicit authorization, Gateway credits and live evaluation. No billable model request was made during this build.
- In-app price, score and company-event alerts are implemented. Announcements can be recorded by the owner with source references; an automated licensed event feed is still outstanding.
- SMTP, commercial market-data rights, production legal review, payment processing and regulated research permissions are unconfigured. No paid subscriptions or trade execution are enabled.
- Import jobs persist and can be run from the owner UI. A daily Vercel schedule (`0 2 * * *`, UTC) calls the secret-protected internal job endpoint, retries up to two pending/retry imports and runs bounded expiry cleanup. Configuration alone does not prove a scheduled execution; inspect runtime logs after the first run. No automatic market refresh is configured. A long-lived worker is supplied for local/Compose use.

This release is usable for internal setup, testing and source integration. It does not claim completion of the full production product.

For this hosted Python release, configure AI_GATEWAY_API_KEY in the private server environment before enabling model answers. Request-header OIDC authentication is not used. No live model call was made during verification.

## Source comparisons and request limits

Open **Data connections → Release checks and source comparisons** after owner setup. Choose a company and metric, then record the independently retrieved reference value, matching unit and period, HTTPS source and exact filing/table locator. Receipts preserve the calculation version and source snapshots. Failed or withdrawn latest comparisons invalidate earlier passes for that company/metric. A changed calculation fingerprint requires new comparisons. Demo data and reserved example sources remain practice and count as zero; reaching the category quotas is not commercial or independent audit certification.

The hosted configuration selects `RATE_LIMIT_BACKEND=database` and a distinct private `RATE_LIMIT_SECRET`. PostgreSQL atomically enforces 30 authentication mutations and 600 general requests per fixed minute per connection peer. Forwarded client headers are not trusted. Verify ingress peer mapping and production load before public release: a shared proxy peer can conservatively share a budget. A database error fails closed with a sanitized 503. Local development defaults to an in-process limiter. Only HMAC peer digests are persisted; daily cleanup removes rate counters older than two calendar days (at most 50,000 per run), plus up to 5,000 expired sessions and 5,000 expired account actions. Business usage and immutable sources/audits are retained.
