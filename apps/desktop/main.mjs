import { app, autoUpdater, BrowserWindow, dialog, ipcMain, Menu, nativeImage, Notification, session, shell, Tray } from 'electron';
import { spawn } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, writeFileSync, writeSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { findWork, quitQuestion, STOP } from './lib/activity.mjs';
import { contentSecurityPolicy, fromStudio, isStudioUrl, mayNavigate, mayOpenExternal, mayOpenWindow, originOf, tokenHeaders } from './lib/guard.mjs';
import { pollJobs, reduceJobs, trayText } from './lib/jobs.mjs';
import { refusedStart } from './lib/launch.mjs';
import { STOP_MS } from './lib/limits.mjs';
import { appMenu, helpItems, phonesItems, trayItems } from './lib/menu.mjs';
import { createPhones, NOT_CONFIRMED, phonesQuestion, SWITCH_ON } from './lib/phones.mjs';
import { addressesOf, choosePort, isTaken, PHONE_PORT, PHONE_PORT_TAKEN } from './lib/port.mjs';
import { quitGuard } from './lib/quit.mjs';
import { alreadyRunning, alreadyRunningMessage, buildArgs, childEnv, healthy, lastSaid, listeningLine, LogTail, mayRestart, resolveHome, resolveRuntime, stopChild, waitUntilReady, whileHeld } from './lib/service.mjs';
import { readSettings, writeSettings } from './lib/settings.mjs';

const START_MS = 60_000;
const POLL_MS = 10_000;
const ALLOWED = new Set(['clipboard-sanitized-write', 'fullscreen']);

// Here, and ending the process outright: Chromium starts its GPU process and opens its debugging
// port only after this file has run, and app.quit would let it get that far.
const refused = app.isPackaged && refusedStart(process.argv, process.env);
if (refused) {
  writeSync(2, `Recce Studio does not start with ${refused}: it could let another program act as this app.\n`);
  process.exit(1);
}

const here = import.meta.dirname;
const runtime = resolveRuntime({
  packaged: app.isPackaged,
  resources: process.resourcesPath,
  userHome: os.homedir(),
  repoRoot: path.resolve(here, '..', '..')
});
const home = resolveHome(process.env, os.homedir());

app.setName('Recce Studio');
// A Studio of its own home has a window of its own, beside the everyday one.
if (process.env.RECCE_DESKTOP_HOME) app.setPath('userData', `${home}-desktop`);

let service = null; // { port, origin, token }
let child = null;
let window = null;
let tray = null;
let ui = null;
let quitting = false;
let quitAgreed = false;
let network = false; // whether the service listens beyond loopback
const retired = new WeakSet(); // children stopped on purpose, which are not restarted
let restarts = [];
let passes = new Map();
let pollTimer = null;

const portFile = () => path.join(app.getPath('userData'), 'port.json');

function rememberedPort() {
  try {
    return JSON.parse(readFileSync(portFile(), 'utf8')).port;
  } catch {
    return undefined;
  }
}

const startService = () => whileHeld(startServiceOnce, { stop: () => quitting });

async function startServiceOnce() {
  const missing = app.isPackaged ? 'the app is incomplete: install it again' : 'run "make setup" in the repository';
  if (!existsSync(runtime.python)) throw new Error(`No Python at ${runtime.python}: ${missing}.`);
  const index = path.join(runtime.ui, 'index.html');
  if (!existsSync(index)) throw new Error(`No built Studio at ${runtime.ui}: run "npm run build" in apps/studio.`);
  const kept = rememberedPort();
  // A window on the phones' port would leave the phones none.
  const port = await choosePort(kept === PHONE_PORT ? undefined : kept);
  if (quitting) return;

  const tail = new LogTail();
  let listening = false;
  let exited = null;
  child = spawn(runtime.python, buildArgs({ runtime, home, port, network }), {
    cwd: runtime.cwd,
    env: childEnv(process.env, { packaged: app.isPackaged }),
    stdio: ['pipe', 'pipe', 'pipe']
  });
  const started = child;
  const read = (chunk) => {
    for (const line of tail.push(chunk)) {
      listening ||= listeningLine(line, port);
      process.stdout.write(`[studio] ${line}\n`);
    }
  };
  started.stdout.setEncoding('utf8').on('data', read);
  started.stderr.setEncoding('utf8').on('data', read);
  started.stdin.on('error', () => {});
  started.once('error', (err) => {
    tail.push(`${err.message}\n`);
    exited = -1;
  });
  // 'close', not 'exit': by then the last lines, which say why, have been read.
  started.once('close', (code, signal) => (exited = code ?? signal));
  console.log(`[shell] service pid ${started.pid}, port ${port}, home ${home}`);

  try {
    await waitUntilReady({ exited: () => exited, listening: () => listening, healthy: () => healthy(port), timeoutMs: START_MS });
    const token = process.env.RECCE_STUDIO_TOKEN || readFileSync(path.join(home, 'token'), 'utf8').trim();
    service = { port, origin: originOf(port), token };
  } catch (err) {
    retired.add(started);
    await stopChild(started, { graceMs: STOP_MS });
    const lines = tail.lines();
    const holder = alreadyRunning(lines);
    const message = holder ? alreadyRunningMessage(holder) : (lastSaid(lines) ?? err.message);
    throw Object.assign(new Error(message), { log: lines, holder });
  }
  mkdirSync(path.dirname(portFile()), { recursive: true });
  writeFileSync(portFile(), JSON.stringify({ port }));
  ui = contentSecurityPolicy(readFileSync(index, 'utf8'));
  started.once('exit', (code, signal) => retired.has(started) || void crashed(code ?? signal, tail));
}

async function restartService(wanted) {
  const was = service?.origin;
  service = null;
  if (child) {
    retired.add(child);
    await stopChild(child, { graceMs: STOP_MS });
  }
  network = wanted;
  await startService();
  if (was && window && service && service.origin !== was) {
    window.destroy();
    window = null;
    showWindow();
  }
}

const phones = createPhones({
  changed: () => setMenus(),
  blocked: async () => ((await isTaken(PHONE_PORT, addressesOf(os.networkInterfaces()))) ? PHONE_PORT_TAKEN : null),
  unserved: (why, from) => sayPhonesOff(why, from),
  confirm: async (from) => (await (from ? dialog.showMessageBox(from, phonesQuestion()) : dialog.showMessageBox(phonesQuestion()))).response === SWITCH_ON,
  wanted: () => readSettings(home).phones,
  save: (on) => writeSettings(home, { phones: on }),
  restart: async (on) => {
    try {
      await restartService(on);
    } catch (err) {
      // A held home fails the same way on loopback: keep the reason rather than try again.
      if (err.holder) throw Object.assign(err, { fatal: true });
      throw err;
    }
  },
  busy: async () => {
    if (!service) return null;
    const work = await findWork(get).catch(() => null);
    if (work && !work.length) return null;
    return `Not changed: ${work ? work.join('; ') : 'the Studio did not say whether work is running'}. Try again when it has ended.`;
  }
});

async function crashed(how, tail) {
  if (quitting) return;
  console.log(`[shell] the service ended (${how})`);
  const was = service?.origin;
  service = null;
  if (!mayRestart(restarts, Date.now())) {
    showError(`The Studio's service ended (${how}) and was restarted too often to try again.`, tail.lines());
    return;
  }
  restarts.push(Date.now());
  try {
    await phones.start();
  } catch (err) {
    showError(err.message, err.log ?? tail.lines());
    return;
  }
  if (quitting) return;
  if (window && service.origin === was) window.reload();
  else {
    window?.destroy();
    showWindow();
  }
}

function guardSession(ses) {
  const filter = { urls: ['http://127.0.0.1/*'] };
  ses.webRequest.onBeforeSendHeaders(filter, (details, done) => {
    const requestHeaders = tokenHeaders(details, service);
    done(requestHeaders ? { requestHeaders } : {});
  });
  ses.webRequest.onHeadersReceived(filter, (details, done) => {
    const headers = details.responseHeaders ?? {};
    const kind = Object.entries(headers).find(([k]) => k.toLowerCase() === 'content-type')?.[1]?.[0] ?? '';
    if (!service || !isStudioUrl(details.url, service.origin) || !kind.startsWith('text/html')) return done({});
    done({ responseHeaders: { ...headers, 'Content-Security-Policy': [ui] } });
  });
  const allowed = (url, permission) => !!service && ALLOWED.has(permission) && isStudioUrl(url, service.origin);
  ses.setPermissionRequestHandler((contents, permission, done) => done(allowed(contents.getURL(), permission)));
  ses.setPermissionCheckHandler((_, permission, requestingOrigin) => allowed(requestingOrigin, permission));
}

const preferences = () => ({
  partition: 'persist:studio',
  preload: path.join(here, 'preload.cjs'),
  contextIsolation: true,
  sandbox: true,
  nodeIntegration: false,
  additionalArguments: [`--recce-origin=${service.origin}`]
});

function lockContents(contents) {
  const stay = (event, url) => {
    if (!mayNavigate(url, service?.origin)) event.preventDefault();
  };
  contents.on('will-navigate', (event) => stay(event, event.url));
  contents.on('will-redirect', (event) => stay(event, event.url));
  contents.on('will-frame-navigate', (event) => {
    if (!event.isMainFrame) stay(event, event.url);
  });
  contents.on('will-attach-webview', (event) => event.preventDefault());
  contents.setWindowOpenHandler(({ url }) =>
    mayOpenWindow(url, service?.origin)
      ? { action: 'allow', overrideBrowserWindowOptions: { webPreferences: preferences() } }
      : { action: 'deny' }
  );
  // Without this a page that asks to stay (an upload is running) blocks closing without a word.
  contents.on('will-prevent-unload', (event) => {
    const leave = dialog.showMessageBoxSync({
      type: 'question',
      message: 'Files are still being sent to the Studio.',
      detail: 'Leaving now stops the sending.',
      buttons: ['Stay', 'Leave'],
      defaultId: 0,
      cancelId: 0
    });
    if (leave === 1) event.preventDefault();
    else quitting = quitAgreed = false;
  });
}

function showWindow(where = '/') {
  if (quitting || !service) return;
  if (window) {
    if (where !== '/') void window.loadURL(service.origin + where);
    if (window.isMinimized()) window.restore();
    window.show();
    window.focus();
    return;
  }
  window = new BrowserWindow({ width: 1320, height: 860, minWidth: 720, minHeight: 520, title: 'Recce Studio', webPreferences: preferences() });
  window.on('closed', () => (window = null));
  void window.loadURL(service.origin + where);
}

const escaped = (text) => text.replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c]);

function showError(message, lines = []) {
  console.log(`[shell] ${message}`);
  if (quitting) return;
  window?.destroy();
  const shown = new BrowserWindow({ width: 820, height: 520, title: 'Recce Studio did not start' });
  const page = `<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<body style="font: 13px system-ui; margin: 24px"><h3>${escaped(message)}</h3>
<pre style="white-space: pre-wrap; user-select: text">${escaped(lines.join('\n'))}</pre>`;
  void shown.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(page)}`);
  shown.on('closed', () => app.quit());
}

async function get(where) {
  const res = await fetch(`${service.origin}/api/v1${where}`, {
    headers: { Authorization: `Bearer ${service.token}` },
    signal: AbortSignal.timeout(5000)
  });
  if (!res.ok) throw Object.assign(new Error(`${where}: ${res.status}`), { status: res.status });
  return res.json();
}

async function poll() {
  try {
    if (service) {
      const { jobs, silent } = await pollJobs(get);
      const { state, ended } = reduceJobs(passes, jobs, silent);
      passes = state;
      const { title, tooltip } = trayText(state);
      tray.setTitle(title);
      tray.setToolTip(tooltip);
      for (const pass of ended) {
        notify(
          pass.state === 'done' ? 'Full pass finished' : 'Full pass failed',
          pass.projectName,
          () => showWindow(`/projects/${encodeURIComponent(pass.projectId)}/jobs`)
        );
      }
    }
  } catch (err) {
    console.log(`[shell] the passes could not be read: ${err.message}`);
  }
  if (!quitting) pollTimer = setTimeout(poll, POLL_MS);
}

function notify(title, body, onClick) {
  if (!Notification.isSupported()) return;
  const notice = new Notification({ title, body });
  if (onClick) notice.on('click', onClick);
  notice.show();
}

function makeTray() {
  // A template image is black: only macOS recolours it for a dark bar.
  const mac = process.platform === 'darwin';
  const found = nativeImage.createFromPath(path.join(here, 'assets', mac ? 'trayTemplate.png' : 'icon.png'));
  const icon = mac ? found : found.resize({ width: 22, height: 22 });
  if (mac) icon.setTemplateImage(true);
  tray = new Tray(icon);
  tray.setToolTip('Recce Studio');
}

function setMenus() {
  if (!tray) return;
  const items = () => phonesItems(phones.state(), (on) => void switchPhones(on));
  tray.setContextMenu(Menu.buildFromTemplate(trayItems({ phones: items(), open: () => showWindow(), quit: () => app.quit() })));
  const help = helpItems({ show: showWindow, openExternal: (url) => void shell.openExternal(url) });
  if (process.platform === 'darwin') Menu.setApplicationMenu(Menu.buildFromTemplate(appMenu({ name: app.name, phones: items(), help })));
}

async function changePhones(on, from) {
  try {
    return await phones.set(on, from);
  } catch (err) {
    // Neither way started: there is no page left to tell.
    showError(err.message, err.log);
    throw err;
  }
}

// From a menu: the window is shown, so that the question and the answer have a place.
async function switchPhones(on) {
  // The menu has ticked itself already; it says what is so until the change is made.
  setMenus();
  showWindow();
  const { problem } = await changePhones(on, window).catch(() => ({}));
  // Why the network is not served has been said; running work is said only here.
  if (problem?.startsWith('Not changed:') && problem !== NOT_CONFIRMED) {
    void dialog.showMessageBox(window, { type: 'info', message: problem });
  }
}

// At a start there is no window yet: the box waits for the turn after the one that shows it.
function sayPhonesOff(why, from) {
  const message = why === PHONE_PORT_TAKEN ? why : `Phones stay off: ${why}`;
  console.log(`[shell] ${message}`);
  setImmediate(() => {
    const over = from ?? window;
    const box = { type: 'warning', message };
    void (over ? dialog.showMessageBox(over, box) : dialog.showMessageBox(box));
  });
}

function bridge() {
  // Only the Studio's own page may ask, whatever else ever ends up in a window.
  ipcMain.handle('recce:phones', async (event, on) => {
    if (!fromStudio(event.senderFrame?.url, service?.origin)) throw new Error('refused');
    if (typeof on !== 'boolean') return phones.state();
    return changePhones(on, BrowserWindow.fromWebContents(event.sender));
  });
  ipcMain.on('recce:open-external', (event, url) => {
    if (mayOpenExternal({ senderUrl: event.senderFrame?.url, url }, service?.origin)) void shell.openExternal(url);
  });
}

async function askToQuit() {
  const work = service ? await findWork(get).catch(() => null) : [];
  const question = quitQuestion(work);
  if (question) {
    console.log(`[shell] asking before quit: ${work ? work.join('; ') : 'the work is unknown'}`);
    const { response } = await dialog.showMessageBox(question);
    if (response !== STOP) {
      // Hidden, not closed: closing would cut what the page itself is sending.
      for (const open of BrowserWindow.getAllWindows()) open.hide();
      return;
    }
  }
  quitAgreed = true;
  app.quit();
}

function watchForUpdates() {
  const { updateFeed } = readSettings(home);
  if (!app.isPackaged || !updateFeed) return;
  autoUpdater.on('error', (err) => console.log(`[shell] update: ${err.message}`));
  autoUpdater.on('update-downloaded', () => notify('Recce Studio has an update', 'It is applied the next time the app starts.'));
  try {
    autoUpdater.setFeedURL({ url: updateFeed, serverType: 'json' });
    autoUpdater.checkForUpdates();
  } catch (err) {
    console.log(`[shell] update: ${err.message}`);
  }
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => showWindow());
  app.on('activate', () => showWindow());
  app.on('web-contents-created', (_, contents) => lockContents(contents));
  // With a tray the service goes on, for phones and passes, after the window is closed.
  app.on('window-all-closed', () => {
    if (!['darwin', 'win32'].includes(process.platform)) app.quit();
  });
  const mayQuit = quitGuard({ agreed: () => quitAgreed, ask: askToQuit });
  app.on('before-quit', (event) => {
    if (mayQuit(event)) quitting = true;
  });
  // After the windows have closed, so a page could still hold them open.
  app.on('will-quit', (event) => {
    quitting = true;
    clearTimeout(pollTimer);
    if (!child || child.exitCode !== null || child.signalCode !== null) return;
    event.preventDefault();
    const pid = child.pid;
    void stopChild(child, { graceMs: STOP_MS }).then((how) => {
      console.log(`[shell] service pid ${pid} ${how}`);
      app.quit();
    });
  });

  void app.whenReady().then(async () => {
    if (!app.isPackaged) app.dock?.setIcon(path.join(here, 'assets', 'icon.png'));
    guardSession(session.fromPartition('persist:studio'));
    bridge();
    makeTray();
    setMenus();
    try {
      await phones.start();
    } catch (err) {
      showError(err.message, err.log);
      return;
    }
    showWindow();
    void poll();
    watchForUpdates();
  });
}
