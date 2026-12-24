// LootPlanner resim-UI verification harness.
// Runs the verbatim "job status / resim" JS section from www/index.html in a
// DOM/fetch/timer stub environment with a virtual clock, and asserts the
// behavior required by issue #14.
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
globalThis.fetch = async (url, opts) => {
  const r = responders.shift() || defaultResponder;
  if (!r) throw new Error('no scripted response for ' + url);
  const out = r(String(url), opts);
  return { ok: out.status >= 200 && out.status < 300, status: out.status, json: async () => out.json };
};

// ---- page globals the section expects ----
globalThis.num = (v) => (typeof v === 'number' && isFinite(v) ? v : null);
let loadCalls = 0;
globalThis.load = () => { loadCalls++; };
// Group-UI globals (dynamic-groups): resim-sektionen bruger jobStatusUrl()
// (defineret uden for sektionen) og state.group for gruppe-genkoersler.
globalThis.state = { group: null };
globalThis.jobStatusUrl = () => 'api/status';

// ---- load the section ----
const code = section + `
globalThis.__ui = { refreshJobStatus, triggerResim, waitForRunning,
  cooldownSeconds, startCooldown, stopCooldown, jobState,
  RESIM_BTN_LABEL, RESIM_BTN_TITLE, RESIM_COOLDOWN_SECONDS };`;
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
  if (ui.jobState.pollTimer) { clearInterval(ui.jobState.pollTimer); ui.jobState.pollTimer = null; }
  if (ui.jobState.cooldownTimer) { clearInterval(ui.jobState.cooldownTimer); ui.jobState.cooldownTimer = null; }
  ui.jobState.running = false;
  timers.clear();
  responders = [];
  defaultResponder = null;
  loadCalls = 0;
  now = Date.parse('2026-12-24T12:00:00Z');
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

async function main() {
  // ---- scenario 1: idle, last run 25 min ago -> cooldown countdown on load
  {
    resetScenario();
    const T = now;
    defaultResponder = () => statusResp({
      running: false, progress: null,
      state: { started_at: iso(T - 25 * 60000), finished_at: iso(T - 25 * 60000 + 8000), exit_code: 0, trigger: 'manual' },
    });
    await settle(ui.refreshJobStatus(false));
    check('s1: button disabled during cooldown', btn().disabled === true);
    check('s1: countdown text', btn().textContent === 'Resim · 5:00', 'got ' + JSON.stringify(btn().textContent));
    check('s1: cooldown title', btn().title.includes('Rate limit'), 'got ' + btn().title);
    check('s1: cooldown timer active', ui.jobState.cooldownTimer !== null);
    // let the countdown run out
    await pumpUntil(() => !ui.jobState.cooldownTimer, 6 * 60000 + 5000);
    check('s1: button re-enabled at zero', btn().disabled === false);
    check('s1: label restored', btn().textContent === 'Resim now', 'got ' + JSON.stringify(btn().textContent));
    check('s1: title restored', btn().title === ORIGINAL_TITLE, 'got ' + btn().title);
  }

  // ---- scenario 2: idle, last run 45 min ago -> no cooldown, button enabled
  {
    resetScenario();
    const T = now;
    defaultResponder = () => statusResp({
      running: false, progress: null,
      state: { started_at: iso(T - 45 * 60000), finished_at: iso(T - 45 * 60000 + 8000), exit_code: 0, trigger: 'nightly' },
    });
    await settle(ui.refreshJobStatus(false));
    check('s2: button enabled', btn().disabled === false);
    check('s2: plain label', btn().textContent === 'Resim now', 'got ' + JSON.stringify(btn().textContent));
    check('s2: no cooldown timer', ui.jobState.cooldownTimer === null);
  }

  // ---- scenario 3: 202 race -> stale, stale, then running:true -> poller armed
  {
    resetScenario();
    const T = now;
    const prevStarted = iso(T - 45 * 60000);
    const stale = () => statusResp({
      running: false, progress: null,
      state: { started_at: prevStarted, finished_at: iso(T - 45 * 60000 + 8000), exit_code: 0, trigger: 'manual' },
    });
    const running = () => statusResp({
      running: true,
      progress: { phase: 'preparing', sims_done: 0, sims_total: null, eta_seconds: null },
      state: { started_at: iso(T + 6000), finished_at: null, exit_code: null, trigger: 'manual' },
    });
    responders = [
      stale,                                   // pre-POST snapshot
      () => ({ status: 202, json: { accepted: true } }),  // POST /api/resim
      stale, stale,                            // wrapper still writing state
      running,                                 // fresh state visible
    ];
    defaultResponder = stale;
    await settle(ui.triggerResim());
    check('s3: poller armed', ui.jobState.pollTimer !== null);
    check('s3: button disabled while running', btn().disabled === true);
    check('s3: meta shows RUNNING', meta().includes('RUNNING'), 'got ' + JSON.stringify(meta()));
    check('s3: button label restored (not Starting)', btn().textContent === 'Resim now', 'got ' + JSON.stringify(btn().textContent));
    check('s3: no pending-message', !meta().includes('status pending'), 'got ' + JSON.stringify(meta()));
  }

  // ---- scenario 4: 202, fully-cached run starts+finishes between polls
  {
    resetScenario();
    const T = now;
    const prevStarted = iso(T - 45 * 60000);
    const stale = () => statusResp({
      running: false, progress: null,
      state: { started_at: prevStarted, finished_at: iso(T - 45 * 60000 + 8000), exit_code: 0, trigger: 'manual' },
    });
    const freshDone = () => statusResp({
      running: false, progress: null,
      state: { started_at: iso(now), finished_at: iso(now + 8000), exit_code: 0, trigger: 'manual' },
    });
    responders = [
      stale,
      () => ({ status: 202, json: { accepted: true } }),
      stale,
      freshDone,
    ];
    defaultResponder = stale;
    const before = loadCalls;
    await settle(ui.triggerResim());
    check('s4: planner reloaded after cached run', loadCalls === before + 1, 'loadCalls=' + loadCalls);
    check('s4: meta shows last run', meta().includes('last run'), 'got ' + JSON.stringify(meta()));
    check('s4: cooldown countdown started', ui.jobState.cooldownTimer !== null);
    check('s4: countdown ~30:00', btn().textContent === 'Resim · 30:00', 'got ' + JSON.stringify(btn().textContent));
    check('s4: button disabled', btn().disabled === true);
  }

  // ---- scenario 5: 429 -> countdown kicks in, friendly message, no raw-only error
  {
    resetScenario();
    const T = now;
    const idle = () => statusResp({
      running: false, progress: null,
      state: { started_at: iso(T - 25 * 60000), finished_at: iso(T - 25 * 60000 + 8000), exit_code: 0, trigger: 'manual' },
    });
    responders = [
      idle,
      () => ({ status: 429, json: { error: 'rate limit: last run started less than 30 minutes ago (wait ~5 min)' } }),
    ];
    defaultResponder = idle;
    await settle(ui.triggerResim());
    check('s5: countdown visible', btn().textContent === 'Resim · 5:00', 'got ' + JSON.stringify(btn().textContent));
    check('s5: button disabled', btn().disabled === true);
    check('s5: meta explains rate limit', meta().includes('rate limit'), 'got ' + JSON.stringify(meta()));
  }

  // ---- scenario 6: 409 -> poller armed, button disabled
  {
    resetScenario();
    const T = now;
    const running = () => statusResp({
      running: true,
      progress: { phase: 'simulating', sims_done: 3, sims_total: 10, eta_seconds: 120 },
      state: { started_at: iso(T - 60000), finished_at: null, exit_code: null, trigger: 'nightly' },
    });
    responders = [
      running,
      () => ({ status: 409, json: { error: 'a run is already in progress' } }),
    ];
    defaultResponder = running;
    await settle(ui.triggerResim());
    check('s6: poller armed', ui.jobState.pollTimer !== null);
    check('s6: button disabled', btn().disabled === true);
    check('s6: meta explains', meta().includes('already in progress'), 'got ' + JSON.stringify(meta()));
  }

  // ---- scenario 7: 202 but run never becomes visible -> graceful timeout
  {
    resetScenario();
    const T = now;
    const stale = () => statusResp({
      running: false, progress: null,
      state: { started_at: iso(T - 45 * 60000), finished_at: iso(T - 45 * 60000 + 8000), exit_code: 0, trigger: 'manual' },
    });
    responders = [
      stale,
      () => ({ status: 202, json: { accepted: true } }),
    ];
    defaultResponder = stale;
    const startNow = now;
    await settle(ui.triggerResim());
    check('s7: gave up after ~15 s', now - startNow >= 15000, 'elapsed ' + (now - startNow) + 'ms');
    check('s7: pending message shown', meta().includes('status pending'), 'got ' + JSON.stringify(meta()));
    check('s7: button re-enabled', btn().disabled === false);
    check('s7: label restored', btn().textContent === 'Resim now', 'got ' + JSON.stringify(btn().textContent));
  }

  // ---- scenario 8: staging (no resim API) -> degrade gracefully
  {
    resetScenario();
    defaultResponder = null;  // every fetch throws
    await settle(ui.refreshJobStatus(false));
    check('s8: status unavailable message', meta() === 'Job: status unavailable', 'got ' + JSON.stringify(meta()));
    responders = [
      () => ({ status: 404, json: async () => { throw new Error('not JSON (Caddy 404 page)'); } }),
      () => ({ status: 404, json: async () => { throw new Error('not JSON (Caddy 404 page)'); } }),
    ];
    await settle(ui.triggerResim());
    check('s8: 404 handled without crash', meta().includes('HTTP 404'), 'got ' + JSON.stringify(meta()));
    check('s8: button re-enabled', btn().disabled === false);
    check('s8: label restored', btn().textContent === 'Resim now', 'got ' + JSON.stringify(btn().textContent));
    check('s8: no cooldown on staging', ui.jobState.cooldownTimer === null);
  }

  console.log(JSON.stringify({ failures }));
  process.exit(failures.length ? 1 : 0);
}

main().catch((e) => { console.error('HARNESS ERROR: ' + (e && e.stack || e)); process.exit(2); });
