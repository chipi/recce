import { test } from 'node:test';
import assert from 'node:assert/strict';
import { damagedText } from '../src/lib/projects.ts';

test('a project that cannot be opened says why and that nothing is changed', () => {
  assert.equal(
    damagedText('its catalog is empty'),
    'This project cannot be opened: its catalog is empty. Nothing in its folder is changed.'
  );
});
