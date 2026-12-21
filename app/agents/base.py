"""Shared code for the agents that talk to the model.

We ask the model to reply in JSON, because code can read JSON and cannot read free text.
Models sometimes get the format wrong. So we check the reply against a Pydantic model (the
expected shape), ask once more if it is wrong, and then stop with a clear error."""

import json
import re
from typing import Callable, TypeVar

from pydantic import BaseModel, ValidationError

from app.schemas import ChatMessage, ChatResult, LLMUsage

T = TypeVar("T", bound=BaseModel)
ChatFn = Callable[..., ChatResult]  # any function that sends a chat request and returns the reply


class AgentOutputError(RuntimeError):
    """The agent did not return valid JSON for its schema, even after one retry."""


def _extract_json(text: str) -> str:
    """Models sometimes wrap JSON in a ```json code fence. Take the fence off if it is there."""
    text = text.strip()
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    return fenced.group(1) if fenced else text


def run_json_agent(
    chat_fn: ChatFn,
    *,
    agent: str,
    model: str,
    messages: list[ChatMessage],
    schema: type[T],
) -> tuple[T, list[LLMUsage]]:
    """Ask the model, read its reply as JSON, and check it matches `schema`.

    If the reply is not valid, show the model its own reply and the problem, and ask once more.
    Raises AgentOutputError if the second try is also wrong. Returns the checked result and a
    record of each model call (tokens and time).
    """
    usage: list[LLMUsage] = []
    convo = list(messages)
    last_error = ""
    for attempt in range(2):  # first try + one retry
        res = chat_fn(
            convo, model=model, agent=agent, json_mode=True,
            json_schema=schema.model_json_schema(), schema_name=schema.__name__,
        )
        usage.append(
            LLMUsage(
                agent=agent, model=model, prompt_tokens=res.prompt_tokens,
                completion_tokens=res.completion_tokens, latency_ms=res.latency_ms,
            )
        )
        try:
            return schema.model_validate(json.loads(_extract_json(res.text))), usage
        except (json.JSONDecodeError, ValidationError) as exc:
            last_error = str(exc).splitlines()[0]
            # Build the follow-up message for the retry.
            convo = [
                *messages,
                ChatMessage(role="assistant", content=res.text),
                ChatMessage(
                    role="user",
                    content="Your reply was not valid JSON for the required format "
                    f"({last_error}). Reply again with only the JSON object.",
                ),
            ]
    raise AgentOutputError(f"{agent}: invalid JSON after retry ({last_error})")
