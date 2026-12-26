import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import {
  authorizationFor, contentSecurityPolicy, fromStudio, isExternal, isStudioUrl, mayNavigate, mayOpenExternal, mayOpenWindow, originOf,
  PLACEHOLDER, tokenHeaders
} from '../lib/guard.mjs';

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

test('a new window: the Studio’s and the blank one it fills, and nothing elsewhere', () => {
  assert.equal(mayOpenWindow('about:blank', origin), true);
  assert.equal(mayOpenWindow('', origin), true);
  assert.equal(mayOpenWindow(`${origin}/licenses/`, origin), true);
  assert.equal(mayOpenWindow('https://example.test/?d=secret', origin), false);
  assert.equal(mayOpenWindow('file:///etc/hosts', origin), false);
  assert.equal(mayOpenWindow('about:blank', undefined), false);
});

test('a window goes nowhere but the Studio', () => {
  assert.equal(mayNavigate(`${origin}/x`, origin), true);
  assert.equal(mayNavigate('https://example.test/', origin), false);
  assert.equal(mayNavigate(`${origin}/x`, undefined), false);
});

test('only a Studio page is listened to', () => {
  assert.equal(fromStudio(`${origin}/pairing`, origin), true);
  for (const from of [undefined, '', 'https://example.test/', 'data:text/html,x', 'about:blank']) assert.equal(fromStudio(from, origin), false);
  assert.equal(fromStudio(`${origin}/`, undefined), false);
});

test('the browser gets a web address elsewhere, asked for by a Studio page', () => {
  const asked = (url, senderUrl = `${origin}/`) => mayOpenExternal({ senderUrl, url }, origin);
  assert.equal(asked('https://example.test/s/1'), true);
  for (const url of [`${origin}/x`, 'file:///etc/hosts', 'smb://h/s', 7, undefined]) assert.equal(asked(url), false, String(url));
  assert.equal(asked('https://example.test/', 'https://example.test/'), false);
});

test('the token goes to the Studio’s API alone', () => {
  const service = { origin, token: 'tok' };
  const headers = { Authorization: `Bearer ${PLACEHOLDER}` };
  assert.deepEqual(tokenHeaders({ url: `${origin}/api/v1/projects`, requestHeaders: headers }, service), { Authorization: 'Bearer tok' });
  for (const url of [`${origin}/pairing`, 'http://127.0.0.1:5001/api/v1/projects', 'https://example.test/api/']) {
    assert.equal(tokenHeaders({ url, requestHeaders: headers }, service), null, url);
  }
  assert.equal(tokenHeaders({ url: `${origin}/api/v1/projects`, requestHeaders: headers }, null), null);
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
