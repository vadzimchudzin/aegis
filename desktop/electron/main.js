// AEGIS desktop: the trading system. The autotrader, the strategy studio with backtests and the
// agents (trade memory, Telegram operator, repair, research, the news scanner) run as their own
// Python processes; this shell starts, watches and commands them. GOLD-3Po is a separate product:
// when it is installed, AEGIS plugs it in as its zones-and-footprint module (see g3po-module.js).
import { app, BrowserWindow, dialog, ipcMain, net, Notification, protocol, safeStorage, screen, shell } from 'electron';
import { appendFileSync, existsSync, mkdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { registerAegisIpc } from './aegis-ipc.js';
import { createPanels } from './aegis-panels.js';
import { traderPath } from './aegis-trader.js';
import { createG3poModule, G3PO_RELEASES } from './g3po-module.js';

const SCHEME = 'aegis';
export const ORIGIN = `${SCHEME}://app`;
const uiDir = fileURLToPath(new URL('../ui/', import.meta.url));
const isSmokeTest = process.argv.includes('--smoke-test');

protocol.registerSchemesAsPrivileged([{ scheme: SCHEME, privileges: { standard: true, secure: true, supportFetchAPI: true } }]);
app.setName('AEGIS');
if (process.platform === 'win32') app.setAppUserModelId('com.vadimchudin.aegis.desktop');
const userDataPath = path.join(app.getPath('appData'), 'AEGIS Desktop');
app.setPath('userData', userDataPath);

const logDir = path.join(userDataPath, 'logs');
function log(scope, message) {
  try {
    mkdirSync(logDir, { recursive: true });
    appendFileSync(path.join(logDir, `app-${new Date().toISOString().slice(0, 10)}.log`), `${new Date().toISOString()} [${scope}] ${message}\n`);
  } catch { /* logging must never break the app */ }
}

let mainWindow = null;
let panels = null;

// URL.origin is "null" for a custom scheme, so compare the scheme and host instead.
export function isOwnUrl(value) {
  try { const u = new URL(value); return u.protocol === `${SCHEME}:` && u.host === 'app'; } catch { return false; }
}

// Only the top frame of our own window, on our own origin, may call the backend.
function allowed(event) {
  const frame = event.senderFrame;
  const ours = (mainWindow && event.sender === mainWindow.webContents) || (panels && panels.owns(event.sender));
  if (!ours || !frame || frame.parent) return false;
  return isOwnUrl(frame.url);
}

function serveUi() {
  protocol.handle(SCHEME, request => {
    const url = new URL(request.url);
    const rel = decodeURIComponent(url.pathname === '/' ? '/index.html' : url.pathname).replace(/^\/+/, '');
    const file = path.normalize(path.join(uiDir, rel));
    if (url.host !== 'app' || !file.startsWith(uiDir) || !existsSync(file)) return new Response('not found', { status: 404 });
    return net.fetch(pathToFileURL(file).toString());
  });
}

function registerG3poIpc() {
  const g3po = createG3poModule({ appData: app.getPath('appData') });
  const handle = (name, callback) => ipcMain.handle(`g3po:${name}`, event => {
    if (!allowed(event)) throw new Error('Запрос к модулю GOLD-3Po отклонён.');
    return callback();
  });
  handle('status', () => g3po.status());
  handle('zones', () => g3po.zones());
  handle('open', async () => {
    const result = await g3po.open();
    if (!result.installed) await shell.openExternal(G3PO_RELEASES);
    return result;
  });
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440, height: 900, minWidth: 1024, minHeight: 640, backgroundColor: '#161514', show: false,
    title: 'AEGIS', autoHideMenuBar: true,
    webPreferences: { preload: fileURLToPath(new URL('./preload.cjs', import.meta.url)), contextIsolation: true, sandbox: true, nodeIntegration: false }
  });
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    try { if (new URL(url).protocol === 'https:') void shell.openExternal(url); } catch { /* ignore */ }
    return { action: 'deny' };
  });
  mainWindow.webContents.on('will-navigate', (event, target) => {
    if (!isOwnUrl(target)) event.preventDefault();
  });
  // Started by Windows at login (--hidden): the trader resumes, the window waits in the taskbar.
  mainWindow.once('ready-to-show', () => { if (process.argv.includes('--hidden')) mainWindow.showInactive(), mainWindow.minimize(); else mainWindow.show(); });
  mainWindow.on('closed', () => { mainWindow = null; });
  return mainWindow.loadURL(`${ORIGIN}/`);
}

async function smokeTest() {
  const page = await net.fetch(`${ORIGIN}/`);
  const html = await page.text();
  if (!page.ok || !html.includes('aegisSuite') || !html.includes('g3poSuite')) throw new Error('The packaged UI is missing.');
  for (const asset of ['/styles.css', '/workstation.css', '/theme-boot.js', '/aegis-client.js', '/chart-client.js', '/chart-view.js', '/chart-core.js', '/settings-client.js', '/panel.html', '/panel-client.js', '/stats-core.js', '/studio-client.js', '/agents-client.js', '/g3po-client.js', '/diag-client.js', '/diag-view.js']) {
    const r = await net.fetch(ORIGIN + asset);
    if (!r.ok) throw new Error(`UI asset ${asset} returned HTTP ${r.status}.`);
  }
  if (app.isPackaged && !existsSync(traderPath(process.resourcesPath))) throw new Error('The packaged trader is missing.');
  process.stdout.write('AEGIS_ELECTRON_SMOKE_OK\n');
}

app.whenReady().then(async () => {
  serveUi();
  if (isSmokeTest) {
    try { await smokeTest(); app.exit(0); } catch (error) { process.stderr.write(String(error?.stack || error) + '\n'); app.exit(1); }
    return;
  }
  if (!app.requestSingleInstanceLock()) { app.quit(); return; }
  app.on('second-instance', () => { if (mainWindow) { if (mainWindow.isMinimized()) mainWindow.restore(); mainWindow.focus(); } });
  panels = createPanels({ BrowserWindow, screen, getMain: () => mainWindow, origin: ORIGIN, isOwnUrl,
    preload: fileURLToPath(new URL('./preload.cjs', import.meta.url)) });
  registerAegisIpc({ app, ipcMain, dialog, safeStorage, Notification, userDataPath, getWindow: () => mainWindow, allowed, log, panels });
  registerG3poIpc();
  await createWindow();
}).catch(error => {
  log('error', String(error?.stack || error));
  if (!isSmokeTest) dialog.showErrorBox('AEGIS', 'AEGIS не запустился.\n\n' + (error?.message || error));
  app.exit(1);
});

// The trader keeps running on its own; closing the window only closes the window.
app.on('window-all-closed', () => app.quit());
