// What the account chip and the account card say, from the account the chart feed reads in MT5.
const money = (v, cur = 'USD') => (Number.isFinite(v) ? `${v.toLocaleString('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${cur === 'USD' ? '$' : cur}` : '—');

export function accountView(account, problem = '') {
  if (!account) {
    return { tone: problem ? 'warn' : 'off', chip: 'Счёт не подключён', rows: [], warnings: problem ? [problem] : [],
      note: 'Откройте MetaTrader 5 и войдите в счёт в терминале. AEGIS подключится сам, без пароля.' };
  }
  const kind = account.demo ? 'демо' : 'реальный';
  const warnings = [];
  if (!account.hedging) warnings.push('Счёт неттинговый. Автотрейдеру нужен хеджинговый счёт: стратегии держат позиции одновременно.');
  if (problem) warnings.push(problem);
  return {
    tone: warnings.length ? 'warn' : account.demo ? 'ok' : 'real',
    chip: `#${account.login} · ${kind} · ${money(account.equity, account.currency)}`,
    rows: [
      ['Счёт', `#${account.login}`], ['Сервер', account.server || '—'], ['Тип', account.demo ? 'демо' : 'реальный'],
      ['Баланс', money(account.balance, account.currency)], ['Средства', money(account.equity, account.currency)],
      ['Свободная маржа', money(account.margin_free, account.currency)], ['Плечо', account.leverage ? `1:${account.leverage}` : '—'],
      ['Учёт позиций', account.hedging ? 'хеджинг' : 'неттинг']
    ],
    warnings,
    note: ''
  };
}
