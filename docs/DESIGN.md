# Interface refresh

The investor overview now adds a dark welcome surface, three clear research steps, direct comparison/journal shortcuts and account-owned recent activity. The stock comparison uses a quiet tabular layout with raw observations and factor contributions. The journal pairs readable note cards with a focused editor; mobile layouts put the editor before the list and retain explicit save/cancel controls. Both use the Studio tokens in `apps/web/src/app/workspace.css`.

The user-selected premium fintech direction uses dark graphite navigation, a crisp white workspace, lime accents and bold typography. `apps/web/src/app/studio.css` contains the shared visual system after the base component stylesheet. The previous refresh stylesheet has been replaced. Existing analytical behavior and source disclosures remain in place.

The main navigation focuses on Overview, Stock screener, Research, Watchlist and Portfolio. Backtesting, the metric library, sources and score history remain under **More tools**, which opens automatically on those routes. Mobile users also get five direct shortcuts at the bottom of the screen. Settings remain available in the sidebar and account menu.

Research starts with **Stock chat**. A company picker accepts links such as `/research?symbol=TATASTEEL`, and changing the company updates the URL. **Compare companies** opens the structured multi-company report form. Switching modes preserves the current conversation and comparison report. Stock chat keeps saved conversations and parameter controls in compact disclosures, with supporting data and formulas on each answer. Optional model controls are shown only to an owner with the model enabled.

The Research Studio pairs a bounded conversation surface with a company-data panel. The company strip shows the observed close and last-session change; the data panel shows the long-term research score, P/E, ROE, revenue growth, metric coverage and a recent price path from the existing instrument observations. It does not introduce invented prices or a separate recommendation model. Null observations display as unavailable. The long-term snapshot is a reference; the chat's selected horizon and filters remain recorded separately on each answer.

Suggested questions use distinct cards with clear icons. The reading area scrolls independently so the question box remains reachable, and expanded history/parameter controls can grow the surface for comfortable editing. On narrow screens the data panel moves below the conversation. Browser verification checks the visible composer, data against the API, both research modes, light/dark themes and mobile navigation.

Signed-in investors can open the overview even while owner provisioning is pending. The backend continues enforcing the existing owner-only restrictions for internal Upstox observations. The interface change does not grant broader data access.

Every screen keeps its sample/internal-data label and market-risk notice. Light and dark themes, narrow screens, keyboard navigation, source inspection and existing analytical workflows are verified with browser journeys and sampled automated accessibility checks. Those checks are not a manual accessibility certification.
