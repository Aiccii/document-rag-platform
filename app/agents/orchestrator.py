"""Runs one question through all the steps, in order.

    plan -> retrieve -> answer -> verify -> reply with sources

The rule that keeps answers honest is enforced here, in code, not just in a prompt. A claim
only reaches the user if (1) it names chunks that were really retrieved, and (2) the Verifier
confirms those chunks support it. If no claim survives, the user gets a refusal instead."""

import time
from typing import Callable

from app.agents.answerer import Answerer
from app.agents.base import AgentOutputError
from app.agents.planner import Planner
from app.agents.retriever import Retriever
from app.agents.verifier import Verifier, check_citations
from app.schemas import (
    AskRequest, AskResponse, AskTrace, Citation, CitedClaim, LLMUsage,
    RetrievalResult, RetrievedChunk,
)

# What we say when we cannot answer, in each language.
REFUSALS = {
    "en": "I can't find this in your documents.",
    "nl": "Ik kan dit niet vinden in je documenten.",
}
REFUSAL = REFUSALS["en"]
SNIPPET_CHARS = 200  # how much of the source text we show next to a citation


def _snippet(text: str) -> str:
    """A short preview of a chunk: on one line, cut off after 200 characters."""
    flat = " ".join(text.split())
    return flat if len(flat) <= SNIPPET_CHARS else flat[:SNIPPET_CHARS].rstrip() + "..."


def _citation(chunk: RetrievedChunk) -> Citation:
    """Turn a chunk into a citation: file, page, section and a short preview."""
    return Citation(
        filename=chunk.filename, page=chunk.page_or_slide,
        section=chunk.section, snippet=_snippet(chunk.text),
    )


class Orchestrator:
    """Connects the four steps (Planner, Retriever, Answerer, Verifier) into one flow."""

    def __init__(self, planner: Planner, retriever: Retriever, answerer: Answerer, verifier: Verifier) -> None:
        self.planner = planner
        self.retriever = retriever
        self.answerer = answerer
        self.verifier = verifier

    def ask(self, req: AskRequest, on_stage: Callable[[str], None] | None = None) -> AskResponse:
        """Answer one question. Always returns a response: an answer with sources, or a refusal.

        `on_stage` is optional. If given, it is called with "planning", "retrieving", "answering"
        and "verifying" as each step starts, so a screen can show progress.
        """
        stage = on_stage or (lambda _name: None)
        start = time.perf_counter()
        usage: list[LLMUsage] = []
        language: str | None = None
        planner_fallback = False
        code_dropped = verifier_dropped = 0
        verifier_failed = False
        claims: list[CitedClaim] = []
        answer: str | None = None

        # Step 1, plan. The Planner is a nice extra. If it fails, we just search with the question as typed.
        stage("planning")
        try:
            plan, u = self.planner.plan(req.question)
            usage += u
            language, sub_queries = plan.language, plan.sub_queries
        except AgentOutputError:
            planner_fallback, sub_queries = True, [req.question]

        # Step 2, retrieve. If no chunk is similar enough, we refuse here, without calling the model again.
        stage("retrieving")
        retrieval = self.retriever.retrieve(sub_queries, req.doc_ids)

        if not retrieval.refused:
            # Step 3, answer from the chunks we found.
            stage("answering")
            output, u = self.answerer.answer(req.question, retrieval.chunks, language)
            usage += u
            # Step 4a, check in code that every claim points to a chunk we really retrieved.
            kept, code_dropped = check_citations(output, retrieval.chunks)
            # Step 4b, ask the Verifier model if each claim is really backed by the chunks it cites.
            if kept:
                stage("verifying")
                try:
                    kept, verifier_dropped, u = self.verifier.verify(kept, retrieval.chunks)
                    usage += u
                except AgentOutputError:
                    # If the check itself broke, we assume the worst: return nothing rather than unchecked claims.
                    kept, verifier_failed = [], True
            by_id = {c.chunk_id: c for c in retrieval.chunks}
            claims = [
                CitedClaim(text=c.text.strip(), citations=[_citation(by_id[i]) for i in dict.fromkeys(c.chunk_ids)])
                for c in kept
            ]
            if claims:
                # Use the model's own wording only if nothing was dropped. Otherwise join the surviving claims.
                intact = code_dropped == 0 and verifier_dropped == 0 and output.answer.strip()
                answer = output.answer.strip() if intact else " ".join(c.text for c in claims)

        return self._response(
            answer, claims, retrieval, usage, start,
            language=language, planner_fallback=planner_fallback, code_dropped=code_dropped,
            verifier_dropped=verifier_dropped, verifier_failed=verifier_failed,
        )

    @staticmethod
    def _response(
        answer: str | None, claims: list[CitedClaim], retrieval: RetrievalResult, usage: list[LLMUsage],
        start: float, *, language: str | None, planner_fallback: bool, code_dropped: int,
        verifier_dropped: int, verifier_failed: bool,
    ) -> AskResponse:
        """Build the final reply, including the list of sources (without duplicates) and a trace."""
        citations: list[Citation] = []
        seen: set[tuple[str, int, str]] = set()
        for c in claims:
            for cit in c.citations:
                key = (cit.filename, cit.page, cit.snippet)
                if key not in seen:
                    seen.add(key)
                    citations.append(cit)
        return AskResponse(
            answer=answer if claims and answer else REFUSALS.get(language or "en", REFUSAL),
            claims=claims,
            citations=citations,
            refused=not claims,  # no verified claim means we refused
            trace=AskTrace(
                retrieval=retrieval.trace,
                retrieved_chunks=retrieval.chunks,
                llm_calls=usage,
                language=language,
                planner_fallback=planner_fallback,
                dropped_claims=code_dropped,
                verifier_dropped=verifier_dropped,
                verifier_failed=verifier_failed,
                latency_ms=round((time.perf_counter() - start) * 1000, 1),
            ),
        )
