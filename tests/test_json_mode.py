import json

import httpx
import pytest

from app.agents.base import run_json_agent
from app.llm.client import LLMClient
from app.schemas import AnswerOutput, ChatMessage, PlannerOutput

REPLY = {
    "id": "c", "object": "chat.completion", "created": 0, "model": "m",
    "choices": [{"index": 0, "finish_reason": "stop",
                 "message": {"role": "assistant", "content": '{"language": "en", "sub_queries": ["q"]}'}}],
    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
}


def client_capturing(settings, bodies: list[dict]) -> LLMClient:
    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=REPLY)

    return LLMClient(settings, http_client=httpx.Client(transport=httpx.MockTransport(handler)))


@pytest.mark.parametrize(
    "mode,expected_type",
    [("json_object", "json_object"), ("json_schema", "json_schema"), ("off", None)],
)
def test_response_format_per_mode(make_settings, mode, expected_type):
    bodies: list[dict] = []
    client = client_capturing(make_settings(LLM_JSON_MODE=mode), bodies)
    run_json_agent(client.chat, agent="planner", model="m", schema=PlannerOutput,
                   messages=[ChatMessage(role="user", content="q")])
    fmt = bodies[0].get("response_format")
    assert (fmt or {}).get("type") == expected_type


def test_json_schema_mode_sends_the_agent_schema(make_settings):
    bodies: list[dict] = []
    client = client_capturing(make_settings(LLM_JSON_MODE="json_schema"), bodies)
    run_json_agent(client.chat, agent="planner", model="m", schema=PlannerOutput,
                   messages=[ChatMessage(role="user", content="q")])
    js = bodies[0]["response_format"]["json_schema"]
    assert js["name"] == "PlannerOutput" and js["strict"] is True
    assert js["schema"] == PlannerOutput.model_json_schema()


def test_no_response_format_without_json_mode(make_settings):
    bodies: list[dict] = []
    client = client_capturing(make_settings(LLM_JSON_MODE="json_schema"), bodies)
    client.chat([ChatMessage(role="user", content="hi")], model="m", agent="t")
    assert "response_format" not in bodies[0]


def test_unknown_json_mode_rejected(make_settings):
    with pytest.raises(Exception):
        make_settings(LLM_JSON_MODE="bogus")
    assert AnswerOutput  # schemas stay importable


def test_reasoning_effort_is_sent_only_when_configured(make_settings):
    bodies: list[dict] = []
    off = client_capturing(make_settings(), bodies)
    off.chat([ChatMessage(role="user", content="hi")], model="m", agent="t")
    assert "reasoning_effort" not in bodies[0]

    on = client_capturing(make_settings(LLM_REASONING_EFFORT="none"), bodies)
    on.chat([ChatMessage(role="user", content="hi")], model="m", agent="t")
    assert bodies[1]["reasoning_effort"] == "none"
