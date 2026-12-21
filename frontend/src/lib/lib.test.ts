import { describe, expect, it } from "vitest";
import type { Citation, Conversation } from "../types";
import { buildAnswerView, locationLabel } from "./answer";
import { groupByDay, titleFrom } from "./history";
import { parseSSE } from "./sse";

const cit = (filename: string, page: number, snippet = "s", section = ""): Citation => ({
  filename, page, section, snippet,
});

describe("buildAnswerView", () => {
  it("numbers distinct sources in order of first use and reuses numbers", () => {
    const a = cit("a.pdf", 1, "x");
    const b = cit("b.docx", 3, "y", "Pricing");
    const view = buildAnswerView([
      { text: "First.", citations: [a] },
      { text: "Second.", citations: [b, a] },
      { text: "Third.", citations: [b] },
    ]);
    expect(view.sources.map((s) => s.n)).toEqual([1, 2]);
    expect(view.parts.map((p) => p.refs)).toEqual([[1], [2, 1], [2]]);
  });

  it("keeps two chunks of the same page apart and de-duplicates repeated citations", () => {
    const view = buildAnswerView([
      { text: "A.", citations: [cit("a.pdf", 1, "one"), cit("a.pdf", 1, "one"), cit("a.pdf", 1, "two")] },
    ]);
    expect(view.sources).toHaveLength(2);
    expect(view.parts[0].refs).toEqual([1, 2]);
  });

  it("handles no claims", () => {
    expect(buildAnswerView([])).toEqual({ parts: [], sources: [] });
  });
});

describe("locationLabel", () => {
  it("says page, slide or section by file type", () => {
    expect(locationLabel(cit("a.PDF", 4))).toBe("page 4");
    expect(locationLabel(cit("deck.pptx", 2))).toBe("slide 2");
    expect(locationLabel(cit("g.docx", 3, "s", "Pricing"))).toBe("section 3 · Pricing");
    expect(locationLabel(cit("p.html", 1))).toBe("section 1");
  });
});

describe("parseSSE", () => {
  it("parses complete events and keeps the unfinished tail", () => {
    const { events, rest } = parseSSE('event: stage\ndata: {"stage":"planning"}\n\nevent: result\ndata: {"a"');
    expect(events).toEqual([{ event: "stage", data: '{"stage":"planning"}' }]);
    expect(rest).toBe('event: result\ndata: {"a"');
  });

  it("handles CRLF, chunk splits and multi-line data", () => {
    const first = parseSSE("event: x\r\ndata: 1\r\n\r\nevent: y\r\ndata: a\r\ndata: b\r\n");
    expect(first.events).toEqual([{ event: "x", data: "1" }]);
    const second = parseSSE(first.rest + "\r\n");
    expect(second.events).toEqual([{ event: "y", data: "a\nb" }]);
  });

  it("ignores blocks without data", () => {
    expect(parseSSE(": keep-alive\n\n").events).toEqual([]);
  });
});

describe("history", () => {
  const conv = (id: string, createdAt: number): Conversation => ({ id, title: id, createdAt, messages: [] });

  it("groups by day, newest first, dropping empty groups", () => {
    const now = new Date(2026, 11, 20, 15, 0, 0);
    const at = (daysAgo: number) => new Date(2026, 11, 20 - daysAgo, 9, 0, 0).getTime();
    const groups = groupByDay([conv("old", at(30)), conv("t1", at(0)), conv("y", at(1)), conv("w", at(5)), conv("t2", at(0) + 3600_000)], now);
    expect(groups.map((g) => g.label)).toEqual(["Today", "Yesterday", "Previous 7 days", "Older"]);
    expect(groups[0].items.map((c) => c.id)).toEqual(["t2", "t1"]);
    expect(groupByDay([conv("x", now.getTime())], now).map((g) => g.label)).toEqual(["Today"]);
  });

  it("shortens long titles", () => {
    expect(titleFrom("  hello   world ")).toBe("hello world");
    expect(titleFrom("x".repeat(100))).toHaveLength(48);
  });
});
