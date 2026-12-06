// The diagnostics view: one row per module with its light, state, detail, what to do, and a strip
// of the last hour so short outages stay visible after they are over.
import { diagnose, pushHistory, uptime } from './diag-view.js';

const $ = id => document.getElementById(id);
const SAMPLE_MS = 5000, KEEP = 720; // one hour
const src = { feed: null, g3po: null };
let history = {}, last = null;
try { history = JSON.parse(sessionStorage.getItem('aegis-diag') || '{}'); } catch { history = {}; }

window.addEventListener('aegis:feed', e => { src.feed = e.detail || null; });
window.addEventListener('g3po:zones', e => { src.g3po = e.detail || null; });

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function strip(list) {
  const c = el('canvas', 'diag-strip');
  c.width = 240; c.height = 14;
  const g = c.getContext?.('2d');
  if (!g) return c;
  const css = getComputedStyle(document.documentElement);
  const color = { ok: css.getPropertyValue('--cyan') || '#5fe', warn: css.getPropertyValue('--gold') || '#fc6', bad: css.getPropertyValue('--red') || '#f66', off: '#8884' };
  const w = c.width / KEEP;
  list.forEach((t, i) => { g.fillStyle = color[t].trim() || '#888'; g.fillRect(c.width - (list.length - i) * w, 0, Math.max(w, 1), c.height); });
  return c;
}

function render(d) {
  $('diagState').textContent = d.summary.text.toUpperCase();
  $('diagPill').dataset.tone = d.summary.tone;
  const box = $('diagRows');
  box.replaceChildren();
  for (const r of d.rows) {
    const line = el('div', 'diag-row'); line.dataset.tone = r.tone;
    const up = uptime(history[r.id]);
    line.append(el('i', 'diag-dot'), el('b', 'diag-name', r.name), el('span', 'diag-state', r.state),
      el('span', 'diag-detail', [r.detail, r.fix].filter(Boolean).join(' — ')),
      strip(history[r.id] || []), el('span', 'diag-up', up == null ? '' : `${up}%`));
    box.append(line);
  }
  $('diagAt').textContent = `проверено ${new Date().toLocaleTimeString('ru-RU')}`;
}

async function sample() {
  const call = async f => { try { return await f(); } catch { return null; } };
  const [trader, agents, g3po, system] = await Promise.all([
    call(() => window.goldAegis?.state()), call(() => window.goldAgents?.state()),
    src.g3po ? src.g3po : call(() => window.aegisG3po?.status()), call(() => window.goldAegis?.system?.())
  ]);
  last = diagnose({ feed: src.feed, trader, agents, g3po, system });
  history = pushHistory(history, last.rows, KEEP);
  try { sessionStorage.setItem('aegis-diag', JSON.stringify(history)); } catch { /* full */ }
  if (!$('diagSuite').hidden) render(last);
}

if ($('diagSuite')) {
  $('diagCopy').addEventListener('click', () => {
    if (!last) return;
    const text = [`AEGIS диагностика ${new Date().toISOString()}`, last.summary.text,
      ...last.rows.map(r => `${r.name}: ${r.state}${r.detail ? ` (${r.detail})` : ''}${uptime(history[r.id]) != null ? `, за час ${uptime(history[r.id])}%` : ''}`)].join('\n');
    navigator.clipboard?.writeText(text).catch(() => {});
  });
  const say = (r, extra = '') => { const e = $('journalState'); e.textContent = (r?.message || '') + extra; e.dataset.tone = r?.ok === false ? 'bad' : r?.ok ? 'ok' : ''; };
  $('journalVerify').addEventListener('click', async () => { say({ message: 'Проверяю…' }); try { say(await window.goldAegis.journalVerify()); } catch (e) { say({ ok: false, message: String(e?.message || e) }); } });
  $('journalExport').addEventListener('click', async () => { try { const r = await window.goldAegis.journalExport(); if (r) say(r, r.file ? ` · сохранено: ${r.file}` : ''); } catch (e) { say({ ok: false, message: String(e?.message || e) }); } });
  window.addEventListener('aegis:view', e => { if (e.detail === 'diag' && last) render(last); });
  sample();
  setInterval(sample, SAMPLE_MS);
}
