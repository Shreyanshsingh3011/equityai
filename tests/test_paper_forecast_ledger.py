import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alpha.signal_probabilities import BLEND_MODEL, BLEND_POLICY, POLICY
from scripts import prospective_probability as paper
from scripts.paper_forecast_ledger import file_digest, verify_registration, verify_trace


def test_capture_seals_original_evidence_and_registers_no_call(tmp_path, monkeypatch):
    issued = datetime.fromisoformat("2026-01-05T17:00:00+05:30")
    histories = {"TCS": {
        issued.date() - timedelta(days=delta): {"close": 100.0} for delta in range(1, 302)
    }}
    export = tmp_path / "prices.csv"
    export.write_text("symbol,date,adjusted_close\n", encoding="utf-8")
    monkeypatch.setattr(paper, "load_prices", lambda *_: histories)
    monkeypatch.setattr(paper, "stock_inputs", lambda *_: {"stock_return_252": .07})
    monkeypatch.setattr(paper, "market_inputs", lambda *_: {"market_return_20": .02})
    monkeypatch.setattr(paper, "price_snapshot", lambda *_: {"test_price_factor": 2.0})
    monkeypatch.setattr(paper, "resolve_period", lambda *_: ([], [], {}, {}, set()))

    def forecasts(*_, future, observe_future):
        for row in future:
            observe_future(row, {BLEND_MODEL: np.array([.55, .30, .15])})
        return {"monthly_blend_weights": {}}

    monkeypatch.setattr(paper, "walk_forward_probabilities", forecasts)
    directory, ledger = tmp_path / "batches", tmp_path / "paper-ledger"
    captured = paper.capture(export, "sample", directory, now=lambda: issued, ledger_directory=ledger)
    path = directory / "2026-01-05.json"
    batch = json.loads(path.read_text(encoding="utf-8"))
    assert captured["status"] == "captured"
    assert verify_registration(path, ledger)
    assert batch["price_data_through"] == "2026-01-04"
    assert batch["input_evidence"]["TCS"]["test_price_factor"] == 2.0
    assert batch["horizons"]["swing"]["items"]["TCS"]["decision"] == "no_call"
    verify_trace(batch)
    batch["input_evidence"]["TCS"]["test_price_factor"] = 9.0
    with pytest.raises(ValueError, match="checksum"):
        verify_trace(batch)


def test_register_keeps_legacy_bytes_and_detects_changed_original(tmp_path):
    original = tmp_path / "2026-01-05.json"
    original.write_text(json.dumps({
        "kind": paper.KIND, "policy": POLICY, "blend_policy": BLEND_POLICY,
        "generated_at": "2026-01-05T16:00:00+05:30", "price_data_through": "2026-01-02", "prices_sha256": "fixture",
        "horizons": {"swing": {"items": {
            "TCS": {"experimental_view": "bearish", "probabilities": {
                BLEND_MODEL: {"buy": .05, "sell": .90, "hold": .05},
            }},
        }}},
    }), encoding="utf-8")
    original_digest = file_digest(original)
    ledger = tmp_path / "paper-ledger"
    registered_at = datetime.fromisoformat("2026-01-05T18:00:00+05:30")
    first = paper.register_batch(original, ledger, now=lambda: registered_at)
    assert first["original_sha256"] == original_digest == file_digest(original)
    assert first["input_evidence_recorded_at_issue"] is False
    assert first["horizons"]["swing"]["sell"] == 1
    assert paper.register_batch(original, ledger, now=lambda: registered_at)["status"] == "already_registered"
    with original.open("a", encoding="utf-8") as file:
        file.write("\n")
    with pytest.raises(ValueError, match="registered original"):
        verify_registration(original, ledger)
