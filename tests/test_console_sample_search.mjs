import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const search = require("../src/orchestrator/web/static/console/sample-search.js");
class Element {
  constructor(tag) { Object.assign(this, { tagName: tag, children: [], attributes: {}, listeners: {}, ownText: "", value: "", hidden: false, disabled: false }); }
  set textContent(value) { this.ownText = String(value); this.children = []; }
  get textContent() { return this.ownText + this.children.map(child => child.textContent).join(""); }
  set innerHTML(_) { throw new Error("Evidence and profile text must remain text."); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.ownText = ""; this.children = children; }
  setAttribute(key, value) { this.attributes[key] = String(value); }
  getAttribute(key) { return this.attributes[key] ?? null; }
  addEventListener(name, handler) { this.listeners[name] = handler; }
  click() { if (!this.disabled) return this.listeners.click?.({ target: this }); }
  type(value) { this.value = value; return this.listeners.input?.({ target: this }); }
  change(value) { this.value = value; return this.listeners.change?.({ target: this }); }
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

const observation = (id = "frame1") => ({ id, capture_kind:"xy", image_url: "/lab/api/console/ws/sample-search/image/"+id, width: 1000, height: 800, objective: "5x", position_rotations: { x: 4, y: 8, insert: 42 }, frame_id: 11, camera_session: "camera1", focus: { status: "unverified" } });
const sample = (id = "point1", frame = "old1") => ({ ...observation(frame), id, observation_id: frame, pixel: [500, 400], captured_at: 1790000000 });
const calibration = (kind, overrides = {}) => ({ ...(kind === "xy" ? { objective:"5x", selected_ids:{"5x":null,"20x":null,"50x":null}, compatibility_by_objective:{} } : {}), draft: { id: kind+"-draft", kind, ...(kind === "xy" ? {schema_version:2,method:"affine"} : {}), name: kind+" draft", lenses: {} }, profiles: [{ id: kind+"1", name: kind+" saved", ...(kind === "xy" ? {objective:"5x"} : {}), complete: true }], selected_id: null, loaded_revision: null, compatibility: {compatible:false,mismatches:["fresh_capture_required"]}, progress: {}, ...overrides });
const state = (overrides = {}) => ({ has_control: true, demo: true, operation: {status:"idle"}, objective:"5x", observation: observation(), defaults:{xy_by_objective:{"5x":"XY Calibration 5x 2026-12-01","20x":"XY Calibration 20x 2026-12-01","50x":"XY Calibration 50x 2026-12-01"},xy:"XY Calibration 2026-12-01",offset:"Lens Offsets 2026-12-01"}, calibration:{xy:calibration("xy"),offset:calibration("offset")}, legacy_profiles:[], ...overrides });
const offsetState = (overrides = {}) => state({observation:{...observation(),capture_kind:"offset"},calibration:{xy:calibration("xy"),offset:calibration("offset",{positions:{"5x":null,"20x":null,"50x":null},complete:false,recording:{ready:true,objective:"5x"},centering:{ready:true,objective:"5x",xy_profile_id:"xy1"}})},...overrides});
function setup(initial = state(), handler, options = {}) {
  let response=initial, interval, language="en";
  const calls=[], languageListeners=[], revoked=[], downloads=[];
  const environment={document:{hidden:false},setInterval:fn=>{interval=fn;return 1;},clearInterval:()=>{interval=null;},Blob,URL:{createObjectURL:blob=>{downloads.push(blob);return "blob:test";},revokeObjectURL:url=>revoked.push(url)}};
  const api={el,lang:()=>language,onLanguage:fn=>languageListeners.push(fn),request:async(...args)=>{calls.push(args);return handler?handler(...args):response;},take:async device=>calls.push(["take",device]),release:async device=>calls.push(["release",device])};
  Object.assign(environment, options.environment); Object.assign(api, options.api);
  const ui=search.workspace(environment),root=el("section");ui.mount(root,api);ui._test.apply(initial);
  return {ui,root,calls,revoked,downloads,role:name=>walk(root).find(node=>node.getAttribute("data-role")==="ss-"+name),tick:()=>interval?.(),lang:value=>{language=value;languageListeners.forEach(fn=>fn());},response:value=>{response=value;}};
}
test("XY calibration exposes manual marking without automatic controls or movement requests", async () => {
  const p = setup(); p.role("tab-xy").click();
  for (const role of ["method-automatic", "auto-start", "auto-panel", "auto-tolerances", "region-size"]) assert.equal(p.role(role), undefined);
  assert.equal(p.role("record").hidden, false);
  assert.equal(p.role("record").disabled, true);
  p.role("pixel-x").type("500"); p.role("pixel-y").type("400");
  assert.equal(p.role("record").disabled, false);
  assert.equal(p.calls.length, 0);
  await p.role("record").click();
  assert.deepEqual(p.calls.map(call => call.slice(0, 2)), [["calibration/point", { observation_id: "frame1", pixel: [500, 400] }]]);
  p.role("tab-offset").click(); assert.equal(p.role("center").hidden, false);
  assert.equal(p.calls.some(call => /automatic|move/.test(call[0])), false);
});

test("manual calibration keeps competing edits disabled during capture and leaves Stop available", () => {
  const p = setup(); p.role("tab-xy").click();
  p.ui._test.apply(state({ operation: { status: "running", action: "capture" } }));
  for (const role of ["name", "pixel-x", "pixel-y", "objective", "capture", "record", "save"]) assert.equal(p.role(role).disabled, true, role);
  assert.equal(p.role("stop").disabled, false);
});

test("active scan state blocks competing calibration when the scan view is not polled", () => {
  const p = setup(); p.role("tab-xy").click();
  p.ui._test.apply(state({ scan_busy: true }));
  for (const role of ["name", "pixel-x", "pixel-y", "objective", "capture", "record", "save"]) assert.equal(p.role(role).disabled, true, role);
  assert.equal(p.role("stop").disabled, false);
  p.ui._test.apply(state({ scan_busy: false }));
  assert.equal(p.role("capture").disabled, false);
});

test("server DEMO uses only the real local stage lease while live calibration still requires both devices", async () => {
  const demo = setup(state({ has_control: false }), undefined, { api: { owns: device => device === "stage" } });
  assert.equal(demo.role("take").textContent, "Take stage control");
  await demo.role("take").click();
  assert.deepEqual(demo.calls.filter(call => call[0] === "take"), [["take", "stage"]]);
  demo.ui._test.apply(state({ has_control: true })); demo.role("tab-xy").click();
  assert.equal(demo.role("capture").disabled, false);
  await demo.role("take").click();
  assert.deepEqual(demo.calls.filter(call => call[0] === "release"), [["release", "stage"]]);
  const live = setup(state({ demo: false, has_control: true }), undefined, { api: { owns: device => device === "stage" } });
  live.role("tab-xy").click(); assert.equal(live.role("capture").disabled, true);
  live.ui._test.apply(state({ demo: false, has_control: false }));
  assert.equal(live.role("take").textContent, "Take stage + microscope control");
  await live.role("take").click();
  assert.deepEqual(live.calls.filter(call => call[0] === "take"), [["take", "stage"], ["take", "microscope"]]);
});
test("clearing Sample Search errors is local, preserves unavailable status and permits retry after a fresh read", async () => {
  let fail = true;
  const p = setup(state(), path => { if (path === "capture" || fail) throw new Error("Camera unavailable"); return state(); });
  p.role("tab-xy").click();
  await p.ui.show();
  const calls = p.calls.length;
  await p.role("dismiss").click();
  assert.equal(p.calls.length, calls); assert.equal(p.role("error").hidden, true);
  assert.match(p.role("status-text").textContent, /unavailable/);
  assert.equal(p.role("capture").disabled, true); assert.equal(p.role("stop").disabled, false);
  await p.tick(); assert.equal(p.role("error").hidden, true);
  fail = false; await p.tick(); assert.equal(p.role("capture").disabled, false);
  await p.role("capture").click(); assert.equal(p.role("error").hidden, false);
  p.lang("zh"); assert.equal(p.role("dismiss").textContent, "清除消息");
  p.ui.hide();
});
test("Sample Search dismisses only unchanged failed operation details and retains stage restrictions", async () => {
  const failed = state({ operation: { status: "failed", message: "Focus not verified" }, stage_ready: false, stage_message: "Reference changed" });
  const p = setup(failed); p.role("tab-xy").click();
  assert.equal(p.role("dismiss-operation").hidden, false);
  p.role("dismiss-operation").click(); p.ui._test.apply(structuredClone(failed));
  assert.equal(p.calls.length, 0); assert.equal(p.role("status-text").textContent, "Failed");
  assert.equal(p.role("dismiss-operation").hidden, true); assert.equal(p.role("capture").disabled, false); assert.equal(p.role("record").disabled, true);
  assert.equal(p.role("stage-help").textContent, "Reference changed");
  p.ui._test.apply(state({ operation: { status: "failed", message: "New focus failure" } }));
  assert.match(p.role("status-text").textContent, /New focus failure/);
  p.role("dismiss-operation").click(); p.ui._test.apply(state({ operation: { status: "running", message: "Focusing" } }));
  assert.equal(p.role("capture").disabled, true); assert.equal(p.role("dismiss-operation").hidden, true);
  p.ui._test.apply(failed); assert.match(p.role("status-text").textContent, /Focus not verified/);
});
test("a new Sample Search attempt reports the same failed operation again", async () => {
  const failed = state({ operation: { status: "failed", message: "Capture failed" } });
  const p = setup(failed); p.role("tab-xy").click(); p.role("dismiss-operation").click();
  await p.role("capture").click(); assert.match(p.role("status-text").textContent, /Capture failed/);
  assert.equal(p.calls.length, 1);
});
test("tabs, review lenses, Motion link and objective dropdown do not move equipment",async()=>{
  const p=setup();await p.ui.show();await p.tick();
  p.role("tab-xy").click();await p.role("review-20x").click();p.role("tab-offset").click();p.role("objective").change("50x");
  assert.deepEqual(p.calls.map(x=>x[0]),["state","state","profile/objective"]);assert.deepEqual(p.calls.at(-1).slice(0,2),["profile/objective",{kind:"xy",objective:"20x"}]);assert.equal(p.role("motion").getAttribute("href"),"#motion");
  await p.role("selectObjective").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["objective",{objective:"50x"}]);
  assert.equal(p.role("start"),undefined);assert.equal(p.role("delta-x"),undefined);assert.equal(p.role("move"),undefined);p.ui.hide();
});
test("capture is explicitly scoped to calibration kind and mark point records no motion",async()=>{
  const p=setup();p.role("tab-xy").click();await p.role("capture").click();
  assert.deepEqual(p.calls.at(-1).slice(0,2),["capture",{kind:"xy"}]);
  p.role("pixel-x").type("500");p.role("pixel-y").type("400");await p.role("record").click();
  assert.deepEqual(p.calls.at(-1).slice(0,2),["calibration/point",{observation_id:"frame1",pixel:[500,400]}]);
  p.role("tab-offset").click();await p.role("capture").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["capture",{kind:"offset"}]);
});
test("polls and language changes preserve partially typed pixel, ROI and profile inputs",async()=>{
  const p=setup();p.role("tab-xy").click();p.role("pixel-x").type("500.");p.role("pixel-y").type("4e");p.role("name").type("My draft ");p.role("roi-width").type("0.");
  p.ui._test.apply(state());assert.equal(p.role("pixel-x").value,"500.");assert.equal(p.role("pixel-y").value,"4e");assert.equal(p.role("name").value,"My draft ");assert.equal(p.role("roi-width").value,"0.");
  p.lang("zh");assert.equal(p.role("pixel-x").value,"500.");assert.equal(p.role("name").value,"My draft ");assert.equal(p.role("roi-width").value,"0.");
  assert.equal(p.role("record").disabled,true);
});
test("profile selection is separate from editing and keeps both draft names",async()=>{
  const p=setup();p.role("tab-xy").click();p.role("name").type("Unfinished XY");p.role("tab-offset").click();p.role("name").type("Unfinished offsets");
  p.role("tab-acquisition").click();await p.role("select-5x").change("xy1");
  assert.deepEqual(p.calls.at(-1).slice(0,2),["profile/select",{kind:"xy",objective:"5x",id:"xy1"}]);
  p.role("tab-xy").click();assert.equal(p.role("name").value,"Unfinished XY");
  p.role("tab-offset").click();assert.equal(p.role("name").value,"Unfinished offsets");
  assert.equal(p.calls.some(x=>x[0]==="profile/load"),false);
});
test("four points enable explicit calibration and recording never fits automatically",async()=>{
  const make=n=>state({calibration:{xy:calibration("xy",{progress:{"5x":{points:Array.from({length:n},(_,i)=>sample("p"+i,"f"+i)),fit:null,ready:false}}}),offset:calibration("offset")}});
  const p=setup(make(3));p.role("tab-xy").click();assert.match(p.role("point-count").textContent,/3 \/ 4/);assert.equal(p.role("calibrate").disabled,true);assert.match(p.role("next").textContent,/both X and Y/);
  p.ui._test.apply(make(4));assert.equal(p.role("calibrate").disabled,false);assert.match(p.role("fit").textContent,/Not calculated/);assert.match(p.role("next").textContent,/Select Calibrate/);assert.equal(p.calls.length,0);
  await p.role("calibrate").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["calibration/fit",{objective:"5x"}]);
});

test("objective drafts retain names and filter saved profiles without selecting a physical lens", async () => {
  const profiles = ["5x", "20x", "50x"].map(objective => ({ id: objective, objective, name: objective + " saved", complete: true }));
  const states = Object.fromEntries(profiles.map(profile => [profile.objective, state({calibration:{xy:calibration("xy", {objective:profile.objective, profiles, draft:{id:profile.id + "draft", name:profile.objective + " draft"}}),offset:calibration("offset")}})]));
  const p = setup(states["5x"], (path, data) => path === "profile/objective" ? states[data.objective] : states["5x"]);
  p.role("tab-xy").click(); p.role("name").type("My 5x draft");
  await p.role("review-20x").click(); assert.equal(p.role("name").value, "20x draft");
  assert.equal(p.role("edit-profile-5x"), undefined); assert.ok(p.role("edit-profile-20x"));
  p.role("name").type("My 20x draft"); await p.role("review-5x").click();
  assert.equal(p.role("name").value, "My 5x draft"); await p.role("review-20x").click();
  assert.equal(p.role("name").value, "My 20x draft"); assert.ok(p.calls.every(call => call[0] === "profile/objective"));
});

test("Sample Search selects each objective independently and blocks incomplete choices", async () => {
  const profiles = [{id:"five", objective:"5x", name:"Five", complete:true}, {id:"twenty", objective:"20x", name:"Twenty", complete:true}, {id:"draft", objective:"50x", name:"Fifty draft", complete:false}, {id:"old", name:"Previous combined", combined:true, lenses:["5x","20x"], complete_by_objective:{"5x":true,"20x":false}, complete:false}];
  const p = setup(state({calibration:{xy:calibration("xy",{profiles,selected_ids:{"5x":"five","20x":"twenty"}}),offset:calibration("offset")}}));
  assert.equal(p.role("select-5x").value, "five"); assert.equal(p.role("select-20x").value, "twenty");
  assert.deepEqual(p.role("select-50x").children.map(node => node.value), ["", "draft"]);
  assert.equal(p.role("select-50x").children[1].disabled, true);
  assert.equal(p.role("select-20x").children.find(node => node.value === "old").disabled, true);
  assert.equal(p.role("select-5x").children.find(node => node.value === "old").disabled, false);
  await p.role("select-20x").change("twenty");
  assert.deepEqual(p.calls.at(-1).slice(0,2), ["profile/select", {kind:"xy",objective:"20x",id:"twenty"}]);
  p.role("tab-xy").click(); assert.equal(p.role("delete-profile-old").textContent,"Delete combined profile");
  assert.match(p.role("profiles").textContent,/Includes 5x, 20x.*all these objectives/);
});

test("high affine residuals remain usable warnings and retain per-point errors until points change", () => {
  const points = Array.from({length:4}, (_,i) => sample("p"+i, "f"+i));
  const fit = {ready:true, severity:"warning", error_code:"residual_too_large", error_type:"Inconsistent marks", mitigation:"Correct the point with the largest residual, then calculate again.", message:"Residual exceeds 2 pixels.", rms_px:2.4, max_px:4.2, residuals_px:[0.2,4.2,1.1,0.5], matrix_rotations_per_px:[[0.001,0],[0,-0.002]]};
  const initial = state({calibration:{xy:calibration("xy",{progress:{"5x":{points,fit}}}),offset:calibration("offset")}});
  const p = setup(initial); p.role("tab-xy").click();
  assert.match(p.role("fit").textContent,/Usable with warning/);
  assert.match(p.role("result-details").textContent,/You can save and use/);
  assert.equal(p.role("save").disabled,false);
  assert.match(p.role("result-details").textContent,/Inconsistent marks/);
  assert.match(p.role("result-details").textContent,/residual_too_large/);
  assert.match(p.role("result-details").textContent,/Correct the point/);
  assert.match(p.role("samples").textContent,/4\.2000/);
  const changed = structuredClone(initial); changed.calibration.xy.progress["5x"].fit = null;
  p.ui._test.apply(changed); assert.match(p.role("fit").textContent,/Not calculated/);
  assert.equal(p.role("result-details").hidden,true); assert.doesNotMatch(p.role("samples").textContent,/4\.2000/);
});

test("a passed fit exposes conversion and quality without moving or requiring control", async () => {
  const fit = {ready:true,message:"The recorded points support a usable mapping.", rms_px:0.3,max_px:0.6,residuals_px:[0.1,0.3,0.6,0.2],matrix_rotations_per_px:[[0.01,0.002],[-0.002,0.03]]};
  const initial = state({has_control:false,calibration:{xy:calibration("xy",{progress:{"5x":{points:Array.from({length:4},(_,i)=>sample("p"+i,"f"+i)),fit}}}),offset:calibration("offset")}});
  const p=setup(initial);p.role("tab-xy").click();
  assert.match(p.role("fit").textContent,/Calibration passed/);assert.match(p.role("result-details").textContent,/rotations per pixel/);
  assert.equal(p.role("calibrate").disabled,false); await p.role("calibrate").click();
  assert.deepEqual(p.calls.map(call=>call[0]),["calibration/fit"]);
});

test("recording and live capture refuse a hardware objective different from the editing draft", async () => {
  const p=setup(state({objective:"20x",observation:{...observation(),objective:"20x"}}));p.role("tab-xy").click();
  p.role("pixel-x").type("500");p.role("pixel-y").type("400");
  assert.equal(p.role("record").disabled,true);assert.equal(p.role("capture").disabled,true);assert.match(p.role("objective-help").textContent,/This draft is for 5x/);
  await p.role("record").click();await p.role("capture").click();assert.equal(p.calls.length,0);
  p.role("tab-offset").click();assert.equal(p.role("capture").disabled,false);
});

test("editing a historical point uses its immutable image and sends its ID, not latest frame",async()=>{
  const initial=state({calibration:{xy:calibration("xy",{progress:{"5x":{points:[sample()]}}}),offset:calibration("offset")}});
  const p=setup(initial);p.role("tab-xy").click();p.role("edit-point-point1").click();
  assert.equal(p.role("image").getAttribute("src"),"/lab/api/console/ws/sample-search/image/old1");assert.equal(p.role("historical").hidden,false);
  p.role("pixel-x").type("501.");p.ui._test.apply({...initial,observation:observation("new2")});
  assert.equal(p.role("pixel-x").value,"501.");assert.match(p.role("image").getAttribute("src"),/old1$/);
  await p.role("savePoint").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["calibration/point-edit",{objective:"5x",id:"point1",pixel:[501,400]}]);
  await p.role("delete-point-point1").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["calibration/point-delete",{objective:"5x",id:"point1"}]);
  p.role("latest").click();assert.match(p.role("image").getAttribute("src"),/frame1$/);
});
test("new observation clears only the latest image mark; duplicate frame cannot be marked twice",()=>{
  const p=setup();p.role("tab-xy").click();p.role("pixel-x").type("500");p.role("pixel-y").type("400");assert.equal(p.role("record").disabled,false);
  p.ui._test.apply(state({calibration:{xy:calibration("xy",{progress:{"5x":{points:[sample("p1","frame1")]}}}),offset:calibration("offset")}}));assert.equal(p.role("record").disabled,true);
  p.ui._test.apply(state({observation:observation("frame2")}));assert.equal(p.role("pixel-x").value,"");assert.equal(p.role("record").disabled,true);
});
test("independent profile lists send kind and safe revision semantics",async()=>{
  const initial=state({calibration:{xy:calibration("xy",{loaded_revision:7}),offset:calibration("offset")}});
  const p=setup(initial);p.role("tab-xy").click();p.role("name").type("Updated XY");await p.role("save").click();
  assert.deepEqual(p.calls.at(-1).slice(0,2),["profile/save",{kind:"xy",objective:"5x",name:"Updated XY",as_new:false,expected_revision:7}]);
  await p.role("copy").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["profile/save",{kind:"xy",objective:"5x",name:"xy draft",as_new:true}]);
  await p.role("edit-profile-xy1").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["profile/load",{kind:"xy",objective:"5x",id:"xy1"}]);
  p.role("tab-offset").click();assert.equal(p.role("edit-profile-xy1"),undefined);
  await p.role("delete-profile-offset1").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["profile/delete",{kind:"offset",id:"offset1"}]);
});
test("new profiles use supplied dated defaults when draft absent",async()=>{
  const p=setup(state({calibration:{xy:calibration("xy",{draft:null}),offset:calibration("offset",{draft:null})}}));p.role("tab-xy").click();
  assert.equal(p.role("name").value,"XY Calibration 5x 2026-12-01");await p.role("new").click();
  assert.deepEqual(p.calls.at(-1).slice(0,2),["profile/new",{kind:"xy",objective:"5x",name:"XY Calibration 5x 2026-12-01"}]);
});
test("upload preserves original JSON text and download uses kind route",async()=>{
  const p=setup();p.role("tab-offset").click();const original='{"name":"first","name":"second"}';
  await p.role("upload").listeners.change({target:{files:[{size:original.length,text:async()=>original}],value:"x.json"}});
  assert.deepEqual(p.calls.at(-1).slice(0,2),["profile/upload",{kind:"offset",profile:original}]);
  await p.role("download-offset1").click();assert.equal(p.calls.at(-1)[0],"profile/offset/offset1");assert.deepEqual(p.revoked,["blob:test"]);
});
test("legacy import is explicit and kind scoped",async()=>{
  const p=setup(state({legacy_profiles:[{id:"old",name:"Old calibration"}]}));p.role("tab-xy").click();assert.equal(p.calls.length,0);
  await p.role("import-offset-old").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["profile/import-legacy",{kind:"offset",id:"old"}]);
});
test("offset positions record the actual lens without an image, mark or selected XY profile",async()=>{
  const initial=offsetState({observation:null,objective:"20x"});
  initial.calibration.offset.recording.objective="20x";
  const p=setup(initial);p.role("tab-offset").click();
  assert.equal(p.role("center").disabled,true);
  assert.equal(p.role("offset-record").disabled,false);
  assert.equal(p.role("offset-record").textContent,"Record 20x position");
  assert.equal(p.role("offset-actions").hidden,false);
  assert.equal(p.role("raw-panel").hidden,true);
  assert.match(p.role("next").textContent,/Adjust manually, then record/);
  assert.match(p.role("offset-positions").textContent,/5x.*20x.*50x/);
  assert.doesNotMatch(p.role("offset-positions").textContent,/trial|RMS|pair/);
  await p.role("offset-record").click();
  assert.deepEqual(p.calls.map(call=>call.slice(0,2)),[["offset/record",{objective:"20x"}]]);
  assert.match(p.role("draft-state").textContent,/Unsaved changes/);
});

test("centering accepts an off-center landmark and blocks repeat submits through asynchronous completion", async () => {
  let accept;
  const response = new Promise(resolve => { accept = resolve; });
  const initial = offsetState(), p = setup(initial, path => path === "offset/center" ? response : initial);
  p.role("tab-offset").click(); p.role("pixel-x").type("100"); p.role("pixel-y").type("150");
  assert.equal(p.role("center").textContent, "Center feature"); assert.equal(p.role("center").disabled, false);
  assert.match(p.role("point-note").textContent, /selected 5x XY calibration/);
  const request = p.role("center").click(); await p.role("center").click();
  assert.deepEqual(p.calls.map(call => call.slice(0, 2)), [["offset/center", {observation_id:"frame1",pixel:[100,150]}]]);
  for (const role of ["center", "offset-record", "capture", "pixel-x", "review-20x", "selectObjective", "select-5x", "save"]) assert.equal(p.role(role).disabled, true, role);
  assert.equal(p.role("stop").disabled, false); assert.equal(p.ui._test.shown(), null);
  accept(offsetState({observation:null,operation:{action:"offset/center",status:"running",progress:{phase:"centering"}}})); await request;
  assert.match(p.role("status-text").textContent, /Moving the selected landmark/); assert.equal(p.role("center").disabled, true);
  p.ui._test.apply(offsetState({observation:null,operation:{action:"offset/center",status:"completed",message:"Rough centering finished. Adjust manually, then record."}}));
  assert.equal(p.role("status-text").textContent, "Rough centering finished. Adjust manually, then record."); assert.equal(p.role("center").disabled, true);
  assert.equal(p.role("capture").disabled, false); assert.match(p.role("point-note").textContent, /Adjust the feature manually/);
  assert.equal(p.role("offset-record").disabled,false);
  assert.match(p.role("offset-position-5x").textContent,/Not recorded/);
  assert.doesNotMatch(p.role("draft-state").textContent,/Unsaved changes/);
  p.ui._test.apply(initial); assert.equal(p.ui._test.shown(), null); assert.equal(p.role("center").disabled, true);
  p.ui._test.apply(offsetState({observation:{...observation("fresh2"),capture_kind:"offset"}}));
  assert.equal(p.role("pixel-x").value, ""); assert.equal(p.role("center").disabled, true);
  p.role("pixel-x").type("900"); p.role("pixel-y").type("600"); assert.equal(p.role("center").disabled, false);
});

test("failed centering reports the cause and requires a fresh frame before another move", async () => {
  const p = setup(offsetState(), () => offsetState({observation:null,operation:{action:"offset/center",status:"running"}}));
  p.role("tab-offset").click(); p.role("pixel-x").type("100"); p.role("pixel-y").type("100"); await p.role("center").click();
  p.ui._test.apply(offsetState({observation:null,operation:{action:"offset/center",status:"failed",message:"Stage feedback unavailable."}}));
  assert.equal(p.role("status-text").textContent, "Stage feedback unavailable.");
  assert.match(p.role("point-note").textContent, /Click the live image again/); assert.equal(p.role("center").disabled, true);
  assert.equal(p.role("stop").disabled, false); assert.equal(p.role("capture").disabled, false);
  await p.role("center").click(); assert.equal(p.calls.length, 1);
});

test("centering requires the saved XY mapping for the captured objective and explains missing mappings", async () => {
  const p = setup(offsetState({objective:"20x",observation:{...observation(),objective:"20x",capture_kind:"offset"},calibration:{xy:calibration("xy"),offset:calibration("offset",{centering:{ready:false,objective:"20x",message:"Raw image dimensions differ."}})}}));
  p.role("tab-offset").click(); await p.role("review-50x").click();
  p.role("pixel-x").type("500"); p.role("pixel-y").type("400");
  assert.equal(p.role("center").disabled, true); assert.match(p.role("point-note").textContent, /saved 20x XY calibration/);
  assert.match(p.role("point-note").textContent, /Raw image dimensions differ/);
  await p.role("center").click(); assert.equal(p.calls.length, 0);
  assert.match(p.role("next").textContent, /same feature at each lens/);
});

test("Lens Offsets explains turret mismatch beside the live controls and keeps manual recording available", async () => {
  const initial = offsetState(), live = liveFixture();
  const captured = offsetState({ observation: { ...observation("fresh"), capture_kind: "offset" } });
  Object.assign(captured.calibration.offset.centering, {
    ready: false, mismatches: ["turret_profile_id", "turret_profile_revision"]
  });
  const p = setup(initial, path => path === "capture" ? captured : initial, { environment: live.environment });
  await p.ui.show(); p.role("tab-offset").click(); p.calls.length = 0;
  await p.ui._test.liveClick({ clientX: 150, clientY: 150, target: {} });
  assert.match(p.role("live-help").textContent, /xy saved.*different turret calibration/);
  assert.equal(p.role("center").disabled, true);
  assert.equal(p.role("offset-record").disabled, false);
  await p.role("center").click();
  assert.deepEqual(p.calls.map(call => call[0]), ["capture"]);
  p.lang("zh"); assert.match(p.role("live-help").textContent, /不同的转盘校准/);
  p.lang("en");
  p.ui._test.apply(offsetState({ observation: captured.observation }));
  assert.equal(p.role("center").disabled, false);
  assert.match(p.role("live-help").textContent, /Feature selected/);
  p.role("tab-xy").click();
  assert.doesNotMatch(p.role("live-help").textContent, /Feature selected|turret calibration/);
  p.ui.hide();
});

test("only rough centering can use the saved turret exception, with a warning before the move", async () => {
  const live = liveFixture(2592, 1944), initial = offsetState({ observation: null });
  const frame = { ...observation("fresh"), width: 2592, height: 1944, capture_kind: "offset" };
  const captured = offsetState({ observation: frame });
  const mismatches = ["turret_profile_id", "turret_profile_revision"];
  captured.calibration.xy.selected_ids["5x"] = "xy1";
  captured.calibration.xy.compatibility_by_objective["5x"] = { compatible: false, mismatches };
  Object.assign(captured.calibration.offset.centering, { warning: "saved_turret_changed", mismatches });
  const p = setup(initial, path => path === "capture" ? captured : initial, { environment: live.environment });
  await p.ui.show(); p.role("tab-offset").click(); p.calls.length = 0;
  await p.ui._test.liveClick({ clientX: 125, clientY: 250, target: {} });
  assert.equal(p.role("center").disabled, false);
  assert.match(p.role("live-help").textContent, /xy saved.*rough alignment only/);
  assert.match(p.role("selected-5x").textContent, /Rough centering only/);
  p.lang("zh"); assert.match(p.role("live-help").textContent, /粗略对齐/);
  p.lang("en"); p.role("tab-xy").click();
  assert.doesNotMatch(p.role("selected-5x").textContent, /Rough centering only/);
  p.role("tab-offset").click();
  assert.deepEqual(p.calls.map(call => call[0]), ["capture"]);
  await p.role("center").click();
  assert.deepEqual(p.calls[1].slice(0, 2), ["offset/center", { observation_id: "fresh", pixel: [648, 972] }]);
  assert.equal(p.role("center").disabled, true);
  assert.doesNotMatch(p.role("live-help").textContent, /rough alignment only/);
  p.ui.hide();
});

test("one coordinate for each lens completes offsets and ordinary draft incompleteness is not an error", () => {
  const initial=offsetState({observation:null});
  initial.calibration.offset.draft_compatibility={compatible:false,mismatches:["calibration_incomplete"]};
  const p=setup(initial);p.role("tab-offset").click();
  assert.equal(p.role("draft-compatibility").hidden,true);
  assert.equal(p.role("offset-trials"),undefined);
  assert.equal(p.role("save").disabled,false);
  const completed=structuredClone(initial),offset=completed.calibration.offset;
  offset.positions={"5x":{position_rotations:{x:4,y:8}},"20x":{position_rotations:{x:4.1,y:8.2}},"50x":{position_rotations:{x:4.2,y:8.3}}};
  offset.progress={"20x":{ready:true,offset_rotations:[.1,.2]},"50x":{ready:true,offset_rotations:[.2,.3]}};
  offset.complete=true;
  p.ui._test.apply(completed);
  assert.match(p.role("next").textContent,/All 3 lens positions are recorded.*Save the profile/);
  assert.match(p.role("offset-position-5x").textContent,/4.0000 \/ 8.0000/);
  assert.match(p.role("offset-position-20x").textContent,/Offset from 5x.*0.1000 \/ 0.2000/);
  assert.equal(p.role("offset-record").textContent,"Update 5x position");
  assert.equal(p.role("save").disabled,false);
});
test("record position follows fresh actual-lens readiness and preserves Stop during blocking conditions", async () => {
  const p=setup(offsetState({observation:null}));p.role("tab-offset").click();
  for(const change of [
    value=>{value.has_control=false;}, value=>{value.operation={status:"running",action:"offset/center"};},
    value=>{value.stage_ready=false;}, value=>{value.objective="20x";},
    value=>{value.calibration.offset.recording={ready:false,objective:"5x",message:"Wait for stationary stage readings."};}
  ]){
    const next=offsetState({observation:null});change(next);p.ui._test.apply(next);
    assert.equal(p.role("offset-record").disabled,true);assert.equal(p.role("stop").disabled,false);
    await p.role("offset-record").click();
  }
  assert.deepEqual(p.calls,[]);assert.match(p.role("offset-record-help").textContent,/stationary stage readings/);
  p.ui._test.apply(offsetState({observation:null}));assert.equal(p.role("offset-record").disabled,false);
});
test("older offset measurements remain visible without inventing a measured position", () => {
  const initial=offsetState();initial.calibration.offset.draft.schema_version=1;
  initial.calibration.offset.progress={"20x":{offset_count:2,ready:true,offset_rotations:[.1,.2]},"50x":{offset_count:2,ready:true,offset_rotations:[.2,.3]}};
  const p=setup(initial);p.role("tab-offset").click();
  assert.equal(p.role("offset-legacy-help").hidden,false);
  assert.match(p.role("offset-position-20x").textContent,/Not recorded.*—.*Offset from 5x.*0.1000/);
  assert.doesNotMatch(p.role("offset-positions").textContent,/trial|RMS|2 \/ 2/);
});

const editableOffsets = () => {
  const value=offsetState({has_control:false,observation:null,stage_ready:false});
  value.calibration.offset.positions={"5x":{position_rotations:{x:4,y:8}},"20x":{position_rotations:{x:4.1,y:8.2}},"50x":{position_rotations:{x:4.2,y:8.3}}};
  value.calibration.offset.progress={"20x":{ready:true,reference_objective:"5x",offset_rotations:[.1,.2]},"50x":{ready:true,reference_objective:"20x",offset_rotations:[.1,.1]}};
  value.calibration.offset.complete=true;
  return value;
};

test("each recorded lens position can edit its draft coordinates without live control or saving the profile",async()=>{
  for(const lens of ["5x","20x","50x"]){
    const initial=editableOffsets(),updated=structuredClone(initial);
    updated.calibration.offset.positions[lens]={position_rotations:{x:4.125,y:8.25},source:"operator_edit"};
    const p=setup(initial,()=>updated);p.role("tab-offset").click();
    assert.match(p.role("offset-position-5x").textContent,/Offset from 5x.*0.0000 \/ 0.0000/);
    assert.equal(p.role("offset-edit-"+lens).disabled,false);await p.role("offset-edit-"+lens).click();
    assert.equal(p.role("offset-edit-"+lens+"-x").value,String(initial.calibration.offset.positions[lens].position_rotations.x));
    p.role("offset-edit-"+lens+"-x").type("4.125");p.role("offset-edit-"+lens+"-y").type("8.25");
    assert.deepEqual(p.calls,[]);await p.role("offset-apply-"+lens).click();
    assert.deepEqual(p.calls.map(call=>call.slice(0,2)),[["offset/position-edit",{objective:lens,position_rotations:{x:4.125,y:8.25}}]]);
    assert.equal(p.role("offset-editor-"+lens),undefined);assert.match(p.role("offset-position-"+lens).textContent,/Operator-edited.*4.1250 \/ 8.2500/);
    assert.match(p.role("draft-state").textContent,/Unsaved changes/);assert.equal(p.role("save").disabled,false);
  }
});

test("offset edit inputs survive polls language and tabs while Cancel restores saved values locally",async()=>{
  const initial=editableOffsets(),p=setup(initial);p.role("tab-offset").click();p.role("offset-edit-20x").click();
  p.role("offset-edit-20x-x").type("-");p.role("offset-edit-20x-y").type("8.");
  p.ui._test.apply(structuredClone(initial));p.lang("zh");p.role("tab-xy").click();p.role("tab-offset").click();
  assert.equal(p.role("offset-edit-20x-x").value,"-");assert.equal(p.role("offset-edit-20x-y").value,"8.");
  await p.role("offset-cancel-20x").click();assert.equal(p.role("offset-editor-20x"),undefined);
  p.role("offset-edit-20x").click();assert.equal(p.role("offset-edit-20x-x").value,"4.1");assert.equal(p.role("offset-edit-20x-y").value,"8.2");assert.deepEqual(p.calls,[]);
});

test("invalid offset coordinate edits report a clear local error and preserve the typed values",async()=>{
  const p=setup(editableOffsets());p.role("tab-offset").click();p.role("offset-edit-5x").click();
  for(const value of ["", "-", "NaN", "Infinity", "1e999"]){
    p.role("offset-edit-5x-x").type(value);await p.role("offset-apply-5x").click();
    assert.match(p.role("error-message").textContent,/finite X and Y coordinates/);assert.equal(p.role("offset-edit-5x-x").value,value);
    await p.role("dismiss").click();assert.equal(p.role("error").hidden,true);
  }
  assert.deepEqual(p.calls,[]);
});

test("offset metadata editing respects busy state and does not infer missing or ambiguous historical positions",async()=>{
  const p=setup(editableOffsets());p.role("tab-offset").click();p.role("offset-edit-20x").click();
  for(const change of [{scan_busy:true},{operation:{status:"running",action:"capture"}}]){
    p.ui._test.apply({...editableOffsets(),...change});
    assert.equal(p.role("offset-edit-20x-x").disabled,true);assert.equal(p.role("offset-apply-20x").disabled,true);assert.equal(p.role("offset-edit-50x").disabled,true);assert.equal(p.role("stop").disabled,false);
  }
  const missing=editableOffsets();missing.calibration.offset.positions["50x"]=null;missing.calibration.offset.positions["5x"].position_rotations.x=null;
  p.ui._test.apply(missing);assert.equal(p.role("offset-edit-50x").disabled,true);assert.equal(p.role("offset-edit-5x").disabled,true);
  assert.match(p.role("offset-position-50x").textContent,/Not recorded.*Offset from 20x.*0.1000/);assert.deepEqual(p.calls,[]);
});

test("loading or creating an offset draft clears stale numeric edits even if a profile ID is reused",async()=>{
  const initial=editableOffsets(),p=setup(initial);p.role("tab-offset").click();p.role("offset-edit-20x").click();p.role("offset-edit-20x-x").type("99.");
  await p.role("edit-profile-offset1").click();assert.equal(p.role("offset-editor-20x"),undefined);
  p.role("offset-edit-20x").click();assert.equal(p.role("offset-edit-20x-x").value,"4.1");p.role("offset-edit-20x-x").type("88.");
  const next=editableOffsets();next.calibration.offset.draft.id="another-profile";p.ui._test.apply(next);assert.equal(p.role("offset-editor-20x"),undefined);
  p.role("offset-edit-20x").click();p.role("offset-edit-20x-x").type("77.");await p.role("new").click();assert.equal(p.role("offset-editor-20x"),undefined);
  assert.deepEqual(p.calls.map(call=>call[0]),["profile/load","profile/new"]);
});

test("failed offset edit retains input and reports the server error without another mutation",async()=>{
  const p=setup(editableOffsets(),path=>{if(path==="offset/position-edit")throw Error("Invalid rotation value.");return editableOffsets();});p.role("tab-offset").click();p.role("offset-edit-50x").click();p.role("offset-edit-50x-x").type("99.123");
  await p.role("offset-apply-50x").click();assert.equal(p.role("offset-edit-50x-x").value,"99.123");assert.match(p.role("error-message").textContent,/Invalid rotation value/);
  assert.deepEqual(p.calls.map(call=>call[0]),["offset/position-edit"]);
});

test("20x and 50x edit signed offsets directly while 5x remains the fixed zero reference",async()=>{
  for(const lens of ["20x","50x"]){
    const initial=editableOffsets(),updated=structuredClone(initial);
    const reference=lens==="20x"?"5x":"20x",base=initial.calibration.offset.positions[reference].position_rotations;
    updated.calibration.offset.positions[lens]={position_rotations:{x:base.x-.025,y:base.y+.05},source:"operator_edit"};
    updated.calibration.offset.progress[lens]={ready:true,reference_objective:reference,offset_rotations:[-.025,.05]};
    const p=setup(initial,()=>updated);p.role("tab-offset").click();
    assert.equal(p.role("offset-value-edit-5x"),undefined);assert.equal(p.role("offset-value-edit-"+lens).disabled,false);
    p.role("offset-value-edit-"+lens).click();
    assert.equal(p.role("offset-edit-"+lens+"-x").value,String(initial.calibration.offset.progress[lens].offset_rotations[0]));
    assert.match(p.role("offset-editor-"+lens).textContent,/Offset X \(rot\).*Offset Y \(rot\)/);assert.ok(p.role("offset-editor-"+lens).textContent.includes("relative to "+reference));
    p.role("offset-edit-"+lens+"-x").type("-0.025");p.role("offset-edit-"+lens+"-y").type("0.05");
    assert.deepEqual(p.calls,[]);await p.role("offset-apply-"+lens).click();
    assert.deepEqual(p.calls.map(call=>call.slice(0,2)),[["offset/value-edit",{objective:lens,reference_objective:reference,offset_rotations:[-.025,.05]}]]);
    assert.equal(p.role("offset-editor-"+lens),undefined);assert.match(p.role("offset-position-"+lens).textContent,/Operator-edited.*-0.0250 \/ 0.0500/);
    assert.ok(p.role("offset-position-"+lens).textContent.includes((base.x-.025).toFixed(4)+" / "+(base.y+.05).toFixed(4)));
    assert.match(p.role("draft-state").textContent,/Unsaved changes/);assert.equal(p.role("save").disabled,false);
  }
});

test("relative offset drafts retain partial input and mode across polls language and tabs and Cancel sends nothing",async()=>{
  const initial=editableOffsets(),p=setup(initial);p.role("tab-offset").click();p.role("offset-value-edit-20x").click();
  p.role("offset-edit-20x-x").type("-");p.role("offset-edit-20x-y").type("0.");
  p.ui._test.apply(structuredClone(initial));p.lang("zh");p.role("tab-xy").click();p.role("tab-offset").click();
  assert.equal(p.role("offset-edit-20x-x").value,"-");assert.equal(p.role("offset-edit-20x-y").value,"0.");
  p.lang("en");assert.match(p.role("offset-editor-20x").textContent,/Offset X \(rot\)/);
  await p.role("offset-apply-20x").click();assert.match(p.role("error-message").textContent,/finite X and Y offsets/);assert.deepEqual(p.calls,[]);
  p.role("offset-cancel-20x").click();p.role("offset-edit-20x").click();
  assert.equal(p.role("offset-edit-20x-x").value,"4.1");assert.doesNotMatch(p.role("offset-editor-20x").textContent,/Offset X/);assert.deepEqual(p.calls,[]);
});

test("relative offset editing needs both recorded positions and retains busy exclusion without requiring hardware control",async()=>{
  const initial=editableOffsets(),p=setup(initial);p.role("tab-offset").click();
  for(const lens of ["20x","50x"]){
    const missing=editableOffsets();missing.calibration.offset.positions[lens]=null;p.ui._test.apply(missing);
    assert.equal(p.role("offset-value-edit-50x").disabled,true);assert.match(p.role("offset-value-edit-50x").getAttribute("title"),/Record both/);
  }
  p.ui._test.apply(initial);p.role("offset-value-edit-50x").click();
  for(const change of [{scan_busy:true},{operation:{status:"running",action:"capture"}}]){
    p.ui._test.apply({...editableOffsets(),...change});assert.equal(p.role("offset-edit-50x-x").disabled,true);assert.equal(p.role("offset-apply-50x").disabled,true);assert.equal(p.role("stop").disabled,false);
  }
  const missingBase=editableOffsets();missingBase.calibration.offset.positions["20x"]=null;p.ui._test.apply(missingBase);assert.equal(p.role("offset-apply-50x").disabled,true);
  p.ui._test.apply(initial);assert.equal(p.role("offset-apply-50x").disabled,false);assert.deepEqual(p.calls,[]);
});

test("50x offset editing follows its 20x reference even when 5x is absent and prefers normalized legacy progress",async()=>{
  const initial=editableOffsets();initial.calibration.offset.draft.schema_version=4;
  initial.calibration.offset.progress["50x"].fit={offset_rotations:[.2,.3]};
  initial.calibration.offset.positions["5x"]=null;
  const p=setup(initial);p.role("tab-offset").click();
  assert.equal(p.role("offset-value-edit-20x").disabled,true);assert.equal(p.role("offset-value-edit-50x").disabled,false);
  assert.match(p.role("offset-position-50x").textContent,/Offset from 20x.*0.1000 \/ 0.1000/);
  p.role("offset-value-edit-50x").click();assert.equal(p.role("offset-edit-50x-x").value,"0.1");assert.equal(p.role("offset-edit-50x-y").value,"0.1");
  assert.match(p.role("offset-editor-50x").textContent,/relative to 20x/);assert.deepEqual(p.calls,[]);
});

test("Lens Offsets layout keeps live actions and compact device controls above full-width profiles and lens cards",()=>{
  const p=setup(editableOffsets());p.role("tab-offset").click();
  const contains=(root,node)=>walk(root).includes(node);
  assert.equal(contains(p.role("equipment"),p.role("live-panel")),true);
  assert.equal(contains(p.role("live-panel"),p.role("center")),true);assert.equal(contains(p.role("live-panel"),p.role("offset-record")),true);
  assert.equal(contains(p.role("microscope-controls"),p.role("jog-panel")),true);
  assert.equal(contains(p.role("equipment"),p.role("profile-card")),false);
  assert.equal(contains(p.role("equipment"),p.role("offset-positions")),false);
  assert.equal(contains(p.role("offset-details"),p.role("profile-card")),true);assert.equal(contains(p.role("offset-details"),p.role("offset-positions")),true);
  assert.equal(contains(p.role("offset-evidence"),p.role("raw-panel")),true);
  for(const tab of ["xy","offset","acquisition","offset"]){
    p.role("tab-"+tab).click();
    assert.equal(walk(p.root).filter(node=>node.getAttribute("data-role")==="ss-jog-panel").length,1);
    assert.equal(walk(p.root).filter(node=>node.getAttribute("data-role")==="ss-profile-card").length,1);
    assert.equal(p.role("offset-details").hidden,tab!=="offset");
    assert.equal(contains(p.role(tab==="offset"?"microscope-controls":"live-panel"),p.role("jog-panel")),true);
  }
  assert.deepEqual(p.calls,[]);
});
test("Stop stays enabled and late command response cannot replace stopped state",async()=>{
  let resolve;const deferred=new Promise(done=>{resolve=done;});
  const p=setup(state(),path=>path==="capture"?deferred:{...state({has_control:false}),stop:{stage:"confirmed",microscope:"unconfirmed"}});
  const capture=p.role("capture").click();assert.equal(p.role("stop").disabled,false);await p.role("stop").click();
  assert.match(p.role("stop-results").textContent,/Stage: confirmed/);assert.match(p.role("stop-results").textContent,/Microscope: unconfirmed/);
  resolve(state());await capture;assert.equal(p.ui._test.state().has_control,false);assert.equal(p.role("capture").disabled,true);await p.role("stop").click();
});
test("raw image pixels and focus ROI remain bounded",async()=>{
  assert.deepEqual(search.logic.pixelAt({clientX:160,clientY:120},{left:10,top:20,width:300,height:200},1200,800),[600,400]);
  assert.equal(search.logic.validPixel([1000,400],observation()),false);
  const p=setup();await p.role("autofocus").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["autofocus",{focus_roi:{x:0.1,y:0.1,width:0.8,height:0.8}}]);
  p.role("roi-width").type("1");await p.role("autofocus").click();assert.equal(p.calls.length,1);
});
test("selection readiness, mismatches and missing evidence stay distinct",()=>{
  const p=setup(state({observation:{...observation(),position_rotations:{x:null,y:8,insert:null}},calibration:{xy:calibration("xy",{selected_ids:{"5x":"xy1"},compatibility_by_objective:{"5x":{compatible:false,mismatches:["camera_session"]}}}),offset:calibration("offset")}}));
  assert.equal(p.role("position-x").textContent,"—");assert.match(p.role("selected-5x").textContent,/Ready.*Bindings do not match.*Camera session/);assert.match(p.role("selected-offset").textContent,/No profile selected/);
});

test("unready stage blocks calibration marks while capture can request backend settlement",()=>{
  const p=setup(state({stage_ready:false,stage_message:"Check axis references in Motion."}));p.role("tab-xy").click();p.role("pixel-x").type("500");p.role("pixel-y").type("400");
  assert.equal(p.role("capture").disabled,false);assert.equal(p.role("record").disabled,true);assert.equal(p.role("stage-help").hidden,false);
  p.role("tab-offset").click();assert.equal(p.role("capture").disabled,false);assert.equal(p.role("center").disabled,true);assert.equal(p.role("stop").disabled,false);
  p.role("tab-acquisition").click();assert.equal(p.role("capture").disabled,false);assert.equal(p.role("stage-help").hidden,true);
});
test("missing historical image preserves measured coordinates and numeric editing",async()=>{
  const p=setup(state({calibration:{xy:calibration("xy",{progress:{"5x":{points:[sample()]}}}),offset:calibration("offset")}}));p.role("tab-xy").click();p.role("edit-point-point1").click();
  p.role("image").listeners.error();assert.match(p.root.textContent,/saved image is unavailable/);assert.equal(p.role("position-x").textContent,"4.0000");
  p.role("pixel-x").type("499");await p.role("savePoint").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["calibration/point-edit",{objective:"5x",id:"point1",pixel:[499,400]}]);
});
test("wide and tall intrinsic images retain full raw-image coordinates",()=>{
  assert.deepEqual(search.logic.pixelAt({clientX:400,clientY:100},{left:0,top:0,width:800,height:200},4000,1000),[2000,500]);
  assert.deepEqual(search.logic.pixelAt({clientX:100,clientY:400},{left:0,top:0,width:200,height:800},1000,4000),[500,2000]);
});
test("copied profiles do not share unsaved landmark edit buffers",async()=>{
  const initial=state({calibration:{xy:calibration("xy",{progress:{"5x":{points:[sample()]}}}),offset:calibration("offset")}});
  const p=setup(initial);p.role("tab-xy").click();p.role("edit-point-point1").click();p.role("pixel-x").type("499.");
  const copy=structuredClone(initial);copy.calibration.xy.draft.id="copy";copy.calibration.xy.progress["5x"].points[0].pixel=[505,400];p.ui._test.apply(copy);p.role("edit-point-point1").click();
  assert.equal(p.role("pixel-x").value,"505");p.role("pixel-x").type("510.");p.response(copy);await p.role("edit-profile-xy1").click();p.role("edit-point-point1").click();assert.equal(p.role("pixel-x").value,"505");
});

test("a frame from another calibration tab must be recaptured before recording",()=>{const p=setup();p.role("tab-offset").click();p.role("pixel-x").type("500");p.role("pixel-y").type("400");assert.equal(p.role("center").disabled,true);assert.match(p.role("point-note").textContent,/Capture a new frame/);p.ui._test.apply(state({observation:{...observation(),capture_kind:null}}));p.role("tab-xy").click();assert.equal(p.role("record").disabled,true);});

function liveFixture(width=1000,height=800) {
  const media=el("video");Object.assign(media,{videoWidth:width,videoHeight:height,readyState:4,getBoundingClientRect:()=>({left:0,top:0,width:500,height:500})});
  const stage=el("div",{class:"lcam-stage"},media),tile=el("figure",{},stage);tile.querySelector=selector=>selector===".lcam-stage"?stage:media;let created=0,stops=0;
  tile.labCameras={stop:()=>stops++};
  return {tile,media,environment:{LabCameras:{tile:(view,options)=>{assert.equal(view,"microscope");assert.equal(options.preferH264,true);created++;return tile;}}},created:()=>created,stops:()=>stops};
}
test("Lens Offsets shows fixed center guides and marks only image content without starting a move", async () => {
  let accept;
  const response = new Promise(resolve => { accept = resolve; }), live = liveFixture();
  const initial = offsetState(), p = setup(initial, path => path === "capture" ? response : initial, {environment:live.environment});
  await p.ui.show(); p.calls.length = 0; p.role("tab-offset").click();
  assert.equal(p.role("live-center").hidden, false); assert.equal(p.role("image-center").hidden, false);
  assert.equal(p.role("live-center").getAttribute("aria-hidden"), "true");
  await p.ui._test.liveClick({clientX:250,clientY:20,target:{}}); assert.equal(p.calls.length, 0);
  const capture = p.ui._test.liveClick({clientX:150,clientY:150,target:{}});
  assert.equal(p.role("live-marker").hidden, false); assert.equal(p.role("live-marker").getAttribute("style"), "left:30%;top:30%");
  accept(offsetState({observation:{...observation("marked"),capture_kind:"offset"}})); await capture;
  assert.equal(p.role("landmark-marker").hidden, false); assert.equal(p.role("landmark-marker").getAttribute("style"), "left:30%;top:25%");
  assert.equal(p.role("live-marker").hidden, true); assert.equal(p.role("center").disabled, false);
  assert.deepEqual(p.calls.map(call => call[0]), ["capture"]);
  p.role("tab-xy").click(); assert.equal(p.role("image-center").hidden, true); assert.equal(p.role("live-center").hidden, true);
  p.role("tab-offset").click(); p.lang("zh");
  assert.equal(walk(p.root).filter(node => node.getAttribute("data-role") === "ss-live-center").length, 1);
  assert.equal(p.role("center").textContent, "居中特征"); assert.deepEqual(p.calls.map(call => call[0]), ["capture"]);
  p.ui.hide();
});
test("live tile stays mounted across tabs, polls, language and fresh evidence capture",async()=>{
  const live=liveFixture();const p=setup(state(),path=>path==="capture"?state({observation:observation("fresh")}):state(),{environment:live.environment});
  await p.ui.show();p.role("tab-xy").click();const click=p.ui._test.liveClick({clientX:250,clientY:250,target:{}});await click;
  assert.equal(p.role("pixel-x").value,"500");assert.equal(p.role("pixel-y").value,"400");assert.match(p.role("review-note").textContent,/Tentative/);
  assert.equal(p.calls.filter(call=>call[0]==="calibration/point").length,0);assert.equal(p.ui._test.shown().id,"fresh");
  p.role("tab-offset").click();p.lang("zh");assert.equal(live.created(),1);assert.equal(live.stops(),0);
  p.ui.hide();assert.equal(live.stops(),1);
});
test("live letterbox clicks are ignored and cropped fallback requires fresh still marking",async()=>{
  assert.equal(search.logic.containPoint({clientX:250,clientY:20},{left:0,top:0,width:500,height:500},1000,800),null);
  assert.deepEqual(search.logic.containPoint({clientX:250,clientY:250},{left:0,top:0,width:500,height:500},800,1000),[.5,.5]);
  const live=liveFixture(1296,968);const p=setup(state(),path=>path==="capture"?state({observation:{...observation("full"),width:2592,height:1944}}):state(),{environment:live.environment});
  await p.ui.show();p.role("tab-xy").click();await p.ui._test.liveClick({clientX:250,clientY:250,target:{}});
  assert.equal(p.role("pixel-x").value,"");assert.match(p.role("review-note").textContent,/different geometry/);assert.equal(p.role("record").disabled,true);p.ui.hide();
});
test("live selection is invalidated on tab change, lens change, hide and control loss",async()=>{
  for(const cancel of [p=>p.role("tab-offset").click(),p=>p.role("objective").change("20x"),p=>p.ui.hide(),p=>p.ui._test.apply(state({has_control:false}))]){
    let done;const deferred=new Promise(resolve=>done=resolve),live=liveFixture();
    const p=setup(state(),path=>path==="capture"?deferred:state(),{environment:live.environment});await p.ui.show();p.role("tab-xy").click();
    const action=p.ui._test.liveClick({clientX:250,clientY:250,target:{}});cancel(p);done(state({observation:observation("fresh")}));await action;
    assert.equal(p.role("pixel-x").value,"");p.ui.hide();
  }
});
test("running operations and active jog cannot capture or record a live selection",async()=>{
  const live=liveFixture();let active=null,change;const helper={create:options=>{change=options.onChange;return {get active(){return active;},ready:()=>true,limits:()=>({min:.001,max:.5}),setVisible(){},stop(){active=null;change(null);},update(){},start(){active={axis:"x"};change(active);}}}};
  const p=setup(state(),undefined,{environment:{...live.environment,SampleSearchJog:helper}});await p.ui.show();p.role("tab-xy").click();
  p.role("jog-left").listeners.pointerdown({button:0});await p.ui._test.liveClick({clientX:250,clientY:250,target:{}});
  assert.equal(p.calls.filter(call=>call[0]==="capture").length,0);assert.equal(p.role("record").disabled,true);
  p.role("jog-left").listeners.pointerup();p.ui._test.apply(state({operation:{status:"moving"}}));await p.ui._test.liveClick({clientX:250,clientY:250,target:{}});
  assert.equal(p.calls.filter(call=>call[0]==="capture").length,0);p.ui.hide();
});

test("asynchronous live capture maps only its later fresh frame, not its initial accepted response",async()=>{
  const live=liveFixture();const p=setup(state(),path=>path==="capture"?state({operation:{status:"capturing"}}):state(),{environment:live.environment});
  await p.ui.show();p.role("tab-xy").click();await p.ui._test.liveClick({clientX:150,clientY:250,target:{}});
  assert.equal(p.role("pixel-x").value,"");assert.match(p.role("review-note").textContent,/Capturing/);
  p.ui._test.apply(state({observation:observation("later")}));assert.equal(p.role("pixel-x").value,"300");assert.equal(p.role("pixel-y").value,"400");p.ui.hide();
});
test("lost shell lease blocks marking before the next Sample Search poll",async()=>{
  let owned=true;const p=setup(state(),undefined,{api:{owns:()=>owned}});p.role("tab-xy").click();p.role("pixel-x").type("500");p.role("pixel-y").type("400");owned=false;
  await p.role("record").click();assert.equal(p.calls.length,0);
});
test("own running hold keeps its active pointer button enabled",async()=>{
  let active=null,change;const helper={create:options=>{change=options.onChange;return {get active(){return active;},ready:()=>!active,limits:()=>({min:.001,max:.5}),setVisible(){},stop(){active=null;change(null);},update(){},start(axis,direction){active={axis,direction};change(active);}}}};
  const p=setup(state(),undefined,{environment:{SampleSearchJog:helper}});p.role("tab-xy").click();p.role("jog-left").listeners.pointerdown({button:0});assert.equal(p.role("jog-left").disabled,false);assert.equal(p.role("jog-right").disabled,true);
  p.role("jog-left").listeners.pointerup();assert.equal(p.role("jog-right").disabled,false);
});

test("jog controls are only shown in calibration tabs",()=>{
  const p=setup();assert.equal(p.role("jog-panel").hidden,true);p.role("tab-xy").click();assert.equal(p.role("jog-panel").hidden,false);p.role("tab-offset").click();assert.equal(p.role("jog-panel").hidden,false);p.role("tab-acquisition").click();assert.equal(p.role("jog-panel").hidden,true);
});

test("operation tab removes acquisition panels and coordinate preview while calibration retains its tools",async()=>{
  const live=liveFixture(),windowModule={create:()=>({mount(){},update(){},show(){},hide(){}})};
  const p=setup(state(),undefined,{environment:{...live.environment,SampleSearchWindow:windowModule}});
  const visibleText=node=>node.hidden?"":node.ownText+node.children.map(visibleText).join("");
  assert.equal(p.role("equipment").hidden,true);
  assert.doesNotMatch(visibleText(p.root),/Raw frame evidence|Coordinate preview|Live microscope|Microscope controls/);
  assert.equal(p.role("coordinate-preview"),undefined);assert.equal(p.role("calculate-adjustment"),undefined);
  for(const tab of ["xy","offset"]){p.role("tab-"+tab).click();assert.equal(p.role("equipment").hidden,false);assert.match(visibleText(p.root),/Live microscope/);assert.match(visibleText(p.root),/Raw frame evidence/);assert.match(visibleText(p.root),/Microscope controls/);assert.equal(p.role("capture").hidden,false);}
  p.role("tab-window").click();assert.match(visibleText(p.root),/Live microscope/);assert.match(visibleText(p.root),/Microscope controls/);assert.equal(p.role("raw-panel").hidden,true);assert.equal(p.role("capture").hidden,true);
  p.role("tab-acquisition").click();assert.doesNotMatch(visibleText(p.root),/Raw frame evidence|Coordinate preview|Live microscope|Microscope controls/);
  assert.equal(p.role("stop").disabled,false);assert.equal(p.calls.length,0);assert.equal(live.stops(),1);
});

test("search window reuses continuous video and XY jog without click capture or automatic movement",async()=>{
  const live=liveFixture(),starts=[],visibility=[];let active=null,change,windowShown=0,windowHidden=0;
  const windowModule={create:()=>({mount(){},update(){},show(){windowShown++;},hide(){windowHidden++;}})};
  const helper={create:options=>{change=options.onChange;return {get active(){return active;},ready:()=>true,limits:()=>({min:.001,max:.5}),setVisible:value=>visibility.push(value),stop(){active=null;change(null);},update(){},start(axis,direction,speed){starts.push({axis,direction,speed});active={axis,direction};change(active);}};}};
  const p=setup(state(),undefined,{environment:{...live.environment,SampleSearchWindow:windowModule,SampleSearchJog:helper}});await p.ui.show();p.role("tab-window").click();
  assert.equal(p.role("window").hidden,false);assert.equal(p.role("jog-panel").hidden,false);assert.equal(windowShown,1);assert.equal(visibility.at(-1),true);
  p.role("jog-speed-x").type("0.02");p.role("jog-left").listeners.pointerdown({button:0});assert.deepEqual(starts,[{axis:"x",direction:"cw",speed:"0.02"}]);p.role("jog-left").listeners.pointerup();
  await p.ui._test.liveClick({clientX:250,clientY:250,target:{}});assert.equal(p.calls.filter(c=>c[0]==="capture").length,0);
  p.role("tab-xy").click();p.role("tab-window").click();assert.equal(live.created(),1);assert.equal(live.stops(),0);assert.equal(p.role("jog-speed-x").value,"0.02");
  p.lang("zh");assert.match(p.role("tab-window").textContent,/搜索窗口/);assert.equal(live.created(),1);
  p.ui.hide();assert.equal(live.stops(),1);assert(windowHidden>0);assert.equal(visibility.at(-1),false);
});

test("XY jog needs only the stage lease while calibration captures still need both leases",()=>{
  let stageOwned=true, started=0;
  const helper={create:()=>({active:null,ready:()=>stageOwned,limits:()=>({min:.001,max:.6}),setVisible(){},stop(){},update(){},start(){started++;}})};
  const p=setup(state({has_control:false}),undefined,{environment:{SampleSearchJog:helper},api:{owns:device=>device==="stage"&&stageOwned}});
  p.role("tab-xy").click();
  assert.equal(p.role("jog-left").disabled,false);
  assert.equal(p.role("capture").disabled,true);
  p.role("jog-left").listeners.pointerdown({button:0});assert.equal(started,1);
  stageOwned=false;p.ui._test.apply(state({has_control:false}));
  assert.equal(p.role("jog-left").disabled,true);
  assert.match(p.root.textContent,/Take stage control before/);
  p.role("jog-left").listeners.pointerdown({button:0});assert.equal(started,1);
});


test("existing affine profiles restore capture, point editing, deletion and explicit calculation", async () => {
  const points = Array.from({length:4}, (_,i) => sample("p"+i, "f"+i));
  const draft = {id:"saved-affine",schema_version:2,method:"affine",name:"Earlier 5x"};
  const p = setup(state({calibration:{xy:calibration("xy",{draft,loaded_revision:2,progress:{"5x":{points,fit:{ready:true,matrix_rotations_per_px:[[.001,.0002],[-.0003,.002]]}}}}),offset:calibration("offset")}}));
  p.role("tab-xy").click();
  assert.equal(p.role("legacy-method").hidden,true);
  assert.equal(p.role("calibrate").hidden,false);
  assert.equal(p.role("calibrate").disabled,false);
  assert.equal(p.role("capture").disabled,false);
  p.role("edit-point-p1").click();
  assert.equal(p.role("savePoint").disabled,false);
  assert.equal(p.role("delete-point-p1").disabled,false);
  p.role("pixel-x").type("520");await p.role("savePoint").click();
  assert.deepEqual(p.calls.at(-1).slice(0,2),["calibration/point-edit",{objective:"5x",id:"p1",pixel:[520,400]}]);
  await p.role("delete-point-p2").click();
  assert.deepEqual(p.calls.at(-1).slice(0,2),["calibration/point-delete",{objective:"5x",id:"p2"}]);
});

test("paired profiles preserve their conversion and read-only point identities while metadata remains editable", async () => {
  const points = Array.from({length:6},(_,i)=>({...sample("p"+i,"f"+i),pair_id:"pair-"+(Math.floor(i/2)+1),slot:i%2?"b":"a"}));
  const fit = {ready:true,severity:"warning",error_code:"high_pair_residual",error_type:"Calibration variation",conversions_rotations_per_px:{x:.001,y:-.002},matrix_rotations_per_px:[[.001,0],[0,-.002]],pair_results:[{id:"pair-2",residual_px:4.2}]};
  const draft = {id:"saved-paired",schema_version:3,method:"paired_axis_average",name:"Earlier pairs"};
  const profiles = [{...draft,objective:"5x",complete:true}];
  const p = setup(state({calibration:{xy:calibration("xy",{draft,profiles,loaded_revision:3,progress:{"5x":{points,fit}}}),offset:calibration("offset")}}));
  p.role("tab-xy").click();
  assert.equal(p.role("legacy-method").hidden,false);assert.match(p.role("legacy-method").textContent,/read-only/);
  assert.equal(p.role("calibrate").hidden,true);assert.equal(p.role("calibrate").disabled,true);assert.equal(p.role("capture").disabled,true);
  assert.match(p.role("result-details").textContent,/Mean conversion/);assert.match(p.role("pair-2").textContent,/4\.2000/);
  assert.match(p.role("fit").textContent,/Usable with warning/);
  p.role("view-point-p2").click();assert.equal(p.role("pixel-x").disabled,true);assert.equal(p.role("savePoint").disabled,true);assert.equal(p.role("record").disabled,true);
  assert.equal(p.role("edit-point-p2"),undefined);assert.equal(p.role("delete-point-p2"),undefined);assert.equal(p.role("pair-2-b"),undefined);
  await p.role("calibrate").click();await p.role("capture").click();await p.role("record").click();await p.role("savePoint").click();assert.equal(p.calls.length,0);
  p.role("name").type("Preserved paired mapping");await p.role("save").click();
  assert.deepEqual(p.calls.at(-1).slice(0,2),["profile/save",{kind:"xy",objective:"5x",name:"Preserved paired mapping",as_new:false,expected_revision:3}]);
  p.role("tab-acquisition").click();assert.equal(p.role("select-5x").children.find(node=>node.value==="saved-paired").disabled,false);
  await p.role("select-5x").change("saved-paired");assert.deepEqual(p.calls.at(-1).slice(0,2),["profile/select",{kind:"xy",objective:"5x",id:"saved-paired"}]);
  p.role("tab-xy").click();await p.role("new-four-point").click();
  assert.deepEqual(p.calls.at(-1).slice(0,2),["profile/new",{kind:"xy",objective:"5x",name:"XY Calibration 5x 2026-12-01"}]);
  assert.deepEqual(points.map(point=>[point.pair_id,point.slot]),[["pair-1","a"],["pair-1","b"],["pair-2","a"],["pair-2","b"],["pair-3","a"],["pair-3","b"]]);
});

test("undefined affine mappings remain saveable drafts and cannot be selected", () => {
  const fit={ready:false,severity:"error",error_code:"unstable_mapping",error_type:"Unstable pixel-to-stage conversion",mitigation:"Spread the measured positions in X and Y.",message:"The measured positions do not define a stable mapping."};
  const draft = calibration("xy",{profiles:[{id:"incomplete",objective:"5x",complete:false}],progress:{"5x":{points:Array.from({length:4},(_,i)=>sample("p"+i,"f"+i)),fit}}});
  const p=setup(state({calibration:{xy:draft,offset:calibration("offset")}}));p.role("tab-xy").click();
  assert.match(p.role("fit").textContent,/Calibration needs correction/);assert.match(p.role("result-details").textContent,/unstable_mapping/);assert.equal(p.role("save").disabled,false);
  p.role("tab-acquisition").click();assert.equal(p.role("select-5x").children.find(node=>node.value==="incomplete").disabled,true);
});

test("capture reports waiting, settling and raw capture phases while Stop stays available", () => {
  const p = setup();
  for (const [phase, expected] of [["waiting", /stage to stop/], ["settling", /stage to settle/], ["capturing", /Capturing a raw frame/]]) {
    p.ui._test.apply(state({operation:{status:"running",progress:{phase,message:"service detail"}}}));
    assert.match(p.role("status-text").textContent,expected);
    assert.equal(p.role("capture").disabled,true); assert.equal(p.role("stop").disabled,false);
  }
  p.lang("zh"); assert.match(p.role("status-text").textContent,/采集原始图像/);
});

test("capture can wait for released stage motion while marking and unsafe native states remain blocked", async () => {
  const motor = {mode:"moving",fault:"none",calibration:"done"};
  let stage = {connected:true,locked:false,fault:null,motors:[motor]}, matchingOptions;
  const matching = {create: options => { matchingOptions = options; return {mount(){},update(){},show(){},hide(){}}; }};
  const p = setup(state({stage_ready:false}), undefined, {api:{consoleRequest:async()=>({stage})},environment:{SampleSearchMatching:matching}});
  await p.ui._test.refreshStage(); assert.equal(p.role("capture").disabled,false); assert.equal(matchingOptions.canCapture(),true);
  p.role("tab-xy").click(); p.role("pixel-x").type("500"); p.role("pixel-y").type("400");
  assert.equal(p.role("capture").disabled,false);
  p.role("tab-offset").click(); assert.equal(p.role("capture").disabled,false); assert.equal(p.role("center").disabled,true);
  p.role("tab-xy").click();
  assert.equal(p.role("record").disabled,true); await p.role("capture").click(); assert.equal(p.calls.at(-1)[0],"capture");
  for (const change of [{motors:[{...motor,calibration:"lower"}]},{motors:[{...motor,fault:"encoder_stale"}]},{last_command:{action:"home",result:"running"}},{locked:true}]) {
    stage = {connected:true,locked:false,fault:null,motors:[motor],...change}; await p.ui._test.refreshStage();
    assert.equal(p.role("capture").disabled,true); assert.equal(matchingOptions.canCapture(),false); assert.equal(p.role("stop").disabled,false);
  }
});

test("compatibility describes each lens's independent capture evidence in plain language", () => {
  const xy = calibration("xy", {selected_ids:{"5x":"xy1","20x":"xy2","50x":"xy3"},
    profiles:[{id:"xy1",objective:"5x",complete:true},{id:"xy2",objective:"20x",complete:true},{id:"xy3",objective:"50x",complete:true}],
    compatibility_by_objective:{"5x":{compatible:true},"20x":{compatible:false,mismatches:["camera_session","stage_reference_revision"]},"50x":{compatible:false,mismatches:["fresh_capture_required"]}}});
  const p = setup(state({calibration:{xy,offset:calibration("offset")}}));
  assert.match(p.role("selected-5x").textContent,/Bindings match/);
  assert.match(p.role("selected-20x").textContent,/Camera session.*Stage reference/);
  assert.doesNotMatch(p.role("selected-20x").textContent,/camera_session|stage_reference_revision/);
  assert.match(p.role("selected-50x").textContent,/fresh 50x frame/);
  p.lang("zh"); assert.match(p.role("selected-20x").textContent,/相机会话.*位移台参考/);
});
