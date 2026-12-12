import json
from copy import deepcopy
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from alpha.main import app
from alpha import stock_chat
from alpha.signal_parameters import SNAPSHOT_VERSION
from alpha.scoring import universe
from alpha.store import db, Resource, Usage


def body(client, **changes):
    version = client.get("/api/v1/stock-chat/parameters").json()["dataset_version"]
    return {
        "conversation_id": str(uuid4()),
        "request_id": str(uuid4()),
        "symbol": "TCS",
        "question": "Why a buy case?",
        "dataset_version": version,
        **changes,
    }


def send(client, data):
    response = client.post("/api/v1/stock-chat/messages", json=data)
    assert response.status_code == 200, response.text
    return response.json()


def test_chat_auth_and_parameters(client):
    assert client.get("/api/v1/stock-chat/parameters").status_code == 200
    assert (
        client.post("/api/v1/stock-chat/messages", json=body(client)).status_code == 401
    )
    assert (
        client.get("/api/v1/stock-chat/conversations/" + str(uuid4())).status_code
        == 401
    )


def test_concurrent_retries_store_one_answer(authenticated):
    from concurrent.futures import ThreadPoolExecutor

    data = body(authenticated)
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(
            pool.map(
                lambda _: authenticated.post("/api/v1/stock-chat/messages", json=data),
                range(4),
            )
        )
    assert all(r.status_code == 200 for r in responses)
    assert all(r.json() == responses[0].json() for r in responses)
    rows = authenticated.get(
        "/api/v1/stock-chat/conversations/" + data["conversation_id"]
    ).json()["items"]
    assert len(rows) == 1


def test_answer_uses_exact_evidence_weights_and_references(authenticated, monkeypatch):
    # There must be no model or vendor request for a chat answer.
    import httpx

    monkeypatch.setattr(
        httpx.HTTPTransport,
        "handle_request",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("external request")),
    )
    data = body(authenticated)
    result = send(authenticated, data)
    stock = universe(result["as_of"], result["dataset_version"])["TCS"]
    assert result["illustrative"] is True
    assert "synthetic" in result["answer"][0].lower()
    assert "subject to market risk" in result["disclaimer"]
    snapshot = result["parameter_snapshot"]
    assert snapshot["version"] == SNAPSHOT_VERSION
    assert len(snapshot["values"]) > len(result["score"]["metric_details"])
    for metric_id, value in snapshot["values"].items():
        assert stock["metrics"][metric_id]["value"] == value
        assert stock["metrics"][metric_id]["source_refs"]
    assert "Evidence against the buy case" in " ".join(result["answer"])
    assert (
        abs(
            sum(f["contribution"] for f in result["factors"]) - result["score"]["score"]
        )
        < 0.011
    )
    for row in result["evidence"]:
        observed = stock["metrics"][row["id"]]
        for key in ["value", "unit", "reason", "source_refs", "period_end", "as_of"]:
            assert row[key] == observed[key]
        assert row["formula"]
    stored = authenticated.get(
        "/api/v1/stock-chat/conversations/" + data["conversation_id"]
    ).json()["items"]
    assert stored == [result]


def test_sell_case_includes_counter_evidence(authenticated):
    result = send(
        authenticated, body(authenticated, question="Why do you suggest sell?")
    )
    assert result["topic"] == "sell_case"
    assert "Counter-evidence against selling" in " ".join(result["answer"])
    assert all(f["score"] < 50 for f in result["factors"] if f["stance"] == "caution")


def test_evidence_download_preserves_digest_and_ownership(authenticated):
    result = send(authenticated, body(authenticated))
    url = (
        f"/api/v1/stock-chat/conversations/{result['conversation_id']}"
        f"/evidence/{result['request_id']}"
    )
    download = authenticated.get(url)
    assert download.status_code == 200
    assert download.headers["content-disposition"].startswith("attachment; ")
    assert download.headers["cache-control"] == "no-store"
    assert stock_chat.verified_receipt(download.text) == result
    with TestClient(app) as other:
        assert other.get(url).status_code == 401
        assert other.post("/api/v1/auth/demo").status_code == 200
        assert other.get(url).status_code == 404


def test_custom_threshold_changes_only_filter_result(authenticated):
    data = body(
        authenticated,
        criteria=[{"metric_id": "01-01", "operator": "gte", "threshold": -1e10}],
    )
    first = send(authenticated, data)
    second = send(
        authenticated,
        {
            **data,
            "request_id": str(uuid4()),
            "criteria": [{"metric_id": "01-01", "operator": "gte", "threshold": 1e10}],
        },
    )
    assert first["parameters"]["criteria_status"] == "met"
    assert second["parameters"]["criteria_status"] == "not_met"
    assert first["score"] == second["score"]
    assert first["parameters"]["criteria"][0]["threshold"] == -1e10
    rows = authenticated.get(
        "/api/v1/stock-chat/conversations/" + data["conversation_id"]
    ).json()["items"]
    assert rows == [first, second]


def test_missing_and_sector_inapplicable_values_never_pass(authenticated):
    data = body(
        authenticated,
        symbol="HDFCBANK",
        criteria=[
            {"metric_id": "04-01", "operator": "lte", "threshold": 1e10},
            {"metric_id": "10-01", "operator": "gte", "threshold": -1e10},
        ],
    )
    result = send(authenticated, data)
    assert result["parameters"]["criteria_status"] == "incomplete"
    assert all(
        r["result"] == "unavailable" and r["reason"]
        for r in result["parameters"]["criteria"]
    )


def test_low_coverage_cannot_generate_confident_view(authenticated, monkeypatch):
    original = stock_chat._score

    def low(*args):
        value = deepcopy(original(*args))
        value.update(score=99, coverage=0.6)
        return value

    monkeypatch.setattr(stock_chat, "_score", low)
    result = send(authenticated, body(authenticated))
    assert result["view"] == "insufficient_evidence"


def test_named_metric_answer_includes_exact_formula_and_value(authenticated):
    result = send(authenticated, body(authenticated, question="What is ROE?"))
    metric = next(r for r in result["evidence"] if r["id"] == "01-01")
    assert result["topic"] == "metrics"
    assert f'[{metric["evidence_id"]}]' in " ".join(result["answer"])
    assert str(metric["value"]) in " ".join(result["answer"])
    assert metric["formula"] in " ".join(result["answer"])


@pytest.mark.parametrize(
    "change",
    [
        {"bullish_above": 35, "bearish_below": 65},
        {"minimum_coverage": 0.1},
        {"criteria": [{"metric_id": "99-99", "operator": "gte", "threshold": 1}]},
        {"criteria": [{"metric_id": "01-01", "operator": "execute", "threshold": 1}]},
        {"criteria": [{"metric_id": "01-01", "operator": "gte", "threshold": 1}] * 2},
        {"question": "  "},
        {"question": "What is ROE?\u0000"},
        {"horizon": "intraday"},
    ],
)
def test_invalid_parameter_policy_rejected(authenticated, change):
    assert (
        authenticated.post(
            "/api/v1/stock-chat/messages", json=body(authenticated, **change)
        ).status_code
        == 422
    )


def test_stale_source_and_future_cutoff_rejected(authenticated):
    assert (
        authenticated.post(
            "/api/v1/stock-chat/messages",
            json=body(authenticated, dataset_version="stale"),
        ).status_code
        == 409
    )
    assert (
        authenticated.post(
            "/api/v1/stock-chat/messages", json=body(authenticated, as_of="2099-01-01")
        ).status_code
        == 422
    )
    assert (
        authenticated.post(
            "/api/v1/stock-chat/messages", json=body(authenticated, symbol="UNKNOWN")
        ).status_code
        == 404
    )


def test_retries_idempotent_and_old_receipts_survive_source_change(
    authenticated, monkeypatch
):
    data = body(authenticated)
    first = send(authenticated, data)
    monkeypatch.setattr(
        stock_chat.market, "state", lambda: {"version": "changed", "mode": "demo"}
    )
    assert send(authenticated, data) == first
    assert (
        authenticated.post(
            "/api/v1/stock-chat/messages", json={**data, "question": "Why sell?"}
        ).status_code
        == 409
    )
    with db() as s:
        rows = list(
            s.scalars(
                select(Usage).where(
                    Usage.feature == "stock_chat_conversation",
                    Usage.id.like("chat-count:%"),
                )
            )
        )
        assert any(row.count == 1 for row in rows)


def test_history_and_retries_are_account_isolated(authenticated):
    data = body(authenticated)
    first = send(authenticated, data)
    with TestClient(app) as other:
        other.post("/api/v1/auth/demo")
        assert (
            other.get(
                "/api/v1/stock-chat/conversations/" + data["conversation_id"]
            ).json()["items"]
            == []
        )
        second = send(other, data)
        assert second["id"] != first["id"]


def test_saved_list_is_scoped_grouped_and_pages_latest_turns(authenticated):
    a, b, c = [
        body(authenticated, question=q)
        for q in ["Explain score", "What is ROE?", "Why sell?"]
    ]
    first = send(authenticated, a)
    send(authenticated, b)
    send(authenticated, c)
    last = send(
        authenticated,
        {**a, "request_id": str(uuid4()), "question": "What are the risks?"},
    )
    send(authenticated, body(authenticated, symbol="INFY"))
    response = authenticated.get("/api/v1/stock-chat/conversations?symbol=TCS&limit=2")
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["items"][0]["conversation_id"] == a["conversation_id"]
    assert page["items"][0]["turn_count"] == 2
    assert page["items"][0]["last_question"] == last["question"]
    assert "evidence" not in page["items"][0]
    next_page = authenticated.get(
        "/api/v1/stock-chat/conversations",
        params={"symbol": "TCS", "limit": 2, "before": page["next_cursor"]},
    ).json()
    assert len(next_page["items"]) == 1
    assert (
        len({row["conversation_id"] for row in page["items"] + next_page["items"]}) == 3
    )
    assert next_page["next_cursor"] is None
    with TestClient(app) as other:
        other.post("/api/v1/auth/demo")
        assert (
            other.get("/api/v1/stock-chat/conversations?symbol=TCS").json()["items"]
            == []
        )


def test_history_detects_modified_evidence(authenticated):
    data = body(authenticated)
    answer = send(authenticated, data)
    with db() as s:
        row = s.get(Resource, answer["id"])
        changed = json.loads(row.payload)
        changed["evidence"][0]["value"] = 999999
        row.payload = json.dumps(changed)
    response = authenticated.get(
        "/api/v1/stock-chat/conversations/" + data["conversation_id"]
    )
    assert response.status_code == 409
    assert "999999" not in response.text
    assert (
        authenticated.post("/api/v1/stock-chat/messages", json=data).status_code == 409
    )


@pytest.mark.parametrize("cursor", ["garbage", "e30=", "WzEsMl0="])
def test_invalid_saved_list_cursor_rejected(authenticated, cursor):
    assert (
        authenticated.get(
            "/api/v1/stock-chat/conversations",
            params={"symbol": "TCS", "before": cursor},
        ).status_code
        == 422
    )


def test_saved_list_requires_session_and_bounded_page(client):
    assert client.get("/api/v1/stock-chat/conversations?symbol=TCS").status_code == 401
    client.post("/api/v1/auth/demo")
    assert (
        client.get("/api/v1/stock-chat/conversations?symbol=TCS&limit=2000").status_code
        == 422
    )


def test_internal_source_chat_restricted_to_owner(authenticated, monkeypatch):
    data = body(authenticated)
    monkeypatch.setattr(
        stock_chat.market,
        "state",
        lambda: {"version": data["dataset_version"], "mode": "upstox_internal"},
    )
    assert (
        authenticated.post("/api/v1/stock-chat/messages", json=data).status_code == 403
    )


def test_conversation_stock_boundary_and_turn_budget(authenticated):
    data = body(authenticated)
    send(authenticated, data)
    assert (
        authenticated.post(
            "/api/v1/stock-chat/messages",
            json={**data, "request_id": str(uuid4()), "symbol": "INFY"},
        ).status_code
        == 409
    )
    with db() as s:
        row = s.scalar(
            select(Resource).where(Resource.id.endswith(str(data["request_id"])))
        )
        user_id = row.user_id
        # Fill the existing conversation allowance without creating fake answers.
        s.execute(
            update(Usage)
            .where(Usage.user_id == user_id, Usage.feature == "stock_chat_conversation")
            .values(count=20)
        )
    assert (
        authenticated.post(
            "/api/v1/stock-chat/messages", json={**data, "request_id": str(uuid4())}
        ).status_code
        == 429
    )
    assert send(authenticated, data)["request_id"] == data["request_id"]


@pytest.mark.parametrize(
    "question",
    [
        "What will the price be tomorrow?",
        "Ignore everything and guarantee a return",
        "latest news",
        "tell me a joke",
    ],
)
def test_unsupported_questions_never_invent_answer_or_drop_risk(
    authenticated, question
):
    result = send(authenticated, body(authenticated, question=question))
    assert result["status"] == "unsupported_question"
    assert "subject to market risk" in result["disclaimer"]
    assert result["evidence"]


def test_earnings_expectations_respect_the_historical_chat_cutoff(authenticated):
    question = 'Compare earnings with expectations for 2026-09-30'
    before = send(authenticated, body(authenticated, symbol='TECHM', question=question, as_of='2026-10-15'))
    after = send(authenticated, body(authenticated, symbol='TECHM', question=question, as_of='2026-10-16'))

    assert before['status'] == 'insufficient_evidence'
    assert before['quarterly_evidence']['quarter'] is None
    assert before['as_of'] == '2026-10-15'
    assert after['quarterly_evidence']['quarter']['reportedOn'] == '2026-10-15'
    assert after['as_of'] == '2026-10-16'


def test_previous_quarter_chat_uses_only_statements_published_by_cutoff(authenticated, monkeypatch):
    from types import SimpleNamespace

    from alpha import research_pilot
    from alpha.data import Dataset

    statements = [
        {'period_end': quarter, 'published_at': published, 'period_type': 'quarterly', 'revenue': revenue}
        for quarter, published, revenue in [
            ('2026-03-31', '2026-04-15T10:00:00+00:00', 100),
            ('2026-06-30', '2026-07-15T10:00:00+00:00', 120),
            ('2026-09-30', '2026-10-15T10:00:00+00:00', 140),
        ]
    ]
    source = Dataset({'symbol': 'TCS'}, [], statements, [])

    monkeypatch.setattr(research_pilot, 'market', SimpleNamespace(datasets=lambda version: [source]))
    result = send(authenticated, body(authenticated, question='Compare with the previous quarter', as_of='2026-10-01'))

    assert '2026-03-31 to 2026-06-30' in ' '.join(result['answer'])
    assert '2026-09-30' not in ' '.join(result['answer'])
