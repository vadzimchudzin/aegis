// The main chart: XAUUSD candles from the MT5 terminal, indicators, trading sessions, the bot's
// open positions and every decision it made (orders, entries, exits, skips) with the reason.
// Pan with the mouse, zoom with the wheel, drag the price axis to stretch it, double click resets.
import { createViewport, barX, indexAt, visibleRange, panTime, zoomTime, followNewBars, resetTime, autoPriceRange, priceRangeOf, panPrice, scalePrice, resetPrice, niceStep, clamp } from './chart-view.js';
import { SLEEVES } from './aegis-view.js';
import { TIMEFRAME_SECONDS, toBars, ema, bollinger, atr, sessionVwap, sessionBands, placeMarks, tradeLinks, describeMark, MARK_KINDS, markTime, reasonRu } from './chart-core.js';

const bridge = window.goldAegis;
const $ = id => document.getElementById(id);
const canvas = $('mainChart');
const AXIS_W = 66, TIME_H = 22;
const LAYERS_KEY = 'aegis-chart-layers', TF_KEY = 'aegis-chart-tf';
const NAMES = Object.fromEntries(Object.entries(SLEEVES).map(([k, v]) => [k, v.title]));
const sleeveName = key => NAMES[key] || key || '—';

let tf = 'M5', bars = [], calc = null, marks = [], placed = [], links = [], positions = [], orders = [];
let view = createViewport({ barSpacing: 8, rightOffset: 6 });
let layers = { marks: true, ema: true, vwap: true, bb: false, sessions: true, volume: true, zones: true, footprint: false, delta: false };
let zones = [], fp = null, fpByT = new Map();
let hover = null, drag = null, raf = 0, lastFirstT = null, spread = null;
try { Object.assign(layers, JSON.parse(localStorage.getItem(LAYERS_KEY) || '{}')); tf = localStorage.getItem(TF_KEY) || tf; } catch { /* ignore */ }
if (!TIMEFRAME_SECONDS[tf]) tf = 'M5';

let palette = null;
function colors() {
  if (palette) return palette;
  const css = getComputedStyle(document.documentElement);
  const v = (name, fallback) => (css.getPropertyValue(name) || '').trim() || fallback;
  palette = { up: v('--cyan', '#26a69a'), down: v('--red', '#ef5350'), gold: v('--gold', '#ffc799'), text: v('--text', '#fff'), muted: v('--muted', '#999'),
    line: v('--line', 'rgba(255,255,255,.1)'), bg: v('--chart-bg', 'transparent'), panel: v('--panel-solid', '#161616'), blue: v('--apple', '#4f8fd6'),
    violet: v('--comex', '#b69cff'), alert: v('--alert', '#ffb347'), mono: v('--mono', 'monospace').replace(/['"]/g, '') };
  return palette;
}
new MutationObserver(() => { palette = null; draw(); }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'data-style'] });

function rgba(color, alpha) {
  const hex = /^#([0-9a-f]{6})$/i.exec(color);
  if (hex) { const n = parseInt(hex[1], 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${alpha})`; }
  const rgb = /^rgba?\(([^)]+)\)/i.exec(color);
  if (rgb) { const [r, g, b] = rgb[1].split(',').map(x => parseFloat(x)); return `rgba(${r},${g},${b},${alpha})`; }
  return color;
}

function layout() {
  const w = canvas.clientWidth, h = canvas.clientHeight;
  const plotW = Math.max(10, w - AXIS_W), plotH = Math.max(10, h - TIME_H);
  const volH = layers.volume || layers.delta ? Math.round(plotH * (layers.delta ? 0.2 : 0.16)) : 0;
  return { w, h, plotW, plotH, priceH: plotH - volH, volTop: plotH - volH, volH };
}

function recompute() {
  const closes = bars.map(b => b.c);
  calc = { ema20: ema(closes, 20), ema50: ema(closes, 50), ema200: ema(closes, 200), bb: bollinger(closes, 20, 2), vwap: sessionVwap(bars), atr: atr(bars, 14) };
  placed = placeMarks(marks, bars, TIMEFRAME_SECONDS[tf], NAMES);
  links = tradeLinks(placed);
}

function draw() { if (!raf) raf = requestAnimationFrame(() => { raf = 0; paint(); }); }

function paint() {
  const dpr = window.devicePixelRatio || 1;
  const L = layout();
  if (canvas.width !== Math.round(L.w * dpr) || canvas.height !== Math.round(L.h * dpr)) { canvas.width = Math.round(L.w * dpr); canvas.height = Math.round(L.h * dpr); }
  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, L.w, L.h);
  if (!bars.length) return;
  const c = colors();
  const { from, to } = visibleRange(view, bars.length, L.plotW);
  const auto = autoPriceRange(bars, from, to, { margin: 0.06 });
  const range = priceRangeOf(view, auto) || { min: 0, max: 1 };
  const x = i => barX(view, i, bars.length, L.plotW);
  const y = p => (range.max - p) / (range.max - range.min) * L.priceH;
  const font = size => `${size}px ${c.mono}`;

  ctx.save(); ctx.beginPath(); ctx.rect(0, 0, L.plotW, L.plotH); ctx.clip();

  if (layers.sessions) {
    const tones = { asia: rgba(c.violet, 0.05), london: rgba(c.blue, 0.05), ny: rgba(c.gold, 0.045), close: 'transparent' };
    for (const band of sessionBands(bars, from, to)) {
      ctx.fillStyle = tones[band.session];
      const x0 = x(band.from) - view.barSpacing / 2, x1 = x(band.to) + view.barSpacing / 2;
      ctx.fillRect(x0, 0, x1 - x0, L.plotH);
    }
  }

  if (layers.delta) {
    // per-bar delta as bars around the middle line, cumulative delta as a line over them
    const mid = L.volTop + L.volH / 2;
    let maxD = 1, minC = Infinity, maxC = -Infinity;
    for (let i = from; i <= to; i++) { const f = fpByT.get(bars[i].t); if (f) { maxD = Math.max(maxD, Math.abs(f.delta)); minC = Math.min(minC, f.cum); maxC = Math.max(maxC, f.cum); } }
    for (let i = from; i <= to; i++) {
      const f = fpByT.get(bars[i].t); if (!f) continue;
      const hh = f.delta / maxD * (L.volH / 2 - 4);
      ctx.fillStyle = rgba(f.delta >= 0 ? c.up : c.down, 0.55);
      ctx.fillRect(x(i) - Math.max(1, view.barSpacing * 0.35), hh >= 0 ? mid - hh : mid, Math.max(1, view.barSpacing * 0.7), Math.max(1, Math.abs(hh)));
    }
    if (maxC > minC) {
      ctx.strokeStyle = rgba(c.gold, 0.9); ctx.lineWidth = 1.2; ctx.beginPath(); let on = false;
      for (let i = from; i <= to; i++) { const f = fpByT.get(bars[i].t); if (!f) continue; const py = L.volTop + 4 + (maxC - f.cum) / (maxC - minC) * (L.volH - 8); if (on) ctx.lineTo(x(i), py); else { ctx.moveTo(x(i), py); on = true; } }
      ctx.stroke();
    }
    ctx.strokeStyle = c.line; ctx.beginPath(); ctx.moveTo(0, L.volTop + 0.5); ctx.lineTo(L.plotW, L.volTop + 0.5); ctx.moveTo(0, mid + 0.5); ctx.lineTo(L.plotW, mid + 0.5); ctx.stroke();
    ctx.fillStyle = c.muted; ctx.font = font(9); ctx.textAlign = 'left'; ctx.textBaseline = 'top';
    ctx.fillText(fp ? 'дельта · накопленная' : 'дельта: нет тиков от MT5', 6, L.volTop + 3);
  } else if (layers.volume) {
    let maxV = 1;
    for (let i = from; i <= to; i++) maxV = Math.max(maxV, bars[i].v);
    for (let i = from; i <= to; i++) {
      const b = bars[i], hh = b.v / maxV * (L.volH - 6);
      ctx.fillStyle = rgba(b.c >= b.o ? c.up : c.down, 0.22);
      ctx.fillRect(x(i) - Math.max(1, view.barSpacing * 0.35), L.plotH - hh, Math.max(1, view.barSpacing * 0.7), hh);
    }
    ctx.strokeStyle = c.line; ctx.beginPath(); ctx.moveTo(0, L.volTop + 0.5); ctx.lineTo(L.plotW, L.volTop + 0.5); ctx.stroke();
  }
  ctx.save(); ctx.beginPath(); ctx.rect(0, 0, L.plotW, L.priceH); ctx.clip();
  const step = niceStep(range.max - range.min, L.priceH, 46);
  ctx.strokeStyle = c.line; ctx.lineWidth = 1;
  for (let p = Math.ceil(range.min / step) * step; p <= range.max; p += step) { const yy = Math.round(y(p)) + 0.5; ctx.beginPath(); ctx.moveTo(0, yy); ctx.lineTo(L.plotW, yy); ctx.stroke(); }

  const line = (values, color, width = 1.2, dash = []) => {
    ctx.strokeStyle = color; ctx.lineWidth = width; ctx.setLineDash(dash); ctx.beginPath();
    let on = false;
    for (let i = from; i <= to; i++) { const v = values[i]; if (v == null) { on = false; continue; } const px = x(i), py = y(v); if (on) ctx.lineTo(px, py); else { ctx.moveTo(px, py); on = true; } }
    ctx.stroke(); ctx.setLineDash([]);
  };
  if (layers.bb) {
    ctx.fillStyle = rgba(c.blue, 0.06); ctx.beginPath();
    let started = false;
    for (let i = from; i <= to; i++) { const v = calc.bb.up[i]; if (v == null) continue; if (!started) { ctx.moveTo(x(i), y(v)); started = true; } else ctx.lineTo(x(i), y(v)); }
    for (let i = to; i >= from; i--) { const v = calc.bb.down[i]; if (v != null) ctx.lineTo(x(i), y(v)); }
    if (started) ctx.fill();
    line(calc.bb.up, rgba(c.blue, 0.5), 1); line(calc.bb.down, rgba(c.blue, 0.5), 1);
  }

  if (layers.zones) {
    ctx.font = font(9); ctx.textBaseline = 'top'; ctx.textAlign = 'left';
    for (const z of zones) {
      const y0 = y(z.high), y1 = y(z.low);
      if (y1 < 0 || y0 > L.priceH) continue;
      const tone = z.side === 'sell' ? c.down : c.up, a = 0.05 + 0.12 * Math.min(1, Math.max(0, Number(z.strength) || 0));
      ctx.fillStyle = rgba(tone, a); ctx.fillRect(0, y0, L.plotW, Math.max(1, y1 - y0));
      ctx.strokeStyle = rgba(tone, 0.45); ctx.setLineDash(z.state === 'UNTESTED' ? [] : [3, 3]);
      ctx.strokeRect(0.5, Math.round(y0) + 0.5, L.plotW - 1, Math.max(1, Math.round(y1 - y0))); ctx.setLineDash([]);
      ctx.fillStyle = rgba(tone, 0.9);
      ctx.fillText(`G3Po ${z.side === 'sell' ? 'продажи' : 'покупки'} ${Number(z.low).toFixed(2)}–${Number(z.high).toFixed(2)} · ${Math.round((Number(z.strength) || 0) * 100)}%${z.state ? ` · ${String(z.state).toLowerCase()}` : ''}`, 6, y0 < 4 ? Math.max(4, y1 - 13) : y0 + 2);
    }
  }

  const bodyW = Math.max(1, Math.min(view.barSpacing * 0.7, 18));
  for (let i = from; i <= to; i++) {
    const b = bars[i], px = Math.round(x(i)) + 0.5, color = b.c >= b.o ? c.up : c.down;
    ctx.strokeStyle = color; ctx.fillStyle = color; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(px, y(b.h)); ctx.lineTo(px, y(b.l)); ctx.stroke();
    const top = y(Math.max(b.o, b.c)), bot = y(Math.min(b.o, b.c));
    ctx.fillRect(px - bodyW / 2, top, bodyW, Math.max(1, bot - top));
  }

  if (layers.footprint && fp) {
    // wide bars: numbers sell × buy per level; narrow bars: level shading and the point of control
    const wide = view.barSpacing >= 46, stepPx = Math.abs(y(0) - y(fp.step));
    ctx.font = font(Math.max(8, Math.min(10, stepPx - 2))); ctx.textBaseline = 'middle';
    for (let i = from; i <= to; i++) {
      const f = fpByT.get(bars[i].t); if (!f) continue;
      const px = x(i), half = Math.max(2, view.barSpacing * 0.45);
      let maxL = 1; for (const [, b, s2] of f.levels) maxL = Math.max(maxL, b + s2);
      for (const [p, b, s2] of f.levels) {
        const yy = y(p), tone = b >= s2 ? c.up : c.down, k = (b + s2) / maxL;
        ctx.fillStyle = rgba(tone, 0.08 + 0.3 * k * Math.abs(b - s2) / Math.max(1, b + s2));
        ctx.fillRect(px - half, yy - stepPx / 2, half * 2, Math.max(1, stepPx - 0.5));
        if (wide && stepPx >= 9) {
          ctx.fillStyle = rgba(c.down, 0.95); ctx.textAlign = 'right'; ctx.fillText(String(Math.round(s2)), px - 2, yy);
          ctx.fillStyle = rgba(c.up, 0.95); ctx.textAlign = 'left'; ctx.fillText(String(Math.round(b)), px + 2, yy);
        }
      }
      if (f.poc != null) { ctx.strokeStyle = rgba(c.gold, 0.95); ctx.lineWidth = 1.5; ctx.beginPath(); ctx.moveTo(px - half, y(f.poc)); ctx.lineTo(px + half, y(f.poc)); ctx.stroke(); }
    }
  }

  if (layers.ema) { line(calc.ema20, rgba(c.gold, 0.9)); line(calc.ema50, rgba(c.blue, 0.85)); line(calc.ema200, rgba(c.violet, 0.85), 1.4); }
  if (layers.vwap) line(calc.vwap, rgba(c.text, 0.55), 1.2, [4, 3]);

  // Open positions and pending orders as levels on the right.
  const levels = [];
  for (const p of positions) {
    levels.push({ price: p.entry, color: p.side > 0 ? c.up : c.down, label: `${p.side > 0 ? 'ЛОНГ' : 'ШОРТ'} ${p.lots.toFixed(2)} · ${sleeveName(p.sleeve)}` });
    if (p.sl) levels.push({ price: p.sl, color: c.down, label: `стоп · ${sleeveName(p.sleeve)}`, dash: [5, 4] });
    if (p.tp) levels.push({ price: p.tp, color: c.up, label: `цель · ${sleeveName(p.sleeve)}`, dash: [5, 4] });
  }
  for (const o of orders) levels.push({ price: o.level, color: c.alert, label: `${o.side > 0 ? 'buy stop' : 'sell stop'} ${o.lots.toFixed(2)} · ${sleeveName(o.sleeve)}`, dash: [2, 3] });
  ctx.font = font(10); ctx.textBaseline = 'bottom';
  for (const lv of levels) {
    const yy = Math.round(y(lv.price)) + 0.5;
    if (yy < 0 || yy > L.priceH) continue;
    ctx.strokeStyle = rgba(lv.color, 0.8); ctx.setLineDash(lv.dash || []); ctx.beginPath(); ctx.moveTo(0, yy); ctx.lineTo(L.plotW, yy); ctx.stroke(); ctx.setLineDash([]);
    ctx.fillStyle = lv.color; ctx.textAlign = 'right'; ctx.fillText(lv.label, L.plotW - 6, yy - 2);
  }

  if (layers.marks) {
    for (const link of links) {
      if (link.to.index < from && link.from.index < from) continue;
      ctx.strokeStyle = rgba(link.win ? c.up : c.down, 0.7); ctx.setLineDash([3, 3]); ctx.lineWidth = 1.2;
      ctx.beginPath(); ctx.moveTo(x(link.from.index), y(link.from.price)); ctx.lineTo(x(link.to.index), y(link.to.price)); ctx.stroke(); ctx.setLineDash([]);
    }
    for (const m of placed) {
      if (m.index < from - 1 || m.index > to + 1) continue;
      drawMark(ctx, m, x(m.index), y, c, m === hover?.mark);
    }
  }
  ctx.restore();
  ctx.restore();

  // Price axis.
  ctx.fillStyle = c.muted; ctx.font = font(10); ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
  for (let p = Math.ceil(range.min / step) * step; p <= range.max; p += step) { const yy = y(p); if (yy > 8 && yy < L.priceH - 6) ctx.fillText(p.toFixed(step < 1 ? 2 : step < 10 ? 1 : 0), L.plotW + 8, yy); }
  const last = bars[bars.length - 1];
  const tag = (price, color, text) => {
    const yy = clamp(y(price), 8, L.priceH - 8);
    ctx.fillStyle = color; ctx.fillRect(L.plotW + 1, yy - 8, AXIS_W - 2, 16);
    ctx.fillStyle = c.panel; ctx.textAlign = 'left'; ctx.fillText(text, L.plotW + 7, yy);
  };
  const lastY = Math.round(y(last.c)) + 0.5;
  ctx.strokeStyle = rgba(last.c >= last.o ? c.up : c.down, 0.6); ctx.setLineDash([1, 3]); ctx.beginPath(); ctx.moveTo(0, lastY); ctx.lineTo(L.plotW, lastY); ctx.stroke(); ctx.setLineDash([]);
  tag(last.c, last.c >= last.o ? c.up : c.down, last.c.toFixed(2));

  // Time axis.
  ctx.fillStyle = c.muted; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  const every = Math.max(1, Math.ceil(90 / view.barSpacing));
  for (let i = from; i <= to; i++) {
    if (i % every) continue;
    const d = new Date(bars[i].t * 1000), daily = TIMEFRAME_SECONDS[tf] >= 86400;
    const text = daily ? d.toISOString().slice(5, 10) : d.getUTCHours() === 0 && d.getUTCMinutes() === 0 ? d.toISOString().slice(5, 10) : d.toISOString().slice(11, 16);
    ctx.fillText(text, x(i), L.plotH + TIME_H / 2);
  }
  ctx.strokeStyle = c.line; ctx.beginPath(); ctx.moveTo(L.plotW + 0.5, 0); ctx.lineTo(L.plotW + 0.5, L.h); ctx.moveTo(0, L.plotH + 0.5); ctx.lineTo(L.w, L.plotH + 0.5); ctx.stroke();

  // Crosshair.
  if (hover && !drag) {
    ctx.strokeStyle = rgba(c.text, 0.25); ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(hover.x + 0.5, 0); ctx.lineTo(hover.x + 0.5, L.plotH); ctx.moveTo(0, hover.y + 0.5); ctx.lineTo(L.plotW, hover.y + 0.5); ctx.stroke(); ctx.setLineDash([]);
    if (hover.y < L.priceH) tag(range.max - hover.y / L.priceH * (range.max - range.min), rgba(c.text, 0.8), (range.max - hover.y / L.priceH * (range.max - range.min)).toFixed(2));
  }

  legend(ctx, L, c, hover?.index ?? bars.length - 1);
  paint.range = range; paint.L = L;
}

function drawMark(ctx, m, px, y, c, active) {
  const b = bars[m.index], size = active ? 7 : 5.5;
  const win = (m.pnl ?? 0) >= 0;
  ctx.lineWidth = 1.4;
  switch (m.kind) {
    case 'fill': case 'entry': {
      const long = m.side > 0, color = long ? c.up : c.down;
      const yy = long ? y(b.l) + 10 : y(b.h) - 10;
      ctx.fillStyle = color; ctx.beginPath();
      if (long) { ctx.moveTo(px, yy - size); ctx.lineTo(px - size, yy + size * 0.8); ctx.lineTo(px + size, yy + size * 0.8); }
      else { ctx.moveTo(px, yy + size); ctx.lineTo(px - size, yy - size * 0.8); ctx.lineTo(px + size, yy - size * 0.8); }
      ctx.fill();
      const ey = Math.round(y(m.price)) + 0.5; ctx.strokeStyle = color; ctx.beginPath(); ctx.moveTo(px - 8, ey); ctx.lineTo(px + 8, ey); ctx.stroke();
      break;
    }
    case 'exit': case 'close': {
      const color = m.kind === 'close' ? c.text : win ? c.up : c.down, yy = y(m.price ?? b.c);
      ctx.strokeStyle = color; ctx.fillStyle = rgba(c.panel, 0.9); ctx.beginPath(); ctx.arc(px, yy, size, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(px - size * 0.55, yy - size * 0.55); ctx.lineTo(px + size * 0.55, yy + size * 0.55); ctx.moveTo(px + size * 0.55, yy - size * 0.55); ctx.lineTo(px - size * 0.55, yy + size * 0.55); ctx.stroke();
      break;
    }
    case 'order': {
      ctx.strokeStyle = c.alert; ctx.setLineDash([2, 2]);
      for (const lv of [m.hi, m.lo]) if (Number.isFinite(lv)) { const yy = Math.round(y(lv)) + 0.5; ctx.beginPath(); ctx.moveTo(px, yy); ctx.lineTo(px + 60, yy); ctx.stroke(); }
      ctx.setLineDash([]); ctx.fillStyle = c.alert; ctx.fillRect(px - 3, y(b.h) - 14, 6, 6);
      break;
    }
    case 'skip': case 'cancel': {
      const yy = y(b.h) - 14; ctx.strokeStyle = c.muted; ctx.beginPath(); ctx.moveTo(px, yy - size); ctx.lineTo(px + size, yy); ctx.lineTo(px, yy + size); ctx.lineTo(px - size, yy); ctx.closePath(); ctx.stroke();
      break;
    }
    case 'be': { const yy = y(m.price); ctx.strokeStyle = c.gold; ctx.strokeRect(px - 4, yy - 4, 8, 8); break; }
    case 'risk': { ctx.strokeStyle = c.down; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(px, 0); ctx.lineTo(px, paint.L?.priceH || 9999); ctx.stroke(); break; }
    default: break;
  }
  m.hitY = m.kind === 'fill' || m.kind === 'entry' ? (m.side > 0 ? y(b.l) + 10 : y(b.h) - 10) : m.kind === 'skip' || m.kind === 'cancel' || m.kind === 'order' ? y(b.h) - 12 : y(m.price ?? b.c);
}

function legend(ctx, L, c, index) {
  const b = bars[clamp(index, 0, bars.length - 1)]; if (!b) return;
  const i = bars.indexOf(b);
  ctx.font = `11px ${c.mono}`; ctx.textAlign = 'left'; ctx.textBaseline = 'top';
  const parts = [[`XAUUSD · ${tf}`, c.text], [`O ${b.o.toFixed(2)}`, c.muted], [`H ${b.h.toFixed(2)}`, c.muted], [`L ${b.l.toFixed(2)}`, c.muted], [`C ${b.c.toFixed(2)}`, b.c >= b.o ? c.up : c.down]];
  if (layers.ema) parts.push([`EMA20 ${fmt(calc.ema20[i])}`, c.gold], [`EMA50 ${fmt(calc.ema50[i])}`, c.blue], [`EMA200 ${fmt(calc.ema200[i])}`, c.violet]);
  if (layers.vwap) parts.push([`VWAP ${fmt(calc.vwap[i])}`, c.text]);
  let xx = 10;
  for (const [text, color] of parts) { ctx.fillStyle = color; ctx.fillText(text, xx, 8); xx += ctx.measureText(text).width + 12; if (xx > L.plotW - 80) break; }
}
const fmt = v => (Number.isFinite(v) ? v.toFixed(2) : '—');

// ---------------------------------------------------------------- interaction
function pointer(e) { const r = canvas.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; }

function nearestMark(p) {
  if (!layers.marks) return null;
  let best = null, bestD = 12;
  for (const m of placed) {
    if (m.hitY == null) continue;
    const d = Math.hypot(barX(view, m.index, bars.length, layout().plotW) - p.x, m.hitY - p.y);
    if (d < bestD) { best = m; bestD = d; }
  }
  return best;
}

function showTip(p, lines) {
  const tip = $('chartTip');
  if (!lines) { tip.hidden = true; return; }
  tip.replaceChildren(...lines.map((t, k) => { const d = document.createElement(k ? 'div' : 'strong'); d.textContent = t; return d; }));
  tip.hidden = false;
  const wrap = $('chartWrap').getBoundingClientRect();
  tip.style.left = `${Math.min(p.x + 14, wrap.width - tip.offsetWidth - 8)}px`;
  tip.style.top = `${Math.max(8, Math.min(p.y + 14, wrap.height - tip.offsetHeight - 8))}px`;
}

canvas.addEventListener('pointerdown', e => {
  const p = pointer(e), L = layout();
  drag = { x: p.x, y: p.y, axis: p.x > L.plotW };
  canvas.setPointerCapture(e.pointerId);
});
canvas.addEventListener('pointermove', e => {
  const p = pointer(e), L = layout();
  if (drag) {
    const dx = p.x - drag.x, dy = p.y - drag.y;
    if (drag.axis) scalePrice(view, Math.exp(dy / 160), paint.range);
    else { panTime(view, dx, bars.length, L.plotW); if (Math.abs(dy) > 0 && !view.priceAuto) panPrice(view, dy, L.priceH, paint.range); }
    drag.x = p.x; drag.y = p.y; showTip(p, null); draw(); return;
  }
  if (!bars.length) return;
  const index = clamp(indexAt(view, p.x, bars.length, L.plotW), 0, bars.length - 1);
  const mark = nearestMark(p);
  hover = { x: p.x, y: p.y, index, mark };
  showTip(p, mark ? mark.lines : null);
  canvas.style.cursor = mark ? 'pointer' : p.x > L.plotW ? 'ns-resize' : 'crosshair';
  draw();
});
canvas.addEventListener('pointerup', () => { drag = null; });
canvas.addEventListener('pointerleave', () => { hover = null; showTip({ x: 0, y: 0 }, null); draw(); });
canvas.addEventListener('wheel', e => { e.preventDefault(); const p = pointer(e); zoomTime(view, e.deltaY < 0 ? 1.12 : 1 / 1.12, p.x, bars.length, layout().plotW); draw(); }, { passive: false });
canvas.addEventListener('dblclick', () => { resetTime(view); resetPrice(view); draw(); });
new ResizeObserver(draw).observe(canvas);

// Put a decision in the middle of the screen (from the decision list).
export function focusOn(at) {
  const i = bars.findIndex((b, k) => b.t <= at && (k === bars.length - 1 || bars[k + 1].t > at));
  if (i < 0) return false;
  const L = layout();
  view.rightOffset = (bars.length - 1 - i) - L.plotW / view.barSpacing / 2;
  resetPrice(view); draw();
  return true;
}

// ---------------------------------------------------------------- toolbar and data
function setTf(next) {
  if (!TIMEFRAME_SECONDS[next] || next === tf) return;
  tf = next; bars = []; lastFirstT = null; resetTime(view); resetPrice(view);
  try { localStorage.setItem(TF_KEY, tf); } catch { /* ignore */ }
  for (const b of $('tfSwitch').querySelectorAll('button')) b.classList.toggle('selected', b.dataset.tf === tf);
  void poll();
}
$('tfSwitch').addEventListener('click', e => { const b = e.target.closest('button[data-tf]'); if (b) setTf(b.dataset.tf); });
for (const b of $('tfSwitch').querySelectorAll('button')) b.classList.toggle('selected', b.dataset.tf === tf);
$('chartToggles').addEventListener('click', e => {
  const b = e.target.closest('button[data-layer]'); if (!b) return;
  layers[b.dataset.layer] = !layers[b.dataset.layer];
  b.setAttribute('aria-pressed', String(layers[b.dataset.layer]));
  try { localStorage.setItem(LAYERS_KEY, JSON.stringify(layers)); } catch { /* ignore */ }
  if (b.dataset.layer === 'footprint' || b.dataset.layer === 'delta') void poll();
  draw();
});
for (const b of $('chartToggles').querySelectorAll('button')) b.setAttribute('aria-pressed', String(layers[b.dataset.layer]));

function empty(text) {
  const box = $('chartEmpty');
  box.hidden = !text;
  if (text) $('chartEmptyText').textContent = text;
}

async function poll() {
  if (!bridge?.chart) { empty('График работает в настольном приложении AEGIS.'); return; }
  let data;
  try { data = await bridge.chart(tf, 1500, layers.footprint || layers.delta); } catch (error) { empty(String(error?.message || error)); return; }
  window.dispatchEvent(new CustomEvent('aegis:feed', { detail: data }));
  if (data.tick) {
    $('chartBid').textContent = data.tick.bid.toFixed(2);
    $('chartAsk').textContent = data.tick.ask.toFixed(2);
    spread = data.tick.ask - data.tick.bid;
    $('chartSpread').textContent = `$${spread.toFixed(2)}`;
  }
  if (!data.ready || !data.bars.length) {
    if (!bars.length) empty(data.problem || (data.account ? 'Загружаю свечи…' : 'Подключите счёт MT5, чтобы увидеть график.'));
    return;
  }
  const next = toBars(data.bars);
  if (bars.length && lastFirstT !== null) {
    const lastT = bars[bars.length - 1].t;
    followNewBars(view, next.filter(b => b.t > lastT).length);
  }
  bars = next; lastFirstT = bars[0]?.t ?? null;
  fp = data.fp || null;
  fpByT = new Map((fp?.bars || []).map(f => [f.t, f]));
  recompute();
  const a = calc.atr[bars.length - 1];
  $('chartAtr').textContent = Number.isFinite(a) ? a.toFixed(2) : '—';
  empty('');
  draw();
}

// The trader's state (polled by aegis-client): decisions, positions and orders.
function takeState(state) {
  const s = state?.status || {};
  marks = Array.isArray(s.marks) ? s.marks : [];
  positions = Array.isArray(s.positions) ? s.positions : [];
  orders = Array.isArray(s.orders) ? s.orders : [];
  if (bars.length) { recompute(); draw(); }
  renderDecisions();
}
window.addEventListener('aegis:state', e => takeState(e.detail));
window.addEventListener('g3po:zones', e => { zones = Array.isArray(e.detail?.zones) ? e.detail.zones : []; draw(); });

function renderDecisions() {
  const box = $('decisionList');
  const rows = marks.slice(-80).reverse();
  box.replaceChildren();
  if (!rows.length) {
    const d = document.createElement('div'); d.className = 'research-meta';
    d.textContent = 'Пока решений нет. Здесь появится каждое действие бота: ордера, входы, выходы и пропуски с причиной.';
    box.append(d); return;
  }
  for (const m of rows) {
    const row = document.createElement('button');
    row.type = 'button'; row.className = `decision-row k-${m.kind}${m.side > 0 ? ' long' : m.side < 0 ? ' short' : ''}${Number.isFinite(m.pnl) ? (m.pnl >= 0 ? ' win' : ' loss') : ''}`;
    row.title = describeMark(m, NAMES).join('\n');
    const t = String(m.t || '').slice(5, 16).replace('T', ' ');
    const cells = [['time', t], ['kind', MARK_KINDS[m.kind] || m.kind], ['sleeve', sleeveName(m.sleeve)],
      ['price', Number.isFinite(m.pnl) ? `${m.pnl >= 0 ? '+' : ''}${m.pnl.toFixed(2)} $` : Number.isFinite(m.price) ? m.price.toFixed(2) : m.kind === 'order' ? `${fmt(m.hi)} / ${fmt(m.lo)}` : ''],
      ['why', reasonRu(m.reason)]];
    for (const [cls, text] of cells) { const s = document.createElement('span'); s.className = cls; s.textContent = text; row.append(s); }
    row.addEventListener('click', () => { const at = markTime(m); if (at !== null && !focusOn(at)) toastOutside(); });
    box.append(row);
  }
}

function toastOutside() {
  const t = $('toast'); if (!t) return;
  t.textContent = 'Это решение старше загруженной истории. Выберите таймфрейм крупнее.'; t.classList.add('visible');
  clearTimeout(toastOutside.timer); toastOutside.timer = setTimeout(() => t.classList.remove('visible'), 3200);
}

if (canvas) {
  if (window.aegisLastState) takeState(window.aegisLastState); else renderDecisions();
  void poll();
  setInterval(() => { if (!document.hidden) void poll(); }, 2000);
  window.addEventListener('aegis:view', e => { if (e.detail === 'aegis') draw(); });
}
