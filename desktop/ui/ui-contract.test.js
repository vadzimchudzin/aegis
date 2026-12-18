import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const html = await readFile(new URL('./index.html', import.meta.url), 'utf8');

test('every section has its rail button and every script tag points to a file', async () => {
  for (const [go, id] of [['aegis', 'aegisSuite'], ['studio', 'studioSuite'], ['agents', 'agentsSuite'], ['g3po', 'g3poSuite']]) {
    assert.ok(html.includes(`data-go="${go}"`), `no rail button for ${go}`);
    assert.ok(html.includes(`id="${id}"`), `no section ${id}`);
  }
  const { existsSync } = await import('node:fs');
  for (const [, src] of html.matchAll(/<script type="module" src="\.\/([^"]+)"/g)) assert.ok(existsSync(new URL('./' + src, import.meta.url)), src);
});

test('every id the clients look up exists in the page', async () => {
  for (const file of ['aegis-client.js', 'studio-client.js', 'agents-client.js', 'g3po-client.js', 'chart-client.js', 'settings-client.js']) {
    const src = await readFile(new URL('./' + file, import.meta.url), 'utf8');
    for (const [, id] of src.matchAll(/\$\('([A-Za-z0-9]+)'\)/g)) assert.ok(html.includes(`id="${id}"`), `${file}: missing #${id}`);
  }
});

test('the swarm panel has its controls, picture and settings, all wired', async () => {
  const client = await readFile(new URL('./agents-client.js', import.meta.url), 'utf8');
  for (const id of ['swarmModule', 'swarmCanvas', 'swarmPill', 'swarmNeedle', 'swarmSpark', 'swarmRated', 'swarmSources', 'swarmSettings', 'agentsStalk', 'agentsSave'])
    assert.ok(html.includes(`id="${id}"`), `Missing swarm target ${id}`);
  for (const id of ['swarmNow', 'swarmToggle', 'swarmCheck']) assert.ok(client.includes(`$('${id}').addEventListener`), `Swarm button has no handler: ${id}`);
  assert.doesNotMatch(html, /kitco\.com\/rss\/news\.xml/, 'the example feed must be one that answers');
});


test('every agents setting a person sets has a field in the agents panel', async () => {
  const html = await readFile(new URL('./index.html', import.meta.url), 'utf8');
  const { AGENT_DEFAULTS } = await import('../electron/aegis-agents.js');
  const panel = html.slice(html.indexOf('id="settingsDialog"'), html.indexOf('</dialog>'));
  const names = new Set([...panel.matchAll(/name="([a-zA-Z]+)"/g)].map(m => m[1]));
  const picked = ['wanted', 'memoryDir', 'researchBars']; // set by buttons and file pickers, not fields
  const settings = [...Object.keys(AGENT_DEFAULTS), 'telegramToken', 'modelKey', 'speechKey', 'myfxbookPassword'];
  assert.deepEqual(settings.filter(k => !picked.includes(k) && !names.has(k)), []);
});

test('the page carries no slogans, numbered kickers or game words', () => {
  assert.doesNotMatch(html, /Рой|рой спит|сталкер|Сталкер|panel-kicker">0\d|НАДЁЖНАЯ|ВЗРОСЛАЯ/);
  assert.doesNotMatch(html, /<h1/);
});

test('settings open on every group and the chart has its controls', () => {
  for (const pane of ['account', 'risk', 'schedule', 'strategies', 'agents', 'telegram', 'scanner', 'system', 'view']) {
    assert.ok(html.includes(`data-pane="${pane}"`), `no settings group ${pane}`);
  }
  for (const id of ['mainChart', 'tfSwitch', 'chartToggles', 'decisionList', 'accountForm', 'accountChip', 'styleSwitch', 'themeSwitch'])
    assert.ok(html.includes(`id="${id}"`), `missing #${id}`);
  assert.ok(html.includes('data-settings="account"'), 'nothing opens the account settings');
});

test('the side windows: page, ids, and an open button for each in the main window', async () => {
  const page = await readFile(new URL('./panel.html', import.meta.url), 'utf8');
  const src = await readFile(new URL('./panel-client.js', import.meta.url), 'utf8');
  for (const [, id] of src.matchAll(/\$\('([A-Za-z0-9]+)'\)/g)) assert.ok(page.includes(`id="${id}"`), `panel-client.js: missing #${id}`);
  for (const w of ['backtest', 'finrez', 'stats']) {
    assert.ok(html.includes(`data-window="${w}"`), `no button opens ${w}`);
    assert.ok(page.includes(`data-w="${w}"`), `no body for ${w}`);
  }
  const { PANELS } = await import('../electron/aegis-panels.js');
  assert.deepEqual(Object.keys(PANELS).sort(), ['backtest', 'finrez', 'stats']);
});
