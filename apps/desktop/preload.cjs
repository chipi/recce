// Sandboxed: it can require nothing of the app's own, so the placeholder of lib/guard.mjs is repeated.
const { contextBridge, ipcRenderer } = require('electron');

const PLACEHOLDER = 'desktop-shell';
const origin = process.argv.find((a) => a.startsWith('--recce-origin='))?.slice('--recce-origin='.length);

if (location.origin === origin) {
  // The page asks for nothing while it holds a token; the main process puts the real one on the wire.
  localStorage.setItem('recce.studio.token', PLACEHOLDER);

  contextBridge.exposeInMainWorld('recceDesktop', {
    // No argument reads the setting; true or false changes it and restarts the service.
    phones: (on) => ipcRenderer.invoke('recce:phones', on)
  });

  // A link leaves for the system's browser only on a person's own click: a script's is not trusted,
  // and no other way out of the Studio opens anything.
  addEventListener(
    'click',
    (event) => {
      if (!event.isTrusted) return;
      const link = event.composedPath().find((node) => node.tagName === 'A' && node.href);
      if (!link) return;
      const to = new URL(link.href, location.href);
      if (to.origin === origin || (to.protocol !== 'http:' && to.protocol !== 'https:')) return;
      event.preventDefault();
      ipcRenderer.send('recce:open-external', to.href);
    },
    true
  );
}
