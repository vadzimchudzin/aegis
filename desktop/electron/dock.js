// Magnet docking for the side windows (backtest, P&L, statistics), pure math so it is tested in Node.
// A side window that is let go within SNAP pixels of an edge of the main window sticks to that edge.
// While docked it keeps its side and its offset along that edge, and follows the main window.

export const SNAP = 24;

const overlap = (a0, a1, b0, b1) => Math.min(a1, b1) - Math.max(a0, b0);

// main, rect: {x, y, width, height}. Returns {side, offset} or null when too far from every edge.
export function findDock(main, rect, snap = SNAP) {
  const right = main.x + main.width, bottom = main.y + main.height;
  const vOverlap = overlap(rect.y, rect.y + rect.height, main.y, bottom) > 0;
  const hOverlap = overlap(rect.x, rect.x + rect.width, main.x, right) > 0;
  const options = [];
  if (vOverlap) {
    options.push({ side: 'right', gap: Math.abs(rect.x - right), offset: rect.y - main.y });
    options.push({ side: 'left', gap: Math.abs(rect.x + rect.width - main.x), offset: rect.y - main.y });
  }
  if (hOverlap) {
    options.push({ side: 'bottom', gap: Math.abs(rect.y - bottom), offset: rect.x - main.x });
    options.push({ side: 'top', gap: Math.abs(rect.y + rect.height - main.y), offset: rect.x - main.x });
  }
  const best = options.filter(o => o.gap <= snap).sort((a, b) => a.gap - b.gap)[0];
  if (!best) return null;
  const along = best.side === 'left' || best.side === 'right' ? main.height : main.width;
  const size = best.side === 'left' || best.side === 'right' ? rect.height : rect.width;
  // keep at least 40 px of the window along the edge, so it never docks to a corner by one pixel
  const offset = Math.round(Math.max(40 - size, Math.min(along - 40, best.offset)));
  return { side: best.side, offset };
}

// Where a docked window goes for the main window's current bounds.
export function dockedBounds(main, dock, size) {
  const { width, height } = size;
  switch (dock.side) {
    case 'right': return { x: main.x + main.width, y: main.y + dock.offset, width, height };
    case 'left': return { x: main.x - width, y: main.y + dock.offset, width, height };
    case 'bottom': return { x: main.x + dock.offset, y: main.y + main.height, width, height };
    default: return { x: main.x + dock.offset, y: main.y - height, width, height };
  }
}

// First place for a newly opened window: to the right of the main window, stacked under the windows
// already docked there, so three windows open side by side without covering each other.
export function firstDock(main, taken, height) {
  let offset = 0;
  for (const t of taken.filter(d => d.side === 'right').sort((a, b) => a.offset - b.offset)) {
    if (offset + height <= t.offset) break;
    offset = Math.max(offset, t.offset + t.height);
  }
  return { side: 'right', offset: Math.min(offset, Math.max(0, main.height - 80)) };
}
