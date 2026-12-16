import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const matching = require("../src/orchestrator/web/static/console/sample-search-matching.js");
const search = require("../src/orchestrator/web/static/console/sample-search.js");
class Element {
  constructor(tag) { Object.assign(this, { tagName: tag, children: [], attributes: {}, listeners: {}, ownText: "", value: "", hidden: false, disabled: false }); }
  set textContent(value) { this.ownText = String(value); this.children = []; }
  get textContent() { return this.ownText + this.children.map(child => child.textContent).join(""); }
  set innerHTML(_) { throw new Error("Reference text must remain text."); }
  append(...children) { assert.ok(children.every(Boolean)); this.children.push(...children); }
  replaceChildren(...children) { assert.ok(children.every(Boolean)); this.ownText = ""; this.children = children; }
  setAttribute(key, value) { this.attributes[key] = String(value); }
  getAttribute(key) { return this.attributes[key] ?? null; }
  addEventListener(name, handler) { this.listeners[name] = handler; }
  click() { if (!this.disabled) return this.listeners.click?.({ target: this }); }
  type(value) { this.value = value; return this.listeners.input?.({ target: this }); }
  change(value) { this.value = value; return this.listeners.change?.({ target: this }); }
  getBoundingClientRect() { return { left: 10, top: 20, width: 200, height: 160 }; }
  remove() {}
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
  for (const child of children.flat()) if (child !== undefined && child !== null && child !== false) node.append(child);
  return node;
}
const walk = node => [node, ...node.children.flatMap(walk)];
const revision = value => value.toString(16).padStart(32, "0");
const lens = (id = "ref-five") => ({ image_id: id, image_url: "/lab/reference-image/" + id, width: 1000, height: 800, anchor: [500, 400], roi: [0, 0, 1000, 800], exclusions: [] });
const reference = (id = "set1", number = 3) => ({ id, name: "Chip reference " + id, chip_id: "chip-7", revision: revision(number), updated_at: "2026-12-02T12:00:00Z", lenses: { "5x": lens(), "20x": lens("ref-twenty") } });
const observation = (objective = "5x", id = "capture-1") => ({ id, objective, width: 1000, height: 800, image_url: "/lab/image/" + id, captured_at: 1790000000 });
function setup({ handler, captureCurrent = async () => true, canCapture = () => true, imageWidth = 1200, imageHeight = 900, initial = [reference()], localStorage } = {}) {
  const catalog = new Map(initial.map(set => [set.id, structuredClone(set)]));
  let language = "en", allowConfirm = true, interval = null, revisionNumber = 100, created = 0;
  const calls = [], confirmations = [], downloads = [], revoked = [], root = el("div");
  const environment = {
    localStorage,
    document: { createElementNS: (_, tag) => new Element(tag), body: el("body"), hidden: false },
    setInterval: fn => { interval = fn; return 1; }, clearInterval: () => { interval = null; },
    confirm: message => { confirmations.push(message); return allowConfirm; }, Blob,
    URL: { createObjectURL: value => { downloads.push(value); return "blob:download"; }, revokeObjectURL: value => revoked.push(value) },
    FileReader: class { readAsDataURL() { this.result = "data:image/png;base64,aGVsbG8="; this.onload(); } },
    Image: class { naturalWidth = imageWidth; naturalHeight = imageHeight; set src(_) { this.onload(); } },
  };
  const api = { el, lang: () => language, request: async (path, data) => {
    calls.push([path, data]);
    if (handler) { const response = await handler(path, data); if (response !== undefined) return response; }
    if (path === "references") return { sets: structuredClone([...catalog.values()]) };
    if (path === "references/create") { const stored = { ...data, id: "new-saved-" + ++created, revision: revision(++revisionNumber), lenses: {} }; catalog.set(stored.id, stored); return { set: structuredClone(stored) }; }
    if (path === "references/update") {
      const stored = catalog.get(data.id);
      assert.equal(data.expected_revision, stored.revision);
      if (data.objective) stored.lenses[data.objective] = { ...stored.lenses[data.objective], ...data, ...(data.image_base64 ? { ...lens("uploaded"), width: 1200, height: 900, anchor: data.anchor, roi: data.roi, exclusions: data.exclusions } : {}) };
      else Object.assign(stored, { name: data.name, chip_id: data.chip_id });
      stored.revision = revision(++revisionNumber); return { set: structuredClone(stored) };
    }
    if (path === "references/delete") { assert.equal(data.expected_revision, catalog.get(data.id).revision); catalog.delete(data.id); return {}; }
    if (path === "matching/upload") return { image_id: "test-upload", width: 1200, height: 900, image_url: "/lab/test/test-upload" };
    if (path === "matching/start") return { operation: { id: "job1", status: "running" } };
    if (path === "matching/cancel") return { operation: { id: "job1", status: "cancelled" } };
    return { operation: { status: "idle" } };
  } };
  const ui = matching.create({ api, environment, captureCurrent, canCapture }); ui.mount(root); ui.update({ observation: observation(), objective: "5x" });
  return { ui, root, api, environment, calls, confirmations, downloads, revoked, catalog, stored: (id = "set1") => catalog.get(id), role: name => walk(root).find(node => node.getAttribute("data-role") === "ssm-" + name), tick: () => interval?.(), lang: value => { language = value; ui.rebuild(); }, confirm: value => { allowConfirm = value; } };
}
async function editor(p, id = "set1") { await p.ui.show("references"); p.role("edit-" + id).click(); }
async function captureImage(p, objective = "5x", id = "capture-2") { await p.role("capture").click(); p.ui.update({ observation: observation(objective, id) }); }
async function prepareMatch(p) { await p.ui.show("matching"); await p.role("load").click(); await captureImage(p); }

test("confidence is explicit, bounded, stored separately, and never rejudges a saved result", async () => {
  const storage = new Map(), localStorage = { getItem: key => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value) };
  const p = setup({ localStorage }); await prepareMatch(p); p.calls.length = 0;
  for (const value of ["", "-1", "101", "NaN"]) { p.role("confidence-threshold").type(value); assert.equal(p.role("start").disabled, true); await p.ui._test.start(); assert.equal(p.calls.length, 0); }
  p.role("confidence-threshold").type("65.25"); await p.role("start").click(); assert.equal(p.calls.at(-1)[1].confidence_threshold, 65.25);
  const candidate = { confidence_score: 65.2499, accepted: false, anchor: [300, 200], polygon: [[0, 0], [600, 0], [600, 600]], confidence_factors: { agreement: { score: 35, weight: .35 }, accuracy: { score: 87, weight: .25 } } };
  const saved = { operation: { id: "job1", status: "complete", test_image: observation(), result: { status: "low_confidence", confidence_threshold: 65.25, confidence_version: "geometric-quality-v1", candidates: [candidate] } } };
  p.ui._test.applyMatching(saved); assert.match(p.role("confidence").textContent, /65.2 \/ 100.*65.25.*Below threshold/);
  assert.ok(walk(p.role("results")).some(node => node.getAttribute("class") === "ssm-polygon"));
  p.calls.length = 0; p.role("confidence-threshold").type("0"); assert.equal(p.calls.length, 0);
  assert.match(p.role("threshold-notice").textContent, /saved threshold/); assert.match(p.role("confidence").textContent, /65.25.*Below threshold/);
  p.lang("zh"); assert.equal(p.role("confidence-threshold").value, "0"); assert.match(p.role("confidence").textContent, /65.25.*低于阈值/);
  p.lang("en"); p.ui._test.applyMatching(saved); assert.match(p.role("confidence").textContent, /Below threshold/);
  const next = setup({ localStorage }); await prepareMatch(next); assert.equal(next.role("confidence-threshold").value, "0"); await next.role("start").click(); assert.equal(next.calls.at(-1)[1].confidence_threshold, 0);
  p.ui._test.applyMatching({ operation: { id: "legacy", status: "complete", result: { status: "matched", candidates: [{ inliers: 9 }] } } }); assert.match(p.role("confidence").textContent, /no confidence score/); assert.doesNotMatch(p.role("confidence").textContent, /Meets threshold/);
  p.ui.hide(); next.ui.hide();
});
const uploadImage = (p, role) => p.role(role).listeners.change({ target: { files: [{ type: "image/png", size: 200 }], value: "file" } });
test("raw image coordinates and anchor validation include ROI and exclusions", () => {
  const { imagePoint, rectBetween, lensValid, safeURL } = matching.logic;
  assert.deepEqual(imagePoint({ clientX: 110, clientY: 100 }, { left: 10, top: 20, width: 200, height: 160 }, lens()), [500, 400]);
  assert.deepEqual(rectBetween([700, 600], [100, 200]), [100, 200, 600, 400]);
  assert.equal(lensValid(lens()), true);
  assert.equal(lensValid({ ...lens(), anchor: ["500", "400"], roi: ["60", "30", "800", "600"] }), true);
  assert.equal(lensValid({ ...lens(), roi: [0, 0, 300, 300] }), false);
  assert.equal(lensValid({ ...lens(), exclusions: [[490, 390, 20, 20]] }), false);
  assert.equal(lensValid({ ...lens(), exclusions: Array.from({ length: 33 }, () => [0, 0, 10, 10]) }), false);
  assert.equal(safeURL("javascript:alert(1)"), null); assert.equal(safeURL("//elsewhere/image"), null); assert.equal(safeURL("/\\elsewhere/image"), null);
  assert.equal(safeURL("/lab/reference/image"), "/lab/reference/image");
});
test("lens changes retain unsaved edits and save only edited lenses with successive revisions", async () => {
  const p = setup(); await editor(p); p.calls.length = 0;
  p.role("anchor-0").type("510."); p.role("name").type("<img src=x> chip");
  p.role("objective").change("20x"); p.role("anchor-1").type("420");
  p.role("objective").change("5x"); assert.equal(p.role("anchor-0").value, "510.");
  p.lang("zh"); assert.equal(p.role("anchor-0").value, "510."); assert.equal(p.role("name").value, "<img src=x> chip");
  assert.match(p.role("save-state").textContent, /未保存/);
  await p.role("save").click();
  const updates = p.calls.filter(([path]) => path === "references/update").map(([, data]) => data);
  assert.deepEqual(updates.map(data => [data.expected_revision, data.objective]), [[revision(3), undefined], [revision(101), "5x"], [revision(102), "20x"]]);
  assert.deepEqual(updates[1].anchor, [510, 400]); assert.equal("lenses" in updates[1], false);
  assert.match(p.role("save-state").textContent, /已保存/); assert.equal(p.calls.some(([path]) => /move|autofocus|objective|capture/.test(path)), false);
});
test("reference upload is a local draft until Save and preserves other objective images", async () => {
  const p = setup(); await editor(p); const twenty = structuredClone(p.stored().lenses["20x"]); p.calls.length = 0;
  await p.role("upload").listeners.change({ target: { files: [{ type: "image/png", size: 200 }], value: "file" } });
  assert.equal(p.calls.length, 0); assert.equal(p.ui._test.lens().width, 1200);
  await p.role("save").click();
  assert.equal(p.calls[0][0], "references/update"); assert.equal(p.calls[0][1].image_base64, "aGVsbG8=");
  assert.deepEqual(p.stored().lenses["20x"], twenty);
});
test("oversized pixel dimensions reject both upload contexts before changing drafts or sending images", async () => {
  for (const [section, role] of [["references", "upload"], ["matching", "upload-test"]]) {
    const p = setup({ imageWidth: 8000, imageHeight: 5001 }); await editor(p); await p.ui.show(section);
    const before = structuredClone(p.ui._test.lens()); p.calls.length = 0;
    await p.role(role).listeners.change({ target: { files: [{ type: "image/png", size: 200 }], value: "file" } });
    assert.equal(p.calls.length, 0); assert.deepEqual(p.ui._test.lens(), before); assert.equal(p.ui._test.draft().dirty.size, 0);
    assert.equal(p.ui._test.source(), null); assert.match(p.role("error").textContent, /at most 40,000,000 pixels/); assert.equal(p.role(role).disabled, false);
  }
});
test("invalid image geometry refuses Save and leaves the draft editable", async () => {
  const p = setup(); await editor(p); p.calls.length = 0;
  p.role("roi-2").type("300"); await p.role("save").click();
  assert.equal(p.calls.length, 0); assert.match(p.role("error").textContent, /anchor inside the match region/);
  p.role("roi-2").type("1000"); await p.role("save").click(); assert.equal(p.calls.length, 1);
});
test("a partial save keeps the remaining lens dirty and uses the confirmed revision on retry", async () => {
  let reject = true;
  const p = setup({ handler: (path, data) => { if (path === "references/update" && data.objective === "20x" && reject) throw new Error("Revision conflict"); } });
  await editor(p); p.role("anchor-0").type("510"); p.role("objective").change("20x"); p.role("anchor-0").type("520"); await p.role("save").click();
  assert.deepEqual([...p.ui._test.draft().dirty], ["20x"]); assert.equal(p.ui._test.draft().set.revision, revision(101)); assert.match(p.role("error").textContent, /Revision conflict/);
  reject = false; p.calls.length = 0; await p.role("save").click();
  assert.equal(p.calls.length, 1); assert.equal(p.calls[0][1].objective, "20x"); assert.equal(p.calls[0][1].expected_revision, revision(101));
});
test("clearing a matching failure is local and leaves retry controls available", async () => {
  const p = setup(); await prepareMatch(p);
  const failed = { operation: { id: "failed-job", status: "failed", message: "Image decode failed" } };
  p.ui._test.applyMatching(failed); assert.match(p.role("match-status").textContent, /Image decode failed/);
  p.calls.length = 0; p.role("clear-status").click(); p.ui._test.applyMatching(failed);
  assert.equal(p.calls.length, 0); assert.equal(p.role("match-status").textContent, "Failed"); assert.equal(p.role("start").disabled, false);
  await editor(p); p.ui._test.editLens("roi", [0, 0, 200, 200]); await p.ui._test.save();
  assert.equal(p.role("error").hidden, false); p.role("clear-error").click(); assert.equal(p.role("error").hidden, true); assert.equal(p.role("save").disabled, false);
});
test("delete loads the current revision before confirmation and leaves no phantom draft", async () => {
  const p = setup(); await p.ui.show("references"); p.calls.length = 0; p.confirm(false); await p.role("delete-set1").click(); assert.deepEqual(p.calls, [["references", undefined]]);
  p.stored().revision = revision(44); p.confirm(true); await p.role("delete-set1").click();
  assert.deepEqual(p.calls.at(-1), ["references/delete", { id: "set1", expected_revision: revision(44) }]); assert.equal(p.confirmations.length, 2);
  assert.equal(p.ui._test.draft(), undefined); assert.equal(p.role("drafts").hidden, true); assert.match(p.role("saved-list").textContent, /No saved test image sets/);
});
test("capture is pinned to its identity and objective and matching sends no device command", async () => {
  const p = setup(); await prepareMatch(p); p.calls.length = 0;
  p.ui.update({ observation: observation("20x", "capture-3") });
  assert.equal(p.ui._test.source().observation_id, "capture-2"); assert.match(p.role("source-info").textContent, /5x.*2026-/);
  await p.role("start").click(); assert.deepEqual(p.calls, [["matching/start", { reference_id: "set1", reference_revision: revision(3), objective: "5x", confidence_threshold: 60, observation_id: "capture-2" }]]);
  assert.equal(p.role("cancel").disabled, false); await p.role("cancel").click(); assert.match(p.role("match-status").textContent, /Cancelled/);
});
test("capture delegates only to acquisition and waits for a new frame of the selected objective", async () => {
  let captures = 0;
  const p = setup({ captureCurrent: async () => { captures++; return true; }, canCapture: () => true }); await p.ui.show("matching"); p.calls.length = 0;
  await p.role("capture").click(); assert.equal(captures, 1); assert.match(p.role("capture-note").textContent, /Waiting/); assert.equal(p.ui._test.source(), null);
  p.ui.update({ observation: observation("5x", "new-capture") }); assert.equal(p.ui._test.source().observation_id, "new-capture"); assert.equal(p.calls.length, 0);
});
test("old polling responses cannot replace a new matching job", async () => {
  let resolvePoll, slow = false;
  const p = setup({ handler: path => { if (path === "matching/state" && slow) return new Promise(resolve => { resolvePoll = resolve; }); } });
  await prepareMatch(p); slow = true;
  const poll = p.ui._test.refreshMatching(); await p.role("start").click(); resolvePoll({ operation: { status: "complete", result: { status: "no_match" } } }); await poll;
  assert.match(p.role("match-status").textContent, /Matching/); assert.equal(p.role("cancel").disabled, false);
});
test("result inspection preserves ambiguity and uses immutable operation images", async () => {
  const p = setup(); await p.ui.show("matching");
  const candidate = { anchor: [310, 220], polygon: [[10, 10], [600, 10], [600, 500], [10, 500]], rotation_deg: 30, scale: 0.8, inliers: 25, residual_px: 1.2, correspondences: [{ reference: [100, 100], test: [120, 130] }] };
  p.ui._test.applyMatching({ operation: { id: "old-job", status: "complete", reference: { id: "old-set", name: "Historical set", revision: 1, objective: "20x", lens: lens("immutable-ref") }, test_image: { ...observation("20x"), image_url: "/immutable-test", source: "capture" }, result: { status: "ambiguous", candidates: [candidate, { ...candidate, anchor: [700, 650] }] } } });
  p.role("candidate").change("1"); assert.match(p.role("result-outcome").textContent, /Ambiguous/);
  assert.ok(walk(p.role("results")).some(node => node.getAttribute("src") === "/lab/reference-image/immutable-ref"));
  assert.ok(walk(p.role("results")).some(node => node.getAttribute("src") === "/immutable-test"));
  assert.ok(walk(p.role("results")).some(node => node.tagName === "polygon")); assert.match(p.role("results").textContent, /700 \/ 650/);
  p.role("export").click(); assert.equal(p.downloads.length, 1); assert.match(await p.downloads[0].text(), /old-job/); assert.deepEqual(p.revoked, ["blob:download"]);
});
test("matching lists only saved sets and requires Load reference before showing its image", async () => {
  const p = setup(); await editor(p); p.role("newSet").click(); p.role("name").type("Local draft");
  await p.ui.show("matching");
  const panel = walk(p.root).find(node => node.getAttribute("id") === "ss-panel-matching");
  assert.equal(walk(panel).some(node => /ssm-(newSet|refresh|edit-|delete-|latest)/.test(node.getAttribute("data-role") || "")), false);
  assert.equal(p.role("match-set").textContent.includes("Local draft"), false);
  assert.equal(walk(p.role("results")).some(node => node.tagName === "img"), false);
  assert.equal(p.role("start").disabled, true); await p.role("load").click();
  assert.equal(p.ui._test.loadedReference().revision, revision(3));
  assert.ok(walk(p.role("results")).some(node => node.getAttribute("src") === "/lab/reference-image/ref-five"));
  assert.equal(p.ui._test.draft().set.name, "Local draft");
});
test("unsaved editor changes do not block matching the explicitly loaded saved revision", async () => {
  const p = setup(); await editor(p); p.role("anchor-0").type("650"); await prepareMatch(p);
  assert.deepEqual(p.ui._test.loadedReference().lens.anchor, [500, 400]); assert.equal(p.role("start").disabled, false);
  p.calls.length = 0; await p.role("start").click();
  assert.equal(p.calls[0][1].reference_revision, revision(3)); assert.equal(p.ui._test.lens().anchor[0], "650");
});
test("local drafts can be removed without a server mutation and do not reappear on refresh", async () => {
  const p = setup({ initial: [] }); await p.ui.show("references");
  assert.equal(p.ui._test.draft(), undefined); p.role("newSet").click(); p.calls.length = 0;
  p.role("discard-new-1").click(); assert.equal(p.calls.length, 0); assert.equal(p.ui._test.draft(), undefined);
  await p.role("refresh").click(); assert.equal(p.role("drafts").hidden, true); assert.equal(p.ui._test.draft(), undefined);
});
test("two reference sets retain their own opaque revisions and local edits across saves", async () => {
  const p = setup({ initial: [reference(), reference("set2", 71)] }); await editor(p);
  p.role("anchor-0").type("510"); p.role("edit-set2").click(); p.role("anchor-0").type("520"); p.calls.length = 0;
  await p.role("save").click(); assert.equal(p.ui._test.draft().conflict, false);
  p.role("edit-set1").click(); assert.equal(p.role("anchor-0").value, "510"); await p.role("save").click();
  assert.equal(p.ui._test.draft().conflict, false); await p.role("refresh").click(); assert.equal(p.ui._test.draft().conflict, false);
  p.role("edit-set2").click(); assert.deepEqual(p.ui._test.lens().anchor, [520, 400]);
  const updates = p.calls.filter(([path]) => path === "references/update").map(([, data]) => [data.id, data.expected_revision]);
  assert.deepEqual(updates, [["set2", revision(71)], ["set1", revision(3)]]);
});
test("refresh requested during Save waits and cannot replace the confirmed revision", async () => {
  let releaseUpdate, defer = false;
  const p = setup({ handler: async path => { if (path === "references/update" && defer) await new Promise(resolve => { releaseUpdate = resolve; }); } });
  await editor(p); p.role("anchor-0").type("510"); p.calls.length = 0; defer = true;
  const saving = p.role("save").click(); await Promise.resolve();
  await p.ui._test.refreshReferences(); assert.equal(p.calls.some(([path]) => path === "references"), false);
  releaseUpdate(); await saving;
  assert.equal(p.calls.at(-1)[0], "references"); assert.equal(p.ui._test.draft().set.revision, revision(101));
  assert.equal(p.ui._test.draft().conflict, false); assert.match(p.role("save-state").textContent, /^Saved$/);
});
test("out-of-order catalog reads cannot roll back a newer response or a successful save", async () => {
  let defer = false; const reads = [];
  const p = setup({ handler: path => { if (defer && path === "references") return new Promise(resolve => reads.push(resolve)); } });
  await editor(p); defer = true;
  const first = p.ui._test.refreshReferences(), second = p.ui._test.refreshReferences();
  reads[1]({ sets: [reference("set1", 88)] }); await second;
  reads[0]({ sets: [reference()] }); await first;
  assert.equal(p.ui._test.draft().set.revision, revision(88));
  p.stored().revision = revision(88); p.role("anchor-0").type("510");
  const stale = p.ui._test.refreshReferences(); await p.role("save").click();
  reads[2]({ sets: [reference("set1", 88)] }); await stale;
  assert.equal(p.ui._test.draft().set.revision, revision(101)); assert.equal(p.ui._test.draft().conflict, false);
});
test("a refresh started before image decoding cannot detach the upload draft", async () => {
  let resolveRead, finishImage, defer = false;
  const p = setup({ handler: path => { if (defer && path === "references") return new Promise(resolve => { resolveRead = resolve; }); } });
  await editor(p); defer = true;
  p.environment.Image = class { naturalWidth = 1400; naturalHeight = 900; set src(_) { finishImage = () => this.onload(); } };
  const refreshing = p.ui._test.refreshReferences(), uploading = uploadImage(p, "upload");
  await Promise.resolve(); resolveRead({ sets: [reference()] }); await refreshing; finishImage(); await uploading;
  assert.equal(p.ui._test.lens().width, 1400); assert.deepEqual([...p.ui._test.draft().dirty], ["5x"]);
  assert.equal(p.ui._test.draft().uploads["5x"], "aGVsbG8=");
});
test("a failed Load reference explains the failure and invalidates the previous loaded snapshot", async () => {
  let fail = false;
  const p = setup({ handler: path => { if (fail && path === "references") throw new Error("Reference service unavailable"); } });
  await prepareMatch(p); fail = true; await p.role("load").click();
  assert.equal(p.ui._test.loadedReference(), null); assert.equal(p.role("start").disabled, true);
  assert.match(p.role("match-reference-status").textContent, /Reference service unavailable/);
});
test("external edits mark only dirty drafts conflicted and Reload recovers the editor", async () => {
  const p = setup(); await editor(p); p.role("anchor-0").type("510");
  p.stored().revision = revision(66); p.stored().lenses["5x"].anchor = [640, 400];
  await p.role("refresh").click(); assert.equal(p.ui._test.draft().conflict, true); assert.equal(p.role("save").disabled, true);
  p.confirm(false); await p.role("reload").click(); assert.equal(p.role("anchor-0").value, "510");
  p.confirm(true); await p.role("reload").click(); assert.deepEqual(p.ui._test.lens().anchor, [640, 400]);
  assert.equal(p.ui._test.draft().conflict, false); assert.equal(p.ui._test.draft().set.revision, revision(66));
});
test("successful save and external deletion invalidate a loaded matching reference", async () => {
  const p = setup(); await prepareMatch(p); await editor(p); p.role("anchor-0").type("510"); await p.role("save").click();
  assert.equal(p.ui._test.loadedReference(), null); assert.match(p.role("match-reference-status").textContent, /changed or was deleted/);
  await p.ui.show("matching"); await p.role("load").click(); assert.equal(p.ui._test.loadedReference().revision, revision(101));
  p.catalog.delete("set1"); await p.ui._test.refreshReferences(); assert.equal(p.ui._test.loadedReference(), null); assert.equal(p.role("start").disabled, true);
});
test("delete rejects edits made after confirmation and retains the reference row", async () => {
  const p = setup({ handler: (path, data) => { if (path === "references/delete") { p.stored().revision = revision(90); assert.equal(data.expected_revision, revision(3)); throw new Error("The saved reference changed. Reload it."); } } });
  await editor(p); await p.role("delete-set1").click();
  assert.ok(p.role("delete-set1")); assert.equal(p.ui._test.sets()[0].revision, revision(90));
  assert.match(p.role("error").textContent, /saved reference changed/); assert.equal(p.calls.filter(([path]) => path === "references/delete").length, 1);
});
test("a previous cancelled operation cannot silently cancel tracking a new capture", async () => {
  const old = { status: "cancelled", id: "old-operation", message: "Cancelled earlier" };
  const p = setup({ captureCurrent: async () => { p.ui.update({ observation: observation(), operation: old }); return true; } });
  await p.ui.show("matching"); p.ui.update({ observation: observation(), operation: old }); await p.role("capture").click();
  assert.match(p.role("capture-note").textContent, /Waiting/); p.ui.update({ observation: observation("5x", "fresh"), operation: { id: "new-operation", status: "complete" } });
  assert.equal(p.ui._test.source().observation_id, "fresh"); assert.equal(p.role("error").hidden, true);
});
test("wrong-lens, invalid, rejected, and failed captures stop waiting with an explanation", async () => {
  for (const frame of [observation("20x", "wrong-lens"), { ...observation("5x", "invalid"), image_url: null }]) {
    const p = setup(); await p.ui.show("matching"); await p.role("capture").click(); p.ui.update({ observation: frame });
    assert.equal(p.ui._test.source(), null); assert.equal(p.role("capture").disabled, false); assert.equal(p.role("error").hidden, false); assert.doesNotMatch(p.role("capture-note").textContent, /Waiting/);
  }
  for (const outcome of [false, undefined]) {
    const p = setup({ captureCurrent: async () => outcome }); await p.ui.show("matching"); await p.role("capture").click();
    assert.match(p.role("error").textContent, /not captured/); assert.equal(p.role("capture").disabled, false);
  }
  const p = setup(); await p.ui.show("matching"); await p.role("capture").click();
  p.ui.update({ observation: observation(), operation: { id: "new-capture", status: "failed", message: "Camera disconnected" } });
  assert.match(p.role("error").textContent, /Camera disconnected/); assert.equal(p.role("capture").disabled, false);
});
test("backend completed status without a new frame and repeated cancellation both end waiting", async () => {
  for (const terminal of [{ status: "completed", message: "Operation completed." }, { status: "cancelled", message: "Acquisition cancelled." }]) {
    const p = setup(); await p.ui.show("matching"); p.ui.update({ observation: observation(), operation: terminal });
    await p.role("capture").click(); p.ui.update({ observation: observation(), operation: { status: "running", message: "capture" } });
    p.ui.update({ observation: observation(), operation: terminal });
    assert.equal(p.role("capture").disabled, false); assert.equal(p.ui._test.source(), null); assert.equal(p.role("error").hidden, false);
    assert.doesNotMatch(p.role("error").textContent, /Operation completed/);
  }
});
test("new captured and uploaded images replace old result images and overlays immediately", async () => {
  for (const input of ["capture", "upload"]) {
    let resolvePoll, slow = false;
    const p = setup({ handler: path => { if (slow && path === "matching/state") return new Promise(resolve => { resolvePoll = resolve; }); } });
    await prepareMatch(p);
    const old = { operation: { id: "old-job", status: "complete", reference: { lens: lens("old-reference") }, test_image: { ...observation(), image_url: "/old-test" }, result: { status: "matched", polygon: [[0, 0], [100, 0], [100, 100]], anchor: [30, 40] } } };
    p.ui._test.applyMatching(old); slow = true; const poll = p.ui._test.refreshMatching();
    if (input === "capture") await captureImage(p, "5x", "fresh-image"); else await uploadImage(p, "upload-test");
    resolvePoll(old); await poll; slow = false; await p.ui._test.refreshMatching();
    const images = walk(p.role("results")).filter(node => node.tagName === "img").map(node => node.getAttribute("src"));
    assert.deepEqual(images, ["/lab/reference-image/ref-five", input === "capture" ? "/lab/image/fresh-image" : "/lab/test/test-upload"]);
    assert.equal(walk(p.role("results")).some(node => node.tagName === "polygon"), false);
    assert.match(p.role("results").textContent, /Previous result \(earlier inputs\)/); assert.equal(p.role("result-outcome"), undefined);
    p.role("exportPrevious").click(); assert.match(await p.downloads[0].text(), /old-job/);
  }
});
test("partial sets load only existing objective images and objective changes clear comparison inputs", async () => {
  const p = setup(); await prepareMatch(p); p.role("match-objective").change("50x");
  assert.equal(p.ui._test.loadedReference(), null); assert.equal(p.ui._test.source(), null);
  await p.role("load").click(); assert.match(p.role("match-reference-status").textContent, /no image for the selected objective/); assert.equal(p.role("start").disabled, true);
  p.role("match-objective").change("20x"); await p.role("load").click();
  assert.equal(p.ui._test.loadedReference().lens.image_id, "ref-twenty");
});
test("workspace image tabs hide hardware views and retain an enabled Stop", async () => {
  const p = setup(), root = el("section");
  const callbacks = [], api = { ...p.api, onLanguage: fn => callbacks.push(fn), onState: () => {} };
  const ui = search.workspace({ ...p.environment, SampleSearchMatching: matching }); ui.mount(root, api);
  ui._test.apply({ has_control: false, operation: { status: "idle" }, calibration: { xy: {}, offset: {} }, observation: observation() });
  const role = name => walk(root).find(node => node.getAttribute("data-role") === "ss-" + name);
  role("tab-references").click(); assert.equal(role("equipment").hidden, true); assert.equal(role("stop").disabled, false); assert.equal(role("status").hidden, true);
  role("tab-matching").click(); assert.equal(role("equipment").hidden, true); assert.equal(role("status").hidden, true);
  role("tab-xy").click(); assert.equal(role("equipment").hidden, false); assert.equal(role("jog-panel").hidden, false); assert.equal(role("status").hidden, false); ui.hide();
});
