// Side windows: backtest, P&L and statistics. Each is its own window on the same aegis://app origin,
// so it shares the theme and the backend; it sticks to the main window like a magnet (see dock.js).
import { dockedBounds, findDock, firstDock } from './dock.js';

export const PANELS = {
  backtest: { title: 'AEGIS · Бэктест', width: 440, height: 720 },
  finrez: { title: 'AEGIS · Финансовый результат', width: 620, height: 560 },
  stats: { title: 'AEGIS · Статистика', width: 760, height: 640 }
};

export function createPanels({ BrowserWindow, screen, getMain, preload, origin, isOwnUrl, background = '#161514' }) {
  const open = new Map(); // kind -> { win, dock }
  let moving = false;

  function workArea(rect) {
    try { return screen.getDisplayMatching(rect).workArea; } catch { return null; }
  }
  const fits = (b, area) => !area || (b.x >= area.x && b.y >= area.y && b.x + b.width <= area.x + area.width && b.y + b.height <= area.y + area.height);

  function follow() {
    const main = getMain();
    if (!main || main.isDestroyed()) return;
    const mb = main.getBounds();
    moving = true;
    for (const p of open.values()) {
      if (!p.dock || p.win.isDestroyed()) continue;
      const [width, height] = p.win.getSize();
      p.win.setBounds(dockedBounds(mb, p.dock, { width, height }));
    }
    moving = false;
  }

  function attach(main) {
    if (main.__aegisPanels) return;
    main.__aegisPanels = true;
    main.on('move', follow);
    main.on('resize', follow);
    main.on('minimize', () => { for (const p of open.values()) if (p.dock && !p.win.isDestroyed()) p.win.hide(); });
    main.on('restore', () => { for (const p of open.values()) if (p.dock && !p.win.isDestroyed()) p.win.showInactive(); follow(); });
    main.on('closed', () => { for (const p of open.values()) if (!p.win.isDestroyed()) p.win.destroy(); open.clear(); });
  }

  function show(kind) {
    const spec = PANELS[kind];
    if (!spec) throw new Error(`Нет окна ${kind}.`);
    const main = getMain();
    if (!main || main.isDestroyed()) throw new Error('Главное окно закрыто.');
    attach(main);
    const had = open.get(kind);
    if (had && !had.win.isDestroyed()) { had.win.show(); had.win.focus(); return { kind, docked: Boolean(had.dock) }; }

    const mb = main.getBounds();
    const taken = [...open.values()].filter(p => p.dock && !p.win.isDestroyed()).map(p => ({ ...p.dock, height: p.win.getSize()[1] }));
    const height = Math.min(spec.height, mb.height);
    let dock = firstDock(mb, taken, height);
    let bounds = dockedBounds(mb, dock, { width: spec.width, height });
    const area = workArea(mb);
    if (!fits(bounds, area)) {
      const left = { side: 'left', offset: dock.offset };
      const lb = dockedBounds(mb, left, { width: spec.width, height });
      if (fits(lb, area)) { dock = left; bounds = lb; }
      else { dock = null; bounds = { x: mb.x + mb.width - spec.width - 24, y: mb.y + 64, width: spec.width, height }; }
    }
    const win = new BrowserWindow({
      ...bounds, minWidth: 360, minHeight: 320, show: false, title: spec.title, autoHideMenuBar: true,
      backgroundColor: background, parent: main, minimizable: false,
      webPreferences: { preload, contextIsolation: true, sandbox: true, nodeIntegration: false }
    });
    const entry = { win, dock };
    open.set(kind, entry);
    win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
    win.webContents.on('will-navigate', (event, target) => { if (!isOwnUrl(target)) event.preventDefault(); });
    // A drag the person makes decides the dock: let go near an edge and it sticks, elsewhere it floats.
    const settle = () => {
      if (moving || win.isDestroyed()) return;
      const m = getMain();
      if (!m || m.isDestroyed()) return;
      entry.dock = findDock(m.getBounds(), win.getBounds());
      if (entry.dock) { moving = true; const [w, h] = win.getSize(); win.setBounds(dockedBounds(m.getBounds(), entry.dock, { width: w, height: h })); moving = false; }
    };
    win.on('moved', settle);
    win.on('resized', () => { if (entry.dock) settle(); });
    win.once('ready-to-show', () => win.show());
    win.on('closed', () => { if (open.get(kind) === entry) open.delete(kind); });
    void win.loadURL(`${origin}/panel.html?w=${kind}`);
    return { kind, docked: Boolean(dock) };
  }

  // Every window of ours may call the backend: the main one and the side windows.
  const owns = contents => [...open.values()].some(p => !p.win.isDestroyed() && p.win.webContents === contents);
  function broadcast(channel, payload) {
    const main = getMain();
    if (main && !main.isDestroyed()) main.webContents.send(channel, payload);
    for (const p of open.values()) if (!p.win.isDestroyed()) p.win.webContents.send(channel, payload);
  }
  return { show, owns, broadcast, follow, state: () => Object.fromEntries([...open].map(([k, p]) => [k, { docked: Boolean(p.dock), side: p.dock?.side || null }])) };
}
