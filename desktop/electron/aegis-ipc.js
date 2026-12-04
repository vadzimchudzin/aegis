// The Aegis backend for the desktop shell: the autotrader, the strategy studio and the agents.
// Each one is a separate Python process attached to the already-authorized MT5 terminal, so trading
// keeps going while the window is closed; the shell only starts, watches and commands them.
import { execFile } from 'node:child_process';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createAegisTrader, traderPath } from './aegis-trader.js';
import { createAegisStudio } from './aegis-studio.js';
import { createAegisAgents } from './aegis-agents.js';
import { createAegisAccount } from './aegis-account.js';
import { createAegisChart } from './aegis-chart.js';
import { createAegisSystem } from './aegis-system.js';

const HISTORY_FILTERS = [{ name: 'Минутки (CSV из MT5, parquet)', extensions: ['csv', 'txt', 'parquet'] }];

export function registerAegisIpc({ app, ipcMain, dialog, safeStorage, Notification = null, userDataPath, getWindow, allowed, log, panels = null }) {
  // Packaged: the PyInstaller build of desktop/aegis_trader.py. From a checkout: the repo's own
  // python/aegis_lab through the same entry point (AEGIS_PYTHON overrides py.exe -3.10).
  const repoPython = fileURLToPath(new URL('../../python/', import.meta.url));
  const entry = fileURLToPath(new URL('../aegis_trader.py', import.meta.url));
  const aegisDir = app.isPackaged ? process.resourcesPath : repoPython;
  const command = app.isPackaged ? traderPath(process.resourcesPath) : (process.env.AEGIS_PYTHON || 'py.exe');
  const devArgs = () => (app.isPackaged ? [] : [...(process.env.AEGIS_PYTHON ? [] : ['-3.10']), entry]);
  const studio = createAegisStudio({
    command, args: devArgs(), cwd: aegisDir, dataDir: userDataPath,
    defaultsDir: app.isPackaged ? path.join(process.resourcesPath, 'aegis-strategies') : fileURLToPath(new URL('../../strategies/', import.meta.url)),
    log: message => log('studio', message)
  });
  const account = createAegisAccount({ dataDir: userDataPath });
  const chart = createAegisChart({ command, args: devArgs(), cwd: aegisDir, dataDir: userDataPath, account, log: message => log('chart', message) });
  const trader = createAegisTrader({
    command, args: devArgs(), cwd: aegisDir, dataDir: userDataPath, account,
    newsFile: app.isPackaged ? path.join(process.resourcesPath, 'aegis-calendar.csv') : fileURLToPath(new URL('../../crates/aegis-core/data/calendar.csv', import.meta.url)),
    strategiesDir: studio.dir, shadowDir: path.join(userDataPath, 'shadow'),
    log: message => log('aegis', message)
  });
  // A new login or terminal applies to a running trader at once: it restarts on the new account.
  account.onChange(() => { if (trader.state().wanted) trader.restart('account changed'); });
  const secure = safeStorage.isEncryptionAvailable();
  const agents = createAegisAgents({
    command, args: devArgs(), cwd: aegisDir, dataDir: userDataPath,
    trader, strategiesDir: studio.dir, shadowDir: path.join(userDataPath, 'shadow'),
    encrypt: text => (secure ? `enc:${safeStorage.encryptString(text).toString('base64')}` : text),
    decrypt: text => (text.startsWith('enc:') ? safeStorage.decryptString(Buffer.from(text.slice(4), 'base64')) : text),
    log: message => log('agents', message)
  });

  const handle = (name, callback) => ipcMain.handle(`aegis:${name}`, (event, value) => {
    if (!allowed(event)) throw new Error('Запрос к Aegis отклонён.');
    return callback(value && typeof value === 'object' ? value : {}, event);
  });
  const BrowserWindowOf = event => { try { return event.sender.getOwnerBrowserWindow?.() || null; } catch { return null; } };
  const tell = (channel, payload) => { if (panels) panels.broadcast(channel, payload); else getWindow()?.webContents.send(channel, payload); };
  const pickFile = async (title, event) => {
    const owner = (event && BrowserWindowOf(event)) || getWindow();
    const r = await dialog.showOpenDialog(owner, { title, properties: ['openFile'], filters: HISTORY_FILTERS });
    return r.canceled ? null : r.filePaths[0];
  };

  const system = createAegisSystem({
    app, dataDir: userDataPath, log: message => log('system', message),
    notify: e => { if (Notification?.isSupported?.()) new Notification({ title: e.title, body: e.body, urgency: e.urgent ? 'critical' : 'normal' }).show(); }
  });
  // Notifications must not depend on the window polling: read the trader every 5 s.
  const watchTimer = setInterval(() => { try { system.watch(trader.state()); } catch { /* next tick */ } }, 5_000);
  watchTimer.unref?.();
  handle('state', () => trader.state());
  handle('system', () => system.get());
  // The decision journal: checked by the trader's own code (the same hashing that wrote it), then
  // exported for a spreadsheet or an auditor.
  const audit = (extra = []) => new Promise(resolve => {
    if (!existsSync(trader.files.journal)) return resolve({ ok: null, message: 'Журнал пуст: автотрейдер ещё не принимал решений.' });
    execFile(command, [...devArgs(), 'audit', trader.files.journal, ...extra], { cwd: aegisDir, windowsHide: true, timeout: 60_000 },
      (error, stdout) => resolve({ ok: !error, message: String(stdout || error?.message || '').trim().split('\n').pop() }));
  });
  handle('journal-verify', () => audit());
  handle('journal-export', async (value, event) => {
    const owner = (event && BrowserWindowOf(event)) || getWindow();
    const r = await dialog.showSaveDialog(owner, { title: 'Экспорт журнала решений', defaultPath: `aegis-journal-${new Date().toISOString().slice(0, 10)}.csv`,
      filters: [{ name: 'CSV', extensions: ['csv'] }, { name: 'JSON', extensions: ['json'] }] });
    if (r.canceled || !r.filePath) return null;
    return { ...(await audit([r.filePath.toLowerCase().endsWith('.json') ? '--json' : '--csv', r.filePath])), file: r.filePath };
  });
  handle('system-save', value => system.save(value));
  handle('account', () => account.get());
  handle('account-save', value => account.save(value));
  handle('account-pick-terminal', async () => {
    const r = await dialog.showOpenDialog(getWindow(), { title: 'Терминал MetaTrader 5 (terminal64.exe)', properties: ['openFile'], filters: [{ name: 'MetaTrader 5', extensions: ['exe'] }] });
    return r.canceled ? null : r.filePaths[0];
  });
  handle('chart', value => chart.read({ tf: value.tf, count: value.count, footprint: value.footprint }));
  handle('start', options => trader.start(options));
  handle('stop', () => trader.stop());
  handle('pause', ({ paused }) => trader.pause(paused === true));
  handle('flatten', () => trader.flatten());
  handle('reset-halt', () => trader.resetHalt());
  handle('studio-list', () => studio.list());
  handle('studio-save', value => studio.save(value));
  handle('studio-remove', value => studio.remove(value));
  handle('studio-backtest', async value => {
    const result = await studio.backtest(value);
    tell('aegis:backtest-done', { at: Date.now() });
    return result;
  });
  handle('panel-open', value => {
    if (!panels) throw new Error('Окна недоступны.');
    return panels.show(String(value.kind || ''));
  });
  handle('studio-optimize', value => studio.optimize(value));
  handle('studio-optimize-last', () => studio.lastOptimize());
  handle('studio-progress', () => studio.progress());
  handle('studio-last', () => studio.last());
  handle('studio-cancel', () => studio.cancel());
  handle('studio-pick-history', (value, event) => pickFile('История XAUUSD M1', event));
  handle('agents-state', () => agents.state());
  handle('agents-update', value => agents.update(value));
  handle('agents-start', () => agents.start());
  handle('agents-stop', () => agents.stop());
  handle('agents-research', value => agents.research(value.names));
  handle('agents-swarm-now', () => agents.swarmNow());
  handle('agents-review-now', () => agents.reviewNow());
  handle('agents-check-proposal', value => agents.checkProposal(String(value?.id || '')));
  handle('agents-swarm-toggle', value => agents.swarmToggle(value?.on === true));
  handle('agents-check-feeds', value => agents.checkFeeds(typeof value?.text === 'string' ? value.text : undefined));
  handle('agents-pick-history', () => pickFile('История XAUUSD M1 для исследователя'));
  handle('agents-pick-folder', async () => {
    const r = await dialog.showOpenDialog(getWindow(), { title: 'Папка памяти сделок', properties: ['openDirectory', 'createDirectory'] });
    return r.canceled ? null : r.filePaths[0];
  });

  try { chart.start(); } catch (error) { log('chart', `start failed: ${error?.message || error}`); }
  try { trader.resume(); } catch (error) { log('aegis', `resume failed: ${error?.message || error}`); }
  try { agents.resume(); } catch (error) { log('agents', `resume failed: ${error?.message || error}`); }
  app.on('will-quit', () => { clearInterval(watchTimer); agents.shutdown(); chart.stop(); });
  return { trader, studio, agents, account, chart, system };
}
