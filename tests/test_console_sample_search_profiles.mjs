import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const profiles = require("../src/orchestrator/web/static/console/sample-search-profiles.js");
const scan = require("../src/orchestrator/web/static/console/sample-search-scan.js");
const workspace = require("../src/orchestrator/web/static/console/sample-search.js");
class Element {
  constructor(tag) { Object.assign(this, { tagName: tag, children: [], attributes: {}, listeners: {}, ownText: "", value: "", hidden: false, disabled: false }); }
  set textContent(value) { this.ownText = String(value); this.children = []; }
  get textContent() { return this.ownText + this.children.map(child => child.textContent).join(""); }
  set innerHTML(_) { throw new Error("Profile values must remain text."); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.ownText = ""; this.children = children; }
  setAttribute(key, value) { this.attributes[key] = String(value); }
  getAttribute(key) { return this.attributes[key] ?? null; }
  removeAttribute(key) { delete this.attributes[key]; }
  addEventListener(name, fn) { this.listeners[name] = fn; }
  click() { if (!this.disabled) return this.listeners.click?.({ target: this }); }
  change(value) { this.value = value; return this.listeners.change?.({ target: this }); }
  type(value) { this.value = value; return this.listeners.input?.({ target: this }); }
}
function el(tag, props = {}, ...children) {
  const node = new Element(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (["hidden", "disabled", "value"].includes(key)) node[key] = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.flat().filter(child => child != null && child !== false)); return node;
}
const walk = node => [node, ...node.children.flatMap(walk)];
const clone = value => JSON.parse(JSON.stringify(value));
const file = lens => ({ type: "image/png", size: 20, data: "data:image/png;base64," + lens });
const saved = () => ({ id: "profile1", revision: "r1", name: "Chip target", lenses: { "5x": { width: 1200, height: 800, image_url: "/images/5.png" } } });
function setup(initial = []) {
  let records = clone(initial), number = initial.length, revision = 1, locked = false, confirm = true, failure;
  const calls = [], notices = [], root = el("section");
  const environment = { confirm: () => confirm, FileReader: class { readAsDataURL(value) { this.result = value.data; this.onload(); } }, Image: class { set src(_) { this.naturalWidth = 1200; this.naturalHeight = 800; this.onload(); } } };
  const api = { el, lang: () => "en", request: async (path, data) => {
    calls.push([path, clone(data ?? null)]);
    if (failure?.(path, data)) throw new Error("Upload interrupted");
    if (path === "search-profiles") return { sets: clone(records) };
    if (path.endsWith("/create")) { const value = { id: "profile" + ++number, revision: "r" + ++revision, name: data.name, lenses: {} }; records.push(value); return { set: clone(value) }; }
    const value = records.find(item => item.id === data.id); assert(value);
    assert.equal(data.expected_revision, value.revision, "each mutation uses the most recent saved revision");
    if (path.endsWith("/copy")) { const next = { ...clone(value), id: "profile" + ++number, revision: "r" + ++revision, name: data.name }; records.push(next); return { set: clone(next) }; }
    if (path.endsWith("/delete")) { records = records.filter(item => item.id !== data.id); return { deleted: true }; }
    assert.equal(path, "search-profiles/update");
    if (data.name) value.name = data.name;
    if (data.image_base64) value.lenses[data.objective] = { width: 1200, height: 800, image_url: "/images/" + data.objective + ".png", anchor: [600, 400] };
    if (data.anchor) value.lenses[data.objective].anchor = clone(data.anchor);
    if (data.remove_image) delete value.lenses[data.objective];
    value.revision = "r" + ++revision; return { set: clone(value) };
  } };
  const ui = profiles.create({ api, environment, isBusy: () => locked, onChange: value => notices.push(value) }); ui.mount(root);
  return { ui, root, calls, notices, api, environment, role: name => walk(root).find(node => node.getAttribute("data-role") === "ssp-" + name), records: () => records, fail: fn => { failure = fn; }, lock: value => { locked = value; ui.update(); }, confirm: value => { confirm = value; }, revise: fn => { fn(records); } };
}

test("loading a profile keeps three previews together and expands edit controls only on request", async () => {
  const p = setup([saved()]); await p.ui.show();
  for (const role of ["images", "editor", "actions", "edit"]) assert.ok(p.role(role).hidden, role);
  p.role("select").change("profile1"); await p.role("load").click();
  assert.equal(p.role("images").hidden, false);
  assert.equal(p.role("images").children.length, 3);
  assert.equal(p.role("edit").getAttribute("aria-expanded"), "false");
  const before = p.calls.length;
  const tools = ["editor", "actions", "tools-5x", "tools-20x", "tools-50x"];
  for (const role of tools) assert.equal(p.role(role).hidden, true, role);
  p.role("edit").click();
  for (const role of tools) assert.equal(p.role(role).hidden, false, role);
  assert.equal(p.role("edit").getAttribute("aria-expanded"), "true");
  p.role("name").type("Target B");
  p.role("edit").click();
  assert.equal(p.role("editor").hidden, true);
  assert.match(p.role("status").textContent, /Save changes/);
  assert.equal(p.ui.dirty(), true);
  p.role("edit").click();
  assert.equal(p.role("name").value, "Target B");
  assert.equal(p.calls.length, before);
  await p.role("save").click();
  assert.equal(p.role("editor").hidden, true);
  assert.match(p.role("status").textContent, /Target B/);
});

test("a new profile opens the editor and retains its draft through language changes", async () => {
  const p = setup(); await p.ui.show();
  p.role("new").click();
  assert.equal(p.role("editor").hidden, false);
  assert.equal(p.role("actions").hidden, false);
  await p.ui._test.imageFile("5x", file("5x"));
  p.api.lang = () => "zh";
  p.ui.rebuild();
  assert.equal(p.role("editor").hidden, false);
  assert.equal(p.role("edit").textContent, "收起编辑区");
  p.role("edit").click();
  assert.equal(p.role("edit").textContent, "编辑配置");
  assert.equal(p.role("images").hidden, false);
  p.role("edit").click();
  await p.role("save").click();
  assert.equal(p.role("editor").hidden, true);
  assert.ok(p.records()[0].lenses["5x"]);
});

test("one dated profile saves three images in order and publishes only stored revisions", async () => {
  const p = setup(); await p.ui.show(); assert.match(p.role("name").value, /^Search Images \d{4}-\d{2}-\d{2}$/);
  for (const lens of ["5x", "20x", "50x"]) await p.ui._test.imageFile(lens, file(lens));
  assert.equal(p.calls.length, 1); assert.equal(p.ui.dirty(), true);
  await p.role("save").click();
  assert.equal(p.records().length, 1); assert.deepEqual(Object.keys(p.records()[0].lenses), ["5x", "20x", "50x"]);
  assert.deepEqual(p.calls.slice(1).map(call => call[0]), ["search-profiles/create", ...Array(3).fill("search-profiles/update")]);
  assert.equal(p.ui.dirty(), false); assert.equal(p.notices.at(-1).selected, "profile1");
  assert.equal(p.calls.some(([path]) => /capture|focus|stage|microscope|references/.test(path)), false);
  assert.match(p.role("image-50x").textContent, /50×/);
  assert.equal(p.role("mark-50x").disabled, false);
  assert.doesNotMatch(p.role("image-50x").textContent, /future|later/);
});

test("partial image-save failure retains remaining uploads and retries without another profile", async () => {
  const p = setup(); await p.ui.show();
  for (const lens of ["5x", "20x", "50x"]) await p.ui._test.imageFile(lens, file(lens));
  p.fail((path, data) => path.endsWith("/update") && data.objective === "20x"); await p.role("save").click();
  assert.equal(p.ui.dirty(), true); assert.deepEqual(Object.keys(p.records()[0].lenses), ["5x"]); assert.match(p.role("error").textContent, /Upload interrupted/);
  p.fail(null); const before = p.calls.length; await p.role("save").click();
  assert.deepEqual(p.calls.slice(before).map(call => call[1].objective), ["20x", "50x"]); assert.equal(p.records().length, 1); assert.equal(p.ui.dirty(), false);
});

test("load, rename, copy, remove one image, and delete use isolated profile routes", async () => {
  const p = setup([saved()]); await p.ui.show(); p.role("select").change("profile1"); await p.role("load").click();
  p.role("name").type("Renamed target"); await p.role("save").click(); assert.equal(p.records()[0].name, "Renamed target");
  await p.role("copy").click(); assert.equal(p.records().length, 2); assert.equal(p.ui._test.selected(), "profile2");
  await p.role("remove-5x").click(); await p.role("save").click(); assert.deepEqual(p.records()[1].lenses, {}); assert.ok(p.records()[0].lenses["5x"]);
  await p.role("delete").click(); assert.equal(p.records().length, 1); assert.equal(p.ui._test.selected(), "");
});

test("refresh preserves a dirty draft and stale revisions cannot overwrite another edit", async () => {
  const p = setup([saved()]); await p.ui.show(); p.role("select").change("profile1"); await p.role("load").click(); p.role("name").type("My draft");
  await p.ui.show(); assert.equal(p.ui._test.draft().name, "My draft");
  p.confirm(false); await p.role("load").click(); p.role("new").click(); assert.equal(p.ui._test.draft().name, "My draft");
  p.revise(records => { records[0].revision = "external"; }); await p.ui.show(); const before = p.calls.length; await p.role("save").click();
  assert.equal(p.calls.length, before); assert.match(p.role("error").textContent, /changed elsewhere/);
});

test("active search disables image-profile edits without deleting drafts or sending commands", async () => {
  const p = setup([saved()]); await p.ui.show(); p.role("select").change("profile1"); await p.role("load").click(); p.lock(true);
  for (const role of ["new", "load", "save", "copy", "delete", "name", "upload-5x", "remove-5x"]) assert.equal(p.role(role).disabled, true, role);
  const before = p.calls.length; await p.ui._test.save(); await p.ui._test.remove(); await p.ui._test.imageFile("20x", file("20x")); assert.equal(p.calls.length, before);
  p.lock(false); assert.equal(p.role("name").disabled, false); assert.equal(p.ui._test.draft().id, "profile1");
});

test("profile URLs and file validation reject invalid input before requests", async () => {
  const p = setup(); await p.ui.show(); await p.ui._test.imageFile("5x", { type: "image/svg+xml", size: 10 }); assert.match(p.role("error").textContent, /PNG or JPEG/); assert.equal(p.calls.length, 1);
  for (const url of ["//evil/x", "https://evil/x", "/\\evil/x", "/bad\npath"]) assert.equal(profiles.logic.safeURL(url), null);
});

test("the view size button resizes all profile previews without changing zoom, targets, or edit mode", async () => {
  const record = saved();
  record.lenses["5x"].anchor = [180, 432];
  for (const lens of ["20x", "50x"]) record.lenses[lens] = { ...record.lenses["5x"], image_url: "/images/" + lens + ".png" };
  const p = setup([record]); await p.ui.show();
  assert.equal(p.role("view-size").hidden, true);
  p.role("select").change("profile1"); await p.role("load").click();
  const toggle = p.role("view-size"), card = p.root.children[0];
  const calls = p.calls.length, notices = p.notices.length;
  assert.equal(toggle.hidden, false);
  assert.equal(toggle.getAttribute("aria-controls"), p.role("images").getAttribute("id"));
  assert.equal(card.getAttribute("data-view-size"), "small");
  assert.equal(toggle.textContent, "Large view");
  p.role("zoom-in-5x").click();
  p.role("zoom-in-20x").click();
  p.role("zoom-in-20x").click();
  toggle.click();
  assert.equal(card.getAttribute("data-view-size"), "large");
  assert.equal(toggle.getAttribute("aria-expanded"), "true");
  assert.equal(toggle.textContent, "Small view");
  assert.equal(p.role("editor").hidden, true);
  assert.equal(p.role("zoom-value-5x").textContent, "150%");
  assert.equal(p.role("zoom-value-20x").textContent, "200%");
  assert.equal(p.role("zoom-value-50x").textContent, "100%");
  assert.deepEqual(p.ui._test.lensAnchor("5x"), [180, 432]);
  assert.equal(p.ui.dirty(), false);
  assert.equal(p.notices.length, notices);
  p.role("edit").click();
  p.role("name").type("Updated target");
  toggle.click();
  assert.equal(card.getAttribute("data-view-size"), "small");
  assert.equal(toggle.getAttribute("aria-expanded"), "false");
  assert.equal(p.role("editor").hidden, false);
  assert.equal(p.role("name").value, "Updated target");
  assert.equal(p.role("zoom-value-20x").textContent, "200%");
  assert.equal(p.calls.length, calls);
});

test("preview zoom is local to each image and never marks, saves, or starts a search", async () => {
  const record = saved();
  record.lenses["20x"] = { ...record.lenses["5x"], image_url: "/images/20.png" };
  const p = setup([record]); await p.ui.show();
  p.role("select").change("profile1"); await p.role("load").click();
  const calls = p.calls.length, notices = p.notices.length;
  assert.equal(p.role("zoom-out-5x").disabled, true);
  assert.equal(p.role("zoom-in-50x").disabled, true);
  assert.match(p.role("zoom-in-5x").getAttribute("aria-label"), /5×.*Zoom in/);
  for (let i = 0; i < 8; ++i) p.role("zoom-in-5x").click();
  assert.equal(p.role("zoom-in-5x").disabled, true);
  assert.equal(p.role("zoom-value-5x").textContent, "800%");
  assert.equal(p.role("zoom-value-20x").textContent, "100%");
  p.role("zoom-in-20x").click();
  p.ui.update();
  assert.equal(p.role("zoom-value-20x").textContent, "150%");
  assert.equal(p.role("editor").hidden, true);
  assert.equal(p.ui.dirty(), false);
  assert.equal(p.notices.length, notices);
  assert.equal(p.calls.length, calls);
  p.role("edit").click();
  assert.equal(p.role("zoom-value-20x").textContent, "150%");
  p.role("zoom-out-20x").click();
  assert.equal(p.role("zoom-value-20x").textContent, "100%");
  await p.ui._test.imageFile("5x", file("replacement"));
  assert.equal(p.role("zoom-value-5x").textContent, "100%");
});

test("zoomed dragging pans without marking and a later click uses the displayed raw image", async () => {
  const record = saved();
  record.lenses["5x"].anchor = [720, 400];
  const p = setup([record]); await p.ui.show();
  p.role("select").change("profile1"); await p.role("load").click();
  const preview = p.role("mark-5x");
  const plane = walk(preview).find(n => n.className === "ssp-image-plane");
  preview.getBoundingClientRect = () => ({ left: 100, top: 200, width: 300, height: 300 });
  plane.getBoundingClientRect = () => {
    const style = Object.fromEntries(plane.getAttribute("style").split(";").map(entry => entry.split(":")));
    return Object.fromEntries(Object.entries(style).map(([key, val]) => [
      key, (key === "left" ? 100 : key === "top" ? 200 : 0) + 3 * parseFloat(val),
    ]));
  };
  p.role("zoom-in-5x").click(); p.role("zoom-in-5x").click();
  const click = { clientX: 250, clientY: 350, pointerId: 1, button: 0 };
  assert.deepEqual(profiles.logic.imagePoint(click, plane.getBoundingClientRect(), 1200, 800), [720, 400]);
  preview.listeners.pointerdown(click);
  preview.listeners.pointermove({ ...click, clientX: 310 });
  preview.listeners.pointerup(click);
  preview.listeners.click(click);
  assert.equal(p.ui.dirty(), false);
  assert.deepEqual(p.ui._test.lensAnchor("5x"), [720, 400]);
  preview.listeners.pointerdown(click);
  preview.listeners.pointerup(click);
  preview.listeners.click(click);
  assert.deepEqual(p.ui._test.lensAnchor("5x"), [600, 400]);
  assert.equal(p.role("editor").hidden, false);
  assert.equal(p.ui.dirty(), true);
});

test("target clicks map through native dimensions and ignore letterbox margins", () => {
  const point = profiles.logic.imagePoint;
  const box = { left: 100, top: 200, width: 300, height: 300 };
  assert.deepEqual(point({ clientX: 250, clientY: 350 }, box, 1200, 800), [600, 400]);
  assert.deepEqual(point({ clientX: 175, clientY: 300 }, box, 1200, 800), [300, 200]);
  assert.equal(point({ clientX: 250, clientY: 220 }, box, 1200, 800), null);
  assert.equal(point({ clientX: 401, clientY: 350 }, box, 1200, 800), null);
  assert.deepEqual(point({ clientX: 250, clientY: 300 }, { ...box, width: 600, height: 400 }, 1200, 800), [300, 200]);
  assert.deepEqual(point({ clientX: 200, clientY: 350 }, box, 800, 1200), [200, 600]);
  assert.equal(point({}, box, 1200, 800), null);
});

test("anchor-only edits persist, reload, copy, and reset without replacing the image", async () => {
  const p = setup([saved()]); await p.ui.show(); p.role("select").change("profile1"); await p.role("load").click();
  assert.deepEqual(p.ui._test.lensAnchor("5x"), [600, 400]);
  const preview = p.role("mark-5x"); preview.getBoundingClientRect = () => ({ left: 100, top: 200, width: 300, height: 300 });
  assert.equal(p.role("editor").hidden, true);
  preview.listeners.click({ clientX: 175, clientY: 300 });
  assert.equal(p.role("editor").hidden, false);
  assert.equal(p.role("actions").hidden, false);
  assert.match(p.role("center-5x").textContent, /300\.0 \/ 200\.0 px/);
  assert.equal(p.ui.dirty(), true); const before = p.calls.length; await p.role("save").click();
  assert.deepEqual(p.calls.slice(before).map(row => row[1]), [{ id: "profile1", expected_revision: "r1", objective: "5x", anchor: [300, 200] }]);
  assert.deepEqual(p.records()[0].lenses["5x"].anchor, [300, 200]);
  await p.role("load").click(); assert.deepEqual(p.ui._test.lensAnchor("5x"), [300, 200]);
  await p.role("copy").click(); assert.deepEqual(p.records()[1].lenses["5x"].anchor, [300, 200]);
  p.role("center-reset-5x").click(); await p.role("save").click(); assert.deepEqual(p.records()[1].lenses["5x"].anchor, [600, 400]);
  assert.equal(p.calls.some(([path]) => /stage|focus|capture|microscope/.test(path)), false);
});

test("uploaded anchors survive partial saves and replacement resets the old anchor", async () => {
  const p = setup(); await p.ui.show();
  for (const lens of ["5x", "20x", "50x"]) { await p.ui._test.imageFile(lens, file(lens)); p.ui._test.setAnchor(lens, [310, 220]); }
  p.fail((path, data) => path.endsWith("/update") && data.objective === "20x"); await p.role("save").click();
  assert.deepEqual(p.ui._test.lensAnchor("20x"), [310, 220]);
  p.fail(null); await p.role("save").click();
  for (const lens of ["5x", "20x", "50x"]) assert.deepEqual(p.records()[0].lenses[lens].anchor, [310, 220]);
  await p.ui._test.imageFile("20x", file("replacement")); assert.deepEqual(p.ui._test.lensAnchor("20x"), [600, 400]);
  p.lock(true); p.ui._test.setAnchor("20x", [20, 40]); assert.deepEqual(p.ui._test.lensAnchor("20x"), [600, 400]);
  assert.equal(p.role("mark-20x").disabled, true); assert.equal(p.role("center-reset-20x").disabled, true);
  p.lock(false); await p.role("save").click(); assert.deepEqual(p.records()[0].lenses["20x"].anchor, [600, 400]);
});

test("operation and calibration tabs keep Test Images outside the search-profile workflow", async () => {
  const p = setup([saved()]); const root = el("section"); let requestCalls = [], selectedFromEditor;
  const api = { ...p.api, request: async (path, ...rest) => { requestCalls.push(path); if (path === "search-profiles") return { sets: [saved()] }; if (path === "windows/state") return { profiles: [] }; if (path === "scan/state") return { history: [], run: null }; return {}; } };
  const environment = { ...p.environment, document: { hidden: false }, setInterval: () => 1, clearInterval: () => {}, SampleSearchProfiles: profiles, SampleSearchScan: scan,
    SampleSearchMatching: { create: () => ({ mount: node => node.append(el("div", { text: "Calibration test images" })), update() {}, show() {}, hide() {} }) },
    SampleSearchWindow: { create: () => ({ mount() {}, update() {}, show() {}, hide() {} }) } };
  const ui = workspace.workspace(environment); ui.mount(root, api); await ui.show();
  const role = name => walk(root).find(node => node.getAttribute("data-role") === "ss-" + name);
  assert.equal(role("tab-acquisition").textContent, "Operation"); assert.equal(role("tab-calibrationTab").textContent, "Calibration"); assert.equal(role("calibration-area").hidden, true);
  assert.equal(role("tab-references").textContent, "Test Images"); assert.equal(walk(role("automatic-search")).some(node => node.getAttribute("data-role") === "sss-reference"), false);
  role("tab-calibrationTab").click(); assert.equal(role("operation").hidden, true); assert.equal(role("calibration-area").hidden, false);
  role("tab-references").click(); assert.equal(role("image-tools").hidden, false); role("tab-acquisition").click(); assert.equal(role("operation").hidden, false);
  assert.equal(requestCalls.some(path => /^references/.test(path)), false); ui.hide();
});
