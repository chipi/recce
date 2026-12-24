// A refusal in words a person can act on.

/** The message of an ApiError: the status for those without words of their own. */
export function errorText(status: number, detail: string): string {
  if (status === 429) return `Try again in a moment: ${detail}`;
  if (status === 507) return `The Studio's disk is full. Free some space, then try again.`;
  if (status === 413) return `Too large: ${detail}`;
  return `${status} ${detail}`;
}

/** The server's own words, without the status before them. */
export const plain = (e: unknown) => (e as Error).message.replace(/^\d{3} /, '');
