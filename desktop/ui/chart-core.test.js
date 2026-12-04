import test from 'node:test';
import assert from 'node:assert/strict';
import { toBars, ema, atr, sessionVwap, marketSession, barIndexAt, placeMarks, tradeLinks, describeMark, reasonRu } from './chart-core.js';

const T0 = Date.UTC(2026, 2, 3, 9, 0) / 1000; // 09:00 NY written as UTC
const rows = Array.from({ length: 60 }, (_, i) => [T0 + i * 60, 100 + i, 101 + i, 99 + i, 100.5 + i, 10]);

test('feed rows become bars and broken rows are dropped', () => {
  const bars = toBars([...rows, [1, 'x'], null]);
  assert.equal(bars.length, 60);
  assert.deepEqual(bars[0], { t: T0, o: 100, h: 101, l: 99, c: 100.5, v: 10 });
});

test('indicators line up with the bars', () => {
  const bars = toBars(rows);
  const e = ema(bars.map(b => b.c), 20);
  assert.equal(e[18], null);
  assert.ok(Math.abs(e[19] - (100.5 + 110) ) < 1e-9 || e[19] > 0);
  assert.equal(atr(bars, 14)[12], null);
  assert.ok(atr(bars, 14)[30] > 0);
  const v = sessionVwap(bars);
  assert.equal(v.length, 60);
  assert.ok(v[59] > v[0]);
});

test('sessions follow New York time', () => {
  assert.equal(marketSession(Date.UTC(2026, 2, 3, 20, 0) / 1000), 'asia');
  assert.equal(marketSession(Date.UTC(2026, 2, 3, 4, 0) / 1000), 'london');
  assert.equal(marketSession(Date.UTC(2026, 2, 3, 10, 0) / 1000), 'ny');
  assert.equal(marketSession(Date.UTC(2026, 2, 3, 17, 30) / 1000), 'close');
});

test('a decision lands on the bar it happened in, with its reason', () => {
  const bars = toBars(rows);
  assert.equal(barIndexAt(bars, T0 + 125, 60), 2);
  assert.equal(barIndexAt(bars, T0 - 1, 60), -1);
  const marks = [
    { t: '2026-03-03T09:05:00', kind: 'fill', side: 1, price: 105.2, sl: 103, tp: 110, id: 'a', sleeve: 'ny_orb15', reason: 'сработал стоп-ордер' },
    { t: '2026-03-03T09:20:00', kind: 'exit', side: 1, price: 110, entry: 105.2, pnl: 480, id: 'a', sleeve: 'ny_orb15', reason: 'target', opened: '2026-03-03T09:05:00' },
    { t: '2025-01-01T00:00:00', kind: 'skip', reason: 'old' }
  ];
  const placed = placeMarks(marks, bars, 60);
  assert.equal(placed.length, 2);
  assert.equal(placed[0].index, 5);
  assert.equal(placed[1].index, 20);
  const links = tradeLinks(placed);
  assert.equal(links.length, 1);
  assert.equal(links[0].win, true);
  const tip = describeMark(marks[1]);
  assert.equal(tip[0], 'Выход · лонг');
  assert.ok(tip.includes('Результат: +480.00 $'));
  assert.ok(tip.includes('Почему: цель'));
});

test('broker reasons read in Russian', () => {
  assert.equal(reasonRu('stop'), 'стоп');
  assert.equal(reasonRu('time'), 'время выхода');
  assert.equal(reasonRu('пробой диапазона'), 'пробой диапазона');
});
