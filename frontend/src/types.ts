// The shapes of the data the page works with.
// Most of these copy the backend's models in app/schemas.py, but only the fields the page needs.
// If the backend changes a field, change it here too, or the page will read the wrong thing.

// A source: which file, which page, and a short preview of the text.
export interface Citation {
  filename: string;
  page: number; // page (PDF), slide (PPTX) or section index (DOCX/HTML)
  section: string;
  snippet: string;
}

// One sentence of the answer, with the sources that back it up.
export interface CitedClaim {
  text: string;
  citations: Citation[];
}

// The cost of one model call (tokens used and time taken).
export interface LLMUsage {
  agent: string;
  model: string;
  prompt_tokens: number;
  completion_tokens: number;
  latency_ms: number;
}

// What happened behind the scenes. We show it in the "Details" panel.
export interface AskTrace {
  retrieval: {
    sub_queries: string[];
    candidates: number;
    dropped_below_threshold: number;
    kept: number;
    min_similarity: number;
    latency_ms: number;
  };
  llm_calls: LLMUsage[];
  language: string | null;
  planner_fallback: boolean;
  dropped_claims: number;
  verifier_dropped: number;
  verifier_failed: boolean;
  latency_ms: number;
}

// The full reply to a question. refused is true when the documents have no answer.
export interface AskResponse {
  answer: string;
  claims: CitedClaim[];
  citations: Citation[];
  refused: boolean;
  trace: AskTrace;
}

// An uploaded document.
export interface DocumentInfo {
  doc_id: string;
  filename: string;
  chunks: number;
  pages: number;
}

// The steps the backend goes through, in order. We show the current one while waiting.
export type Stage = "planning" | "retrieving" | "answering" | "verifying";

// A chat message is either something the user typed or a reply from the system.
export type UserMessage = { id: string; role: "user"; text: string };
export type AssistantMessage = {
  id: string;
  role: "assistant";
  status: "pending" | "done" | "error" | "stopped";
  stage?: Stage;
  response?: AskResponse;
  error?: string;
};
export type Message = UserMessage | AssistantMessage;

// One chat in the sidebar: a title and its list of messages.
export interface Conversation {
  id: string;
  title: string;
  createdAt: number;
  messages: Message[];
}
