// The renderer's only door to the backend: named calls, plain-JSON arguments.
const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('goldAegis', Object.freeze({
  state: () => ipcRenderer.invoke('aegis:state'),
  start: options => ipcRenderer.invoke('aegis:start', options && typeof options === 'object' ? { ...options } : {}),
  stop: () => ipcRenderer.invoke('aegis:stop'),
  pause: paused => ipcRenderer.invoke('aegis:pause', { paused: paused === true }),
  flatten: () => ipcRenderer.invoke('aegis:flatten'),
  resetHalt: () => ipcRenderer.invoke('aegis:reset-halt'),
  account: () => ipcRenderer.invoke('aegis:account'),
  saveAccount: values => ipcRenderer.invoke('aegis:account-save', JSON.parse(JSON.stringify(values || {}))),
  pickTerminal: () => ipcRenderer.invoke('aegis:account-pick-terminal'),
  system: () => ipcRenderer.invoke('aegis:system'),
  journalVerify: () => ipcRenderer.invoke('aegis:journal-verify'),
  journalExport: () => ipcRenderer.invoke('aegis:journal-export'),
  saveSystem: values => ipcRenderer.invoke('aegis:system-save', { autostart: values?.autostart === true, notify: values?.notify === true }),
  chart: (tf, count, footprint) => ipcRenderer.invoke('aegis:chart', { tf: String(tf || ''), count: Number.isInteger(count) ? count : undefined, footprint: footprint === undefined ? undefined : Boolean(footprint) })
}));

contextBridge.exposeInMainWorld('goldStudio', Object.freeze({
  list: () => ipcRenderer.invoke('aegis:studio-list'),
  save: (strategy, previous) => ipcRenderer.invoke('aegis:studio-save', { strategy: JSON.parse(JSON.stringify(strategy)), previous: previous || null }),
  remove: name => ipcRenderer.invoke('aegis:studio-remove', { name: String(name) }),
  backtest: options => ipcRenderer.invoke('aegis:studio-backtest', JSON.parse(JSON.stringify(options || {}))),
  optimize: options => ipcRenderer.invoke('aegis:studio-optimize', JSON.parse(JSON.stringify(options || {}))),
  lastOptimize: () => ipcRenderer.invoke('aegis:studio-optimize-last'),
  progress: () => ipcRenderer.invoke('aegis:studio-progress'),
  last: () => ipcRenderer.invoke('aegis:studio-last'),
  cancel: () => ipcRenderer.invoke('aegis:studio-cancel'),
  pickHistory: () => ipcRenderer.invoke('aegis:studio-pick-history'),
  // a finished backtest, from whichever window ran it: P&L and statistics redraw
  onDone: callback => { const f = (_e, v) => callback(v); ipcRenderer.on('aegis:backtest-done', f); return () => ipcRenderer.removeListener('aegis:backtest-done', f); }
}));

contextBridge.exposeInMainWorld('aegisPanels', Object.freeze({
  open: kind => ipcRenderer.invoke('aegis:panel-open', { kind: String(kind) })
}));

contextBridge.exposeInMainWorld('goldAgents', Object.freeze({
  state: () => ipcRenderer.invoke('aegis:agents-state'),
  update: settings => ipcRenderer.invoke('aegis:agents-update', JSON.parse(JSON.stringify(settings || {}))),
  start: () => ipcRenderer.invoke('aegis:agents-start'),
  stop: () => ipcRenderer.invoke('aegis:agents-stop'),
  pickFolder: () => ipcRenderer.invoke('aegis:agents-pick-folder'),
  pickHistory: () => ipcRenderer.invoke('aegis:agents-pick-history'),
  research: names => ipcRenderer.invoke('aegis:agents-research', { names: Array.isArray(names) ? names.map(String) : [] }),
  swarmNow: () => ipcRenderer.invoke('aegis:agents-swarm-now'),
  reviewNow: () => ipcRenderer.invoke('aegis:agents-review-now'),
  checkProposal: id => ipcRenderer.invoke('aegis:agents-check-proposal', { id: String(id) }),
  swarmToggle: on => ipcRenderer.invoke('aegis:agents-swarm-toggle', { on: on === true }),
  checkFeeds: text => ipcRenderer.invoke('aegis:agents-check-feeds', { text: String(text ?? '') })
}));

contextBridge.exposeInMainWorld('aegisG3po', Object.freeze({
  status: () => ipcRenderer.invoke('g3po:status'),
  zones: () => ipcRenderer.invoke('g3po:zones'),
  open: () => ipcRenderer.invoke('g3po:open')
}));
