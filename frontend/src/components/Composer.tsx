// The box at the bottom where you type a question. It also has the upload (paperclip) button
// and switches between a Send button and a Stop button while an answer is loading.

import { useEffect, useRef, useState } from "react";
import { Icon } from "./icons";

interface Props {
  // True while a question is being answered. Shows Stop instead of Send.
  busy: boolean;
  onSend: (text: string) => void; // called with the question when you press Enter or Send
  onStop: () => void; // called when you press Stop
  onAttach: (files: FileList) => void; // called with the files you picked with the paperclip
  prefill?: string; // text to put in the box, if any
}

export function Composer({ busy, onSend, onStop, onAttach, prefill }: Props) {
  const [text, setText] = useState("");
  const area = useRef<HTMLTextAreaElement>(null);
  const files = useRef<HTMLInputElement>(null);

  // If the parent gives us a starting text, put it in the box.
  useEffect(() => {
    if (prefill) setText(prefill);
  }, [prefill]);

  // Grow with the content, up to a cap, like the chat apps.
  useEffect(() => {
    const el = area.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [text]);

  // Send the text and clear the box. Does nothing while busy or when the box is empty.
  const submit = () => {
    if (busy || !text.trim()) return;
    onSend(text);
    setText("");
  };

  return (
    <div className="px-4 pb-4 pt-2">
      <div className="mx-auto flex max-w-3xl items-end gap-2 rounded-3xl border border-line bg-card px-3 py-2 shadow-sm focus-within:border-accent">
        <button
          type="button"
          onClick={() => files.current?.click()}
          className="mb-0.5 rounded-full p-2 text-muted hover:bg-hover hover:text-fg"
          aria-label="Upload documents"
          title="Upload documents (PDF, DOCX, PPTX, HTML)"
        >
          <Icon name="paperclip" />
        </button>
        <input
          ref={files}
          type="file"
          multiple
          hidden
          accept=".pdf,.docx,.pptx,.html,.htm"
          onChange={(e) => {
            if (e.target.files?.length) onAttach(e.target.files);
            e.target.value = ""; // reset, so picking the same file again still triggers this
          }}
        />
        <textarea
          ref={area}
          value={text}
          rows={1}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            // Enter sends. Shift+Enter makes a new line. (isComposing: ignore Enter while typing with an input method, e.g. Japanese.)
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
          placeholder="Ask about your documents"
          aria-label="Message"
          className="max-h-[200px] flex-1 resize-none bg-transparent py-2 text-[15px] leading-6 outline-none placeholder:text-muted"
        />
        {busy ? (
          <button
            type="button"
            onClick={onStop}
            className="mb-0.5 flex size-9 items-center justify-center rounded-full bg-fg text-surface"
            aria-label="Stop generating"
            title="Stop"
          >
            <Icon name="stop" size={16} />
          </button>
        ) : (
          <button
            type="button"
            onClick={submit}
            disabled={!text.trim()}
            className="mb-0.5 flex size-9 items-center justify-center rounded-full bg-fg text-surface disabled:opacity-25"
            aria-label="Send message"
            title="Send (Enter)"
          >
            <Icon name="arrowUp" size={18} />
          </button>
        )}
      </div>
      <p className="mx-auto mt-2 max-w-3xl text-center text-xs text-muted">
        Answers come only from your documents. Check the cited sources for anything important.
      </p>
    </div>
  );
}
