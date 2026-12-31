import { PHONE_PORT, PHONE_PORT_TAKEN } from './port.mjs';

export const PHONES_LABEL = 'Let phones reach this Studio';

const short = (problem) => {
  const said = problem === PHONE_PORT_TAKEN ? `another program is using port ${PHONE_PORT}` : problem;
  return said.length > 70 ? `Off: ${said.slice(0, 69)}…` : `Off: ${said}`;
};

// The switch as it stands, checked only while phones are served, and why it is off when that is
// not the person's choice.
export function phonesItems({ listening, problem }, toggle) {
  return [
    { id: 'phones', type: 'checkbox', label: PHONES_LABEL, checked: listening, click: (item) => toggle(item.checked) },
    ...(problem ? [{ label: short(problem), enabled: false }] : [])
  ];
}

export function trayItems({ phones, open, quit }) {
  return [{ label: 'Open Recce Studio', click: open }, { type: 'separator' }, ...phones, { type: 'separator' }, { label: 'Quit', click: quit }];
}

export const GUIDE_URL = 'https://github.com/chipi/recce/tree/main/docs/guide';

// `show` opens a page of the Studio's in the window, `openExternal` an address in the browser.
export function helpItems({ show, openExternal }) {
  return [
    { label: 'User guide', click: () => openExternal(GUIDE_URL) },
    { type: 'separator' },
    { label: 'About and version', click: () => show('/about') },
    { label: 'Licences', click: () => show('/about/licences') }
  ];
}

// Electron's own menu on macOS, with the switch in the app's part of it.
export function appMenu({ name, phones, help }) {
  const roles = (...names) => names.map((role) => ({ role }));
  const line = { type: 'separator' };
  return [
    {
      label: name,
      submenu: [...roles('about'), line, ...phones, line, ...roles('services'), line, ...roles('hide', 'hideOthers', 'unhide'), line, ...roles('quit')]
    },
    ...roles('fileMenu', 'editMenu', 'viewMenu', 'windowMenu'),
    { role: 'help', submenu: help }
  ];
}
