// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { MessageView } from "./components/MessageView";
import type { AskResponse, AssistantMessage, DocumentInfo } from "./types";

vi.mock("./api", () => ({
  listDocuments: vi.fn(),
  getHealth: vi.fn(),
  uploadDocument: vi.fn(),
  deleteDocument: vi.fn(),
  askStream: vi.fn(),
}));
import * as api from "./api";

const trace: AskResponse["trace"] = {
  retrieval: { sub_queries: ["vacation days"], candidates: 4, dropped_below_threshold: 1, kept: 3, min_similarity: 0.35, latency_ms: 5 },
  llm_calls: [{ agent: "answerer", model: "m", prompt_tokens: 10, completion_tokens: 5, latency_ms: 1000 }],
  language: "en", planner_fallback: false, dropped_claims: 0, verifier_dropped: 0, verifier_failed: false, latency_ms: 2500,
};
const cit = (filename: string, page: number, snippet: string) => ({ filename, page, section: "", snippet });
const answered: AskResponse = {
  answer: "x", refused: false, trace,
  citations: [cit("handbook.pdf", 1, "Full-time employees receive 25 vacation days.")],
  claims: [
    { text: "Full-time employees get 25 vacation days.", citations: [cit("handbook.pdf", 1, "Full-time employees receive 25 vacation days.")] },
    { text: "Five unused days carry over.", citations: [cit("handbook.pdf", 1, "Full-time employees receive 25 vacation days."), cit("faq.html", 2, "Carry-over is limited to 5 days.")] },
  ],
};
const refused: AskResponse = { answer: "I can't find this in your documents.", claims: [], citations: [], refused: true, trace };
const doc: DocumentInfo = { doc_id: "d1", filename: "handbook.pdf", chunks: 4, pages: 4 };

beforeEach(() => {
  localStorage.clear();
  Element.prototype.scrollTo = () => {}; // not implemented in jsdom
  vi.mocked(api.listDocuments).mockResolvedValue([]);
  vi.mocked(api.getHealth).mockResolvedValue({ status: "ok", backends: [{ role: "chat", provider: "x", models: ["qwen-test"], reachable: true, error: null }] });
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

const assistant = (patch: Partial<AssistantMessage>): AssistantMessage => ({ id: "a", role: "assistant", status: "done", ...patch });

describe("MessageView", () => {
  it("renders claims with numbered, de-duplicated source markers and a sources list", () => {
    render(<MessageView m={assistant({ response: answered })} />);
    expect(screen.getByText(/Full-time employees get 25 vacation days\./)).toBeTruthy();
    expect(screen.getAllByRole("link", { name: /Source 1: handbook.pdf, page 1/ })).toHaveLength(2); // used by both claims
    expect(screen.getByRole("link", { name: /Source 2: faq.html, section 2/ })).toBeTruthy();
    const list = screen.getByText("Sources").nextElementSibling as HTMLElement;
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
  });

  it("shows a refusal as a calm notice with the server's wording, not as an error", () => {
    render(<MessageView m={assistant({ response: refused })} />);
    expect(screen.getByText("I can't find this in your documents.")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText("Sources")).toBeNull();
  });

  it("shows progress steps while pending, an alert on error, and a stopped note", () => {
    const { rerender } = render(<MessageView m={assistant({ status: "pending", stage: "retrieving" })} />);
    expect(screen.getByText("Searching your documents")).toBeTruthy();
    rerender(<MessageView m={assistant({ status: "error", error: "model offline" })} />);
    expect(screen.getByRole("alert").textContent).toContain("model offline");
    rerender(<MessageView m={assistant({ status: "stopped" })} />);
    expect(screen.getByText("Stopped.")).toBeTruthy();
  });

  it("reveals the trace under Details", () => {
    render(<MessageView m={assistant({ response: answered })} />);
    expect(screen.queryByText(/Passages found/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Details/ }));
    expect(screen.getByText(/Passages found: 3 kept, 1 below/)).toBeTruthy();
  });
});

describe("App", () => {
  it("asks for an upload when there are no documents, and shows the model name", async () => {
    render(<App />);
    expect(screen.getByText("What would you like to know?")).toBeTruthy();
    expect(screen.getByText(/Upload documents to start/)).toBeTruthy();
    await waitFor(() => expect(screen.getByText("qwen-test")).toBeTruthy());
  });

  it("sends with Enter, streams stages, then shows the cited answer and a history entry", async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([doc]);
    let finish!: (r: AskResponse) => void;
    vi.mocked(api.askStream).mockImplementation((_q, _ids, onStage) => {
      onStage("planning");
      return new Promise<AskResponse>((resolve) => { finish = resolve; });
    });
    render(<App />);
    await waitFor(() => expect(screen.getAllByText("handbook.pdf").length).toBeGreaterThan(0));

    const box = screen.getByRole("textbox", { name: "Message" });
    fireEvent.change(box, { target: { value: "How many vacation days?" } });
    fireEvent.keyDown(box, { key: "Enter" });

    await waitFor(() => expect(screen.getByText("Understanding your question")).toBeTruthy());
    expect(screen.getByRole("button", { name: "Stop generating" })).toBeTruthy();
    expect(api.askStream).toHaveBeenCalledWith("How many vacation days?", [], expect.any(Function), expect.any(AbortSignal));

    finish(answered);
    await waitFor(() => expect(screen.getByText(/Full-time employees get 25 vacation days\./)).toBeTruthy());
    expect(screen.getByRole("button", { name: "Send message" })).toBeTruthy(); // back from Stop
    expect(screen.getByRole("button", { name: "How many vacation days?" })).toBeTruthy(); // sidebar history
    expect(JSON.parse(localStorage.getItem("doc-chat.conversations.v1")!)).toHaveLength(1);
  });

  it("Shift+Enter does not send, and an empty box cannot be sent", async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([doc]);
    render(<App />);
    const box = screen.getByRole("textbox", { name: "Message" });
    expect((screen.getByRole("button", { name: "Send message" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(box, { target: { value: "hello" } });
    fireEvent.keyDown(box, { key: "Enter", shiftKey: true });
    expect(api.askStream).not.toHaveBeenCalled();
  });

  it("scopes a question to the checked documents", async () => {
    vi.mocked(api.listDocuments).mockResolvedValue([doc]);
    vi.mocked(api.askStream).mockResolvedValue(refused);
    render(<App />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "Only search handbook.pdf" }));
    const box = screen.getByRole("textbox", { name: "Message" });
    fireEvent.change(box, { target: { value: "q" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(api.askStream).toHaveBeenCalledWith("q", ["d1"], expect.any(Function), expect.any(AbortSignal)));
  });

  it("shows an upload failure in the sidebar", async () => {
    vi.mocked(api.uploadDocument).mockRejectedValue(new Error("This PDF has no extractable text"));
    const { container } = render(<App />);
    const input = container.querySelector('aside input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(["x"], "scan.pdf")] } });
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("scan.pdf: This PDF has no extractable text"));
  });

  it("marks a conversation that was mid-request at reload as stopped", () => {
    localStorage.setItem("doc-chat.conversations.v1", JSON.stringify([{
      id: "c", title: "old", createdAt: Date.now(),
      messages: [{ id: "u", role: "user", text: "old" }, { id: "a", role: "assistant", status: "pending", stage: "answering" }],
    }]));
    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: "old" }));
    expect(screen.getByText("Stopped.")).toBeTruthy();
  });
});
