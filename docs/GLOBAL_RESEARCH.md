# Global research patterns and EquityAI's next priorities

Research date: 2 December 2026, India time. This review examines official descriptions of prominent global research platforms. It is not an exhaustive worldwide ranking, paid-account product test, accuracy audit or proof of customer demand. Suggested priorities are product judgments for EquityAI's current codebase and free-service constraint.

## The strongest recurring pattern

Good investing tools connect company evidence, expectations, comparisons and ongoing review. EquityAI already has screening, cited stock explanations, private PDFs, reviewed statement observations, period comparisons, personal research and portfolio review. Its next useful steps are deeper follow-through and clearer assumptions, backed by permitted real sources. A larger menu or more unsupported scores would add little value.

## What to learn from global platforms

| Platform | Capability described by the provider | Useful adaptation for EquityAI | Status here |
|---|---|---|---|
| Quartr | First-party IR research, transcripts, cited search and changes in company messaging | Preserve management statements and compare them with subsequent evidence | Source-linked statement tracker in this release; no transcript feed or automated language analysis. [Quartr Pro](https://quartr.com/products/quartr-pro) |
| AlphaSense | Conversational research with source citations and repeatable research workflows | A cross-company research grid with consistent questions, evidence and missing-data states | Proposed next. Existing private documents provide the foundation. [Official search guide](https://help.alpha-sense.com/hc/en-us/articles/42591266633875-Quick-Start-Guide-to-Generative-Search) |
| TIKR | Financial research, management guidance, estimates and valuation tools | Make valuation assumptions editable and preserve scenario snapshots | Equity cash-flow scenarios, sensitivity and reverse DCF in this release; no analyst-estimates feed. [Official plans/features](https://www.tikr.com/pricing) |
| Koyfin | Custom research views, financial analytics and an AI assistant spanning its tools | Contextual workspaces that keep a question, figures and outputs together | Continue simplifying the existing Research Studio; configurable views remain a later enhancement. [Kai documentation](https://www.koyfin.com/help/release-notes/kai/), [platform features](https://www.koyfin.com/llm-info/) |
| Simply Wall St | A compact visual summary across several assessment dimensions | Show business observations and evidence quality in an understandable first screen | Existing briefs already cover part of this; add clearly separated coverage/freshness indicators. Do not reproduce its branded Snowflake or imply a buy/sell signal. [Official explanation](https://support.simplywall.st/hc/en-us/articles/360001740916-How-does-the-Snowflake-work) |
| Stockopedia | Quality, value and momentum research classifications | Explain a stock's factor profile, suitable comparison group and style changes | Existing explainable factors are the base; further classification needs independent validation. Do not copy proprietary ranks. [StockRanks methodology overview](https://www.stockopedia.com/academy/articles/what-are-the-stockranks/) |
| FactSet | Factor-risk analysis and customised stress scenarios | Portfolio exposure to shared business drivers, beyond simple company weights | Proposed later, after reliable revenue/segment data and calibrated assumptions. [Official risk analytics](https://www.factset.com/solutions/portfolio-analytics/risk-analytics?hsCtaAttrib=191899239179) |
| TradingView | Watchlist-wide alerts with common conditions | Apply user conditions across a watchlist, bundle changes and explain each trigger | Existing alerts remain; richer watchlist rules depend on permitted refresh data and reliable schedules. [Official watchlist alerts](https://www.tradingview.com/support/solutions/43000739708-watchlist-alerts-your-trading-edge/) |
| Fiscal.ai | Source-auditable financial data and human verification | Treat correct definitions, periods and source review as core infrastructure | Continue the reviewed-observation pipeline and independent indicator checks; do not infer its vendor coverage is available free. [Official platform](https://fiscal.ai/) |
| Morningstar | Separating competitive advantage and valuation uncertainty in its research | A sourced moat notebook plus explicit uncertainty about assumptions | Proposed later; do not invent or reproduce proprietary analyst ratings. [Official research report explaining these concepts](https://www.morningstar.com/content/cs-assets/v3/assets/blt4eb669caa7dc65b2/blt149f85312e1ad1bd/Software_Moat_Report.pdf?con=10200) |

These are workflow lessons, not claims that the providers lack EquityAI's proposed features or that EquityAI matches their data coverage. Supplier accuracy, performance and scale claims have not been independently verified here.

## Selected for this release

### Management statements and subsequent evidence

Investors can record an exact quotation, speaker, statement date, review deadline and whether the statement is guidance or an aspiration. An optional numeric target includes its metric, threshold, unit, scope and period. Later personal outcome reviews retain a separate source quotation and reasoning.

Numeric comparisons use matching current reviewed observations. A target condition being satisfied is separate from judging whether a management statement was met. Withdrawn or superseded outcome observations make earlier linked reviews stale, prompting another review. No management honesty score or automatic fraud allegation is generated.

Outcome evidence must come from a different document published after the original source. Numeric guidance must have been published no later than its target period end. These are consistency checks on investor-supplied dates and records, not independent authentication of publication history.

### Valuation assumptions and reverse expectations

The valuation lab uses positive starting free cash flow to equity, a diluted share count, forecast growth, cost of equity and stable terminal growth. It displays the cash-flow schedule, value per share, sensitivity table and fraction of value attributable to the terminal period. A user-entered reference price can be inverted to find the constant forecast growth required by the model.

The model uses cash flows to equity and cost of equity consistently. It does not substitute CFO or net income, use WACC, add an additional debt/cash adjustment or fetch a market price. Constant share count and financing assumptions are simplifications. The financial methodology follows standard equity cash-flow valuation; it is not a proprietary predictive model. [NYU FCFE methodology](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/lectures/fcfe.html), [NYU equity-versus-firm valuation](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/lectures/val.html).

All inputs remain explicit personal assumptions, including any illustrative exercise values. Saving a model records an immutable snapshot. Changing an input clears the old result. A scenario difference is not an observed investment return, confidence interval, probability or trading recommendation.

## Ranked next opportunities

Implementation update, 2 December 2026: private cross-company research grids and moat notebooks are now implemented with manual source excerpts, personal interpretations, reusable questions, counter-evidence, missing-evidence cells and stale conclusion reviews. The opportunities table below records the research priorities at the time of the review; delivered behavior and limits are in `RESEARCH_BOARDS.md`. Independent real-company coverage and sector KPI datasets remain prerequisites for the broader dashboards.

| Next opportunity | Why it matters | Prerequisite / limit |
|---|---|---|
| Reviewed real-company coverage | Every downstream feature becomes more useful with trustworthy observations | Permitted acquisition/display rights, financial reviewers and the existing independent indicator-validation gate |
| Cross-company research grid | Compare pricing power, customers, guidance and capital allocation with the same questions | Bounded private documents, page-level references and explicit missing evidence; generated synthesis would require separate evaluation |
| Sector operating dashboards | Ratios alone miss how businesses actually operate | Defined sector KPIs with comparable units and periods; begin with two sectors |
| Business-driver portfolio exposure | Several holdings may depend on the same geography, commodity or customer | Sourced segment data, clear approximation rules and separately tested risk assumptions |
| Moat evidence notebook | Record the factual basis for pricing power, switching costs and competitive threats | Human-reviewed evidence and counter-evidence; avoid an unjustified single score |
| Material-change inbox | Give investors a reason to revisit a thesis | Reliable ingestion and source dates, deduplicated events, user thresholds and observed scheduler runs |
| Research memo and spreadsheet exports | Let investors review and share their assumptions outside the app | Preserve source rights, privacy, model versions and risk notices |
| Better source extraction and OCR | Reduce manual entry and expand document coverage | Evaluate signs, decimals, table headers and units; software can be free while compute is not |
| Multilingual explanations | Help investors understand financial terms and uncertainty | Preserve original numbers/citations and test comprehension with target users |

The first three are the best candidates after this release. Validate them through observed investor tasks before expanding into many asset classes or markets.

## Features to defer

Do not prioritise auto-trading, social tip feeds, guaranteed-return signals, intraday prediction, unreviewed news sentiment, or large autonomous research agents at this stage. These introduce additional data, execution, evaluation and moderation requirements while the source-validation work remains incomplete.

Institutional transcripts, consensus estimates, ownership feeds and news archives cannot be assumed free to redistribute. Upstox explicitly restricts showing its market data to other platform users, including free platforms; it remains an internal owner-only integration. [Upstox usage policy](https://upstox.com/developer/api-documentation/api-usage-policy/). Existing hosting quotas and commercial-use terms also require checking before a broader commercial launch; no plan upgrade is made by this release.

## How to choose the next feature

Observe 10–15 target investors using actual permitted source material. Measure whether they can find the exact evidence, distinguish reported facts from assumptions, recognise an incompatible period and complete a thesis review without assistance. Compare these task outcomes with their normal workflow. Track repeated evidence-backed reviews, unresolved financial errors and manual curation effort alongside engagement.

A good next feature should remove a documented research obstacle, preserve source traceability and be supportable within realistic data rights and operating limits. Competitor feature counts are not a substitute for those tests.
