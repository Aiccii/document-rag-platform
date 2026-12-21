// What you see before the first question: what the tool does, and an upload button
// if there are no documents yet.

import type { DocumentInfo } from "../types";
import { Icon } from "./icons";

/** The start screen. */
export function EmptyState({ documents, onUpload }: { documents: DocumentInfo[]; onUpload: (f: FileList) => void }) {
  return (
    <div className="mx-auto flex h-full max-w-xl flex-col justify-center px-6">
      <h1 className="text-2xl font-semibold tracking-tight">Ask about your documents</h1>
      <p className="mt-3 text-[15px] leading-6 text-muted">
        Answers use only the files you upload. Each sentence links to the page it came from. If the files do not cover your question, you get a plain “not found”.
      </p>
      {documents.length === 0 ? (
        <label className="mt-6 flex w-fit cursor-pointer items-center gap-2 rounded-lg bg-fg px-4 py-2 text-sm font-medium text-surface hover:opacity-90">
          <Icon name="paperclip" size={16} /> Upload documents to start
          <input type="file" multiple hidden accept=".pdf,.docx,.pptx,.html,.htm" onChange={(e) => { if (e.target.files?.length) onUpload(e.target.files); e.target.value = ""; }} />
        </label>
      ) : (
        <p className="mt-6 text-sm text-muted">
          {documents.length} {documents.length === 1 ? "document" : "documents"} ready. Type your question below.
        </p>
      )}
      <p className="mt-6 text-xs text-muted">PDF, DOCX, PPTX and HTML. You can also drag files onto this window.</p>
    </div>
  );
}
