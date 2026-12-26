// A download the browser does itself: the page never holds the file. The Studio gives an address
// with a one-time ticket in place of the token; a hidden frame fetches it, and only an answer
// that is not a file is ever loaded into the frame.

/** The Studio's own words in an answer that was not a file. */
export function refusalIn(body: string): string {
  try {
    const detail = (JSON.parse(body) as { detail?: unknown }).detail;
    if (typeof detail === 'string') return detail;
  } catch {
    /* not JSON */
  }
  return body.trim().slice(0, 200) || 'the download did not start';
}

export interface Frame {
  src: string;
  hidden: boolean;
  onload: (() => void) | null;
  contentDocument: { body?: { textContent: string | null } | null } | null;
  remove(): void;
}

/** `refused` is told when the Studio answers with something that is not the file. */
export function download(url: string, refused: (said: string) => void, frame: Frame = attach()) {
  frame.hidden = true;
  frame.onload = () => {
    const body = frame.contentDocument?.body?.textContent ?? '';
    if (!body.trim()) return; // a frame still empty
    frame.remove();
    refused(refusalIn(body));
  };
  frame.src = url;
}

function attach(): Frame {
  const frame = document.createElement('iframe');
  document.body.appendChild(frame);
  return frame as unknown as Frame;
}

/** What an export says when files were gone already: '' when none were. */
export function missingWords(name: string, missing: number, files: string[]) {
  if (!missing) return '';
  const named = files.map((f) => f.replace(/^runs\//, '')).join(', ');
  const more = missing > files.length ? ` and ${missing - files.length} more` : '';
  const many = missing === 1 ? 'file that is' : 'files that are';
  return `“${name}” is exported without ${missing} ${many} no longer on disk: ${named}${more}. The export records ${missing === 1 ? 'it' : 'them'} as missing.`;
}
