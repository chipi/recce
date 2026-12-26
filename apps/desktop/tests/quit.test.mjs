import assert from 'node:assert/strict';
import { test } from 'node:test';
import { quitGuard } from '../lib/quit.mjs';

const event = () => {
  const made = { prevented: false, preventDefault: () => (made.prevented = true) };
  return made;
};

test('a quit asked for by the question comes after before-quit has returned', async () => {
  let agreed = false;
  let asked = 0;
  const nested = [];
  const guard = quitGuard({
    agreed: () => agreed,
    ask: async () => {
      asked++;
      agreed = true;
      nested.push(guard(event()));
    }
  });
  const first = event();
  assert.equal(guard(first), false);
  assert.equal(first.prevented, true);
  assert.equal(asked, 0, 'nothing quits from inside the event');
  await new Promise(setImmediate);
  assert.deepEqual(nested, [true]);
});

test('one question at a time, and again after it was answered with keeping on', async () => {
  let asked = 0;
  let answer;
  const guard = quitGuard({ agreed: () => false, ask: () => (asked++, new Promise((r) => (answer = r))) });
  guard(event());
  guard(event());
  await new Promise(setImmediate);
  assert.equal(asked, 1);
  answer();
  await new Promise(setImmediate);
  guard(event());
  await new Promise(setImmediate);
  assert.equal(asked, 2);
});
