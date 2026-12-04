import test from 'node:test';
import assert from 'node:assert/strict';
import { agentsView, formToUpdate } from './agents-view.js';

test('panel state', () => {
  const v = agentsView({ running: true, fresh: true, problem: '', settings: { memoryDir: 'D:/m', telegramTokenSet: true, telegramAllowed: '' , modelName: 'x/y', repair: true },
    status: { faults: [{ kind: 'stale', text: 'нет статуса' }], proposal: 'p', log: ['a', 'b'], memory_stats: { trades: 2, pnl: -5, by_strategy: { asia: { trades: 2, pnl: -5 } } } } });
  assert.equal(v.stats[0][1], 'работают');
  assert.equal(v.stats[2][1], 'нет вашего ID');
  assert.equal(v.stats[3][1], 'y');
  assert.deepEqual(v.memory.map(r => r.text), ['−$5', '−$5']);
  assert.equal(v.problems.length, 2);
  assert.deepEqual(v.log, ['b', 'a']);
});

test('empty secrets are not sent, so a stored key stays', () => {
  assert.deepEqual(formToUpdate({ telegramToken: '', modelKey: 'k', modelName: 'm' }), { modelKey: 'k', modelName: 'm' });
});

test('lab candidates and mood', () => {
  const v = agentsView({ status: { lab: { busy: false, demo_sessions: 10, candidates: {
    ny_orb15: { stage: 'shadow', pick: 'target.r 2.0→2.5', forward: { return_pct: -0.4, sessions: 3 } },
    asia: { stage: 'rejected', pick: 'база', why: 'не прошёл walk-forward' } } },
    mood: { stalker_impact_24h: 0.5, stalker_stories_24h: 12, retail_long_share: 71.4, crowded: ['retail_crowded_long'] } } });
  assert.deepEqual(v.lab.map(r => [r.name, r.stage]), [['asia', 'отклонён'], ['ny_orb15', 'проверка вживую']]);
  assert.equal(v.lab[1].detail, 'target.r 2.0→2.5 · −0.40% за 3/10');
  assert.match(v.mood, /\+0\.50 \(12 новостей\).*71%.*retail_crowded_long/);
  assert.equal(agentsView({}).mood, '');
});

test('long-term memory line', () => {
  const row = st => agentsView(st).stats.find(r => r[0] === 'Долгая память');
  assert.equal(row({ settings: {} })[1], 'не подключена');
  assert.equal(row({ settings: { hindsightUrl: 'http://h' }, status: { hindsight: { ok: true, retained: 12 } } })[1], '12 записей');
  assert.equal(row({ settings: { hindsightUrl: 'http://h' }, status: { hindsight: { ok: false } } })[2], 'down');
});

test('memory review block', async () => {
  const { reviewView } = await import('./agents-view.js');
  assert.equal(reviewView(null).canRun, false);
  const r = reviewView({ busy: false, at: '2026-12-04T08:00:00+00:00', trades: 40, thin: ['asia'], conclusions: 'Пятница теряет.',
    findings: [{ strategy: 'ny_orb15', tone: 'down', text: 'ny_orb15: пятница теряет' }],
    proposals: [{ id: 'a', strategy: 'ny_orb15', source: 'память', change: 'дни: убрать пятница', check: { base: { return_pct: 10, max_dd_pct: 5 }, new: { return_pct: 14, max_dd_pct: 4.5 } } },
      { id: 'b', strategy: 'asia', source: 'модель', change: 'правка модели' }] });
  assert.match(r.note, /40 сделок\. Мало данных: asia/);
  assert.equal(r.proposals[0].tone, 'up');
  assert.equal(r.proposals[0].bt, 'бэктест +10.0% → +14.0%, просадка 5.0% → 4.5%');
  assert.equal(r.proposals[1].bt, 'без бэктеста: нет файла истории');
  assert.equal(reviewView({ busy: true, progress: 'выводы' }).busy, 'выводы');
});
