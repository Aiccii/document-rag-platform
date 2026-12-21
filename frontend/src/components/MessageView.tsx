// Draws one chat message. A user message is a simple bubble. A reply can be in one of four
// states: waiting (progress steps), stopped, failed (error box), or done (answer with sources).

import { useState } from "react";
import { buildAnswerView, claimsAsText, locationLabel, type Source } from "../lib/answer";
import type { AskResponse, AssistantMessage, Message, Stage } from "../types";
import { Icon } from "./icons";

// The progress steps shown while waiting, in the order the backend does them.
const STEPS: { stage: Stage; label: string }[] = [
  { stage: "planning", label: "Understanding your question" },
  { stage: "retrieving", label: "Searching your documents" },
  { stage: "answering", label: "Writing an answer from the sources" },
  { stage: "verifying", label: "Checking every claim against its sources" },
];

/** The list of steps with a tick for finished ones and a spinner for the current one. */
function Progress({ stage }: { stage?: Stage }) {
  // Which step we are on. If we do not know yet (-1), show the first one as active.
  const current = STEPS.findIndex((s) => s.stage === stage);
  return (
    <ol className="space-y-1.5 py-1" aria-live="polite" aria-label="Progress">
      {STEPS.map((s, i) => {
        const state = current === -1 ? (i === 0 ? "active" : "todo") : i < current ? "done" : i === current ? "active" : "todo";
        return (
          <li key={s.stage} className={`flex items-center gap-2 text-sm ${state === "todo" ? "text-muted/60" : state === "done" ? "text-muted" : "text-fg"}`}>
            {state === "done" ? <Icon name="check" size={15} className="text-accent" /> : state === "active" ? <Icon name="spinner" size={15} /> : <span className="size-[15px]" />}
            {s.label}
          </li>
        );
      })}
    </ol>
  );
}

/** A card in the Sources list: number, file, page, and a short quote. */
function SourceCard({ s }: { s: Source }) {
  const c = s.citation;
  return (
    <li id={`src-${s.n}`} className="rounded-xl border border-line bg-card p-3">
      <div className="flex items-center gap-2 text-sm">
        <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-hover text-xs font-medium">{s.n}</span>
        <Icon name="file" size={14} className="shrink-0 text-muted" />
        <span className="min-w-0 truncate font-medium">{c.filename}</span>
        <span className="shrink-0 text-muted">· {locationLabel(c)}</span>
      </div>
      <p className="mt-2 line-clamp-4 text-[13px] leading-5 text-muted">“{c.snippet}”</p>
    </li>
  );
}

/** The small numbered circle after a sentence, like [1]. Hover or focus it to see the source. */
function Marker({ n, sources }: { n: number; sources: Source[] }) {
  const s = sources.find((x) => x.n === n);
  if (!s) return null;
  return (
    <span className="group relative mx-0.5 inline-block align-baseline">
      <a
        href={`#src-${n}`}
        className="inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-hover px-1 text-[11px] font-medium text-muted no-underline hover:bg-accent hover:text-accent-fg"
        aria-label={`Source ${n}: ${s.citation.filename}, ${locationLabel(s.citation)}`}
      >
        {n}
      </a>
      <span className="pointer-events-none absolute bottom-full left-1/2 z-10 mb-1.5 hidden w-72 -translate-x-1/2 rounded-xl border border-line bg-card p-3 text-left text-xs leading-5 shadow-lg group-focus-within:block group-hover:block">
        <span className="block font-medium text-fg">{s.citation.filename} · {locationLabel(s.citation)}</span>
        <span className="mt-1 line-clamp-4 block text-muted">“{s.citation.snippet}”</span>
      </span>
    </span>
  );
}

/** The "Details" panel: what the system did behind the scenes (searches, dropped claims, timings). */
function Details({ r }: { r: AskResponse }) {
  const t = r.trace;
  const tokens = t.llm_calls.reduce((n, c) => n + c.prompt_tokens + c.completion_tokens, 0);
  return (
    <div className="mt-2 space-y-1.5 rounded-xl border border-line bg-card p-3 text-xs leading-5 text-muted">
      <p>Language: {t.language ?? "unknown"}{t.planner_fallback ? " (planner failed, used your question as is)" : ""}</p>
      <p>Searched for: {t.retrieval.sub_queries.map((q) => `“${q}”`).join(", ") || "nothing"}</p>
      <p>Passages found: {t.retrieval.kept} kept, {t.retrieval.dropped_below_threshold} below the similarity threshold ({t.retrieval.min_similarity})</p>
      <p>Claims dropped: {t.dropped_claims} bad citation, {t.verifier_dropped} unsupported{t.verifier_failed ? ", verifier failed (refused for safety)" : ""}</p>
      <p>Total: {(t.latency_ms / 1000).toFixed(1)} s, {tokens} tokens</p>
      <ul className="list-disc pl-4">
        {t.llm_calls.map((c, i) => (
          <li key={i}>{c.agent}: {c.model}, {c.prompt_tokens + c.completion_tokens} tokens, {(c.latency_ms / 1000).toFixed(1)} s</li>
        ))}
      </ul>
    </div>
  );
}

/** A finished answer, or the calm "not found" box when the system refused. */
function Answer({ r }: { r: AskResponse }) {
  const [copied, setCopied] = useState(false);
  const [details, setDetails] = useState(false);
  // We draw the verified claims, so every sentence has its sources next to it.
  const view = buildAnswerView(r.claims);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(claimsAsText(r.claims));
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard blocked: nothing to do */
    }
  };

  return (
    <div>
      {r.refused ? (
        <div className="flex items-start gap-3 rounded-2xl border border-line bg-hover/60 p-4">
          <Icon name="search" className="mt-0.5 shrink-0 text-muted" />
          <div>
            <p className="text-[15px] font-medium">{r.answer}</p>
            <p className="mt-1 text-sm text-muted">Nothing in the searched documents supports an answer, so none is given.</p>
          </div>
        </div>
      ) : (
        <>
          <p className="text-[15px] leading-7">
            {view.parts.map((p, i) => (
              <span key={i}>
                {p.text}
                {p.refs.map((n) => <Marker key={n} n={n} sources={view.sources} />)}{" "}
              </span>
            ))}
          </p>
          <h4 className="mb-2 mt-5 text-xs font-medium uppercase tracking-wide text-muted">Sources</h4>
          <ul className="grid gap-2 sm:grid-cols-2">{view.sources.map((s) => <SourceCard key={s.n} s={s} />)}</ul>
        </>
      )}
      <div className="mt-3 flex items-center gap-1 text-muted">
        {!r.refused && (
          <button onClick={copy} className="flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs hover:bg-hover hover:text-fg" aria-label="Copy answer">
            <Icon name={copied ? "check" : "copy"} size={14} /> {copied ? "Copied" : "Copy"}
          </button>
        )}
        <button onClick={() => setDetails((v) => !v)} className="flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs hover:bg-hover hover:text-fg" aria-expanded={details}>
          <Icon name="chevron" size={14} className={details ? "rotate-180" : ""} /> Details
        </button>
      </div>
      {details && <Details r={r} />}
    </div>
  );
}

/** Picks what to show for a reply, based on its status. */
function Assistant({ m }: { m: AssistantMessage }) {
  if (m.status === "pending") return <Progress stage={m.stage} />;
  if (m.status === "stopped") return <p className="text-sm text-muted">Stopped.</p>;
  if (m.status === "error") {
    return (
      <div className="flex items-start gap-3 rounded-2xl bg-err-bg p-4 text-err" role="alert">
        <Icon name="alert" className="mt-0.5 shrink-0" />
        <div>
          <p className="text-sm font-medium">Something went wrong</p>
          <p className="mt-1 text-sm">{m.error}</p>
        </div>
      </div>
    );
  }
  return m.response ? <Answer r={m.response} /> : null;
}

/** One message in the chat: the user's question on the right, or the system's reply on the left. */
export function MessageView({ m }: { m: Message }) {
  if (m.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-3xl bg-bubble px-4 py-2.5 text-[15px] leading-6">{m.text}</div>
      </div>
    );
  }
  return (
    <div className="flex gap-3">
      <div className="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full border border-line text-muted" aria-hidden="true">
        <Icon name="chat" size={14} />
      </div>
      <div className="min-w-0 flex-1"><Assistant m={m} /></div>
    </div>
  );
}
