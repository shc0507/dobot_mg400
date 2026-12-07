import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const scan = require("../src/orchestrator/web/static/console/sample-search-scan.js");
class Element {
  constructor(tag) { Object.assign(this, { tagName:tag, children:[], attributes:{}, listeners:{}, ownText:"", value:"", disabled:false, hidden:false }); }
  set textContent(value) { this.ownText=String(value); this.children=[]; }
  get textContent() { return this.ownText+this.children.map(c=>c.textContent).join(""); }
  set innerHTML(_) { throw new Error("Use text for server evidence."); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.ownText=""; this.children=children; }
  setAttribute(key,value) { this.attributes[key]=String(value); }
  getAttribute(key) { return this.attributes[key]??null; }
  addEventListener(key,fn) { this.listeners[key]=fn; }
  click() { if(!this.disabled) return this.listeners.click?.({target:this}); }
  type(value) { this.value=value; return this.listeners.input?.({target:this}); }
  change(value) { this.value=value; return this.listeners.change?.({target:this}); }
  check(value) { this.checked=value; return this.listeners.change?.({target:this}); }
}
function el(tag,props={},...children) {
  const node=new Element(tag);
  for(const [key,value] of Object.entries(props)) {
    if(value==null||value===false) continue;
    if(key==="text") node.textContent=value;
    else if(key==="class") node.className=value;
    else if(key.startsWith("on")) node.addEventListener(key.slice(2),value);
    else if(["value","disabled","hidden"].includes(key)) node[key]=value;
    else node.setAttribute(key,value);
  }
  node.append(...children.flat().filter(x=>x!=null&&x!==false)); return node;
}
const walk=node=>[node,...node.children.flatMap(walk)];
const parent=()=>({has_control:true,objective:"5x",stage_ready:true,calibration:{xy:{selected_ids:{"5x":"xy5"},profiles:[{id:"xy5",name:"XY 5x",complete:true}]}}});
const ready=()=>({busy:false,has_control:true,run:null,history:[],defaults:scan.logic.DEFAULTS});
const faults=()=>({total:4,recovered:2,failed:1,by_axis:{top:1,bottom:3,insert:0},by_code:{direction:3,tracking:1},last:{motor:"bottom",code:"direction",outcome:"recovered",message:"Ready to retry the saved target.",at:1796666400},reset_at:null});
const refs=()=>({sets:[{id:"ref5",revision:"revision1",name:"Chip reference",lenses:{"5x":{}}},{id:"ref20",revision:"revision2",name:"20x only",lenses:{"20x":{}}}]});
const survey=()=>({id:"survey",workflow:"survey_then_best_v1",status:"running",settings:{confidence_threshold:60},artifact_base:"/scan/images/",coverage:{survey_complete:false},top_candidates:Array.from({length:6},(_,i)=>({id:"area"+i,observation_id:"o"+i,artifact:String(i).repeat(32)+".png",thumbnail_url:"/scan/thumb/"+i,width:100,height:80,captured_at:"2026-12-04T12:00:00Z",capture_position_rotations:{x:1+i,y:2,insert:3},position_rotations:{x:1.1+i,y:2.2,insert:3},confidence_score:90-i*10,accepted:i<4,eligible:true,match:{anchor:[50,40],polygon:[[20,10],[80,10],[80,70],[20,70]]},observations:2})),observations:[{observation_id:"o0",artifact:"0".repeat(32)+".png",captured_at:"2026-12-04T12:00:00Z",position_rotations:{x:1,y:2,insert:3},purpose:"scan",usable:true,match_status:"no_match",confidence_score:null}]});
function setup(handler,options={}) {
  let response=ready(),reference=refs(),language="en",interval,canStart=true;
  const calls=[],environment={document:{hidden:false,createElementNS:(_,tag)=>new Element(tag)},setInterval:fn=>{interval=fn;return 1;},clearInterval:()=>{interval=null;}};
  const api={el,lang:()=>language,request:async(path,...rest)=>{calls.push([path,...rest]);return handler?handler(path,...rest):path==="references"?reference:response;}};
  if(options.localStorage) environment.localStorage=options.localStorage;
  const ui=scan.create({api,environment,canStart:()=>canStart,...options}),root=el("section");ui.mount(root);ui.update(parent());
  return {ui,root,calls,role:name=>walk(root).find(n=>n.getAttribute("data-role")==="sss-"+name),response:value=>{response=value;},refs:value=>{reference=value;},lang:value=>{language=value;ui.rebuild();},tick:()=>interval?.(),allow:value=>{canStart=value;ui.update(parent());}};
}

test("survey keeps server-ranked top five, measured and target coordinates, and original image links",async()=>{
  const p=setup();await p.ui.show();p.calls.length=0;const run=survey();run.top_candidates[0].confidence_score=59.9999;run.top_candidates[0].accepted=false;
  p.ui._test.apply({...ready(),run});const cards=walk(p.role("ranking-cards")).filter(n=>n.getAttribute("data-role")==="sss-ranked-candidate");
  assert.equal(cards.length,5);assert.match(cards[0].textContent,/#160\.0 \/ 100Below threshold.*Captured X \/ Y \(rot\)1\.0000 \/ 2\.0000.*Estimated target X \/ Y \(rot\)1\.1000 \/ 2\.2000/);
  assert.equal(walk(cards[0]).find(n=>n.tagName==="img").getAttribute("src"),"/scan/thumb/0");assert.equal(walk(cards[0]).find(n=>n.tagName==="a").getAttribute("href"),"/scan/images/"+"0".repeat(32)+".png");
  assert.ok(walk(cards[0]).some(n=>n.getAttribute("class")==="sss-match-anchor"));assert.match(p.role("ranking-status").textContent,/without interrupting/);
  p.ui._test.apply({...ready(),run:{...run,elapsed_s:9}});assert.equal(walk(p.role("ranking-cards")).find(n=>n.getAttribute("data-role")==="sss-ranked-candidate"),cards[0]);assert.deepEqual(p.calls,[]);
  p.ui.hide();
});

test("capture log distinguishes absent score from zero and never loads per-view images",async()=>{
  const p=setup();await p.ui.show();const run=survey();run.observations.push({...run.observations[0],confidence_score:0,match_status:"low_confidence",purpose:"best_position",artifact:"../bad.png"});p.ui._test.apply({...ready(),run});
  assert.match(p.role("observations").textContent,/1\.0000 \/ 2\.00003\.0000—No geometric candidateExploration/);assert.match(p.role("observations").textContent,/0\.0 \/ 100Below thresholdCandidate positioning/);
  assert.equal(walk(p.role("observations")).filter(n=>n.tagName==="img").length,0);assert.equal(walk(p.role("observations")).filter(n=>n.tagName==="a").length,1);
  run.top_candidates[0].thumbnail_url="https://evil.test/x";run.top_candidates[0].image_url="//evil.test/x";run.top_candidates[0].artifact="../bad.png";p.ui._test.apply({...ready(),run});const first=p.role("ranking-cards").children[0];assert.equal(walk(first).find(n=>n.tagName==="img").getAttribute("src"),null);assert.equal(walk(first).filter(n=>n.tagName==="a").length,0);
  p.ui.hide();
});

test("partial survey with all four edges retains ranking without claiming a selected destination",async()=>{
  const p=setup();await p.ui.show();const run=survey();run.status="incomplete";run.coverage={survey_complete:false,boundary_sides:Object.fromEntries(["left","right","top","bottom"].map(s=>[s,{status:"inferred"}]))};p.ui._test.apply({...ready(),run});
  assert.match(p.role("ranking-status").textContent,/Partial results.*No final destination/);assert.equal(p.role("selection-status"),undefined);assert.match(p.role("result").textContent,/incomplete or unverified/);
  p.ui._test.apply({...ready(),run:{...run,status:"completed",coverage:{survey_complete:true,coverage_complete:false},selection:{candidate_id:"area1",status:"positioned_unconfirmed",actual_rotations:{x:2.09,y:2.19},verification:{status:"unconfirmed",confidence_score:null,error_px:null}},result:{status:"survey_best_unconfirmed"}}});
  assert.match(p.role("result").textContent,/Best candidate return.*unconfirmed/);assert.match(p.role("result").textContent,/Last measured X \/ Y \(rot\): 2\.0900 \/ 2\.1900/);assert.match(p.role("final-verification").textContent,/Unconfirmed.*—/);assert.match(p.role("ranking-status").textContent,/not proof/);assert.doesNotMatch(p.role("result").textContent,/reached|Final measured/);
  assert.equal(walk(p.role("ranking-cards")).filter(n=>n.className?.includes("sss-candidate-selected")).length,1);p.ui.hide();
});

test("old reports have no inferred ranking; rebuilt language and clear discard only current evidence",async()=>{
  const p=setup();await p.ui.show();p.ui._test.apply({...ready(),run:{...survey(),workflow:undefined}});assert.match(p.role("ranking-status").textContent,/older search/);assert.equal(walk(p.role("ranking-cards")).filter(n=>n.getAttribute("data-role")==="sss-ranked-candidate").length,0);
  p.ui._test.apply({...ready(),run:survey()});p.lang("zh");assert.match(p.role("ranking").textContent,/前 5 个候选区域/);p.ui._test.apply(ready());assert.equal(p.role("ranking").hidden,true);assert.equal(p.role("capture-log").hidden,true);p.ui.hide();
});

test("opening search and changing settings issue only reads; Start pins saved reference and machine units",async()=>{
  const p=setup(); await p.ui.show();
  assert.deepEqual(p.calls.map(c=>c[0]).sort(),["references","scan/state"]);
  assert.equal(p.role("start").disabled,false); assert.equal(p.role("stop").disabled,false);
  assert.doesNotMatch(p.role("reference").textContent,/20x only/);
  p.role("step_px").type("150");p.role("minutes").type("2.5");p.role("max_tiles").type("12");p.role("centering_tolerance_px").type("8");
  await p.role("start").click();
  assert.deepEqual(p.calls.at(-1).slice(0,2),["scan/start",{reference_id:"ref5",reference_revision:"revision1",step_px:150,max_tiles:12,max_seconds:150,centering_tolerance_px:8,initial_autofocus:true,confidence_threshold:60}]);
  p.ui.hide();
});

test("confidence preferences stay separate from pinned search evidence and retain low candidates", async () => {
  const storage = new Map(), localStorage = {getItem:key=>storage.get(key)??null,setItem:(key,value)=>storage.set(key,value)};
  const p=setup(undefined,{localStorage});await p.ui.show();p.calls.length=0;
  for(const value of ["","-1","101","NaN"]){p.role("confidence_threshold").type(value);assert.equal(p.role("start").disabled,true);}
  p.role("confidence_threshold").type("65.25");assert.equal(p.calls.length,0);await p.role("start").click();assert.equal(p.calls.at(-1)[1].confidence_threshold,65.25);
  const candidate={confidence_score:65.2499,accepted:false,anchor:[50,40],polygon:[[0,0],[90,0],[90,70]],confidence_factors:{agreement:{score:40,weight:.35}}};
  const run={id:"r",status:"running",settings:{confidence_threshold:65.25},latest_observation:{id:"o",width:100,height:80,image_url:"/image/o"},latest_match:{observation_id:"o",result:{status:"low_confidence",confidence_threshold:65.25,candidates:[candidate]}}};
  p.ui._test.apply({...ready(),run});assert.equal(p.role("confidence_threshold").disabled,true);assert.match(p.role("confidence").textContent,/search continues.*65.25.*65.2 \/ 100.*Below threshold/);
  assert.ok(walk(p.root).some(n=>n.getAttribute("class")==="sss-match-region"));
  p.ui._test.apply({...ready(),run:{...run,status:"completed",result:{status:"candidate_centered_5x",confidence_threshold:65.25,match:{...candidate,confidence_score:78,accepted:true}}}});
  assert.doesNotMatch(p.role("confidence").textContent,/search continues/);
  p.role("confidence_threshold").type("0");assert.match(p.role("result-confidence").textContent,/65.25.*78.0 \/ 100.*Meets threshold/);
  p.lang("zh");assert.equal(p.role("confidence_threshold").value,"0");assert.match(p.role("confidence").textContent,/65.25/);
  const next=setup(undefined,{localStorage});await next.ui.show();assert.equal(next.role("confidence_threshold").value,"0");await next.role("start").click();assert.equal(next.calls.at(-1)[1].confidence_threshold,0);
  p.ui._test.apply({...ready(),run:{...run,latest_match:{observation_id:"o",result:{status:"matched",candidates:[{inliers:9}]}}}});assert.match(p.role("confidence").textContent,/没有置信分数/);assert.doesNotMatch(p.role("confidence").textContent,/达到阈值/);
  p.ui._test.apply({...ready(),run:{...run,latest_match:{...run.latest_match,observation_id:"older"}}});assert.equal(p.role("confidence").hidden,true);
  p.ui.hide();next.ui.hide();
});

test("initial autofocus defaults on, sends false when disabled, and survives polling and translation",async()=>{
  const p=setup();p.response({...ready(),defaults:{step_px:200,max_tiles:100,max_seconds:1800,centering_tolerance_px:10}});await p.ui.show();
  assert.equal(p.role("initial-autofocus").checked,true);
  p.role("initial-autofocus").check(false);await p.tick();p.lang("zh");assert.equal(p.role("initial-autofocus").checked,false);
  await p.role("start").click();assert.equal(p.calls.at(-1)[1].initial_autofocus,false);
  p.ui._test.apply({...ready(),busy:true,run:{id:"r",status:"running"}});assert.equal(p.role("initial-autofocus").disabled,true);assert.equal(p.role("stop").disabled,false);
  assert.equal(scan.logic.settingsFrom({}).initial_autofocus,true);
  assert.equal(scan.logic.validSettings({...scan.logic.DEFAULTS,initial_autofocus:"false"}),false);p.ui.hide();
});

test("map uncertainty remains separate from unusable images and manual focus is explicit",async()=>{
  const p=setup();await p.ui.show();const footprint=[{x:1,y:2},{x:3,y:3},{x:4,y:1},{x:2,y:0}];
  const observation={id:"new",width:100,height:80,image_url:"/scan/new.png",focus:{status:"operator_assumed",verified:false}};
  const run={id:"r",status:"running",tiles:[{index:0,footprint,usable:true,visibility:{classification:"uncertain"}},{index:1,footprint,usable:false,visibility:{classification:"uncertain"}}],latest_observation:observation};
  p.ui._test.apply({...ready(),run});
  assert.ok(walk(p.role("map")).some(n=>n.getAttribute("class")==="sss-tile sss-tile-uncertain"));
  assert.ok(walk(p.role("map")).some(n=>n.getAttribute("class")==="sss-tile sss-tile-unusable"));
  assert.match(p.root.textContent,/Usable · window uncertain/);assert.match(p.role("image-focus").textContent,/Operator assumed/);
  p.ui._test.apply({...ready(),run:{...run,latest_observation:{...observation,focus:{verified:true}}}});assert.match(p.role("image-focus").textContent,/Autofocus verified/);
  p.ui._test.apply({...ready(),run:{...run,latest_observation:{...observation,focus:{status:"height_retained",verified:false}}}});assert.match(p.role("image-focus").textContent,/height retained.*not rechecked/);
  p.ui._test.apply({...ready(),run:{...run,latest_observation:{...observation,focus:{verified:false}}}});assert.match(p.role("image-focus").textContent,/Unverified/);p.ui.hide();
});

test("pixel-step settings preserve old reports while new requests use bounded integer distances",async()=>{
  const p=setup();p.response({...ready(),defaults:{overlap:.25,max_tiles:100,max_seconds:1800,centering_tolerance_px:10},run:{id:"old",status:"paused",settings:{overlap:.25},can_resume:false,resume_blocked_reason:"Initial focus was not established. Start a new search.",report_url:"/scan/old/report.json",tiles:[{},{}]}});await p.ui.show();
  assert.equal(p.role("step_px").value,"200");assert.equal(p.role("overlap"),undefined);assert.equal(p.role("resume").disabled,true);assert.match(p.role("resume-reason").textContent,/Initial focus was not established/);
  assert.ok(walk(p.role("result")).some(n=>n.getAttribute("href")==="/scan/old/report.json"));
  for(const value of ["0","2001","1.5","NaN"]) {p.role("step_px").type(value);assert.equal(p.role("start").disabled,true);}
  p.role("step_px").type("1");await p.role("start").click();assert.equal(p.calls.at(-1)[1].step_px,1);assert.equal("overlap" in p.calls.at(-1)[1],false);p.ui.hide();
});

test("processed-view budget and requested target are distinct from recorded tiles and measured arrival",async()=>{
  const p=setup();await p.ui.show();p.ui._test.apply({...ready(),run:{id:"r",status:"running",views_used:7,tiles:[{},{}],planned_step:{pixel_delta:[200,-20],path_px:200,target_rotations:{x:2.34,y:3.45,insert:5},step_px:200,reaches_target:false}}});
  assert.match(p.role("metrics").textContent,/Processed views7/);assert.match(p.role("planned-step").textContent,/Last requested step.*200\.0000.*-20\.0000.*2\.3400.*3\.4500/);
  assert.doesNotMatch(p.role("planned-step").textContent,/arrived|reached|measured/);
  p.ui._test.apply({...ready(),run:{id:"old",status:"completed",tiles:[{},{}]}});assert.match(p.role("metrics").textContent,/Processed views2/);assert.equal(p.role("planned-step").hidden,true);p.ui.hide();
});

test("native readiness and selected profile gate Start; high residual alone does not",async()=>{
  const p=setup();await p.ui.show();
  for(const change of [{objective:"20x"},{has_control:false},{stage_ready:false}]) {p.ui.update({...parent(),...change});assert.equal(p.role("start").disabled,true);assert.equal(p.role("stop").disabled,false);}
  const unready=parent();unready.calibration.xy.profiles[0].complete=false;p.ui.update(unready);assert.equal(p.role("start").disabled,true);
  const warning=parent();warning.calibration.xy.profiles[0].warnings=["residual_too_large"];p.ui.update(warning);assert.equal(p.role("start").disabled,false);
  p.allow(false);assert.equal(p.role("start").disabled,true);p.ui.hide();
});

test("invalid settings stay visible across polls and use backend limits",async()=>{
  const p=setup();await p.ui.show();
  p.role("step_px").type("200.");p.role("minutes").type("0.5");await p.tick();
  assert.equal(p.role("step_px").value,"200.");assert.equal(p.role("start").disabled,false);
  p.role("step_px").type("200.5");assert.equal(p.role("start").disabled,true);assert.match(p.role("readiness").textContent,/1–2000/);
  p.lang("zh");assert.equal(p.role("step_px").value,"200.5");assert.match(p.role("readiness").textContent,/1–2000/);p.ui.hide();
});

test("Stop stays available with no control and after a state read fails",async()=>{
  let failing=false;
  const p=setup(path=>{if(path==="references")return refs();if(path==="scan/state"&&failing)throw new Error("Read unavailable");return {...ready(),has_control:false};});
  await p.ui.show();failing=true;await p.tick();assert.equal(p.role("start").disabled,true);assert.equal(p.role("stop").disabled,false);
  await p.role("stop").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["scan/stop",{}]);p.ui.hide();
});

test("gateway Stop outcomes remain separate and visible after later polls",async()=>{
  const p=setup();await p.ui.show();
  p.ui._test.apply({...ready(),stop:{stage:{device:"stage",outcome:"confirmed"},microscope:{device:"microscope",outcome:"unknown"}}});
  p.ui._test.apply(ready());assert.equal(p.role("stop-results").hidden,false);assert.match(p.role("stop-results").textContent,/Stage: confirmed.*Microscope: unknown/);
  p.ui._test.apply({...ready(),run:{id:"next",status:"running"}});assert.equal(p.role("stop-results").hidden,true);p.ui.hide();
});

test("a late poll cannot overwrite a started run and Stop can supersede an in-flight Start",async()=>{
  let latePoll,lateStart,poll=false;
  const p=setup(path=>{if(path==="references")return refs();if(path==="scan/state"&&poll)return new Promise(r=>{latePoll=r;});if(path==="scan/start")return new Promise(r=>{lateStart=r;});if(path==="scan/stop")return {...ready(),run:{id:"run1",status:"cancelled",phase:"stopped"}};return ready();});
  await p.ui.show();poll=true;const reading=p.tick();const starting=p.role("start").click();
  assert.equal(p.role("start").disabled,true);assert.equal(p.role("stop").disabled,false);
  await p.role("stop").click();latePoll(ready());lateStart({...ready(),busy:true,run:{id:"run1",status:"running"}});await Promise.all([reading,starting]);
  assert.equal(p.ui._test.state().run.status,"cancelled");assert.equal(p.ui.busy(),false);p.ui.hide();
});

test("Pause and saved Resume identify the run; tab hide sends no device commands",async()=>{
  const p=setup();await p.ui.show();p.ui._test.apply({...ready(),busy:true,run:{id:"run1",status:"running",phase:"moving"}});
  await p.role("pause").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["scan/pause",{id:"run1"}]);
  p.ui._test.apply({...ready(),run:{id:"run1",status:"paused",can_resume:true}});await p.role("resume").click();
  assert.deepEqual(p.calls.at(-1).slice(0,2),["scan/resume",{id:"run1"}]);const count=p.calls.length;p.ui.hide();assert.equal(p.calls.length,count);
});

test("Clear search retains settings and saved reports, then Start explicitly begins new work",async()=>{
  const run={id:"old",status:"paused",can_resume:true,message:"Inspect the saved view",report_url:"/scan/old/report.json",log:[{severity:"warning",code:"old_warning",message:"Old warning"}],latest_observation:{id:"o",width:100,height:80,image_url:"/scan/o.png"}};
  const history=[{id:"old",status:"cancelled",message:"Cleared from panel",report_url:"/scan/old/report.json"}];
  let response={...ready(),has_control:false,run,history};
  const p=setup(path=>path==="references"?refs():path==="scan/clear"?(response={...ready(),has_control:false,history}):response);
  await p.ui.show();p.role("confidence_threshold").type("65.5");p.role("step_px").type("150");p.role("initial-autofocus").check(false);
  p.ui._test.apply({...response,stop:{stage:{outcome:"confirmed"},microscope:{outcome:"unknown"}}});p.calls.length=0;
  assert.equal(p.role("clear-search").disabled,false);await p.role("clear-search").click();
  assert.deepEqual(p.calls.map(call=>call.slice(0,2)),[["scan/clear",{id:"old"}]]);
  assert.equal(p.ui._test.state().run,null);assert.equal(p.role("resume").disabled,true);assert.equal(p.role("clear-search").disabled,true);
  assert.match(p.role("map").textContent,/map appears after/);assert.match(p.role("log-items").textContent,/No warnings or errors/);
  assert.equal(p.role("stop-results").hidden,true);assert.equal(p.role("result").hidden,true);assert.equal(p.role("message").textContent,"");
  assert.match(p.role("history").textContent,/Cleared from panel/);assert.ok(walk(p.role("history")).some(n=>n.getAttribute("href")==="/scan/old/report.json"));
  assert.equal(p.role("reference").value,"ref5");assert.equal(p.role("confidence_threshold").value,"65.5");assert.equal(p.role("step_px").value,"150");assert.equal(p.role("initial-autofocus").checked,false);
  p.ui._test.apply({...response,has_control:true});await p.role("start").click();
  assert.deepEqual(p.calls.at(-1).slice(0,2),["scan/start",{reference_id:"ref5",reference_revision:"revision1",step_px:150,max_tiles:100,max_seconds:1800,centering_tolerance_px:10,initial_autofocus:false,confidence_threshold:65.5}]);p.ui.hide();
});

test("Clear search is unavailable without a run, while active, or while another request is pending",async()=>{
  const p=setup();await p.ui.show();p.calls.length=0;assert.equal(p.role("clear-search").disabled,true);
  for(const value of [{busy:true,run:{id:"r",status:"paused"}},{busy:false,run:{id:"r",status:"running"}},{busy:false,run:{id:"r",status:"pausing"}}]){
    p.ui._test.apply({...ready(),...value});assert.equal(p.role("clear-search").disabled,true);await p.role("clear-search").click();
  }
  assert.equal(p.calls.length,0);p.ui.hide();
  let resolve;
  const pending=setup(path=>path==="references"?refs():path==="scan/clear"?new Promise(r=>{resolve=r;}):{...ready(),run:{id:"r",status:"failed"}});
  await pending.ui.show();const clearing=pending.role("clear-search").click();assert.equal(pending.role("clear-search").disabled,true);assert.equal(pending.role("start").disabled,true);assert.equal(pending.role("stop").disabled,false);
  resolve(ready());await clearing;pending.ui.hide();
});

test("failed Clear keeps evidence, and late state reads cannot restore a cleared run",async()=>{
  const old={...ready(),run:{id:"old",status:"failed",message:"Saved failure",report_url:"/scan/old/report.json"}};
  let fail=true,late,poll=false;
  const p=setup(path=>{if(path==="references")return refs();if(path==="scan/clear"){if(fail)throw new Error("Clear was rejected");return ready();}if(path==="scan/state"&&poll)return new Promise(r=>{late=r;});return old;});
  await p.ui.show();await p.role("clear-search").click();assert.equal(p.ui._test.state().run.id,"old");assert.match(p.role("message").textContent,/Saved failure/);assert.match(p.role("error").textContent,/Clear was rejected/);
  assert.equal(p.role("clear-search").disabled,true);fail=false;await p.tick();poll=true;const reading=p.tick();await p.role("clear-search").click();
  late(old);await reading;assert.equal(p.ui._test.state().run,null);assert.equal(p.role("error").hidden,true);assert.equal(p.role("message").textContent,"");
  assert(p.calls.every(call=>!["scan/start","scan/stop","scan/resume"].includes(call[0])));p.ui.hide();
});

test("map displays measured footprints, uncertainty and candidate evidence with raw-image overlays",async()=>{
  const p=setup();await p.ui.show();
  const footprint=[{x:1,y:2},{x:3,y:3},{x:4,y:1},{x:2,y:0}];
  p.ui._test.apply({...ready(),run:{id:"run1",status:"completed",phase:"completed",tiles:[{index:0,footprint,usable:true,visibility:{classification:"uncertain"},position_rotations:{x:2,y:2},image_url:"/scan/a.png"}],candidates:[{position_rotations:{x:2,y:2},status:"matched"}],latest_observation:{width:100,height:80,image_url:"/scan/a.png"},latest_match:{candidates:[{polygon:[[1,2],[10,2],[10,20],[1,20]],anchor:[5,10]}]},result:{status:"candidate_centered_5x",position_rotations:{x:2,y:2},error_px:3},report_url:"/scan/report.json",coverage:{coverage_complete:false,pending:2},stop_results:[{device:"stage",status:"stopped"},{device:"microscope",status:"unknown"}]}});
  assert.ok(walk(p.role("map")).some(n=>n.getAttribute("class")==="sss-tile sss-tile-uncertain"));
  assert.ok(walk(p.role("map")).some(n=>n.getAttribute("transform")?.startsWith("matrix(")));
  assert.ok(walk(p.root).some(n=>n.getAttribute("class")==="sss-match-anchor"));
  assert.match(p.role("result").textContent,/candidate centered and checked/);assert.match(p.role("result").textContent,/coverage is incomplete/);
  assert.match(p.role("stop-results").textContent,/Stage: stopped.*Microscope: unknown/);p.ui.hide();
});

test("server messages remain text and artifacts cannot point to external URLs",async()=>{
  const p=setup();await p.ui.show();p.ui._test.apply({...ready(),run:{id:"r",status:"failed",message:"<img src=x onerror=bad()>",latest_observation:{image_url:"https://evil.test/image"},report_url:"//evil.test/report"}});
  assert.match(p.role("message").textContent,/<img/);assert.equal(p.role("image").getAttribute("src"),null);assert.equal(walk(p.role("result")).some(n=>n.tagName==="a"),false);
  for(const url of ["javascript:alert(1)","//host/path","/\\host/path","/a\nb"]) assert.equal(scan.logic.safeURL(url),null);
  p.ui.hide();
});

test("refreshing references drops a deleted selection and uses the current saved revision",async()=>{
  const p=setup();await p.ui.show();p.refs({sets:[]});await p.role("refresh").click();assert.equal(p.role("start").disabled,true);
  const changed=refs();changed.sets[0].revision="revision3";p.refs(changed);await p.role("refresh").click();await p.role("start").click();
  assert.equal(p.calls.at(-1)[1].reference_revision,"revision3");p.ui.hide();
});

test("map geometry keeps rotated fields and rejects nonfinite evidence",()=>{
  const footprint=[{x:1,y:2},{x:3,y:3},{x:4,y:1},{x:2,y:0}];
  const map=scan.logic.mapGeometry([{footprint},{footprint:[{x:Infinity,y:0}]}],[{position_rotations:{x:2,y:2}},{position_rotations:{x:NaN,y:2}}]);
  assert.equal(map.fields.length,1);assert.equal(map.candidates.length,1);assert.notEqual(map.fields[0].points[0][1],map.fields[0].points[1][1]);
  assert.deepEqual(Object.keys(scan.i18n.en).sort(),Object.keys(scan.i18n.zh).sort());
});

test("full-resolution map fallback stays bounded and does not overlay another observation",async()=>{
  const p=setup();await p.ui.show();
  const footprint=[{x:1,y:2},{x:3,y:3},{x:4,y:1},{x:2,y:0}];
  p.ui._test.apply({...ready(),run:{id:"r",status:"running",tiles:Array.from({length:30},(_,index)=>({index,footprint,image_url:"/scan/"+index+".png"})),latest_observation:{id:"new",width:100,height:80,image_url:"/scan/new.png"},latest_match:{observation_id:"old",candidates:[{anchor:[50,40]}]}}});
  assert.equal(walk(p.role("map")).filter(n=>n.tagName==="image").length,8);
  assert.equal(walk(p.root).some(n=>n.getAttribute("class")==="sss-match-anchor"),false);p.ui.hide();
});

test("persisted warnings retain running status and show signed encoder differences safely",async()=>{
  const p=setup();await p.ui.show();
  const log=[{timestamp:"2026-12-03T12:34:56Z",severity:"warning",code:"stage_target_mismatch",message:"<img onerror=alert(1)> Settled outside requested tolerance; continuing.",details:{axes:{x:{target:2,actual:1.999,delta:-.001,tolerance:.000244},y:{target:3,actual:3,delta:0,tolerance:.000244}}}}];
  const run={id:"r",status:"running",phase:"capturing",updated_at:1,log};
  p.ui._test.apply({...ready(),busy:true,run});
  assert.equal(p.role("run-status").textContent,"5× · Searching");
  assert.match(p.role("log-items").textContent,/stage_target_mismatch.*<img onerror=alert\(1\)>/);
  assert.match(p.role("log-items").textContent,/X · rotations.*2\.000000.*1\.999000.*-0\.001000.*0\.000244/);
  assert.match(p.role("log-items").textContent,/Y · rotations.*3\.000000.*3\.000000.*0\.000000/);
  assert.equal(walk(p.role("log-items")).find(n=>n.tagName==="time").getAttribute("datetime"),"2026-12-03T12:34:56.000Z");
  assert.equal(walk(p.role("log-items")).some(n=>n.tagName==="img"),false);
  const entry=p.role("log-items").children[0];p.ui._test.apply({...ready(),busy:true,run:{...run,updated_at:2,message:"Matching"}});
  assert.equal(p.role("log-items").children[0],entry);assert.equal(p.role("stop").disabled,false);
  p.lang("zh");assert.match(p.role("log-items").textContent,/警告.*偏差（实测 − 目标）/);
  assert(p.calls.every(call=>call.length===1));p.ui.hide();
});

test("saved errors survive reload and older reports show final reason without inventing an event log",async()=>{
  const run={id:"old",status:"failed",reason:"feedback_stale",message:"Encoder feedback is outdated.",updated_at:1796299200};
  const p=setup();p.response({...ready(),run});await p.ui.show();
  assert.match(p.role("log-items").textContent,/older report.*Error.*feedback_stale.*Encoder feedback/);
  assert.equal(p.role("run-status").textContent,"5× · Failed");
  const log=[{timestamp:"2026-12-03T12:00:00Z",severity:"error",code:"feedback_stale",message:"Encoder feedback is outdated."}];
  p.ui._test.apply({...ready(),run:{...run,log}});assert.doesNotMatch(p.role("log-items").textContent,/older report/);
  assert.match(p.role("log-items").textContent,/Error.*feedback_stale/);
  p.ui._test.apply({...ready(),run:{...run,status:"completed",reason:"candidate_centered_5x",message:"Candidate centered."}});assert.match(p.role("log-items").textContent,/Information/);
  p.ui._test.apply({...ready(),run:{...run,log,log_dropped:12}});assert.match(p.role("log-items").textContent,/Earlier entries omitted: 12/);
  p.ui._test.apply({...ready(),run:{...run,log,log_dropped:13}});assert.match(p.role("log-items").textContent,/Earlier entries omitted: 13/);
  p.ui._test.apply({...ready(),run:{id:"new",status:"running",reason:"last_warning",log:[]}});assert.match(p.role("log-items").textContent,/No warnings or errors/);
  p.ui.hide();
});

test("readiness recovery shows server count, remaining time and cause without sending commands",async()=>{
  const p=setup();await p.ui.show();
  const recovery={active:true,attempts:4,elapsed_s:2.4,remaining_s:7.6,reason:"telemetry_stale",message:"X encoder feedback is outdated. <img src=x>"};
  const run={id:"r",status:"running",phase:"waiting_for_readings",recovery};
  p.ui._test.apply({...ready(),busy:true,run});
  assert.equal(p.role("phase").textContent,"Waiting for ready readings");
  assert.equal(p.role("recovery").hidden,false);
  assert.equal(p.role("recovery-count").textContent,"Readiness check 4 · 7.6 s remaining");
  assert.match(p.role("recovery-cause").textContent,/X encoder feedback.*<img src=x>/);
  assert.equal(walk(p.role("recovery")).some(n=>n.tagName==="img"),false);
  assert.match(p.role("recovery").textContent,/Physical commands are not repeated/);
  assert.equal(p.role("stop").disabled,false);assert.equal(p.role("start").disabled,true);
  p.ui._test.apply({...ready(),busy:true,run:{...run,recovery:{...recovery,attempts:5,remaining_s:6.5}}});
  assert.equal(p.role("recovery-count").textContent,"Readiness check 5 · 6.5 s remaining");
  p.lang("zh");assert.match(p.role("recovery-count").textContent,/就绪检查 5.*6.5 s 剩余/);
  p.ui._test.apply({...ready(),busy:true,run:{...run,phase:"capturing",recovery:{...recovery,active:false}}});assert.equal(p.role("recovery").hidden,true);
  p.ui._test.apply({...ready(),run:{...run,status:"failed",phase:"failed",message:"Readiness did not recover within 10 s.",log:[{severity:"error",code:"readiness_timeout",message:"Readiness did not recover within 10 s."}]}});
  assert.equal(p.role("recovery").hidden,true);assert.match(p.role("log-items").textContent,/readiness_timeout/);assert.equal(p.role("stop").disabled,false);
  assert(p.calls.every(call=>call.length===1));p.ui.hide();
});

test("active native move feedback recovery takes precedence over general readiness",async()=>{
  const p=setup();await p.ui.show();
  const recovery={active:true,attempts:2,remaining_s:8,message:"General stage readings are outdated."};
  const movement_feedback={active:true,attempts:7,remaining_s:4.2,message:"Top encoder feedback is outdated during the accepted Bottom move."};
  const run={id:"feedback",status:"running",phase:"moving",recovery,movement_feedback};
  p.ui._test.apply({...ready(),busy:true,run});
  assert.equal(p.role("recovery").hidden,false);
  assert.equal(p.role("recovery-count").textContent,"Readiness check 7 · 4.2 s remaining");
  assert.match(p.role("recovery-cause").textContent,/Top encoder feedback.*accepted Bottom move/);
  assert.equal(p.role("stop").disabled,false);
  p.ui._test.apply({...ready(),busy:true,run:{...run,movement_feedback:{...movement_feedback,active:false}}});
  assert.equal(p.role("recovery-count").textContent,"Readiness check 2 · 8.0 s remaining");
  assert.match(p.role("recovery-cause").textContent,/General stage readings/);
  p.ui._test.apply({...ready(),busy:true,run:{...run,recovery:null,movement_feedback:{...movement_feedback,active:false}}});
  assert.equal(p.role("recovery").hidden,true);
  assert(p.calls.every(call=>call.length===1));p.ui.hide();
});

test("edge turnback stays running and distinguishes inferred edges from unusable images",async()=>{
  const p=setup();await p.ui.show();const footprint=[{x:1,y:2},{x:2,y:2},{x:2,y:1},{x:1,y:1}];
  const edge={detected:true,normal_px:[1,0],dark_fraction:.6,evidence:"inferred_exterior"};
  const run={id:"r",status:"running",phase:"edge_backtracking",message:"Turning back along the observed route.",tiles:[{index:0,observation_id:"edge",footprint,usable:false,visibility:{classification:"uncertain",edge}},{index:1,footprint,usable:false,visibility:{classification:"uncertain"}}],edge_events:[{observation_id:"edge",edge,position_rotations:{x:2.4,y:2}}],latest_observation:{id:"edge",image_url:"/scan/edge.png",width:100,height:80},coverage:{coverage_complete:false}};
  p.ui._test.apply({...ready(),busy:true,run});
  assert.equal(p.role("phase").textContent,"Turning back from edge");assert.equal(p.role("run-status").textContent,"5× · Searching");
  assert.ok(walk(p.role("map")).some(n=>n.getAttribute("class")==="sss-tile sss-tile-edge"));
  assert.ok(walk(p.role("map")).some(n=>n.getAttribute("class")==="sss-tile sss-tile-unusable"));
  assert.ok(walk(p.role("map")).some(n=>n.getAttribute("class")==="sss-map-edge"));
  assert.equal(p.role("image-edge").hidden,false);assert.match(p.role("image-edge").textContent,/Dark edge detected.*Image unusable.*not a confirmed window boundary/);
  assert.match(p.role("result").textContent,/coverage is incomplete or unverified/);assert.equal(p.role("stop").disabled,false);
  p.ui._test.apply({...ready(),busy:true,run:{...run,phase:"routing_inside",latest_observation:{id:"new",image_url:"/scan/new.png",width:100,height:80}}});
  assert.equal(p.role("image-edge").hidden,true);assert.equal(p.role("phase").textContent,"Following the observed route");
  assert(p.calls.every(call=>call.length===1));p.ui.hide();
});

test("transit edge evidence needs no grid tile and extends the measured map bounds",async()=>{
  const p=setup();await p.ui.show();const edge={detected:true};
  const event={observation_id:"transit",edge,position_rotations:{x:2.3,y:3.4}};
  const run={id:"r",status:"running",phase:"edge_detected",edge_events:[event],motion_views:[{observation_id:"transit",visibility:{edge},usable:true}],latest_observation:{id:"transit",image_url:"/scan/transit.png",width:100,height:80}};
  p.ui._test.apply({...ready(),busy:true,run});
  assert.equal(walk(p.role("map")).filter(n=>n.getAttribute("class")==="sss-map-edge").length,1);
  assert.match(p.role("image-edge").textContent,/Dark edge detected.*Usable image/);
  const map=scan.logic.mapGeometry([],[],[event,{...event,position_rotations:{x:NaN,y:3}},{...event,edge:{detected:false}}]);
  assert.equal(map.edges.length,1);assert(map.bounds.x0<2.3&&map.bounds.x1>2.3);
  p.lang("zh");assert.equal(p.role("phase").textContent,"检测到暗边缘");assert.match(p.role("image-edge").textContent,/不是已确认的窗口边界/);p.ui.hide();
});

test("coverage counts distinguish compared grid views, pending routes and deferred boundary work",async()=>{
  const p=setup();await p.ui.show();
  p.ui._test.apply({...ready(),run:{id:"r",status:"incomplete",phase:"incomplete",reason:"deferred_frontier",message:"No observed approach remains for 5 deferred grid views.",views_used:18,coverage:{searched:7,ready:0,deferred:5,boundary_excluded:3,coverage_complete:false}}});
  assert.equal(p.role("count-searched").textContent,"Searched fields7");assert.equal(p.role("count-readyViews").textContent,"Ready0");
  assert.equal(p.role("count-deferredViews").textContent,"Deferred5");assert.equal(p.role("count-boundaryExcluded").textContent,"Edge-limited fields3");
  assert.match(p.role("metrics").textContent,/Processed views18/);assert.match(p.role("progress").textContent,/Edge-limited fields are included in Deferred/);
  assert.match(p.role("reason").textContent,/Deferred areas remain.*no observed approach route.*deferred_frontier/);
  assert.match(p.role("message").textContent,/5 deferred grid views/);assert.equal(p.role("stop").disabled,false);
  p.lang("zh");assert.equal(p.role("count-boundaryExcluded").textContent,"边缘受限视图3");assert.match(p.role("reason").textContent,/没有已观测到的可用接近路线/);
  assert(p.calls.every(call=>call.length===1));p.ui.hide();
});

test("old saved coverage does not equate captured views with compared views",async()=>{
  const p=setup();await p.ui.show();p.ui._test.apply({...ready(),run:{id:"old",status:"incomplete",reason:"time_budget",coverage:{visited:4,pending:2,deferred:1}}});
  assert.equal(p.role("count-searched").textContent,"Searched fields—");assert.equal(p.role("count-readyViews").textContent,"Ready2");
  assert.equal(p.role("count-boundaryExcluded").textContent,"Edge-limited fields—");assert.match(p.role("reason").textContent,/Time budget reached/);
  p.ui._test.apply({...ready(),run:{id:"old",coverage:{searched:-1,ready:"8",deferred:NaN,boundary_excluded:1.5}}});
  for(const key of ["searched","readyViews","deferredViews","boundaryExcluded"])assert.match(p.role("count-"+key).textContent,/—$/);
  p.ui.hide();
});

test("directional edge evidence preserves unknowns and does not claim coverage",async()=>{
  const p=setup();await p.ui.show();assert.equal(p.role("boundary").hidden,true);
  const boundary_sides={left:{status:"inferred",observations:2},right:{status:"not_observed",observations:0},top:{status:"inferred",observations:1},bottom:{status:"not_observed",observations:0}};
  const run={id:"r",status:"incomplete",reason:"view_budget",coverage:{boundary_sides,missing_boundary_sides:["right","bottom"],four_sides_observed:false}};
  p.ui._test.apply({...ready(),run});
  assert.equal(p.role("boundary").hidden,false);assert.equal(p.role("boundary-left").textContent,"LeftEdge observed");
  assert.equal(p.role("boundary-right").textContent,"RightNot yet observed");assert.equal(p.role("boundary-remaining").textContent,"Still to observe: Right / Bottom");
  assert.match(p.role("boundary").textContent,/raw camera image.*oval.*do not prove complete coverage/);
  for(const side of ["left","right","top","bottom"])boundary_sides[side]={status:"inferred",observations:1};
  p.ui._test.apply({...ready(),run:{...run,coverage:{boundary_sides,four_sides_observed:true}}});
  assert.match(p.role("boundary-remaining").textContent,/All four directions.*Coverage remains unverified/);assert.equal(p.role("run-status").textContent,"5× · Search incomplete");
  p.ui._test.apply({...ready(),run:{id:"old",status:"incomplete",coverage:{four_sides_observed:true}}});
  assert.equal(p.role("boundary-left").textContent,"LeftUnavailable");assert.match(p.role("boundary-remaining").textContent,/no recorded evidence/);
  p.ui._test.apply({...ready(),run:{...run,coverage:{boundary_sides:{left:{status:"<img src=x>"}}}}});
  assert.equal(p.role("boundary-left").textContent,"LeftUnavailable");assert.equal(walk(p.role("boundary")).some(n=>n.tagName==="img"),false);
  p.lang("zh");assert.match(p.role("boundary").textContent,/方向按相机原始图像定义/);assert(p.calls.every(call=>call.length===1));p.ui.hide();
});

test("anchor recovery reuses activity and saved logs without sending another move",async()=>{
  const p=setup();await p.ui.show();
  p.ui._test.apply({...ready(),busy:true,run:{id:"r",status:"running",phase:"checking_anchor",message:"Checking a fresh view at the measured stage position.",log:[{severity:"warning",code:"route_anchor_historical_difference",message:"Current readings agree with the accepted image, but differ from the old route node."}]}});
  assert.equal(p.role("phase").textContent,"Checking a fresh view at the measured position");assert.equal(p.role("run-status").textContent,"5× · Searching");
  assert.match(p.role("log-items").textContent,/route_anchor_historical_difference/);assert.equal(p.role("stop").disabled,false);
  p.lang("zh");assert.equal(p.role("phase").textContent,"在实测位置检查新视图");assert(p.calls.every(call=>call.length===1));p.ui.hide();
});

test("fault statistics are separate from search results and preserve missing counts",async()=>{
  const p=setup();await p.ui.show();assert.equal(p.role("faultTotal").textContent,"Faults recorded—");assert.equal(p.role("resetFaultStatistics").disabled,true);
  p.ui._test.apply({...ready(),fault_statistics:faults()});
  assert.equal(p.role("faultTotal").textContent,"Faults recorded4");assert.equal(p.role("faultRecovered").textContent,"Recovered2");assert.equal(p.role("faultFailed").textContent,"Recovery failed1");
  assert.equal(p.role("faultTop").textContent,"X / Top1");assert.equal(p.role("faultBottom").textContent,"Y / Bottom3");assert.equal(p.role("faultInsert").textContent,"Insert0");
  assert.match(p.role("fault-detail").textContent,/direction: 3.*tracking: 1/);assert.match(p.role("fault-last").textContent,/Y \/ Bottom.*direction.*Recovered.*Ready to retry/);
  assert.match(p.role("fault-statistics").textContent,/does not clear device faults, delete search logs, or move equipment/);
  p.lang("zh");assert.equal(p.role("faultTotal").textContent,"故障次数4");assert.equal(p.role("resetFaultStatistics").textContent,"重置故障统计");assert.match(p.role("fault-last").textContent,/Y \/ 下层.*已恢复/);
  assert(p.calls.every(call=>call.length===1));p.ui.hide();
});

test("fault recovery displays server progress without dispatching a clear or move",async()=>{
  const p=setup();await p.ui.show();p.calls.length=0;
  const run={id:"r",status:"running",fault_recovery:{active:true,status:"clearing",motor:"bottom",code:"direction",attempt:2,limit:10,remaining_s:6.25,message:"<img src=x> Waiting for fresh readings."}};
  p.ui._test.apply({...ready(),busy:true,fault_statistics:faults(),run});
  assert.equal(p.role("fault-recovery").hidden,false);assert.match(p.role("fault-recovery").textContent,/Y \/ Bottom.*direction.*Attempt 2 \/ 10.*6\.3 s remaining/);assert.match(p.role("fault-recovery").textContent,/<img src=x>/);
  assert.equal(walk(p.role("fault-recovery")).some(n=>n.tagName==="img"),false);assert.equal(p.role("stop").disabled,false);assert.equal(p.role("resetFaultStatistics").disabled,false);
  p.ui._test.apply({...ready(),run:{...run,fault_recovery:{active:false}}});assert.equal(p.role("fault-recovery").hidden,true);
  assert.deepEqual(p.calls,[]);p.ui.hide();
});

test("reset fault statistics sends only its reset request and keeps the active search",async()=>{
  const run=survey(),initial={...ready(),has_control:false,busy:true,run,fault_statistics:faults()};
  let finish;
  const p=setup(async(path,data)=>path==="references"?refs():path==="scan/state"?initial:new Promise(resolve=>{assert.equal(path,"scan/fault-statistics/reset");assert.deepEqual(data,{});finish=resolve;}));
  await p.ui.show();p.calls.length=0;
  const request=p.role("resetFaultStatistics").click();assert.equal(p.role("resetFaultStatistics").disabled,true);assert.equal(p.role("stop").disabled,false);
  finish({...initial,fault_statistics:{total:0,recovered:0,failed:0,by_axis:{top:0,bottom:0,insert:0},by_code:{},last:null,reset_at:1796666400}});await request;
  assert.deepEqual(p.calls,[["scan/fault-statistics/reset",{}]]);assert.equal(p.ui._test.state().run,run);assert.equal(p.ui._test.state().busy,true);assert.equal(p.role("faultTotal").textContent,"Faults recorded0");assert.equal(p.role("fault-last").hidden,true);assert.match(p.role("fault-detail").textContent,/Counters reset/);
  p.ui.hide();
});

test("a failed counter reset preserves statistics and search controls",async()=>{
  const initial={...ready(),fault_statistics:faults()};
  const p=setup(async path=>{if(path==="references")return refs();if(path==="scan/state")return initial;throw new Error("Counter storage unavailable");});
  await p.ui.show();await p.role("resetFaultStatistics").click();
  assert.equal(p.role("faultTotal").textContent,"Faults recorded4");assert.match(p.role("error").textContent,/Counter storage unavailable/);assert.equal(p.role("resetFaultStatistics").disabled,false);assert.equal(p.role("start").disabled,false);assert.equal(p.role("stop").disabled,false);p.ui.hide();
});
