import { test } from 'node:test';
import assert from 'node:assert/strict';
import { codeIn, exchange, LINK_USED, takeCode } from '../src/lib/login.ts';

test('the code is read from the fragment only', () => {
  assert.equal(codeIn('#code=abc-123_x'), 'abc-123_x');
  assert.equal(codeIn('#other=1&code=z'), 'z');
  assert.equal(codeIn(''), null);
  assert.equal(codeIn('#section'), null);
  assert.equal(codeIn('#code='), null);
});

test('the code leaves the address at once, and only when there is one', () => {
  const said: string[] = [];
  const address = { pathname: '/projects/p', search: '?a=1', hash: '#code=abc' };
  assert.equal(takeCode(address, (url) => said.push(url)), 'abc');
  assert.deepEqual(said, ['/projects/p?a=1']);
  assert.equal(takeCode({ ...address, hash: '#top' }, (url) => said.push(url)), null);
  assert.equal(said.length, 1);
});

test('the code is exchanged over POST for the token', async () => {
  const sent: [string, RequestInit | undefined][] = [];
  const studio = (async (url: string, init?: RequestInit) => {
    sent.push([url, init]);
    return Response.json({ token: 't' });
  }) as typeof fetch;
  assert.equal(await exchange('abc', '/api/v1', studio), 't');
  assert.equal(sent[0][0], '/api/v1/login');
  assert.equal(sent[0][1]?.method, 'POST');
  assert.equal(sent[0][1]?.body, '{"code":"abc"}');
});

test('a refused code and a silent Studio say what to do', async () => {
  const refused = (async () => new Response('{}', { status: 403 })) as typeof fetch;
  await assert.rejects(exchange('abc', '', refused), { message: LINK_USED });
  const silent = (async () => Promise.reject(new TypeError('failed'))) as typeof fetch;
  await assert.rejects(exchange('abc', '', silent), /did not answer/);
});
