// Prepares an answer for display: numbers the sources (1, 2, 3...) and links each sentence to its numbers.

import type { Citation, CitedClaim } from "../types";

// A source with its number, like [1].
export interface Source {
  n: number;
  citation: Citation;
}
// One sentence and the numbers of the sources behind it.
export interface AnswerPart {
  text: string;
  refs: number[]; // source numbers, 1-based
}
// Everything the message needs to draw: the sentences and the numbered list of sources.
export interface AnswerView {
  parts: AnswerPart[];
  sources: Source[];
}

// Two citations count as the same source if file, page and preview are all equal.
const sourceKey = (c: Citation) => `${c.filename}|${c.page}|${c.snippet}`;

/** Give each different source a number, in the order it first appears, and attach those numbers
 * to each sentence. We draw the verified claims, not the plain answer text, so every sentence
 * has its sources next to it. */
export function buildAnswerView(claims: CitedClaim[]): AnswerView {
  const numbers = new Map<string, number>();
  const sources: Source[] = [];
  const parts = claims.map((claim) => {
    const refs: number[] = [];
    for (const c of claim.citations) {
      const key = sourceKey(c);
      let n = numbers.get(key);
      if (n === undefined) {
        n = sources.length + 1;
        numbers.set(key, n);
        sources.push({ n, citation: c });
      }
      if (!refs.includes(n)) refs.push(n);
    }
    return { text: claim.text, refs };
  });
  return { parts, sources };
}

/** A readable place name for a citation: "page 3" for a PDF, "slide 2" for PowerPoint, "section 4" otherwise. */
export function locationLabel(c: Citation): string {
  const ext = c.filename.toLowerCase().split(".").pop() ?? "";
  if (ext === "pdf") return `page ${c.page}`;
  if (ext === "pptx") return `slide ${c.page}`;
  return c.section ? `section ${c.page} · ${c.section}` : `section ${c.page}`;
}

/** The answer as plain text (for the copy button). */
export function claimsAsText(claims: CitedClaim[]): string {
  return claims.map((c) => c.text).join(" ");
}
