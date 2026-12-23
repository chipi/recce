import { test } from 'node:test';
import assert from 'node:assert/strict';
import { parseFrame, splitFrames } from '../src/lib/sse.ts';

test('a frame gives its type, data and sequence number', () => {
  assert.deepEqual(parseFrame('id: 7\nevent: photo_received\ndata: {"photo_id":"000001.png"}'), {
    type: 'photo_received',
    data: { photo_id: '000001.png' },
    seq: 7
  });
});

test('comments, keepalives and frames without data give nothing', () => {
  assert.equal(parseFrame(': connected'), null);
  assert.equal(parseFrame(': keepalive'), null);
  assert.equal(parseFrame('event: x'), null);
});

test('data split over lines joins with newlines; data that is not JSON is dropped', () => {
  assert.deepEqual(parseFrame('event: a\ndata: [1,\ndata: 2]')?.data, [1, 2]);
  assert.equal(parseFrame('event: a\ndata: {oops'), null);
});

test('a frame without an id has no sequence number', () => {
  assert.equal('seq' in (parseFrame('event: a\ndata: 1') ?? {}), false);
});

test('frames split on a blank line, CRLF included, and the partial rest is kept', () => {
  const { frames, rest } = splitFrames('event: a\r\ndata: 1\r\n\r\nevent: b\ndata: 2\n\nevent: c\nda');
  assert.deepEqual(frames, ['event: a\ndata: 1', 'event: b\ndata: 2']);
  assert.equal(rest, 'event: c\nda');
});
