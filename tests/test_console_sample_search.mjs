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
const calibration = (kind, overrides = {}) => ({ draft: { id: kind+"-draft", kind, name: kind+" draft", lenses: {} }, profiles: [{ id: kind+"1", name: kind+" saved", complete: true }], selected_id: null, loaded_revision: null, compatibility: {compatible:false,mismatches:["fresh_capture_required"]}, progress: {}, ...overrides });
const state = (overrides = {}) => ({ has_control: true, demo: true, operation: {status:"idle"}, objective:"5x", observation: observation(), defaults:{xy:"XY Calibration 2026-12-01",offset:"Lens Offsets 2026-12-01"}, calibration:{xy:calibration("xy"),offset:calibration("offset")}, legacy_profiles:[], ...overrides });
function setup(initial = state(), handler, options = {}) {
  let response=initial, interval, language="en";
  const calls=[], languageListeners=[], revoked=[], downloads=[];
  const environment={document:{hidden:false},setInterval:fn=>{interval=fn;return 1;},clearInterval:()=>{interval=null;},Blob,URL:{createObjectURL:blob=>{downloads.push(blob);return "blob:test";},revokeObjectURL:url=>revoked.push(url)}};
  const api={el,lang:()=>language,onLanguage:fn=>languageListeners.push(fn),request:async(...args)=>{calls.push(args);return handler?handler(...args):response;},take:async device=>calls.push(["take",device]),release:async device=>calls.push(["release",device])};
  Object.assign(environment, options.environment); Object.assign(api, options.api);
  const ui=search.workspace(environment),root=el("section");ui.mount(root,api);ui._test.apply(initial);
  return {ui,root,calls,revoked,downloads,role:name=>walk(root).find(node=>node.getAttribute("data-role")==="ss-"+name),tick:()=>interval?.(),lang:value=>{language=value;languageListeners.forEach(fn=>fn());},response:value=>{response=value;}};
}
test("clearing Sample Search errors is local, preserves unavailable status and permits retry after a fresh read", async () => {
  let fail = true;
  const p = setup(state(), path => { if (path === "capture" || fail) throw new Error("Camera unavailable"); return state(); });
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
  assert.equal(p.role("dismiss-operation").hidden, true); assert.equal(p.role("capture").disabled, true);
  assert.equal(p.role("stage-help").textContent, "Reference changed");
  p.ui._test.apply(state({ operation: { status: "failed", message: "New focus failure" } }));
  assert.match(p.role("status-text").textContent, /New focus failure/);
  p.role("dismiss-operation").click(); p.ui._test.apply(state({ operation: { status: "running", message: "Focusing" } }));
  assert.equal(p.role("capture").disabled, true); assert.equal(p.role("dismiss-operation").hidden, true);
  p.ui._test.apply(failed); assert.match(p.role("status-text").textContent, /Focus not verified/);
});
test("a new Sample Search attempt reports the same failed operation again", async () => {
  const failed = state({ operation: { status: "failed", message: "Capture failed" } });
  const p = setup(failed); p.role("dismiss-operation").click();
  await p.role("capture").click(); assert.match(p.role("status-text").textContent, /Capture failed/);
  assert.equal(p.calls.length, 1);
});
test("tabs, review lenses, Motion link and objective dropdown do not move equipment",async()=>{
  const p=setup();await p.ui.show();await p.tick();
  p.role("tab-xy").click();p.role("review-20x").click();p.role("tab-offset").click();p.role("objective").change("50x");
  assert.deepEqual(p.calls.map(x=>x[0]),["state","state"]);assert.equal(p.role("motion").getAttribute("href"),"#motion");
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
  p.role("tab-acquisition").click();await p.role("select-xy").change("xy1");
  assert.deepEqual(p.calls.at(-1).slice(0,2),["profile/select",{kind:"xy",id:"xy1"}]);
  p.role("tab-xy").click();assert.equal(p.role("name").value,"Unfinished XY");
  p.role("tab-offset").click();assert.equal(p.role("name").value,"Unfinished offsets");
  assert.equal(p.calls.some(x=>x[0]==="profile/load"),false);
});
test("three points show an estimate and fourth accepted point shows ready without dispatch",()=>{
  const make=n=>state({calibration:{xy:calibration("xy",{progress:{"5x":{points:Array.from({length:n},(_,i)=>sample("p"+i,"f"+i)),fit:{ready:n>=4,matrix_px_per_rotation:[[10,2],[1,11]],rms_px:0.4,max_px:0.8},ready:n>=4}}}),offset:calibration("offset")}});
  const p=setup(make(3));p.role("tab-xy").click();assert.match(p.role("point-count").textContent,/3 \/ 4/);assert.match(p.role("fit").textContent,/Estimate/);assert.match(p.role("next").textContent,/both X and Y/);
  p.ui._test.apply(make(4));assert.match(p.role("fit").textContent,/Ready/);assert.match(p.role("next").textContent,/mapping is ready/);assert.equal(p.calls.length,0);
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
  assert.deepEqual(p.calls.at(-1).slice(0,2),["profile/save",{kind:"xy",name:"Updated XY",as_new:false,expected_revision:7}]);
  await p.role("copy").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["profile/save",{kind:"xy",name:"xy draft",as_new:true}]);
  await p.role("edit-profile-xy1").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["profile/load",{kind:"xy",id:"xy1"}]);
  p.role("tab-offset").click();assert.equal(p.role("edit-profile-xy1"),undefined);
  await p.role("delete-profile-offset1").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["profile/delete",{kind:"offset",id:"offset1"}]);
});
test("new profiles use supplied dated defaults when draft absent",async()=>{
  const p=setup(state({calibration:{xy:calibration("xy",{draft:null}),offset:calibration("offset",{draft:null})}}));p.role("tab-xy").click();
  assert.equal(p.role("name").value,"XY Calibration 2026-12-01");await p.role("new").click();
  assert.deepEqual(p.calls.at(-1).slice(0,2),["profile/new",{kind:"xy",name:"XY Calibration 2026-12-01"}]);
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
test("offset guidance uses fresh 5x base and pair deletion never moves equipment",async()=>{
  const initial=state({observation:{...observation(),capture_kind:"offset"},calibration:{xy:calibration("xy"),offset:calibration("offset",{pending_center:{id:"base",position:[4,8],used:["20x"]},progress:{"20x":{pairs:[{base_5x_rotations:[4,8],lens_rotations:[4.1,8.2]}],offset_count:1}}})}});
  const p=setup(initial);p.role("tab-offset").click();assert.match(p.role("next").textContent,/50x/);
  assert.doesNotMatch(p.role("progress").textContent,/5x/);assert.match(p.role("progress").textContent,/20x/);assert.match(p.role("progress").textContent,/50x/);
  p.role("pixel-x").type("500");p.role("pixel-y").type("400");await p.role("center").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["offset/center",{observation_id:"frame1",pixel:[500,400]}]);
  p.role("review-20x").click();await p.role("delete-pair-0").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["offset/pair-delete",{objective:"20x",index:0}]);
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
  const p=setup(state({observation:{...observation(),position_rotations:{x:null,y:8,insert:null}},calibration:{xy:calibration("xy",{selected_id:"xy1",compatibility:{compatible:false,mismatches:["camera_session"]}}),offset:calibration("offset")}}));
  assert.equal(p.role("position-x").textContent,"—");assert.match(p.role("selected-xy").textContent,/Ready.*Bindings do not match.*camera_session/);assert.match(p.role("selected-offset").textContent,/No profile selected/);
});

test("invalid stage blocks calibration capture and marks but leaves Acquisition and Stop available",()=>{
  const p=setup(state({stage_ready:false,stage_message:"Check axis references in Motion."}));p.role("tab-xy").click();p.role("pixel-x").type("500");p.role("pixel-y").type("400");
  assert.equal(p.role("capture").disabled,true);assert.equal(p.role("record").disabled,true);assert.equal(p.role("stage-help").hidden,false);
  p.role("tab-offset").click();assert.equal(p.role("center").disabled,true);assert.equal(p.role("stop").disabled,false);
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
  const media={tagName:"VIDEO",videoWidth:width,videoHeight:height,readyState:4,getBoundingClientRect:()=>({left:0,top:0,width:500,height:500})};
  const tile=el("figure");tile.querySelector=()=>media;let created=0,stops=0;
  tile.labCameras={stop:()=>stops++};
  return {tile,media,environment:{LabCameras:{tile:(view,options)=>{assert.equal(view,"microscope");assert.equal(options.preferH264,true);created++;return tile;}}},created:()=>created,stops:()=>stops};
}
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
