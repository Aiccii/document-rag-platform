// Saves the chat history in the browser (localStorage), so it is still there after a refresh.
// It is stored only on this computer. The backend never sees it, and it does not remember earlier
// questions when answering a new one.

import type { Conversation } from "../types";

// The name under which the history is stored. "v1" lets us change the format later without breaking old data.
const KEY = "doc-chat.conversations.v1";

/** Make a short chat title from the first question: one line, at most 48 characters. */
export function titleFrom(text: string): string {
  const t = text.trim().replace(/\s+/g, " ");
  return t.length <= 48 ? t : `${t.slice(0, 47).trimEnd()}…`;
}

/** Read the saved chats. Returns an empty list if there are none or the data is broken. */
export function loadConversations(): Conversation[] {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return [];
    const list = JSON.parse(raw) as Conversation[];
    // A reload kills in-flight requests: show them as stopped, not as spinning forever.
    return list.map((c) => ({
      ...c,
      messages: c.messages.map((m) =>
        m.role === "assistant" && m.status === "pending" ? { ...m, status: "stopped" as const } : m,
      ),
    }));
  } catch {
    return [];
  }
}

/** Save the chats. If the browser refuses (storage full), we skip it quietly. */
export function saveConversations(list: Conversation[]): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(list));
  } catch {
    /* storage full or unavailable: history just won't persist */
  }
}

// A heading in the sidebar (like "Today") and the chats under it.
export interface Group {
  label: string;
  items: Conversation[];
}

/** Sidebar grouping like the chat apps: Today, Yesterday, Previous 7 days, Older (newest first). */
export function groupByDay(list: Conversation[], now: Date = new Date()): Group[] {
  // Midnight at the start of a date, so we compare days and not exact times.
  const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const today = startOfDay(now);
  const DAY = 24 * 60 * 60 * 1000;
  const buckets: Group[] = [
    { label: "Today", items: [] },
    { label: "Yesterday", items: [] },
    { label: "Previous 7 days", items: [] },
    { label: "Older", items: [] },
  ];
  for (const c of [...list].sort((a, b) => b.createdAt - a.createdAt)) {
    const day = startOfDay(new Date(c.createdAt));
    if (day >= today) buckets[0].items.push(c);
    else if (day >= today - DAY) buckets[1].items.push(c);
    else if (day >= today - 7 * DAY) buckets[2].items.push(c);
    else buckets[3].items.push(c);
  }
  return buckets.filter((b) => b.items.length > 0);
}
