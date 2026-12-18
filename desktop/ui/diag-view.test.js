import test from 'node:test';
import assert from 'node:assert/strict';
import { diagnose, pushHistory, traderRow, uptime } from './diag-view.js';

const now = Date.parse('2026-12-04T12:00:00Z');

test('all modules healthy reads as all working', () => {
  const d = diagnose({
    feed: { account: { login: 5, server: 'RoboForex-Demo', demo: true }, tick: { bid: 2000, ask: 2000.3 } },
    trader: { wanted: true, running: true, fresh: true, status: { positions: [], orders: [] } },
    agents: { running: true, fresh: true, settings: { telegramTokenSet: true, telegramAllowed: '1', hindsightUrl: 'x' }, status: { telegram: true, faults: [], hindsight: { ok: true, retained: 3 } } },
    g3po: { installed: true, running: true, licensed: true, api: 'http://127.0.0.1:1' },
    system: { autostart: true, notify: true }
  }, now);
  assert.deepEqual(d.rows.map(r => r.tone), ['ok', 'ok', 'ok', 'ok', 'ok', 'ok', 'ok']);
  assert.equal(d.summary.text, 'Всё работает');
});

test('problems say what is wrong and what to do', () => {
  const d = diagnose({ feed: { problem: 'MT5 закрыт' }, trader: { wanted: true, running: false, fresh: false, problem: 'код 1' } }, now);
  assert.equal(d.rows[0].tone, 'bad');
  assert.match(d.rows[0].fix, /войдите в счёт/);
  assert.equal(d.rows[1].tone, 'bad');
  assert.equal(d.summary.tone, 'bad');
});

test('trader halts, news and quiet hours show up', () => {
  assert.equal(traderRow({ wanted: true, running: true, fresh: true, status: { halted: 'week' } }).state, 'стоп: неделя');
  assert.match(traderRow({ wanted: true, running: true, fresh: true, status: { news: 'NFP 08:30', quiet: true } }).detail, /NFP 08:30 · тихие часы/);
  assert.equal(traderRow({ wanted: true, running: true, fresh: true, status: { halted: 'dd' } }).tone, 'bad');
});

test('history keeps the last lights and uptime ignores off', () => {
  let h = {};
  for (let i = 0; i < 5; i++) h = pushHistory(h, [{ id: 'mt5', tone: i === 2 ? 'bad' : 'ok' }], 4);
  assert.deepEqual(h.mt5, ['ok', 'bad', 'ok', 'ok']);
  assert.equal(uptime(h.mt5), 75);
  assert.equal(uptime(['off', 'off']), null);
});
