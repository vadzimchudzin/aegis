import test from 'node:test';
import assert from 'node:assert/strict';
import { findDock, dockedBounds, firstDock } from './dock.js';

const main = { x: 100, y: 100, width: 1000, height: 700 };

test('a window let go near the right edge sticks there and keeps its height offset', () => {
  const d = findDock(main, { x: 1110, y: 250, width: 400, height: 500 });
  assert.deepEqual(d, { side: 'right', offset: 150 });
  assert.deepEqual(dockedBounds(main, d, { width: 400, height: 500 }), { x: 1100, y: 250, width: 400, height: 500 });
});

test('far from every edge it floats', () => {
  assert.equal(findDock(main, { x: 1200, y: 250, width: 400, height: 500 }), null);
  assert.equal(findDock(main, { x: 1105, y: 900, width: 400, height: 100 }), null, 'beside but not alongside');
});

test('left and bottom edges work, and the docked window follows a moved main window', () => {
  assert.equal(findDock(main, { x: -290, y: 120, width: 400, height: 300 }).side, 'left');
  const b = findDock(main, { x: 300, y: 812, width: 500, height: 200 });
  assert.deepEqual(b, { side: 'bottom', offset: 200 });
  const moved = { ...main, x: 400, y: 50 };
  assert.deepEqual(dockedBounds(moved, b, { width: 500, height: 200 }), { x: 600, y: 750, width: 500, height: 200 });
});

test('new windows stack down the right edge instead of covering each other', () => {
  assert.deepEqual(firstDock(main, [], 300), { side: 'right', offset: 0 });
  assert.deepEqual(firstDock(main, [{ side: 'right', offset: 0, height: 300 }], 300), { side: 'right', offset: 300 });
});
