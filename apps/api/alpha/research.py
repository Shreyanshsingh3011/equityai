"""Typed retrieval + deterministic report provider. No untrusted text is executed."""

from typing import Protocol
from .data import CUTOFF, provenance, adapter
from .scoring import universe, score


class ResearchProvider(Protocol):
    model_id: str

    def report(self, symbols: list[str], question: str, cutoff: str) -> dict: ...


class DeterministicProvider:
    model_id = "deterministic-research-v1"

    def report(self, symbols, question, cutoff=CUTOFF):
        stocks = universe(cutoff)
        sections = []
        sources = []
        tool_calls = []
        for symbol in symbols:
            stock = stocks[symbol]
            factors = score(symbol, cutoff=cutoff)
            observations = []
            for id in [
                "01-01",
                "01-15",
                "02-01",
                "03-01",
                "04-01",
                "05-01",
                "09-03",
                "09-08",
            ]:
                m = stock["metrics"][id]
                observations.append(
                    {
                        "metric_id": id,
                        "name": m["name"],
                        "value": m["value"],
                        "unit": m["unit"],
                        "reason": m["reason"],
                    }
                )
            data = adapter.load(symbol).as_of(cutoff)
            source = provenance(
                symbol,
                "reported_financials",
                stock["financial_period"],
                (
                    data.financials[-1]["published_at"]
                    if data.financials
                    else data.instrument.get("retrieved_at", cutoff + "T00:00:00+00:00")
                ),
            )
            source["url"] = f"/api/v1/instruments/{symbol}/provenance"
            sources.append(source)
            tool_calls.extend(
                [
                    {
                        "tool": "get_metrics",
                        "arguments": {
                            "symbol": symbol,
                            "cutoff": cutoff,
                            "ids": [o["metric_id"] for o in observations],
                        },
                    },
                    {
                        "tool": "get_score",
                        "arguments": {"symbol": symbol, "cutoff": cutoff},
                    },
                ]
            )
            available = sorted(
                (
                    (k, c["contribution"])
                    for k, c in factors["components"].items()
                    if c["score"] is not None
                ),
                key=lambda p: p[1],
                reverse=True,
            )
            why = ", ".join(f"{k}: {v:.2f} points" for k, v in available[:3])
            val = lambda id: stock["metrics"][id]["value"]

            def fmt(id):
                v = val(id)
                return f"{v:.2f}" if v is not None else "unavailable"

            sections.append(
                {
                    "symbol": symbol,
                    "title": stock["name"],
                    "summary": f'The long-term research score is {factors["score"]}/100 with {factors["coverage"]:.0%} factor coverage. Largest contributions: {why}.',
                    "business": f'{stock["name"]} is classified in {stock["sector"]} in the active instrument universe.',
                    "fundamentals": f'Latest published fiscal period {stock["financial_period"]}: ROE {fmt("01-01")}%, net margin {fmt("01-15")}%, annual revenue growth {fmt("02-01")}%.',
                    "valuation": f'Trailing reported P/E {fmt("03-01")}x. A multiple alone does not establish fair value.',
                    "technical": f'RSI14 {fmt("05-01")}; annualized historical volatility {fmt("09-03")}%; one-year maximum drawdown {fmt("09-08")}%.',
                    "catalysts": "No reviewed company catalyst or licensed news observations are available.",
                    "risks": [
                        (
                            "Synthetic data is illustrative."
                            if stock["data_status"] == "simulated"
                            else "Source observations are for internal development; adjustments and original availability are unverified."
                        ),
                        "Peer ranks depend on the currently available sector universe.",
                        "Annual statements can be stale relative to the price cutoff.",
                    ],
                    "missing_data": [
                        m["name"] + ": " + str(m["reason"])
                        for m in stock["metrics"].values()
                        if m["value"] is None
                    ],
                    "contradictions": "No independently corroborated source is configured; contradictions cannot be independently assessed.",
                    "observations": observations,
                    "score": factors,
                    "source_ids": [source["observation_id"]],
                }
            )
        return {
            "question": question,
            "as_of": cutoff,
            "model_id": self.model_id,
            "prompt_version": "research-tools-v1",
            "mode": "deterministic_fallback",
            "sections": sections,
            "sources": sources,
            "tool_calls": tool_calls,
            "risk_flags": [
                (
                    "SIMULATED_DATA"
                    if next(iter(stocks.values()))["data_status"] == "simulated"
                    else "INTERNAL_DEVELOPMENT_DATA"
                ),
                "RESEARCH_ONLY",
                "NO_EXTERNAL_MODEL",
                "NO_PERSONALIZED_ADVICE",
            ],
            "limitations": "The fallback retrieves selected stocks and generates a fixed structured report. It does not answer arbitrary natural-language requests or interpret uploaded news.",
        }


provider = DeterministicProvider()
