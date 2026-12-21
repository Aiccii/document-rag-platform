// Reads "server-sent events": the format the backend uses to stream progress messages.
// A message looks like:  event: stage <newline> data: {...} <blank line>

// One message: its name (stage, result or error) and its data as text.
export interface SSEEvent {
  event: string;
  data: string;
}

/** Read every complete message in `buffer`. `rest` is the unfinished part at the end,
 * which should be put back in front of the next piece of data that arrives. */
export function parseSSE(buffer: string): { events: SSEEvent[]; rest: string } {
  const text = buffer.replace(/\r\n/g, "\n");
  const blocks = text.split("\n\n");
  const rest = blocks.pop() ?? "";
  const events: SSEEvent[] = [];
  for (const block of blocks) {
    let event = "message";
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
    }
    if (data.length > 0) events.push({ event, data: data.join("\n") });
  }
  return { events, rest };
}
