# Issuer filings pilot

Open **Issuer filings** on Home to find TCS, Infosys, HDFC Bank and ICICI Bank. The stock brief lists two audited consolidated financial figures for the year ended 31 March 2026. The comparison uses the 31 March 2025 column from the same filing. Prices, score calculations and chat continue to use their active market dataset.

The pilot links to the issuers' original PDFs at the pages checked on 3 December 2026. It publishes selected factual values and PDF links.

| Issuer | PDF page | Income line | Profit line |
|---|---:|---|---|
| TCS | 167 | Revenue from operations | Profit attributable to shareholders of the company |
| Infosys | 3 | Revenue from operations | Profit attributable to owners of the company |
| HDFC Bank | 14 | Total income, row 3 | Net profit for the period after minority interest, row 16 |
| ICICI Bank | 11 | Total income, row 3 | Net profit for the period after minority interest, row 17 |

The values retain the issuer's displayed precision in INR crore. Income definitions vary by sector. The TCS and Infosys figures use Ind AS and the bank figures use the basis in their audited consolidated filings.

## Filing questions and private follows

**Ask this filing** shows reported amounts, year-over-year growth, and the exact PDF page. The question runs against the selected filing version. The app calculates growth from the two annual columns, rounds it to two decimal places, and displays an unavailable value when the prior-year amount is zero or negative. Questions about the causes of a change point to the issuer's explanatory notes. Filing answers carry the market-risk disclosure.

**Follow a thesis** saves the selected filing, the growth figures and the investor's condition to their account. Conditions compare profit with income growth or compare a growth figure with a threshold. A later reviewed annual period or correction can appear in **What changed?** if it meets the rule. The inbox shows the saved baseline and the later filing with source links. Repeated saves preserve the original baseline, and the investor can remove a follow in the inbox.

## Recording a later correction

Check the later issuer or exchange notice against both displayed lines and periods. Confirm the consolidated basis, currency, units and exact PDF page. In `apps/api/alpha/issuer_filing_data.py`, preserve the original entry and append the correction to its period's `versions` with the publication date, page, figures and reason. Keep versions and annual periods in chronological order. The panel uses the last reviewed version and lists the original and subsequent versions under **Filing history**. An empty history means the pilot has no linked correction for the displayed figures. Add newer annual results as a new period.

The pilot uses manually reviewed snapshots. Ongoing filing monitoring and independent indicator comparisons still use the existing release process.

## Peer comparisons

**Compare issuer filings** uses the most recent pair of annual columns reviewed for both companies. TCS and Infosys use revenue from operations. HDFC Bank and ICICI Bank use total income. Each figure uses the period's latest reviewed source and links to its original PDF page. If a company has published a newer period, the comparison names that period and keeps both sides aligned. Missing comparable periods produce a message and links to the individual stock briefs.
## Results calendar

Open **What changed? → Results calendar** to see the next reporting period for the pilot companies. **My companies** includes companies on the signed-in investor's watchlist or followed filing theses. The wider pilot calendar is public.

The calendar in `apps/api/alpha/issuer_results_calendar.py` uses manually reviewed issuer disclosures. Mark an exact date confirmed after reviewing the issuer or exchange announcement. Keep tentative dates and issuer windows labelled, and leave the date pending when no date is recorded. Update **Sources checked** when reviewing the set. Passed dates are marked for a source recheck using the India calendar.

