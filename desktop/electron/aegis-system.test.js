import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { createAegisSystem, events } from './aegis-system.js';

const st = (o = {}) => ({ running: true, wanted: true, problem: '', status: { positions: [], trades: [], ...o } });

test('entries, exits, problems and quiet hours become notifications', () => {
  assert.deepEqual(events(null, st({ positions: [{ id: 1, sleeve: 'asia', side: 1, lots: 0.1, entry: 2000, sl: 1990 }] })), []);
  const e1 = events(st(), st({ positions: [{ id: 1, sleeve: 'asia', side: 1, lots: 0.1, entry: 2000, sl: 1990 }] }));
  assert.equal(e1[0].title, 'Вход: asia');
  const e2 = events(st(), st({ trades: [{ sleeve: 'asia', closed: 't', pnl: 12.5, why: 'target' }] }));
  assert.match(e2[0].body, /\+12\.50/);
  const e3 = events(st(), { ...st(), problem: 'MT5 не отвечает' });
  assert.equal(e3[0].urgent, true);
  assert.equal(events({ ...st(), problem: 'x' }, st())[0].title, 'AEGIS: снова работает');
  assert.equal(events(st(), st({ quiet: true }))[0].title, 'Тихие часы');
});

test('autostart and notifications are switches saved to disk', () => {
  const d = mkdtempSync(path.join(tmpdir(), 'aegis-sys-'));
  let login = null; const sent = [];
  const app = { setLoginItemSettings: s => { login = s; }, getLoginItemSettings: () => login };
  const sys = createAegisSystem({ app, dataDir: d, notify: e => sent.push(e) });
  assert.equal(sys.get().autostart, false);
  sys.save({ autostart: true, notify: false });
  assert.deepEqual(login, { openAtLogin: true, args: ['--hidden'] });
  sys.watch(st()); sys.watch({ ...st(), problem: 'x' });
  assert.equal(sent.length, 0);
  const again = createAegisSystem({ app, dataDir: d, notify: e => sent.push(e) });
  assert.equal(again.get().autostart, true);
  again.save({ notify: true }); again.watch(st()); again.watch({ ...st(), problem: 'y' });
  assert.equal(sent.length, 1);
});
