import test from 'node:test';
import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { createAegisAccount } from './aegis-account.js';
import { createAegisChart } from './aegis-chart.js';

const dir = () => mkdtempSync(path.join(tmpdir(), 'aegis-chart-'));

test('the account keeps the password encrypted and out of the window', () => {
  const d = dir();
  const account = createAegisAccount({ dataDir: d, encrypt: t => `enc:${Buffer.from(t).toString('base64')}`, decrypt: t => Buffer.from(t.slice(4), 'base64').toString() });
  const view = account.save({ terminal: ' C:/MT5/terminal64.exe ', login: '68123456', server: 'RoboForex-ECN', password: 'secret' });
  assert.equal(view.hasPassword, true);
  assert.equal('password' in view, false);
  assert.doesNotMatch(readFileSync(path.join(d, 'aegis-account.json'), 'utf8'), /secret/);
  assert.deepEqual(account.env(), { AEGIS_MT5_PASSWORD: 'secret' });
  assert.deepEqual(account.args(), ['--path', 'C:/MT5/terminal64.exe', '--login', '68123456', '--server', 'RoboForex-ECN', '--symbol', 'XAUUSD', '--server-offset', '7']);
  assert.throws(() => account.save({ login: 'abc' }), /только цифры/);
  account.save({ forgetPassword: true });
  assert.deepEqual(account.env(), {});
});

test('the chart feed starts with the account, follows the timeframe and restarts on a new login', () => {
  const d = dir();
  const account = createAegisAccount({ dataDir: d });
  account.save({ login: '7', password: 'p' });
  const spawned = [];
  const spawn = (cmd, args, opts) => { const c = new EventEmitter(); c.kill = () => c.emit('exit', 0); spawned.push({ args, env: opts.env }); return c; };
  const chart = createAegisChart({ command: 'aegis-trader', dataDir: d, account, spawn, setTimer: () => 0, clearTimer: () => {} });
  chart.start();
  assert.equal(spawned.length, 1);
  assert.equal(spawned[0].args[0], 'feed');
  assert.ok(spawned[0].args.includes('--login'));
  assert.equal(spawned[0].env.AEGIS_MT5_PASSWORD, 'p');

  writeFileSync(chart.files.out, JSON.stringify({ written: new Date().toISOString(), ok: true, tf: 'M5', bars: [[1, 2, 3, 1, 2, 5]], tick: { bid: 1, ask: 1.2 }, account: { login: 7 } }));
  let r = chart.read({ tf: 'M5' });
  assert.equal(r.ready, true);
  assert.equal(r.bars.length, 1);
  r = chart.read({ tf: 'H1' });
  assert.equal(r.ready, false);
  assert.deepEqual(JSON.parse(readFileSync(chart.files.request, 'utf8')), { tf: 'H1', count: 600, footprint: false });

  account.save({ login: '8' });
  assert.equal(spawned.length, 2);
  assert.ok(spawned[1].args.includes('8'));
  chart.stop();
});

test('a feed that reports a problem shows it', () => {
  const d = dir();
  const account = createAegisAccount({ dataDir: d });
  const chart = createAegisChart({ command: 'x', dataDir: d, account, spawn: () => Object.assign(new EventEmitter(), { kill() {} }), setTimer: () => 0, clearTimer: () => {} });
  writeFileSync(chart.files.out, JSON.stringify({ written: new Date().toISOString(), ok: false, problem: 'MT5 не запущен' }));
  assert.equal(chart.read({}).problem, 'MT5 не запущен');
});
