# Document RAG Platform

Upload documents (PDF, DOCX, PPTX, HTML), ask questions, and get answers **only from those documents**, with a citation (file and page or slide) for every claim. If the answer isn't in the documents, it says "I can't find this in your documents" instead of guessing.

Grounding is enforced in code, not left to a prompt: a similarity threshold, a citation check, and a second LLM pass (the Verifier) that drops any claim the cited text doesn't support. One config setting switches between local models (Ollama, LM Studio) and APIs (OpenAI, Azure).

![The same question asked in two windows: Qwen 9B running locally (left) and Gemini Flash Lite through an API (right)](docs/demo.gif)

*The same app and the same document in two windows. Left: Qwen 9B running on a laptop. Right: Gemini Flash Lite through an API. Only a setting differs.*

## Contents

1. [Quick start](#quick-start)
2. [How it works](#how-it-works)
3. [Using it](#using-it)
4. [Configuration](#configuration)
5. [Project layout](#project-layout)
6. [Evaluation and results](#evaluation-and-results)
7. [Limitations](#limitations)
8. [Where to read next](#where-to-read-next)

## Quick start

You need Python 3.11 or newer and either a local model server (Ollama or LM Studio) or an OpenAI key. Node 22 is only needed to rebuild the web UI.

**Option A: run from source (this path is tested)**

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # then edit it: see Configuration
uvicorn app.main:app --port 8000
```

Open http://localhost:8000/ for the chat UI, or http://localhost:8000/docs for the raw API. The UI is served from `frontend/dist`. Build it once with `cd frontend && npm install && npm run build`.

**Option B: Docker**

```bash
cp .env.example .env
docker compose up --build       # starts the app plus an Ollama server and pulls the models in .env
```

> Docker was tested once, on a Mac, with two tiny models (`llama3.2:1b` and `all-minilm`) instead of the default `llama3.1:8b`: the image builds, the models are pulled, `/health` reports both backends reachable, the web page loads, a PDF uploads and is indexed, and an unanswerable question is refused. The 1B model was too small to write a valid answer, so answer quality in Docker has not been checked. Docker on a Mac has no GPU access, so an 8B model is slow there. For a quick start on a Mac, use Option A with LM Studio or Ollama running on the host.

Check that it works:

```bash
curl localhost:8000/health      # shows which LLM and embedding backends are reachable
```

## How it works

```mermaid
flowchart LR
    Q[Question] --> P[Planner<br/>LLM]
    P --> R[Retriever<br/>no LLM]
    R -->|nothing similar enough| X[Refusal]
    R --> A[Answerer<br/>LLM]
    A --> V[Verifier<br/>code + LLM]
    V -->|every claim supported| OK[Answer with citations]
    V -->|no claim survives| X
    D[(ChromaDB<br/>chunks + embeddings)] --> R
    U[Upload: PDF, DOCX, PPTX, HTML] --> I[Parse, clean, chunk, embed]
    I --> D
```

In short: `question -> Planner -> Retriever -> Answerer -> Verifier -> answer + citations (or a refusal)`.

- **Planner** detects the language (Dutch or English) and splits a multi-part question into sub-queries.
- **Retriever** finds the nearest chunks in ChromaDB and discards anything under `MIN_SIMILARITY`. If nothing is left, it refuses without calling a model.
- **Answerer** writes the answer as claims, each tied to the chunk ids that support it.
- **Verifier** checks that cited chunks were really retrieved, then asks an LLM whether each claim is supported. Unsupported claims are dropped. If none survive, or the Verifier itself fails, the answer is a refusal.

Uploads go through a separate pipeline with no LLM: parse, clean, cut into overlapping token chunks, embed, store. Details, rules and a file map are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Using it

**Web UI** (http://localhost:8000/):

- Upload with the paperclip, the sidebar, or by dragging files onto the window.
- Tick documents in the sidebar to search only those.
- Citations appear as numbered markers. Hover for a preview, or open the Sources list.
- History is stored in your browser only.

**API**:

```bash
curl -F "file=@policy.pdf" localhost:8000/documents
curl -X POST localhost:8000/ask -H 'Content-Type: application/json' \
     -d '{"question": "How many vacation days do I get?"}'
```

The response holds `answer`, `claims`, `citations` (file, page, snippet), `refused` and a `trace` of what each stage did. `POST /ask/stream` returns the same as server-sent events with progress. The full list is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#api).

## Configuration

Everything comes from environment variables (`.env`, template in `.env.example`). Nothing is hard-coded. The settings you will touch most:

| Variable | Meaning |
|---|---|
| `LLM_PROVIDER` | `ollama`, `openai` or `azure`. LM Studio is used as `ollama` with its own URL |
| `LLM_BASE_URL`, `LLM_API_KEY` | Where the chat model is served |
| `PLANNER_MODEL`, `ANSWER_MODEL`, `VERIFIER_MODEL` | One model name per agent |
| `EMBED_PROVIDER`, `EMBED_BASE_URL`, `EMBED_MODEL` | Embedding backend and model |
| `MIN_SIMILARITY`, `TOP_K` | How strict and how wide retrieval is |
| `CHUNK_TOKENS`, `CHUNK_OVERLAP` | How documents are cut up |
| `LLM_JSON_MODE` | `json_object` (OpenAI, Ollama), `json_schema` (LM Studio), `off` |
| `LLM_MAX_RPM`, `EMBED_MAX_RPM` | Client-side request budget (0 = none). Calls are spaced evenly; a 429 is retried after the server's delay |
| `LLM_REASONING_EFFORT` | Set `none` to turn off hidden "thinking" on reasoning models (much faster) |

**Switch to OpenAI:** edit `.env` only: `LLM_PROVIDER=openai`, `LLM_BASE_URL=https://api.openai.com/v1`, `LLM_API_KEY=...`, the model names, and the `EMBED_*` equivalents. For Azure set `LLM_PROVIDER=azure`, `AZURE_ENDPOINT` and `AZURE_API_VERSION`. The model names are then deployment names. No code changes.

**Switch to Gemini (Google AI Studio):** copy `eval/env.gemini.example` to `.env.gemini`, paste your key, and set the model codes shown in AI Studio's model picker. It uses Gemini's OpenAI-compatible endpoint, so no code changes. Free-tier limits are per model and change, so read your own rate-limit page. At the time of writing a Flash Lite model allowed 15 requests per minute and 500 per day, and the regular Flash models only 20 per day, which is about 6 questions. A question costs 3 chat calls (Planner, Answerer, Verifier) and about 1 embedding call, so 500 per day is roughly 160 questions. Set `LLM_MAX_RPM` a little under your per-minute limit. Repeated texts are embedded once (`EMBED_CACHE_SIZE`).

**Embeddings:** each embedding model gets its own ChromaDB collection (`docs__{embed_model}`). After changing `EMBED_MODEL`, upload your documents again.

## Project layout

```
app/          backend: api/, agents/, ingestion/, store/, llm/, prompts/, config.py, schemas.py
frontend/     chat UI (Vite, React, TypeScript, Tailwind)
tests/        backend tests, all with fake models (no network)
eval/         evaluation question sets, corpora, scoring, runner, stored results
docs/         ARCHITECTURE.md, EVALUATION.md
```

Run the tests:

```bash
.venv/bin/pytest -q                           # backend
cd frontend && npm test && npm run build      # UI tests, type-check, production build
```

## Evaluation and results

Scoring is deterministic (no LLM judge): was the right page retrieved, is the citation on a correct page, are the expected keywords in the answer, were unanswerable questions refused. There is an easy set (25 questions), a hard adversarial set (30 questions), and a Verifier probe (20 labelled claims). How they work, how to run them and what every number means is in [docs/EVALUATION.md](docs/EVALUATION.md).

<!-- eval:start -->
| Backend | Models (planner / answer / verifier / embed) | Retrieval hit | Citation accuracy | Answer correct | Correct refusals | False refusals | Hallucinations | Verifier catches | Verifier false drops | p50 / p95 latency |
|---|---|---|---|---|---|---|---|---|---|---|
| gemini-hard | gemini-3.5-flash-lite / gemini-3.5-flash-lite / gemini-3.5-flash-lite / gemini-embedding-2 | 100% | 84% | 100% | 100% | 0% | 0/30 | n/a | n/a | 16.07s / 28.82s |
| local-hard-fixed | qwen3.8-9b-distill / qwen3.8-9b-distill / qwen3.8-9b-distill / bge-m3 | 92% | 76% | 88% | 20% | 0% | 4/30 | n/a | n/a | 45.2s / 130.91s |
| local-hard-rescored | qwen3.8-9b-distill / qwen3.8-9b-distill / qwen3.8-9b-distill / bge-m3 | 96% | 84% | 84% | 100% | 8% | 0/30 | n/a | n/a | 60.26s / 199.71s |
| local-hard | qwen3.8-9b-distill / qwen3.8-9b-distill / qwen3.8-9b-distill / bge-m3 | 96% | 80% | 88% | 100% | 8% | 1/30 | n/a | n/a | 60.26s / 199.71s |
| local | qwen3.8-9b-distill / qwen3.8-9b-distill / qwen3.8-9b-distill / bge-m3 | 100% | 100% | 100% | 100% | 0% | 0/25 | 10/10 | 0/10 | 33.95s / 50.12s |
<!-- eval:end -->

A question-by-question comparison of the two Qwen runs (thinking on and off) and Gemini is in [docs/EVALUATION.md](docs/EVALUATION.md#side-by-side-qwen-thinking-on-qwen-thinking-off-gemini).

Row names: `local` is the easy set; `local-hard` is the hard set as first scored; `local-hard-rescored` is the same answers scored again after three label mistakes were corrected; `local-hard-fixed` is a later run with code changes **and** thinking turned off, and it was **worse** on refusals (1 of 5). `gemini-hard` is the hard set on Gemini Flash Lite. The cause is not yet isolated. See [docs/EVALUATION.md](docs/EVALUATION.md#changes-made-after-the-hard-run-and-what-happened).

Headline findings are in [docs/EVALUATION.md](docs/EVALUATION.md#results). Local runs use a 9B Qwen distill in LM Studio with `bge-m3` embeddings on a 16 GB laptop. The Gemini run uses `gemini-3.5-flash-lite` and `gemini-embedding-2`. A hosted run on Gemini Flash Lite passed 26 of 30 hard questions with no hallucinations. An OpenAI run has not been done yet.

## Limitations

- **No memory between questions.** Each question is answered alone, so a follow-up like "and for 2024?" is not understood. The UI keeps history, but only for display.
- **No OCR.** Scanned PDFs are rejected with a clear error.
- **Small evaluation.** The easy corpus has 16 chunks and the hard set 30 questions. Numbers show the pipeline works. They are not production accuracy.
- **The Verifier is an LLM.** It can misjudge a claim. It was tested on only 20 labelled claims.
- **Partial answers hide the gap.** When only part of a question is answerable, the answer covers that part and does not say what was left out.
- **Local models are slow on small machines.** With a 9B model on 16 GB of RAM, one question took 13 s at best and over a minute when memory was tight. An API model is faster.
- **No authentication, one shared document store.** This is a demo, not a multi-user service.
- **Docker:** tested only with tiny models (see Quick start). An 8B model in Docker is untested and slow on a Mac.

## Where to read next

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): the flow, the rules, a file map, and where to change things.
- [docs/EVALUATION.md](docs/EVALUATION.md): the test sets, the scoring, the results, and what failed.
- `CLAUDE.md`: working notes for AI coding assistants in this repo.
