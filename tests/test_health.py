import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import router
from app.llm.client import LLMClient, get_client
from app.schemas import ChatMessage
from tests.conftest import mock_backend

ALL_MODELS = ["m-plan", "m-ans", "m-ver", "embed-m"]


def make_app(client: LLMClient) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_client] = lambda: client
    return TestClient(app)


@pytest.mark.parametrize(
    "overrides",
    [
        {},  # ollama
        {"LLM_PROVIDER": "openai", "EMBED_PROVIDER": "openai"},
        {"LLM_PROVIDER": "azure", "AZURE_ENDPOINT": "https://az.test", "AZURE_API_VERSION": "2024-06-01"},
    ],
    ids=["ollama", "openai", "azure"],
)
def test_health_ok_for_each_provider(make_settings, overrides):
    client = LLMClient(make_settings(**overrides), http_client=mock_backend(ALL_MODELS))
    body = make_app(client).get("/health").json()
    assert body["status"] == "ok"
    assert [b["role"] for b in body["backends"]] == ["chat", "embedding"]
    assert all(b["reachable"] for b in body["backends"])


def test_health_degraded_when_backend_down(make_settings):
    client = LLMClient(make_settings(), http_client=mock_backend(ALL_MODELS, fail=True))
    body = make_app(client).get("/health").json()
    assert body["status"] == "degraded"
    assert not any(b["reachable"] for b in body["backends"])
    assert all(b["error"] for b in body["backends"])


def test_health_reports_missing_model(make_settings):
    client = LLMClient(make_settings(), http_client=mock_backend(["m-plan", "embed-m"]))
    chat_status = make_app(client).get("/health").json()["backends"][0]
    assert not chat_status["reachable"]
    assert "m-ans" in chat_status["error"]


def test_chat_and_embed_roundtrip(make_settings, caplog):
    client = LLMClient(make_settings(), http_client=mock_backend(ALL_MODELS))
    with caplog.at_level("INFO", logger="app.llm"):
        res = client.chat([ChatMessage(role="user", content="hi")], model="m-ans", agent="test")
        vecs = client.embed(["a", "b"])
    assert res.text == "pong" and res.prompt_tokens == 3
    assert len(vecs) == 2
    assert "agent=test model=m-ans prompt_tokens=3" in caplog.text


def test_health_accepts_models_prefix_from_gemini(make_settings) -> None:
    import httpx

    from app.llm.client import LLMClient

    s = make_settings(PLANNER_MODEL="gemini-x", ANSWER_MODEL="gemini-x", VERIFIER_MODEL="gemini-x")
    body = {"object": "list", "data": [{"id": "models/gemini-x", "object": "model", "created": 0, "owned_by": "g"}]}
    client = LLMClient(s, http_client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body))))
    assert client.check_chat().reachable is True
