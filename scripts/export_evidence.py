"""Export reproducible registry, contracts, examples and a test-linked metric coverage CSV."""

from __future__ import annotations
import csv, json, sys
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/api"))
from alpha.main import app
from alpha.metrics import REGISTRY
from alpha.scoring import universe
from alpha.research import provider
from alpha.data import adapter

out = ROOT / "evidence"
out.mkdir(exist_ok=True)
contracts = ROOT / "packages/contracts"
contracts.mkdir(parents=True, exist_ok=True)
schema = app.openapi()
(contracts / "openapi.json").write_text(json.dumps(schema, indent=2), encoding="utf-8")


def ts_type(s):
    if "$ref" in s:
        return s["$ref"].split("/")[-1]
    if "anyOf" in s:
        return " | ".join(ts_type(v) for v in s["anyOf"])
    if "enum" in s:
        return " | ".join(json.dumps(v) for v in s["enum"])
    if "const" in s:
        return json.dumps(s["const"])
    t = s.get("type")
    if t == "array":
        return f'Array<{ts_type(s.get("items",{}))}>'
    if t == "object":
        return (
            "Record<string, "
            + ts_type(
                s.get("additionalProperties", {})
                if isinstance(s.get("additionalProperties"), dict)
                else {}
            )
            + ">"
        )
    return {
        "string": "string",
        "integer": "number",
        "number": "number",
        "boolean": "boolean",
        "null": "null",
    }.get(t, "unknown")


lines = [
    "// Generated from FastAPI OpenAPI by scripts/export_evidence.py. Do not edit."
]
for name, s in schema.get("components", {}).get("schemas", {}).items():
    if "properties" in s:
        lines.append(f"export interface {name} " + "{")
        for k, v in s["properties"].items():
            lines.append(
                f"  {json.dumps(k)}"
                + ("" if k in s.get("required", []) else "?")
                + ": "
                + ts_type(v)
                + ";"
            )
        lines.append("}")
    else:
        lines.append(f"export type {name} = " + ts_type(s) + ";")
(contracts / "index.ts").write_text("\n".join(lines) + "\n", encoding="utf-8")
(ROOT / "packages/metric-registry/registry.json").write_text(
    json.dumps([m.spec() for m in REGISTRY.values()], indent=2), encoding="utf-8"
)

tests = {}
xml = out / "backend-tests.xml"
if xml.exists():
    for case in ET.parse(xml).iter("testcase"):
        tests[case.attrib["name"]] = (
            "fail"
            if any(case.find(t) is not None for t in ("failure", "error"))
            else "pass"
        )


def status(prefix, id):
    matches = [v for n, v in tests.items() if n.startswith(prefix + "[" + id)]
    return "fail" if "fail" in matches else "pass" if matches else "not_run"


stock = universe()["TCS"]
with (out / "metric-coverage.csv").open("w", newline="", encoding="utf-8") as f:
    fields = [
        "id",
        "name",
        "category",
        "implementation",
        "fixture_value",
        "validity",
        "missing_reason",
        "contract_test",
        "missing_input_test",
        "analytic_reference_test",
        "formula",
        "code_reference",
    ]
    w = csv.DictWriter(f, fieldnames=fields)
    w.writeheader()
    for id, m in REGISTRY.items():
        result = stock["metrics"][id]
        w.writerow(
            dict(
                id=id,
                name=m.name,
                category=m.category,
                implementation="implemented" if m.calculate else "source_blocked",
                fixture_value=result["value"],
                validity=result["validity_status"],
                missing_reason=result["reason"],
                contract_test=status("test_every_definition_and_fixture_contract", id),
                missing_input_test=status(
                    "test_every_metric_missing_inputs_returns_explicit_null", id
                ),
                analytic_reference_test=status(
                    "test_analytic_stationary_reference", id
                ),
                formula=m.formula,
                code_reference=m.spec()["calculation_code"],
            )
        )
(out / "example-research.json").write_text(
    json.dumps(
        provider.report(
            ["TCS", "INFY"], "Compare fundamentals and risks.", "2026-11-10"
        ),
        indent=2,
    ),
    encoding="utf-8",
)

fixtures = ROOT / "tests/fixtures"
fixtures.mkdir(exist_ok=True)
with (fixtures / "ohlcv-sample.csv").open("w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(
        f, fieldnames=["date", "open", "high", "low", "close", "volume", "published_at"]
    )
    w.writeheader()
    w.writerows(
        {k: b[k] for k in w.fieldnames} for b in adapter.load("TCS").bars[-300:]
    )
(fixtures / "financials-sample.json").write_text(
    json.dumps(
        {
            "data_status": "simulated",
            "unit": "INR millions except counts and per-share INR",
            "items": adapter.load("TCS").financials,
        },
        indent=2,
    ),
    encoding="utf-8",
)
(fixtures / "portfolio-sample.csv").write_text(
    "symbol,side,date,quantity,price,fees\nTCS,BUY,2025-01-02,10,3090,10\nINFY,BUY,2025-01-02,20,1610,10\n",
    encoding="utf-8",
)
print(
    "Exported OpenAPI, generated request DTOs, 270 definitions, metric test coverage and sample datasets."
)
