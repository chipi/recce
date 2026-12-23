// Server-sent events framing (the WHATWG event-stream format, the parts the engine uses).

export interface Frame {
  type: string;
  data: unknown;
  seq?: number;
}

/** Splits a buffer into complete frames (a blank line ends one) and the partial rest. */
export function splitFrames(buf: string): { frames: string[]; rest: string } {
  const text = buf.replace(/\r\n?/g, '\n');
  const parts = text.split('\n\n');
  return { frames: parts.slice(0, -1), rest: parts[parts.length - 1] };
}

/** One frame to an event; comments and keepalives give null, as does data that is not JSON. */
export function parseFrame(frame: string): Frame | null {
  let type = 'message';
  let seq: number | undefined;
  const data: string[] = [];
  for (const line of frame.split('\n')) {
    if (!line || line.startsWith(':')) continue;
    const colon = line.indexOf(':');
    const field = colon < 0 ? line : line.slice(0, colon);
    const value = colon < 0 ? '' : line.slice(colon + 1).replace(/^ /, '');
    if (field === 'event') type = value;
    else if (field === 'data') data.push(value);
    else if (field === 'id' && /^\d+$/.test(value)) seq = Number(value);
  }
  if (!data.length) return null;
  try {
    return { type, data: JSON.parse(data.join('\n')), ...(seq === undefined ? {} : { seq }) };
  } catch {
    return null;
  }
}
