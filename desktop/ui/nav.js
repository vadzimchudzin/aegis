// The rail scrolls to each section and marks the one in view.
const targets = { aegis: '#aegisSuite', studio: '#studioSuite', agents: '#agentsSuite', g3po: '#g3poSuite' };
const nav = document.getElementById('railNav');
nav?.addEventListener('click', e => {
  const b = e.target.closest('.rail-item'); if (!b) return;
  nav.querySelectorAll('.rail-item').forEach(x => x.classList.toggle('on', x === b));
  document.querySelector(targets[b.dataset.go])?.scrollIntoView({ behavior: 'smooth', block: 'start' });
});
document.querySelector('.brand-mark')?.addEventListener('click', e => { e.preventDefault(); window.scrollTo({ top: 0, behavior: 'smooth' }); });
