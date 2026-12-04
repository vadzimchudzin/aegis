import { readFileSync, writeFileSync, renameSync, mkdirSync } from 'node:fs';
import path from 'node:path';

// The MT5 account AEGIS works with: which terminal, which login, which server. The password is
// encrypted with the system keychain (Electron safeStorage) and only ever handed to our own
// processes through the environment, never on a command line and never back to the window.
const FIELDS = ['terminal', 'login', 'server', 'symbol', 'serverOffset'];
const DEFAULTS = { terminal: '', login: '', server: '', symbol: 'XAUUSD', serverOffset: 7, password: '' };

function readJson(file) {
  try { return JSON.parse(readFileSync(file, 'utf8')); } catch { return null; }
}

export function createAegisAccount({ dataDir, encrypt = text => text, decrypt = text => text }) {
  mkdirSync(dataDir, { recursive: true });
  const file = path.join(dataDir, 'aegis-account.json');
  let saved = { ...DEFAULTS, ...(readJson(file) || {}) };
  const listeners = new Set();

  function write() {
    const tmp = `${file}.tmp`;
    writeFileSync(tmp, JSON.stringify(saved));
    renameSync(tmp, file);
  }

  function password() {
    if (!saved.password) return '';
    try { return decrypt(saved.password); } catch { return ''; }
  }

  return {
    // What the window may see: everything but the password.
    get() {
      const view = {};
      for (const key of FIELDS) view[key] = saved[key];
      view.hasPassword = Boolean(saved.password);
      return view;
    },
    save(values = {}) {
      const next = { ...saved };
      if (typeof values.terminal === 'string') next.terminal = values.terminal.trim();
      if (values.login !== undefined) {
        const login = String(values.login).trim();
        if (login && !/^\d{1,12}$/.test(login)) throw new Error('Логин MT5 — это номер счёта, только цифры.');
        next.login = login;
      }
      if (typeof values.server === 'string') next.server = values.server.trim();
      if (typeof values.symbol === 'string' && values.symbol.trim()) next.symbol = values.symbol.trim();
      if (values.serverOffset !== undefined) {
        const offset = Number(values.serverOffset);
        if (!Number.isInteger(offset) || offset < -12 || offset > 14) throw new Error('Сдвиг времени сервера — целое число часов от −12 до 14.');
        next.serverOffset = offset;
      }
      if (typeof values.password === 'string' && values.password) next.password = encrypt(values.password);
      if (values.forgetPassword === true) next.password = '';
      saved = next;
      write();
      for (const listener of listeners) listener();
      return this.get();
    },
    // Command-line flags shared by the trader and the chart feed.
    args() {
      return [
        ...(saved.terminal ? ['--path', saved.terminal] : []),
        ...(saved.login ? ['--login', String(saved.login)] : []),
        ...(saved.server ? ['--server', saved.server] : []),
        '--symbol', saved.symbol || 'XAUUSD',
        '--server-offset', String(saved.serverOffset ?? 7)
      ];
    },
    env() {
      const secret = password();
      return secret ? { AEGIS_MT5_PASSWORD: secret } : {};
    },
    onChange(listener) { listeners.add(listener); return () => listeners.delete(listener); }
  };
}
