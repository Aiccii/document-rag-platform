# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Status

Phases 1-6 are built and tested; the web UI (a spec change requested by the user) and the docs (`README.md`, `docs/ARCHITECTURE.md`, `docs/EVALUATION.md`) are added. Phase 7 (polish: README diagram and limitations, pinned requirements, GitHub Actions) and Phase 8 (Azure, only on request) remain. The spec is still the source of truth; if code and spec disagree, ask the user.

## Working agreement (from the spec)

- The build is split into 8 phases (skeleton, ingestion, retrieval, answer+citations, planner+verifier, eval, polish, Azure). Before each phase: give a short plan (files + approach) and **wait for approval**. After each phase: stop, show diffs and test output, wait for OK.
- Ask rather than guess. Don't add features or dependencies outside the spec without asking. Phase 8 (Azure/Container Apps) only when the user asks.
- Keep explanations short. Library choices not in the spec's stack need a one-line justification.

## Commands

```
.venv/bin/pytest -q                              # backend tests (all LLM/embedding calls are fakes or mocks)
.venv/bin/pytest tests/test_x.py::test_name      # single test
cd frontend && npm run dev                       # UI on :5173, proxies to the API on :8000
cd frontend && npm test && npm run build         # UI tests (vitest), type-check + production build
set -a; source .env.local; set +a; .venv/bin/uvicorn app.main:app --port 8000   # API + built UI at /
python eval/run_eval.py --label local --env-file .env.local [--hard] [--ids h02,h16] [--rescore LABEL] [--verifier-probe] [--sweep 0.3,0.4]
docker compose up --build                        # app + ollama (not yet run end to end)
```

`.env.local` / `.env.openai` are git-ignored backend settings for eval runs (templates in `eval/env.*.example`).

## Architecture

Question flow: `Planner (LLM) -> Retriever (no LLM) -> Answerer (LLM) -> Verifier (LLM + deterministic) -> response`, coordinated by `agents/orchestrator.py`. Ingestion is a plain pipeline with no LLM: parse -> clean -> token-chunk with overlap -> embed -> store in ChromaDB. Chunk metadata: doc_id, filename, page_or_slide, section, chunk_index.

Non-obvious rules that span multiple files:

- **Grounding is enforced in code, not prompts.** Retriever drops chunks below `MIN_SIMILARITY` and short-circuits to the refusal ("I can't find this in your documents") when nothing remains. Verifier (a) checks every cited chunk_id was actually retrieved, (b) asks an LLM whether each claim is supported by its cited chunks, drops unsupported claims, and refuses if none survive. No answer may be returned without a verified citation. Never answer from model knowledge.
- **Single LLM seam:** every chat and embedding call goes through `app/llm/client.py` (`chat()`, `embed()`). No SDK calls elsewhere. Both backends use the OpenAI Python SDK; Ollama is reached via `base_url=http://localhost:11434/v1`. Provider (ollama | openai | azure) switches by config only, with no code changes. Every call logs agent name, model, tokens, latency.
- **Structured agent output:** each agent returns JSON validated by a Pydantic model in `app/schemas.py`. Retry once on invalid JSON, then fail cleanly. Planner: `{language, sub_queries}`. Answerer: `{answer, claims:[{text, chunk_ids}]}`. Language detection is nl/en.
- **One Chroma collection per embedding model**, named `docs__{embed_model}`; vectors from different models must not mix.
- **Request budget:** `LLM_MAX_RPM` / `EMBED_MAX_RPM` space calls in `LLMClient` (per client, not per model); 429/5xx are retried there after Retry-After (SDK retries are off so every attempt passes the limiter); embeddings are cached in memory. Gemini is used through its OpenAI-compatible endpoint (`eval/env.gemini.example`); not yet tried with a real key.
- **Config:** all settings (keys, models, URLs, chunking, TOP_K, MIN_SIMILARITY, CHROMA_DIR) come from env vars via pydantic-settings. Nothing hard-coded. Prompts live in `app/prompts/*.md`, one file per agent.
- **JSON mode is configurable:** `LLM_JSON_MODE` = `json_object` (OpenAI/Ollama, default) | `json_schema` (LM Studio rejects json_object; also stops a reasoning model from thinking at length) | `off`. Agents pass their Pydantic schema through `run_json_agent` -> `chat()`.
- **Verifier fails closed:** if its output is unusable twice, the answer is a refusal, never unverified claims. The Planner failing only falls back to the raw question.
- Type hints everywhere; Pydantic models for every request, response and agent output.

## API surface

`POST /documents` (multipart), `GET /documents`, `DELETE /documents/{doc_id}`, `POST /ask {question, doc_ids?}` -> `{answer, citations:[{filename, page, snippet}], refused, trace}`, `POST /ask/stream` (same as /ask as server-sent events: `stage` events planning/retrieving/answering/verifying, then `result` or `error`), `GET /health` (reports which LLM/embedding backends are reachable). Supported uploads: PDF, DOCX, PPTX, HTML.

## Web UI

`frontend/` is Vite + React + TypeScript + Tailwind (chat layout: sidebar with history and documents, centred column, composer with send/stop, numbered citations rendered from the verified `claims`). The build in `frontend/dist` is served at `/` by FastAPI (`app/api/frontend.py`, `FRONTEND_DIR`); API routes and `/docs` take precedence. The backend is stateless per question: chat history lives only in the browser's localStorage and follow-up questions are NOT resolved against earlier turns.

## Non-goals

No auth/accounts (the chat UI in `frontend/` was added at the user's request; no Streamlit), no multi-turn memory, no OCR for scanned PDFs (leave a TODO and a clear error message), no cloud deployment until all tests pass locally.

## Eval

`eval/questions.jsonl` (25 questions, 20 answerable) over `eval/corpus/`; `eval/questions_hard.jsonl` (30 adversarial questions) over `eval/corpus_hard/` (`--hard`); `eval/verifier_cases.jsonl` (20 labelled claims, `--verifier-probe`). Scoring is deterministic (no LLM judge). Results are in `eval/results/*.json` and the README table. Do not tune questions to the model; if a question or label is wrong, fix it openly and say so. 

State of the hard-set work (details and numbers in `docs/EVALUATION.md`):

- Done: the Verifier now sees filename/page/section with each chunk (fixed h03); the three label mistakes (h17, h20, h28) are corrected in `eval/build_corpus_hard.py` and the old run was rescored with `--rescore` (`local-hard-rescored.json`, 25/30, 0 hallucinations).
- Reverted: a partial-answer rule in the Answerer prompt (meant for h19). A rerun with it plus thinking off (`local-hard-fixed.json`) refused only 1 of 5 unanswerable questions (honest "not mentioned" answers returned as non-refusals, plus one near-miss on h29). The cause (prompt vs thinking off) is NOT isolated: the ablation was cut short when LM Studio was stopped, and its result was discarded.
- Gemini (`gemini-3.5-flash-lite` via the OpenAI-compatible endpoint, `.env.gemini`) ran the hard set: 26/30, 0 hallucinations, 5/5 refusals, p50 16 s (`eval/results/gemini-hard.json`). The 4 misses are over-citing only. Free tier is rate-limited, so `LLM_MAX_RPM=12` is set.
- Next: with LM Studio running, rerun the hard set with the Verifier change only, thinking off and thinking on, and compare. h15 (multi-hop) and h28 (list split across chunks) are still undiagnosed. A claim like "X is not mentioned" is accepted by the Verifier as true; consider refusing in code when the Answerer's claims only state absence.
- Never present `local-hard-fixed` as an improvement, and do not count it as thinking-off evidence: it changed three things at once.
