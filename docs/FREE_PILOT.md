# Free research pilot

This release uses the existing hosting and free open-source PDF libraries. No paid model, OCR service, data subscription, hosting-plan upgrade, merchant service or broker execution is enabled. Existing hosting quotas still apply; the application imposes bounded PDF storage and processing allowances.

## Investor workflow

Four primary destinations—Home, Discover, Research and Portfolio—lead to research, portfolio and advanced tool groups. Stock pages open with a compact brief: source classification, strengths, counter-evidence, dated numerical observations with formulas and references, current research criteria and a fixed-revenue margin sensitivity. A business description remains explicitly unavailable when the source does not provide a verified one. Scores compare available sector peers; they are not profit probabilities or personal recommendations.

Margin scenarios use reported revenue and net income, preserving the source version, period, units and assumptions. No holdings or factor scores change. Quarterly comparisons require two explicitly identified quarterly observations and appropriate period spacing. Annual statements are never interpolated into quarters. The chat also supports plain-language explanations and reports insufficient quarterly evidence rather than inventing it.

## Private PDF reader

Upload an unencrypted PDF up to 4 MiB and 150 pages. Uploaded files remain private to the account. Original bytes are encrypted using the existing application key; metadata and extracted text use the existing private resource store. Original-file and extraction digests are checked when reading. The source publisher and reported figures are not independently authenticated by uploading a file.

Text/layout extraction uses pinned pypdf 7.2.0 (BSD-3-Clause). Original-page image previews use pinned pypdfium2 5.15.2 and its bundled PDFium notices. Parser and renderer run in separate processes with wall-clock limits and Linux memory/CPU limits. Decompression, page, text and image dimensions are bounded. PDF JavaScript and forms are not executed. Downloads use attachment disposition. Extraction can omit or truncate text and does not preserve all layout. Scans may be visually previewed but have no searchable OCR text.

Questions retrieve exact passages from extracted text. Citations navigate to and highlight the matching page text; an optional original-page image lets the investor inspect the source layout. No language model is used. Detected numeric layout rows preserve original cells; they are not an assertion about column meaning or units. Saving a reviewed figure requires an exact page excerpt plus an explicit value, unit, period and user confirmation. Such figures remain user-confirmed notes, do not feed market calculations and do not count toward the independent indicator-validation gate.

The free pilot allows 12 MiB of raw PDFs per account, 48 MiB across the application, 20 PDFs per account and 50 reviewed figures per PDF. Deleting a PDF removes its file and figure records. Two PDF processes can run concurrently using short database leases. Extraction attempts are capped at ten per account and forty globally per UTC day; previews at thirty per account and 120 globally per UTC day. Failed parsing/rendering attempts consume processing allowance. Lease expiry permits recovery after a terminated process. Account exports provide private download paths for original files instead of exposing stored ciphertext. Account deletion removes uploaded material.

## Personal briefing and feedback

The briefing combines due journal notes, comparable saved research changes, recent owned references/PDFs, stored alert history and current investor-defined thesis conditions. Calendar dates use India time; observation dates remain separately visible. Conditions are review cues, not broker orders. The briefing is not an automatic exchange-filing or licensed news feed.

Daily email is off by default. It requires owner-configured SMTP, a verified non-demo email address and explicit opt-in. Free pilot capacity is two verified subscribers and at most two messages per scheduled run. Daily job identifiers prevent normal repeat sends; ambiguous/failed delivery requires operator review instead of automatic retries. No email delivery is claimed until the actual SMTP channel is configured and tested.

The feedback page presents three investor tasks: find supporting evidence, understand counter-evidence and save a thesis. Responses record self-reported task completion and ease-of-use ratings. Owner operations aggregate responses by task. Agent/browser workflow fixtures are not real customer-pilot results; recruit and observe real participants separately.

## Connections and operations

The current project has no Upstox credential or SMTP environment configuration. The public release therefore remains a clearly labelled sample-data workspace. Upstox documents a free read-only Analytics Token; it still requires the user's own account and privately configured token. Its current usage policy restricts showing returned market data to other platform users, so this integration remains owner-only internal analysis. No redistribution entitlement is inferred from free API access.

- [Upstox Analytics Token](https://upstox.com/developer/api-documentation/analytics-token/)
- [Upstox API usage policy](https://upstox.com/developer/api-documentation/api-usage-policy/)

Owner operations show database reachability, configured channels, source-validation counts, PDF storage, feedback outcomes and the last authenticated scheduler completion. The existing daily cron also invokes the bounded optional briefing sender and records completion. An observed manual handler check is distinct from an automatically observed platform schedule.

`scripts/backup_restore.py` creates a gzip-compressed, Fernet-encrypted logical snapshot. Keep backups and the encryption key private and outside source archives. Restoration is restricted to a new local SQLite drill file and verifies table counts; active sessions and account-action tokens are not restored. `evidence/backup-restore-drill.json` records a successful read-only snapshot of the authorised private PostgreSQL schema and a local restore, without publishing records or credentials. The live database was not modified. This verifies a manual recovery process, not managed PITR or automatic recurring off-site backup.

Real-data mappings, at least 130 independent indicator comparisons, original publication timing, corporate actions, real email delivery and external operational/commercial acceptance remain separate gates. Test fixtures and uploaded unverified figures do not satisfy them.
