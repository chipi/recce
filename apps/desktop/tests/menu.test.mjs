import assert from 'node:assert/strict';
import { test } from 'node:test';
import { appMenu, phonesItems, PHONES_LABEL, trayItems } from '../lib/menu.mjs';
import { PHONE_PORT_TAKEN } from '../lib/port.mjs';

test('the switch is checked while phones are served, and a click asks for the other', () => {
  const asked = [];
  const [off] = phonesItems({ listening: false, problem: null }, (on) => asked.push(on));
  assert.deepEqual([off.label, off.type, off.checked], [PHONES_LABEL, 'checkbox', false]);
  off.click({ checked: true });
  assert.deepEqual(asked, [true]);
  assert.equal(phonesItems({ listening: true, problem: null })[0].checked, true);
});

test('why they are off stands beside it', () => {
  const [, line] = phonesItems({ listening: false, problem: PHONE_PORT_TAKEN });
  assert.deepEqual(line, { label: 'Off: another program is using port 8710', enabled: false });
  assert.ok(phonesItems({ listening: false, problem: 'x'.repeat(200) })[1].label.length <= 75);
});

test('both menus carry it', () => {
  const phones = phonesItems({ listening: false, problem: null });
  assert.ok(trayItems({ phones }).some((i) => i.id === 'phones'));
  assert.ok(appMenu({ name: 'Recce Studio', phones })[0].submenu.some((i) => i.id === 'phones'));
});
