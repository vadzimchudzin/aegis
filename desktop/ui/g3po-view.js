// What the GOLD-3Po module panel shows, from the module status the desktop shell reports.
import { zoneLabelRu, zoneStateRu } from './zone-labels.js';

const yes = value => (value ? 'да' : 'нет');
const price = value => (Number.isFinite(value) ? value.toFixed(2) : '—');

export function moduleView(s) {
  if (!s) return { tone: 'off', label: 'НЕТ СВЯЗИ', installed: '—', running: '—', licensed: '—', note: 'Модуль доступен только в приложении AEGIS.', open: 'Открыть GOLD-3Po' };
  const base = { installed: yes(s.installed), running: yes(s.running), licensed: s.running ? yes(s.licensed) : '—', open: s.installed ? 'Открыть GOLD-3Po' : 'Скачать GOLD-3Po' };
  if (!s.installed && !s.running) return { ...base, tone: 'off', label: 'НЕ УСТАНОВЛЕН', note: 'GOLD-3Po — отдельный продукт (уровень 1). Установите его, и AEGIS подключит зоны и футпринт сам.' };
  if (!s.running) return { ...base, tone: 'warn', label: 'НЕ ЗАПУЩЕН', note: 'GOLD-3Po установлен, но не запущен. Нажмите «Открыть GOLD-3Po».' };
  if (!s.licensed) return { ...base, tone: 'warn', label: 'НЕТ ЛИЦЕНЗИИ', note: 'Активируйте лицензию в окне GOLD-3Po: без неё он не отдаёт зоны.' };
  if (s.error) return { ...base, tone: 'warn', label: 'НЕТ ЗОН', note: `GOLD-3Po работает, но зоны не получены: ${s.error}. Обычно это значит, что MT5 ещё не подключён в GOLD-3Po.` };
  return { ...base, tone: 'ok', label: 'ПОДКЛЮЧЁН', note: `Зоны берутся из GOLD-3Po (${s.api}). AEGIS их только читает.` };
}

// Nearest zones first, resistance above the price and support below it.
export function zoneRows(zones, lastPrice) {
  const last = Number(lastPrice);
  return (Array.isArray(zones) ? zones : [])
    .map(z => {
      const mid = (Number(z.low) + Number(z.high)) / 2;
      const above = Number.isFinite(last) ? mid > last : z.side === 'resistance';
      return { range: `${price(Number(z.low))} – ${price(Number(z.high))}`, role: above ? 'сопротивление' : 'поддержка', above,
        strength: Number.isFinite(Number(z.strength)) ? `${Math.round(Number(z.strength))}%` : '—',
        label: zoneLabelRu(z.label || ''), state: zoneStateRu(z.state || ''), dist: Number.isFinite(last) ? Math.abs(mid - last) : Infinity };
    })
    .sort((a, b) => a.dist - b.dist);
}

export { price };
