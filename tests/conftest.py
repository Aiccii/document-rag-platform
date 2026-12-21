import json

import httpx
import pytest

from app.config import Settings

BASE_ENV = {
    "LLM_PROVIDER": "ollama",
    "LLM_BASE_URL": "http://llm.test/v1",
    "LLM_API_KEY": "k",
    "PLANNER_MODEL": "m-plan",
    "ANSWER_MODEL": "m-ans",
    "VERIFIER_MODEL": "m-ver",
    "EMBED_PROVIDER": "ollama",
    "EMBED_BASE_URL": "http://embed.test/v1",
    "EMBED_API_KEY": "k",
    "EMBED_MODEL": "embed-m",
}


@pytest.fixture
def make_settings(monkeypatch):
    def _make(**overrides: str) -> Settings:
        env = {**BASE_ENV, **overrides}
        for k in list(BASE_ENV) + ["AZURE_ENDPOINT", "AZURE_API_VERSION"]:
            monkeypatch.delenv(k, raising=False)
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        return Settings(_env_file=None)  # type: ignore[call-arg]

    return _make


def mock_backend(models: list[str], fail: bool = False) -> httpx.Client:
    """An httpx client whose transport emulates an OpenAI-compatible server."""

    def handler(request: httpx.Request) -> httpx.Response:
        if fail:
            raise httpx.ConnectError("connection refused")
        path = request.url.path
        if path.endswith("/models"):
            data = [{"id": m, "object": "model", "created": 0, "owned_by": "x"} for m in models]
            return httpx.Response(200, json={"object": "list", "data": data})
        if path.endswith("/embeddings"):
            body = json.loads(request.content)
            n = len(body["input"])
            data = [{"object": "embedding", "index": i, "embedding": [0.1, 0.2]} for i in range(n)]
            return httpx.Response(
                200,
                json={"object": "list", "data": data, "model": body["model"],
                      "usage": {"prompt_tokens": 1, "total_tokens": 1}},
            )
        if path.endswith("/chat/completions"):
            return httpx.Response(
                200,
                json={
                    "id": "c", "object": "chat.completion", "created": 0, "model": "m",
                    "choices": [{"index": 0, "finish_reason": "stop",
                                 "message": {"role": "assistant", "content": "pong"}}],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4},
                },
            )
        return httpx.Response(404, json={"error": "not found"})

    return httpx.Client(transport=httpx.MockTransport(handler))
