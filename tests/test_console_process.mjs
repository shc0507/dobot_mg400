import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const path = require.resolve("../src/orchestrator/web/static/console/process.js");

class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.listeners = new Map();
    this.hidden = false;
    this.disabled = false;
    this.className = "";
    this.ownText = "";
    this.value = "";
  }
  set textContent(value) { this.ownText = String(value); this.children = []; }
  get textContent() { return this.ownText + this.children.map(child => child.textContent).join(""); }
  set innerHTML(_value) { throw new Error("The workspace must not parse data as HTML."); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.ownText = ""; this.children = [...children]; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  removeAttribute(name) { delete this.attributes[name]; }
  focus() { Element.focused = this; }
  addEventListener(event, callback) { this.listeners.set(event, callback); }
  click() { if (!this.disabled) this.listeners.get("click")?.({ preventDefault() {} }); }
  type(value) { this.value = value; this.listeners.get("input")?.({ target: this }); }
}

function walk(node, found = []) {
  found.push(node);
  for (const child of node.children || []) walk(child, found);
  return found;
}
const role = (root, name) => walk(root).find(node => node.getAttribute("data-role") === name);

function translate(tables, lang, key, vars = {}) {
  const text = tables[lang]?.[key] ?? tables.en?.[key] ?? key;
  return text.replace(/\{(\w+)\}/g, (_, name) => String(vars[name] ?? ""));
}

const FURNACE_DESCRIBE = {
  device: "furnace",
  commands: {
    apply_setpoint: { params: { properties: { temperature_c: { maximum: 1000 }, ramp_rate_c_per_min: { maximum: 100 } } } },
    start_sequence: { params: {} }, set_sequence: { params: {} }, set_gas_flow: { params: {} }, connect: { params: {} },
  },
};
const SCOPE_DESCRIBE = {
  device: "microscope",
  commands: {
    select_objective: { params: { properties: { id: { enum: [0, 1, 2, 3], names: { 0: "5x", 1: "10x", 2: "20x" } } } } },
    objective_nudge: { params: { properties: { steps: { enum: [-10, -1, 1, 10] } } } },
  },
};

function statusBody(overrides = {}) {
  return {
    now: 10_000, age_s: 0.5, crucible: { max_c: 31.5 },
    history: [[10_000 - 1800, 24, 0], [10_000, 25, 0]],
    furnace: {
      connected: true, locked: false, pv: 25, sv: 0, control_mode: "STOPPED",
      sequence: { running: false, phase: "idle", steps: [{ temperature_c: 300, ramp_rate_c_per_min: 10, hold_minutes: 5 }] },
      flow: { connected: true, gas_channels: [0, 1, 2].map(i => ({ channel_index: i, gas_name: `Gas ${i + 1}` })) },
    },
    microscope: {
      instance: "micro-1", camera_session: "camera-1",
      connected: true, busy: false, locked: false, objective_id: 2, focus_position_pulses: 1200, focus_zero_known: false, turret_encoder: { ready: true, referenced: true, healthy: true }, turret_profile: { ready: true, id: "a".repeat(32) }, motor_power: { objective: { enabled: false, sleeping: true }, focus: { enabled: false, sleeping: false } },
      objective_offset_steps: 0, objective_offset_limit_steps: 20,
      autofocus_run: { phase: "complete", objective_id: 2, verified: true, completed: [2], score: 42.5, error: null },
      autofocus_settings: { five_x_half_range_pulses: 5000, ten_x_half_range_pulses: 300, twenty_x_half_range_pulses: 300, fifty_x_half_range_pulses: 300 },
      focus_limits_pulses: [0, 10000], focus_travel_limit_pulses: 1000, recording: { status: "idle" }, recording_sequence: { armed: false }, stabilization: false,
    },
    ...overrides,
  };
}

async function load({ owns = ["furnace", "microscope"], status = statusBody(), cameras = null, turret = null, requestOverride = null, relayOverride = null, storage = undefined } = {}) {
  delete require.cache[path];
  const logic = require(path);
  const calls = [];
  const notices = [];
  let registered = null;
  const global = {
    LabCameras: cameras,
    LabTurret: turret,
    localStorage: storage,
    crypto: { getRandomValues: array => array.fill(171) },
    document: { createElementNS: (_ns, tag) => new Element(tag) },
  };
  logic.install({ register: item => { registered = item; } }, global);
  let lang = "en";
  const languages = [];
  const api = {
    t: (key, vars) => translate(registered.i18n, lang, key, vars),
    lang: () => lang,
    onLanguage: fn => languages.push(fn),
    onState: () => () => {},
    state: () => ({ services: [] }),
    controls: () => owns.map(device => ({ device, state: "held", mine: true })),
    owns: device => owns.includes(device),
    take: async device => { calls.push(["take", device]); },
    release: async device => { calls.push(["release", device]); },
    relay: async (device, action, params) => { calls.push(["relay", device, action, params]); return relayOverride ? relayOverride(device, action, params) : { outcome: "accepted" }; },
    stop: async device => { calls.push(["stop", device]); return { device, outcome: "confirmed" }; },
    safetyStop: async action => { calls.push(["safety", action]); return { operation_id: "op-" + action }; },
    describe: async device => (device === "furnace" ? FURNACE_DESCRIBE : SCOPE_DESCRIBE),
    request: async (name, data) => {
      calls.push(data === undefined ? ["request", name] : ["request", name, data]);
      if (requestOverride) {
        const result = requestOverride(name, data);
        if (result !== undefined) return result;
      }
      if (name === "microscope/focus-travel-limit") return { focus_travel_limit_pulses: data?.pulses ?? 1000 };
      if (name === "microscope/autofocus-settings") {
        status.microscope.autofocus_settings = { ...status.microscope.autofocus_settings, ...data };
        return { ...status.microscope.autofocus_settings };
      }
      return data === undefined ? status : { outcome: "accepted", command_id: "1" };
    },
    consoleRequest: async (url, data) => { calls.push(["console", url, data]); return {}; },
    notify: (text, level) => notices.push([level, text]),
    deviceName: id => id[0].toUpperCase() + id.slice(1),
    el(tag, props, ...children) {
      const node = new Element(tag);
      for (const [key, value] of Object.entries(props || {})) {
        if (value === undefined || value === null || value === false) continue;
        if (key === "class") node.className = value;
        else if (key === "text") node.textContent = value;
        else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2), value);
        else if (key === "hidden" || key === "disabled") node[key] = Boolean(value);
        else node.setAttribute(key, String(value));
      }
      for (const child of children.flat()) {
        if (child === null || child === undefined || child === false) continue;
        node.append(typeof child === "string" ? Object.assign(new Element("#text"), { ownText: child }) : child);
      }
      return node;
    },
  };
  globalThis.setInterval = () => 1;
  globalThis.clearInterval = () => {};
  const root = new Element("section");
  registered.mount(root, api);
  await logic._internal.poll();
  await new Promise(resolve => setImmediate(resolve));
  await logic._internal.poll();
  logic._internal.hide();
  const setLang = value => { lang = value; for (const fn of languages) fn(value); };
  return { logic, root, calls, notices, registered, setLang };
}

const flush = () => new Promise(resolve => setImmediate(resolve));

const offsetPath = "microscope/lens-offset";
function offsetState(operation = { status: "idle" }) {
  const changes = [
    { source_objective: "5x", destination_objective: "20x", offset_rotations: { x: -0.022, y: 0.002 } },
    { source_objective: "20x", destination_objective: "5x", offset_rotations: { x: 0.022, y: -0.002 } },
  ];
  return { demo: false, selected_id: "saved", operation, busy: operation.status === "running", profiles: [
    { id: "draft", name: "Draft", complete: false },
    { id: "other", name: "Other", revision: "r1", complete: true, changes },
    { id: "saved", name: "Selected", revision: "r2", complete: true, changes },
  ] };
}

function pickOffset(root, value, field = "change") {
  const node = role(root, "offset-" + field);
  node.value = value;
  node.listeners.get("change")({ target: node });
}

test("lens offset previews signed changes and sends one explicit move until completion", async () => {
  let state = offsetState(), accept;
  const { root, calls, logic } = await load({ owns: ["stage", "microscope"], requestOverride(name, data) {
    if (name === offsetPath) return data ? new Promise(resolve => { accept = resolve; }) : state;
  } });
  const profile = role(root, "offset-profile"), apply = role(root, "offset-apply");
  assert.equal(profile.value, "saved");
  assert.deepEqual(profile.children.map(node => node.textContent), ["Other", "Selected"]);
  assert.equal(apply.disabled, true);
  pickOffset(root, "20x→5x");
  assert.equal(role(root, "offset-delta").textContent, "ΔX +0.02200 · ΔY -0.00200 rot");
  pickOffset(root, "other", "profile");
  assert.equal(apply.disabled, true);
  pickOffset(root, "5x→20x");
  assert.equal(role(root, "offset-delta").textContent, "ΔX -0.02200 · ΔY +0.00200 rot");
  const writes = () => calls.filter(call => call[0] !== "request" || call.length > 2);
  assert.deepEqual(writes(), []);
  apply.click();
  apply.click();
  assert.equal(apply.disabled, true);
  state = offsetState({ status: "running" });
  accept(state);
  await flush();
  assert.equal(role(root, "objective-2").disabled, true);
  assert.match(role(root, "offset-state").textContent, /Moving/);
  state = offsetState({ status: "completed", profile_id: "other", profile_revision: "r1",
    measured_position_rotations: { x: 1.25, y: 2.5 } });
  await logic._internal.poll();
  await flush();
  assert.match(role(root, "offset-state").textContent, /Measured X 1.25000 · Y 2.50000 rot/);
  pickOffset(root, "saved", "profile");
  assert.doesNotMatch(role(root, "offset-state").textContent, /Measured/);
  assert.equal(role(root, "offset-change").value, "");
  assert.equal(apply.disabled, true);
  assert.deepEqual(writes(), [["request", offsetPath, {
    profile_id: "other", profile_revision: "r1", source_objective: "5x", destination_objective: "20x",
  }]]);
});

test("lens correction requires both leases but stage Stop remains available to observers", async () => {
  for (const owns of [[], ["microscope"], ["stage"]]) {
    const { root, calls } = await load({ owns, requestOverride: name => name === offsetPath ? offsetState() : undefined });
    pickOffset(root, "5x→20x");
    assert.equal(role(root, "offset-apply").disabled, true);
    role(root, "offset-stop").click();
    role(root, "offset-control").click();
    await flush();
    assert.deepEqual(calls.filter(call => call[0] !== "request"), [
      ["stop", "stage"], [owns.includes("stage") ? "release" : "take", "stage"],
    ]);
  }
});

test("lens offset reports a failed move and clearing the message does not retry", async () => {
  const { root, calls } = await load({ owns: ["stage", "microscope"], requestOverride(name, data) {
    if (name === offsetPath) return offsetState(data ? { status: "failed", message: "Stage feedback lost" } : undefined);
  } });
  pickOffset(root, "5x→20x");
  role(root, "offset-apply").click();
  await flush();
  assert.equal(role(root, "offset-error").textContent, "Stage feedback lost");
  role(root, "offset-error-dismiss").click();
  assert.equal(role(root, "offset-error").hidden, true);
  assert.equal(role(root, "offset-apply").disabled, true);
  assert.equal(calls.filter(call => call[1] === offsetPath && call[2]).length, 1);
});

function cameraSnapshot() {
  return { instance: "micro-1", camera_session: "camera-1", settings: {
    values: { auto_exposure: true, exposure_us: 20000, gain: 100 },
    ranges: { exposure_us: { min: 100, max: 1000000, default: 20000 }, gain: { min: 100, max: 800, default: 100 } },
    supported: { auto_exposure: true, exposure_us: true, gain: true, white_balance: true }, errors: {},
  } };
}

async function openCamera(root) {
  const details = role(root, "group-camera-settings");
  details.open = true; details.listeners.get("toggle")(); await flush();
}

function manualCamera(root) {
  const input = role(root, "camera-auto"); input.checked = false;
  input.listeners.get("change")({ target: input });
}

test("camera settings read only on open or Refresh and draft controls do not write", async () => {
  const snapshot = cameraSnapshot();
  const { root, calls, logic } = await load({ requestOverride: name => name === "microscope/camera-settings" ? structuredClone(snapshot) : undefined });
  assert.equal(calls.some(call => call[1] === "microscope/camera-settings"), false);
  await openCamera(root);
  assert.equal(role(root, "camera-exposure").disabled, true);
  assert.equal(role(root, "camera-gain").disabled, true);
  manualCamera(root);
  assert.equal(role(root, "camera-exposure").disabled, false);
  role(root, "camera-exposure").type("1.001");
  role(root, "camera-gain").type("200");
  await logic._internal.poll(); await logic._internal.poll();
  assert.equal(calls.filter(call => call[1] === "microscope/camera-settings").length, 1);
  assert.equal(calls.filter(call => call[0] === "relay").length, 0);
  snapshot.settings.values.exposure_us = 40000;
  role(root, "camera-refresh").click(); await flush();
  assert.equal(role(root, "camera-exposure").value, "1.001");
  assert.equal(role(root, "camera-gain").value, "200");
  assert.equal(role(root, "camera-auto").checked, false);
  assert.match(role(root, "camera-readback").textContent, /Exposure: 40 ms/);
});

test("Apply converts milliseconds and uses matched native completion before readback", async () => {
  const snapshot = cameraSnapshot(), state = statusBody();
  const { root, calls, logic } = await load({ status: state,
    requestOverride: name => name === "microscope/camera-settings" ? structuredClone(snapshot) : undefined,
    relayOverride: () => ({ outcome: "accepted", command_id: "camera-command", instance: "micro-1", client: "console-client" }),
  });
  await openCamera(root); manualCamera(root);
  role(root, "camera-exposure").type("1.001"); role(root, "camera-gain").type("200");
  role(root, "camera-apply").click(); await flush();
  assert.deepEqual(calls.filter(call => call[0] === "relay"), [["relay", "microscope", "set_camera_settings", { auto_exposure: false, exposure_us: 1001, gain: 200 }]]);
  assert.equal(role(root, "camera-apply").disabled, true);
  assert.match(role(root, "camera-result").textContent, /Waiting/);
  state.microscope.last_command = { id: "other", action: "set_camera_settings", client: "console-client", result: "ok" };
  await logic._internal.poll();
  assert.equal(calls.filter(call => call[1] === "microscope/camera-settings").length, 1);
  state.microscope.last_command.id = "camera-command";
  state.microscope.last_command.client = "another-client";
  await logic._internal.poll();
  assert.equal(calls.filter(call => call[1] === "microscope/camera-settings").length, 1);
  state.microscope.last_command.client = "console-client";
  snapshot.settings.values = { auto_exposure: false, exposure_us: 1001, gain: 200 };
  await logic._internal.poll();
  assert.match(role(root, "camera-result").textContent, /settings applied/);
  assert.equal(role(root, "camera-dirty").textContent, "");
  assert.equal(calls.filter(call => call[1] === "microscope/camera-settings").length, 2);
});

test("camera ranges and integer units reject invalid manual drafts; auto mode omits manual values", async () => {
  const { root, calls } = await load({ requestOverride: name => name === "microscope/camera-settings" ? cameraSnapshot() : undefined });
  await openCamera(root); manualCamera(root);
  for (const value of ["", "0.099", "1000.001", "1.0005", "Infinity"]) {
    role(root, "camera-exposure").type(value);
    assert.equal(role(root, "camera-apply").disabled, true, value);
  }
  role(root, "camera-exposure").type("20");
  for (const value of ["99", "801", "100.5"]) {
    role(root, "camera-gain").type(value);
    assert.equal(role(root, "camera-apply").disabled, true, value);
  }
  role(root, "camera-auto").checked = true;
  role(root, "camera-auto").listeners.get("change")({ target: role(root, "camera-auto") });
  role(root, "camera-apply").click(); await flush();
  assert.deepEqual(calls.find(call => call[0] === "relay"), ["relay", "microscope", "set_camera_settings", { auto_exposure: true }]);
});

test("camera unsupported controls and read failures disable writes and clear stale readback", async () => {
  const snapshot = cameraSnapshot(); let fail = false;
  snapshot.settings.supported.gain = false; snapshot.settings.ranges.gain = null;
  snapshot.settings.errors.gain = "Gain is unavailable.";
  const { root } = await load({ requestOverride: name => {
    if (name !== "microscope/camera-settings") return undefined;
    if (fail) throw Error("Camera disconnected");
    return snapshot;
  } });
  await openCamera(root); manualCamera(root);
  assert.equal(role(root, "camera-gain").disabled, true);
  assert.equal(role(root, "camera-exposure").disabled, false);
  assert.match(role(root, "camera-error").textContent, /Gain is unavailable/);
  fail = true; role(root, "camera-refresh").click(); await flush();
  assert.equal(role(root, "camera-readback").textContent, "");
  assert.equal(role(root, "camera-white").disabled, true);
  assert.equal(role(root, "camera-apply").disabled, true);
  assert.match(role(root, "camera-error").textContent, /Camera disconnected/);
});

test("camera observer readback needs no lease; restart blocks stale settings; white balance is one request", async () => {
  const observer = await load({ owns: [], requestOverride: name => name === "microscope/camera-settings" ? cameraSnapshot() : undefined });
  await openCamera(observer.root);
  assert.equal(role(observer.root, "camera-auto").disabled, true);
  assert.equal(role(observer.root, "camera-refresh").disabled, false);
  const state = statusBody();
  const { root, calls, logic } = await load({ status: state,
    requestOverride: name => name === "microscope/camera-settings" ? cameraSnapshot() : undefined,
    relayOverride: () => ({ outcome: "accepted", command_id: "white", instance: "micro-1", client: "client" }),
  });
  await openCamera(root);
  role(root, "camera-white").click(); role(root, "camera-white").click(); await flush();
  assert.deepEqual(calls.filter(call => call[0] === "relay"), [["relay", "microscope", "auto_white_balance", {}]]);
  state.microscope.last_command = { id: "white", action: "auto_white_balance", client: "client", result: "ok" };
  await logic._internal.poll();
  assert.match(role(root, "camera-result").textContent, /White balance requested/);
  state.microscope.camera_session = "restarted";
  await logic._internal.poll();
  assert.equal(role(root, "camera-white").disabled, true);
  assert.match(role(root, "camera-hint").textContent, /session changed/);
});

test("camera command failure preserves draft and reports partial readback; unknown receipts do not retry", async () => {
  const state = statusBody(), snapshot = cameraSnapshot();
  const { root, calls, logic } = await load({ status: state,
    requestOverride: name => name === "microscope/camera-settings" ? structuredClone(snapshot) : undefined,
    relayOverride: () => ({ outcome: "accepted", command_id: "fail", instance: "micro-1" }),
  });
  await openCamera(root); manualCamera(root); role(root, "camera-exposure").type("10");
  role(root, "camera-apply").click(); await flush();
  snapshot.settings.values.auto_exposure = false;
  state.microscope.last_command = { id: "fail", action: "set_camera_settings", result: "failed", message: "Exposure write failed" };
  await logic._internal.poll();
  assert.match(role(root, "camera-error").textContent, /Exposure write failed/);
  assert.equal(role(root, "camera-exposure").value, "10");
  assert.match(role(root, "camera-readback").textContent, /Auto exposure: Off/);
  role(root, "camera-apply").click(); await flush();
  state.microscope.instance = "new-instance";
  await logic._internal.poll();
  assert.equal(logic.view.cameraUnknown, true);
  assert.equal(calls.filter(call => call[0] === "relay").length, 2);
  assert.equal(role(root, "camera-apply").disabled, true);
});

test("chart scales the last 60 minutes and grows its top above 600 °C", () => {
  const { chartModel } = require(path).logic;
  const model = chartModel([[0, 0, 0], [3600, 900, 950], [-10, 5, 5]], 3600);
  assert.equal(model.top, 1200);
  assert.equal(model.count, 2);
  assert.equal(model.pv, "40.0,120.0 550.0,45.0");
  assert.equal(chartModel([], 0).top, 600);
});

test("sequence params follow the furnace page rules", () => {
  const { sequenceParams, editorRows } = require(path).logic;
  const rows = editorRows({ steps: [{ temperature_c: 200, ramp_rate_c_per_min: 5, hold_minutes: 10, gas: { 0: 20 } }] });
  assert.deepEqual(rows[0].gas, { 0: "20", 1: "", 2: "" });
  assert.throws(() => sequenceParams(rows, {}, ""), error => error.key === "seq.needEnd");
  assert.deepEqual(sequenceParams(rows, { 0: "5", 1: "0", 2: "" }, "150"), {
    steps: [{ temperature_c: 200, ramp_rate_c_per_min: 5, hold_minutes: 10, gas: { 0: 20 } }],
    end_gas_until_c: 150, end_gas: { 0: 5, 1: 0, 2: 0 },
  });
  assert.throws(() => sequenceParams([{ temperature_c: "100", ramp_rate_c_per_min: "0", hold_minutes: "1", gas: {} }], {}, ""), error => error.key === "seq.invalid");
  assert.throws(() => sequenceParams([], {}, ""), error => error.key === "seq.none");
});

test("every English string has a Chinese string", () => {
  const { i18n } = require(path);
  assert.deepEqual(Object.keys(i18n.zh).sort(), Object.keys(i18n.en).sort());
});

test("apply and run needs a confirmation", async () => {
  const { root, calls } = await load();
  assert.equal(walk(root).some(node => node.className === "pr-banner"), false);
  role(root, "target").type("250");
  role(root, "apply").click();
  assert.equal(calls.filter(call => call[0] === "relay").length, 0);
  const box = walk(root).find(node => node.getAttribute("role") === "alertdialog");
  assert.match(box.textContent, /250 °C/);
  role(root, "confirm-apply").click();
  await flush();
  assert.deepEqual(calls.filter(call => call[0] === "relay"), [["relay", "furnace", "apply_setpoint", { temperature_c: 250, ramp_rate_c_per_min: 10 }]]);
});

test("a confirmation takes the focus, has a coral Confirm, and Esc gives the focus back", async () => {
  const { root, calls } = await load();
  role(root, "apply").click();
  const dialog = role(root, "dialog-apply");
  assert.equal(Element.focused, dialog);
  assert.equal(role(root, "confirm-apply").className, "lc-danger pr-danger");
  dialog.listeners.get("keydown")({ key: "Escape", preventDefault() {} });
  assert.equal(role(root, "dialog-apply"), undefined);
  assert.equal(Element.focused, role(root, "apply"));
  assert.equal(calls.filter(call => call[0] === "relay").length, 0);
});

const gasCells = (root, kind) => [0, 1, 2].map(channel => role(root, `gas-${kind}-${channel}`));

test("gas values are amber only when the flow is not readable or the valve is not echoed; open is blue", async () => {
  const flow = { connected: true, gas_channels: [
    { channel_index: 0, gas_name: "Ar", actual_percent: 10, readback: "measured", controller_status: "N" }, { channel_index: 1, gas_name: "H2", readback: "unverified" },
    { channel_index: 2, gas_name: "N2", actual_percent: 0, readback: "measured", controller_status: "N" } ],
    gas_valves: [{ channel_index: 0, open: true, verified: true }, { channel_index: 1, open: false, verified: true }, { channel_index: 2, open: false, verified: false }] };
  const base = statusBody();
  const { root } = await load({ status: { ...base, furnace: { ...base.furnace, flow } } });
  assert.deepEqual(gasCells(root, "flow").map(node => node.className), ["pr-gas-value", "pr-gas-value pr-doubt", "pr-gas-value"]);
  assert.deepEqual(gasCells(root, "valve").map(node => node.className), ["pr-gas-value pr-on", "pr-gas-value", "pr-gas-value pr-doubt"]);
  assert.deepEqual(gasCells(root, "valve").map(node => node.ownText), ["Open", "Closed", "Closed"]);
  assert.equal(gasCells(root, "valve")[2].getAttribute("title"), "The gas relay did not echo this state.");
});

test("gas rows show the setpoint and measured flow as numbers; a silent MFC says No reply, a channel not read shows a dash", async () => {
  const at = 1766190577;
  const flow = { connected: true, gas_channels: [
    { channel_index: 0, gas_name: "Ar", readback: "unverified", target_percent: 20, target_sccm: 100, full_scale_sccm: 500, full_scale_source: "RFS" },
    { channel_index: 1, gas_name: "H2", readback: null, full_scale_sccm: 100, full_scale_source: "RFS" },
    { channel_index: 2, gas_name: "N2", actual_percent: -1.1, actual_sccm: -5.5, readback: "measured", controller_status: "N", measured_at: at,
      target_percent: 0, target_sccm: 0, full_scale_sccm: 500, full_scale_source: "configured" } ],
    gas_valves: [0, 1, 2].map(channel_index => ({ channel_index, open: false, verified: true })) };
  const base = statusBody();
  const { root } = await load({ status: { ...base, furnace: { ...base.furnace, flow } } });
  const time = new Date(at * 1000).toTimeString().slice(0, 8);
  // Values are sccm; the percent of full scale is the tooltip.
  assert.deepEqual(gasCells(root, "set").map(node => node.ownText), ["100.0", "—", "0.0"]);
  assert.deepEqual(gasCells(root, "set").map(node => node.getAttribute("title")),
    ["20.00 % of full scale 500 sccm", "", "0.00 % of full scale 500 sccm (configured: the MFC did not answer RFS)"]);
  assert.deepEqual(gasCells(root, "flow").map(node => node.ownText), ["No reply", "—", "-5.5"]);
  assert.deepEqual(gasCells(root, "flow").map(node => node.getAttribute("title")),
    ["The MFC does not answer the flow read.", "Not read yet",
      `Measured at ${time} · MFC status: normal · -1.10 % of full scale 500 sccm (configured: the MFC did not answer RFS)`]);
  // No explanatory sentence about unverified flow, valves or full scale in the gas rows.
  const text = walk(root).map(node => node.ownText).join("\n");
  for (const gone of ["unverified", "not confirmed", "full scale", "valve unknown", "No samples"]) assert.equal(text.includes(gone), false, gone);
});

test("an MFC alarm shows loud next to the measured flow", async () => {
  const flow = { connected: true, gas_channels: [
    { channel_index: 0, gas_name: "O2", actual_percent: 3, readback: "measured", controller_status: "A" },
    { channel_index: 1, gas_name: "H2", actual_percent: 0, readback: "measured", controller_status: "Z" }, { channel_index: 2, gas_name: "Ar" } ] };
  const base = statusBody();
  const { root } = await load({ status: { ...base, furnace: { ...base.furnace, flow } } });
  const [alarm, zero] = gasCells(root, "flow");
  // Without a full scale the value stays in percent.
  assert.equal(alarm.ownText, "3.00 % alarm");
  assert.equal(alarm.className, "pr-gas-value pr-bad");
  assert.equal(zero.className, "pr-gas-value pr-doubt");
});

test("MFC identity is hidden until it is read, then shows folded with full scale and each raw reply", async () => {
  const fresh = await load();
  assert.equal(role(fresh.root, "group-mfc-identity").hidden, true);
  const read = (command, reply, raw = null) => ({ command, reply, raw });
  const flow = { connected: true, gas_channels: [
    { channel_index: 0, gas_name: "O2", identity: { full_scale_sccm: 500, serial_number: "AB12", gas_factor: 0.992, reads: {
      RFS: read("RFS", "answered", "N0000C350"), RSN: read("RSN", "answered", "NAB12"), RCF: read("RCF", "silent") } } },
    { channel_index: 1, gas_name: "H2", identity: { full_scale_sccm: null, reads: {
      RFS: read("RFS", "rejected", "NG"), RSN: read("RSN", "error"), RCF: read("RCF", "skipped") } } },
    { channel_index: 2, gas_name: "AR", identity: null } ],
    gas_valves: [0, 1, 2].map(channel_index => ({ channel_index, open: false, verified: true })) };
  const base = statusBody();
  const { root } = await load({ status: { ...base, furnace: { ...base.furnace, flow } } });
  const group = role(root, "group-mfc-identity");
  assert.equal(group.hidden, false);
  assert.equal(group.open, false);
  const rows = walk(group).filter(node => node.className === "pr-identity-row").map(node => node.children.map(child => child.ownText));
  assert.deepEqual(rows, [
    ["O2", "Full scale 500 sccm · serial AB12 · gas factor 0.992", "RFS N0000C350 · RSN NAB12 · RCF no reply"],
    ["H2", "Full scale unknown", "RFS NG · RSN error · RCF not sent"]]);
});

test("the gas entry is sccm and is sent as percent of full scale; an entry above full scale is not sent", async () => {
  const base = statusBody();
  const flow = { ...base.furnace.flow, gas_channels: [
    { channel_index: 0, gas_name: "O2", full_scale_sccm: 500, full_scale_source: "RFS" },
    { channel_index: 1, gas_name: "H2", full_scale_sccm: 100, full_scale_source: "RFS" },
    { channel_index: 2, gas_name: "AR" } ] };
  const { root, calls, notices } = await load({ status: { ...base, furnace: { ...base.furnace, flow } } });
  const entry = walk(root).filter(node => node.className === "pr-input pr-gas-input");
  assert.equal(entry[1].getAttribute("aria-label"), "Flow sccm for H2");
  assert.equal(entry[1].getAttribute("max"), "100");
  assert.equal(entry[1].getAttribute("title"), "0, or 2.0 to 100 sccm (2 % to 100 % of full scale)");
  entry[1].type("12.5");
  role(root, "send-flow-1").click();
  await flush();
  entry[0].type("600");
  role(root, "send-flow-0").click();
  entry[2].type("5");
  role(root, "send-flow-2").click();
  await flush();
  assert.deepEqual(calls.filter(call => call[2] === "set_gas_flow").map(call => call[3]), [{ channel_index: 1, flow_percent: 12.5 }]);
  assert.equal(notices.filter(([level, text]) => level === "error" && text.startsWith("Refused:")).length, 2);
});

test("gas names come from the MFC when it reports them, and H2 is named as flammable hydrogen", async () => {
  const flow = { connected: true, gas_channels: [
    { channel_index: 0, gas_name: "O2", mfc_gas_name: "O2" }, { channel_index: 1, gas_name: "H2", mfc_gas_name: "H2" },
    { channel_index: 2, gas_name: "Gas 3", mfc_gas_name: null } ],
    gas_valves: [0, 1, 2].map(channel_index => ({ channel_index, open: false, verified: true })) };
  const base = statusBody();
  const { root } = await load({ status: { ...base, furnace: { ...base.furnace, flow } } });
  const names = walk(root).filter(node => node.className === "pr-gas-name").map(node => node.ownText);
  assert.deepEqual(names, ["Gas 1 · O2 oxygen", "Gas 2 · H2 hydrogen (flammable)", "Gas 3"]);
});

test("a silent gas box shows a loud power-cycle warning in the gas area", async () => {
  const base = statusBody();
  const quiet = await load({ status: { ...base, furnace: { ...base.furnace, flow: { ...base.furnace.flow, gas_box: { state: "answering" } } } } });
  assert.equal(role(quiet.root, "gas-box-silent").hidden, true);
  const silent = await load({ status: { ...base, furnace: { ...base.furnace, flow: { ...base.furnace.flow, gas_box: { state: "silent" } } } } });
  const warning = role(silent.root, "gas-box-silent");
  assert.equal(warning.hidden, false);
  assert.equal(warning.ownText, "Gas box silent: no relay echo. Power cycle the gas box.");
});

test("a lost controller link shows its time and hides Connect", async () => {
  const base = statusBody();
  const fine = await load();
  assert.equal(role(fine.root, "controller-link-lost").hidden, true);
  const lostAt = 1_797_881_225;
  const link = { state: "lost", lost_at: lostAt, restored_at: null, error: "Controller adapter is absent", device: "/dev/ttyUSB1" };
  const { root } = await load({ status: { ...base, furnace: { ...base.furnace, connected: false, locked: true, control_mode: "DISCONNECTED", controller_link: link } } });
  const warning = role(root, "controller-link-lost");
  assert.equal(warning.hidden, false);
  const time = new Date(lostAt * 1000).toTimeString().slice(0, 8);
  assert.equal(warning.ownText, `Controller link lost at ${time}. The readings are old. The service reconnects when the cable is back.`);
  assert.equal(warning.className, "pr-alert");
  assert.equal(role(root, "connect").hidden, true);
  // The last readings before the loss dim like stale data.
  assert.match(walk(root).find(node => node.className.startsWith("pr-tile-value pr-tone-pv")).className, /pr-stale/);
});

test("old data dims the readings and the chart; a sent command shows its button label", async () => {
  const fresh = await load();
  assert.doesNotMatch(walk(fresh.root).find(node => node.className.startsWith("pr-tile-value pr-tone-pv")).className, /pr-stale/);
  role(fresh.root, "af-local").click();
  await flush();
  assert.deepEqual(fresh.notices.at(-1), ["info", "Autofocus sent."]);
  const old = await load({ status: statusBody({ age_s: 8 }) });
  assert.equal(walk(old.root).find(node => node.className.startsWith("pr-tile-value pr-tone-pv")).className, "pr-tile-value pr-tone-pv pr-stale");
  assert.equal(walk(old.root).find(node => node.className.startsWith("pr-figure")).className, "pr-figure pr-stale");
  assert.match(walk(old.root).find(node => node.className === "pr-warn").textContent, /Data is stale \(8 s\)/);
});

test("a target above the described cap is refused in the page", async () => {
  const { root, calls, notices } = await load();
  role(root, "target").type("1500");
  role(root, "apply").click();
  role(root, "confirm-apply").click();
  await flush();
  assert.equal(calls.filter(call => call[0] === "relay").length, 0);
  assert.equal(notices.at(-1)[0], "error");
});

test("the sequence loads from the furnace and starts after a confirmation", async () => {
  const { root, calls } = await load();
  assert.equal(walk(root).filter(node => node.getAttribute("data-role") === "step").length, 1);
  role(root, "add-step").click();
  assert.equal(walk(root).filter(node => node.getAttribute("data-role") === "step").length, 2);
  role(root, "start-sequence").click();
  role(root, "confirm-start").click();
  await flush();
  const sent = calls.find(call => call[2] === "start_sequence");
  assert.equal(sent[3].steps.length, 2);
  assert.equal(sent[3].steps[0].temperature_c, 300);
});

test("gas flow needs no gas map names", async () => {
  const { root } = await load();
  assert.equal(role(root, "send-flow-0").disabled, false);
});

test("stops need no control and are sent once; heat and gas use the Overview routes", async () => {
  const { root, calls } = await load({ owns: [] });
  assert.equal(role(root, "apply").disabled, true);
  role(root, "stop-furnace").click();
  role(root, "stop-microscope").click();
  role(root, "stop-gas").click();
  await flush();
  assert.deepEqual(calls.filter(call => call[0] !== "request"), [
    ["safety", "heat"], ["stop", "microscope"], ["safety", "gas"],
  ]);
});

test("the cards name only another holder, the caps sit at the fields, and the ramp shows only while heating", async () => {
  const status = statusBody();
  status.furnace.ramp = 5;
  const { root } = await load({ owns: [], status });
  const text = walk(root).map(node => node.ownText);
  for (const gone of ["no control", "you have control", "focus zero unknown", "zero set", "━ PV", "╍ SV"]) {
    assert.equal(text.some(value => value.includes(gone)), false, gone);
  }
  assert.equal(text.some(value => value.startsWith("Caps")), false);
  assert.ok(text.includes("Target °C ≤ 1000") && text.includes("Ramp °C/min ≤ 100"));
  const rampItem = walk(root).find(node => node.className === "pr-state-item");
  assert.equal(rampItem.hidden, true);
  status.furnace.control_mode = "RUN";
  const running = await load({ owns: [], status });
  assert.equal(walk(running.root).find(node => node.className === "pr-state-item").hidden, false);
});

test("Close shuts 1 gas channel without control; the gas rows show the valve state and the ramp tile shows", async () => {
  const status = statusBody();
  status.furnace.ramp = 5;
  status.furnace.flow.gas_valves = [{ channel_index: 0, open: true, verified: true }, { channel_index: 1, open: false, verified: false }];
  const { root, calls, notices } = await load({ owns: [], status });
  const text = walk(root).map(node => node.ownText);
  assert.ok(text.includes("Ramp °C/min") && text.includes("5.0"));
  assert.deepEqual(gasCells(root, "valve").map(node => node.ownText), ["Open", "Closed", "—"]);
  assert.equal(gasCells(root, "valve")[2].getAttribute("title"), "Valve state unknown");
  assert.equal(role(root, "send-flow-1").disabled, true);
  role(root, "close-gas-1").click();
  await flush();
  assert.deepEqual(calls.filter(call => call[1] === "gas-stop"), [["request", "gas-stop", { channel_index: 1 }]]);
  assert.equal(calls.filter(call => call[0] === "relay").length, 0);
  assert.ok(notices.some(([, text]) => text.startsWith("Gas 2 close:")));
});

test("snapshot path and recording fields are checked in the page and sent with the command", async () => {
  const { root, calls, notices } = await load();
  role(root, "snapshot-path").type("/etc/passwd");
  role(root, "snapshot").click();
  await flush();
  assert.ok(notices.some(([level]) => level === "error"));
  role(root, "snapshot-path").type("runs/chip-7/before.png");
  role(root, "snapshot").click();
  await flush();
  role(root, "rec-name").type("anneal 7");
  role(root, "rec-interval").type("12.5");
  role(root, "rec-fps").type("4");
  role(root, "record").click();
  await flush();
  role(root, "rec-fps").type("500");
  role(root, "arm").click();
  await flush();
  const sent = calls.filter(call => call[0] === "relay").map(call => [call[2], call[3]]);
  assert.deepEqual(sent, [
    ["snapshot", { path: "runs/chip-7/before.png" }],
    ["start_recording", { recording_id: "ab".repeat(16), mode: "time_lapse", run_name: "anneal 7", output_fps: 4, capture_interval_seconds: 12.5 }],
  ]);
});

test("a saved snapshot path is cleared, so the next press uses the service default", async () => {
  const { root, calls } = await load();
  role(root, "snapshot-path").type("runs/chip-7/before.png");
  role(root, "snapshot").click();
  await flush();
  assert.equal(role(root, "snapshot-path").value, "");
  role(root, "snapshot").click();
  await flush();
  const sent = calls.filter(call => call[2] === "snapshot").map(call => call[3]);
  assert.deepEqual(sent, [{ path: "runs/chip-7/before.png" }, {}]);
});

test("Confirm sends the setpoint that the confirmation shows", async () => {
  const { root, calls } = await load();
  role(root, "target").type("250");
  role(root, "apply").click();
  role(root, "target").type("900");
  role(root, "confirm-apply").click();
  await flush();
  assert.deepEqual(calls.filter(call => call[0] === "relay").map(call => call[3]), [{ temperature_c: 250, ramp_rate_c_per_min: 10 }]);
});

test("every microscope Stop press is sent, also while an earlier Stop is pending", async () => {
  const { root, calls } = await load();
  role(root, "stop-microscope").click();
  role(root, "stop-microscope").click();
  await flush();
  assert.deepEqual(calls.filter(call => call[0] === "stop"), [["stop", "microscope"], ["stop", "microscope"]]);
});

test("an unedited sequence editor follows a sequence that another client set", async () => {
  const status = statusBody();
  const { root, logic } = await load({ status });
  const steps = () => walk(root).filter(node => node.getAttribute("data-role") === "step");
  assert.equal(steps().length, 1);
  status.furnace.sequence = { running: true, phase: "holding", current_index: 1, steps: [
    { temperature_c: 200, ramp_rate_c_per_min: 5, hold_minutes: 1 }, { temperature_c: 400, ramp_rate_c_per_min: 5, hold_minutes: 1 }] };
  await logic._internal.poll();
  assert.equal(steps().length, 2);
  assert.deepEqual(steps().map(row => row.className), ["", "pr-current"]);
  // An edited editor keeps its rows and marks no running step.
  role(root, "add-step").click();
  status.furnace.sequence = { ...status.furnace.sequence, steps: [{ temperature_c: 500, ramp_rate_c_per_min: 5, hold_minutes: 1 }] };
  await logic._internal.poll();
  assert.equal(steps().length, 3);
  assert.ok(steps().every(row => row.className === ""));
});

test("status polls do not overlap", async () => {
  const { logic, calls } = await load();
  const before = calls.filter(call => call[1] === "status").length;
  await Promise.all([logic._internal.poll(), logic._internal.poll()]);
  assert.equal(calls.filter(call => call[1] === "status").length, before + 1);
});

test("recording errors show, and the snapshot and recording helpers follow the service rules", async () => {
  const { logic } = await load();
  assert.deepEqual(logic.logic.snapshotParams(""), {});
  assert.deepEqual(logic.logic.snapshotParams(" a/b.png "), { path: "a/b.png" });
  for (const bad of ["/abs", "a//b", "../x", "a\\b", "a/./b"]) assert.equal(logic.logic.snapshotParams(bad), null);
  assert.deepEqual(logic.logic.recordingParams({ mode: "live", interval: "", fps: "30" }), { mode: "live", output_fps: 30 });
  assert.throws(() => logic.logic.recordingParams({ mode: "time_lapse", interval: "0", fps: "1" }));
  assert.throws(() => logic.logic.recordingParams({ name: "x".repeat(81), mode: "live", fps: "1" }));
  assert.deepEqual(logic.logic.valveState({ open: false, verified: true }), { key: "valve.closed", confirmed: true });
  assert.deepEqual(logic.logic.valveState({ open: true }), { key: "valve.open", confirmed: false });
  assert.deepEqual(logic.logic.valveState(null), { key: null, confirmed: false });
  const status = statusBody();
  status.microscope.recording = { status: "failed", error: "Camera stream ended." };
  const { root } = await load({ status });
  assert.equal(role(root, "rec-error").hidden, false);
  assert.equal(role(root, "rec-error").textContent, "Recording error: Camera stream ended.");
});

test("microscope objective, jog, autofocus and recording go through the relay", async () => {
  const { root, calls } = await load();
  const objective = role(root, "objective-2");
  assert.equal(objective.getAttribute("aria-checked"), "true");
  assert.equal(objective.textContent, "20x");
  assert.equal(objective.getAttribute("aria-label"), "Objective 2, 20x");
  // An ID without a described name keeps its number.
  assert.equal(role(root, "objective-3").textContent, "3");
  role(root, "objective-1").click();
  await flush();
  role(root, "jog").type("50");
  role(root, "jog-down").click();
  await flush();
  assert.equal(role(root, "af-full"), undefined);
  assert.doesNotMatch(root.textContent, /Full autofocus/);
  role(root, "af-local").click();
  await flush();
  role(root, "record").click();
  await flush();
  const sent = calls.filter(call => call[0] === "relay").map(call => [call[2], call[3]]);
  assert.deepEqual(sent, [
    ["select_objective", { id: 1 }],
    ["focus_move", { steps: -50 }],
    ["autofocus", { mode: "local" }],
    ["start_recording", { recording_id: "ab".repeat(16), mode: "time_lapse", output_fps: 1, capture_interval_seconds: 30 }],
  ]);
});

test("stabilization is a visible switch beside the preview and follows reported state", async () => {
  const status = statusBody();
  const { root, calls, logic } = await load({ status });
  const toggle = role(root, "stabilization");
  assert(walk(role(root, "scope-operate")).includes(toggle));
  assert(!walk(root).filter(node => node.tagName === "DETAILS").some(node => walk(node).includes(toggle)));
  assert.equal(toggle.getAttribute("role"), "switch");
  assert.equal(toggle.getAttribute("aria-checked"), "false");
  assert.equal(role(root, "stabilization-state").textContent, "Off");
  assert.equal(toggle.getAttribute("aria-label"), "Image stabilization");
  toggle.click();
  await flush();
  assert.deepEqual(calls.filter(call => call[0] === "relay").at(-1), ["relay", "microscope", "set_stabilization", { enabled: true }]);
  assert.equal(toggle.getAttribute("aria-checked"), "false", "an accepted request is not confirmed camera state");
  status.microscope.stabilization = true;
  await logic._internal.poll();
  assert.equal(toggle.getAttribute("aria-checked"), "true");
  assert.equal(role(root, "stabilization-state").textContent, "On");
  toggle.click();
  await flush();
  assert.deepEqual(calls.filter(call => call[0] === "relay").at(-1), ["relay", "microscope", "set_stabilization", { enabled: false }]);
});

test("unknown stabilization has no claimed switch value and sends no command", async () => {
  const status = statusBody();
  delete status.microscope.stabilization;
  const { root, calls } = await load({ status });
  const toggle = role(root, "stabilization");
  assert.equal(toggle.disabled, true);
  assert.equal(toggle.getAttribute("role"), "button");
  assert.equal(toggle.getAttribute("aria-checked"), null);
  assert.equal(role(root, "stabilization-state").textContent, "Unavailable");
  toggle.click();
  await flush();
  assert.deepEqual(calls.filter(call => call[0] === "relay"), []);
});

test("stabilization keeps ownership and idle guards", async () => {
  for (const setup of [{ owns: [] }, { connected: false }, { busy: true }, { locked: true }]) {
    const status = statusBody();
    Object.assign(status.microscope, setup);
    const { root, calls } = await load({ status, ...(setup.owns ? { owns: setup.owns } : {}) });
    assert.equal(role(root, "stabilization").disabled, true);
    role(root, "stabilization").click();
    await flush();
    assert.deepEqual(calls.filter(call => call[0] === "relay"), []);
    assert.equal(role(root, "stop-microscope").disabled, false);
  }
});

test("pending stabilization change cannot be sent twice or change the reported value", async () => {
  let finish;
  const pending = new Promise(resolve => { finish = resolve; });
  const { root, calls } = await load({ relayOverride: () => pending });
  const toggle = role(root, "stabilization");
  toggle.click();
  assert.equal(toggle.disabled, true);
  assert.equal(toggle.getAttribute("aria-busy"), "true");
  assert.equal(toggle.getAttribute("aria-checked"), "false");
  toggle.click();
  assert.equal(calls.filter(call => call[0] === "relay").length, 1);
  finish({ outcome: "accepted" });
  await flush();
  assert.equal(toggle.getAttribute("aria-busy"), "false");
});

test("direct lens selection allows any order without verified autofocus", async () => {
  const status = statusBody();
  status.microscope.objective_id = 0;
  status.microscope.autofocus_run = { phase: "failed", objective_id: 0, verified: false };
  const { root, calls, logic, setLang } = await load({ status });
  for (const id of [3, 1, 0, 2]) {
    assert.equal(role(root, "objective-" + id).disabled, false);
    role(root, "objective-" + id).click();
    await flush();
    status.microscope.objective_id = id;
    await logic._internal.poll();
  }
  assert.deepEqual(calls.filter(call => call[0] === "relay").map(call => call.slice(2)),
    [3, 1, 0, 2].map(id => ["select_objective", { id }]));
  assert.match(root.textContent, /Select any lens directly.*optional autofocus sequence runs 5× → 10× → 20× → 50×/);
  setLang("zh");
  assert.match(root.textContent, /可以直接选择任意物镜.*5× → 10× → 20× → 50×/);
});

test("direct lens selection preserves control, connection, busy, fault and profile guards", async () => {
  for (const overrides of [{ connected: false }, { busy: true }, { locked: true }, { turret_profile: { ready: false } }]) {
    const status = statusBody();
    Object.assign(status.microscope, overrides);
    const { root } = await load({ status });
    assert.ok([0, 1, 2, 3].every(id => role(root, "objective-" + id).disabled));
  }
  const { root } = await load({ owns: ["furnace"] });
  assert.ok([0, 1, 2, 3].every(id => role(root, "objective-" + id).disabled));
});

test("lens calibration stays beside the objective buttons and uses the shared turret lifecycle", async () => {
  const events = [], status = statusBody();
  let selector;
  const turret = { create(api) {
    selector = api.el("label", { "data-role": "turret-profile-selector", text: "Lens calibration" });
    return {
      element: api.el("section", { "data-role": "turret-calibration" }), profileSelector: selector,
      show: () => events.push("show"), hide: () => events.push("hide"),
      setMicroscopeBusy: value => { selector.disabled = Boolean(value); },
    };
  } };
  const { root, calls, setLang, logic } = await load({ turret, status });
  const controls = walk(root).find(node => node.className === "tr-objective-controls");
  assert.equal(controls.children[1], selector);
  assert.equal(controls.children[0].getAttribute("role"), "radiogroup");
  assert.equal(walk(root).filter(node => node === selector).length, 1);
  assert.equal(selector.disabled, false);
  assert.deepEqual(events, ["show", "hide"]);
  assert.equal(calls.some(call => call[0] === "relay"), false);
  status.microscope.busy = true;
  await logic._internal.poll();
  assert.equal(selector.disabled, true);
  setLang("zh");
  assert.equal(walk(root).filter(node => node === selector).length, 1);
  assert.ok(role(root, "turret-calibration"));
});

test("the 4 turret nudges relay objective_nudge and stay inside the window", async () => {
  const status = statusBody();
  status.microscope.objective_offset_steps = 15;
  const { root, calls } = await load({ status });
  const buttons = ["nudge-down-10", "nudge-down-1", "nudge-up-1", "nudge-up-10"].map(name => role(root, name));
  assert.deepEqual(buttons.map(node => node.textContent), ["−10", "−1", "+1", "+10"]);
  assert.deepEqual(buttons.map(node => node.disabled), [false, false, false, true]);
  assert.equal(role(root, "nudge-row").hidden, false);
  assert.equal(role(root, "nudge-offset").textContent, "Turret +15 / ±20 full steps");
  for (const node of buttons) {
    node.click();
    await flush();
  }
  const sent = calls.filter(call => call[0] === "relay").map(call => [call[1], call[2], call[3]]);
  assert.deepEqual(sent, [
    ["microscope", "objective_nudge", { steps: -10 }],
    ["microscope", "objective_nudge", { steps: -1 }],
    ["microscope", "objective_nudge", { steps: 1 }],
  ]);
});

test("nudges wait for a counted turret offset and an X calibration profile", async () => {
  const unknown = statusBody();
  unknown.microscope.objective_offset_steps = null;
  let { root } = await load({ status: unknown });
  assert.ok(["nudge-down-10", "nudge-down-1", "nudge-up-1", "nudge-up-10"].every(name => role(root, name).disabled));
  assert.equal(role(root, "nudge-offset").textContent, "Turret offset unknown. Select another objective first.");
  const noZero = statusBody();
  noZero.microscope.turret_profile = { ready: false };
  ({ root } = await load({ status: noZero }));
  assert.equal(role(root, "nudge-up-1").disabled, true);
  ({ root } = await load({ owns: ["furnace"] }));
  assert.equal(role(root, "nudge-up-1").disabled, true);
});

test("nudges are hidden when the service has no nudge window", async () => {
  const off = statusBody();
  off.microscope.objective_offset_limit_steps = 0;
  const { root, logic } = await load({ status: off });
  assert.equal(role(root, "nudge-row").hidden, true);
  assert.deepEqual(logic.logic.nudgeSteps({ commands: {} }), []);
  assert.deepEqual(logic.logic.nudgeSteps(SCOPE_DESCRIBE), [-10, -1, 1, 10]);
});

test("profile-guided motion does not need a user focus zero", async () => {
  const status = statusBody();
  status.microscope.focus_zero_known = false;
  status.microscope.focus_position_pulses = null;
  status.microscope.objective_id = 0;
  const { root, calls } = await load({ status });
  assert.equal(role(root, "objective-0").disabled, false);
  assert.equal(role(root, "jog-up").disabled, false);
  assert.equal(role(root, "zero"), undefined);
  assert.equal(role(root, "focus-clearance"), undefined);
  assert.equal(role(root, "focus-saved-height"), undefined);
  assert.equal(role(root, "rough-focus-5x"), undefined);
  assert.equal(role(root, "visual-focus"), undefined);
  assert.equal(role(root, "scope-tab-operate").textContent, "Operation");
  role(root, "autofocus-sequence").click();
  await flush();
  assert.deepEqual(calls.filter(call => call[0] === "relay"), [
    ["relay", "microscope", "autofocus_sequence", {}],
  ]);
});

test("profile absence blocks motion but preserves Stop and calibration access", async () => {
  const status = statusBody();
  status.microscope.turret_profile = { ready: false, needs_height_calibration: true };
  const { root, calls } = await load({ status });
  assert.equal(role(root, "objective-0").disabled, true);
  assert.equal(role(root, "af-local").disabled, true);
  assert.match(role(root, "profile-note").textContent, /complete encoder turret profile/);
  role(root, "scope-tab-calibration").click();
  assert.equal(role(root, "scope-operate").hidden, true);
  assert.equal(role(root, "scope-calibration").hidden, false);
  assert.equal(role(root, "scope-tab-calibration").getAttribute("aria-selected"), "true");
  role(root, "stop-microscope").click();
  await flush();
  assert.ok(calls.some(call => call[0] === "stop" && call[1] === "microscope"));
  role(root, "scope-tab-operate").click();
  assert.equal(role(root, "scope-calibration").hidden, true);
  assert.match(role(root, "motor-power").textContent, /Turret.*Asleep.*Focus.*Released/);
});

test("autofocus sequence needs control but does not rely on a cached lens ID", async () => {
  const { root } = await load({ owns: ["furnace"] });
  assert.equal(role(root, "rough-focus-5x"), undefined);
  assert.equal(role(root, "autofocus-sequence").disabled, true);
  const status = statusBody();
  status.microscope.objective_id = null;
  const controlled = await load({ status });
  assert.equal(role(controlled.root, "rough-focus-5x"), undefined);
  assert.equal(role(controlled.root, "autofocus-sequence").disabled, false);
});

test("human focus travel setting accepts presets and custom pulses without equipment commands", async () => {
  const { root, calls, notices } = await load();
  assert.equal(role(root, "focus-travel").value, "1000");
  assert.ok(role(root, "focus-travel-preset").children.some(option => option.getAttribute("value") === "20000"));
  assert.match(root.textContent, /Manual travel limit/);
  assert.match(root.textContent, /movement allowed for manual jogs/);
  assert.doesNotMatch(root.textContent, /rough|5× starting point/);
  assert.doesNotMatch(root.textContent, /window side|10000 · away/);
  role(root, "focus-travel-preset").listeners.get("change")({ target: { value: "500" } });
  assert.equal(role(root, "focus-travel").value, "500");
  role(root, "focus-travel-apply").click();
  await flush();
  assert.match(role(root, "focus-travel-current").textContent, /500/);
  role(root, "focus-travel").type("735");
  role(root, "focus-travel-apply").click();
  await flush();
  assert.deepEqual(calls.filter(call => call[0] === "request" && call[2]), [
    ["request", "microscope/focus-travel-limit", { pulses: 500 }],
    ["request", "microscope/focus-travel-limit", { pulses: 735 }],
  ]);
  assert.equal(calls.some(call => call[0] === "relay"), false);
  for (const value of ["0", "-1", "1.5", "2147483648", ""]) {
    role(root, "focus-travel").type(value);
    role(root, "focus-travel-apply").click();
  }
  assert.equal(calls.filter(call => call[2]?.pulses).length, 2);
  assert.match(notices.at(-1)[1], /whole number/);
  const denied = await load({ owns: ["furnace"] });
  assert.equal(role(denied.root, "focus-travel-apply").disabled, true);
});

test("5x search range is separate from manual travel and displays total span", async () => {
  const { root, calls, notices } = await load();
  assert.equal(role(root, "af-range").value, "5000");
  assert.ok(role(root, "af-range-preset").children.some(option => option.getAttribute("value") === "3000"));
  assert.match(role(root, "af-range-help").textContent, /±5000.*10000 total span/);
  assert.match(role(root, "af-saved-ranges").textContent, /5×.*±5000.*10×.*±300.*20×.*±300.*50×.*±300/);
  role(root, "af-range-preset").listeners.get("change")({ target: { value: "1500" } });
  role(root, "af-range-apply").click();
  await flush();
  assert.deepEqual(calls.find(call => call[1] === "microscope/autofocus-settings" && call[2]), ["request", "microscope/autofocus-settings", { five_x_half_range_pulses: 1500 }]);
  assert.equal(role(root, "focus-travel").value, "1000");
  assert.match(role(root, "af-range-help").textContent, /±1500.*3000 total span/);
  for (const value of ["0", "3", "1.5", "1000001", ""]) {
    role(root, "af-range").type(value); role(root, "af-range-apply").click();
  }
  assert.equal(calls.filter(call => call[1] === "microscope/autofocus-settings" && call[2]).length, 1);
  assert.match(notices.at(-1)[1], /4 to 1000000/);
  assert.equal(calls.some(call => call[0] === "relay"), false);
});

test("lens edits survive switches and polls, and Apply changes only the selected lens", async () => {
  const status = statusBody(), { root, calls, logic } = await load({ status });
  const selectLens = id => role(root, "af-range-lens").listeners.get("change")({ target: { value: String(id) } });
  selectLens(1); role(root, "af-range").type("450");
  selectLens(2); role(root, "af-range").type("600");
  status.microscope.autofocus_settings = { five_x_half_range_pulses: 5500, ten_x_half_range_pulses: 320, twenty_x_half_range_pulses: 350, fifty_x_half_range_pulses: 400 };
  await logic._internal.poll();
  assert.equal(role(root, "af-range").value, "600");
  assert.match(role(root, "af-draft-note").textContent, /Unsaved value for 20×/);
  role(root, "af-range-apply").click(); await flush();
  assert.deepEqual(calls.filter(call => call[1] === "microscope/autofocus-settings" && call[2]), [["request", "microscope/autofocus-settings", { twenty_x_half_range_pulses: 600 }]]);
  selectLens(1); assert.equal(role(root, "af-range").value, "450");
  assert.equal(role(root, "af-draft-note").hidden, false);
  selectLens(0); assert.equal(role(root, "af-range").value, "5500");
  selectLens(2); assert.equal(role(root, "af-range").value, "600");
  assert.equal(role(root, "af-draft-note").hidden, true);
  assert.match(role(root, "af-saved-ranges").textContent, /10×.*±320.*20×.*±600.*50×.*±400/);
});

test("an old poll and lagging Console cache cannot overwrite a confirmed settings save", async () => {
  const status = statusBody();
  let delayed = false, delaySettings = false, finishOld, finishSettings, saved = { ...status.microscope.autofocus_settings };
  const { root, logic } = await load({ status, requestOverride: (name, data) => {
    if (name === "status" && delayed) {
      delayed = false; const old = structuredClone(status);
      return new Promise(resolve => { finishOld = () => resolve(old); });
    }
    if (name === "status") return structuredClone(status);
    if (name === "microscope/autofocus-settings") {
      saved = { ...saved, ...data };
      const snapshot = structuredClone(saved);
      if (!data && delaySettings) {
        delaySettings = false;
        return new Promise(resolve => { finishSettings = () => resolve(snapshot); });
      }
      return snapshot;
    }
  } });
  delayed = true;
  const oldPoll = logic._internal.poll();
  role(root, "af-range").type("6100"); role(root, "af-range-apply").click(); await flush();
  finishOld(); await oldPoll;
  assert.equal(role(root, "af-range").value, "6100");
  await logic._internal.poll();
  assert.equal(role(root, "af-range").value, "6100");
  assert.match(role(root, "af-saved-ranges").textContent, /5×.*±6100/);
  delaySettings = true;
  const oldSettings = logic._internal.poll(); await flush();
  assert.equal(typeof finishSettings, "function");
  role(root, "af-range").type("6200"); role(root, "af-range-apply").click(); await flush();
  finishSettings(); await oldSettings;
  assert.equal(role(root, "af-range").value, "6200");
  delayed = true;
  const lateCachedPoll = logic._internal.poll();
  status.microscope.autofocus_settings = structuredClone(saved);
  await logic._internal.poll();
  finishOld(); await lateCachedPoll;
  assert.equal(role(root, "af-range").value, "6200");
});

test("autofocus steps reflect verified results and never turn a scan score into success", async () => {
  const status = statusBody();
  status.microscope.busy = true;
  status.microscope.autofocus_run = { phase: "autofocus", objective_id: 1, stage: "fine", verified: false, completed: [0], score: 123.45, sequence: true, search_half_range_pulses: 750 };
  status.microscope.visual_focus = { travel_used_pulses: 2000, travel_limit_pulses: 12000 };
  status.microscope.objective_id = 1;
  let result = await load({ status });
  assert.match(role(result.root, "af-phase").textContent, /10×.*autofocus.*fine/);
  assert.match(role(result.root, "af-score").textContent, /123.45/);
  assert.match(role(result.root, "af-scan-range").textContent, /±750 pulses.*1500 total span/);
  assert.match(role(result.root, "af-travel").textContent, /Total movement budget.*2000 used.*12000 allowed/);
  assert.match(role(result.root, "af-step-0").textContent, /Verified/);
  assert.match(role(result.root, "af-step-1").textContent, /Running/);
  assert.match(role(result.root, "af-step-2").textContent, /Waiting/);
  assert.equal(role(result.root, "objective-2").disabled, true);
  assert.equal(role(result.root, "autofocus-sequence").disabled, true);
  status.microscope.busy = false;
  status.microscope.autofocus_run.phase = "failed";
  status.microscope.autofocus_run.error = "Sharpness verification failed";
  result = await load({ status });
  assert.match(role(result.root, "af-step-1").textContent, /Failed/);
  assert.match(role(result.root, "af-error").textContent, /Sharpness verification failed/);
  status.microscope.autofocus_run = { phase: "complete", objective_id: 1, verified: true, completed: [0, 1] };
  result = await load({ status });
  assert.equal(role(result.root, "objective-2").disabled, false);
  assert.equal(role(result.root, "objective-3").disabled, false);
});

test("a furnace fault shows Acknowledge, which is sent once after a confirmation", async () => {
  const status = statusBody();
  status.furnace.locked = true;
  status.furnace.fault = { code: "x", message: "Saved fault requires acknowledgement" };
  const { root, calls } = await load({ status });
  assert.equal(role(root, "acknowledge").hidden, false);
  role(root, "acknowledge").click();
  role(root, "confirm-ack").click();
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.deepEqual(calls.filter(call => call[0] === "relay"), [["relay", "furnace", "acknowledge", {}]]);
  const healthy = await load();
  assert.equal(role(healthy.root, "acknowledge").hidden, true);
});

test("a slow step or end gas shows a warning line", async () => {
  const status = statusBody();
  status.furnace.sequence = { ...status.furnace.sequence, running: true, phase: "ramping", current_index: 0,
    warning: { code: "step_slow", step_index: 0, target_c: 300, minutes: 30, message: "x" } };
  const { root } = await load({ status });
  assert.equal(role(root, "seq-warning").hidden, false);
  assert.equal(role(root, "seq-warning").className, "pr-alert");
  assert.match(role(root, "seq-warning").textContent, /Step 1 has not reached 300 °C after 30 min/);
  status.furnace.sequence.warning = { code: "end_gas_slow", end_gas_until_c: 40, hours: 12 };
  status.furnace.sequence.phase = "cooling";
  const cooling = await load({ status });
  assert.match(role(cooling.root, "seq-warning").textContent, /above 40 °C after 12 h/);
  const healthy = await load();
  assert.equal(role(healthy.root, "seq-warning").hidden, true);
});

test("a failed microscope command shows its reason until the next command", async () => {
  const status = statusBody();
  status.microscope.last_command = { action: "select_objective", result: "failed", message: "Objective identification failed: black_frame" };
  const { root } = await load({ status });
  const note = role(root, "scope-note");
  assert.equal(note.hidden, false);
  assert.equal(note.textContent, "select_objective failed: Objective identification failed: black_frame");
  assert.equal(role(root, "objective-1").disabled, false);
  status.microscope.last_command = { action: "select_objective", result: "ok", message: "" };
  const healthy = await load({ status });
  assert.equal(role(healthy.root, "scope-note").hidden, true);
});

test("Clear message hides a failed command across polls without changing device state or sending commands", async () => {
  const status = statusBody();
  status.microscope.last_command = { id: "failed-1", action: "select_objective", result: "failed", message: "Marker not found" };
  const { root, calls, logic, setLang } = await load({ status });
  const before = structuredClone(status), count = calls.length;
  assert.equal(role(root, "scope-note-dismiss").textContent, "Clear message");
  role(root, "scope-note-dismiss").click();
  assert.equal(calls.length, count);
  assert.deepEqual(status, before);
  assert.equal(role(root, "scope-note").hidden, true);
  assert.equal(role(root, "objective-1").disabled, false);
  await logic._internal.poll();
  setLang("zh");
  assert.equal(role(root, "scope-note").hidden, true);
  assert.equal(role(root, "scope-note-dismiss").textContent, "清除消息");
  status.microscope.last_command.id = "failed-2";
  await logic._internal.poll();
  assert.equal(role(root, "scope-note").hidden, false);
  role(root, "scope-note-dismiss").click();
  role(root, "objective-1").click();
  await flush();
  assert.deepEqual(calls.filter(call => call[0] === "relay"), [["relay", "microscope", "select_objective", { id: 1 }]]);
});

test("autofocus and recording errors stay cleared across polls but show new failures", async () => {
  const status = statusBody();
  status.microscope.last_command = { id: "af-1", action: "autofocus", result: "failed", message: "No sharp image" };
  status.microscope.autofocus_run = { phase: "failed", objective_id: 0, error: "No sharp image" };
  status.microscope.recording = { id: "rec-1", status: "failed", frame_count: 10, error: "Camera stream ended" };
  const { root, logic, calls } = await load({ status });
  const count = calls.length, before = structuredClone(status);
  for (const name of ["af-error", "rec-error"]) role(root, name + "-dismiss").click();
  assert.equal(calls.length, count);
  assert.deepEqual(status, before);
  status.microscope.recording.frame_count = 11;
  await logic._internal.poll();
  for (const name of ["af-error", "rec-error"]) assert.equal(role(root, name).hidden, true);
  assert.match(role(root, "af-step-0").textContent, /Failed/);
  assert.equal(role(root, "af-local").disabled, false);
  assert.equal(role(root, "record").disabled, false);
  status.microscope.last_command.id = "af-2";
  status.microscope.recording.id = "rec-2";
  await logic._internal.poll();
  for (const name of ["af-error", "rec-error"]) {
    assert.equal(role(root, name).hidden, false);
    role(root, name + "-dismiss").click();
  }
  status.microscope.autofocus_run.error = status.microscope.recording.error = null;
  await logic._internal.poll();
  status.microscope.autofocus_run.error = "No sharp image";
  status.microscope.recording.error = "Camera stream ended";
  await logic._internal.poll();
  for (const name of ["af-error", "rec-error"]) assert.equal(role(root, name).hidden, false);
});

test("clearing fault details keeps locks, fault indicators, recovery and Stop available", async () => {
  const status = statusBody();
  status.furnace.locked = status.microscope.locked = true;
  status.furnace.fault = { code: "recovery", message: "Saved fault requires acknowledgement" };
  status.microscope.fault = { code: "motor", message: "Motor is unavailable" };
  const { root, calls, logic } = await load({ status });
  const count = calls.length, before = structuredClone(status);
  role(root, "furnace-note-dismiss").click();
  role(root, "scope-note-dismiss").click();
  assert.equal(calls.length, count);
  assert.deepEqual(status, before);
  await logic._internal.poll();
  assert.equal(role(root, "furnace-note").textContent, "Fault");
  assert.equal(role(root, "scope-note").textContent, "Fault. Only Stop is allowed.");
  assert.equal(role(root, "acknowledge").hidden, false);
  assert.equal(role(root, "acknowledge").disabled, false);
  assert.equal(role(root, "apply").disabled, true);
  assert.equal(role(root, "objective-1").disabled, true);
  assert.equal(role(root, "stop-furnace").disabled, false);
  assert.equal(role(root, "stop-microscope").disabled, false);
  status.furnace.fault.message = "A different furnace fault";
  await logic._internal.poll();
  assert.match(role(root, "furnace-note").textContent, /different furnace fault/);
});

test("clearing a message does not release busy or ownership guards, and missing status is not recovery", async () => {
  const status = statusBody();
  status.microscope.busy = true;
  status.microscope.last_command = { id: "failed-1", action: "autofocus", result: "failed", message: "No sharp image" };
  let missing = false;
  const { root, logic, calls } = await load({ status, owns: [], requestOverride: name => name === "status" && missing ? null : undefined });
  const count = calls.length;
  role(root, "scope-note-dismiss").click();
  assert.equal(calls.length, count);
  assert.equal(role(root, "objective-1").disabled, true);
  assert.equal(role(root, "stop-microscope").disabled, false);
  missing = true; await logic._internal.poll();
  missing = false; await logic._internal.poll();
  assert.equal(role(root, "scope-note").hidden, true);
  assert.equal(status.microscope.busy, true);
});

test("Furnace uses one large microscope stream and suspends it for encoder calibration", async () => {
  const views = [], tile = new Element("figure");
  let stops = 0;
  tile.labCameras = { stop: () => { stops++; } };
  const cameras = { tile: (view, options) => { views.push([view, options.large]); return tile; } };
  const { root, setLang } = await load({ cameras });
  const panes = walk(root).filter(node => node.className === "pr-pane");
  assert.deepEqual(panes.map(node => node.getAttribute("data-view")), ["microscope"]);
  assert.equal(role(root, "view-camera3"), undefined);
  role(root, "scope-tab-calibration").click();
  assert.equal(stops, 1);
  role(root, "scope-tab-operate").click();
  setLang("zh");
  assert.deepEqual(views, [["microscope", true]]);
  assert.ok(walk(role(root, "scope-operate")).includes(tile));
});

function overlayCameras() {
  const tile = new Element("figure"), stage = new Element("div");
  tile.append(stage);
  tile.labCameras = { stage, stop: () => {} };
  return { tile: (_view, options) => { tile.append(...(options.buttons || [])); return tile; } };
}

function memoryStorage(values = {}) {
  return { values, getItem: key => values[key] ?? null, setItem: (key, value) => { values[key] = String(value); } };
}

test("the temperature overlay is off by default and its button shows the last 30 minutes of PV and SV", async () => {
  const storage = memoryStorage();
  const status = statusBody({ now: 10_000, history: [[10_000 - 3000, 20, 0], [10_000 - 1800, 100, 300], [10_000, 250, 300]] });
  status.furnace.pv = 250; status.furnace.sv = 300;
  const { root, setLang } = await load({ cameras: overlayCameras(), storage, status });
  const overlay = role(root, "temperature-overlay");
  const toggle = role(root, "temperature-overlay-toggle");
  assert.match(overlay.getAttribute("class"), /pr-off/);
  assert.equal(toggle.getAttribute("aria-pressed"), "false");
  toggle.click();
  assert.equal(storage.values["lab-process-temperature-overlay"], "1");
  assert.equal(toggle.getAttribute("aria-pressed"), "true");
  assert.doesNotMatch(overlay.getAttribute("class"), /pr-off/);
  assert.match(overlay.textContent, /PV 250\.0 °C/);
  assert.match(overlay.textContent, /SV 300\.0 °C/);
  // The row older than 30 minutes is not drawn; the window starts at the left edge.
  const pv = walk(overlay).find(node => node.getAttribute("class") === "pr-overlay-pv");
  assert.equal(pv.getAttribute("points"), "12.0,101.7 288.0,86.2");
  setLang("zh");
  assert.equal(toggle.textContent, "温度");
  assert.match(overlay.textContent, /−30 分钟/);
  toggle.click();
  assert.equal(storage.values["lab-process-temperature-overlay"], "0");
  assert.match(overlay.getAttribute("class"), /pr-off/);
});

test("the temperature overlay stays on after a reload when it was on", async () => {
  const { root } = await load({ cameras: overlayCameras(), storage: memoryStorage({ "lab-process-temperature-overlay": "1" }) });
  assert.doesNotMatch(role(root, "temperature-overlay").getAttribute("class"), /pr-off/);
  assert.equal(role(root, "temperature-overlay-toggle").getAttribute("aria-pressed"), "true");
});

test("the microscope preview shows an offline placeholder without LabCameras", async () => {
  const { root } = await load();
  assert.ok(walk(root).some(node => node.className === "pr-view pr-offline"));
});

test("the language switch rebuilds the workspace in Chinese", async () => {
  const { root, setLang } = await load();
  setLang("zh");
  assert.match(root.textContent, /炉子 · AI-808/);
  assert.equal(role(root, "stop-furnace").textContent, "停止加热和气体");
});

test("the stabilization toggle relays set_stabilization once", async () => {
  const { root, calls } = await load();
  role(root, "stabilization").click();
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.deepEqual(calls.filter(call => call[0] === "relay" && call[2] === "set_stabilization"), [["relay", "microscope", "set_stabilization", { enabled: true }]]);
});

test("encoder reference blocks lens selection and autofocus but not raw focus jog", async () => {
  const status = statusBody();
  status.microscope.turret_encoder = { ready: false, referenced: false, healthy: true };
  const { root, calls } = await load({ status });
  for (const name of ["objective-0", "objective-3", "af-local", "autofocus-sequence", "nudge-up-1"]) assert.equal(role(root, name).disabled, true);
  assert.equal(role(root, "jog-up").disabled, false);
  assert.match(role(root, "profile-note").textContent, /Align 5× by hand/);
  role(root, "jog-up").click(); await flush();
  assert.ok(calls.some(call => call[0] === "relay" && call[2] === "focus_move"));
});
