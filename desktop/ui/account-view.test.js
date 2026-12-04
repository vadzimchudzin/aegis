import test from 'node:test';
import assert from 'node:assert/strict';
import { accountView } from './account-view.js';

test('no account asks to connect one', () => {
  const v = accountView(null);
  assert.equal(v.chip, 'Счёт не подключён');
  assert.equal(v.rows.length, 0);
});

test('a demo hedging account is fine, a netting account warns', () => {
  const a = { login: 7, server: 'RoboForex-ECN', demo: true, hedging: true, balance: 10000, equity: 10050, margin_free: 9000, leverage: 500, currency: 'USD' };
  const v = accountView(a);
  assert.equal(v.tone, 'ok');
  assert.match(v.chip, /#7 · демо/);
  assert.equal(v.warnings.length, 0);
  assert.equal(accountView({ ...a, hedging: false }).tone, 'warn');
  assert.equal(accountView({ ...a, demo: false }).tone, 'real');
});
