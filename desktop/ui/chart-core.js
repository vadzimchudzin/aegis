// Pure maths for the AEGIS main chart: indicators, trading sessions and the bot's decision marks.
// Time everywhere is New York wall time written as UTC seconds (the feed and the trader agree on
// it), so a mark at "2026-03-03T09:45:00" lands on the bar that starts 09:45 NY.

export const TIMEFRAME_SECONDS = Object.freeze({ M1: 60, M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400 });

// [t, o, h, l, c, v] rows from the feed into bar objects.
export function toBars(rows) {
  return (Array.isArray(rows) ? rows : [])
    .filter(r => Array.isArray(r) && r.length >= 5 && r.slice(0, 5).every(Number.isFinite))
    .map(([t, o, h, l, c, v]) => ({ t, o, h, l, c, v: Number.isFinite(v) ? v : 0 }));
}

export function ema(values, period) {
  const out = new Array(values.length).fill(null);
  if (period < 1 || values.length < period) return out;
  const k = 2 / (period + 1);
  let prev = 0;
  for (let i = 0; i < period; i++) prev += values[i];
  prev /= period;
  out[period - 1] = prev;
  for (let i = period; i < values.length; i++) { prev = values[i] * k + prev * (1 - k); out[i] = prev; }
  return out;
}

export function bollinger(values, period = 20, width = 2) {
  const mid = new Array(values.length).fill(null), up = mid.slice(), down = mid.slice();
  for (let i = period - 1; i < values.length; i++) {
    let sum = 0, sq = 0;
    for (let j = i - period + 1; j <= i; j++) { sum += values[j]; sq += values[j] * values[j]; }
    const m = sum / period, sd = Math.sqrt(Math.max(0, sq / period - m * m));
    mid[i] = m; up[i] = m + width * sd; down[i] = m - width * sd;
  }
  return { mid, up, down };
}

export function atr(bars, period = 14) {
  const out = new Array(bars.length).fill(null);
  let prev = null;
  for (let i = 0; i < bars.length; i++) {
    const b = bars[i], pc = i ? bars[i - 1].c : b.c;
    const tr = Math.max(b.h - b.l, Math.abs(b.h - pc), Math.abs(b.l - pc));
    if (i < period - 1) { prev = (prev ?? 0) + tr; continue; }
    if (i === period - 1) { prev = (prev + tr) / period; out[i] = prev; continue; }
    prev = (prev * (period - 1) + tr) / period;
    out[i] = prev;
  }
  return out;
}

// The trading day of a NY timestamp: it starts at 17:00 NY and is named by the date it ends on.
export function sessionDay(t) {
  return new Date((t + 7 * 3600) * 1000).toISOString().slice(0, 10);
}

// Volume-weighted average price, restarted at the start of every trading day (17:00 NY).
export function sessionVwap(bars) {
  const out = new Array(bars.length).fill(null);
  let day = null, pv = 0, vol = 0;
  for (let i = 0; i < bars.length; i++) {
    const b = bars[i], d = sessionDay(b.t);
    if (d !== day) { day = d; pv = 0; vol = 0; }
    const w = Math.max(b.v, 1), typical = (b.h + b.l + b.c) / 3;
    pv += typical * w; vol += w;
    out[i] = pv / vol;
  }
  return out;
}

// Asia 19:00–03:00, London 03:00–08:00, New York 08:00–17:00 (NY time).
export function marketSession(t) {
  const hour = new Date(t * 1000).getUTCHours();
  if (hour >= 19 || hour < 3) return 'asia';
  if (hour < 8) return 'london';
  if (hour < 17) return 'ny';
  return 'close';
}

// Runs of bars in one session, for the background bands.
export function sessionBands(bars, from = 0, to = bars.length - 1) {
  const bands = [];
  for (let i = Math.max(0, from); i <= Math.min(to, bars.length - 1); i++) {
    const s = marketSession(bars[i].t), last = bands[bands.length - 1];
    if (last && last.session === s) last.to = i;
    else bands.push({ session: s, from: i, to: i });
  }
  return bands;
}

// The bar a timestamp falls into (bars sorted by time), or -1 outside the loaded history.
export function barIndexAt(bars, t, tfSeconds) {
  if (!bars.length || t < bars[0].t || t >= bars[bars.length - 1].t + tfSeconds) return -1;
  let lo = 0, hi = bars.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (bars[mid].t <= t) lo = mid; else hi = mid - 1;
  }
  return lo;
}

export function markTime(mark) {
  const ms = Date.parse(String(mark?.t ?? '').replace(/(Z|[+-]\d\d:\d\d)?$/, 'Z'));
  return Number.isFinite(ms) ? Math.floor(ms / 1000) : null;
}

const SIDE = { 1: 'лонг', '-1': 'шорт' };
export const MARK_KINDS = Object.freeze({
  order: 'Выставлены ордера', fill: 'Вход', entry: 'Вход по рынку', exit: 'Выход', close: 'Закрытие по времени',
  be: 'Стоп в безубыток', cancel: 'Ордер снят', skip: 'Вход пропущен', risk: 'Риск-менеджер'
});

const REASONS = [
  [/^target$/i, 'цель'], [/^stop$/i, 'стоп'], [/^sl$/i, 'стоп'], [/^tp$/i, 'цель'], [/^time$/i, 'время выхода'],
  [/^unknown$/i, 'нет данных брокера'], [/spread/i, 'широкий спред'], [/halt/i, 'стоп по просадке'],
  [/daily loss/i, 'дневной лимит убытка'], [/session ended/i, 'сессия закрылась раньше выхода']
];

export function reasonRu(text) {
  const s = String(text ?? '').trim();
  for (const [re, ru] of REASONS) if (re.test(s)) return re.source.startsWith('^') ? ru : `${ru} (${s})`;
  return s;
}

// Marks placed on bars, with the lines the tooltip shows. Marks outside the loaded bars are dropped.
export function placeMarks(marks, bars, tfSeconds, names = {}) {
  const out = [];
  for (const m of Array.isArray(marks) ? marks : []) {
    const t = markTime(m);
    if (t === null) continue;
    const index = barIndexAt(bars, t, tfSeconds);
    if (index < 0) continue;
    const price = Number.isFinite(m.price) ? m.price : Number.isFinite(m.hi) ? m.hi : Number.isFinite(m.lo) ? m.lo : bars[index].c;
    out.push({ ...m, index, price, at: t, lines: describeMark(m, names) });
  }
  return out;
}

const fmt = v => (Number.isFinite(v) ? v.toFixed(2) : '—');

export function describeMark(m, names = {}) {
  const head = `${MARK_KINDS[m.kind] || m.kind}${m.side ? ' · ' + SIDE[m.side] : ''}`;
  const lines = [head];
  if (m.sleeve) lines.push(`Стратегия: ${names[m.sleeve] || m.sleeve}`);
  if (m.kind === 'order') lines.push(`Покупка от ${fmt(m.hi)} / продажа от ${fmt(m.lo)}`);
  else if (Number.isFinite(m.price)) lines.push(`Цена: ${fmt(m.price)}`);
  if (Number.isFinite(m.lots)) lines.push(`Объём: ${m.lots.toFixed(2)} лота`);
  if (Number.isFinite(m.sl)) lines.push(`Стоп: ${fmt(m.sl)}${Number.isFinite(m.tp) ? ` · цель ${fmt(m.tp)}` : ''}`);
  if (Number.isFinite(m.risk_pct)) lines.push(`Риск: ${m.risk_pct.toFixed(2)}% счёта`);
  if (Number.isFinite(m.entry) && m.kind === 'exit') lines.push(`Вход был: ${fmt(m.entry)}`);
  if (Number.isFinite(m.pnl)) lines.push(`Результат: ${m.pnl >= 0 ? '+' : ''}${m.pnl.toFixed(2)} $`);
  if (m.reason) lines.push(`Почему: ${reasonRu(m.reason)}`);
  return lines;
}

// Entry–exit pairs drawn as a line from the fill to the close.
export function tradeLinks(placed) {
  const links = [];
  for (const exit of placed) {
    if (exit.kind !== 'exit' || !Number.isFinite(exit.entry)) continue;
    const opened = markTime({ t: exit.opened });
    const entry = placed.find(m => (m.kind === 'fill' || m.kind === 'entry') && (m.id === exit.id || (m.sleeve === exit.sleeve && opened !== null && Math.abs(m.at - opened) < 600)));
    if (entry) links.push({ from: entry, to: exit, win: (exit.pnl ?? 0) >= 0 });
  }
  return links;
}
