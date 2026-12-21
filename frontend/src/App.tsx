// The main screen. It holds everything the page remembers (chats, documents, what is loading)
// and passes it down to the sidebar, the message list and the input box.
//
// Rough picture of what happens when you ask a question:
//   send() adds your question and an empty reply to the chat -> askStream() calls the backend ->
//   each progress step updates the reply -> the final answer replaces it.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { askStream, deleteDocument, getHealth, listDocuments, uploadDocument, type Health } from "./api";
import { Composer } from "./components/Composer";
import { EmptyState } from "./components/EmptyState";
import { Icon } from "./components/icons";
import { MessageView } from "./components/MessageView";
import { Sidebar } from "./components/Sidebar";
import { loadConversations, saveConversations, titleFrom } from "./lib/history";
import type { AssistantMessage, Conversation, DocumentInfo, Message } from "./types";

// A random unique id for each chat and message.
const uid = () => crypto.randomUUID();
// Get a readable message out of anything that was thrown.
const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export default function App() {
  // --- What the page remembers. When one of these changes, the screen redraws. ---
  const [conversations, setConversations] = useState<Conversation[]>(loadConversations);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [documents, setDocuments] = useState<DocumentInfo[]>([]);
  const [scope, setScope] = useState<Set<string>>(new Set());
  const [uploading, setUploading] = useState<string[]>([]);
  const [docError, setDocError] = useState<string | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [healthFailed, setHealthFailed] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);
  // These are not shown on screen, they just need to survive redraws:
  const abort = useRef<AbortController | null>(null); // lets the Stop button cancel the running request
  const scroller = useRef<HTMLDivElement>(null); // the scrolling message area
  const stickToBottom = useRef(true); // true while we should follow new text down

  // The chat that is open right now (none means the empty start screen).
  const active = useMemo(() => conversations.find((c) => c.id === activeId) ?? null, [conversations, activeId]);

  // Save the chats every time they change.
  useEffect(() => saveConversations(conversations), [conversations]);

  // When the page first opens: load the document list and check the backend is up.
  useEffect(() => {
    listDocuments().then(setDocuments).catch((e) => setDocError(errorText(e)));
    getHealth().then(setHealth).catch(() => setHealthFailed(true));
  }, []);

  // Keep the newest content in view, unless the user scrolled up to read.
  useEffect(() => {
    const el = scroller.current;
    if (el && stickToBottom.current) el.scrollTo({ top: el.scrollHeight });
  }, [active?.messages]);

  // Change some fields of one reply (for example its progress step) without touching anything else.
  const patchAssistant = useCallback((convId: string, msgId: string, patch: Partial<AssistantMessage>) => {
    setConversations((all) =>
      all.map((c) =>
        c.id !== convId ? c : { ...c, messages: c.messages.map((m) => (m.id === msgId && m.role === "assistant" ? { ...m, ...patch } : m)) },
      ),
    );
  }, []);

  // Send a question: show it in the chat, ask the backend, and fill in the reply when it arrives.
  const send = useCallback(
    async (raw: string) => {
      const question = raw.trim();
      if (!question || abort.current) return;
      const user: Message = { id: uid(), role: "user", text: question };
      const reply: AssistantMessage = { id: uid(), role: "assistant", status: "pending" };

      // Add to the open chat, or start a new chat if none is open.
      let convId = activeId;
      if (convId && conversations.some((c) => c.id === convId)) {
        const id = convId;
        setConversations((all) => all.map((c) => (c.id === id ? { ...c, messages: [...c.messages, user, reply] } : c)));
      } else {
        convId = uid();
        const created: Conversation = { id: convId, title: titleFrom(question), createdAt: Date.now(), messages: [user, reply] };
        setConversations((all) => [created, ...all]);
        setActiveId(convId);
      }
      stickToBottom.current = true;

      // The AbortController is what makes the Stop button work.
      const ctrl = new AbortController();
      abort.current = ctrl;
      setBusy(true);
      const id = convId;
      try {
        const response = await askStream(question, [...scope], (stage) => patchAssistant(id, reply.id, { stage }), ctrl.signal);
        patchAssistant(id, reply.id, { status: "done", response });
      } catch (e) {
        // Stopped by the user is not an error, so it gets its own status.
        if (ctrl.signal.aborted) patchAssistant(id, reply.id, { status: "stopped" });
        else patchAssistant(id, reply.id, { status: "error", error: errorText(e) });
      } finally {
        abort.current = null;
        setBusy(false);
      }
    },
    [activeId, conversations, scope, patchAssistant],
  );

  // Cancel the question that is running. This only stops the page from waiting. The backend may still finish it.
  const stop = () => abort.current?.abort();

  // Upload one or more files, one after another, and add them to the document list.
  const upload = useCallback(async (files: FileList | File[]) => {
    setDocError(null);
    for (const file of Array.from(files)) {
      setUploading((u) => [...u, file.name]);
      try {
        const info = await uploadDocument(file);
        setDocuments((docs) => [...docs.filter((d) => d.doc_id !== info.doc_id), info].sort((a, b) => a.filename.localeCompare(b.filename)));
      } catch (e) {
        setDocError(`${file.name}: ${errorText(e)}`);
      } finally {
        setUploading((u) => u.filter((n) => n !== file.name));
      }
    }
  }, []);

  // Delete a document on the backend and remove it from the list and from the search selection.
  const removeDocument = async (docId: string) => {
    try {
      await deleteDocument(docId);
      setDocuments((d) => d.filter((x) => x.doc_id !== docId));
      setScope((s) => { const n = new Set(s); n.delete(docId); return n; });
    } catch (e) {
      setDocError(errorText(e));
    }
  };

  // For the little status badge at the top right.
  const model = health?.backends.find((b) => b.role === "chat")?.models[0];
  const allReachable = health?.backends.every((b) => b.reachable);

  return (
    <div
      className="flex h-full"
      onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
      onDragLeave={(e) => { if (e.currentTarget === e.target) setDragging(false); }}
      onDrop={(e) => { e.preventDefault(); setDragging(false); if (e.dataTransfer.files.length) void upload(e.dataTransfer.files); }}
    >
      <Sidebar
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        conversations={conversations}
        activeId={activeId}
        onSelect={setActiveId}
        onNew={() => setActiveId(null)}
        onDeleteConversation={(id) => { setConversations((all) => all.filter((c) => c.id !== id)); if (id === activeId) setActiveId(null); }}
        documents={documents}
        scope={scope}
        onToggleScope={(id) => setScope((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; })}
        onDeleteDocument={removeDocument}
        onUpload={upload}
        uploading={uploading}
        docError={docError}
      />

      <main className="relative flex min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-2 px-3 py-2">
          <button onClick={() => setSidebarOpen(true)} className="rounded-lg p-2 hover:bg-hover md:hidden" aria-label="Open sidebar">
            <Icon name="menu" />
          </button>
          <span className="text-sm font-medium text-muted">Document Chat</span>
          <span
            className="ml-auto flex items-center gap-2 rounded-full border border-line px-3 py-1 text-xs text-muted"
            title={healthFailed ? "Cannot reach the server" : allReachable ? "Model and embeddings reachable" : "A backend is not reachable"}
          >
            <span className={`size-2 rounded-full ${healthFailed || allReachable === false ? "bg-err" : allReachable ? "bg-accent" : "bg-muted"}`} />
            {healthFailed ? "Server offline" : model ?? "Checking…"}
          </span>
        </header>

        <div
          ref={scroller}
          className="min-h-0 flex-1 overflow-y-auto"
          onScroll={(e) => {
            const el = e.currentTarget;
            stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 160;
          }}
        >
          {active && active.messages.length > 0 ? (
            <div className="mx-auto max-w-3xl space-y-8 px-4 py-6">
              {active.messages.map((m) => <MessageView key={m.id} m={m} />)}
            </div>
          ) : (
            <EmptyState documents={documents} onPick={(q) => void send(q)} onUpload={upload} />
          )}
        </div>

        <Composer busy={busy} onSend={(t) => void send(t)} onStop={stop} onAttach={upload} />

        {dragging && (
          <div className="pointer-events-none absolute inset-3 z-40 flex items-center justify-center rounded-2xl border-2 border-dashed border-accent bg-surface/80 text-lg font-medium">
            Drop files to add them to your documents
          </div>
        )}
      </main>
    </div>
  );
}
