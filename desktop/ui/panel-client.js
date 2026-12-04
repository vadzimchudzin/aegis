// One script for the three side windows: backtest settings, P&L (финрез) and statistics.
// The window kind comes from ?w=; all three read the same last backtest result and redraw when
// any window finishes a new one.
import { SLEEVES } from './aegis-view.js';
import { reasonRu } from './chart-core.js';
import { statistics, finrez, monteCarlo, tradeR, fmt, hold, MONTHS } from './stats-core.js';

const $ = id => document.getElementById(id);
const studio = window.goldStudio;
const panels = window.aegisPanels;
const kind = ['backtest', 'finrez', 'stats'].includes(new URLSearchParams(location.search).get('w')) ? new URLSearchParams(location.search).get('w') : 'stats';
const TITLES = { backtest: 'Бэктест', finrez: 'Финансовый результат', stats: 'Статистика' };
const NAMES = Object.fromEntries(Object.entries(SLEEVES).map(([k, v]) => [k, v.title]));
const sleeveName = k => NAMES[k] || k || '—';
const SETTINGS_KEY = 'aegis-bt-settings';
const clean = e => String(e?.message || e).replace(/^Error invoking remote method '[^']+': (Error: )?/, '');
const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
const tone = v => (v > 0 ? 'buy-text' : v < 0 ? 'sell-text' : '');

let result = null;

function problem(text) { const p = $('pwProblem'); p.textContent = text || ''; p.hidden = !text; }
function toast(text) { const t = $('toast'); t.textContent = text; t.classList.add('visible'); setTimeout(() => t.classList.remove('visible'), 2200); }

function palette() {
  const css = getComputedStyle(document.documentElement);
  const v = (n, f) => (css.getPropertyValue(n) || '').trim() || f;
  return { up: v('--cyan', '#26a69a'), down: v('--red', '#ef5350'), gold: v('--gold', '#ffc799'), text: v('--text', '#fff'), muted: v('--muted-2', '#888'), line: v('--line', 'rgba(255,255,255,.12)'), mono: v('--mono', 'monospace') };
}

function facts(target, rows) {
  const box = $(target); box.replaceChildren();
  for (const [k, val, cls, title] of rows) { const d = el('div'); if (title) d.title = title; d.append(el('span', '', k), el('b', cls || '', val)); box.append(d); }
}

function sizeCanvas(c, cssH) {
  const dpr = window.devicePixelRatio || 1;
  const w = Math.max(10, c.clientWidth), h = cssH;
  c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); c.style.height = `${h}px`;
  const ctx = c.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h);
  return { ctx, w, h };
}

// A line over time with a price axis on the right and a few dates below.
function lineChart(c, points, { height, color, fill = false, zero = null, format }) {
  const { ctx, w, h } = sizeCanvas(c, height);
  if (points.length < 2) return;
  const p = palette(), right = 58, bottom = 16;
  const vals = points.map(x => x[1]);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (zero != null) { lo = Math.min(lo, zero); hi = Math.max(hi, zero); }
  if (hi === lo) hi = lo + 1;
  const X = i => i / (points.length - 1) * (w - right);
  const Y = v => 4 + (hi - v) / (hi - lo) * (h - bottom - 8);
  ctx.font = `10px ${p.mono}`; ctx.fillStyle = p.muted; ctx.strokeStyle = p.line; ctx.lineWidth = 1;
  for (let k = 0; k <= 3; k++) {
    const v = lo + (hi - lo) * k / 3, y = Math.round(Y(v)) + 0.5;
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w - right, y); ctx.stroke();
    ctx.fillText(format(v), w - right + 6, y + 3);
  }
  const ticks = Math.min(5, points.length);
  for (let k = 0; k < ticks; k++) { const i = Math.round(k * (points.length - 1) / Math.max(1, ticks - 1)); const s = String(points[i][0]).slice(0, 7); ctx.fillText(s, Math.min(X(i), w - right - 44), h - 3); }
  ctx.beginPath(); points.forEach(([, v], i) => (i ? ctx.lineTo(X(i), Y(v)) : ctx.moveTo(X(i), Y(v))));
  ctx.strokeStyle = color; ctx.lineWidth = 1.5; ctx.stroke();
  if (fill) { ctx.lineTo(X(points.length - 1), Y(zero ?? lo)); ctx.lineTo(0, Y(zero ?? lo)); ctx.closePath(); ctx.globalAlpha = 0.14; ctx.fillStyle = color; ctx.fill(); ctx.globalAlpha = 1; }
}

// ------------------------------------------------------------------------------------ финрез
function renderFinrez() {
  const f = finrez(result);
  if (!f) { facts('frFacts', [['Нет данных', 'Запустите бэктест']]); return; }
  $('pwPeriod').textContent = f.period;
  facts('frFacts', [
    ['Итог', fmt.money(f.net), tone(f.net)], ['Доходность', fmt.pct(f.returnPct), tone(f.returnPct)],
    ['В год', fmt.pct(f.cagr), tone(f.cagr)], ['Депозит', `$${Math.round(f.start).toLocaleString('ru-RU')} → $${Math.round(f.end).toLocaleString('ru-RU')}`],
    ['Макс. просадка', `${fmt.plain(f.maxDdPct, '%')} · $${Math.round(f.maxDdUsd).toLocaleString('ru-RU')}`, 'sell-text', f.ddAt ? `Самая глубокая точка: ${f.ddAt}` : ''],
    ['Дольше всего под пиком', `${f.longestDdDays} дн.`], ['Итог ÷ просадка', fmt.plain(f.recovery), '', 'Фактор восстановления: сколько раз прибыль перекрывает худшую просадку'],
    ['Своп за период', fmt.money(statistics(result).swap)]
  ]);
  const p = palette();
  lineChart($('frEquity'), f.equity, { height: 170, color: p.gold, fill: false, format: v => `$${Math.round(v).toLocaleString('ru-RU')}` });
  lineChart($('frDd'), f.drawdown, { height: 90, color: p.down, fill: true, zero: 0, format: v => `${v.toFixed(1)}%` });
  const t = $('frMonths'); t.replaceChildren();
  const head = el('tr'); head.append(el('th', '', 'Год'), ...MONTHS.map(m => el('th', '', m)), el('th', '', 'Год, %')); t.append(head);
  for (const y of f.months.slice().reverse()) {
    const tr = el('tr'); tr.append(el('td', 'pw-year', y.year));
    for (const v of y.months) { const td = el('td', v == null ? 'pw-empty' : tone(v), v == null ? '' : v.toFixed(1).replace('.', ',')); if (v != null) td.style.setProperty('--heat', String(Math.min(1, Math.abs(v) / 6))); tr.append(td); }
    tr.append(el('td', `pw-total ${tone(y.total)}`, y.total == null ? '' : y.total.toFixed(1).replace('.', ',')));
    t.append(tr);
  }
}

// ---------------------------------------------------------------------------------- статистика
let picked = null;
function tradesView() {
  const all = (result?.trade_list || []).map((t, i) => ({ ...t, i }));
  const s = $('stSleeve').value, order = $('stSort').value;
  const list = all.filter(t => !s || t.sleeve === s);
  if (order === 'best') list.sort((a, b) => b.pnl - a.pnl); else if (order === 'worst') list.sort((a, b) => a.pnl - b.pnl); else list.reverse();
  return { all, list };
}

function renderTrades() {
  const { all, list } = tradesView();
  $('stCount').textContent = `${list.length} из ${all.length}`;
  const box = $('stTrades'); box.replaceChildren();
  for (const t of list.slice(0, 500)) {
    const row = el('button', `pw-trade-row${picked === t.i ? ' on' : ''}`); row.type = 'button'; row.setAttribute('role', 'option');
    row.append(el('span', 'pw-when', t.opened.slice(0, 16).replace('T', ' ')), el('span', t.side > 0 ? 'buy-text' : 'sell-text', t.side > 0 ? 'Лонг' : 'Шорт'),
      el('span', 'pw-sleeve', sleeveName(t.sleeve)), el('b', tone(t.pnl), fmt.money(t.pnl)));
    row.addEventListener('click', () => { picked = t.i; renderTrades(); renderTrade(t); });
    box.append(row);
  }
  if (list.length > 500) box.append(el('div', 'research-meta', `Показаны первые 500. Сузьте список фильтром.`));
}

function renderTrade(t) {
  $('stTradeTitle').textContent = `${sleeveName(t.sleeve)} · ${t.side > 0 ? 'лонг' : 'шорт'} · ${t.opened.slice(0, 10)}`;
  const r = tradeR(t);
  const mins = Math.round((Date.parse(t.closed) - Date.parse(t.opened)) / 60_000);
  facts('stTradeFacts', [
    ['Вход', `${t.entry.toFixed(2)} · ${t.opened.slice(11, 16)}`], ['Выход', `${t.exit.toFixed(2)} · ${t.closed.slice(11, 16)}`],
    ['Результат', `${fmt.money(t.pnl)}${r == null ? '' : ` · ${r >= 0 ? '+' : '−'}${Math.abs(r).toFixed(2)}R`}`, tone(t.pnl)], ['Почему вышел', reasonRu(t.why)],
    ['Стоп', t.sl0 ? t.sl0.toFixed(2) : '—'], ['Лоты', t.lots.toFixed(2)],
    ['Худшее по ходу', t.mae != null ? `−$${t.mae.toFixed(2)}/унц.` : '—', 'sell-text', 'MAE: насколько цена уходила против позиции'], ['Лучшее по ходу', t.mfe != null ? `+$${t.mfe.toFixed(2)}/унц.` : '—', 'buy-text', 'MFE: насколько цена уходила в пользу позиции'],
    ['Держали', hold(mins)], ['Своп', fmt.money(t.swap || 0)]
  ]);
  drawSnippet(t);
}

// A piece of the chart around one trade: candles, entry and exit marks, the first stop.
function drawSnippet(t) {
  const c = $('stSnippet');
  const { ctx, w, h } = sizeCanvas(c, 230);
  const bars = t.chart?.c || [];
  const p = palette();
  if (!bars.length) { ctx.fillStyle = p.muted; ctx.font = `11px ${p.mono}`; ctx.fillText('Для этой сделки нет свечей. Перезапустите бэктест.', 10, 24); return; }
  const right = 58, bottom = 16;
  const prices = bars.flatMap(b => [b[2], b[3]]).concat([t.entry, t.exit, ...(t.sl0 ? [t.sl0] : [])]);
  let lo = Math.min(...prices), hi = Math.max(...prices); const pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad;
  const cw = (w - right) / bars.length;
  const X = i => i * cw + cw / 2, Y = v => 4 + (hi - v) / (hi - lo) * (h - bottom - 8);
  const at = iso => { const s = Date.parse(iso.slice(0, 16)); let k = 0; for (let i = 0; i < bars.length; i++) if (Date.parse(bars[i][0]) <= s) k = i; return k; };
  const ia = at(t.opened), ib = at(t.closed);
  ctx.fillStyle = t.pnl >= 0 ? p.up : p.down; ctx.globalAlpha = 0.07; ctx.fillRect(X(ia) - cw / 2, 0, (ib - ia + 1) * cw, h - bottom); ctx.globalAlpha = 1;
  ctx.font = `10px ${p.mono}`; ctx.strokeStyle = p.line; ctx.fillStyle = p.muted; ctx.lineWidth = 1;
  for (let k = 0; k <= 3; k++) { const v = lo + (hi - lo) * k / 3, y = Math.round(Y(v)) + 0.5; ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w - right, y); ctx.stroke(); ctx.fillText(v.toFixed(2), w - right + 6, y + 3); }
  for (const i of [0, Math.floor(bars.length / 2), bars.length - 1]) ctx.fillText(bars[i][0].slice(11, 16), Math.min(Math.max(0, X(i) - 14), w - right - 30), h - 3);
  bars.forEach((b, i) => {
    const up = b[4] >= b[1]; ctx.strokeStyle = ctx.fillStyle = up ? p.up : p.down;
    ctx.beginPath(); ctx.moveTo(X(i), Y(b[2])); ctx.lineTo(X(i), Y(b[3])); ctx.stroke();
    const y1 = Y(Math.max(b[1], b[4])), y2 = Y(Math.min(b[1], b[4]));
    ctx.fillRect(X(i) - Math.max(1, cw * 0.32), y1, Math.max(2, cw * 0.64), Math.max(1, y2 - y1));
  });
  const level = (v, color, label, dash) => { const y = Y(v); ctx.setLineDash(dash || []); ctx.strokeStyle = color; ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w - right, y); ctx.stroke(); ctx.setLineDash([]); ctx.fillStyle = color; ctx.fillText(label, 4, y - 4); };
  if (t.sl0) level(t.sl0, p.down, `стоп ${t.sl0.toFixed(2)}`, [4, 4]);
  ctx.strokeStyle = p.gold; ctx.setLineDash([2, 3]); ctx.beginPath(); ctx.moveTo(X(ia), Y(t.entry)); ctx.lineTo(X(ib), Y(t.exit)); ctx.stroke(); ctx.setLineDash([]);
  const tri = (x, y, dir, color) => { ctx.fillStyle = color; ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x - 6, y + dir * 9); ctx.lineTo(x + 6, y + dir * 9); ctx.closePath(); ctx.fill(); };
  tri(X(ia), Y(t.entry) + (t.side > 0 ? 3 : -3), t.side > 0 ? 1 : -1, t.side > 0 ? p.up : p.down);
  ctx.fillStyle = p.gold; ctx.beginPath(); ctx.arc(X(ib), Y(t.exit), 4, 0, Math.PI * 2); ctx.fill();
}

function renderStats() {
  const s = statistics(result);
  if (!result) { facts('stFacts', [['Нет данных', 'Запустите бэктест']]); return; }
  $('pwPeriod').textContent = result.curve?.length ? `${result.curve[0][0]} — ${result.curve[result.curve.length - 1][0]}` : '';
  facts('stFacts', [
    ['Сделок', `${s.trades} · ${fmt.plain(s.perMonth)} в мес.`], ['Итог', fmt.money(s.net), tone(s.net)], ['Профит-фактор', fmt.plain(s.profitFactor, '', 2)], ['Винрейт', fmt.plain(s.winRate, '%')],
    ['Sharpe', fmt.plain(s.sharpe, '', 2), '', 'По дневной доходности, в год'], ['Sortino', fmt.plain(s.sortino, '', 2), '', 'Как Sharpe, но считает только падения'], ['Средняя сделка', fmt.money(s.avgTrade), tone(s.avgTrade)], ['Средний R', fmt.plain(s.avgR), tone(s.avgR), 'Результат ÷ риск до первого стопа'],
    ['Средняя прибыль', fmt.money(s.avgWin), 'buy-text'], ['Средний убыток', fmt.money(s.avgLoss), 'sell-text'], ['Прибыль ÷ убыток', fmt.plain(s.payoff)], ['Держим в среднем', hold(s.avgHoldMin)],
    ['Серия плюсов', String(s.maxWinStreak)], ['Серия минусов', String(s.maxLossStreak)], ['MAE / MFE, $/унц.', `${fmt.plain(s.avgMae)} / ${fmt.plain(s.avgMfe)}`, '', 'Среднее худшее и лучшее движение по ходу сделки'],
    ['Лонг / шорт', `${fmt.money(s.long.pnl)} / ${fmt.money(s.short.pnl)}`, '', `Лонг: ${s.long.trades} сд., винрейт ${fmt.plain(s.long.win, '%')}. Шорт: ${s.short.trades} сд., винрейт ${fmt.plain(s.short.win, '%')}`]
  ]);
  const sel = $('stSleeve'); const keep = sel.value;
  sel.replaceChildren(el('option', '', 'Все стратегии')); sel.firstChild.value = '';
  for (const k of Object.keys(result.by_strategy || {})) { const o = el('option', '', sleeveName(k)); o.value = k; sel.append(o); }
  sel.value = keep;
  const t = $('stBySleeve'); t.replaceChildren();
  const head = el('tr'); head.append(...['Стратегия', 'Сделок', 'Винрейт', 'Итог'].map(x => el('th', '', x))); t.append(head);
  for (const [k, v] of Object.entries(result.by_strategy || {})) {
    const tr = el('tr'); tr.append(el('td', '', sleeveName(k)), el('td', '', String(v.trades)), el('td', '', `${v.trades ? Math.round(v.wins / v.trades * 100) : 0}%`), el('td', tone(v.pnl), fmt.money(v.pnl))); t.append(tr);
  }
  const mc = monteCarlo(result.trade_list || [], result.start_equity);
  const m = $('stMonte'); m.replaceChildren();
  if (mc) {
    const real = finrez(result);
    const h2 = el('tr'); h2.append(...['Макс. просадка', 'В бэктесте', 'Обычно', 'Плохо (1 из 20)', 'Лучше всего'].map(x => el('th', '', x))); m.append(h2);
    const r1 = el('tr'); r1.append(el('td', '', '% от пика'), el('td', '', fmt.plain(real?.maxDdPct, '%')), el('td', '', fmt.plain(mc.dd.p50, '%')), el('td', 'sell-text', fmt.plain(mc.dd.p95, '%')), el('td', '', fmt.plain(mc.dd.p5, '%')));
    const usd = v => `$${Math.round(v).toLocaleString('ru-RU')}`;
    const r2 = el('tr'); r2.append(el('td', '', 'в $'), el('td', '', real ? usd(real.maxDdUsd) : '—'), el('td', '', usd(mc.ddUsd.p50)), el('td', 'sell-text', usd(mc.ddUsd.p95)), el('td', '', usd(mc.ddUsd.p5)));
    m.append(r1, r2);
  }
  renderTrades();
  const first = picked != null ? (result.trade_list || [])[picked] : null;
  if (first) renderTrade({ ...first, i: picked });
}

// ------------------------------------------------------------------------------------ бэктест
const FIELDS = ['btFrom', 'btTo', 'btOffset', 'btCost', 'btSlip', 'btSwapLong', 'btSwapShort', 'btEquity', 'btScale', 'btMaxDd', 'btDailyLoss'];
let historyFile = '';
function loadSettings() {
  let s = {};
  try { s = JSON.parse(localStorage.getItem(SETTINGS_KEY) || '{}'); } catch { s = {}; }
  for (const id of FIELDS) if (s[id] != null) $(id).value = s[id];
  historyFile = s.history || localStorage.getItem('studioHistory') || '';
  $('btHistory').textContent = historyFile ? historyFile.split(/[\\/]/).pop() : 'не выбран';
  return s;
}
function saveSettings(names) {
  const s = Object.fromEntries(FIELDS.map(id => [id, $(id).value]));
  s.history = historyFile; s.names = names;
  try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(s)); } catch { /* ignore */ }
}
const chosen = () => [...document.querySelectorAll('#btNames input:checked')].map(i => i.value);

async function renderBacktest(saved) {
  try {
    const items = await studio.list();
    await setupOptimize(items);
    const box = $('btNames'); box.replaceChildren();
    for (const it of items) {
      if (!it.strategy) continue;
      const name = it.strategy.name, l = el('label'), i = el('input');
      i.type = 'checkbox'; i.value = name; i.checked = Array.isArray(saved?.names) && saved.names.length ? saved.names.includes(name) : it.strategy.enabled !== false;
      l.append(i, el('span', '', sleeveName(name)));
      if (it.strategy.enabled === false) l.append(el('small', 'research-meta', 'выключена'));
      box.append(l);
    }
  } catch (e) { problem(clean(e)); }
  showLastFacts();
}
function showLastFacts() {
  if (!result) return;
  const s = statistics(result);
  facts('btFacts', [['Итог', fmt.money(s.net), tone(s.net)], ['В год', fmt.pct(result.cagr_pct), tone(result.cagr_pct)], ['Макс. просадка', fmt.plain(result.max_dd_pct, '%'), 'sell-text'], ['Сделок', String(s.trades)], ['Профит-фактор', fmt.plain(s.profitFactor)], ['Sharpe', fmt.plain(s.sharpe)]]);
}

async function run() {
  if (!historyFile) { toast('Сначала выберите файл истории.'); return; }
  const names = chosen();
  if (!names.length) { toast('Отметьте хотя бы одну стратегию.'); return; }
  saveSettings(names);
  const v = id => $(id).value;
  const o = { history: historyFile, from: v('btFrom'), to: v('btTo'), serverOffset: v('btOffset'), cost: v('btCost'), slip: v('btSlip'), swapLong: v('btSwapLong'), swapShort: v('btSwapShort'), equity: v('btEquity'), scale: v('btScale'), maxDd: v('btMaxDd'), dailyLoss: v('btDailyLoss'), names };
  $('btRun').disabled = true; $('btCancel').hidden = false; $('btProgress').hidden = false; problem(''); $('btNote').textContent = 'идёт…';
  const bar = $('btProgress').firstElementChild; bar.style.width = '2%';
  const poll = setInterval(async () => { try { const p = await studio.progress(); bar.style.width = `${Math.max(2, p.progress * 100)}%`; } catch { /* next tick */ } }, 700);
  const started = Date.now();
  try { result = await studio.backtest(o); showLastFacts(); $('btNote').textContent = `готово за ${Math.round((Date.now() - started) / 1000)} с`; void panels?.open('finrez'); void panels?.open('stats'); }
  catch (e) { problem(`Бэктест: ${clean(e)}`); $('btNote').textContent = ''; }
  finally { clearInterval(poll); $('btRun').disabled = false; $('btCancel').hidden = true; $('btProgress').hidden = true; }
}

// ----------------------------------------------------------------------------- GA / WFA
const OP_KEY = 'aegis-optimize';
const DEFAULT_PARAMS = [{ path: 'target.r', lo: 1, hi: 4, step: 0.5 }, { path: 'sizing.risk_pct', lo: 0.2, hi: 0.5, step: 0.05 }];
// G3Po zone strategies: what actually changes the result there.
const ZONE_PARAMS = [{ path: 'entry.min_strength', lo: 0.3, hi: 0.8, step: 0.1 }, { path: 'stop.buffer_atr', lo: 0.25, hi: 1.5, step: 0.25 },
  { path: 'target.r', lo: 1, hi: 3, step: 0.5 }, { path: 'entry.zones.pivotWidth', lo: 1, hi: 4, step: 1 }];
let opItems = [];
const isZone = name => opItems.find(it => it.strategy?.name === name)?.strategy?.entry?.type === 'zone';
function paramRows(list) {
  const t = $('opParams'); t.replaceChildren();
  const h = el('tr'); h.append(...['Параметр', 'От', 'До', 'Шаг', ''].map(x => el('th', '', x))); t.append(h);
  for (const p of list) {
    const tr = el('tr');
    const inp = (v, w, type = 'number') => { const i = el('input'); i.type = type; i.value = v; i.style.width = w; if (type === 'number') i.step = 'any'; const td = el('td'); td.append(i); return td; };
    const del = el('button', 'research-button', '×'); del.type = 'button'; del.title = 'Убрать'; del.addEventListener('click', () => { tr.remove(); });
    const tdd = el('td'); tdd.append(del);
    tr.append(inp(p.path, '150px', 'text'), inp(p.lo, '64px'), inp(p.hi, '64px'), inp(p.step, '64px'), tdd);
    t.append(tr);
  }
}
const readParams = () => [...$('opParams').querySelectorAll('tr')].slice(1).map(tr => { const v = [...tr.querySelectorAll('input')].map(i => i.value.trim()); return { path: v[0], lo: v[1], hi: v[2], step: v[3] }; }).filter(p => p.path);
const OP_FIELDS = ['opMode', 'opObjective', 'opMinTrades', 'opPop', 'opGens', 'opMutation', 'opTrain', 'opTest'];
function opModeView() { for (const l of document.querySelectorAll('[data-wfa]')) l.hidden = $('opMode').value !== 'wfa'; }

function renderOptimize(o) {
  const box = $('opResult'); box.replaceChildren();
  if (!o) return;
  const names = o.params.map(p => p.path);
  if (o.mode === 'wfa') {
    const f = el('div', 'detail-stats pw-facts'); box.append(f);
    const add = (k, v, c, t) => { const d = el('div'); if (t) d.title = t; d.append(el('span', '', k), el('b', c || '', v)); f.append(d); };
    add('Вне выборки, всего', fmt.pct(o.oos?.return_pct), tone(o.oos?.return_pct), 'Склейка окон проверки: параметры там не подбирались');
    add('В год', fmt.pct(o.oos?.cagr_pct), tone(o.oos?.cagr_pct)); add('Просадка', fmt.plain(o.oos?.max_dd_pct, '%'), 'sell-text');
    add('Sharpe', fmt.plain(o.oos?.sharpe, '', 2)); add('Окон в плюсе', o.test_positive || '—');
    add('Эффективность', fmt.plain(o.efficiency_pct, '%'), '', 'Какая часть годовой доходности подбора сохранилась на проверке. Ниже 50% — подгонка');
    const t = el('table', 'pw-table'); const h = el('tr'); h.append(...['Подбор', 'Проверка', ...names, 'Подбор, %/год', 'Проверка, %/год'].map(x => el('th', '', x))); t.append(h);
    for (const w of o.windows) {
      const tr = el('tr'); const c = w.test_result?.cagr_pct;
      tr.append(el('td', '', `${w.train[0].slice(0, 7)}…${w.train[1].slice(0, 7)}`), el('td', '', `${w.test[0].slice(0, 7)}…${w.test[1].slice(0, 7)}`), ...w.values.map(v => el('td', '', String(v))), el('td', '', fmt.plain(w.train_cagr_pct)), el('td', tone(c), fmt.plain(c)));
      t.append(tr);
    }
    const wrap = el('div', 'pw-table-wrap'); wrap.append(t); box.append(wrap);
    if (o.oos_curve?.length > 1) { const c = el('canvas', 'pw-canvas'); box.append(c); lineChart(c, o.oos_curve, { height: 120, color: palette().gold, format: v => `$${Math.round(v).toLocaleString('ru-RU')}` }); }
  } else {
    box.append(el('p', 'research-meta', `Проверено наборов: ${o.evaluated}. Это подбор на всём периоде, без проверки вне выборки: цифры завышены.`));
    const t = el('table', 'pw-table'); const h = el('tr'); h.append(...[...names, 'Сделок', '%/год', 'Просадка', 'Sharpe', 'PF'].map(x => el('th', '', x))); t.append(h);
    for (const r of o.top.slice(0, 10)) { const tr = el('tr'); tr.append(...r.values.map(v => el('td', '', String(v))), el('td', '', String(r.trades)), el('td', tone(r.cagr_pct), fmt.plain(r.cagr_pct)), el('td', '', fmt.plain(r.max_dd_pct, '%')), el('td', '', fmt.plain(r.sharpe, '', 2)), el('td', '', fmt.plain(r.profit_factor, '', 2))); t.append(tr); }
    box.append(t);
  }
}

async function setupOptimize(items) {
  const sel = $('opName'); sel.replaceChildren();
  for (const it of items) if (it.strategy) { const o = el('option', '', sleeveName(it.strategy.name)); o.value = it.strategy.name; sel.append(o); }
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(OP_KEY) || '{}'); } catch { saved = {}; }
  for (const id of OP_FIELDS) if (saved[id] != null) $(id).value = saved[id];
  if (saved.name) sel.value = saved.name;
  opItems = items;
  paramRows(saved.params?.length ? saved.params : isZone(sel.value) ? ZONE_PARAMS : DEFAULT_PARAMS);
  // switching between a zone strategy and a time-based one swaps in parameters that exist in its file
  sel.addEventListener('change', () => {
    const paths = readParams().map(p => p.path).join();
    const known = [DEFAULT_PARAMS, ZONE_PARAMS].map(l => l.map(p => p.path).join());
    if (known.includes(paths)) paramRows(isZone(sel.value) ? ZONE_PARAMS : DEFAULT_PARAMS);
  });
  opModeView();
  $('opMode').addEventListener('change', opModeView);
  $('opAdd').addEventListener('click', () => { const cur = readParams(); cur.push({ path: '', lo: '', hi: '', step: '' }); paramRows(cur); });
  $('opRun').addEventListener('click', optimizeRun);
  try { renderOptimize(await studio.lastOptimize?.()); } catch { /* none yet */ }
}

async function optimizeRun() {
  if (!historyFile) { toast('Сначала выберите файл истории.'); return; }
  const params = readParams();
  if (!params.length) { toast('Добавьте параметр.'); return; }
  const keep = Object.fromEntries(OP_FIELDS.map(id => [id, $(id).value])); keep.name = $('opName').value; keep.params = params;
  try { localStorage.setItem(OP_KEY, JSON.stringify(keep)); } catch { /* ignore */ }
  const v = id => $(id).value;
  const o = { name: keep.name, params, mode: v('opMode'), objective: v('opObjective'), minTrades: v('opMinTrades'), pop: v('opPop'), gens: v('opGens'), mutation: v('opMutation'), train: v('opTrain'), test: v('opTest'),
    history: historyFile, from: v('btFrom'), to: v('btTo'), serverOffset: v('btOffset'), cost: v('btCost'), slip: v('btSlip'), swapLong: v('btSwapLong'), swapShort: v('btSwapShort'), equity: v('btEquity'), maxDd: v('btMaxDd'), dailyLoss: v('btDailyLoss') };
  $('opRun').disabled = $('btRun').disabled = true; $('btCancel').hidden = false; $('btProgress').hidden = false; problem(''); $('opNote').textContent = 'идёт подбор…';
  const bar = $('btProgress').firstElementChild; bar.style.width = '2%';
  const poll = setInterval(async () => { try { const p = await studio.progress(); bar.style.width = `${Math.max(2, p.progress * 100)}%`; } catch { /* next tick */ } }, 1000);
  const started = Date.now();
  try { renderOptimize(await studio.optimize(o)); $('opNote').textContent = `готово за ${Math.round((Date.now() - started) / 1000)} с`; }
  catch (e) { problem(`Подбор: ${clean(e)}`); $('opNote').textContent = ''; }
  finally { clearInterval(poll); $('opRun').disabled = $('btRun').disabled = false; $('btCancel').hidden = true; $('btProgress').hidden = true; }
}

function render() {
  if (kind === 'finrez') renderFinrez();
  else if (kind === 'stats') renderStats();
  else showLastFacts();
}

async function start() {
  document.title = `AEGIS · ${TITLES[kind]}`;
  $('pwTitle').textContent = TITLES[kind];
  document.querySelector(`.pw-body[data-w="${kind}"]`).hidden = false;
  for (const b of document.querySelectorAll('[data-open]')) {
    if (b.dataset.open === kind) b.classList.add('on');
    b.addEventListener('click', () => panels?.open(b.dataset.open));
  }
  // the look follows the main window when it changes there
  window.addEventListener('storage', e => { if (e.key === 'aegis-style' || e.key === 'aegis-theme') { const d = document.documentElement; d.dataset.style = localStorage.getItem('aegis-style') === 'terminal' ? 'terminal' : 'glass'; d.dataset.theme = localStorage.getItem('aegis-theme') === 'glass-light' ? 'glass-light' : 'glass-dark'; render(); } });
  if (!studio) { problem('Окна работают в настольном приложении AEGIS.'); return; }
  try { result = await studio.last(); } catch { result = null; }
  if (kind === 'backtest') {
    const saved = loadSettings();
    await renderBacktest(saved);
    $('btPick').addEventListener('click', async () => { const p = await studio.pickHistory(); if (!p) return; historyFile = p; $('btHistory').textContent = p.split(/[\\/]/).pop(); saveSettings(chosen()); });
    $('btRun').addEventListener('click', run);
    $('btCancel').addEventListener('click', () => studio.cancel());
  } else {
    $('stSleeve')?.addEventListener('change', renderTrades);
    $('stSort')?.addEventListener('change', renderTrades);
  }
  render();
  studio.onDone?.(async () => { try { result = await studio.last(); picked = null; render(); } catch { /* keep old */ } });
  let t = 0; window.addEventListener('resize', () => { clearTimeout(t); t = setTimeout(render, 120); });
}

void start();
