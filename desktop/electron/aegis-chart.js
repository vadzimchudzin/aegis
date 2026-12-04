import { spawn as nodeSpawn } from 'node:child_process';
import { readFileSync, writeFileSync, renameSync, mkdirSync, openSync, closeSync } from 'node:fs';
import path from 'node:path';

// The chart feed: a small Python process that reads candles, the quote and the account card from
// the MT5 terminal every two seconds and writes them to aegis-chart.json. It never trades. It runs
// while the app is open, whether the autotrader is on or off, so the chart always works.
export const TIMEFRAMES = ['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'];

function readJson(file) {
  try { return JSON.parse(readFileSync(file, 'utf8')); } catch { return null; }
}

export function createAegisChart({ command, args = [], cwd, dataDir, account, log = () => {}, spawn = nodeSpawn,
  now = () => Date.now(), staleMs = 20_000, restartMs = [2_000, 5_000, 15_000, 60_000],
  setTimer = setTimeout, clearTimer = clearTimeout }) {
  mkdirSync(dataDir, { recursive: true });
  const files = {
    out: path.join(dataDir, 'aegis-chart.json'),
    request: path.join(dataDir, 'aegis-chart-req.json'),
    log: path.join(dataDir, 'logs', 'aegis-feed.log')
  };
  let child = null, timer = null, restarts = 0, stopped = false, problem = '';
  let want = { tf: 'M5', count: 600, ...(readJson(files.request) || {}) };

  function writeRequest() {
    const tmp = `${files.request}.tmp`;
    writeFileSync(tmp, JSON.stringify(want));
    renameSync(tmp, files.request);
  }

  function argv() {
    return [...args, 'feed', '--out', files.out, '--request', files.request, ...account.args()];
  }

  function launch() {
    clearTimer(timer); timer = null;
    if (child || stopped) return;
    writeRequest();
    mkdirSync(path.dirname(files.log), { recursive: true });
    const out = openSync(files.log, 'a');
    try {
      child = spawn(command, argv(), { cwd, windowsHide: true, stdio: ['ignore', out, out], env: { ...process.env, ...account.env() } });
    } catch (error) {
      problem = `График не запустился: ${error?.message || command}`;
      log(problem);
      schedule();
      return;
    } finally {
      try { closeSync(out); } catch { /* closed */ }
    }
    log(`feed started: ${argv().join(' ')}`);
    const mine = child;
    mine.once('error', error => { problem = `График не запустился: ${error?.message || command}`; log(problem); });
    mine.once('exit', code => {
      if (child === mine) child = null;
      log(`feed exited with ${code}`);
      schedule();
    });
  }

  function schedule() {
    if (stopped || timer) return;
    const wait = restartMs[Math.min(restarts, restartMs.length - 1)];
    restarts += 1;
    timer = setTimer(() => { timer = null; launch(); }, wait);
  }

  function restart() {
    clearTimer(timer); timer = null; restarts = 0;
    const old = child;
    child = null;
    if (old) { try { old.kill(); } catch { /* gone */ } }
    launch();
  }

  account.onChange?.(restart);

  return {
    files,
    start() { stopped = false; launch(); },
    stop() { stopped = true; clearTimer(timer); timer = null; if (child) { try { child.kill(); } catch { /* gone */ } child = null; } },
    restart,
    // The window asks for a timeframe; the feed picks the change up on its next round.
    read(options = {}) {
      const tf = TIMEFRAMES.includes(options.tf) ? options.tf : want.tf;
      const count = Number.isInteger(options.count) ? Math.min(3000, Math.max(50, options.count)) : want.count;
      const footprint = options.footprint === undefined ? Boolean(want.footprint) : Boolean(options.footprint);
      if (tf !== want.tf || count !== want.count || footprint !== Boolean(want.footprint)) { want = { tf, count, footprint }; writeRequest(); }
      const data = readJson(files.out);
      const fresh = Boolean(data?.written) && now() - Date.parse(data.written) < staleMs;
      if (fresh) { restarts = 0; problem = ''; }
      const ready = fresh && data?.tf === tf;
      return {
        running: Boolean(child), fresh, tf, ready,
        problem: problem || (fresh && !data.ok ? data.problem : '') || (!fresh && child ? 'Жду данные от MT5…' : ''),
        account: fresh ? data.account || null : null,
        tick: fresh ? data.tick || null : null,
        bars: ready ? data.bars || [] : [],
        fp: ready && footprint ? data.fp || null : null,
        fpProblem: ready && footprint ? data.fp_problem || '' : ''
      };
    }
  };
}
