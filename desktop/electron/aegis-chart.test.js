import test from 'node:test';
import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { createAegisAccount } from './aegis-account.js';
import { createAegisChart } from './aegis-chart.js';

const dir = () => mkdtempSync(path.join(tmpdir(), 'aegis-chart-'));

test('the account attaches to the open MT5 like G3Po: no login, no password, old ones wiped', () => {
  const d = dir();
  writeFileSync(path.join(d, 'aegis-account.json'), JSON.stringify({ login: '68123456', server: 'RoboForex-ECN', password: 'enc:secret', symbol: 'XAUUSD' }));
  const account = createAegisAccount({ dataDir: d });
  assert.doesNotMatch(readFileSync(path.join(d, 'aegis-account.json'), 'utf8'), /secret|68123456/);
  const view = account.save({ terminal: ' C:/MT5/terminal64.exe ', quiet: '22:00-02:00 ,12:30-13:00' });
  assert.equal('password' in view, false);
  assert.equal(view.quiet, '22:00-02:00, 12:30-13:00');
  assert.deepEqual(account.env(), {});
  assert.deepEqual(account.args(), ['--path', 'C:/MT5/terminal64.exe', '--symbol', 'XAUUSD', '--server-offset', '7']);
  assert.deepEqual(account.traderArgs().slice(-2), ['--quiet', '22:00-02:00, 12:30-13:00']);
  assert.throws(() => account.save({ quiet: '25:00-01:00' }), /ЧЧ:ММ/);
  assert.equal(account.save({ quiet: 'ПТ 12:00 - 13:00, пн+ср 08:25-08:35, 2026-12-26, праздники', fridayClose: '16:30' }).quiet,
    'пт 12:00-13:00, пн+ср 08:25-08:35, 2026-12-26, праздники');
  assert.deepEqual(account.traderArgs().slice(-2), ['--friday-close', '16:30']);
  assert.throws(() => account.save({ quiet: 'xx 12:00-13:00' }), /ЧЧ:ММ/);
  assert.throws(() => account.save({ fridayClose: '18:00' }), /пятницу/);
});

test('the chart feed starts with the account, follows the timeframe and restarts on a new terminal', () => {
  const d = dir();
  const account = createAegisAccount({ dataDir: d });
  account.save({ terminal: 'C:/a/terminal64.exe' });
  const spawned = [];
  const spawn = (cmd, args, opts) => { const c = new EventEmitter(); c.kill = () => c.emit('exit', 0); spawned.push({ args, env: opts.env }); return c; };
  const chart = createAegisChart({ command: 'aegis-trader', dataDir: d, account, spawn, setTimer: () => 0, clearTimer: () => {} });
  chart.start();
  assert.equal(spawned.length, 1);
  assert.equal(spawned[0].args[0], 'feed');
  assert.ok(spawned[0].args.includes('--path'));
  assert.equal(spawned[0].args.includes('--login'), false);

  writeFileSync(chart.files.out, JSON.stringify({ written: new Date().toISOString(), ok: true, tf: 'M5', bars: [[1, 2, 3, 1, 2, 5]], tick: { bid: 1, ask: 1.2 }, account: { login: 7 } }));
  let r = chart.read({ tf: 'M5' });
  assert.equal(r.ready, true);
  assert.equal(r.bars.length, 1);
  r = chart.read({ tf: 'H1' });
  assert.equal(r.ready, false);
  assert.deepEqual(JSON.parse(readFileSync(chart.files.request, 'utf8')), { tf: 'H1', count: 600, footprint: false });

  account.save({ terminal: 'C:/b/terminal64.exe' });
  assert.equal(spawned.length, 2);
  assert.ok(spawned[1].args.includes('C:/b/terminal64.exe'));
  chart.stop();
});

test('a feed that reports a problem shows it', () => {
  const d = dir();
  const account = createAegisAccount({ dataDir: d });
  const chart = createAegisChart({ command: 'x', dataDir: d, account, spawn: () => Object.assign(new EventEmitter(), { kill() {} }), setTimer: () => 0, clearTimer: () => {} });
  writeFileSync(chart.files.out, JSON.stringify({ written: new Date().toISOString(), ok: false, problem: 'MT5 не запущен' }));
  assert.equal(chart.read({}).problem, 'MT5 не запущен');
});
