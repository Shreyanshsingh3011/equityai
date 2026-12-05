import json
import sys
from datetime import date
from pathlib import Path
from uuid import uuid4

from alpha import market, stock_chat
from alpha.data import current_cutoff
from alpha.issuer_quarterly_data import QUARTERS
from alpha.issuer_quarterly_evidence import quarterly_answer, quarterly_catalog

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.build_issuer_quarterly_catalog import MANIFESTS, build_catalog
from scripts.validate_signal_accuracy import read_signals


def test_catalog_matches_the_reviewed_preview_and_filing_manifests():
    assert QUARTERS == build_catalog(MANIFESTS)
    assert set(QUARTERS) == {"TCS", "INFY", "HCLTECH", "TECHM"}
    assert sum(map(len, QUARTERS.values())) == 11
    assert QUARTERS["TECHM"][0]["metrics"][1]["differencePct"] == -11.79
    assert [metric["kind"] for metric in QUARTERS["TCS"][0]["metrics"]] == ["revenue"]


def test_historical_query_never_uses_an_issuer_release_on_the_cutoff_day():
    old = quarterly_catalog("techm", date(2026, 10, 15))
    new = quarterly_catalog("TECHM", date(2026, 10, 16))
    assert old["quarters"][0]["periodEnd"] == "2025-09-30"
    assert new["quarters"][0]["periodEnd"] == "2026-09-30"
    assert quarterly_catalog("HDFCBANK")["quarters"] == []
    evidence, answer = quarterly_answer("TECHM", "Compare earnings with expectations for 2023-09-30")
    assert evidence["quarter"] is None
    assert "No reviewed earnings comparison" in answer[0]
    assert stock_chat.topic("How did earnings compare with analyst estimates?") == "earnings_expectations"
    assert stock_chat.topic("Compare with the previous quarter") == "quarter_comparison"


def test_chat_receipt_keeps_cited_quarterly_evidence_out_of_the_market_audit(tmp_path):
    version = market.state()["version"]
    request = stock_chat.ChatRequest(
        conversation_id=uuid4(), symbol="TCS", dataset_version=version,
        question="Compare earnings with expectations for 2025-09-30",
    )
    receipt = stock_chat.explain(request, version, current_cutoff())
    assert receipt["topic"] == "earnings_expectations"
    assert receipt["quarterly_evidence"]["quarter"]["periodEnd"] == "2025-09-30"
    assert "12,075.00" in receipt["answer"][2]
    assert "subject to market risk" in receipt["disclaimer"]
    file = tmp_path / "quarter.json"
    file.write_text(json.dumps(receipt), encoding="utf-8")
    calls, counts = read_signals([file], "swing", "rules-sector-v1.0", date(2020, 1, 1), date.max)
    assert calls == []
    assert counts == {"excluded_quarterly_evidence_only": 1}


def test_filing_answer_works_without_a_market_quote(monkeypatch):
    def no_market_scoring(*args):
        raise AssertionError("Issuer answers must not request market scoring")

    monkeypatch.setattr(stock_chat, "universe", no_market_scoring)
    request = stock_chat.ChatRequest(
        conversation_id=uuid4(), symbol="TECHM", dataset_version="issuer-research",
        question="Compare earnings with expectations for 2026-09-30",
    )
    receipt = stock_chat.explain(request, "issuer-research", "2020-01-01")
    assert receipt["data_status"] == "issuer_evidence"
    assert "11.79% below" in receipt["answer"][2]
    assert receipt["score"]["score"] is None
