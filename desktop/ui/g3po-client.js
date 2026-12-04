// The GOLD-3Po module panel: is G3Po installed and running, and its current liquidity zones.
import { moduleView, zoneRows, price } from './g3po-view.js';

const bridge = window.aegisG3po;
const $ = id => document.getElementById(id);

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function renderZones(state) {
  const box = $('g3poZones');
  const rows = zoneRows(state?.zones, state?.lastPrice);
  box.replaceChildren();
  if (!rows.length) { box.append(el('div', 'research-meta', 'Зоны появятся, когда GOLD-3Po запущен и получает свечи из MT5.')); return; }
  const table = el('table'); const head = el('tr');
  for (const h of ['Зона', 'Роль', 'Сила', 'Тип', 'Состояние']) head.append(el('th', null, h));
  table.append(head);
  for (const r of rows.slice(0, 12)) {
    const tr = el('tr');
    tr.append(el('td', null, r.range), el('td', r.above ? 'g3po-zone-up' : 'g3po-zone-down', r.role), el('td', null, r.strength), el('td', null, r.label), el('td', null, r.state));
    table.append(tr);
  }
  box.append(table);
}

function render(state) {
  const v = moduleView(state);
  $('g3poState').textContent = v.label;
  $('g3poPill').dataset.tone = v.tone;
  $('g3poInstalled').textContent = v.installed;
  $('g3poRunning').textContent = v.running;
  $('g3poLicensed').textContent = v.licensed;
  $('g3poPrice').textContent = price(Number(state?.lastPrice));
  $('g3poNote').textContent = v.note;
  $('g3poOpen').textContent = v.open;
  $('g3poUpdated').textContent = state?.generatedAt ? new Date(state.generatedAt).toLocaleTimeString('ru-RU') : '';
  renderZones(state);
}

async function refresh() {
  if (!bridge) return render(null);
  let state = null;
  try { state = await bridge.zones(); } catch { state = null; }
  render(state);
  // the main chart draws the same zones
  window.dispatchEvent(new CustomEvent('g3po:zones', { detail: state }));
}

if ($('g3poSuite')) {
  $('g3poOpen').addEventListener('click', async () => { if (bridge) { await bridge.open(); setTimeout(refresh, 4000); } });
  $('g3poRefresh').addEventListener('click', refresh);
  refresh();
  setInterval(refresh, 15000);
}
