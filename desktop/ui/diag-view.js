// Diagnostics, pure part: every module's state -> one row each with a light, a short state, the
// detail and what to do. The history strip records the light every sample so a buyer or the owner
// sees at a glance how the last hour went. Tested in Node.

const ageMin = (iso, now) => (iso ? Math.max(0, (now - Date.parse(iso)) / 60000) : Infinity);
const row = (id, name, tone, state, detail = '', fix = '') => ({ id, name, tone, state, detail, fix });

export function mt5Row(feed) {
  if (!feed) return row('mt5', 'MetaTrader 5', 'off', 'нет данных', 'График ещё не опросил терминал.');
  if (feed.problem && !feed.account) return row('mt5', 'MetaTrader 5', 'bad', 'нет связи', feed.problem, 'Откройте MT5 и войдите в счёт. AEGIS подключится сам.');
  if (!feed.account) return row('mt5', 'MetaTrader 5', 'warn', 'подключение', 'Жду данные от терминала.');
  const a = feed.account;
  const spread = feed.tick ? ` · спред ${(feed.tick.ask - feed.tick.bid).toFixed(2)}` : '';
  return row('mt5', 'MetaTrader 5', 'ok', a.demo === false ? 'реальный счёт' : 'демо-счёт', `#${a.login ?? '—'} ${a.server ?? ''}${spread}`);
}

export function traderRow(t, now = Date.now()) {
  if (!t) return row('trader', 'Автотрейдер', 'off', 'нет данных');
  if (!t.wanted && !t.running) return row('trader', 'Автотрейдер', 'off', 'выключен', '', 'Нажмите «Запустить» на вкладке «Торговля».');
  const s = t.status || {};
  if (t.problem && !t.fresh) return row('trader', 'Автотрейдер', 'bad', 'сбой', t.problem, 'Приложение перезапускает его само. Если не помогает, смотрите журнал.');
  if (!t.fresh) return row('trader', 'Автотрейдер', 'warn', 'запускается', `статус ${Number.isFinite(ageMin(s.written, now)) ? Math.round(ageMin(s.written, now)) + ' мин назад' : 'ещё не записан'}`);
  if (s.halted === 'dd') return row('trader', 'Автотрейдер', 'bad', 'стоп по просадке', '', 'Снимите стоп кнопкой или /reset в Telegram, когда решите продолжать.');
  if (s.halted) return row('trader', 'Автотрейдер', 'warn', `стоп: ${{ day: 'день', week: 'неделя', month: 'месяц' }[s.halted] || s.halted}`, 'Возобновится сам в начале следующего периода.');
  const parts = [`${(s.positions || []).length} поз.`, `${(s.orders || []).length} орд.`];
  if (s.news) parts.push(`новости: ${s.news}`);
  if (s.quiet) parts.push('тихие часы');
  if (t.paused) return row('trader', 'Автотрейдер', 'warn', 'пауза входов', parts.join(' · '));
  return row('trader', 'Автотрейдер', t.problem ? 'warn' : 'ok', 'торгует', t.problem || parts.join(' · '));
}

export function agentsRow(a) {
  if (!a) return row('agents', 'Агенты', 'off', 'нет данных');
  if (!a.running) return row('agents', 'Агенты', 'off', 'остановлены', '', 'Запустите на вкладке «Агенты»: Telegram, память и ремонтник.');
  if (!a.fresh) return row('agents', 'Агенты', 'warn', 'запускаются');
  const faults = a.status?.faults?.length || 0;
  return row('agents', 'Агенты', faults ? 'warn' : 'ok', faults ? `сбоев: ${faults}` : 'работают', a.problem || '');
}

export function telegramRow(a) {
  const s = a?.settings || {};
  if (!s.telegramTokenSet) return row('telegram', 'Telegram', 'off', 'не настроен', '', 'Настройки → Telegram: токен бота и ваш ID.');
  if (!s.telegramAllowed) return row('telegram', 'Telegram', 'warn', 'нет вашего ID', '', 'Без ID бот никому не отвечает.');
  if (!a.running) return row('telegram', 'Telegram', 'warn', 'ждёт агентов', 'Бот работает вместе с агентами.');
  return row('telegram', 'Telegram', a.status?.telegram ? 'ok' : 'warn', a.status?.telegram ? 'на связи' : 'подключение');
}

export function hindsightRow(a) {
  const s = a?.settings || {}, h = a?.status?.hindsight;
  if (!s.hindsightUrl) return row('hindsight', 'Долгая память', 'off', 'не подключена', 'Необязательно. Сделки всё равно пишутся в память агентов.');
  if (!h || h.ok == null) return row('hindsight', 'Долгая память', 'warn', 'ждёт записи');
  return h.ok ? row('hindsight', 'Долгая память', 'ok', `${h.retained} записей`) : row('hindsight', 'Долгая память', 'bad', 'не отвечает', s.hindsightUrl, 'Проверьте сервер Hindsight.');
}

export function g3poRow(g) {
  if (!g) return row('g3po', 'GOLD-3Po', 'off', 'нет данных');
  if (!g.installed && !g.running) return row('g3po', 'GOLD-3Po', 'off', 'не установлен', 'Модуль зон и футпринта, отдельный продукт.');
  if (!g.running) return row('g3po', 'GOLD-3Po', 'warn', 'не запущен', '', 'Откройте GOLD-3Po.');
  if (!g.licensed) return row('g3po', 'GOLD-3Po', 'warn', 'нет лицензии', '', 'Активируйте лицензию в окне GOLD-3Po.');
  if (g.error) return row('g3po', 'GOLD-3Po', 'warn', 'нет зон', g.error);
  return row('g3po', 'GOLD-3Po', 'ok', 'подключён', g.api || '');
}

export function systemRow(sys) {
  if (!sys) return row('system', 'Система', 'off', 'нет данных');
  const parts = [sys.autostart ? 'автозапуск с Windows' : 'без автозапуска', sys.notify ? 'уведомления' : 'без уведомлений'];
  return row('system', 'Система', sys.autostart ? 'ok' : 'warn', sys.autostart ? 'готова к VPS' : 'нет автозапуска', parts.join(' · '),
    sys.autostart ? '' : 'Для VPS включите «Запускать вместе с Windows» в Настройки → Система.');
}

export function diagnose({ feed, trader, agents, g3po, system } = {}, now = Date.now()) {
  const rows = [mt5Row(feed), traderRow(trader, now), agentsRow(agents), telegramRow(agents), g3poRow(g3po), hindsightRow(agents), systemRow(system)];
  const bad = rows.filter(r => r.tone === 'bad').length, warn = rows.filter(r => r.tone === 'warn').length;
  const summary = bad ? { tone: 'bad', text: `Проблем: ${bad}` } : warn ? { tone: 'warn', text: `Требует внимания: ${warn}` } : { tone: 'ok', text: 'Всё работает' };
  return { rows, summary };
}

// The last `size` lights per module, oldest first.
export function pushHistory(history, rows, size = 120) {
  const out = { ...history };
  for (const r of rows) out[r.id] = [...(out[r.id] || []), r.tone].slice(-size);
  return out;
}

export function uptime(list = []) {
  const on = list.filter(t => t !== 'off');
  return on.length ? Math.round(100 * on.filter(t => t === 'ok').length / on.length) : null;
}
