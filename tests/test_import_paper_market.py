import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alpha.signal_probabilities import BLEND_MODEL, BLEND_POLICY, POLICY
from scripts import daily_signal_report as daily
from scripts.import_paper_market import SNAPSHOTS, import_snapshot, read_paper_snapshot, snapshot_path
from scripts.prospective_probability import KIND


@pytest.fixture
def inputs(tmp_path):
    issue = date(2026, 1, 5)
    paper = tmp_path / "prospective-probabilities"
    paper.mkdir()
    receipt = paper / "2026-01-05.json"
    receipt.write_text(json.dumps({
        "kind": KIND, "policy": POLICY, "blend_policy": BLEND_POLICY,
        "generated_at": "2026-01-05T17:00:00+05:30", "price_data_through": "2026-01-02",
        "horizons": {"swing": {"holding_sessions": 20, "hold_band_pct": 2, "items": {
            "TCS": {"experimental_view": "bullish", "probabilities": {
                BLEND_MODEL: {"buy": .75, "sell": .15, "hold": .1},
            }},
        }}},
    }), encoding="utf-8")
    days = [issue + timedelta(days=offset) for offset in range(24)]
    calendar = tmp_path / "nifty500tri.csv"
    export = tmp_path / "vendor.csv"
    calendar.write_text(
        "symbol,date,adjusted_close\n" + "".join(f"NIFTY500TRI,{day},100\n" for day in days[:22]),
        encoding="utf-8",
    )
    export.write_text(
        "symbol,date,adjusted_close\n"
        + "".join(f"{symbol},{day},{100 + index}\n" for symbol in ("TCS", "INFY") for index, day in enumerate(days)),
        encoding="utf-8",
    )
    return issue, receipt, calendar, export


def test_paper_import_feeds_audit_without_supplying_live_receipts(tmp_path, inputs):
    issue, receipt, calendar, export = inputs
    manifest = import_snapshot(
        export, calendar, [receipt], tmp_path, as_of=issue + timedelta(days=25), source="sample", revision="v1"
    )
    assert manifest["closes"] == 22
    assert manifest["symbols_with_latest_close"] == 1
    _, prices = read_paper_snapshot(tmp_path)
    assert set(prices) == {"TCS", "NIFTY500TRI"}
    assert max(prices["TCS"]) == issue + timedelta(days=21)
    pending = daily.daily_report(tmp_path, issue + timedelta(days=20), daily.DEFAULT_BENCHMARK, 20)
    assert pending["paper_forecasts"]["status"] == "awaiting_outcomes"
    result = daily.daily_report(tmp_path, issue + timedelta(days=21), daily.DEFAULT_BENCHMARK, 20)
    assert result["required"] == ["adjusted-closes.csv", "receipts/*.json"]
    assert result["paper_forecasts"]["status"] == "evaluated"
    assert result["paper_forecasts"]["batches"][str(issue)]["swing"]["accuracy"]["overall"]["correct"] == 1


def test_paper_import_keeps_latest_snapshot_and_detects_tampering(tmp_path, inputs):
    issue, receipt, calendar, export = inputs
    args = (export, calendar, [receipt], tmp_path)
    as_of = issue + timedelta(days=21)
    manifest = import_snapshot(*args, as_of=as_of, source="sample", revision="v1")
    assert import_snapshot(*args, as_of=as_of, source="sample", revision="v1") == manifest
    with pytest.raises(ValueError, match="ends before"):
        import_snapshot(*args, as_of=issue, source="sample", revision="old")
    path = snapshot_path(tmp_path / SNAPSHOTS, manifest["prices_sha256"])
    with path.open("a", encoding="utf-8") as file:
        file.write("TCS,2026-12-31,123\n")
    result = daily.daily_report(tmp_path, as_of, daily.DEFAULT_BENCHMARK, 20)
    assert result["paper_market_data"]["status"] == "invalid_snapshot"
    assert result["paper_forecasts"]["status"] == "waiting_for_adjusted_stock_prices"
