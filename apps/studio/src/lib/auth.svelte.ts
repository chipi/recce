// The Studio's token. A login link brings a one-time code that is exchanged for it (login.ts);
// it can also be pasted. It is kept in this browser. A refusal from any request opens sign-in.
import { API_BASE, configureAuth } from './api.ts';
import { codeIn, exchange, takeCode } from './login.ts';

const KEY = 'recce.studio.token';

function stored(): string {
  try {
    return localStorage.getItem(KEY) ?? '';
  } catch {
    return '';
  }
}

export const auth = $state<{ token: string; refused: boolean; prompt: boolean; signingIn: boolean; failed: string }>({
  token: stored(),
  refused: false,
  prompt: false,
  signingIn: false,
  failed: ''
});

export function setToken(t: string) {
  auth.token = t;
  auth.refused = false;
  auth.prompt = false;
  auth.failed = '';
  try {
    if (t) localStorage.setItem(KEY, t);
    else localStorage.removeItem(KEY);
  } catch {
    /* storage unavailable: the token lives for this page only */
  }
}

/** Signs in with the code a login link brought, if it brought one: the page's first script
    took it out of the address (app.html), and a link followed later in this tab is taken here. */
export async function signInFromAddress() {
  const early = window as { recceLink?: string };
  const code = early.recceLink ? codeIn(early.recceLink) : takeCode(location, (url) => history.replaceState(history.state, '', url));
  delete early.recceLink;
  if (code === null) return;
  auth.signingIn = true;
  try {
    setToken(await exchange(code, API_BASE));
  } catch (e) {
    // Signed in already: an old link changes nothing.
    if (!auth.token) {
      auth.failed = (e as Error).message;
      auth.prompt = true;
    }
  } finally {
    auth.signingIn = false;
  }
}

configureAuth({
  token: () => auth.token,
  refused: () => {
    // A request made before the link's code was exchanged says nothing.
    if (auth.signingIn) return;
    auth.refused = true;
    auth.prompt = true;
  }
});

// Before any page reads the token or the address.
if (typeof location !== 'undefined') void signInFromAddress();
