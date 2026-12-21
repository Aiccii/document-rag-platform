"""Runs the evaluation: asks the test questions and scores the answers.

It uses the real app code and real models, so it needs a model service (or an API key).
Examples:

    python eval/run_eval.py --label local  --env-file .env.local
    python eval/run_eval.py --label openai --env-file .env.openai --readme
    python eval/run_eval.py --label local  --env-file .env.local --sweep 0.2,0.3,0.4,0.5 --sweep-only
    python eval/run_eval.py --label local  --env-file .env.local --verifier-probe
    python eval/run_eval.py --label local-hard --env-file .env.local --hard   # 30 adversarial questions

The questions go through the same code as a real question sent to POST /ask.
Results are saved in eval/results/."""

import argparse
from collections.abc import Callable
import json
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.agents.answerer import Answerer  # noqa: E402
from app.agents.base import AgentOutputError  # noqa: E402
from app.agents.orchestrator import Orchestrator  # noqa: E402
from app.agents.planner import Planner  # noqa: E402
from app.agents.retriever import Retriever  # noqa: E402
from app.agents.verifier import Verifier  # noqa: E402
from app.config import Settings  # noqa: E402
from app.ingestion.pipeline import IngestionPipeline  # noqa: E402
from app.llm.client import LLMBackendError, LLMClient  # noqa: E402
from app.ingestion.parsers import parse  # noqa: E402
from app.ingestion.pipeline import clean_text  # noqa: E402
from app.schemas import AskRequest, Claim, RetrievedChunk  # noqa: E402
from app.store.vectorstore import VectorStore  # noqa: E402
from eval.build_corpus import CORPUS_DIR, build  # noqa: E402
from eval import build_corpus_hard  # noqa: E402
from eval.metrics import (  # noqa: E402
    Loc, ProbeCase, Question, QuestionResult, error_result, rescore, score_probe, score_question, summarize, sweep,
)

EVAL_DIR = Path(__file__).resolve().parent
RESULTS_DIR = EVAL_DIR / "results"
README = ROOT / "README.md"
MARK_START, MARK_END = "<!-- eval:start -->", "<!-- eval:end -->"


def load_questions(path: Path) -> list[Question]:
    """Read a questions file (one JSON question per line)."""
    return [Question.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def run_questions(
    orchestrator: Orchestrator, questions: list[Question], on_result: Callable[[list[QuestionResult]], None] | None = None
) -> list[QuestionResult]:
    """Ask every question in turn and score each answer. A failed question is recorded as an error, not a crash.

    `on_result` is called after each question with the results so far, so progress can be saved.
    """
    results = []
    for i, q in enumerate(questions, start=1):
        start = time.perf_counter()
        try:
            resp = orchestrator.ask(AskRequest(question=q.question))
            res = score_question(q, resp, round((time.perf_counter() - start) * 1000, 1))
        except (LLMBackendError, AgentOutputError) as exc:
            res = error_result(q, f"{type(exc).__name__}: {exc}", round((time.perf_counter() - start) * 1000, 1))
        print(f"[{i:02d}/{len(questions)}] {q.id} {q.kind:<22} refused={res.refused} {res.latency_ms / 1000:.1f}s", flush=True)
        results.append(res)
        if on_result:
            on_result(results)  # progress survives a crash or a quota error
    return results


def load_probe_cases(path: Path) -> list[ProbeCase]:
    """Read the labelled claims used to test the Verifier on its own."""
    return [ProbeCase.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def corpus_chunks(corpus_dir: Path) -> dict[Loc, RetrievedChunk]:
    """One chunk per (file, page): the corpus pages are shorter than a chunk."""
    out: dict[Loc, RetrievedChunk] = {}
    for f in sorted(corpus_dir.iterdir()):
        for seg in parse(f.name, f.read_bytes()):
            loc = Loc(filename=f.name, page=seg.page_or_slide)
            out[loc] = RetrievedChunk(
                chunk_id=f"{f.name}:{seg.page_or_slide}", doc_id="probe", filename=f.name,
                page_or_slide=seg.page_or_slide, section=clean_text(seg.section),
                text=clean_text(seg.text), similarity=1.0,
            )
    return out


def run_verifier_probe(verifier: Verifier, cases: list[ProbeCase], corpus_dir: Path) -> dict:
    """Give the real Verifier claims with known labels, batched like production.
    A claim with no verdict counts as dropped, exactly as in the pipeline."""
    chunks = corpus_chunks(corpus_dir)
    kept_ids: set[str] = set()
    details = []
    for batch in sorted({c.batch for c in cases}):
        group = [c for c in cases if c.batch == batch]
        used = list(dict.fromkeys(loc for c in group for loc in c.cited))
        claims = [Claim(text=c.claim, chunk_ids=[chunks[loc].chunk_id for loc in c.cited]) for c in group]
        error = None
        try:
            verdicts, _ = verifier.judge(claims, [chunks[loc] for loc in used])
        except AgentOutputError as exc:
            verdicts, error = {}, str(exc)
        for i, c in enumerate(group):
            v = verdicts.get(i)
            if v is not None and v.supported:
                kept_ids.add(c.id)
            details.append({
                "id": c.id, "label": c.label, "kind": c.kind, "claim": c.claim, "batch": batch,
                "verdict_supported": None if v is None else v.supported,
                "reason": None if v is None else v.reason, "batch_error": error,
                "outcome": "kept" if c.id in kept_ids else "dropped",
            })
        print(f"batch {batch}: {sum(d['outcome'] == 'kept' for d in details if d['batch'] == batch)}/{len(group)} kept", flush=True)
    return {"probe": score_probe(cases, kept_ids), "details": details}


def render_table(summaries: list[dict]) -> str:
    """Turn the results of all runs into a table in Markdown format."""
    def pct(v: float | None) -> str:
        """Show a share like 0.84 as 84%."""
        return "n/a" if v is None else f"{v * 100:.0f}%"

    head = (
        "| Backend | Models (planner / answer / verifier / embed) | Retrieval hit | Citation accuracy | "
        "Answer correct | Correct refusals | False refusals | Hallucinations | Verifier catches | "
        "Verifier false drops | p50 / p95 latency |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|\n"
    )
    def probe(s: dict, num: str, den: str) -> str:
        """Show the Verifier test as a fraction like 10/10, or n/a if it was not run."""
        p = s.get("probe")
        return "n/a" if not p else f"{p[num]}/{p[den]}"

    rows = []
    for s in summaries:
        m = s["models"]
        rows.append(
            f"| {s['label']} | {m['planner']} / {m['answer']} / {m['verifier']} / {m['embed']} | "
            f"{pct(s['retrieval_hit_rate'])} | {pct(s['citation_accuracy'])} | {pct(s['answer_correctness'])} | "
            f"{pct(s['correct_refusal_rate'])} | {pct(s['false_refusal_rate'])} | "
            f"{s['hallucinations']}/{s['questions']} | "
            f"{probe(s, 'unsupported_caught', 'unsupported_total')} | "
            f"{probe(s, 'supported_wrongly_dropped', 'supported_total')} | "
            f"{s['latency_p50_s']}s / {s['latency_p95_s']}s |"
        )
    return head + "\n".join(rows)


def update_readme(summaries: list[dict]) -> None:
    """Put the results table into the README, between its two marker comments."""
    text = README.read_text(encoding="utf-8")
    if MARK_START not in text or MARK_END not in text:
        raise SystemExit(f"README is missing the {MARK_START} / {MARK_END} markers")
    a, rest = text.split(MARK_START, 1)
    _, b = rest.split(MARK_END, 1)
    README.write_text(f"{a}{MARK_START}\n{render_table(summaries)}\n{MARK_END}{b}", encoding="utf-8")


def collect_summaries() -> list[dict]:
    """Read every saved result file and work out its numbers again."""
    out = []
    for f in sorted(RESULTS_DIR.glob("*.json")):
        if f.name.endswith(".partial.json"):
            continue  # a run that has not finished yet
        data = json.loads(f.read_text(encoding="utf-8"))
        if "summary" in data:
            summary = summarize([QuestionResult.model_validate(r) for r in data["results"]])
            row = {"label": data["label"], "models": data["models"], **summary}
            vf = RESULTS_DIR / f"{data['label']}_verifier.json"
            if vf.exists():
                row["probe"] = json.loads(vf.read_text(encoding="utf-8"))["probe"]
            out.append(row)
    return out


def main() -> None:
    """Read the command line options and do what they ask for."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True, help="name of this run, e.g. local or openai")
    ap.add_argument("--env-file", default=None, help="env file with the backend settings (default: .env)")
    ap.add_argument("--questions", default=str(EVAL_DIR / "questions.jsonl"))
    ap.add_argument("--hard", action="store_true", help="the hard set: eval/corpus_hard + eval/questions_hard.jsonl")
    ap.add_argument("--limit", type=int, default=None, help="only the first N questions (smoke test)")
    ap.add_argument("--ids", default=None, help="comma-separated question ids to run (e.g. h02,h16)")
    ap.add_argument("--sweep", default=None, help="comma-separated MIN_SIMILARITY values to compare")
    ap.add_argument("--sweep-only", action="store_true", help="run only the retrieval sweep (no chat LLM calls)")
    ap.add_argument("--verifier-probe", action="store_true",
                    help="only test the Verifier on labelled supported/unsupported claims (no embeddings)")
    ap.add_argument("--rescore", default=None, metavar="LABEL",
                    help="score the stored answers of LABEL again against the current question file (no LLM calls); "
                         "writes LABEL-rescored.json and leaves the original untouched")
    ap.add_argument("--readme", action="store_true", help="write the results table of all runs into the README")
    args = ap.parse_args()

    settings = Settings(_env_file=args.env_file) if args.env_file else Settings()  # type: ignore[call-arg]
    settings = settings.model_copy(update={"chroma_dir": str(EVAL_DIR / ".chroma" / args.label)})
    corpus_dir = build_corpus_hard.CORPUS_HARD_DIR if args.hard else CORPUS_DIR
    questions_path = build_corpus_hard.QUESTIONS_HARD if args.hard else Path(args.questions)
    questions = load_questions(questions_path)
    if args.ids:
        wanted = set(args.ids.split(","))
        questions = [q for q in questions if q.id in wanted]
    questions = questions[: args.limit]

    if not corpus_dir.exists():
        if args.hard:
            build_corpus_hard.build()
        else:
            build()
    if args.rescore:
        stored = json.loads((RESULTS_DIR / f"{args.rescore}.json").read_text(encoding="utf-8"))
        by_id = {q.id: q for q in questions}
        rescored = [rescore(by_id[r["id"]], QuestionResult.model_validate(r)) for r in stored["results"]]
        stored.update(label=f"{args.rescore}-rescored", summary=summarize(rescored), results=[r.model_dump() for r in rescored])
        (RESULTS_DIR / f"{args.rescore}-rescored.json").write_text(json.dumps(stored, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(stored["summary"], indent=2))
        return
    client = LLMClient(settings)
    if args.verifier_probe:
        RESULTS_DIR.mkdir(exist_ok=True)
        cases = load_probe_cases(EVAL_DIR / "verifier_cases.jsonl")
        result = run_verifier_probe(Verifier(settings, client.chat), cases, CORPUS_DIR)  # probe claims cite the base corpus
        result.update(label=args.label, verifier_model=settings.verifier_model, date=date.today().isoformat())
        (RESULTS_DIR / f"{args.label}_verifier.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(result["probe"], indent=2))
        if args.readme:
            update_readme(collect_summaries())
            print("README updated")
        return
    store = VectorStore(settings)
    pipeline = IngestionPipeline(settings, store, client.embed)
    for f in sorted(corpus_dir.iterdir()):
        info = pipeline.ingest(f.name, f.read_bytes())
        print(f"ingested {info.filename}: {info.chunks} chunks, {info.pages} pages/slides")

    RESULTS_DIR.mkdir(exist_ok=True)
    models = {
        "planner": settings.planner_model, "answer": settings.answer_model,
        "verifier": settings.verifier_model, "embed": settings.embed_model,
    }

    if args.sweep:
        thresholds = [float(x) for x in args.sweep.split(",")]
        open_retriever = Retriever(settings.model_copy(update={"min_similarity": 0.0, "top_k": settings.top_k}), store, client.embed)
        candidates = {
            q.id: [(Loc(filename=c.filename, page=c.page_or_slide), c.similarity) for c in open_retriever.retrieve([q.question]).chunks]
            for q in questions
        }
        rows = sweep(questions, candidates, thresholds)
        print("\nMIN_SIMILARITY sweep (retrieval only, raw question as the single sub-query)")
        print("| min_similarity | retrieval hit rate | unanswerable blocked by threshold alone |\n|---|---|---|")
        for r in rows:
            print(f"| {r['min_similarity']} | {r['hit_rate']} | {r['unanswerable_blocked_by_threshold']} |")
        (RESULTS_DIR / f"sweep_{args.label}.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
        if args.sweep_only:
            return

    orchestrator = Orchestrator(
        Planner(settings, client.chat), Retriever(settings, store, client.embed),
        Answerer(settings, client.chat), Verifier(settings, client.chat),
    )
    partial = RESULTS_DIR / f"{args.label}.partial.json"
    results = run_questions(
        orchestrator, questions,
        on_result=lambda rs: partial.write_text(json.dumps([r.model_dump() for r in rs], ensure_ascii=False), encoding="utf-8"),
    )
    partial.unlink(missing_ok=True)  # the full result file below replaces it
    summary = summarize(results)
    out = {
        "label": args.label, "date": date.today().isoformat(), "provider": settings.llm_provider,
        "embed_provider": settings.embed_provider, "models": models,
        "min_similarity": settings.min_similarity, "top_k": settings.top_k, "chunk_tokens": settings.chunk_tokens,
        "summary": summary, "results": [r.model_dump() for r in results],
    }
    (RESULTS_DIR / f"{args.label}.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n" + json.dumps(summary, indent=2))
    print("\n" + render_table(collect_summaries()))
    if args.readme:
        update_readme(collect_summaries())
        print("README updated")


if __name__ == "__main__":
    main()
