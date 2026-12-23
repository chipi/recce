// The Studio token. Until the Studio window gets its own from the engine (E2E-2), it is pasted
// by hand and kept in this browser. A refusal from any request opens the token prompt.
import { configureAuth } from './api.ts';

const KEY = 'recce.studio.token';

function stored(): string {
  try {
    return localStorage.getItem(KEY) ?? '';
  } catch {
    return '';
  }
}

export const auth = $state<{ token: string; refused: boolean; prompt: boolean }>({ token: stored(), refused: false, prompt: false });

export function setToken(t: string) {
  auth.token = t;
  auth.refused = false;
  auth.prompt = false;
  try {
    if (t) localStorage.setItem(KEY, t);
    else localStorage.removeItem(KEY);
  } catch {
    /* storage unavailable: the token lives for this page only */
  }
}

configureAuth({
  token: () => auth.token,
  refused: () => {
    auth.refused = true;
    auth.prompt = true;
  }
});
