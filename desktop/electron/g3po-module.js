// GOLD-3Po as a module of Aegis. The two are separate products with separate installers: G3Po is
// the zones-and-footprint analyser, Aegis the trading system. When G3Po is installed on the same
// computer, Aegis finds it, starts it next to itself and reads its liquidity zones from G3Po's own
// local API (127.0.0.1, the port in G3Po's settings). Nothing is shared but that API.
import path from 'node:path';
import { readFile, access } from 'node:fs/promises';
import { execFile as nodeExecFile, spawn as nodeSpawn } from 'node:child_process';

export const G3PO_PRODUCT = 'GOLD-3Po Market Lab';
export const G3PO_PACKAGE = 'gold-3po-market-lab';
export const G3PO_EXE = 'GOLD-3Po Market Lab.exe';
export const G3PO_RELEASES = 'https://github.com/vadzimchudzin/gold-3Po-/releases';
const DEFAULT_PORT = 8787;

// "InstallLocation    REG_SZ    C:\Users\...\gold-3po-market-lab" lines from `reg query`, for the
// uninstall entry whose DisplayName is G3Po. A custom install folder is found the same way.
export function installLocationsFromReg(text) {
  const out = [];
  let block = [];
  const flush = () => {
    if (block.some(line => /DisplayName\s+REG_SZ\s+GOLD-3Po Market Lab\b/.test(line))) {
      const loc = block.map(line => line.match(/InstallLocation\s+REG_SZ\s+(.+)$/)).find(Boolean);
      if (loc) out.push(loc[1].trim());
    }
    block = [];
  };
  for (const line of String(text || '').split(/\r?\n/)) {
    if (/^HKEY_/.test(line)) flush();
    block.push(line);
  }
  flush();
  return out;
}

export function createG3poModule({ env = process.env, platform = process.platform, appData, fetch = globalThis.fetch,
  execFile = nodeExecFile, spawn = nodeSpawn, exists = file => access(file).then(() => true, () => false),
  readText = file => readFile(file, 'utf8'), timeoutMs = 2500 } = {}) {
  const settingsFile = path.join(appData, G3PO_PRODUCT, 'settings.json');

  async function port() {
    try {
      const value = Number(JSON.parse(await readText(settingsFile)).port);
      return Number.isInteger(value) && value >= 1024 && value <= 65535 ? value : DEFAULT_PORT;
    } catch { return DEFAULT_PORT; }
  }

  async function findExe() {
    if (platform !== 'win32') return null;
    const candidates = [];
    if (env.LOCALAPPDATA) candidates.push(path.join(env.LOCALAPPDATA, 'Programs', G3PO_PACKAGE, G3PO_EXE));
    const reg = await new Promise(resolve => {
      execFile('reg', ['query', 'HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall', '/s'], { windowsHide: true, maxBuffer: 8 << 20 },
        (error, stdout) => resolve(error ? '' : stdout));
    });
    for (const dir of installLocationsFromReg(reg)) candidates.push(path.join(dir, G3PO_EXE));
    for (const file of candidates) if (await exists(file)) return file;
    return null;
  }

  async function get(base, route) {
    const response = await fetch(base + route, { signal: AbortSignal.timeout(timeoutMs) });
    let body = null;
    try { body = await response.json(); } catch { body = null; }
    return { status: response.status, body };
  }

  async function status() {
    const exe = await findExe();
    const base = `http://127.0.0.1:${await port()}`;
    let running = false, licensed = false, reason = null;
    try {
      const health = await get(base, '/health');
      running = health.status === 200 && health.body?.status === 'ok';
      if (running) {
        const licence = await get(base, '/v1/license/status');
        licensed = licence.body?.valid === true;
        reason = licensed ? null : licence.body?.reason || 'license_required';
      }
    } catch { running = false; }
    return { installed: Boolean(exe), exe, running, licensed, reason, api: base };
  }

  async function zones() {
    const s = await status();
    if (!s.running || !s.licensed) return { ...s, zones: [] };
    try {
      const r = await get(s.api, '/v1/chart/zones?symbol=XAUUSD&source=mt5');
      if (r.status !== 200) return { ...s, zones: [], error: r.body?.error || `HTTP ${r.status}` };
      return { ...s, zones: Array.isArray(r.body?.zones) ? r.body.zones : [], lastPrice: r.body?.lastPrice ?? null,
        intervalMs: r.body?.intervalMs ?? null, generatedAt: r.body?.generatedAt ?? null };
    } catch (error) {
      return { ...s, zones: [], error: error?.message || String(error) };
    }
  }

  // G3Po holds a single-instance lock, so starting it again only brings its window forward.
  async function open() {
    const exe = await findExe();
    if (!exe) return { opened: false, installed: false, releases: G3PO_RELEASES };
    spawn(exe, [], { detached: true, stdio: 'ignore' }).unref();
    return { opened: true, installed: true };
  }

  return { status, zones, open, port, findExe };
}
