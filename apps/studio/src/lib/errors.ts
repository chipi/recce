// A refusal in words a person can act on. The status and the Studio's raw answer are kept for
// "Details" on a banner, not put in the sentence.

const BY_STATUS: Record<number, string> = {
  0: 'The Studio did not answer. Check that it is running.',
  401: 'The Studio did not accept this sign-in.',
  403: 'This is not allowed here.',
  404: 'That is no longer there. Reload the page.',
  409: 'The Studio cannot do that now.',
  422: 'The Studio did not accept that.',
  500: 'Something went wrong in the Studio. Try again; if it stays, look at the Studio’s log.',
  502: 'The other computer did not answer as expected.',
  503: 'The Studio is busy. Try again in a moment.'
};

/** A status' own name ("Not Found"), which says no more than its number. */
const NAMES = /^(not found|conflict|forbidden|unauthorized|bad request|unprocessable (entity|content)|internal server error|bad gateway|service unavailable|)$/i;

// The last few sentences said, each with what it stands for.
const kept = new Map<string, string>();

function sentence(status: number, detail: string): string {
  if (status === 429) return `Try again in a moment: ${detail}`;
  if (status === 507) return `The Studio's disk is full. Free some space, then try again.`;
  if (status === 413) return `Too large: ${detail}`;
  if (status === 500 || NAMES.test(detail.trim())) return BY_STATUS[status] ?? BY_STATUS[500];
  return detail.charAt(0).toUpperCase() + detail.slice(1);
}

/** The message of an ApiError. */
export function errorText(status: number, detail: string): string {
  const said = sentence(status, detail);
  kept.set(said, `${status || 'no answer'} ${detail}`.trim());
  if (kept.size > 20) kept.delete(kept.keys().next().value!);
  return said;
}

/** What stands behind a text that holds one of the sentences said lately; '' when the sentence
    says it all. */
export function detailsOf(text: string): string {
  for (const [said, raw] of [...kept].reverse()) {
    if (!text.includes(said)) continue;
    const plainer = raw.replace(/^(\d{3}|no answer) ?/, '');
    return said.toLowerCase() === plainer.toLowerCase() ? '' : raw;
  }
  return '';
}

/** The words without a status before them, for what is not an ApiError's. */
export const plain = (e: unknown) => (e as Error).message.replace(/^\d{3} /, '');
