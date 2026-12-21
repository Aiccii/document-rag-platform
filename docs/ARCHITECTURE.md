# Architecture

A guide for someone who has never seen this code. Read it top to bottom once, then use the
[file map](#file-map) to find things.

## The one idea

The system may only say what the uploaded documents say. "Don't make things up" is not left to a prompt.
Code enforces it at three points:

1. **Retrieval gate.** Chunks below a similarity threshold (`MIN_SIMILARITY`) are thrown away. If nothing is left, the
   answer is the refusal "I can't find this in your documents." No LLM is called.
2. **Citation check.** Every claim in the answer must cite chunk ids. A cited id that was not actually retrieved is dropped.
3. **Verifier.** A second LLM call checks each remaining claim against the chunks it cites. Unsupported claims are
   dropped. If none survive, the answer is a refusal. If the Verifier's own output is unusable twice, the answer is also a
   refusal (it fails closed).

## Two flows

### Ingestion (upload) has no LLM

```
file bytes -> parse -> clean -> chunk (tokens, with overlap) -> embed -> store in ChromaDB
```

- `parsers.py` turns a file into *segments*: a PDF page, a PPTX slide (with notes and tables), or a DOCX/HTML section
  (split at headings). Scanned PDFs are rejected with a clear error (no OCR yet).
- `chunker.py` cuts each segment into about 600-token chunks with 80 tokens of overlap. A chunk never crosses a segment
  boundary.
- `pipeline.py` embeds in batches and stores. The document id is the SHA-256 of the file bytes, so uploading the same file
  again replaces it instead of duplicating it.
- Each chunk carries metadata: `doc_id, filename, page_or_slide, section, chunk_index`.
- `vectorstore.py` keeps **one Chroma collection per embedding model** (`docs__{embed_model}`), because vectors from
  different models cannot be compared.

### Asking a question

```
question
  |
  v
Planner (LLM)     detects language (nl/en), splits the question into up to 4 sub-queries
  |                (if it fails, the raw question is used)
  v
Retriever (no LLM) embeds each sub-query, takes TOP_K nearest chunks, drops those below MIN_SIMILARITY
  |                 nothing left -> refusal, stop here
  v
Answerer (LLM)    writes the answer as claims, each with the chunk ids that support it
  |
  v
Verifier          (a) code: every cited chunk id must have been retrieved
  |                (b) LLM: is each claim supported by the chunks it cites? (it sees file name, page and text)
  v
response          answer + claims + citations (file, page, snippet) + refused flag + trace
```

`app/agents/orchestrator.py` runs this sequence. It also reports progress (planning, retrieving, answering, verifying)
for the streaming endpoint. The backend is **stateless per question**: there is no memory of earlier turns.

## Rules that span several files

- **One LLM seam.** Every chat and embedding call goes through `app/llm/client.py` (`chat()`, `embed()`). Nothing else
  imports an SDK. It logs agent name, model, tokens and latency for each call. Ollama, LM Studio, OpenAI and Azure are all
  reached through the OpenAI Python SDK, selected only by config.
- **Structured agent output.** Each agent returns JSON that a Pydantic model in `app/schemas.py` validates. `run_json_agent`
  in `app/agents/base.py` retries once on invalid JSON, then raises `AgentOutputError`.
- **JSON mode** (`LLM_JSON_MODE`): `json_object` (OpenAI, Ollama), `json_schema` (LM Studio, which rejects
  `json_object`), or `off`.
- **Thinking off** (`LLM_REASONING_EFFORT=none`): sent as `reasoning_effort` so reasoning models skip long hidden
  thinking. Measured on the local model: about 58 s per question down to about 13 s.
- **Config.** All settings come from environment variables through `app/config.py` (pydantic-settings). Nothing is
  hard-coded. Prompts are plain files in `app/prompts/`, one per agent.
- **Types.** Type hints everywhere, and a Pydantic model for every request, response and agent output.

## File map

| Path | What it is |
|---|---|
| `app/main.py` | Builds the FastAPI app, mounts routes, then the built UI last |
| `app/config.py` | `Settings`: every env var, with validation |
| `app/schemas.py` | Every Pydantic model (requests, responses, agent outputs, trace) |
| `app/api/routes.py` | `/health`, `/documents`, `/ask`, `/ask/stream` |
| `app/api/frontend.py` | Serves `frontend/dist` at `/` (API routes and `/docs` win) |
| `app/llm/client.py` | The single LLM and embedding seam |
| `app/ingestion/` | `parsers.py`, `chunker.py`, `pipeline.py` |
| `app/store/vectorstore.py` | ChromaDB add, delete, list, query |
| `app/agents/` | `planner`, `retriever`, `answerer`, `verifier`, `orchestrator`, shared `base` |
| `app/prompts/` | `planner.md`, `answerer.md`, `verifier.md` |
| `frontend/` | The chat UI (Vite, React, TypeScript, Tailwind), with its own tests |
| `tests/` | Backend tests. All model calls are fakes (`tests/fakes.py`) |
| `eval/` | Evaluation sets, scoring, runner, results. See [EVALUATION.md](EVALUATION.md) |
| `Dockerfile`, `docker-compose.yml` | Container build, plus an Ollama service for local models |
| `CLAUDE.md` | Notes for AI coding assistants working in this repo |

## API

| Endpoint | Purpose |
|---|---|
| `POST /documents` | Upload a PDF, DOCX, PPTX or HTML file (multipart) |
| `GET /documents` | List uploaded documents |
| `DELETE /documents/{doc_id}` | Remove a document and its chunks |
| `POST /ask` | `{question, doc_ids?}` returns `{answer, claims, citations, refused, trace}` |
| `POST /ask/stream` | Same, as server-sent events: `stage` events, then `result` or `error` |
| `GET /health` | Which LLM and embedding backends are reachable |

Interactive docs: `/docs` when the server is running.

## Web UI

`frontend/src` is a chat layout: `App.tsx` holds state, `components/` has the sidebar, message view, composer and empty
state, `lib/` has the SSE parser, answer-to-citation rendering and localStorage history, `api.ts` talks to the backend.
Chat history lives only in the browser.

## Where to change things

| I want to... | Go to |
|---|---|
| Change how strict grounding is | `MIN_SIMILARITY` in `.env`; `app/prompts/verifier.md` |
| Change how documents are cut up | `CHUNK_TOKENS`, `CHUNK_OVERLAP`; `app/ingestion/chunker.py` |
| Support a new file type | `app/ingestion/parsers.py` (return segments) and `SUPPORTED_EXTENSIONS` in the same file |
| Change an agent's behaviour | its prompt in `app/prompts/`, then its file in `app/agents/` |
| Use another model or provider | `.env` only (see the README) |
| Add an evaluation question | `eval/build_corpus_hard.py` (hard set) or `eval/questions.jsonl` |
