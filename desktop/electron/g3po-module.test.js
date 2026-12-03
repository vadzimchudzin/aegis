import test from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { createG3poModule, installLocationsFromReg, G3PO_EXE } from './g3po-module.js';

const REG = `
HKEY_CURRENT_USER\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\other
    DisplayName    REG_SZ    Something Else
    InstallLocation    REG_SZ    C:\\Other

HKEY_CURRENT_USER\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\8f0b1c
    DisplayName    REG_SZ    GOLD-3Po Market Lab 1.2.2
    InstallLocation    REG_SZ    D:\\Apps\\G3Po
`;

test('the G3Po install folder is read from its uninstall entry only', () => {
  assert.deepEqual(installLocationsFromReg(REG), ['D:\\Apps\\G3Po']);
  assert.deepEqual(installLocationsFromReg(''), []);
});

function fakeFetch(routes) {
  return async url => {
    const r = routes[new URL(url).pathname + new URL(url).search] ?? routes[new URL(url).pathname];
    if (!r) throw new Error('ECONNREFUSED');
    return { status: r[0], json: async () => r[1] };
  };
}

const base = { appData: '/appdata', platform: 'win32', env: { LOCALAPPDATA: '/local' },
  execFile: (cmd, args, opts, cb) => cb(null, REG), readText: async () => JSON.stringify({ port: 8899 }) };

test('not installed and not running', async () => {
  const m = createG3poModule({ ...base, exists: async () => false, fetch: fakeFetch({}) });
  const s = await m.zones();
  assert.equal(s.installed, false); assert.equal(s.running, false); assert.deepEqual(s.zones, []);
  assert.equal(s.api, 'http://127.0.0.1:8899');
});

test('installed in a custom folder, running and licensed: zones come from its API', async () => {
  const want = path.join('D:\\Apps\\G3Po', G3PO_EXE);
  const m = createG3poModule({ ...base, exists: async f => f === want, fetch: fakeFetch({
    '/health': [200, { status: 'ok' }],
    '/v1/license/status': [200, { valid: true }],
    '/v1/chart/zones': [200, { zones: [{ low: 1, high: 2 }], lastPrice: 3, intervalMs: 900000, generatedAt: 'x' }]
  }) });
  const s = await m.zones();
  assert.equal(s.exe, want); assert.equal(s.licensed, true);
  assert.equal(s.zones.length, 1); assert.equal(s.lastPrice, 3);
});

test('running without a licence gives no zones and says why', async () => {
  const m = createG3poModule({ ...base, exists: async () => true, fetch: fakeFetch({
    '/health': [200, { status: 'ok' }], '/v1/license/status': [200, { valid: false, reason: 'expired' }] }) });
  const s = await m.zones();
  assert.equal(s.licensed, false); assert.equal(s.reason, 'expired'); assert.deepEqual(s.zones, []);
});

test('a broken settings file falls back to port 8787', async () => {
  const m = createG3poModule({ ...base, readText: async () => '{', exists: async () => false, fetch: fakeFetch({}) });
  assert.equal(await m.port(), 8787);
});

test('open: starts G3Po when installed, points to the download page when not', async () => {
  const spawned = [];
  const spawn = (exe, args) => { spawned.push(exe); return { unref() {} }; };
  const yes = createG3poModule({ ...base, exists: async () => true, spawn, fetch: fakeFetch({}) });
  assert.equal((await yes.open()).opened, true); assert.equal(spawned.length, 1);
  const no = createG3poModule({ ...base, exists: async () => false, spawn, fetch: fakeFetch({}) });
  const r = await no.open(); assert.equal(r.installed, false); assert.match(r.releases, /gold-3Po-\/releases/);
});
