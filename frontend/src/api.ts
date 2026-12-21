// All the calls from the page to the backend. Nothing else in the UI uses fetch directly.

import { parseSSE } from "./lib/sse";
import type { AskResponse, DocumentInfo, Stage } from "./types";

// The reply of the backend's /health check.
export interface Health {
  status: string;
  backends: { role: string; provider: string; models: string[]; reachable: boolean; error: string | null }[];
}

/** Ask the backend if it is running and can reach its models. */
export async function getHealth(): Promise<Health> {
  const res = await fetch("/health");
  if (!res.ok) throw await failure(res);
  return (await res.json()) as Health;
}

/** Turn a failed response into an Error with a readable message (the backend's own message if it sent one). */
async function failure(res: Response): Promise<Error> {
  try {
    const body = (await res.json()) as { detail?: unknown };
    if (typeof body.detail === "string") return new Error(body.detail);
  } catch {
    /* not JSON */
  }
  return new Error(`Request failed (${res.status})`);
}

/** Get the list of uploaded documents. */
export async function listDocuments(): Promise<DocumentInfo[]> {
  const res = await fetch("/documents");
  if (!res.ok) throw await failure(res);
  return (await res.json()) as DocumentInfo[];
}

/** Upload one file. The backend reads it and makes it searchable. */
export async function uploadDocument(file: File): Promise<DocumentInfo> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch("/documents", { method: "POST", body: form });
  if (!res.ok) throw await failure(res);
  return (await res.json()) as DocumentInfo;
}

/** Delete a document and everything stored from it. */
export async function deleteDocument(docId: string): Promise<void> {
  const res = await fetch(`/documents/${encodeURIComponent(docId)}`, { method: "DELETE" });
  if (!res.ok) throw await failure(res);
}

/** Ask a question. `onStage` is called as each step starts, so the page can show progress.
 * Returns the final answer. `signal` lets the caller cancel the request (the Stop button). */
export async function askStream(
  question: string,
  docIds: string[],
  onStage: (stage: Stage) => void,
  signal: AbortSignal,
): Promise<AskResponse> {
  const res = await fetch("/ask/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, doc_ids: docIds.length > 0 ? docIds : null }),
    signal,
  });
  if (!res.ok || !res.body) throw await failure(res);

  // The backend sends a stream of small messages. We read it piece by piece, because a piece can end
  // in the middle of a message. Unfinished text is kept in `buffer` until the rest arrives.
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const { events, rest } = parseSSE(buffer);
    buffer = rest;
    for (const ev of events) {
      const data = JSON.parse(ev.data) as Record<string, unknown>;
      if (ev.event === "stage") onStage(data.stage as Stage);
      else if (ev.event === "result") return data as unknown as AskResponse;
      else if (ev.event === "error") throw new Error(String(data.detail ?? "The request failed."));
    }
  }
  throw new Error("The connection closed before an answer arrived.");
}
