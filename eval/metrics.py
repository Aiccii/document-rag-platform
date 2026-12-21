"""Scores the answers from the evaluation.

Every score is worked out by plain code that checks the answer against the expected places and
words. No model acts as a judge, so the same answers always get the same score."""

import math
from typing import Iterable, Literal

from pydantic import BaseModel, Field

from app.schemas import AskResponse


class Loc(BaseModel, frozen=True):
    """A place in a document: a file and a page. Frozen, so it can be put in a set."""

    filename: str
    page: int


class Question(BaseModel):
    """One test question and what a good answer looks like."""

    id: str
    kind: str
    question: str
    answerable: bool = True
    gold: list[Loc] = Field(default_factory=list)
    # Each inner list is one fact, with the different ways it may be written.
    # The answer must contain at least one wording of every fact.
    expected: list[list[str]] = Field(default_factory=list)
    # Words that would prove the answer is made up. If one appears, it counts as a hallucination.
    forbidden: list[str] = Field(default_factory=list)


class QuestionResult(BaseModel):
    """What happened for one question: the answer, the scores, and the timing."""

    id: str
    kind: str
    question: str
    answerable: bool
    answer: str = ""
    refused: bool | None = None  # None = the pipeline errored
    error: str | None = None
    hit: bool | None = None  # all gold locations were retrieved
    citation_ok: bool | None = None  # cites something, and only gold locations
    correct: bool | None = None  # expected keywords found in the answer
    hallucinated: bool | None = None  # answered an unanswerable question, or a forbidden term appears
    retrieved: list[Loc] = Field(default_factory=list)
    cited: list[Loc] = Field(default_factory=list)
    latency_ms: float = 0.0
    tokens: int = 0
    planner_fallback: bool = False
    verifier_failed: bool = False


def score_question(q: Question, resp: AskResponse, latency_ms: float) -> QuestionResult:
    """Turn a response from the app into a scored result for the question."""
    retrieved = list(dict.fromkeys(Loc(filename=c.filename, page=c.page_or_slide) for c in resp.trace.retrieved_chunks))
    cited = list(dict.fromkeys(Loc(filename=c.filename, page=c.page) for c in resp.citations))
    tokens = sum(u.prompt_tokens + u.completion_tokens for u in resp.trace.llm_calls)
    r = QuestionResult(
        id=q.id, kind=q.kind, question=q.question, answerable=q.answerable, answer=resp.answer,
        refused=resp.refused, retrieved=retrieved, cited=cited, latency_ms=latency_ms, tokens=tokens,
        planner_fallback=resp.trace.planner_fallback, verifier_failed=resp.trace.verifier_failed,
    )
    return _judge(q, r)


def _judge(q: Question, r: QuestionResult) -> QuestionResult:
    """Fill the scored fields of r from its stored answer, refusal flag and locations."""
    text = r.answer.lower()
    forbidden_hit = (not r.refused) and any(f.lower() in text for f in q.forbidden)
    r.hallucinated = ((not q.answerable) and not r.refused) or forbidden_hit
    if q.answerable:
        gold = set(q.gold)
        r.hit = gold <= set(r.retrieved)
        r.citation_ok = (not r.refused) and bool(r.cited) and set(r.cited) <= gold and bool(set(r.cited) & gold)
        r.correct = (not r.refused) and all(any(alt.lower() in text for alt in grp) for grp in q.expected)
    return r


def rescore(q: Question, r: QuestionResult) -> QuestionResult:
    """Score a stored result again against a (corrected) question. Errored runs stay errors."""
    if r.error is not None:
        return r
    return _judge(q, r.model_copy(update={"hit": None, "citation_ok": None, "correct": None, "hallucinated": None}))


def error_result(q: Question, message: str, latency_ms: float) -> QuestionResult:
    """A pipeline failure counts as a miss on every metric of the question."""
    base = dict(id=q.id, kind=q.kind, question=q.question, answerable=q.answerable, error=message, latency_ms=latency_ms)
    if q.answerable:
        return QuestionResult(**base, hit=False, citation_ok=False, correct=False)
    return QuestionResult(**base)


def percentile(values: list[float], p: float) -> float:
    """The value below which p percent of the numbers fall. p=50 is the middle one (the median)."""
    if not values:
        return 0.0
    s = sorted(values)
    k = max(0, math.ceil(p / 100 * len(s)) - 1)
    return s[k]


def _rate(flags: Iterable[bool]) -> float | None:
    """The share of True values, from 0 to 1. None if there is nothing to count."""
    flags = list(flags)
    return round(sum(flags) / len(flags), 3) if flags else None


def summarize(results: list[QuestionResult]) -> dict:
    """Combine all the question results into the overall numbers shown in the results table."""
    ans = [r for r in results if r.answerable]
    unans = [r for r in results if not r.answerable]
    lat = [r.latency_ms for r in results]
    return {
        "questions": len(results),
        "answerable": len(ans),
        "unanswerable": len(unans),
        "retrieval_hit_rate": _rate(bool(r.hit) for r in ans),
        "citation_accuracy": _rate(bool(r.citation_ok) for r in ans),
        "answer_correctness": _rate(bool(r.correct) for r in ans),
        "false_refusal_rate": _rate(r.refused is True for r in ans),
        "hallucinations": sum(bool(r.hallucinated) for r in results),
        # An errored run is not a correct refusal.
        "correct_refusal_rate": _rate(r.refused is True for r in unans),
        "errors": sum(r.error is not None for r in results),
        "planner_fallbacks": sum(r.planner_fallback for r in results),
        "latency_p50_s": round(percentile(lat, 50) / 1000, 2),
        "latency_p95_s": round(percentile(lat, 95) / 1000, 2),
        "tokens_per_question": round(sum(r.tokens for r in results) / len(results)) if results else 0,
    }


def sweep(
    questions: list[Question], candidates: dict[str, list[tuple[Loc, float]]], thresholds: list[float]
) -> list[dict]:
    """Retrieval-only threshold sweep. `candidates[qid]` = (location, similarity) of every
    chunk retrieved with no threshold. No LLM calls involved."""
    rows = []
    for t in thresholds:
        hits, zero = [], []
        for q in questions:
            kept = {loc for loc, sim in candidates[q.id] if sim >= t}
            if q.answerable:
                hits.append(set(q.gold) <= kept)
            else:
                zero.append(not kept)
        rows.append({"min_similarity": t, "hit_rate": _rate(hits), "unanswerable_blocked_by_threshold": _rate(zero)})
    return rows


class ProbeCase(BaseModel):
    """A claim with a known label, to test whether the Verifier catches unsupported claims."""

    id: str
    label: Literal["supported", "unsupported"]
    kind: str
    claim: str
    cited: list[Loc]
    batch: int  # claims of one batch go to the Verifier in a single call, as in production


def score_probe(cases: list[ProbeCase], kept_ids: set[str]) -> dict:
    """`kept_ids` = cases the Verifier let through. Reported as counts: the set is small."""
    unsupported = [c for c in cases if c.label == "unsupported"]
    supported = [c for c in cases if c.label == "supported"]
    return {
        "unsupported_total": len(unsupported),
        "unsupported_caught": sum(c.id not in kept_ids for c in unsupported),
        "supported_total": len(supported),
        "supported_wrongly_dropped": sum(c.id not in kept_ids for c in supported),
        "missed_ids": [c.id for c in unsupported if c.id in kept_ids],
        "wrongly_dropped_ids": [c.id for c in supported if c.id not in kept_ids],
    }
