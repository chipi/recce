import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { authorizationFor, contentSecurityPolicy, isExternal, isStudioUrl, mayOpenWindow, originOf, PLACEHOLDER } from '../lib/guard.mjs';

const origin = originOf(5000);

test('only the Studio’s own origin is the Studio', () => {
  assert.equal(origin, 'http://127.0.0.1:5000');
  assert.equal(isStudioUrl('http://127.0.0.1:5000/projects/x?y#z', origin), true);
  for (const url of [
    'http://127.0.0.1:5001/', 'https://127.0.0.1:5000/', 'http://localhost:5000/', 'http://127.0.0.1:5000.evil.test/',
    'http://127.0.0.1:5000@evil.test/', 'file:///etc/hosts', 'data:text/html,x', 'javascript:alert(1)', 'blob:null/x', 'not a url', ''
  ]) {
    assert.equal(isStudioUrl(url, origin), false, url);
  }
});

test('only web addresses go to the system browser', () => {
  assert.equal(isExternal('https://example.test/s/abc'), true);
  assert.equal(isExternal('http://example.test/'), true);
  for (const url of ['file:///etc/hosts', 'smb://host/share', 'javascript:alert(1)', 'recce://x', 'nonsense']) {
    assert.equal(isExternal(url), false, url);
  }
});

test('a new window: the Studio and the blank one it fills stay, the web goes out, the rest is refused', () => {
  assert.equal(mayOpenWindow('about:blank', origin), 'allow');
  assert.equal(mayOpenWindow('', origin), 'allow');
  assert.equal(mayOpenWindow(`${origin}/licenses/`, origin), 'allow');
  assert.equal(mayOpenWindow('https://example.test/', origin), 'external');
  assert.equal(mayOpenWindow('file:///etc/hosts', origin), 'deny');
});

test('the token replaces only the placeholder the shell put there', () => {
  assert.deepEqual(authorizationFor({ authorization: `Bearer ${PLACEHOLDER}`, Accept: 'x' }, 'tok'), {
    Accept: 'x',
    Authorization: 'Bearer tok'
  });
  assert.equal(authorizationFor({ Accept: 'x' }, 'tok'), null);
  assert.equal(authorizationFor({ Authorization: 'Bearer pasted' }, 'tok'), null);
  assert.equal(authorizationFor({ Authorization: `Bearer ${PLACEHOLDER}` }, ''), null);
});

test('the policy names the page’s own inline scripts by hash and allows no other', () => {
  const inline = '\n  window.a = 1;\n';
  const policy = contentSecurityPolicy(`<head><script>${inline}</script><script src="/a.js"></script></head>`);
  const hash = createHash('sha256').update(inline).digest('base64');
  const scripts = policy.split('; ').find((d) => d.startsWith('script-src '));
  assert.equal(scripts, `script-src 'self' 'wasm-unsafe-eval' 'sha256-${hash}'`);
  for (const wanted of ["default-src 'self'", "object-src 'none'", "base-uri 'self'", "frame-ancestors 'self'", "form-action 'self'"]) {
    assert.ok(policy.split('; ').includes(wanted), wanted);
  }
});

test('the preload stores the placeholder the main process replaces', () => {
  const preload = readFileSync(new URL('../preload.cjs', import.meta.url), 'utf8');
  assert.ok(preload.includes(`const PLACEHOLDER = '${PLACEHOLDER}';`));
});
