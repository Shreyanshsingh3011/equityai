import json
import httpx, pytest
from sqlalchemy import delete
from alpha import grounded_ai
from alpha.store import db, Resource


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "private-test-key")
    monkeypatch.setattr(
        grounded_ai,
        "configuration",
        lambda: {
            "enabled": True,
            "sharing_authorized": True,
            "billable_requests_authorized": True,
        },
    )


def transport(answer, status=200, finish="stop", inspect=None):
    def handle(request):
        if inspect:
            inspect(request)
        return httpx.Response(
            status,
            json={
                "model": grounded_ai.MODEL,
                "choices": [
                    {
                        "finish_reason": finish,
                        "message": {"content": json.dumps(answer)},
                    }
                ],
                "usage": {"prompt_tokens": 50, "completion_tokens": 40},
            },
        )

    return httpx.MockTransport(handle)


def answer(
    text="The retrieved return on equity provides a profitability observation.",
    ids=None,
):
    return {
        "status": "answered",
        "claims": [{"text": text, "evidence_ids": ids or ["TCS/01-01"]}],
        "unavailable_evidence_ids": [],
    }


def test_gateway_disabled_by_default(monkeypatch):
    monkeypatch.setattr(grounded_ai, "configuration", lambda: {"enabled": False})
    with pytest.raises(ValueError, match="disabled"):
        grounded_ai.explain(["TCS"], "Explain ROE", "2026-11-10")


def test_grounded_answer_uses_valid_citations_and_bounded_payload(configured):
    def inspect(request):
        payload = json.loads(request.content)
        assert request.headers["authorization"] == "Bearer private-test-key"
        assert payload["response_format"]["json_schema"]["strict"] is True
        assert payload["max_completion_tokens"] == 4096
        assert "password" not in request.content.decode()
        assert len(payload["messages"][1]["content"]) <= 32000

    result = grounded_ai.explain(
        ["TCS"],
        "Explain return on equity",
        "2026-11-10",
        transport(answer(), inspect=inspect),
    )
    assert result["claims"][0]["evidence_ids"] == ["TCS/01-01"]
    assert (
        next(row["value"] for row in result["evidence"] if row["id"] == "TCS/01-01")
        is not None
    )


@pytest.mark.parametrize(
    "value,match",
    [
        (answer(ids=["FAKE/00-00"]), "not retrieved"),
        (answer("The return is 999 percent."), "figures are rejected"),
        (answer("You should buy the stock."), "investment advice"),
        (
            {
                "status": "out_of_scope",
                "claims": answer()["claims"],
                "unavailable_evidence_ids": [],
            },
            "cannot contain",
        ),
        (answer() | {"unavailable_evidence_ids": ["TCS/01-01"]}, "misstated data"),
    ],
)
def test_invalid_model_claims_fail_closed(configured, value, match):
    with pytest.raises(ValueError, match=match):
        grounded_ai.explain(["TCS"], "Explain ROE", "2026-11-10", transport(value))


def test_gateway_errors_do_not_echo_secrets(configured):
    with pytest.raises(ValueError, match="credits or budget") as exc:
        grounded_ai.explain(
            ["TCS"], "Explain ROE", "2026-11-10", transport(answer(), status=402)
        )
    assert "private-test-key" not in str(exc.value)


def test_truncated_answer_rejected(configured):
    with pytest.raises(ValueError, match="complete answer"):
        grounded_ai.explain(
            ["TCS"], "Explain ROE", "2026-11-10", transport(answer(), finish="length")
        )


def test_user_cannot_invoke_external_model(authenticated):
    assert (
        authenticated.post(
            "/api/v1/reports",
            json={"symbols": ["TCS"], "question": "Explain ROE", "use_ai": True},
        ).status_code
        == 403
    )
