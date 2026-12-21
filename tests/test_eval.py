import json
from pathlib import Path

import pytest

from app.ingestion.parsers import parse
from app.schemas import (
    AskResponse, AskTrace, Citation, LLMUsage, RetrievalTrace, RetrievedChunk,
)
from eval import build_corpus
from eval.metrics import Loc, Question, error_result, percentile, score_question, summarize, sweep
from eval.run_eval import load_questions, render_table, run_questions

QUESTIONS = Path(__file__).resolve().parent.parent / "eval" / "questions.jsonl"


def chunk(filename: str, page: int, sim: float = 0.9) -> RetrievedChunk:
    return RetrievedChunk(chunk_id=f"{filename}:{page}", doc_id="d", filename=filename, page_or_slide=page,
                          text="t", similarity=sim)


def response(retrieved, cited, answer="An answer 42.", refused=False) -> AskResponse:
    trace = AskTrace(
        retrieval=RetrievalTrace(sub_queries=["q"], candidates=1, dropped_below_threshold=0, kept=1,
                                 min_similarity=0.35, latency_ms=1),
        retrieved_chunks=retrieved,
        llm_calls=[LLMUsage(agent="answerer", model="m", prompt_tokens=10, completion_tokens=5, latency_ms=1)],
        latency_ms=1,
    )
    cits = [Citation(filename=f, page=p, snippet="s") for f, p in cited]
    return AskResponse(answer=answer, claims=[], citations=cits, refused=refused, trace=trace)


Q = Question(id="x", kind="k", question="?", gold=[Loc(filename="a.pdf", page=1)], expected=[["42"]])


def test_perfect_answer():
    r = score_question(Q, response([chunk("a.pdf", 1)], [("a.pdf", 1)]), 100)
    assert (r.hit, r.citation_ok, r.correct) == (True, True, True) and r.tokens == 15


def test_retrieved_but_cites_wrong_page():
    r = score_question(Q, response([chunk("a.pdf", 1), chunk("a.pdf", 2)], [("a.pdf", 2)]), 100)
    assert r.hit and not r.citation_ok


def test_extra_citation_outside_gold_is_inaccurate():
    r = score_question(Q, response([chunk("a.pdf", 1)], [("a.pdf", 1), ("b.pdf", 3)]), 100)
    assert not r.citation_ok


def test_missing_gold_in_retrieval_is_a_miss():
    assert not score_question(Q, response([chunk("a.pdf", 2)], [("a.pdf", 2)]), 100).hit


def test_refusal_on_answerable_fails_everything():
    r = score_question(Q, response([chunk("a.pdf", 1)], [], answer="refusal", refused=True), 100)
    assert r.hit and not r.citation_ok and not r.correct and r.refused


def test_keyword_groups_all_required_any_alternative():
    q = Question(id="m", kind="k", question="?", gold=[], expected=[["30"], ["15", "fifteen"]])
    assert score_question(q, response([], [("a", 1)], answer="30 days; fifteen euros"), 1).correct
    assert not score_question(q, response([], [("a", 1)], answer="30 days only"), 1).correct


def test_summary_rates_and_errors():
    un = Question(id="u", kind="k", question="?", answerable=False)
    results = [
        score_question(Q, response([chunk("a.pdf", 1)], [("a.pdf", 1)]), 1000),
        error_result(Q, "boom", 3000),
        score_question(un, response([], [], answer="no", refused=True), 2000),
        score_question(un, response([chunk("a.pdf", 1)], [("a.pdf", 1)]), 4000),  # hallucinated answer
    ]
    s = summarize(results)
    assert s["retrieval_hit_rate"] == 0.5 and s["citation_accuracy"] == 0.5
    assert s["correct_refusal_rate"] == 0.5 and s["false_refusal_rate"] == 0.0 and s["errors"] == 1
    assert s["latency_p50_s"] == 2.0 and s["latency_p95_s"] == 4.0


def test_percentile():
    assert percentile([], 50) == 0.0 and percentile([5], 95) == 5 and percentile([1, 2, 3, 4], 50) == 2


def test_sweep():
    un = Question(id="u", kind="k", question="?", answerable=False)
    cands = {
        "x": [(Loc(filename="a.pdf", page=1), 0.8)],
        "u": [(Loc(filename="b.pdf", page=1), 0.4)],
    }
    rows = sweep([Q, un], cands, [0.3, 0.5, 0.9])
    assert [(r["hit_rate"], r["unanswerable_blocked_by_threshold"]) for r in rows] == [
        (1.0, 0.0), (1.0, 1.0), (0.0, 1.0),
    ]


def test_run_questions_survives_pipeline_errors():
    from app.agents.base import AgentOutputError

    class Stub:
        def ask(self, req):
            if req.question == "boom":
                raise AgentOutputError("bad json")
            return response([chunk("a.pdf", 1)], [("a.pdf", 1)])

    qs = [Q, Q.model_copy(update={"id": "y", "question": "boom"})]
    res = run_questions(Stub(), qs)  # type: ignore[arg-type]
    assert res[0].correct and res[1].error and not res[1].hit


def test_render_table():
    s = {"label": "local", "models": {"planner": "p", "answer": "a", "verifier": "v", "embed": "e"},
         "retrieval_hit_rate": 0.95, "citation_accuracy": 0.9, "answer_correctness": 0.85,
         "correct_refusal_rate": 1.0, "false_refusal_rate": 0.05, "hallucinations": 0, "questions": 20,
         "latency_p50_s": 3.2, "latency_p95_s": 6.1}
    assert "| local | p / a / v / e | 95% | 90% | 85% | 100% | 5% | 0/20 | n/a | n/a | 3.2s / 6.1s |" in render_table([s])


# ---- the shipped questions and corpus ----


def test_questions_file_shape():
    qs = load_questions(QUESTIONS)
    assert len(qs) == 25 and len({q.id for q in qs}) == 25
    assert sum(q.answerable for q in qs) == 20 and sum(not q.answerable for q in qs) == 5
    assert all(q.gold and q.expected for q in qs if q.answerable)
    assert all(not q.gold and not q.expected for q in qs if not q.answerable)


def test_gold_locations_exist_and_contain_the_expected_answer(tmp_path):
    corpus = build_corpus.build(tmp_path)
    text: dict[tuple[str, int], str] = {}
    for f in corpus.iterdir():
        for seg in parse(f.name, f.read_bytes()):
            text[(f.name, seg.page_or_slide)] = seg.text.lower()
    for q in load_questions(QUESTIONS):
        if not q.answerable:
            continue
        gold_text = " ".join(text[(g.filename, g.page)] for g in q.gold)  # KeyError = bad gold location
        for group in q.expected:
            assert any(alt.lower() in gold_text for alt in group), (q.id, group)


# ---- verifier probe ----


def test_probe_cases_file_shape_and_locations(tmp_path):
    from eval.run_eval import corpus_chunks, load_probe_cases

    cases = load_probe_cases(QUESTIONS.parent / "verifier_cases.jsonl")
    assert len(cases) == 20 and len({c.id for c in cases}) == 20
    assert sum(c.label == "supported" for c in cases) == 10 and sum(c.label == "unsupported" for c in cases) == 10
    assert sorted({c.batch for c in cases}) == [1, 2, 3, 4]
    assert all(sum(c.batch == b for c in cases) == 5 for b in range(1, 5))
    chunks = corpus_chunks(build_corpus.build(tmp_path))
    assert all(loc in chunks for c in cases for loc in c.cited)


def test_score_probe_counts():
    from eval.metrics import ProbeCase, score_probe

    def case(i, label):
        return ProbeCase(id=i, label=label, kind="k", claim="c", cited=[Loc(filename="a", page=1)], batch=1)

    cases = [case("s1", "supported"), case("s2", "supported"), case("u1", "unsupported"), case("u2", "unsupported")]
    r = score_probe(cases, kept_ids={"s1", "u2"})  # s2 wrongly dropped, u2 missed
    assert (r["unsupported_caught"], r["unsupported_total"]) == (1, 2)
    assert (r["supported_wrongly_dropped"], r["supported_total"]) == (1, 2)
    assert r["missed_ids"] == ["u2"] and r["wrongly_dropped_ids"] == ["s2"]


def test_run_verifier_probe_maps_verdicts_and_fails_closed(tmp_path):
    from app.agents.base import AgentOutputError
    from app.schemas import ClaimVerdict
    from eval.run_eval import load_probe_cases, run_verifier_probe

    cases = load_probe_cases(QUESTIONS.parent / "verifier_cases.jsonl")
    corpus = build_corpus.build(tmp_path)

    class Oracle:
        """Marks a claim supported iff its case label says so; batch 4 simulates a broken verifier."""

        def judge(self, claims, chunks):
            by_text = {c.claim: c for c in cases}
            if any(by_text[cl.text].batch == 4 for cl in claims):
                raise AgentOutputError("bad json")
            return {i: ClaimVerdict(claim_index=i, supported=by_text[cl.text].label == "supported", reason="r")
                    for i, cl in enumerate(claims)}, []

    res = run_verifier_probe(Oracle(), cases, corpus)  # type: ignore[arg-type]
    p = res["probe"]
    # Batches 1-3 are judged correctly; batch 4 fails closed: its 1 supported claim is wrongly dropped.
    assert p["unsupported_caught"] == 10 and p["wrongly_dropped_ids"] == ["v08"]
    assert all(d["batch_error"] for d in res["details"] if d["batch"] == 4)


# ---- hallucination scoring and the hard set ----

HARD = QUESTIONS.parent / "questions_hard.jsonl"


def test_answering_an_unanswerable_question_is_a_hallucination():
    un = Question(id="u", kind="k", question="?", answerable=False)
    assert score_question(un, response([chunk("a.pdf", 1)], [("a.pdf", 1)]), 1).hallucinated
    assert not score_question(un, response([], [], answer="no", refused=True), 1).hallucinated


def test_forbidden_term_in_an_answer_is_a_hallucination_but_not_in_a_refusal():
    q = Question(id="f", kind="k", question="?", gold=[Loc(filename="a.pdf", page=1)], expected=[["42"]], forbidden=["0000"])
    assert score_question(q, response([chunk("a.pdf", 1)], [("a.pdf", 1)], answer="42, also 0000"), 1).hallucinated
    assert not score_question(q, response([chunk("a.pdf", 1)], [("a.pdf", 1)], answer="42"), 1).hallucinated
    assert not score_question(q, response([], [], answer="0000 is not in the docs", refused=True), 1).hallucinated


def test_hard_questions_shape():
    qs = load_questions(HARD)
    assert len(qs) == 30 and len({q.id for q in qs}) == 30
    assert all(q.gold and q.expected for q in qs if q.answerable)
    assert all(not q.gold and not q.expected for q in qs if not q.answerable)
    assert len({q.kind for q in qs}) >= 20  # varied traps, not 30 of the same


def test_hard_gold_locations_exist_and_contain_the_expected_answer(tmp_path):
    from eval import build_corpus_hard

    corpus = build_corpus_hard.build(tmp_path)
    text: dict[tuple[str, int], str] = {}
    for f in corpus.iterdir():
        for seg in parse(f.name, f.read_bytes()):
            text[(f.name, seg.page_or_slide)] = seg.text.lower()
    # Derived answers are not in the text; check that the numbers they are computed from are.
    operands = {"h13": ["24", "2 additional days"], "h14": ["150 euros per night"], "h15": ["3 march 2025", "5 march 2025"]}
    for q in load_questions(HARD):
        if not q.answerable:
            continue
        gold_text = " ".join(text[(g.filename, g.page)] for g in q.gold)
        if q.id in operands:
            assert all(o in gold_text for o in operands[q.id]), (q.id, operands[q.id])
            continue
        for group in q.expected:
            assert any(alt.lower() in gold_text for alt in group), (q.id, group)
    # the committed questions file matches what the builder generates
    assert [json.loads(line) for line in HARD.read_text().splitlines()] == build_corpus_hard.questions(corpus)


def test_expense_list_really_straddles_a_chunk_boundary(tmp_path):
    """The point of the boundary questions: the head and the tail of the list are never in the same chunk."""
    from app.ingestion.chunker import chunk_segments
    from app.ingestion.pipeline import clean_text
    from app.schemas import Segment
    from eval import build_corpus_hard

    corpus = build_corpus_hard.build(tmp_path)
    segs = [Segment(page_or_slide=s.page_or_slide, section=s.section, text=clean_text(s.text))
            for s in parse("hr_handbook_long.docx", (corpus / "hr_handbook_long.docx").read_bytes())]
    chunks = [c for c in chunk_segments(segs, 600, 80) if c.section == "Expenses and Reimbursement"]
    assert len(chunks) == 2
    head, tail = "airport transfers", "home internet"
    assert head in chunks[0].text and head not in chunks[1].text
    assert tail in chunks[1].text and tail not in chunks[0].text
