# Evaluation

How the system is tested for grounding, what the numbers mean, and what has and has not been shown.

## Principles

- **Deterministic scoring, no LLM judge.** Every metric is computed by code from the stored answer, so a rerun of the scorer gives the same result.
- **Do not tune questions to the model.** If a question or label is wrong, it is corrected openly (see [Label corrections](#label-corrections)).
- **Every model call is real in these runs.** The unit tests (`tests/`) use fake models and say nothing about answer quality.

## The three test sets

| Set | Files | What it is |
|---|---|---|
| Easy | `eval/questions.jsonl` over `eval/corpus/` | 25 questions (20 answerable, 5 not) over 4 small fictional files (PDF, DOCX, PPTX, HTML), 16 chunks in total |
| Hard | `eval/questions_hard.jsonl` over `eval/corpus_hard/` | 30 adversarial questions (25 answerable, 5 not) over 7 files |
| Verifier probe | `eval/verifier_cases.jsonl` | 20 labelled claims (10 supported, 10 unsupported) sent straight to the Verifier |

The hard set is built by `eval/build_corpus_hard.py`. Its question kinds include:

- old policy versus new policy (`travel_policy_2024.pdf` against `_2025.pdf`)
- near-miss entities and numbers (Voltix 10, 100, 1000)
- exceptions and conditions
- arithmetic and dates
- false premises
- partly answerable questions
- instructions hidden in a document (prompt injection)
- cross-language questions (Dutch and English)
- a list that straddles a chunk boundary, placed by token count (a test checks it)
- questions that sound plausible but are absent, or that invite world knowledge

## Metrics

For each answerable question:

| Metric | Passes when |
|---|---|
| Retrieval hit | every gold (file, page) is among the retrieved chunks |
| Citation accuracy | the answer is not refused, cites at least one gold location, and cites nothing outside the gold set (over-citing fails) |
| Answer correct | every group of expected keywords appears in the answer (a cheap proxy, not a human judgement) |
| False refusal | the system refused although the answer exists |

For each unanswerable question: **correct refusal** (it refused). A **hallucination** is counted when an unanswerable question gets an answer, or when a `forbidden` term appears in an answer.

Also reported: errors (pipeline failures count as a miss on every metric), latency p50 and p95, tokens per question.

## How to run

```bash
cp eval/env.local.example .env.local        # edit the models and URLs
.venv/bin/python eval/run_eval.py --label local --env-file .env.local                       # easy set
.venv/bin/python eval/run_eval.py --label local-hard --env-file .env.local --hard           # hard set
.venv/bin/python eval/run_eval.py --label local --env-file .env.local --verifier-probe      # Verifier probe
.venv/bin/python eval/run_eval.py --label local --env-file .env.local --sweep 0.3,0.4,0.5   # threshold sweep
```

Other options:

- `--ids h02,h16`: run only these questions.
- `--limit N`: run the first N questions.
- `--rescore LABEL --hard --env-file .env.local`: score the stored answers of a run again against the current question file, with no model calls. It writes `LABEL-rescored.json` and leaves the original untouched.
- `--readme`: write the results table into the README.

Results are stored in `eval/results/*.json`, one file per run, with every answer, the retrieved and cited locations, and the latency.

## Results

The first four rows use a local model: chat through LM Studio (`qwen3.8-9b-distill`, a third-party Qwen3.8 9B distill, Q4_K_M), embeddings through Ollama (`bge-m3`), `MIN_SIMILARITY=0.35`, `TOP_K=6`, on a 16 GB Apple Silicon laptop. One run per row, so small differences are noise.

| Run | Thinking | Hit | Citation | Correct | Correct refusals | False refusals | Hallucinations | p50 / p95 |
|---|---|---|---|---|---|---|---|---|
| Easy (`local`) | on | 100% | 100% | 100% | 5/5 | 0/20 | 0 | 34 s / 50 s |
| Hard, as first scored (`local-hard`) | on | 96% | 80% | 88% | 5/5 | 2/25 | 1 (a scoring error) | 60 s / 200 s |
| Hard, corrected labels (`local-hard-rescored`) | on | 96% | 84% | 84% | 5/5 | 2/25 | 0 | 60 s / 200 s |
| Hard, after code changes (`local-hard-fixed`) | **off** | 92% | 76% | 88% | **1/5** | 0/25 | **4** | 45 s / 131 s |
| Hard, Gemini (`gemini-hard`), Verifier change only | n/a | 100% | 84% | 100% | 5/5 | 0/25 | 0 | 16 s / 29 s |

The Verifier probe (`local`, thinking on): **10 of 10 unsupported claims caught, 0 of 10 supported claims wrongly dropped.** With 20 claims, one miss moves a rate by 10 points, so treat this as a sanity check.

Threshold sweep on the easy corpus (retrieval only): the hit rate stays at 100% up to `MIN_SIMILARITY=0.50` and falls to 90% at 0.55. At 0.35 the threshold alone blocks none of the 5 unanswerable questions, and at 0.50 it blocks 3. The default stays at 0.35 because 16 chunks are too few to tune on.

### Side by side: Qwen thinking on, Qwen thinking off, Gemini

Same 30 hard questions, same scoring (corrected labels). The thinking-off column is **not a clean comparison**: that run also had the Verifier change and the partial-answer prompt rule (since reverted), and one call failed with a 400. Treat the gap between the two Qwen columns as "thinking off plus those changes", not "thinking off" alone.

| | Qwen, thinking on (`local-hard-rescored`) | Qwen, thinking off + changes (`local-hard-fixed`) | Gemini Flash Lite (`gemini-hard`) |
|---|---|---|---|
| Questions passed | 25 / 30 | 19 / 30 | 26 / 30 |
| Retrieval hit | 96% | 92% | 100% |
| Citation accuracy | 84% | 76% | 84% |
| Answer correct | 84% | 88% | 100% |
| Unanswerable refused | 5 / 5 | **1 / 5** | 5 / 5 |
| False refusals | 2 / 25 | 0 / 25 | 0 / 25 |
| Hallucinations | 0 | 4 | 0 |
| Errors | 0 | 1 | 0 |
| Time per question, p50 / p95 | 60 s / 200 s | 45 s / 131 s | 16 s / 29 s |

Question by question (pass = right place found, cited correctly, right words in the answer; refused = correctly refused):

| Q | Kind | Qwen on | Qwen off | Gemini |
|---|---|---|---|---|
| h01 | superseded | pass | pass | fail: citation |
| h02 | superseded | pass | ERROR | pass |
| h03 | superseded-multi | REFUSED | pass | pass |
| h04 | two-thresholds | pass | fail: citation | pass |
| h05 | near-miss-entity | pass | fail: citation | pass |
| h06 | near-miss-entity | refused | ANSWERED | refused |
| h14 | arithmetic | pass | fail: citation | pass |
| h15 | arithmetic-dates | fail: retrieval+answer | fail: retrieval+answer | pass |
| h16 | false-premise | refused | ANSWERED | refused |
| h18 | false-premise | refused | ANSWERED | refused |
| h19 | partial | REFUSED | fail: citation | fail: citation |
| h20 | partial | pass | pass | fail: citation |
| h27 | boundary-list | fail: citation | pass | pass |
| h28 | boundary-caps | fail: citation+answer | fail: citation+answer | fail: citation |
| h29 | absent | refused | ANSWERED | refused |

The other 15 questions (h07 to h13, h17, h21 to h26, h30) are the same in all three columns: pass, or refused where refusing was right. Capital REFUSED means a false refusal of an answerable question; ANSWERED means an unanswerable question was answered.

What this does and does not show:

- **Speed:** thinking off is faster. On the live server one question dropped from about 58 s to about 13 s, and the hard run's median fell from 60 s to 45 s even though memory pressure made the machine slower that day. The two runs are not under equal conditions, so the exact ratio is uncertain.
- **Accuracy cost: not measured.** The thinking-off run was worse on refusals (4 unanswerable questions answered) and on citation. I could not tell whether thinking off, the partial-answer prompt rule, or both caused it, and the run to separate them was cut short. To settle it, the hard set has to run on Qwen once more with thinking off and the original prompt.
- **Easy set and Verifier probe:** only measured with thinking on (100% on the easy set, 10 of 10 on the probe). The thinking-off runs were stopped before they finished, and Gemini has not run them yet.
- **Gemini** is a different and stronger model, so its column says little about the pipeline. Its 4 misses are over-citing only.

### What the hard set showed (thinking on, corrected labels)

The pipeline never invented a fact. Of the 5 failures, none was a hallucination:

| Question | Problem | Cause |
|---|---|---|
| h03 | A correct answer was dropped | The Verifier saw chunk text but not the file name, so it could not see that "2025" came from `travel_policy_2025.pdf` |
| h19 | No answer to a half-answerable question | The Answerer returned no claims at all |
| h15 | Wrong answer | Needs two pages (incident date and report date), and retrieval did not bring both |
| h28 | Incomplete list | The internet and phone caps sit in a second chunk. Cause not yet diagnosed |
| h27 | Right answer, over-cited | Cited more than the gold location |

### Changes made after the hard run, and what happened

1. **The Verifier now sees each chunk's file name, page and section** (`app/agents/verifier.py`, `app/prompts/verifier.md`). In the later run h03 passed, so this fix worked on its target question.
2. **A rule in the Answerer prompt to answer the supported part of a partly answerable question.** It was written for h19 and **is not in the code now**. See below.
3. **Three label corrections** (see next section).

The rerun with changes 1 and 2 (`local-hard-fixed`) was **worse on grounding**: only 1 of 5 unanswerable questions was refused. Reading the answers:

- h06, h16 and h18 answered with honest sentences such as "the price of the Voltix 100 is not mentioned in the documents". Nothing was invented, but the system should have returned the refusal, not an answer. The "not mentioned" sentence was written as a cited claim and the Verifier accepted it as true.
- h29 ("working from abroad") was answered with the remote-work policy, which is a different question. This is a real near-miss error.
- h04, h05 and h14 had correct answers but an extra cited page, so they failed the strict citation score.
- h02 failed with an HTTP 400 from LM Studio.

**What is not known.** That run changed three things at once: the Answerer prompt, the Verifier context, and **thinking turned off** (done for speed, see below). I could not tell which one caused the regression. An ablation with the original Answerer prompt was started but LM Studio was stopped partway through, so every later call failed and the result was discarded. **The partial-answer prompt rule has no evidence behind it, so it was reverted.** The Verifier context change was kept.

The next valid step is to rerun the hard set with the Verifier change only, once with thinking off and once with thinking on, and compare.

### Gemini run

`gemini-hard` ran the same 30 questions on Google's `gemini-3.5-flash-lite` (chat) and `gemini-embedding-2` (embeddings), with the Verifier change from above and the original Answerer prompt. It was paced at 12 requests per minute to stay under the free-tier limit. Result: **26 of 30 pass, 0 errors, 0 hallucinations, all 5 unanswerable questions refused, retrieval hit 100%, every answer correct (100%)**, p50 16 s and p95 29 s per question.

The four that did not pass (h01, h19, h20, h28) all have a correct answer and fail only the strict citation rule, because the answer also cited a second page:

- h01 and h19: the answer states both the old (2024) and new (2025) hotel limit and cites both policy files. The question was about the current limit, so citing the 2024 page is extra, though it is where the old number comes from.
- h20: it cited page 2 of the incident report as well as page 1.
- h28: it listed hotel and meal limits from the travel policy as well as the handbook caps. The handbook items (60, 25 and 20 euros) are all there.

How to read this against the local rows: it is a different, much stronger model, so it says little about the pipeline itself. h03, h15 and h27 passed here, where they had failed locally. That fits the Verifier fix (h03), but one run on one model cannot separate the fix from the model. Single run, no repeats.

### Speed: thinking off

On the live server one question dropped from about 58 s to about 13 s when `LLM_REASONING_EFFORT=none` was set, because the hidden reasoning tokens disappeared (planner 110 to 23 tokens, verifier 101 to 41). The accuracy cost has not been measured cleanly. The one full thinking-off hard run is confounded with the prompt change above. The thinking-off runs on the easy set and the Verifier probe were started and stopped before finishing, so there are no thinking-off numbers for them.

Latency in these runs is dominated by memory pressure on a 16 GB laptop (heavy swap), not by the pipeline: retrieval takes under a second.

## Label corrections

Three scoring mistakes in the hard set were found by reading the answers. They were fixed in `eval/build_corpus_hard.py`, and the old run was scored again (`--rescore`) so the effect is visible:

| Question | Mistake | Fix | Effect on the old run |
|---|---|---|---|
| h17 | The gold set missed the handbook chunk that also supports the answer | Added `hr_handbook_long.docx`, section "Expenses and Reimbursement" | citation: fail to pass |
| h20 | The forbidden term "driver was" matched an honest refusal sentence | Replaced with terms that only match a named driver ("driver named", "driven by", ...) | hallucination flag removed |
| h28 | Expected "25" and "20" also matched "2025" and "200" | Expected "25 euros per month" and "20 euros per month" | correct: pass to fail (the answer really was incomplete) |

Net effect on the original thinking-on run: 23 of 30 becomes 25 of 30 passing, hallucinations 1 becomes 0, citation accuracy 80% becomes 84%, answer correctness 88% becomes 84%. The original result file is kept unchanged next to the rescored copy.

## Known gaps

- One local model and one hosted model (Gemini Flash Lite) have been tested. An OpenAI run has not been done.
- One run per configuration, no repeats, so run-to-run noise is unmeasured.
- The corpora are small and fictional. Retrieval is easy, and results do not show how it scales.
- The Verifier probe has 20 claims.
- Keyword scoring can pass a wrong answer that happens to contain the keywords, and fail a right answer worded differently. The passing hard-set answers were read by hand once.
