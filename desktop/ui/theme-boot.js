// Applied before the page paints, so the saved look never flashes the default one.
(function () {
  try {
    var d = document.documentElement;
    d.dataset.style = localStorage.getItem('aegis-style') === 'terminal' ? 'terminal' : 'glass';
    d.dataset.theme = localStorage.getItem('aegis-theme') === 'glass-light' ? 'glass-light' : 'glass-dark';
  } catch (e) { /* storage blocked: defaults stay */ }
})();
