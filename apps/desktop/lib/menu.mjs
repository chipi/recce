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

// Electron's own menu on macOS, with the switch in the app's part of it.
export function appMenu({ name, phones }) {
  const roles = (...names) => names.map((role) => ({ role }));
  const line = { type: 'separator' };
  return [
    {
      label: name,
      submenu: [...roles('about'), line, ...phones, line, ...roles('services'), line, ...roles('hide', 'hideOthers', 'unhide'), line, ...roles('quit')]
    },
    ...roles('fileMenu', 'editMenu', 'viewMenu', 'windowMenu')
  ];
}
