// Settings in one window, grouped: account, risk, strategies, agents and models, Telegram,
// news scanner, look. Any element with data-settings="<group>" opens it on that group.
import { accountView } from './account-view.js';

const bridge = window.goldAegis;
const $ = id => document.getElementById(id);
const dialog = $('settingsDialog');
const form = $('accountForm');
let lastFeedAccount = null, loaded = false;

function toast(text) {
  const t = $('toast'); if (!t) return;
  t.textContent = text; t.classList.add('visible');
  clearTimeout(toast.timer); toast.timer = setTimeout(() => t.classList.remove('visible'), 3200);
}

const clean = error => String(error?.message || error).replace(/^Error invoking remote method '[^']+': (Error: )?/, '');

export function openSettings(pane = 'account') {
  for (const b of dialog.querySelectorAll('.settings-nav button')) b.classList.toggle('on', b.dataset.pane === pane);
  for (const p of dialog.querySelectorAll('.settings-pane')) p.hidden = p.dataset.pane !== pane;
  if (!dialog.open) dialog.showModal();
  if (pane === 'account') void loadAccount();
  if (pane === 'system') void loadSystem();
}

async function loadSystem() {
  const f = document.getElementById('systemForm');
  if (!bridge?.system || !f) return;
  try { const s = await bridge.system(); f.elements.autostart.checked = s.autostart; f.elements.notify.checked = s.notify; } catch (error) { toast(clean(error)); }
}

async function loadAccount() {
  if (!bridge?.account || loaded) return;
  try {
    const a = await bridge.account();
    for (const key of ['terminal', 'symbol', 'serverOffset', 'quiet', 'fridayClose']) form.elements[key].value = a[key] ?? '';
    loaded = true;
  } catch (error) { toast(clean(error)); }
}

function renderAccount(account, problem) {
  const v = accountView(account, problem);
  const chip = $('accountChip');
  chip.dataset.tone = v.tone;
  $('accountChipText').textContent = v.chip;
  const card = $('accountCard');
  card.replaceChildren();
  if (v.rows.length) {
    const stats = document.createElement('div'); stats.className = 'detail-stats';
    for (const [k, val] of v.rows) { const d = document.createElement('div'); const s = document.createElement('span'); s.textContent = k; const b = document.createElement('b'); b.textContent = val; d.append(s, b); stats.append(d); }
    card.append(stats);
  }
  for (const w of v.warnings) { const p = document.createElement('div'); p.className = 'aegis-problem'; p.textContent = w; card.append(p); }
  if (!v.rows.length && !v.warnings.length) { const p = document.createElement('div'); p.className = 'research-meta'; p.textContent = v.note; card.append(p); }
}

function applyLook(style, theme) {
  const d = document.documentElement;
  if (style) d.dataset.style = style === 'terminal' ? 'terminal' : 'glass';
  if (theme) d.dataset.theme = theme === 'glass-light' ? 'glass-light' : 'glass-dark';
  try { localStorage.setItem('aegis-style', d.dataset.style); localStorage.setItem('aegis-theme', d.dataset.theme); } catch { /* ignore */ }
  for (const b of $('styleSwitch').querySelectorAll('button')) b.classList.toggle('selected', b.dataset.style === d.dataset.style);
  for (const b of $('themeSwitch').querySelectorAll('button')) b.classList.toggle('selected', b.dataset.theme === d.dataset.theme);
}

if (dialog) {
  document.addEventListener('click', e => {
    const opener = e.target.closest('[data-settings]');
    if (opener) { e.preventDefault(); openSettings(opener.dataset.settings); }
  });
  $('settingsNav').addEventListener('click', e => { const b = e.target.closest('button[data-pane]'); if (b) openSettings(b.dataset.pane); });
  $('settingsClose').addEventListener('click', () => dialog.close());
  dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close(); });
  $('styleSwitch').addEventListener('click', e => { const b = e.target.closest('button'); if (b) applyLook(b.dataset.style); });
  $('themeSwitch').addEventListener('click', e => { const b = e.target.closest('button'); if (b) applyLook(null, b.dataset.theme); });
  applyLook(document.documentElement.dataset.style, document.documentElement.dataset.theme);
  window.addEventListener('aegis:feed', e => { lastFeedAccount = e.detail?.account || null; renderAccount(lastFeedAccount, e.detail?.problem); });
  renderAccount(null, bridge ? '' : 'Нет связи с приложением.');

  if (!bridge?.saveAccount) {
    for (const x of form.elements) x.disabled = true;
  } else {
    $('accountPick').addEventListener('click', async () => {
      try { const file = await bridge.pickTerminal(); if (file) form.elements.terminal.value = file; } catch (error) { toast(clean(error)); }
    });
    // The one Save button stores everything: the account here, the agents' settings in agents-client.
    $('agentsSave').addEventListener('click', async () => {
      const values = {};
      for (const x of form.elements) if (x.name) values[x.name] = x.value;
      try {
        await bridge.saveAccount(values);
        const sf = document.getElementById('systemForm');
        if (sf && bridge.saveSystem) await bridge.saveSystem({ autostart: sf.elements.autostart.checked, notify: sf.elements.notify.checked });
        loaded = false; await loadAccount();
        toast('Настройки сохранены');
      } catch (error) { toast(clean(error)); }
    });
  }
}
