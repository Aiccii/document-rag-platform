"""The Answerer writes the answer, using only the text pieces (chunks) it is given.

It does not write one block of text. It writes a list of small claims, and each claim names the
chunk(s) it came from. That is what lets us show a source for every sentence, and lets the
Verifier check each claim later."""

from pathlib import Path

from app.agents.base import ChatFn, run_json_agent
from app.config import Settings
from app.schemas import AnswerOutput, ChatMessage, LLMUsage, RetrievedChunk

PROMPT = (Path(__file__).parent.parent / "prompts" / "answerer.md").read_text(encoding="utf-8")


def format_chunks(chunks: list[RetrievedChunk]) -> str:
    """Turn the chunks into the text we show the model: an id and source line, then the text."""
    return "\n\n".join(
        f"[chunk_id: {c.chunk_id} | {c.filename} | page/slide {c.page_or_slide}"
        + (f" | {c.section}" if c.section else "")
        + f"]\n{c.text}"
        for c in chunks
    )


class Answerer:
    """Asks the model to answer a question from chunks, as a list of claims with sources."""

    def __init__(self, settings: Settings, chat_fn: ChatFn) -> None:
        self.settings = settings
        self.chat_fn = chat_fn

    def answer(
        self, question: str, chunks: list[RetrievedChunk], language: str | None = None
    ) -> tuple[AnswerOutput, list[LLMUsage]]:
        """Answer the question from the chunks. Returns claims with their chunk ids, plus the model call record."""
        # Tell the model which language to answer in (the Planner worked it out from the question).
        lang = {"nl": "Dutch", "en": "English"}.get(language or "")
        lang_line = f"\nAnswer in {lang}." if lang else ""
        messages = [
            ChatMessage(role="system", content=PROMPT),
            ChatMessage(role="user", content=f"Chunks:\n\n{format_chunks(chunks)}\n\nQuestion: {question}{lang_line}"),
        ]
        return run_json_agent(
            self.chat_fn, agent="answerer", model=self.settings.answer_model,
            messages=messages, schema=AnswerOutput,
        )
