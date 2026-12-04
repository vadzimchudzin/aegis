import test from 'node:test';
import assert from 'node:assert/strict';
import { statistics, finrez, monteCarlo, drawdown, monthly, tradeR, hold } from './stats-core.js';

const curve = [['2024-01-02', 10000], ['2024-01-31', 10500], ['2024-02-15', 9975], ['2024-02-29', 10200], ['2024-03-29', 11000]];
const T = (pnl, side = 1, extra = {}) => ({ sleeve: 'ny_orb15', side, entry: 2000, exit: 2000 + pnl / 100, lots: 1, why: 'target', opened: '2024-01-02T09:45:00', closed: '2024-01-02T11:15:00', pnl, sl0: 1995, mae: 2, mfe: 6, swap: 0, ...extra });
const result = { start_equity: 10000, end_equity: 11000, return_pct: 10, cagr_pct: 45, curve, trade_list: [T(500), T(-250, -1), T(300), T(-100), T(550)] };

test('drawdown is measured from the running peak', () => {
  const d = drawdown(curve, 10000);
  assert.equal(d.maxPct, 5);
  assert.equal(d.maxUsd, 525);
  assert.equal(d.at, '2024-02-15');
  assert.equal(d.longestDays, 58);
});

test('months chain from the previous month end', () => {
  const [y] = monthly(curve, 10000);
  assert.equal(y.months[0], 5);
  assert.equal(y.months[1], -2.86);
  assert.equal(y.total, 10);
});

test('trade statistics: profit factor, win rate, streaks, R and sides', () => {
  const s = statistics(result);
  assert.equal(s.trades, 5);
  assert.equal(s.net, 1000);
  assert.equal(s.profitFactor, 3.86);
  assert.equal(s.winRate, 60);
  assert.equal(s.maxLossStreak, 1);
  assert.equal(s.maxWinStreak, 1);
  assert.equal(s.short.trades, 1);
  assert.equal(s.avgHoldMin, 90);
  assert.equal(tradeR(T(500)), 1);
  assert.equal(hold(90), '1 ч 30 мин');
});

test('Monte Carlo keeps the total and is repeatable', () => {
  const a = monteCarlo(result.trade_list, 10000, 200), b = monteCarlo(result.trade_list, 10000, 200);
  assert.deepEqual(a, b);
  assert.equal(a.end.p50, 10);
  assert.ok(a.dd.p95 >= a.dd.p5);
});

test('finrez has the equity, drawdown series and the recovery factor', () => {
  const f = finrez(result);
  assert.equal(f.net, 1000);
  assert.equal(f.recovery, 1.9);
  assert.equal(f.drawdown.length, curve.length);
  assert.equal(finrez({}), null);
});
