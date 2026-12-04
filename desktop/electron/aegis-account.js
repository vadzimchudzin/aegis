import { readFileSync, writeFileSync, renameSync, mkdirSync } from 'node:fs';
import path from 'node:path';

// The MT5 account AEGIS works with, the way G3Po does it: AEGIS attaches to the MT5 terminal that is
// already open and logged in. It never asks for a password and keeps no credentials. Only the
// terminal path (optional, to pick one of several installs), the symbol, the server time offset and
// the quiet hours are stored.
const FIELDS = ['terminal', 'symbol', 'serverOffset', 'quiet', 'fridayClose'];
const DEFAULTS = { terminal: '', symbol: 'XAUUSD', serverOffset: 7, quiet: '', fridayClose: '' };
const HM = '([01]?\\d|2[0-3]):[0-5]\\d';
const DAY = '(пн|вт|ср|чт|пт|сб|вс|mon|tue|wed|thu|fri|sat|sun)';
// 22:00-02:00 · пт 16:30-17:00 · пн+ср 12:30-13:00 · пн-пт 12:00-12:30 · 2026-12-26 · праздники
const QUIET = new RegExp(`^(${DAY}([+-]${DAY})*\\s+)?${HM}\\s*-\\s*${HM}$|^\\d{4}-\\d{2}-\\d{2}$|^(праздники|holidays)$`, 'i');

function readJson(file) {
  try { return JSON.parse(readFileSync(file, 'utf8')); } catch { return null; }
}

export function normalizeQuiet(text) {
  const parts = String(text || '').split(/[,;]/).map(p => p.trim()).filter(Boolean);
  for (const p of parts) if (!QUIET.test(p)) throw new Error(`Тихие часы: «${p}» не в формате ЧЧ:ММ-ЧЧ:ММ, «пт ЧЧ:ММ-ЧЧ:ММ», дата ГГГГ-ММ-ДД или «праздники».`);
  return parts.map(p => p.toLowerCase().replace(/\s*-\s*/g, '-').replace(/\s+/g, ' ')).join(', ');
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
      if (values.fridayClose !== undefined) {
        const f = String(values.fridayClose || '').trim();
        if (f && !/^(1[2-6]):[0-5]\d$/.test(f)) throw new Error('Закрытие в пятницу: время с 12:00 до 16:59 по Нью-Йорку.');
        next.fridayClose = f;
      }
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
      return [...this.args(), ...(saved.quiet ? ['--quiet', saved.quiet] : []), ...(saved.fridayClose ? ['--friday-close', saved.fridayClose] : [])];
    },
    env() { return {}; },
    onChange(listener) { listeners.add(listener); return () => listeners.delete(listener); }
  };
}
