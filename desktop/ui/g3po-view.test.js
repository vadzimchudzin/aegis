import test from 'node:test';
import assert from 'node:assert/strict';
import { moduleView, zoneRows } from './g3po-view.js';

test('the module panel says what is missing, step by step', () => {
  assert.equal(moduleView(null).label, 'НЕТ СВЯЗИ');
  assert.equal(moduleView({ installed: false, running: false }).label, 'НЕ УСТАНОВЛЕН');
  assert.equal(moduleView({ installed: false, running: false }).open, 'Скачать GOLD-3Po');
  assert.equal(moduleView({ installed: true, running: false }).label, 'НЕ ЗАПУЩЕН');
  assert.equal(moduleView({ installed: true, running: true, licensed: false }).label, 'НЕТ ЛИЦЕНЗИИ');
  assert.equal(moduleView({ installed: true, running: true, licensed: true, error: 'no_data' }).label, 'НЕТ ЗОН');
  const ok = moduleView({ installed: true, running: true, licensed: true, api: 'http://127.0.0.1:8787' });
  assert.equal(ok.label, 'ПОДКЛЮЧЁН'); assert.equal(ok.tone, 'ok');
});

test('zones are listed nearest first, above the price as resistance', () => {
  const rows = zoneRows([
    { low: 2700, high: 2702, strength: 80, label: 'Swing high', state: 'UNTESTED' },
    { low: 2649, high: 2651, strength: 55.4, label: 'Swing low', state: 'TESTED' },
    { low: 2600, high: 2601, strength: 40 }
  ], 2660);
  assert.deepEqual(rows.map(r => r.role), ['поддержка', 'сопротивление', 'поддержка']);
  assert.equal(rows[0].strength, '55%');
  assert.equal(rows[0].range, '2649.00 – 2651.00');
  assert.equal(rows[1].label, 'Максимум свинга');
  assert.deepEqual(zoneRows(undefined, 1), []);
});
