"""Reviewed annual figures. Keep periods and revisions in chronological order."""


def _fy26(title, published_on, pdf, page, income, profit):
    return {
        "periodEnd": "2026-03-31",
        "priorPeriodEnd": "2025-03-31",
        "versions": [
            {
                "title": title,
                "publishedOn": published_on,
                "pdf": pdf,
                "page": page,
                "figures": {
                    "income": {"current": income[0], "prior": income[1]},
                    "profit": {"current": profit[0], "prior": profit[1]},
                },
            }
        ],
    }


FILINGS = {
    "TCS": {
        "company": "Tata Consultancy Services",
        "incomeLabel": "Revenue from operations",
        "precision": 0,
        "periods": [
            _fy26(
                "TCS integrated annual report 2025–26",
                "2026-05-15",
                "https://www.tcs.com/content/dam/tcs/investor-relations/financial-statements/2025-26/ar/annual-report-2025-2026.pdf",
                167,
                (267021, 255324),
                (49210, 48553),
            )
        ],
    },
    "INFY": {
        "company": "Infosys",
        "incomeLabel": "Revenue from operations",
        "precision": 0,
        "periods": [
            _fy26(
                "Infosys consolidated annual financial statements",
                "2026-04-23",
                "https://www.infosys.com/investors/reports-filings/quarterly-results/2025-2026/q4/documents/consolidated/consol-fy26-annual-finstatement.pdf",
                3,
                (178650, 162990),
                (29440, 26713),
            )
        ],
    },
    "HDFCBANK": {
        "company": "HDFC Bank",
        "incomeLabel": "Total income",
        "precision": 2,
        "periods": [
            _fy26(
                "HDFC Bank financial results",
                "2026-04-18",
                "https://www.hdfc.bank.in/content/dam/hdfcbankpws/in/en/personal-banking/about-us/stakeholders-information/disclosures/other-stock-exchange-disclosure/2026/apr/18/financial-results.pdf",
                14,
                (495462.81, 470915.93),
                (76025.97, 70792.25),
            )
        ],
    },
    "ICICIBANK": {
        "company": "ICICI Bank",
        "incomeLabel": "Total income",
        "precision": 2,
        "periods": [
            _fy26(
                "ICICI Bank financial results",
                "2026-04-18",
                "https://www.icici.bank.in/content/dam/icicibank/india/managed-assets/docs/about-us/2026/financial-results-march-31-2026.pdf",
                11,
                (312118.36, 294586.94),
                (54207.70, 51029.20),
            )
        ],
    },
}
