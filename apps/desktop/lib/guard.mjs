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

export function mayOpenWindow(url, origin) {
  // The Studio opens a blank window inside the click and gives it an address afterwards.
  if (url === '' || url === 'about:blank' || isStudioUrl(url, origin)) return 'allow';
  return isExternal(url) ? 'external' : 'deny';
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
