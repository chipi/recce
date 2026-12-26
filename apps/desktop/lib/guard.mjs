import { createHash } from 'node:crypto';

// What the page holds in place of the token, which stays in the main process.
export const PLACEHOLDER = 'desktop-shell';

export const originOf = (port) => `http://127.0.0.1:${port}`;

const parsed = (url) => {
  try {
    return new URL(url);
  } catch {
    return null;
  }
};

export function isStudioUrl(url, origin) {
  const u = parsed(url);
  return !!u && u.protocol === 'http:' && u.origin === origin;
}

export function isExternal(url) {
  return ['http:', 'https:'].includes(parsed(url)?.protocol);
}

// No origin while there is no service: then nothing is the Studio's.
export function mayNavigate(url, origin) {
  return !!origin && isStudioUrl(url, origin);
}

// The Studio opens a blank window inside the click and gives it an address afterwards. No window is
// ever opened in the system's browser from here: nothing says whether a person asked for it.
export function mayOpenWindow(url, origin) {
  return !!origin && (url === '' || url === 'about:blank' || isStudioUrl(url, origin));
}

export function fromStudio(senderUrl, origin) {
  return !!origin && isStudioUrl(senderUrl ?? '', origin);
}

// A link for the system's browser: asked for by the preload, which saw a person click it, from a
// page of the Studio's, and leading elsewhere over http or https.
export function mayOpenExternal({ senderUrl, url }, origin) {
  return fromStudio(senderUrl, origin) && typeof url === 'string' && isExternal(url) && !isStudioUrl(url, origin);
}

// The headers to send in place of the page's, with the token in them; null leaves them as they are.
export function tokenHeaders({ url, requestHeaders }, service) {
  if (!service || !isStudioUrl(url, service.origin) || !new URL(url).pathname.startsWith('/api/')) return null;
  return authorizationFor(requestHeaders, service.token);
}

export function authorizationFor(headers, token) {
  const name = Object.keys(headers).find((k) => k.toLowerCase() === 'authorization');
  if (!token || !name || headers[name] !== `Bearer ${PLACEHOLDER}`) return null;
  const { [name]: _, ...rest } = headers;
  return { ...rest, Authorization: `Bearer ${token}` };
}

export function contentSecurityPolicy(indexHtml) {
  const hashes = [...indexHtml.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(
    ([, body]) => `'sha256-${createHash('sha256').update(body).digest('base64')}'`
  );
  return [
    "default-src 'self'",
    ['script-src', "'self'", "'wasm-unsafe-eval'", ...hashes].join(' '),
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    "media-src 'self' blob:",
    "connect-src 'self' data: blob:",
    "worker-src 'self' blob:",
    "frame-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "frame-ancestors 'self'",
    "form-action 'self'"
  ].join('; ');
}
