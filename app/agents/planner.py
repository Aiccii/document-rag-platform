"""The Planner is the first step when a question comes in.

It asks the model two things: is the question Dutch or English, and can it be split into
smaller questions to search for separately? For example "What is the price and the warranty?"
becomes two searches. A simple question stays as it is."""

from pathlib import Path

from app.agents.base import ChatFn, run_json_agent
from app.config import Settings
from app.schemas import ChatMessage, LLMUsage, PlannerOutput

PROMPT = (Path(__file__).parent.parent / "prompts" / "planner.md").read_text(encoding="utf-8")
MAX_SUB_QUERIES = 4  # more searches than this would be slow and rarely help


class Planner:
    """Splits a question into search queries and detects its language."""

    def __init__(self, settings: Settings, chat_fn: ChatFn) -> None:
        self.settings = settings
        self.chat_fn = chat_fn

    def plan(self, question: str) -> tuple[PlannerOutput, list[LLMUsage]]:
        """Return the question's language and the searches to run, plus a record of the model call.

        Raises AgentOutputError if the model keeps giving unusable replies. The caller then falls back
        to searching with the question as typed.
        """
        out, usage = run_json_agent(
            self.chat_fn, agent="planner", model=self.settings.planner_model,
            messages=[ChatMessage(role="system", content=PROMPT), ChatMessage(role="user", content=question)],
            schema=PlannerOutput,
        )
        # Tidy the model's list: remove blanks, keep at most 4. If nothing is left, just use the
        # original question, so a bad plan can never stop us from searching.
        subs = [q.strip() for q in out.sub_queries if q.strip()][:MAX_SUB_QUERIES]
        return PlannerOutput(language=out.language, sub_queries=subs or [question]), usage
