import { readFileSync, writeFileSync, renameSync, mkdirSync } from 'node:fs';
import path from 'node:path';

// The MT5 account AEGIS works with, the way G3Po does it: AEGIS attaches to the MT5 terminal that is
// already open and logged in. It never asks for a password and keeps no credentials. Only the
// terminal path (optional, to pick one of several installs), the symbol, the server time offset and
// the quiet hours are stored.
const FIELDS = ['terminal', 'symbol', 'serverOffset', 'quiet'];
const DEFAULTS = { terminal: '', symbol: 'XAUUSD', serverOffset: 7, quiet: '' };
const QUIET = /^\s*([01]?\d|2[0-3]):[0-5]\d\s*-\s*([01]?\d|2[0-3]):[0-5]\d\s*$/;

function readJson(file) {
  try { return JSON.parse(readFileSync(file, 'utf8')); } catch { return null; }
}

export function normalizeQuiet(text) {
  const parts = String(text || '').split(/[,;]/).map(p => p.trim()).filter(Boolean);
  for (const p of parts) if (!QUIET.test(p)) throw new Error(`Тихие часы: «${p}» не в формате ЧЧ:ММ-ЧЧ:ММ.`);
  return parts.map(p => p.replace(/\s+/g, '')).join(', ');
}

export function createAegisAccount({ dataDir }) {
  mkdirSync(dataDir, { recursive: true });
  const file = path.join(dataDir, 'aegis-account.json');
  const old = readJson(file) || {};
  let saved = { ...DEFAULTS };
  for (const key of FIELDS) if (old[key] !== undefined) saved[key] = old[key];
  const listeners = new Set();

  function write() {
    const tmp = `${file}.tmp`;
    writeFileSync(tmp, JSON.stringify(saved));
    renameSync(tmp, file);
  }
  // Credentials kept by an older version are dropped from disk on first start.
  if (old.password || old.login || old.server) write();

  return {
    get() {
      const view = {};
      for (const key of FIELDS) view[key] = saved[key];
      return view;
    },
    save(values = {}) {
      const next = { ...saved };
      if (typeof values.terminal === 'string') next.terminal = values.terminal.trim();
      if (typeof values.symbol === 'string' && values.symbol.trim()) next.symbol = values.symbol.trim();
      if (values.serverOffset !== undefined) {
        const offset = Number(values.serverOffset);
        if (!Number.isInteger(offset) || offset < -12 || offset > 14) throw new Error('Сдвиг времени сервера — целое число часов от −12 до 14.');
        next.serverOffset = offset;
      }
      if (values.quiet !== undefined) next.quiet = normalizeQuiet(values.quiet);
      saved = next;
      write();
      for (const listener of listeners) listener();
      return this.get();
    },
    // Command-line flags shared by the trader and the chart feed. No login, no password.
    args() {
      return [
        ...(saved.terminal ? ['--path', saved.terminal] : []),
        '--symbol', saved.symbol || 'XAUUSD',
        '--server-offset', String(saved.serverOffset ?? 7)
      ];
    },
    traderArgs() {
      return [...this.args(), ...(saved.quiet ? ['--quiet', saved.quiet] : [])];
    },
    env() { return {}; },
    onChange(listener) { listeners.add(listener); return () => listeners.delete(listener); }
  };
}
