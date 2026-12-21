import httpx
import pytest

from app.llm.client import LLMBackendError, LLMClient, RateLimiter
from app.schemas import ChatMessage

CHAT_OK = {
    "id": "c", "object": "chat.completion", "created": 0, "model": "m",
    "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "{}"}}],
    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
}


def embed_ok(texts: list[str]) -> dict:
    return {
        "object": "list", "model": "e", "usage": {"prompt_tokens": 1, "total_tokens": 1},
        "data": [{"object": "embedding", "index": i, "embedding": [float(len(t)), 1.0]} for i, t in enumerate(texts)],
    }


class FakeTime:
    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.now += s


def test_limiter_spaces_calls_evenly() -> None:
    t = FakeTime()
    limiter = RateLimiter(10, clock=t.clock, sleep=t.sleep)  # one call per 6 s
    for _ in range(4):
        limiter.wait()
    assert t.sleeps == [6.0, 6.0, 6.0]  # the first call goes straight through


def test_limiter_zero_means_unlimited() -> None:
    t = FakeTime()
    limiter = RateLimiter(0, clock=t.clock, sleep=t.sleep)
    for _ in range(5):
        limiter.wait()
    assert t.sleeps == []


def make_client(make_settings, handler, **env) -> tuple[LLMClient, FakeTime]:
    t = FakeTime()
    client = LLMClient(make_settings(**env), http_client=httpx.Client(transport=httpx.MockTransport(handler)), sleep=t.sleep)
    return client, t


def test_429_is_retried_after_the_server_delay(make_settings) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after": "12"}, json={"error": {"message": "quota"}})
        return httpx.Response(200, json=CHAT_OK)

    client, t = make_client(make_settings, handler)
    res = client.chat([ChatMessage(role="user", content="q")], model="m", agent="answerer")
    assert res.text == "{}" and len(calls) == 2 and t.sleeps == [12.0]


def test_429_gives_up_after_the_retry_budget(make_settings) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429, headers={"retry-after": "1"}, json={"error": {"message": "quota"}})

    client, _ = make_client(make_settings, handler, LLM_MAX_RETRIES="2")
    with pytest.raises(LLMBackendError):
        client.chat([ChatMessage(role="user", content="q")], model="m", agent="answerer")
    assert len(calls) == 3  # one try plus two retries, and the SDK adds none of its own


def test_other_client_errors_are_not_retried(make_settings) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(400, json={"error": {"message": "bad"}})

    client, t = make_client(make_settings, handler)
    with pytest.raises(LLMBackendError):
        client.chat([ChatMessage(role="user", content="q")], model="m", agent="answerer")
    assert len(calls) == 1 and t.sleeps == []


def test_chat_calls_respect_max_rpm(make_settings) -> None:
    client, t = make_client(make_settings, lambda r: httpx.Response(200, json=CHAT_OK), LLM_MAX_RPM="6")
    for _ in range(3):
        client.chat([ChatMessage(role="user", content="q")], model="m", agent="planner")
    # Calls start at +0 s, +10 s, +20 s. The fake sleep does not advance the real clock the limiter reads,
    # so the waits are measured from the first call: 10 s, then 20 s.
    assert t.sleeps == pytest.approx([10.0, 20.0], abs=0.1)


def test_embeddings_are_cached_and_deduplicated(make_settings) -> None:
    import json

    sent: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        texts = json.loads(request.content)["input"]
        sent.append(texts)
        return httpx.Response(200, json=embed_ok(texts))

    client, _ = make_client(make_settings, handler)
    first = client.embed(["aa", "bbb", "aa"])
    again = client.embed(["bbb", "c"])
    assert first == [[2.0, 1.0], [3.0, 1.0], [2.0, 1.0]]
    assert again == [[3.0, 1.0], [1.0, 1.0]]
    assert sent == [["aa", "bbb"], ["c"]]  # duplicates sent once, cached texts never again


def test_embed_cache_can_be_switched_off(make_settings) -> None:
    import json

    sent: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        texts = json.loads(request.content)["input"]
        sent.append(texts)
        return httpx.Response(200, json=embed_ok(texts))

    client, _ = make_client(make_settings, handler, EMBED_CACHE_SIZE="0")
    client.embed(["aa"])
    client.embed(["aa"])
    assert len(sent) == 2


def test_embed_handles_missing_index_in_reply(make_settings) -> None:
    body = {
        "object": "list", "model": "e", "usage": None,
        "data": [{"object": "embedding", "embedding": [1.0]},
                 {"object": "embedding", "index": 1, "embedding": [2.0]}],
    }
    client, _ = make_client(make_settings, lambda r: httpx.Response(200, json=body))
    assert client.embed(["a", "b"]) == [[1.0], [2.0]]
