// Textbook chunks as stored start with a context header line ("Form 4 · Chapter 7 …"); students and
// teachers see the body (as the Ask code's `chunk_body` does on the backend).

export function passageBody(content: string): string {
  const newline = content.indexOf("\n");
  return newline === -1 ? content : content.slice(newline + 1).trim();
}
