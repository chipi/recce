import assert from 'node:assert/strict';
import { test } from 'node:test';
import { isExternal, mayNavigate, originOf } from '../lib/guard.mjs';
import { appMenu, GUIDE_URL, helpItems, phonesItems, PHONES_LABEL, trayItems } from '../lib/menu.mjs';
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
  assert.ok(appMenu({ name: 'Recce Studio', phones, help: [] })[0].submenu.some((i) => i.id === 'phones'));
});

test('the Help menu leads to the guide, the version and the licences', () => {
  const asked = [];
  const help = helpItems({ show: (where) => asked.push(['show', where]), openExternal: (url) => asked.push(['browser', url]) });
  assert.deepEqual(help.map((i) => i.label ?? i.type), ['User guide', 'separator', 'About and version', 'Licences']);
  help.filter((i) => i.click).forEach((i) => i.click());
  assert.deepEqual(asked, [['browser', GUIDE_URL], ['show', '/about'], ['show', '/about/licences']]);
  const menu = appMenu({ name: 'Recce Studio', phones: [], help });
  assert.equal(menu.at(-1).role, 'help');
  assert.equal(menu.at(-1).submenu, help);
  assert.equal(menu[0].submenu[0].role, 'about');
});

test('its pages are the Studio’s own and the guide is not', () => {
  const origin = originOf(4321);
  for (const page of ['/about', '/about/licences']) assert.ok(mayNavigate(origin + page, origin));
  assert.ok(isExternal(GUIDE_URL) && !mayNavigate(GUIDE_URL, origin));
});
