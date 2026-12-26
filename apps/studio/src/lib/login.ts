// Signing in with the link the Studio prints: `…/#code=<one-time code>`. A fragment is never
// sent to a server, and the code leaves the address and the history before anything else.

/** The code of a login link's fragment, or null. */
export function codeIn(hash: string): string | null {
  return new URLSearchParams(hash.replace(/^#/, '')).get('code') || null;
}

export interface Address {
  hash: string;
  pathname: string;
  search: string;
}

/** Takes the code out of the address: returns it, or null when there is none. */
export function takeCode(address: Address, replace: (url: string) => void): string | null {
  const code = codeIn(address.hash);
  if (code === null) return null;
  replace(address.pathname + address.search);
  return code;
}

export const LINK_USED = 'That sign-in link has been used or has expired. Run “recon studio --login-link” on the Studio’s computer for a new one.';

/** The token for the code; an Error in plain words when the Studio gives none. */
export async function exchange(code: string, base: string, send: typeof fetch = fetch): Promise<string> {
  let res: Response;
  try {
    res = await send(`${base}/login`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code }) });
  } catch {
    throw new Error('The Studio did not answer. Check that it is running.');
  }
  if (!res.ok) throw new Error(LINK_USED);
  return ((await res.json()) as { token: string }).token;
}
