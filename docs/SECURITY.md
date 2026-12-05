# Security and operating boundaries

## Threat model

Assets: passwords, session tokens, private holdings, reports, source entitlements and billing events. Entry points: JSON API, CSV uploads, authentication, billing callbacks and the same-origin proxy. Trust boundaries: browser/API, account/account, operator/source, worker/database and future vendor/LLM services.

Controls include scrypt password hashes with unique salts, hashed random session tokens, HttpOnly SameSite Strict cookies, explicit account ownership checks, independent admin authorization, consent capture, origin validation for mutations, upload size/schema checks, finite-number validation, CSV formula neutralization on export, bounded per-process rate limiting, signed idempotent test webhooks and append-only ORM audit records.

Web registration always creates a regular user. Use `scripts/create_admin.py` at a trusted operator terminal to create an administrator; an email address alone never grants a privileged role. It refuses implicit promotion of an existing account. Secrets belong in environment/secret-manager configuration, never the client or logs.

## Production gaps requiring engineering review

- Configure TLS, `COOKIE_SECURE=true`, exact allowed origins and a reverse proxy. Add a deployment-specific CSP with nonces for Next.js scripts.
- Review the implemented one-use email/reset actions, TOTP/recovery codes and session controls; configure and verify SMTP. Breached-password checks and a broader session-management UX remain additional work.
- Hosted rate limiting uses atomic shared PostgreSQL counters and keyed peer hashes, with a memory backend for local development. Verify ingress peer mapping, fixed-window policy and database capacity under production load. Untrusted forwarded headers cannot select another budget; shared connection peers may share a conservative limit.
- Add source entitlements, encrypted object storage, database encryption, tested database policies and tenant isolation review. The fixture source is public synthetic data.
- Add a production migration system, monitoring, alerting, retention enforcement and restore exercises. Keep database and worker inaccessible from the public network.
- Run dependency, container and application security scanners in the actual deployment environment. A passing unit suite is not an ASVS certification or penetration test.
- Set operational support, privacy/grievance contact and incident ownership before public use. Implement actual account verification and retention jobs.

## Incident response

Restrict ingress, revoke active sessions and affected provider credentials, preserve restricted audit evidence, identify impacted tenants/source entitlements, notify the responsible operator and qualified counsel, restore from a known-good snapshot, and verify isolation before reopening. Never place raw financial credentials or full personal data into an incident log.

## Backup and restore

For SQLite, stop writes and use Python's sqlite3 backup API; do not copy an active WAL database without its journal. For PostgreSQL use `pg_dump -Fc` into encrypted access-controlled storage. Restore into a new isolated database, run migrations and verification, compare source counts/checksums and exercise representative account queries before traffic switches. Restore testing has not been performed by merely supplying this runbook.
