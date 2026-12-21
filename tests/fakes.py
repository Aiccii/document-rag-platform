import json
import re

from app.schemas import ChatResult


class ScriptedChat:
    """Fake chat_fn with one reply queue per agent.

    Positional args are the Answerer's replies. When a planner/verifier queue is empty a
    sensible default is used (planner: one sub-query = the question, language en;
    verifier: every claim supported), so tests only script what they care about.
    """

    def __init__(self, *answerer: str, planner: list[str] | None = None, verifier: list[str] | None = None):
        self.queues = {"answerer": list(answerer), "planner": list(planner or []), "verifier": list(verifier or [])}
        self.calls: list[dict] = []

    def calls_for(self, agent: str) -> list[dict]:
        return [c for c in self.calls if c["agent"] == agent]

    def __call__(self, messages, *, model, agent, json_mode=False, **_):
        self.calls.append({"messages": messages, "model": model, "agent": agent, "json_mode": json_mode})
        queue = self.queues[agent]
        if queue:
            text = queue.pop(0)
        elif agent == "planner":
            text = json.dumps({"language": "en", "sub_queries": [messages[-1].content]})
        elif agent == "verifier":
            n = len(re.findall(r"^Claim \d+:", messages[-1].content, re.MULTILINE))
            text = json.dumps({"verdicts": [{"claim_index": i, "supported": True} for i in range(n)]})
        else:
            raise AssertionError(f"unexpected {agent} call")
        return ChatResult(text=text, model=model, prompt_tokens=10, completion_tokens=5, latency_ms=1.0)
