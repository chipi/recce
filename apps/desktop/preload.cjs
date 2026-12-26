// Sandboxed: it can require nothing of the app's own, so the placeholder of lib/guard.mjs is repeated.
const { contextBridge, ipcRenderer } = require('electron');

const PLACEHOLDER = 'desktop-shell';
const origin = process.argv.find((a) => a.startsWith('--recce-origin='))?.slice('--recce-origin='.length);

if (location.origin === origin) {
  // The page asks for nothing while it holds a token; the main process puts the real one on the wire.
  localStorage.setItem('recce.studio.token', PLACEHOLDER);

  contextBridge.exposeInMainWorld('recceDesktop', {
    chooseFolder: () => ipcRenderer.invoke('recce:choose-folder'),
    notify: (title, body) => ipcRenderer.invoke('recce:notify', title, body),
    revealPath: (target) => ipcRenderer.invoke('recce:reveal', target),
    // No argument reads the setting; true or false changes it and restarts the service.
    phones: (on) => ipcRenderer.invoke('recce:phones', on)
  });
}
