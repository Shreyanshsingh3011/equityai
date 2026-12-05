# Private operating dashboards

`/operating-dashboard` adds personally reviewed operating KPIs for the existing IT-services and banking company groups. It starts empty. There is no automatic acquisition, public data feed, model call, peer ranking or investment recommendation. Sources are supplied privately by the investor using the existing reference/PDF library.

## Definitions and research basis

IT services: constant-currency YoY revenue growth, operating margin, voluntary LTM attrition and closing employee headcount. Reporting dates describe the quarter/year; headcount is a closing measure and LTM attrition is a rolling twelve-month measure at period end. The definition note must preserve accounting standard, population, subsidiaries, contractor exclusions and exceptional-item treatment.

Banks: NIM, gross NPA, net NPA and CASA. NIM separates average total-assets and average earning-assets denominators. Gross NPA separates gross advances and customer assets. CASA separates closing and average deposits. Definition notes retain annualisation, provision/exclusion treatment and other reported qualifications. The platform does not silently harmonise these variants.

The scope choices follow distinctions visible in primary company reporting. TCS distinguishes workforce/attrition measures and margin adjustments; HDFC Bank publishes different NIM and GNPA denominator variants. These references inform the input catalogue; their company values are not preloaded or independently validated by this feature. [TCS quarterly results](https://www.tcs.com/who-we-are/newsroom/press-release/tcs-financial-results-q2-fy-2027), [TCS FY26 results and adjustments](https://www.tcs.com/who-we-are/newsroom/press-release/tcs-financial-results-q4-fy-2026), [HDFC Bank published metric bases](https://www.hdfcbank.com/content/bbp/repositories/723fb80a-2dde-42a3-9793-7ae1be57c87f/?path=%2FFooter%2FAbout+Us%2FInvestor+Relation%2FDetail+PAges%2Ffinancial+results%2FPDFs%2F2025%2Foct%2FKey-Parameters-Financial-Results-for-the-Quarter-ended-September-30-2025.pdf).

## Source and review workflow

Choose company, reporting scope, quarterly/annual frequency and evidence collection. Record a value, metric-specific basis, explicit definition note, ended reporting dates and exact source/page excerpt. The document must be owned, match the company, and have been published on or after period end and no later than today. Value ranges, decimal precision and whole-person headcount are bounded. A matching quote proves that the text is retained on the selected page; it does not authenticate the publisher or automatically prove that the manually entered value/definition has been interpreted correctly.

New records are candidates and are excluded from displayed values. Personal review requires explicit confirmation of company, quote, value, unit, dates, basis, standard and exclusions, plus reasoning. Rejection/withdrawal retain history. Corrections must target a current reviewed observation with the same company, metric, basis, scope, frequency, period end and source family. The predecessor's digest is pinned. Acceptance supersedes the predecessor atomically; deleting/withdrawing a replacement never revives that predecessor. To correct a wrongly selected basis, withdraw the wrong variant and record the correct variant separately.

Identical creation retries are idempotent within the selected source and request ID. Duplicate reviewed identities conflict, including cases with changed definition wording. Account locks serialize capacities/reviews. Allowance: 400 operating observations per account, including history. The existing private resource table, account export/deletion and source-deletion flows are reused; no new schema or migration is required.

## Comparability and calculations

Each metric/basis card uses its latest eligible reviewed period. Different basis variants get separate cards. A withdrawn latest period can leave an older, still-reviewed period as the latest available observation; the displayed period dates identify that limitation. Superseded observations are always excluded.

A prior value is eligible for comparison only when its period ends exactly one day before the current reporting period starts, with matching company, metric, basis, scope, frequency, collection and identical reviewed definition text. Missing periods are not bridged; quarterly and annual data and synthetic/supplied collections are not mixed. Exact wording is a conservative personal comparability attestation, not independent proof that the issuer's methodology is unchanged.

Changes use Decimal subtraction. Percentage metrics show percentage-point changes; headcount shows changes in people. No relative-growth rate, peer average, cross-company aggregate, valuation effect or automatic favourable/unfavourable signal is inferred. Displayed percentage values/changes use two decimal places; exact decimal strings are retained in the evidence register and JSON/CSV receipts.

## Privacy and exports

Sources are looked up in batches for the bounded inventory. Integrity mismatches fail closed. Source removal deletes dependent operating observations, including history. Account/board research does not alter shared quotes, scores, holdings, stock-chat recommendations or independently validated indicator counts.

Exports recheck the workspace version in a serialized snapshot and reject stale requests. JSON includes selected evidence, provenance, filters, limitations and a content digest. CSV retains current/prior values, units, exact current excerpt and comparison limits, using the existing spreadsheet formula escaping. Downloads contain private excerpts, preserve source-rights obligations and do not update after deletion. Market-risk notices remain present. No new runtime dependencies, paid service, plan upgrade, SMTP delivery or broker execution were added. Public market data remains labelled sample.
