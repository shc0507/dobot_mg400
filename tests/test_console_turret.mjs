import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const turret = require("../src/orchestrator/web/static/console/turret.js");

class Element {
  constructor(tag) { this.tagName = tag; this.children = []; this.attributes = {}; this.listeners = {}; this.hidden = false; this.disabled = false; this.value = ""; this.ownText = ""; }
  set textContent(value) { this.ownText = String(value); this.children = []; }
  get textContent() { return this.ownText + this.children.map(child => child.textContent).join(""); }
  set innerHTML(_) { throw new Error("Profile data must not be parsed as HTML."); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; this.ownText = ""; }
  setAttribute(key, value) { this.attributes[key] = String(value); }
  getAttribute(key) { return this.attributes[key] ?? null; }
  removeAttribute(key) { delete this.attributes[key]; }
  addEventListener(name, listener) { this.listeners[name] = listener; }
  click() { if (!this.disabled) return this.listeners.click?.({ target: this }); }
  change(value) { if (!this.disabled) { this.value = value; return this.listeners.change?.({ target: this }); } }
  type(value) { this.value = value; this.listeners.input?.({ target: this }); }
  focus() {}
}

function el(tag, props = {}, ...children) {
  const node = new Element(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (["hidden", "disabled"].includes(key)) node[key] = Boolean(value);
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) if (child !== undefined && child !== null && child !== false) node.append(typeof child === "string" ? Object.assign(new Element("text"), { ownText: child }) : child);
  return node;
}
function walk(node) { return [node, ...node.children.flatMap(walk)]; }
function role(ui, name) { return [...walk(ui.element), ...walk(ui.profileSelector), ...walk(ui.operationReference)].find(node => node.getAttribute("data-role") === "turret-" + name); }
const flush = () => new Promise(resolve => setImmediate(resolve));
const cap = (rotations = 0) => ({ rotations, raw_counts: 100, reference_revision: 2, recorded_at: "2026-12-11T00:00:00Z" });
const profile = (positions = {}) => ({ schema_version: 7, simulated: true, alignment: "encoder_rotations", sensor: "AS5600", profile_id: "a".repeat(32), name: "Bench turret", positions });
const state = (overrides = {}) => ({ session: { active: false, mine: false }, draft: null, profiles: [], selected_profile: null,
  encoder: { available: true, healthy: true, referenced: true, ready: true, position_rotations: 0.25, raw_counts: 1024, reference_revision: 2, boot_id: "boot-1" }, ...overrides });

function setup(initial = state(), { owns = true, request, today = () => new Date() } = {}) {
  let response = initial, lang = "en", interval = null, stops = 0;
  const calls = [], notices = [], revoked = [], languageListeners = [];
  const api = {
    el, lang: () => lang, owns: () => owns, notify: (...args) => notices.push(args), onLanguage: fn => languageListeners.push(fn), onState() {},
    request: async (...args) => { calls.push(args); return request ? request(...args) : response; },
  };
  const global = {
    Date: class extends Date { constructor() { super(today().getTime()); } },
    setInterval: fn => { interval = fn; return 1; }, clearInterval: () => { interval = null; }, setTimeout: fn => fn(),
    Blob, URL: { createObjectURL: () => "blob:profile", revokeObjectURL: url => revoked.push(url) },
    LabCameras: { tile: name => { assert.ok(["camera3", "microscope"].includes(name)); const node = el("div", { "data-camera": name }); node.labCameras = { stop: () => { stops++; } }; return node; } },
  };
  const ui = turret.create(api, global);
  ui._test.applyState(initial);
  return { ui, calls, notices, revoked, setResponse: value => { response = value; }, interval: () => interval, stops: () => stops,
    lang: value => { lang = value; languageListeners.forEach(fn => fn()); } };
}

test("Start sends only begin and requires microscope control except in demo", async () => {
  const denied = setup(state(), { owns: false });
  assert.equal(role(denied.ui, "start").disabled, true);
  const demo = setup(state({ demo: true }), { owns: false });
  role(demo.ui, "name").type("My turret");
  assert.equal(role(demo.ui, "start").disabled, false);
  await role(demo.ui, "start").click();
  assert.deepEqual(demo.calls.map(call => call.slice(0, 2)), [["turret/begin", { name: "My turret", new: true }]]);
});

test("new profiles use a local date, keep typed names across refreshes, and refresh the date on New", async () => {
  let today = new Date(2026, 11, 1, 23, 59);
  const { ui, calls, lang } = setup(state(), { today: () => today });
  assert.equal(role(ui, "name").value, "Turret Calibration 2026-12-01");
  today = new Date(2026, 11, 2, 0, 1);
  ui._test.applyState(state());
  assert.equal(role(ui, "name").value, "Turret Calibration 2026-12-01");
  role(ui, "name").type("My manual calibration");
  ui._test.applyState(state({ camera: { dimensions: [1280, 720] } }));
  lang("zh");

  assert.equal(role(ui, "name").value, "My manual calibration");
  await role(ui, "new").click();
  assert.equal(role(ui, "name").value, "Turret Calibration 2026-12-02");
  await role(ui, "start").click();
  assert.deepEqual(calls.map(call => call.slice(0, 2)), [["turret/begin", { name: "Turret Calibration 2026-12-02", new: true }]]);
});

test("date-based names avoid saved same-day names when first shown and on New", async () => {
  const base = "Turret Calibration 2026-12-01";
  const value = state({ profiles: [base, base + " (2)", "Turret Calibration 2026-11-30"].map((name, index) => ({ profile_id: String(index).repeat(32), name })) });
  const { ui } = setup(value, { today: () => new Date(2026, 11, 1, 23, 59) });
  assert.equal(role(ui, "name").value, base + " (3)");
  ui._test.applyState({ ...value, profiles: [...value.profiles, { profile_id: "f".repeat(32), name: base + " (3)" }] });
  await role(ui, "new").click();
  assert.equal(role(ui, "name").value, base + " (4)");
});

test("a rejected record preserves prior positions and leaves an inline error", async () => {
  const before = profile({ 0: cap() });
  const { ui } = setup(state({ session: { active: true, mine: true }, draft: before }), { request: async () => { throw new Error("Objective marker 0 is missing."); } });
  await role(ui, "record-2").click();
  assert.equal(ui._test.state().draft, before);
  assert.equal(role(ui, "progress").textContent, "1 of 4 positions recorded");
  assert.match(role(ui, "error").textContent, /Objective marker 0 is missing/);
  assert.equal(role(ui, "error").hidden, false);
});

test("finish retains positions, then Save & use saves and selects without recorded focus", async () => {
  const complete = { ...profile(Object.fromEntries([0, 1, 2, 3].map(id => [id, cap()]))), focus_position: null };
  const catalog = [{ profile_id: complete.profile_id, name: complete.name, complete: true, ready: true }];
  let value = state({ session: { active: true, mine: true }, draft: complete });
  const { ui, calls } = setup(value, { request: async (path, data) => {
    if (path === "turret/finish") value = { ...value, session: { active: false, mine: false } };
    if (path === "turret/save") value = { ...value, profiles: catalog, draft: { ...complete, name: data.name } };
    if (path === "turret/select") value = { ...value, selected_profile: data.id };
    return value;
  } });
  assert.equal(role(ui, "save").disabled, true);
  await role(ui, "finish").click();
  assert.equal(role(ui, "save").disabled, false);
  assert.equal(role(ui, "save").textContent, "Save & use");
  await role(ui, "save").click();
  assert.deepEqual(calls.map(call => call.slice(0, 2)), [["turret/finish", {}], ["turret/save", { name: "Bench turret" }], ["turret/select", { id: complete.profile_id }]]);
  assert.equal(role(ui, "select-" + complete.profile_id).textContent, "Selected");
  assert.equal(role(ui, "profile-select").value, complete.profile_id);
  assert.equal(role(ui, "draft-state").textContent, "Saved");
});

test("partial Save profile saves without selecting or moving a lens", async () => {
  const draft = profile({ 0: cap() });
  const { ui, calls, notices } = setup(state({ draft }), { request: async () => state({ draft, profiles: [{ ...draft, complete: false }] }) });
  assert.equal(role(ui, "save").textContent, "Save profile");
  assert.equal(await role(ui, "save").click(), true);
  assert.deepEqual(calls.map(call => call.slice(0, 2)), [["turret/save", { name: draft.name }]]);
  assert.deepEqual(notices, [["Calibration profile saved.", "info"]]);
});

test("Save & use retains the saved profile and prior selection when activation fails", async () => {
  const draft = profile(Object.fromEntries([0, 1, 2, 3].map(id => [id, cap()])));
  const old = { profile_id: "b".repeat(32), name: "Old profile", complete: true, ready: true };
  const saved = state({ draft, profiles: [old, { ...draft, complete: true, ready: true }], selected_profile: old.profile_id });
  let finishSave, finishSelect;
  const { ui, calls, notices } = setup(state({ draft, profiles: [old], selected_profile: old.profile_id }), {
    request: path => path === "turret/save" ? new Promise(resolve => { finishSave = resolve; }) : new Promise((_, reject) => { finishSelect = reject; }),
  });
  const pending = role(ui, "save").click();
  assert.equal(role(ui, "profile-select").disabled, true);
  assert.equal(calls.length, 1);
  finishSave(saved);
  await flush();
  assert.equal(role(ui, "profile-select").disabled, true);
  assert.deepEqual(calls[1].slice(0, 2), ["turret/select", { id: draft.profile_id }]);
  finishSelect(new Error("Microscope is busy."));
  assert.equal(await pending, false);
  assert.equal(ui._test.state().profiles.length, 2);
  assert.equal(role(ui, "draft-state").textContent, "Saved");
  assert.equal(role(ui, "profile-select").value, old.profile_id);
  assert.equal(role(ui, "profile-select").disabled, false);
  assert.match(role(ui, "error").textContent, /Profile saved, but not selected: Microscope is busy/);
  assert.match(role(ui, "profile-error").textContent, /Profile saved, but not selected/);
  assert.deepEqual(notices, []);
});

test("Save & use does not select when saving fails", async () => {
  const draft = profile(Object.fromEntries([0, 1, 2, 3].map(id => [id, cap()])));
  const { ui, calls, notices } = setup(state({ draft }), { request: async () => { throw new Error("Could not save profile."); } });
  assert.equal(await role(ui, "save").click(), false);
  assert.deepEqual(calls.map(call => call.slice(0, 2)), [["turret/save", { name: draft.name }]]);
  assert.equal(ui._test.state().draft, draft);
  assert.match(role(ui, "error").textContent, /Could not save profile/);
  assert.doesNotMatch(role(ui, "error").textContent, /saved, but not selected/);
  assert.deepEqual(notices, []);
});

test("lens calibration lists complete profiles and follows selected poll metadata", async () => {
  const first = { profile_id: "a".repeat(32), name: "Bench turret", complete: true, ready: true };
  const second = { profile_id: "b".repeat(32), name: "Other turret", complete: true, ready: true };
  const partial = { profile_id: "c".repeat(32), name: "Partial", complete: false };
  let value = state({ profiles: [first, second, partial], selected_profile: first.profile_id });
  const { ui, calls, lang } = setup(value, { request: async (path, data) => {
    assert.equal(path, "turret/select");
    return value = { ...value, selected_profile: data.id };
  } });
  assert.equal(role(ui, "profile-select").getAttribute("aria-label"), "Lens calibration");
  assert.deepEqual(role(ui, "profile-select").children.map(option => option.textContent), ["Bench turret", "Other turret"]);
  assert.equal(role(ui, "profile-select").value, first.profile_id);
  await role(ui, "profile-select").change(second.profile_id);
  assert.deepEqual(calls.map(call => call.slice(0, 2)), [["turret/select", { id: second.profile_id }]]);
  assert.equal(role(ui, "profile-select").value, second.profile_id);
  ui._test.applyState({ ...value, selected_profile: first.profile_id });
  assert.equal(role(ui, "profile-select").value, first.profile_id);
  lang("zh");
  assert.equal(role(ui, "profile-select").getAttribute("aria-label"), "物镜校准");
  assert.equal(role(ui, "profile-select").value, first.profile_id);
  assert.equal(calls.length, 1);
});

test("lens calibration restores the prior selection on rejection and ignores unconfirmed selection", async () => {
  const first = { profile_id: "a".repeat(32), name: "First", complete: true, ready: true };
  const second = { profile_id: "b".repeat(32), name: "Second", complete: true, ready: true };
  const before = state({ profiles: [first, second], selected_profile: first.profile_id });
  for (const request of [async () => { throw new Error("Selection refused."); }, async () => before]) {
    const { ui } = setup(before, { request });
    assert.equal(await role(ui, "profile-select").change(second.profile_id), false);
    assert.equal(role(ui, "profile-select").value, first.profile_id);
    assert.equal(ui._test.state().selected_profile, first.profile_id);
    assert.equal(role(ui, "profile-error").hidden, false);
  }
});

test("lens calibration requires control and waits for requests, motion and sessions", async () => {
  const item = { profile_id: "a".repeat(32), name: "Profile", complete: true, ready: true };
  const value = state({ profiles: [item] });
  const denied = setup(value, { owns: false });
  assert.equal(role(denied.ui, "profile-select").disabled, true);
  assert.equal(role(denied.ui, "select-" + item.profile_id).disabled, true);
  const demo = setup({ ...value, demo: true }, { owns: false });
  assert.equal(role(demo.ui, "profile-select").disabled, false);
  let finish;
  const { ui } = setup(value, { request: () => new Promise(resolve => { finish = resolve; }) });
  assert.equal(role(ui, "profile-select").children[0].textContent, "No profile selected");
  ui.setMicroscopeBusy(true);
  assert.equal(role(ui, "profile-select").disabled, true);
  ui.setMicroscopeBusy(false);
  const pending = role(ui, "profile-select").change(item.profile_id);
  assert.equal(role(ui, "profile-select").disabled, true);
  finish({ ...value, selected_profile: item.profile_id });
  await pending;
  assert.equal(role(ui, "profile-select").disabled, false);
  ui._test.applyState({ ...value, session: { active: true, mine: true } });
  assert.equal(role(ui, "profile-select").disabled, true);
});

test("a missing selected profile is shown as unavailable without a fallback selection", () => {
  const id = "a".repeat(32);
  const { ui, calls } = setup(state({ selected_profile: id }));
  assert.equal(role(ui, "profile-select").value, id);
  assert.equal(role(ui, "profile-select").children[0].textContent, "Selected profile unavailable");
  assert.equal(role(ui, "profile-select").children[0].disabled, true);
  assert.deepEqual(calls, []);
});

test("resuming a draft preserves positions; New profile starts a fresh draft", async () => {
  const { ui, calls } = setup(state({ draft: profile({ 0: cap() }) }));
  await role(ui, "start").click();
  assert.deepEqual(calls[0].slice(0, 2), ["turret/begin", {}]);
  await role(ui, "new").click();
  assert.equal(role(ui, "progress").textContent, "0 of 4 positions recorded");
  role(ui, "name").type("New turret");
  await role(ui, "start").click();
  assert.deepEqual(calls[1].slice(0, 2), ["turret/begin", { name: "New turret", new: true }]);
});

test("upload rejects oversized, malformed and invalid profiles without clearing positions", async () => {
  const before = profile({ 0: cap() });
  const { ui, calls } = setup(state({ draft: before }), { request: async () => { throw new Error("Unsupported schema_version."); } });
  const file = (contents, size = contents.length) => ({ size, text: async () => contents });
  const upload = item => ui._test.upload({ target: { files: [item] } });
  await upload(file("{}", 2 * 1024 * 1024 + 1));
  assert.match(role(ui, "error").textContent, /2 MiB/);
  await upload(file("broken"));
  assert.match(role(ui, "error").textContent, /valid JSON/);
  assert.equal(calls.length, 0);
  await upload(file('{"schema_version":999}'));
  assert.match(role(ui, "error").textContent, /Unsupported schema_version/);
  assert.equal(ui._test.state().draft, before);
  assert.equal(role(ui, "progress").textContent, "1 of 4 positions recorded");
});

test("profile names are text, and actions use the saved profile ID", async () => {
  const id = "b".repeat(32), name = '<img src=x onerror="alert(1)">';
  const { ui, calls, revoked } = setup(state({ profiles: [{ profile_id: id, name, complete: true, ready: true }] }), {
    request: async path => path.startsWith("turret/profile/") ? profile() : state(),
  });
  assert.match(ui.element.textContent, /<img src=x/);
  await role(ui, "download-" + id).click();
  assert.equal(calls[0][0], "turret/profile/" + id);
  assert.deepEqual(revoked, ["blob:profile"]);
  await role(ui, "select-" + id).click();
  assert.deepEqual(calls[1].slice(0, 2), ["turret/select", { id }]);
});

test("another client's session disables mutations", () => {
  const id = "c".repeat(32);
  const { ui } = setup(state({ session: { active: true, mine: false }, draft: profile(), profiles: [{ profile_id: id, name: "Profile", complete: true, ready: true }] }));
  assert.equal(role(ui, "record-2").disabled, true);
  assert.equal(role(ui, "new").disabled, true);
  assert.equal(role(ui, "upload").disabled, true);
  assert.equal(role(ui, "select-" + id).disabled, true);
  assert.equal(role(ui, "load-" + id).disabled, true);
  assert.equal(role(ui, "delete-" + id).disabled, true);
  assert.match(role(ui, "session-note").textContent, /Another client/);
});

test("an incomplete saved profile loads a draft without selecting it", async () => {
  const id = "d".repeat(32);
  const { ui, calls } = setup(state({ profiles: [{ profile_id: id, name: "Partial", complete: false }] }));
  assert.equal(role(ui, "load-" + id).textContent, "Load for editing");
  assert.equal(role(ui, "select-" + id), undefined);
  await role(ui, "load-" + id).click();
  assert.deepEqual(calls[0].slice(0, 2), ["turret/load", { id }]);
});

test("a saved profile is labeled Saved before it is selected", () => {
  const draft = profile({ 0: cap() });
  const { ui } = setup(state({ draft, profiles: [{ profile_id: draft.profile_id, name: draft.name, complete: false }] }));
  assert.equal(role(ui, "draft-state").textContent, "Saved");
  assert.equal(role(ui, "load-" + draft.profile_id).textContent, "Load for editing");
});

test("every ready profile loads for editing separately from active selection", async () => {
  const first = { ...profile(), complete: true, ready: true };
  const second = { ...first, profile_id: "b".repeat(32), name: "Other profile" };
  let value = state({ profiles: [first, second], selected_profile: first.profile_id });
  const { ui, calls } = setup(value, { request: async (path, data) => {
    assert.equal(path, "turret/load");
    value = { ...value, draft: value.profiles.find(item => item.profile_id === data.id) };
    return value;
  } });
  assert.equal(role(ui, "select-" + first.profile_id).disabled, true);
  assert.equal(role(ui, "select-" + second.profile_id).disabled, false);
  for (const item of [first, second]) {
    assert.equal(role(ui, "load-" + item.profile_id).disabled, false);
    await role(ui, "load-" + item.profile_id).click();
    assert.equal(role(ui, "name").value, item.name);
    assert.equal(ui._test.state().selected_profile, first.profile_id);
  }
  assert.deepEqual(calls.map(call => call.slice(0, 2)), [first, second].map(item => ["turret/load", { id: item.profile_id }]));
});

test("loading for editing and starting wait for ownership, motion, sessions and pending requests", async () => {
  const item = { ...profile(), complete: true, ready: true };
  const value = state({ profiles: [item], selected_profile: item.profile_id });
  const observer = setup(value, { owns: false });
  assert.equal(role(observer.ui, "load-" + item.profile_id).disabled, true);
  const demo = setup({ ...value, demo: true }, { owns: false });
  assert.equal(role(demo.ui, "load-" + item.profile_id).disabled, false);
  let finish;
  const { ui, calls } = setup(value, { request: () => new Promise(resolve => { finish = resolve; }) });
  ui.setMicroscopeBusy(true);
  assert.equal(role(ui, "load-" + item.profile_id).disabled, true);
  assert.equal(role(ui, "start").disabled, true);
  await role(ui, "load-" + item.profile_id).click();
  assert.deepEqual(calls, []);
  ui.setMicroscopeBusy(false);
  const pending = role(ui, "load-" + item.profile_id).click();
  assert.equal(role(ui, "load-" + item.profile_id).disabled, true);
  assert.equal(role(ui, "start").disabled, true);
  finish({ ...value, draft: item });
  await pending;
  assert.equal(role(ui, "load-" + item.profile_id).disabled, false);
  for (const mine of [true, false]) {
    ui._test.applyState({ ...value, session: { active: true, mine } });
    assert.equal(role(ui, "load-" + item.profile_id).disabled, true);
    assert.equal(role(ui, "start").disabled, true);
  }
});

test("selection errors remain visible until backend state clears them", () => {
  const { ui } = setup(state({ selection_error: "The selected profile is missing." }));
  assert.equal(role(ui, "selection-error").hidden, false);
  assert.equal(role(ui, "selection-error").textContent, "The selected profile is missing.");
  assert.equal(role(ui, "profile-error").textContent, "The selected profile is missing.");
  assert.equal(role(ui, "profile-select").children[0].textContent, "Selected profile unavailable");
  ui._test.applyState(state({ selection_error: null }));
  assert.equal(role(ui, "selection-error").hidden, true);
});

test("Clear message dismisses selection errors in both views without changing the selected profile", async () => {
  const value = state({ selected_profile: "missing", selection_error: "The selected profile is missing." });
  const { ui, calls, lang } = setup(value);
  const before = structuredClone(value);
  assert.equal(role(ui, "profile-error-dismiss").textContent, "Clear message");
  await role(ui, "profile-error-dismiss").click();
  assert.deepEqual(calls, []);
  assert.deepEqual(ui._test.state(), before);
  ui._test.applyState(structuredClone(value));
  lang("zh");
  for (const name of ["profile-error", "selection-error"]) assert.equal(role(ui, name).hidden, true);
  assert.equal(role(ui, "profile-error-dismiss").textContent, "清除消息");
  assert.equal(role(ui, "profile-select").value, "missing");
  ui.setMicroscopeBusy(true);
  assert.equal(role(ui, "profile-select").disabled, true);
  ui._test.applyState({ ...value, selection_error: "Another profile is missing." });
  assert.equal(role(ui, "selection-error").hidden, false);
  await role(ui, "selection-error-dismiss").click();
  ui._test.applyState({ ...value, selection_error: null });
  ui._test.applyState(value);
  assert.equal(role(ui, "selection-error").hidden, false);
});

test("a dismissed calibration failure allows another attempt and shows its new failure", async () => {
  const value = state({ session: { active: true, mine: true }, draft: profile({ 0: cap() }) });
  const { ui, calls } = setup(value, { request: async () => { throw new Error("Marker not found"); } });
  await role(ui, "record-2").click();
  assert.match(role(ui, "error").textContent, /Marker not found/);
  const count = calls.length, before = structuredClone(ui._test.state());
  await role(ui, "error-dismiss").click();
  assert.equal(calls.length, count);
  assert.deepEqual(ui._test.state(), before);
  ui._test.applyState(structuredClone(value));
  assert.equal(role(ui, "error").hidden, true);
  assert.equal(role(ui, "record-2").disabled, false);
  await role(ui, "record-2").click();
  assert.equal(role(ui, "error").hidden, false);
  assert.equal(calls.length, count + 1);
});

test("a repeated poll failure remains dismissed until recovery or a different failure", async () => {
  let failure = "Calibration state is unavailable.";
  const value = state();
  const { ui, calls } = setup(value, { request: async () => {
    if (failure) throw new Error(failure);
    return value;
  } });
  ui.show(); await flush();
  await role(ui, "error-dismiss").click();
  await ui.refresh();
  assert.equal(role(ui, "error").hidden, true);
  failure = "Connection closed"; await ui.refresh();
  assert.equal(role(ui, "error").hidden, false);
  await role(ui, "error-dismiss").click();
  failure = ""; await ui.refresh();
  failure = "Connection closed"; await ui.refresh();
  assert.equal(role(ui, "error").hidden, false);
  assert.ok(calls.every(call => call[0] === "turret" && call[1] === undefined));
  ui.hide();
});


test("encoder instructions and all four rows are bilingual without a camera dependency", () => {
  assert.deepEqual(turret.logic.OBJECTIVES, ["5x", "10x", "20x", "50x"]);
  assert.deepEqual(Object.keys(turret.i18n.en).sort(), Object.keys(turret.i18n.zh).sort());
  const { ui, lang, calls } = setup();
  assert.match(ui.element.textContent, /Align 5× by hand and set zero/);
  assert.match(ui.element.textContent, /without moving or powering either motor/);
  assert.ok([0, 1, 2, 3].every(id => role(ui, "record-" + id)));
  assert.equal(walk(ui.element).some(node => node.tagName === "img" || node.getAttribute("data-camera")), false);
  assert.equal(role(ui, "record-0").textContent, "Set 5× zero");
  lang("zh");
  assert.match(ui.element.textContent, /手动对齐 5× 并设为零点/);
  assert.equal(role(ui, "record-0").textContent, "设置 5× 零点");
  assert.deepEqual(calls, []);
});

test("zero and three recordings send only exact manual calibration requests", async () => {
  let value = state({ session: { active: true, mine: true }, draft: profile() });
  const { ui, calls } = setup(value, { request: async (path, data) => {
    const id = path === "turret/zero" ? 0 : data.objective_id;
    value = { ...value, draft: { ...value.draft, positions: { ...value.draft.positions, [id]: cap(id / 4) } } };
    return value;
  } });
  ui.setMicroscopeBusy(true); // A manual calibration session reports the microscope busy.
  assert.equal(role(ui, "record-1").disabled, true);
  for (const id of [0, 2, 3, 1]) {
    await role(ui, "record-" + id).click();
    assert.equal(role(ui, "value-" + id).textContent, `${(id / 4).toFixed(5)} rot`);
  }
  assert.deepEqual(calls.map(call => call.slice(0, 2)), [["turret/zero", {}], ...[2, 3, 1].map(objective_id => ["turret/record", { objective_id }])]);
  assert.equal(role(ui, "finish").disabled, false);
  assert.equal(role(ui, "progress").textContent, "4 of 4 positions recorded");
});

test("operating re-zero preserves the saved draft and selection", async () => {
  const draft = profile({ 0: cap(), 1: cap(0.25), 2: cap(0.5), 3: cap(0.75) });
  let value = state({ draft, profiles: [{ ...draft, complete: true, ready: true }], selected_profile: draft.profile_id });
  value.encoder = { ...value.encoder, referenced: false, ready: false, position_rotations: null, reference_revision: 0, boot_id: "new-boot" };
  const before = structuredClone(draft);
  const { ui, calls } = setup(value, { request: async () => ({ ...value, encoder: { ...value.encoder, referenced: true, ready: true, position_rotations: 0, reference_revision: 1 } }) });
  assert.equal(role(ui, "operation-encoder-reference").textContent, "Set zero after restart");
  assert.equal(role(ui, "operation-zero").disabled, false);
  await role(ui, "operation-zero").click();
  assert.deepEqual(calls.map(call => call.slice(0, 2)), [["turret/zero", {}]]);
  assert.deepEqual(ui._test.state().draft, before);
  assert.equal(ui._test.state().selected_profile, draft.profile_id);
  assert.equal(role(ui, "draft-state").textContent, "Saved");
  assert.equal(role(ui, "operation-encoder-reference").textContent, "Set for this boot");
});

test("encoder feedback updates in place and missing feedback disables zero and records", () => {
  const value = state({ session: { active: true, mine: true }, draft: profile({ 0: cap() }) });
  const { ui } = setup(value);
  const name = role(ui, "name"); name.type("Draft name");
  ui._test.applyState({ ...value, encoder: { ...value.encoder, position_rotations: 0.5123, raw_counts: 2098 } });
  assert.equal(role(ui, "name"), name);
  assert.equal(name.value, "Draft name");
  assert.equal(role(ui, "encoder-rotations").textContent, "0.51230 rot");
  assert.equal(role(ui, "encoder-raw").textContent, "Raw counts: 2098");
  ui._test.applyState({ ...value, encoder: null });
  assert.equal(role(ui, "encoder-rotations").textContent, "—");
  assert.ok([0, 1, 2, 3].every(id => role(ui, "record-" + id).disabled));
  assert.equal(role(ui, "operation-zero").disabled, true);
});

test("runtime zero respects control, busy, session and encoder health", () => {
  assert.equal(role(setup(state(), { owns: false }).ui, "operation-zero").disabled, true);
  for (const patch of [{ healthy: false }, { available: false }]) {
    const value = state(); value.encoder = { ...value.encoder, ...patch };
    assert.equal(role(setup(value).ui, "operation-zero").disabled, true);
  }
  const { ui } = setup(state()); ui.setMicroscopeBusy(true);
  assert.equal(role(ui, "operation-zero").disabled, true);
  ui.setMicroscopeBusy(false);
  ui._test.applyState(state({ session: { active: true, mine: true }, draft: profile() }));
  assert.equal(role(ui, "operation-zero").disabled, true);
});

test("manual zero recovers an untrusted reference while recording remains blocked", () => {
  const value = state();
  value.encoder = { ...value.encoder, healthy: false, health: "untrusted", referenced: false, ready: false };
  const { ui } = setup(value);
  assert.equal(role(ui, "operation-encoder-reference").textContent, "Align 5× by hand and set zero");
  assert.equal(role(ui, "operation-zero").disabled, false);
  ui._test.applyState({ ...value, session: { active: true, mine: true }, draft: profile({ 0: cap() }) });
  assert.equal(role(ui, "record-0").disabled, false);
  assert.equal(role(ui, "record-1").disabled, true);
  for (const health of ["offline", "magnet"]) {
    ui._test.applyState({ ...value, encoder: { ...value.encoder, health } });
    assert.equal(role(ui, "operation-zero").disabled, true);
    if (health === "offline") {
      assert.equal(role(ui, "operation-encoder-reference").textContent, "Encoder offline · retrying");
      assert.equal(role(ui, "encoder-raw").textContent, "Raw counts: —");
    }
  }
});

test("old camera profiles remain downloadable and deletable but cannot be selected or calibrated", async () => {
  const old = { schema_version: 6, profile_id: "b".repeat(32), name: "Camera turret", captures: { 0: {} }, legacy: true, ready: false };
  const value = state({ profiles: [old], draft: old });
  const { ui, calls } = setup(value);
  assert.equal(role(ui, "select-" + old.profile_id), undefined);
  assert.equal(role(ui, "load-" + old.profile_id), undefined);
  assert.equal(role(ui, "legacy").hidden, false);
  assert.equal(role(ui, "start").disabled, true);
  assert.equal(role(ui, "save").disabled, true);
  assert.equal(role(ui, "download-" + old.profile_id).disabled, false);
  await role(ui, "delete-" + old.profile_id).click();
  assert.deepEqual(calls[0].slice(0, 2), ["turret/delete", { id: old.profile_id }]);
});

test("zero errors appear in Operation and clear without a second request", async () => {
  const { ui, calls } = setup(state(), { request: async () => { throw new Error("Encoder magnet is unavailable."); } });
  await role(ui, "operation-zero").click();
  assert.equal(role(ui, "operation-error").textContent, "Encoder magnet is unavailable.");
  await role(ui, "operation-error-dismiss").click();
  assert.equal(role(ui, "operation-error").textContent, "");
  assert.equal(calls.length, 1);
});

test("hide stops polling and ignores a late encoder refresh", async () => {
  let resolve;
  const before = state({ draft: profile({ 0: cap() }) });
  const { ui, calls, interval } = setup(before, { request: () => new Promise(done => { resolve = done; }) });
  ui.show(); assert.equal(typeof interval(), "function"); ui.hide();
  assert.equal(interval(), null); resolve(state()); await flush(); await ui.refresh();
  assert.equal(calls.length, 1);
  assert.equal(ui._test.state().draft, before.draft);
});
