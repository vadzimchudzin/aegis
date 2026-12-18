// One view at a time: the rail switches between trading, strategies, agents and the G3Po module.
const TITLES = { aegis: 'Торговля', studio: 'Стратегии', agents: 'Агенты', g3po: 'GOLD-3Po', diag: 'Диагностика' };
const nav = document.getElementById('railNav');

export function show(view) {
  if (!TITLES[view]) view = 'aegis';
  for (const v of document.querySelectorAll('.view')) v.hidden = v.dataset.view !== view;
  nav?.querySelectorAll('.rail-item[data-go]').forEach(x => x.classList.toggle('on', x.dataset.go === view));
  const title = document.getElementById('viewTitle');
  if (title) title.textContent = TITLES[view];
  try { localStorage.setItem('aegis-view', view); } catch { /* ignore */ }
  window.dispatchEvent(new CustomEvent('aegis:view', { detail: view }));
}

nav?.addEventListener('click', e => {
  const b = e.target.closest('.rail-item[data-go]');
  if (b) show(b.dataset.go);
});
document.querySelector('.brand-mark')?.addEventListener('click', e => { e.preventDefault(); show('aegis'); });
let first = 'aegis';
try { first = localStorage.getItem('aegis-view') || 'aegis'; } catch { /* ignore */ }
show(first);

// Backtest, P&L and statistics open as their own windows that stick to this one.
document.addEventListener('click', e => {
  const b = e.target.closest('[data-window]');
  if (!b) return;
  if (window.aegisPanels) window.aegisPanels.open(b.dataset.window).catch(() => {});
});
