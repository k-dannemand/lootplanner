// LootPlanner resim-UI verification harness.
// Runs the verbatim "job status / resim" JS section from www/index.html in a
// DOM/fetch/timer stub environment with a virtual clock, and asserts the queue
// behavior plus the existing job-status edge cases.
// Usage: node resim_ui_harness.mjs <path-to-index.html>
import { readFileSync } from 'node:fs';

const html = readFileSync(process.argv[2], 'utf8');
const scriptMatch = html.match(/<script>([\s\S]*?)<\/script>/);
if (!scriptMatch) { console.error('no <script> found'); process.exit(2); }
const script = scriptMatch[1];
const start = script.indexOf('// ---------- job status / resim ----------');
const end = script.indexOf('// ---------- item hover tooltips');
if (start < 0 || end < 0 || end <= start) { console.error('section markers not found'); process.exit(2); }
const section = script.slice(start, end);

// ---- virtual clock + timers ----
let now = Date.parse('2026-12-24T12:00:00Z');
const realSetTimeout = globalThis.setTimeout.bind(globalThis);
Date.now = () => now;
const timers = new Map();
let nextTimerId = 1;
globalThis.setTimeout = (fn, ms) => {
  const id = nextTimerId++;
  timers.set(id, { kind: 'timeout', at: now + ms, fn });
  return id;
};
globalThis.clearTimeout = (id) => timers.delete(id);
globalThis.setInterval = (fn, ms) => {
  const id = nextTimerId++;
  timers.set(id, { kind: 'interval', at: now + ms, ms, fn });
  return id;
};
globalThis.clearInterval = (id) => timers.delete(id);
const flush = () => new Promise((r) => realSetTimeout(r, 0));

// fire pending timers until async work settles (or stall-detected)
async function settle(work) {
  for (;;) {
    for (let i = 0; i < 4; i++) await flush();
    const r = await Promise.race([work.then(() => 1), flush().then(() => 0)]);
    if (r === 1) return;
    let next = null;
    for (const [id, t] of timers) if (!next || t.at < next.t.at) next = { id, t };
    if (!next) {
      const r2 = await Promise.race([work.then(() => 1), flush().then(() => 0)]);
      if (r2 === 1) return;
      throw new Error('work stalled with no pending timers');
    }
    now = next.t.at;
    if (next.t.kind === 'interval') next.t.at += next.t.ms; else timers.delete(next.id);
    next.t.fn();
  }
}

// advance virtual time firing timers until cond() is true
async function pumpUntil(cond, maxMs) {
  const startNow = now;
  while (!cond()) {
    let next = null;
    for (const [id, t] of timers) if (!next || t.at < next.t.at) next = { id, t };
    if (!next) throw new Error('pumpUntil: no timers pending');
    if (next.t.at > startNow + maxMs) throw new Error('pumpUntil: budget exceeded');
    now = next.t.at;
    if (next.t.kind === 'interval') next.t.at += next.t.ms; else timers.delete(next.id);
    next.t.fn();
    await flush();
    if (now - startNow > maxMs) throw new Error('pumpUntil: budget exceeded');
  }
}

// ---- DOM stub ----
const ORIGINAL_TITLE = 'Run the simulation job now (re-sims anything that changed since last run)';
function mkEl(id) {
  return {
    id, textContent: id === 'resim-btn' ? 'Resim now' : '', innerHTML: '', disabled: false, hidden: false,
    title: id === 'resim-btn' ? ORIGINAL_TITLE : '',
    style: {}, dataset: {}, className: '',
    classList: { toggle() {}, add() {}, remove() {} },
    append() {}, appendChild(a) { return a; }, addEventListener() {},
    setAttribute() {}, getAttribute() { return null; }, closest() { return null; },
  };
}
const els = {};
for (const id of ['meta-job', 'resim-btn', 'job-progress', 'job-progress-fill', 'refresh-btn']) {
  els[id] = mkEl(id);
}
globalThis.document = {
  getElementById: (id) => els[id] || mkEl(id),
  createElement: (tag) => mkEl(tag),
  body: mkEl('body'),
  addEventListener() {},
};
globalThis.window = { addEventListener() {} };

// ---- fetch stub ----
let responders = [];
let defaultResponder = null;
let requests = [];
globalThis.fetch = async (url, opts) => {
  requests.push({ url: String(url), opts: opts || {} });
  const r = responders.shift() || defaultResponder;
  if (!r) throw new Error('no scripted response for ' + url);
  const out = r(String(url), opts);
  return {
    ok: out.status >= 200 && out.status < 300,
    status: out.status,
    json: async () => typeof out.json === 'function' ? out.json() : out.json,
  };
};

// ---- page globals the section expects ----
globalThis.num = (v) => (typeof v === 'number' && isFinite(v) ? v : null);
let loadCalls = 0;
globalThis.load = () => { loadCalls++; };
// Group-UI globals (dynamic-groups): resim-sektionen bruger jobStatusUrl()
// (defineret uden for sektionen) og state.group for gruppe-genkoersler.
globalThis.state = { group: null };
globalThis.jobStatusUrl = () => state.group
  ? '/api/group/' + state.group + '/status'
  : 'api/status';

// ---- load the section ----
const code = section + `\nglobalThis.__ui = { refreshJobStatus, refreshResimQueue,
  triggerResim, waitForRunning, jobState, RESIM_BTN_LABEL, RESIM_BTN_TITLE };`;
(0, eval)(code);  // indirect eval -> global scope
const ui = globalThis.__ui;

// ---- helpers ----
const iso = (ms) => new Date(ms).toISOString();
let failures = [];
function check(name, cond, detail) {
  if (cond) { console.log('PASS ' + name); }
  else { failures.push(name + (detail ? ' — ' + detail : '')); console.log('FAIL ' + name + (detail ? ' — ' + detail : '')); }
}
function resetScenario() {
  timers.clear();
  responders = [];
  defaultResponder = null;
  requests = [];
  loadCalls = 0;
  now = Date.parse('2026-12-24T12:00:00Z');
  state.group = null;
  ui.jobState.running = false;
  ui.jobState.queued = false;
  ui.jobState.pollTimer = null;
  ui.jobState.queueTimer = null;
  ui.jobState.queueBusy = false;
  ui.jobState.previousStartedAt = null;
  for (const id of Object.keys(els)) {
    els[id].textContent = id === 'resim-btn' ? 'Resim now' : '';
    els[id].disabled = false; els[id].hidden = false;
    els[id].title = id === 'resim-btn' ? ORIGINAL_TITLE : '';
    els[id].style = {};
  }
}
const btn = () => els['resim-btn'];
const meta = () => els['meta-job'].textContent;
const statusResp = (status) => ({ status: 200, json: status });
const queueResp = (queue) => ({ status: 200, json: {
  current: null, pending: [], averages: { main: 900, group: 900 }, ...queue,
} });
const idleStatus = (startedAt) => statusResp({
  running: false, progress: null,
  state: { started_at: startedAt, finished_at: startedAt, exit_code: 0, trigger: 'manual' },
});
const runningStatus = (startedAt) => statusResp({
  running: true,
  progress: { phase: 'simulating', sims_done: 3, sims_total: 10, eta_seconds: 120 },
  state: { started_at: startedAt, finished_at: null, exit_code: null, trigger: 'manual' },
});

async function main() {
  // ---- scenario 1: click -> queued -> current -> progress -> done ----
  {
    resetScenario();
    const T = now;
    const prevStarted = iso(T - 45 * 60000);
    responders = [
      () => idleStatus(prevStarted),
      () => ({ status: 202, json: {
        accepted: true, queued: true, position: 2, est_start_seconds: 120, est_finish_seconds: 300,
      } }),
    ];
    await settle(ui.triggerResim());
    check('s1: accepted job disables button', btn().disabled === true);
    check('s1: queued position and ETA', btn().textContent === 'Queued · #2 (≈ 5 min)', 'got ' + JSON.stringify(btn().textContent));
    check('s1: queue poller armed', ui.jobState.queueTimer !== null);
    const post = requests.find((r) => r.opts.method === 'POST');
    check('s1: main POST uses empty JSON body', !!post && post.url === 'api/resim' && post.opts.body === '{}',
      JSON.stringify(post || null));

    responders = [() => queueResp({ pending: [
      { kind: 'main', group: null, position: 1, est_start_seconds: 0, est_finish_seconds: 240 },
    ] })];
    await pumpUntil(() => btn().textContent === 'Queued · #1 (≈ 4 min)', 6000);
    check('s1: pending poll updates position and ETA', btn().textContent === 'Queued · #1 (≈ 4 min)');

    responders = [
      () => queueResp({ current: { kind: 'main', group: null, started_at: iso(now), eta_seconds: 120 } }),
      () => runningStatus(iso(now)),
    ];
    await pumpUntil(() => meta().includes('RUNNING'), 10000);
    check('s1: current job switches to status progress', meta().includes('simulating 3/10'), 'got ' + JSON.stringify(meta()));
    check('s1: progress bar visible', els['job-progress'].hidden === false);
    check('s1: queue poller stopped while running', ui.jobState.queueTimer === null);
    check('s1: status poller armed', ui.jobState.pollTimer !== null);

    responders = [() => idleStatus(iso(now))];
    await pumpUntil(() => loadCalls === 1 && !btn().disabled, 10000);
    check('s1: finished job reloads planner once', loadCalls === 1, 'loadCalls=' + loadCalls);
    check('s1: finished job restores button', btn().textContent === 'Resim now' && !btn().disabled,
      JSON.stringify({ text: btn().textContent, disabled: btn().disabled }));
    check('s1: all pollers stopped after finish', ui.jobState.pollTimer === null && ui.jobState.queueTimer === null);
  }

  // ---- scenario 2: page-load queue check, no own job -> idle button ----
  {
    resetScenario();
    responders = [() => queueResp({})];
    await settle(ui.refreshResimQueue(true));
    check('s2: button enabled', btn().disabled === false);
    check('s2: plain label', btn().textContent === 'Resim now', 'got ' + JSON.stringify(btn().textContent));
    check('s2: no queue timer for empty queue', ui.jobState.queueTimer === null);
  }

  // ---- scenario 3: waitForRunning survives stale status responses ----
  {
    resetScenario();
    const T = now;
    const prevStarted = iso(T - 45 * 60000);
    responders = [
      () => idleStatus(prevStarted),
      () => idleStatus(prevStarted),
      () => runningStatus(iso(T + 6000)),
    ];
    await settle(ui.waitForRunning(prevStarted, 15000, 2000));
    check('s3: poller armed', ui.jobState.pollTimer !== null);
    check('s3: button disabled while running', btn().disabled === true);
    check('s3: meta shows RUNNING', meta().includes('RUNNING'), 'got ' + JSON.stringify(meta()));
    check('s3: button label is running', btn().textContent === 'Running…', 'got ' + JSON.stringify(btn().textContent));
  }

  // ---- scenario 4: fully-cached run starts+finishes between status polls ----
  {
    resetScenario();
    const T = now;
    const prevStarted = iso(T - 45 * 60000);
    responders = [
      () => idleStatus(prevStarted),
      () => statusResp({ running: false, progress: null, state: {
        started_at: iso(now), finished_at: iso(now + 8000), exit_code: 0, trigger: 'manual',
      } }),
    ];
    await settle(ui.waitForRunning(prevStarted, 15000, 2000));
    check('s4: planner reloaded after cached run', loadCalls === 1, 'loadCalls=' + loadCalls);
    check('s4: meta shows last run', meta().includes('last run'), 'got ' + JSON.stringify(meta()));
    check('s4: button immediately re-enabled', !btn().disabled && btn().textContent === 'Resim now');
    check('s4: no queue timer left behind', ui.jobState.queueTimer === null);
  }

  // ---- scenario 5: group budget 429 -> status sync + friendly error ----
  {
    resetScenario();
    state.group = 'abc123';
    const prevStarted = iso(now - 45 * 60000);
    responders = [
      () => idleStatus(prevStarted),
      () => ({ status: 429, json: { error: 'daily group-regen budget reached — try again tomorrow' } }),
      () => idleStatus(prevStarted),
    ];
    await settle(ui.triggerResim());
    check('s5: group budget error is friendly', meta().includes('daily group-regen budget reached'), 'got ' + JSON.stringify(meta()));
    check('s5: budget rejection re-enables button', !btn().disabled && btn().textContent === 'Resim now');
    check('s5: budget rejection does not arm queue', ui.jobState.queueTimer === null);
    const post = requests.find((r) => r.opts.method === 'POST');
    check('s5: group POST body preserved', !!post && post.url === '/api/resim' && post.opts.body === '{"group":"abc123"}');
    check('s5: 429 still syncs group status', requests.filter((r) => r.url.startsWith('/api/group/abc123/status')).length === 2);
  }

  // ---- scenario 6: 409 dedupe -> message, queue watch, re-enable on exit ----
  {
    resetScenario();
    const prevStarted = iso(now - 45 * 60000);
    responders = [
      () => idleStatus(prevStarted),
      () => ({ status: 409, json: { error: 'this job is already in the queue' } }),
    ];
    await settle(ui.triggerResim());
    check('s6: dedupe message shown', meta().includes('already in the queue'), 'got ' + JSON.stringify(meta()));
    check('s6: dedupe disables button', btn().disabled === true);
    check('s6: dedupe arms queue poller', ui.jobState.queueTimer !== null);

    responders = [() => queueResp({ pending: [
      { kind: 'main', group: null, position: 1, est_start_seconds: 0, est_finish_seconds: 60 },
    ] })];
    await pumpUntil(() => btn().textContent.includes('Queued · #1'), 6000);
    check('s6: deduped pending job is tracked', btn().textContent === 'Queued · #1 (≈ 1 min)');

    responders = [() => queueResp({}), () => idleStatus(iso(now))];
    await pumpUntil(() => !btn().disabled, 6000);
    check('s6: button re-enables when job leaves system', !btn().disabled && btn().textContent === 'Resim now');
    check('s6: queue poller stops after exit', ui.jobState.queueTimer === null);
  }

  // ---- scenario 7: status never becomes visible -> graceful timeout ----
  {
    resetScenario();
    const prevStarted = iso(now - 45 * 60000);
    defaultResponder = () => idleStatus(prevStarted);
    const startNow = now;
    await settle(ui.waitForRunning(prevStarted, 15000, 2000));
    check('s7: gave up after ~15 s', now - startNow >= 15000, 'elapsed ' + (now - startNow) + 'ms');
    check('s7: status remains usable', meta().includes('last run'), 'got ' + JSON.stringify(meta()));
    check('s7: button re-enabled', btn().disabled === false);
    check('s7: label restored', btn().textContent === 'Resim now', 'got ' + JSON.stringify(btn().textContent));
  }

  // ---- scenario 8: staging (no resim/queue API) -> degrade gracefully ----
  {
    resetScenario();
    defaultResponder = null;  // every fetch throws
    await settle(ui.refreshJobStatus(false));
    await settle(ui.refreshResimQueue(true));
    // @ux QA 01-01-27: 'Job: status unavailable' læste som fejl — neutralt fallback er
    // 'No simulation running' (status: læst, falsk alarm: nej).
    check('s8: status unavailable message', meta() === 'No simulation running', 'got ' + JSON.stringify(meta()));
    responders = [
      () => ({ status: 404, json: async () => { throw new Error('not JSON (Caddy 404 page)'); } }),
      () => ({ status: 404, json: async () => { throw new Error('not JSON (Caddy 404 page)'); } }),
    ];
    await settle(ui.triggerResim());
    check('s8: 404 handled without crash', meta().includes('HTTP 404'), 'got ' + JSON.stringify(meta()));
    check('s8: button re-enabled', btn().disabled === false);
    check('s8: label restored', btn().textContent === 'Resim now', 'got ' + JSON.stringify(btn().textContent));
    check('s8: no queue poller on staging', ui.jobState.queueTimer === null);
  }

  // ---- scenario 9: page load restores a pending group job ----
  {
    resetScenario();
    state.group = 'abc123';
    responders = [() => queueResp({ pending: [
      { kind: 'group', group: 'other999', position: 1, est_start_seconds: 0, est_finish_seconds: 300 },
      { kind: 'group', group: 'abc123', position: 2, est_start_seconds: 300, est_finish_seconds: 600 },
    ] })];
    await settle(ui.refreshResimQueue(true));
    check('s9: reload restores queued state', btn().disabled && btn().textContent === 'Queued · #2 (≈ 10 min)',
      JSON.stringify({ text: btn().textContent, disabled: btn().disabled }));
    check('s9: reload pending job arms queue poller', ui.jobState.queueTimer !== null);
    check('s9: group pages use root queue endpoint', requests[0].url.startsWith('/api/queue?'), requests[0].url);
  }

  // ---- scenario 10: page load restores a current job and finishes normally ----
  {
    resetScenario();
    const prevStarted = iso(now - 45 * 60000);
    ui.jobState.previousStartedAt = prevStarted;
    responders = [
      () => queueResp({ current: { kind: 'main', group: null, started_at: iso(now), eta_seconds: 120 } }),
      () => runningStatus(iso(now)),
    ];
    await settle(ui.refreshResimQueue(true));
    check('s10: reload current job shows progress', meta().includes('RUNNING') && els['job-progress'].hidden === false);
    check('s10: reload current job disables button', btn().disabled);
    responders = [() => idleStatus(iso(now))];
    await pumpUntil(() => loadCalls === 1 && !btn().disabled, 10000);
    check('s10: reloaded current job completes with load', loadCalls === 1 && btn().textContent === 'Resim now');
  }

  console.log(JSON.stringify({ failures }));
  process.exit(failures.length ? 1 : 0);
}

main().catch((e) => { console.error('HARNESS ERROR: ' + (e && e.stack || e)); process.exit(2); });
