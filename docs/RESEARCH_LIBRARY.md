# Company references and saved research changes

The authenticated document room at `/documents` saves investor-added original HTTPS links, publication dates, reporting periods and optional page-numbered excerpts. It does not fetch websites, upload PDFs, authenticate publishers, extract full documents, produce document summaries or alter market observations. Every reference is labelled unverified. Only save excerpts you are entitled to retain.

References are immutable after creation and can be exported or deleted. A SHA-256 digest checks the stored payload, not the linked document's authenticity or continued availability. Links open externally; `#page=` requests a page from compatible PDF viewers. External websites may ignore this fragment. Up to 100 references are stored per account, each with up to 20 excerpts and 20,000 total text characters. Literal search matches one to eight words in a single saved excerpt; it returns at most 20 passages, exact text, the source link, page, dates and stored digest. It is not a search of unsaved pages or an AI answer.

`/research-changes` compares two actual, owned stock-chat receipts after checking their stored evidence digests. The earlier analysis must precede the later answer in both generation time and valuation cutoff. Company, investment horizon, policy, illustrative status and data status must match. Unsupported answers and identical receipts are rejected. No historical snapshots are generated retroactively and no market observations are recomputed.

The view separates changed threshold/coverage/criterion definitions from changed evidence observations. Numeric differences require both observations to be available and valid with matching units and formulas. Unavailable or absent observations are never zero-filled. Reporting-period changes are explicitly identified. Source references and snapshot identifiers remain visible; exports include both evidence hashes and compared observations. Changed questions can include different metrics. Source changes and parameter changes can affect outputs, so a difference is not proof of causation, news attribution, investment performance or a forecast.

All records use the existing private resource store with explicit owner predicates. Account exports and deletion include source references. Creation holds a short account-row lock while checking the account-wide reference quota; there are no external requests under the lock. No schema migration, public grants, additional providers or model calls are required. Saved-answer list queries project only summaries in SQL. The comparison reads two selected receipt bodies.

Endpoints:

- `GET /api/v1/documents?symbol=…`
- `POST /api/v1/documents`
- `DELETE /api/v1/documents/{id}`
- `GET /api/v1/documents/search?symbol=…&q=…`
- `GET /api/v1/research-changes/answers?symbol=…`
- `POST /api/v1/research-changes/compare`

Backend checks cover isolation, unsafe links, bounded content, serialized quotas, exact search, source/receipt integrity, incompatible snapshots, reporting-period changes, missing inputs and numeric comparisons. Browser checks cover actual user workflows, exports, logout, responsive layouts and sampled accessibility. These do not establish independent source or financial validation. The existing live-data and commercial acceptance gates remain applicable.

The separate PDF reader at `/pdf-reader` now supports private uploads, extraction, page previews and reviewed figure notes. It is distinct from this manually curated reference room; see `docs/FREE_PILOT.md`.
