// Aegis agents panel, pure part: state -> what the panel shows. Tested in Node.

const yes = (on, text) => [text, on ? 'включено' : 'выключено', on ? 'up' : ''];

export function agentsView(st) {
  const s = st?.settings || {};
  const a = st?.status || {};
  const live = Boolean(st?.running) && Boolean(st?.fresh);
  const stats = [
    ['Агенты', live ? 'работают' : st?.running ? 'запускаются' : 'остановлены', live ? 'up' : st?.running ? '' : 'down'],
    yes(Boolean(s.memoryDir), 'Память сделок'),
    ['Telegram', s.telegramTokenSet ? (s.telegramAllowed ? 'настроен' : 'нет вашего ID') : 'нет токена', s.telegramTokenSet && s.telegramAllowed ? 'up' : ''],
    ['Модель', s.modelName ? s.modelName.split('/').pop() : 'не задана', s.modelName ? 'up' : ''],
    yes(s.repair !== false, 'Ремонт'),
    hindsightStat(s, a.hindsight),
    ['Сбои сейчас', a.faults?.length ? String(a.faults.length) : 'нет', a.faults?.length ? 'down' : 'up']
  ];
  const m = a.memory_stats;
  const memory = m && m.trades
    ? [{ name: 'всего', trades: m.trades, pnl: m.pnl },
      ...Object.entries(m.by_strategy || {}).map(([name, x]) => ({ name, trades: x.trades, pnl: x.pnl }))]
      .map(r => ({ ...r, text: `${r.pnl >= 0 ? '+' : '−'}$${Math.abs(Math.round(r.pnl)).toLocaleString('ru-RU')}`, tone: r.pnl >= 0 ? 'up' : 'down' }))
    : [];
  const problems = [st?.problem, ...(a.faults || []).map(f => `Сбой: ${f.text}`), a.proposal ? 'Есть исправление кода, ждёт /apply в Telegram.' : '']
    .filter(Boolean);
  return { stats, memory, problems, log: (a.log || []).slice(-30).reverse(), running: Boolean(st?.running),
    lab: labRows(a.lab), labBusy: a.lab?.busy ? a.lab.progress || 'идёт' : '', mood: moodText(a.mood),
    review: reviewView(a.review, live) };
}

function hindsightStat(s, h) {
  if (!s.hindsightUrl) return ['Долгая память', 'не подключена', ''];
  if (!h || h.ok == null) return ['Долгая память', 'ждёт первой записи', ''];
  return h.ok ? ['Долгая память', `${h.retained} записей`, 'up'] : ['Долгая память', 'сервер не отвечает', 'down'];
}

const pct = x => `${x >= 0 ? '+' : '−'}${Math.abs(x).toFixed(1)}%`;

// The memory review: conclusions, findings and proposals with their quick backtest.
export function reviewView(r, live = true) {
  if (!r) return { busy: '', at: '', note: 'Анализ памяти работает, когда запущены агенты и указана папка памяти.', findings: [], proposals: [], conclusions: '', canRun: false };
  const at = r.at ? new Date(r.at).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) : '';
  const note = r.error ? `Не удалось: ${r.error}`
    : r.at ? `${at}, ${r.trades} сделок${r.thin?.length ? `. Мало данных: ${r.thin.join(', ')}` : ''}` : 'Анализа ещё не было.';
  const proposals = (r.proposals || []).map(p => {
    const c = p.check || {};
    const bt = c.new && c.base
      ? `бэктест ${pct(c.base.return_pct)} → ${pct(c.new.return_pct)}, просадка ${c.base.max_dd_pct.toFixed(1)}% → ${c.new.max_dd_pct.toFixed(1)}%`
      : c.error ? `бэктест не прошёл: ${c.error}` : 'без бэктеста: нет файла истории';
    const tone = c.new && c.base ? (c.new.return_pct > c.base.return_pct && c.new.max_dd_pct <= c.base.max_dd_pct * 1.25 + 0.5 ? 'up' : 'down') : '';
    return { id: p.id, name: p.strategy, change: p.change, why: p.why || '', source: p.source, bt, tone };
  });
  return { busy: r.busy ? r.progress || 'идёт' : '', at, note, conclusions: r.conclusions || '',
    findings: (r.findings || []).map(f => ({ text: f.text, tone: f.tone })), proposals, canRun: live && !r.busy };
}

const STAGES = { shadow: ['проверка вживую', ''], ready: ['ждёт /promote', 'up'], rejected: ['отклонён', 'down'],
  promoted: ['применён', 'up'], rolled_back: ['откачен', ''] };

export function labRows(lab) {
  if (!lab) return [];
  const n = lab.demo_sessions || 10;
  return Object.entries(lab.candidates || {}).sort(([a], [b]) => a.localeCompare(b)).map(([name, c]) => {
    const [stage, tone] = STAGES[c.stage] || [c.stage, ''];
    const f = c.forward;
    const live = f && ['shadow', 'ready'].includes(c.stage)
      ? ` · ${Number(f.return_pct || 0) >= 0 ? '+' : '−'}${Math.abs(Number(f.return_pct || 0)).toFixed(2)}% за ${f.sessions || 0}/${n}`
      : '';
    return { name, detail: `${c.pick || ''}${live}`, stage, tone, why: c.stage === 'rejected' ? c.why || '' : '' };
  });
}

export function moodText(m) {
  if (!m) return '';
  const out = [];
  if (m.stalker_impact_24h != null) out.push(`оценка новостей ${m.stalker_impact_24h >= 0 ? '+' : ''}${m.stalker_impact_24h.toFixed(2)} (${m.stalker_stories_24h} новостей)`);
  if (m.news_gold_tone_24h != null) out.push(`тон новостей ${m.news_gold_tone_24h >= 0 ? '+' : ''}${m.news_gold_tone_24h}`);
  if (m.retail_long_share != null) out.push(`розница в лонге ${Math.round(m.retail_long_share)}%`);
  if (m.cot_mm_net_percentile_3y != null) out.push(`фонды: ${Math.round(m.cot_mm_net_percentile_3y)}-й процентиль за 3 года`);
  if (m.crowded?.length) out.push(`перекос: ${m.crowded.join(', ')}`);
  return out.length ? `Настроение по золоту: ${out.join(' · ')}` : 'Сканер новостей ещё не собрал данные.';
}

// Fields of the two forms; secrets are sent only when typed (empty = keep the stored one).
export function formToUpdate(values) {
  const out = {};
  for (const [k, v] of Object.entries(values)) {
    if (['telegramToken', 'modelKey', 'speechKey', 'myfxbookPassword', 'hindsightKey'].includes(k)) { if (v) out[k] = v; continue; }
    out[k] = v;
  }
  return out;
}
