// What you see before the first question: a heading, and either an upload button
// (no documents yet) or a few example questions to click.

import type { DocumentInfo } from "../types";
import { Icon } from "./icons";

// Example questions that work for any document.
const SUGGESTIONS = [
  "Summarize the key points of my documents",
  "List any deadlines or dates mentioned",
  "What amounts or prices are mentioned?",
];

/** The start screen. Clicking an example question asks it right away (onPick). */
export function EmptyState({ documents, onPick, onUpload }: { documents: DocumentInfo[]; onPick: (q: string) => void; onUpload: (f: FileList) => void }) {
  return (
    <div className="mx-auto flex h-full max-w-2xl flex-col items-center justify-center px-4 text-center">
      <h1 className="text-3xl font-semibold tracking-tight">What would you like to know?</h1>
      <p className="mt-3 max-w-md text-[15px] text-muted">
        Ask about your documents. Every answer cites its sources, and if the answer isn’t in them, you’ll be told so.
      </p>
      {documents.length === 0 ? (
        <label className="mt-8 flex cursor-pointer items-center gap-2 rounded-full bg-fg px-5 py-2.5 text-sm font-medium text-surface hover:opacity-90">
          <Icon name="paperclip" size={16} /> Upload documents to start
          <input type="file" multiple hidden accept=".pdf,.docx,.pptx,.html,.htm" onChange={(e) => { if (e.target.files?.length) onUpload(e.target.files); e.target.value = ""; }} />
        </label>
      ) : (
        <div className="mt-8 flex flex-wrap justify-center gap-2">
          {SUGGESTIONS.map((s) => (
            <button key={s} onClick={() => onPick(s)} className="rounded-full border border-line px-4 py-2 text-sm hover:bg-hover">
              {s}
            </button>
          ))}
        </div>
      )}
      <p className="mt-6 text-xs text-muted">PDF, DOCX, PPTX and HTML. You can also drag files onto this window.</p>
    </div>
  );
}
