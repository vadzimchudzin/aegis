// Backtest numbers for the P&L and statistics windows. Pure functions over the backtest result
// ({start_equity, end_equity, curve: [[day, equity]], trade_list: [...]}), tested in Node.

const MONTHS = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'];
export { MONTHS };

const sum = a => a.reduce((s, v) => s + v, 0);
const mean = a => (a.length ? sum(a) / a.length : 0);
const round = (v, d = 2) => (Number.isFinite(v) ? Math.round(v * 10 ** d) / 10 ** d : null);

export function dailyReturns(curve) {
  const out = [];
  for (let i = 1; i < curve.length; i++) if (curve[i - 1][1]) out.push(curve[i][1] / curve[i - 1][1] - 1);
  return out;
}

// Drawdown in % from the running peak, for every point of the equity curve.
export function drawdown(curve, start) {
  let peak = start ?? (curve[0]?.[1] || 0), peakDay = curve[0]?.[0], worst = 0, worstUsd = 0, worstAt = null, longest = 0, since = null;
  const series = curve.map(([day, e]) => {
    if (e >= peak) {
      if (since) longest = Math.max(longest, daysBetween(since, day));
      peak = e; peakDay = day; since = null;
    } else if (!since) since = peakDay;
    const dd = peak ? (1 - e / peak) * 100 : 0;
    if (dd > worst) { worst = dd; worstAt = day; }
    worstUsd = Math.max(worstUsd, peak - e);
    return [day, -dd];
  });
  if (since && curve.length) longest = Math.max(longest, daysBetween(since, curve[curve.length - 1][0]));
  return { series, maxPct: round(worst), maxUsd: round(worstUsd), at: worstAt, longestDays: longest };
}

function daysBetween(a, b) {
  return Math.round((Date.parse(b.slice(0, 10)) - Date.parse(a.slice(0, 10))) / 86_400_000);
}

// Month by month % change of equity: {years: [{year, months: [12 × % or null], total}]}.
export function monthly(curve, start) {
  const last = new Map(); // 'YYYY-MM' -> equity at the month's last point
  for (const [day, e] of curve) last.set(day.slice(0, 7), e);
  const keys = [...last.keys()].sort();
  const years = new Map();
  let prev = start ?? (curve[0]?.[1] || 0);
  for (const k of keys) {
    const e = last.get(k), y = k.slice(0, 4), m = Number(k.slice(5, 7)) - 1;
    if (!years.has(y)) years.set(y, { year: y, months: Array(12).fill(null), first: prev });
    years.get(y).months[m] = prev ? round((e / prev - 1) * 100) : null;
    years.get(y).last = e;
    prev = e;
  }
  return [...years.values()].map(r => ({ year: r.year, months: r.months, total: r.first ? round((r.last / r.first - 1) * 100) : null }));
}

function streaks(pnls) {
  let win = 0, loss = 0, w = 0, l = 0;
  for (const p of pnls) {
    if (p > 0) { w++; l = 0; } else if (p < 0) { l++; w = 0; } else { w = 0; l = 0; }
    win = Math.max(win, w); loss = Math.max(loss, l);
  }
  return { win, loss };
}

const minutes = t => (Date.parse(t.closed) - Date.parse(t.opened)) / 60_000;

// Risk of one trade in $ from its first stop, when the result carries it; R = P/L ÷ that risk.
export function tradeR(t) {
  if (!t.sl0 || !t.lots) return null;
  const risk = Math.abs(t.entry - t.sl0) * t.lots * 100;
  return risk > 0 ? t.pnl / risk : null;
}

export function statistics(r) {
  const trades = r?.trade_list || [];
  const pnls = trades.map(t => t.pnl);
  const wins = pnls.filter(p => p > 0), losses = pnls.filter(p => p < 0);
  const rets = dailyReturns(r?.curve || []);
  const m = mean(rets);
  const down = rets.filter(x => x < 0);
  const dd = Math.sqrt(down.length ? sum(down.map(x => x * x)) / rets.length : 0);
  const sd = Math.sqrt(rets.length > 1 ? sum(rets.map(x => (x - m) ** 2)) / (rets.length - 1) : 0);
  const rs = trades.map(tradeR).filter(v => v != null);
  const st = streaks(pnls);
  const months = r?.curve?.length ? Math.max(daysBetween(r.curve[0][0], r.curve[r.curve.length - 1][0]) / 30.44, 1) : 1;
  const grossWin = sum(wins), grossLoss = -sum(losses);
  const side = s => { const g = trades.filter(t => t.side === s); return { trades: g.length, pnl: round(sum(g.map(t => t.pnl))), win: g.length ? round(g.filter(t => t.pnl > 0).length / g.length * 100, 1) : null }; };
  const reasons = {};
  for (const t of trades) { const k = t.why || '—'; (reasons[k] ||= { trades: 0, pnl: 0 }); reasons[k].trades++; reasons[k].pnl = round(reasons[k].pnl + t.pnl); }
  return {
    trades: trades.length,
    net: round(sum(pnls)),
    profitFactor: grossLoss > 0 ? round(grossWin / grossLoss) : null,
    sharpe: sd ? round(m / sd * Math.sqrt(365)) : null,
    sortino: dd ? round(m / dd * Math.sqrt(365)) : null,
    winRate: trades.length ? round(wins.length / trades.length * 100, 1) : null,
    avgTrade: trades.length ? round(mean(pnls)) : null,
    avgWin: wins.length ? round(mean(wins)) : null,
    avgLoss: losses.length ? round(mean(losses)) : null,
    payoff: wins.length && losses.length ? round(mean(wins) / -mean(losses)) : null,
    best: pnls.length ? round(Math.max(...pnls)) : null,
    worst: pnls.length ? round(Math.min(...pnls)) : null,
    avgR: rs.length ? round(mean(rs)) : null,
    maxWinStreak: st.win, maxLossStreak: st.loss,
    avgMae: trades.length ? round(mean(trades.map(t => t.mae || 0))) : null,
    avgMfe: trades.length ? round(mean(trades.map(t => t.mfe || 0))) : null,
    avgHoldMin: trades.length ? Math.round(mean(trades.map(minutes))) : null,
    perMonth: round(trades.length / months, 1),
    swap: round(sum(trades.map(t => t.swap || 0))),
    long: side(1), short: side(-1), reasons
  };
}

// Small seeded generator, so the same result always gives the same Monte Carlo numbers.
function rng(seed) {
  let s = seed >>> 0 || 1;
  return () => { s ^= s << 13; s ^= s >>> 17; s ^= s << 5; return ((s >>> 0) % 1_000_000) / 1_000_000; };
}

// Reshuffle the order of the trades many times: how bad could the drawdown and the end have been
// with the same trades in another order. Returns 5th / 50th / 95th percentiles.
export function monteCarlo(trades, start, runs = 1000, seed = 7) {
  const p = trades.map(t => t.pnl);
  if (!p.length || !start) return null;
  const rand = rng(seed), ends = [], dds = [], usd = [];
  for (let k = 0; k < runs; k++) {
    const a = p.slice();
    for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(rand() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; }
    let e = start, peak = start, worst = 0, worstUsd = 0;
    for (const v of a) { e += v; peak = Math.max(peak, e); worst = Math.max(worst, peak > 0 ? 1 - e / peak : 1); worstUsd = Math.max(worstUsd, peak - e); }
    ends.push((e / start - 1) * 100); dds.push(worst * 100); usd.push(worstUsd);
  }
  ends.sort((x, y) => x - y); dds.sort((x, y) => x - y); usd.sort((x, y) => x - y);
  const q = (a, f) => round(a[Math.min(a.length - 1, Math.floor(f * a.length))]);
  return { runs, end: { p5: q(ends, 0.05), p50: q(ends, 0.5), p95: q(ends, 0.95) }, dd: { p5: q(dds, 0.05), p50: q(dds, 0.5), p95: q(dds, 0.95) }, ddUsd: { p5: q(usd, 0.05), p50: q(usd, 0.5), p95: q(usd, 0.95) }, ruin: round(ends.filter(v => v <= -50).length / runs * 100, 1) };
}

export function finrez(r) {
  if (!r?.curve?.length) return null;
  const d = drawdown(r.curve, r.start_equity);
  return {
    period: `${r.curve[0][0]} — ${r.curve[r.curve.length - 1][0]}`,
    start: r.start_equity, end: r.end_equity,
    net: round(r.end_equity - r.start_equity), returnPct: r.return_pct, cagr: r.cagr_pct,
    maxDdPct: d.maxPct, maxDdUsd: d.maxUsd, ddAt: d.at, longestDdDays: d.longestDays,
    recovery: d.maxUsd ? round((r.end_equity - r.start_equity) / d.maxUsd) : null,
    equity: r.curve, drawdown: d.series, months: monthly(r.curve, r.start_equity)
  };
}

const money = v => (v == null ? '—' : `${v > 0 ? '+' : v < 0 ? '−' : ''}$${Math.abs(v).toLocaleString('ru-RU', { maximumFractionDigits: 2 })}`);
const pct = v => (v == null ? '—' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toLocaleString('ru-RU', { maximumFractionDigits: 2 })}%`);
const plain = (v, suffix = '', digits = null) => (v == null ? '—' : `${(digits == null ? String(v) : Number(v).toFixed(digits)).replace('.', ',')}${suffix}`);
export const fmt = { money, pct, plain };

export function hold(minutesValue) {
  if (minutesValue == null) return '—';
  if (minutesValue < 60) return `${minutesValue} мин`;
  const h = Math.floor(minutesValue / 60), m = minutesValue % 60;
  if (h < 24) return m ? `${h} ч ${m} мин` : `${h} ч`;
  return `${Math.floor(h / 24)} д ${h % 24} ч`;
}
