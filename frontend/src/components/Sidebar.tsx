// The panel on the left: a New chat button, the chat history grouped by day, and the documents.
// In the document list you can tick documents to search only those, upload, and delete.
// On a small screen it slides in over the page.

import { groupByDay } from "../lib/history";
import type { Conversation, DocumentInfo } from "../types";
import { Icon } from "./icons";

interface Props {
  open: boolean; // on a small screen: is the sidebar showing?
  onClose: () => void;
  conversations: Conversation[];
  activeId: string | null;
  onSelect: (id: string) => void;
  onNew: () => void;
  onDeleteConversation: (id: string) => void;
  documents: DocumentInfo[];
  scope: Set<string>; // ids of the documents ticked for searching. Empty means search all.
  onToggleScope: (docId: string) => void;
  onDeleteDocument: (docId: string) => void;
  onUpload: (files: FileList) => void;
  uploading: string[];
  docError: string | null;
}

/** The whole sidebar. It keeps no data of its own: everything comes in through props. */
export function Sidebar(p: Props) {
  // The chats sorted into "Today", "Yesterday" and so on.
  const groups = groupByDay(p.conversations);
  return (
    <>
      {p.open && <div className="fixed inset-0 z-20 bg-black/40 md:hidden" onClick={p.onClose} aria-hidden="true" />}
      <aside
        className={`fixed inset-y-0 left-0 z-30 flex w-72 flex-col border-r border-line bg-side transition-transform md:static md:translate-x-0 ${
          p.open ? "translate-x-0" : "-translate-x-full"
        }`}
        aria-label="Sidebar"
      >
        <div className="flex items-center gap-2 p-3">
          <button
            onClick={() => { p.onNew(); p.onClose(); }}
            className="flex flex-1 items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium hover:bg-hover"
          >
            <Icon name="plus" /> New chat
          </button>
          <button onClick={p.onClose} className="rounded-lg p-2 hover:bg-hover md:hidden" aria-label="Close sidebar">
            <Icon name="close" />
          </button>
        </div>

        <nav className="min-h-0 flex-1 overflow-y-auto px-2" aria-label="Chat history">
          {groups.length === 0 && <p className="px-3 py-2 text-sm text-muted">No chats yet.</p>}
          {groups.map((g) => (
            <div key={g.label} className="mb-3">
              <h3 className="px-3 pb-1 pt-2 text-xs font-medium text-muted">{g.label}</h3>
              {g.items.map((c) => (
                <div
                  key={c.id}
                  className={`group flex items-center rounded-lg ${c.id === p.activeId ? "bg-hover" : "hover:bg-hover"}`}
                >
                  <button
                    onClick={() => { p.onSelect(c.id); p.onClose(); }}
                    className="min-w-0 flex-1 truncate px-3 py-2 text-left text-sm"
                    aria-current={c.id === p.activeId ? "true" : undefined}
                  >
                    {c.title}
                  </button>
                  <button
                    onClick={() => p.onDeleteConversation(c.id)}
                    className="mr-1 rounded p-1.5 text-muted opacity-0 hover:text-err focus:opacity-100 group-hover:opacity-100"
                    aria-label={`Delete chat: ${c.title}`}
                  >
                    <Icon name="trash" size={15} />
                  </button>
                </div>
              ))}
            </div>
          ))}
        </nav>

        <section className="border-t border-line p-3" aria-label="Documents">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-xs font-medium uppercase tracking-wide text-muted">Documents</h2>
            <label className="cursor-pointer rounded-md px-2 py-1 text-xs font-medium text-accent hover:bg-hover">
              + Upload
              <input
                type="file" multiple hidden accept=".pdf,.docx,.pptx,.html,.htm"
                onChange={(e) => { if (e.target.files?.length) p.onUpload(e.target.files); e.target.value = ""; }}
              />
            </label>
          </div>
          {p.docError && <p className="mb-2 rounded-md bg-err-bg px-2 py-1.5 text-xs text-err" role="alert">{p.docError}</p>}
          <ul className="max-h-44 space-y-0.5 overflow-y-auto">
            {p.uploading.map((name) => (
              <li key={name} className="flex items-center gap-2 px-2 py-1.5 text-sm text-muted">
                <Icon name="spinner" size={14} /> <span className="truncate">{name}</span>
              </li>
            ))}
            {p.documents.map((d) => (
              <li key={d.doc_id} className="group flex items-center gap-2 rounded-md px-2 py-1.5 hover:bg-hover">
                <input
                  type="checkbox"
                  checked={p.scope.has(d.doc_id)}
                  onChange={() => p.onToggleScope(d.doc_id)}
                  aria-label={`Only search ${d.filename}`}
                  className="accent-[var(--c-accent)]"
                />
                <Icon name="file" size={15} className="shrink-0 text-muted" />
                <span className="min-w-0 flex-1 truncate text-sm" title={`${d.filename} · ${d.chunks} chunks`}>{d.filename}</span>
                <button
                  onClick={() => p.onDeleteDocument(d.doc_id)}
                  className="rounded p-1 text-muted opacity-0 hover:text-err focus:opacity-100 group-hover:opacity-100"
                  aria-label={`Delete ${d.filename}`}
                >
                  <Icon name="trash" size={14} />
                </button>
              </li>
            ))}
          </ul>
          {p.documents.length === 0 && p.uploading.length === 0 && (
            <p className="text-sm text-muted">No documents yet. Upload a PDF, DOCX, PPTX or HTML file.</p>
          )}
          {p.documents.length > 0 && (
            <p className="mt-2 text-xs text-muted">
              {p.scope.size === 0 ? "Searching all documents." : `Searching ${p.scope.size} selected.`}
            </p>
          )}
        </section>
      </aside>
    </>
  );
}
