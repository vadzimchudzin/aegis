// Windows-level care for a trader that runs unattended on a VPS: start with Windows (minimised,
// the trader resumes by itself) and tell the person about entries, exits and problems with a
// desktop notification. Both are switches in Settings, saved in aegis-system.json.
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';

const DEFAULTS = { autostart: false, notify: true };

// What changed between two trader states that a person should hear about.
export function events(before, after) {
  const out = [];
  if (!after) return out;
  const posOf = s => new Map((s?.status?.positions || []).map(p => [String(p.id), p]));
  const a = posOf(before), b = posOf(after);
  for (const [id, p] of b) if (before && !a.has(id)) out.push({ title: `Вход: ${p.sleeve}`, body: `${p.side === 1 ? 'Покупка' : 'Продажа'} ${p.lots} по ${Number(p.entry).toFixed(2)}, стоп ${Number(p.sl).toFixed(2)}` });
  const seen = new Set((before?.status?.trades || []).map(t => `${t.sleeve}|${t.closed}`));
  for (const t of after?.status?.trades || []) {
    if (!before || seen.has(`${t.sleeve}|${t.closed}`)) continue;
    const pnl = Number(t.pnl || 0);
    out.push({ title: `Выход: ${t.sleeve}`, body: `${t.why || 'закрыта'}, ${pnl >= 0 ? '+' : ''}${pnl.toFixed(2)} $` });
  }
  const p0 = before?.problem || '', p1 = after.problem || '';
  if (p1 && p1 !== p0) out.push({ title: 'AEGIS: проблема', body: p1, urgent: true });
  if (!p1 && p0) out.push({ title: 'AEGIS: снова работает', body: 'Проблема ушла.' });
  if (before && before.running && !after.running && after.wanted) out.push({ title: 'AEGIS: автотрейдер остановился', body: 'Перезапускаю.', urgent: true });
  if (after.status?.quiet && !before?.status?.quiet) out.push({ title: 'Тихие часы', body: 'Позиции закрыты, входов нет до конца окна.' });
  if (before?.status?.quiet && !after.status?.quiet) out.push({ title: 'Тихие часы закончились', body: 'Торговля возобновлена.' });
  return out;
}

export function createAegisSystem({ app, dataDir, notify, log = () => {} }) {
  const file = path.join(dataDir, 'aegis-system.json');
  let prefs = { ...DEFAULTS };
  try { if (existsSync(file)) prefs = { ...DEFAULTS, ...JSON.parse(readFileSync(file, 'utf8')) }; } catch { /* defaults */ }
  let last = null;

  function applyAutostart() {
    try { app?.setLoginItemSettings?.({ openAtLogin: prefs.autostart, args: ['--hidden'] }); } catch (error) { log(`autostart: ${error?.message || error}`); }
  }
  applyAutostart();

  return {
    get: () => ({ ...prefs, autostartActive: Boolean(app?.getLoginItemSettings?.()?.openAtLogin) }),
    save(values = {}) {
      for (const key of Object.keys(DEFAULTS)) if (typeof values[key] === 'boolean') prefs[key] = values[key];
      writeFileSync(file, JSON.stringify(prefs, null, 2));
      applyAutostart();
      return this.get();
    },
    // Called with every trader state the app reads; sends what changed.
    watch(state) {
      const list = events(last, state);
      last = state;
      if (prefs.notify) for (const e of list) { try { notify(e); } catch (error) { log(`notify: ${error?.message || error}`); } }
      return list;
    }
  };
}
