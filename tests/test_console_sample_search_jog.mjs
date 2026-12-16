import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
const require = createRequire(import.meta.url);
const jog = require("../src/orchestrator/web/static/console/sample-search-jog.js");
const flush = async () => { await Promise.resolve(); await Promise.resolve(); };
function target() {
  const listeners = new Map();
  return { addEventListener(name, fn) { listeners.set(name, fn); },
    removeEventListener(name) { listeners.delete(name); },
    fire(name, event = {}) { listeners.get(name)?.(event); }, listeners };
}
function rig() {
  let owns = true, time = 10000, subscription, resolveHold;
  const calls = [], changes = [], errors = [], timers = new Map();
  let next = 1, response = () => Promise.resolve({ outcome: "accepted" });
  const env = Object.assign(target(), { Date: { now: () => time }, document: Object.assign(target(), { visibilityState: "visible", hasFocus: () => true }),
    setInterval(fn, ms) { assert.equal(ms, 150); const id = next++; timers.set(id, fn); return id; },
    clearInterval(id) { timers.delete(id); }, crypto: { getRandomValues(bytes) { return bytes.fill(next++); } } });
  const stage = { connected: true, closed_loop: true, telemetry_streaming: true, _receivedAt: time,
    limits: { min_speed: 0.01, speed: 0.5 }, motors: ["top", "bottom"].map(id => ({ id, mode: "idle", direction: "cw", fault: "none", calibration: "none", motion_ready: true, encoder: "ok", telemetry_age_ms: 0, max_speed: id === "top" ? 0.2 : 0.4 })) };
  const api = { owns: () => owns, onState(fn) { subscription = fn; return () => { subscription = null; }; },
    consoleRequest(path, body, options) { calls.push({ path, body, options }); return path.endsWith("hold") ? response() : Promise.resolve({ outcome: "accepted" }); } };
  const control = jog.create({ api, getStage: () => stage, onChange: value => changes.push(value), onError: value => errors.push(value), env });
  return { control, stage, env, calls, timers, changes, errors,
    tick() { [...timers.values()].forEach(fn => fn()); },
    loseControl() { owns = false; subscription?.(); },
    advance(ms) { time += ms; },
    fail() { response = () => Promise.reject(new Error("offline")); },
    block() { response = () => new Promise(resolve => { resolveHold = resolve; }); },
    resolve() { resolveHold?.({ outcome: "accepted" }); } };
}
const down = () => ({ button: 0, pointerId: 4, preventDefault() {}, currentTarget: { setPointerCapture() {}, releasePointerCapture() {} } });

test("XY directions and per-axis rate limits use existing Motion contracts", async () => {
  const r = rig();
  assert.deepEqual(jog.DIRECTIONS.right, ["x", "ccw"]);
  assert.deepEqual(r.control.limits("x"), { min: 0.01, max: 0.2 });
  for (const speed of ["", "1e-1", 0, -1, 0.201, Infinity]) assert.equal(r.control.start("x", "cw", speed, down()), false);
  assert.equal(r.control.start("insert", "cw", 0.1, down()), false);
  assert.equal(r.control.start("x", "cw", 0.1, down()), true);
  assert.equal(r.control.start("y", "cw", 0.1, down()), false);
  assert.equal(r.calls[0].path, "/api/console/ws/motion/stage/hold");
  assert.deepEqual({ ...r.calls[0].body, id: "hold" }, { id: "hold", motor: "top", direction: "cw", speed: 0.1 });
  assert.equal(r.calls[0].options.socket, true);
  await flush(); r.tick(); await flush();
  assert.equal(r.calls[1].body.id, r.calls[0].body.id);
  r.control.stop(); await flush();
  assert.equal(r.calls.at(-1).path, "/api/console/ws/motion/stage/release");
  assert.deepEqual(r.calls.at(-1).body, { id: r.calls[0].body.id });
  assert.equal(r.timers.size, 0);
});

for (const reason of ["pointerup", "pointercancel", "lostpointercapture", "blur", "hidden", "workspace", "control", "destroy"]) {
  test(`hold releases once on ${reason}`, async () => {
    const r = rig(); r.control.start("y", "ccw", 0.1, down());
    if (reason === "hidden") { r.env.document.visibilityState = "hidden"; r.env.document.fire("visibilitychange"); }
    else if (reason === "workspace") r.control.setVisible(false);
    else if (reason === "control") r.loseControl();
    else if (reason === "destroy") r.control.destroy();
    else r.env.fire(reason, { pointerId: 4 });
    r.control.stop(); r.tick(); await flush();
    assert.equal(r.control.active, null);
    assert.equal(r.calls.filter(call => call.path.endsWith("release")).length, 1);
    assert.equal(r.calls.filter(call => call.path.endsWith("hold")).length, 1);
  });
}

test("other pointer cannot release the held button; stale telemetry ends refresh", async () => {
  const r = rig(); r.control.start("x", "cw", 0.1, down());
  r.env.fire("pointerup", { pointerId: 9 }); assert.ok(r.control.active);
  r.advance(1001); r.tick(); await flush();
  assert.equal(r.control.active, null);
  assert.equal(r.control.start("x", "cw", 0.1, down()), false);
});

test("failed hold releases; pending requests stay bounded and late acceptance cannot restart", async () => {
  const r = rig(); r.fail(); r.control.start("x", "cw", 0.1, down()); await flush();
  assert.equal(r.control.active, null); assert.equal(r.errors[0], "offline");
  const pending = rig(); pending.block(); pending.control.start("x", "cw", 0.1, down());
  pending.tick(); pending.tick(); pending.tick();
  assert.equal(pending.calls.length, 2);
  pending.control.stop(); pending.resolve(); await flush(); pending.tick();
  assert.equal(pending.calls.filter(call => call.path.endsWith("hold")).length, 2);
  assert.equal(pending.control.active, null);
});

test("destroy detaches lifecycle listeners and prohibits reuse", () => {
  const r = rig(); r.control.destroy();
  assert.equal(r.env.listeners.size, 0); assert.equal(r.env.document.listeners.size, 0);
  assert.equal(r.control.start("x", "cw", 0.1, down()), false);
});


test("admission is per axis and a lowered active-axis speed limit releases", async () => {
  const r = rig(); r.stage.motors[1].motion_ready = false;
  assert.equal(r.control.start("y", "cw", 0.1, down()), false);
  assert.equal(r.control.start("x", "cw", 0.1, down()), true);
  r.stage.motors[0].max_speed = 0.05; r.control.update(); await flush();
  assert.equal(r.control.active, null);
  assert.equal(r.calls.at(-1).path, "/api/console/ws/motion/stage/release");
});


test("own continuous telemetry does not revoke start-only motion readiness", async () => {
  const r = rig(); r.control.start("x", "cw", 0.1, down()); await flush();
  Object.assign(r.stage.motors[0], { mode: "continuous", motion_ready: false, available: false });
  r.stage.motors[1].motion_ready = false;
  r.control.update(); r.tick(); await flush();
  assert.ok(r.control.active);
  assert.equal(r.calls.filter(call => call.path.endsWith("hold")).length, 2);
  r.control.stop(); await flush();
});

test("Motion's compact state keeps a held move running without a direction field", async () => {
  const r = rig();
  for (const motor of r.stage.motors) delete motor.direction;
  assert.equal(r.control.start("x", "ccw", 0.1, down()), true);
  await flush();
  Object.assign(r.stage.motors[0], { mode: "continuous", motion_ready: false, available: false });
  for (let index = 0; index < 6; index++) {
    r.advance(150);
    r.control.update(); r.tick(); await flush();
  }
  assert.deepEqual(r.control.active, { axis: "x", direction: "ccw", speed: 0.1 });
  assert.equal(r.calls.filter(call => call.path.endsWith("hold")).length, 7);
  assert.equal(new Set(r.calls.map(call => call.body.id)).size, 1);
  r.env.fire("pointerup", { pointerId: 4 }); await flush();
  assert.equal(r.control.active, null);
  assert.equal(r.calls.filter(call => call.path.endsWith("release")).length, 1);
});

for (const cause of ["axis fault", "other axis moves", "other axis calibrates", "own discrete move", "own calibration", "wrong direction"]) {
  test(`continuation releases on ${cause}`, async () => {
    const r = rig(); r.control.start("x", "cw", 0.1, down()); await flush();
    Object.assign(r.stage.motors[0], { mode: "continuous", motion_ready: false });
    if (cause === "axis fault") r.stage.motors[0].fault = "encoder_stale";
    if (cause === "other axis moves") r.stage.motors[1].mode = "moving";
    if (cause === "other axis calibrates") r.stage.motors[1].calibration = "center";
    if (cause === "own discrete move") r.stage.motors[0].mode = "moving";
    if (cause === "own calibration") r.stage.motors[0].calibration = "lower";
    if (cause === "wrong direction") r.stage.motors[0].direction = "ccw";
    r.control.update(); r.tick(); await flush();
    assert.equal(r.control.active, null);
    assert.equal(r.calls.filter(call => call.path.endsWith("hold")).length, 1);
    assert.equal(r.calls.at(-1).path, "/api/console/ws/motion/stage/release");
  });
}
