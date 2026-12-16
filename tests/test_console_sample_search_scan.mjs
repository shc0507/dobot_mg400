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
  removeAttribute(key) { delete this.attributes[key]; }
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
const reportLinks=p=>walk(p.root).filter(n=>n.getAttribute("download")?.endsWith(".json")).map(n=>n.getAttribute("href"));
const parent=()=>({has_control:true,objective:"5x",stage_ready:true,calibration:{xy:{selected_ids:{"5x":"xy5"},profiles:[{id:"xy5",name:"XY 5x",complete:true}]}}});
const windows=()=>({selected_id:"window1",profiles:[{id:"window1",revision:"window-rev1",name:"Search rectangle",complete:true,bounds:{x:[1,3],y:[2,4]}}]});
const ready=()=>({busy:false,has_control:true,run:null,history:[],defaults:scan.logic.DEFAULTS});
const faults=()=>({total:4,recovered:2,failed:1,by_axis:{top:1,bottom:3,insert:0},by_code:{direction:3,tracking:1},last:{motor:"bottom",code:"direction",outcome:"recovered",message:"Ready to retry the saved target.",at:1796666400},reset_at:null});
const refs=()=>({sets:[{id:"ref5",revision:"revision1",name:"Chip reference",lenses:{"5x":{}}},{id:"ref20",revision:"revision2",name:"20x only",lenses:{"20x":{}}}]});
const survey=()=>({id:"survey",workflow:"survey_then_best_v1",status:"running",settings:{confidence_threshold:60},artifact_base:"/scan/images/",coverage:{survey_complete:false},top_candidates:Array.from({length:6},(_,i)=>({id:"area"+i,observation_id:"o"+i,artifact:String(i).repeat(32)+".png",thumbnail_url:"/scan/thumb/"+i,width:100,height:80,captured_at:"2026-12-04T12:00:00Z",capture_position_rotations:{x:1+i,y:2,insert:3},position_rotations:{x:1.1+i,y:2.2,insert:3},confidence_score:90-i*10,accepted:i<4,eligible:true,match:{anchor:[50,40],polygon:[[20,10],[80,10],[80,70],[20,70]]},observations:2})),observations:[{observation_id:"o0",artifact:"0".repeat(32)+".png",captured_at:"2026-12-04T12:00:00Z",position_rotations:{x:1,y:2,insert:3},purpose:"scan",usable:true,match_status:"no_match",confidence_score:null}]});
function setup(handler,options={}) {
  let response=ready(),reference=refs(),windowState=windows(),language="en",interval,canStart=true;
  const calls=[],environment={document:{hidden:false,createElementNS:(_,tag)=>new Element(tag)},setInterval:fn=>{interval=fn;return 1;},clearInterval:()=>{interval=null;}};
  const api={el,lang:()=>language,request:async(path,...rest)=>{calls.push([path,...rest]);if(path==="windows/state")return windowState;return handler?handler(path,...rest):path==="search-profiles"?reference:response;}};
  if(options.localStorage) environment.localStorage=options.localStorage;
  if(options.clock) Object.assign(environment,options.clock);
  const ui=scan.create({api,environment,canStart:()=>canStart,...options}),root=el("section");ui.mount(root);ui.update(parent());
  return {ui,root,calls,role:name=>walk(root).find(n=>n.getAttribute("data-role")==="sss-"+name),response:value=>{response=value;},refs:value=>{reference=value;},windows:value=>{windowState=value;},lang:value=>{language=value;ui.rebuild();},tick:()=>interval?.(),allow:value=>{canStart=value;ui.update(parent());}};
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
  assert.match(p.role("observations").textContent,/1\.0000 \/ 2\.00003\.0000—No geometric candidateGrid capture/);assert.match(p.role("observations").textContent,/0\.0 \/ 100Below thresholdBest-view positioning/);
  assert.equal(walk(p.role("observations")).filter(n=>n.tagName==="img").length,0);assert.equal(walk(p.role("observations")).filter(n=>n.tagName==="a").length,1);
  run.top_candidates[0].thumbnail_url="https://evil.test/x";run.top_candidates[0].image_url="//evil.test/x";run.top_candidates[0].artifact="../bad.png";p.ui._test.apply({...ready(),run});const first=p.role("ranking-cards").children[0];assert.equal(walk(first).find(n=>n.tagName==="img").getAttribute("src"),null);assert.equal(walk(first).filter(n=>n.tagName==="a").length,0);
  p.ui.hide();
});

test("partial survey with all four edges retains ranking without claiming a selected destination",async()=>{
  const p=setup();await p.ui.show();const run=survey();run.status="incomplete";run.coverage={survey_complete:false,boundary_sides:Object.fromEntries(["left","right","top","bottom"].map(s=>[s,{status:"inferred"}]))};p.ui._test.apply({...ready(),run});
  assert.equal(p.role("ranking-status").hidden,true);assert.equal(p.role("selection-status"),undefined);assert.doesNotMatch(p.role("result").textContent,/rectangle is not complete/);
  p.ui._test.apply({...ready(),run:{...run,status:"completed",coverage:{survey_complete:true,coverage_complete:false},selection:{candidate_id:"area1",status:"positioned_unconfirmed",actual_rotations:{x:2.09,y:2.19},verification:{status:"unconfirmed",confidence_score:null,error_px:null}},result:{status:"survey_best_unconfirmed"}}});
  assert.match(p.role("result").textContent,/survey_best_unconfirmed/);assert.match(p.role("result").textContent,/Last measured X \/ Y \(rot\): 2\.0900 \/ 2\.1900/);assert.match(p.role("final-verification").textContent,/Unconfirmed.*—/);assert.match(p.role("ranking-status").textContent,/does not prove/);assert.doesNotMatch(p.role("result").textContent,/reached|Final measured/);
  assert.equal(walk(p.role("ranking-cards")).filter(n=>n.className?.includes("sss-candidate-selected")).length,1);p.ui.hide();
});

test("old reports have no inferred ranking; rebuilt language and clear discard only current evidence",async()=>{
  const p=setup();await p.ui.show();p.ui._test.apply({...ready(),run:{...survey(),workflow:undefined}});assert.match(p.role("ranking-status").textContent,/older search/);assert.equal(walk(p.role("ranking-cards")).filter(n=>n.getAttribute("data-role")==="sss-ranked-candidate").length,0);
  p.ui._test.apply({...ready(),run:survey()});p.lang("zh");assert.match(p.role("ranking").textContent,/前 5 个采图视图/);p.ui._test.apply(ready());assert.equal(p.role("ranking").hidden,true);assert.equal(p.role("capture-log").hidden,true);p.ui.hide();
});

test("opening search and changing settings issue only reads; Start pins saved reference and machine units",async()=>{
  const p=setup(); await p.ui.show();
  assert.deepEqual(p.calls.map(c=>c[0]).sort(),["scan/state","search-profiles","windows/state"]);
  assert.equal(p.role("start").disabled,false); assert.equal(p.role("stop").disabled,false);
  assert.doesNotMatch(p.role("reference").textContent,/20x only/);
  p.role("step_px").type("6");p.role("minutes").type("2.5");
  await p.role("start").click();
  assert.deepEqual(p.calls.at(-1).slice(0,2),["scan/start",{reference_id:"ref5",reference_revision:"revision1",window_profile_id:"window1",window_profile_revision:"window-rev1",step_px:6,max_seconds:150,confidence_threshold:60}]);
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

test("search assumes manual focus and lens selection without sending autofocus settings",async()=>{
  const p=setup();await p.ui.show();
  assert.equal(p.role("initial-autofocus"),undefined);
  p.ui.update({...parent(),objective:"20x"});assert.equal(p.role("start").disabled,false);
  await p.role("start").click();assert.equal("initial_autofocus" in p.calls.at(-1)[1],false);
  p.lang("zh");assert.equal(p.role("initial-autofocus"),undefined);
  p.ui._test.apply({...ready(),busy:true,run:{id:"r",status:"running"}});assert.equal(p.role("stop").disabled,false);
  assert.equal("initial_autofocus" in scan.logic.settingsFrom({}),false);p.ui.hide();
});

test("map uncertainty remains separate from unusable images and manual focus is explicit",async()=>{
  const p=setup();await p.ui.show();const footprint=[{x:1,y:2},{x:3,y:3},{x:4,y:1},{x:2,y:0}];
  const observation={id:"new",width:100,height:80,image_url:"/scan/new.png",focus:{status:"operator_assumed",verified:false}};
  const run={id:"r",status:"running",tiles:[{index:0,footprint,usable:true,visibility:{classification:"uncertain"}},{index:1,footprint,usable:false,visibility:{classification:"uncertain"}}],latest_observation:observation};
  p.ui._test.apply({...ready(),run});
  assert.ok(walk(p.role("map")).some(n=>n.getAttribute("class")==="sss-tile sss-tile-usable"));
  assert.ok(walk(p.role("map")).some(n=>n.getAttribute("class")==="sss-tile sss-tile-unusable"));
  assert.match(p.root.textContent,/Usable image/);assert.match(p.role("image-focus").textContent,/Operator assumed/);
  p.ui._test.apply({...ready(),run:{...run,latest_observation:{...observation,focus:{verified:true}}}});assert.match(p.role("image-focus").textContent,/Autofocus verified/);
  p.ui._test.apply({...ready(),run:{...run,latest_observation:{...observation,focus:{status:"height_retained",verified:false}}}});assert.match(p.role("image-focus").textContent,/height retained.*not rechecked/);
  p.ui._test.apply({...ready(),run:{...run,latest_observation:{...observation,focus:{verified:false}}}});assert.match(p.role("image-focus").textContent,/Unverified/);p.ui.hide();
});

test("constant scan spacing preserves old reports and validates integer pixel gaps",async()=>{
  const p=setup();p.response({...ready(),defaults:{overlap:.25,max_seconds:1800,centering_tolerance_px:10},run:{id:"old",status:"paused",settings:{overlap:.25},can_resume:false,resume_blocked_reason:"Initial focus was not established. Start a new search.",report_url:"/scan/old/report.json",tiles:[{},{}]}});await p.ui.show();
  assert.equal(p.role("step_px").value,"642");assert.equal(p.role("overlap"),undefined);assert.equal(p.role("resume").disabled,true);assert.match(p.role("resume-reason").textContent,/Initial focus was not established/);
  assert.ok(walk(p.role("result")).some(n=>n.getAttribute("href")==="/scan/old/report.json"));
  for(const value of ["", "0","2001","1.5","NaN"]) {p.role("step_px").type(value);assert.equal(p.role("start").disabled,true);}
  p.role("step_px").type("1");await p.role("start").click();assert.equal(p.calls.at(-1)[1].step_px,1);assert.equal("overlap" in p.calls.at(-1)[1],false);p.ui.hide();
});

test("processed-view budget and requested target are distinct from recorded tiles and measured arrival",async()=>{
  const p=setup();await p.ui.show();p.ui._test.apply({...ready(),run:{id:"r",status:"running",views_used:7,tiles:[{},{}],planned_step:{pixel_delta:[200,-20],path_px:200,target_rotations:{x:2.34,y:3.45,insert:5},step_px:200,reaches_target:false}}});
  assert.match(p.role("metrics").textContent,/Processed views7/);assert.match(p.role("planned-step").textContent,/Last requested step.*200\.0000.*-20\.0000.*2\.3400.*3\.4500/);
  assert.doesNotMatch(p.role("planned-step").textContent,/arrived|reached|measured/);
  p.ui._test.apply({...ready(),run:{id:"old",status:"completed",tiles:[{},{}]}});assert.match(p.role("metrics").textContent,/Processed views2/);assert.equal(p.role("planned-step").hidden,true);p.ui.hide();
});

test("direct positioning labels distinguish first point and best image from scan gaps",async()=>{
  const p=setup();await p.ui.show();
  const step={pixel_delta:[3000,-2000],target_rotations:{x:2,y:3},motion_mode:"direct",step_px:null};
  for(const [purpose,label] of [["initial_positioning",/Positioning at the first grid point/],["best_view_return",/Returning to the best image/]]) {
    p.ui._test.apply({...ready(),run:{id:"r",status:"running",planned_step:{...step,purpose}}});
    assert.match(p.role("planned-step").textContent,label);assert.match(p.role("planned-step").textContent,/Y then X/);
    assert.doesNotMatch(p.role("planned-step").textContent,/arrived|reached|measured/);
  }
  p.ui._test.apply({...ready(),run:{id:"r",status:"running",planned_step:{...step,purpose:"initial_positioning",motion_mode:"segmented",step_px:200}}});
  assert.match(p.role("planned-step").textContent,/Last requested step/);p.ui.hide();
});

test("native readiness and selected profile gate Start; high residual alone does not",async()=>{
  const p=setup();await p.ui.show();
  for(const change of [{has_control:false},{stage_ready:false}]) {p.ui.update({...parent(),...change});assert.equal(p.role("start").disabled,true);assert.equal(p.role("stop").disabled,false);}
  const unready=parent();unready.calibration.xy.profiles[0].complete=false;p.ui.update(unready);assert.equal(p.role("start").disabled,true);
  const warning=parent();warning.calibration.xy.profiles[0].warnings=["residual_too_large"];p.ui.update(warning);assert.equal(p.role("start").disabled,false);
  p.allow(false);assert.equal(p.role("start").disabled,true);p.ui.hide();
});

test("invalid settings stay visible across polls and use backend limits",async()=>{
  const p=setup();await p.ui.show();
  p.role("step_px").type("5.");p.role("minutes").type("0.5");await p.tick();
  assert.equal(p.role("step_px").value,"5.");assert.equal(p.role("start").disabled,false);
  p.role("step_px").type("5.5");assert.equal(p.role("start").disabled,true);assert.match(p.role("readiness").textContent,/1.*2000/);
  p.lang("zh");assert.equal(p.role("step_px").value,"5.5");assert.match(p.role("readiness").textContent,/1.*2000/);p.ui.hide();
});

test("Stop stays available with no control and after a state read fails",async()=>{
  let failing=false;
  const p=setup(path=>{if(path==="search-profiles")return refs();if(path==="scan/state"&&failing)throw new Error("Read unavailable");return {...ready(),has_control:false};});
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
  const p=setup(path=>{if(path==="search-profiles")return refs();if(path==="scan/state"&&poll)return new Promise(r=>{latePoll=r;});if(path==="scan/start")return new Promise(r=>{lateStart=r;});if(path==="scan/stop")return {...ready(),run:{id:"run1",status:"cancelled",phase:"stopped"}};return ready();});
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

test("Clear search removes current images and report while keeping settings and profiles",async()=>{
  const run={id:"old",status:"paused",can_resume:true,message:"Inspect the saved view",report_url:"/scan/old/report.json",log:[{severity:"warning",code:"old_warning",message:"Old warning"}],latest_observation:{id:"o",width:100,height:80,image_url:"/scan/o.png"}};
  const history=[{id:"previous",status:"paused",can_resume:true,message:"Previous search",report_url:"/scan/previous/report.json"}];
  let response={...ready(),has_control:false,run,history};
  const p=setup(path=>path==="search-profiles"?refs():path==="scan/clear"?(response={...ready(),has_control:false}):response);
  await p.ui.show();p.role("confidence_threshold").type("65.5");p.role("step_px").type("6");
  assert.equal(p.role("history"),undefined);assert.doesNotMatch(p.root.textContent,/Saved searches|Previous search/);
  assert.deepEqual(reportLinks(p),[run.report_url]);assert.equal(p.role("image").getAttribute("src"),"/scan/o.png");
  p.ui._test.apply({...response,stop:{stage:{outcome:"confirmed"},microscope:{outcome:"unknown"}}});p.calls.length=0;
  assert.equal(p.role("clear-search").disabled,false);await p.role("clear-search").click();
  assert.deepEqual(p.calls.map(call=>call.slice(0,2)),[["scan/clear",{id:"old"}]]);
  assert.equal(p.ui._test.state().run,null);assert.equal(p.role("resume").disabled,true);assert.equal(p.role("clear-search").disabled,true);
  assert.ok(walk(p.role("map")).some(n=>n.getAttribute("class")==="sss-window-outline"));
  assert.equal(walk(p.role("map")).filter(n=>String(n.getAttribute("class")).includes("sss-map-tile")).length,0);
  assert.match(p.role("log-items").textContent,/No warnings or errors/);
  assert.equal(p.role("stop-results").hidden,true);assert.equal(p.role("result").hidden,true);assert.equal(p.role("message").textContent,"");
  assert.deepEqual(reportLinks(p),[]);assert.equal(p.role("image").getAttribute("src"),null);
  assert.equal(p.role("reference").value,"ref5");assert.equal(p.role("confidence_threshold").value,"65.5");assert.equal(p.role("step_px").value,"6");assert.equal(p.role("initial-autofocus"),undefined);
  p.ui._test.apply({...response,has_control:true});await p.role("start").click();
  assert.deepEqual(p.calls.at(-1).slice(0,2),["scan/start",{reference_id:"ref5",reference_revision:"revision1",window_profile_id:"window1",window_profile_revision:"window-rev1",step_px:6,max_seconds:1800,confidence_threshold:65.5}]);p.ui.hide();
});

test("Clear search is unavailable without a run, while active, or while another request is pending",async()=>{
  const p=setup();await p.ui.show();p.calls.length=0;assert.equal(p.role("clear-search").disabled,true);
  for(const value of [{busy:true,run:{id:"r",status:"paused"}},{busy:false,run:{id:"r",status:"running"}},{busy:false,run:{id:"r",status:"pausing"}}]){
    p.ui._test.apply({...ready(),...value});assert.equal(p.role("clear-search").disabled,true);await p.role("clear-search").click();
  }
  assert.equal(p.calls.length,0);p.ui.hide();
  let resolve;
  const pending=setup(path=>path==="search-profiles"?refs():path==="scan/clear"?new Promise(r=>{resolve=r;}):{...ready(),run:{id:"r",status:"failed"}});
  await pending.ui.show();const clearing=pending.role("clear-search").click();assert.equal(pending.role("clear-search").disabled,true);assert.equal(pending.role("start").disabled,true);assert.equal(pending.role("stop").disabled,false);
  resolve(ready());await clearing;pending.ui.hide();
});

test("failed Clear keeps evidence, and late state reads cannot restore a cleared run",async()=>{
  const old={...ready(),run:{id:"old",status:"failed",message:"Saved failure",report_url:"/scan/old/report.json"}};
  let fail=true,late,poll=false;
  const p=setup(path=>{if(path==="search-profiles")return refs();if(path==="scan/clear"){if(fail)throw new Error("Clear was rejected");return ready();}if(path==="scan/state"&&poll)return new Promise(r=>{late=r;});return old;});
  await p.ui.show();await p.role("clear-search").click();assert.equal(p.ui._test.state().run.id,"old");assert.match(p.role("message").textContent,/Saved failure/);assert.match(p.role("error").textContent,/Clear was rejected/);
  assert.equal(p.role("clear-search").disabled,true);fail=false;await p.tick();poll=true;const reading=p.tick();await p.role("clear-search").click();
  late(old);await reading;assert.equal(p.ui._test.state().run,null);assert.equal(p.role("error").hidden,true);assert.equal(p.role("message").textContent,"");
  assert(p.calls.every(call=>!["scan/start","scan/stop","scan/resume"].includes(call[0])));p.ui.hide();
});

test("map displays measured footprints, uncertainty and candidate evidence with raw-image overlays",async()=>{
  const p=setup();await p.ui.show();
  const footprint=[{x:1,y:2},{x:3,y:3},{x:4,y:1},{x:2,y:0}];
  p.ui._test.apply({...ready(),run:{id:"run1",status:"completed",phase:"completed",tiles:[{index:0,footprint,usable:true,visibility:{classification:"uncertain"},position_rotations:{x:2,y:2},image_url:"/scan/a.png"}],candidates:[{position_rotations:{x:2,y:2},status:"matched"}],latest_observation:{width:100,height:80,image_url:"/scan/a.png"},latest_match:{candidates:[{polygon:[[1,2],[10,2],[10,20],[1,20]],anchor:[5,10]}]},result:{status:"candidate_centered_5x",position_rotations:{x:2,y:2},error_px:3},report_url:"/scan/report.json",coverage:{coverage_complete:false,pending:2},stop_results:[{device:"stage",status:"stopped"},{device:"microscope",status:"unknown"}]}});
  assert.ok(walk(p.role("map")).some(n=>n.getAttribute("class")==="sss-tile sss-tile-usable"));
  assert.ok(walk(p.role("map")).some(n=>n.getAttribute("transform")?.startsWith("matrix(")));
  assert.ok(walk(p.root).some(n=>n.getAttribute("class")==="sss-match-anchor"));
  assert.match(p.role("result").textContent,/candidate_centered_5x/);assert.doesNotMatch(p.role("result").textContent,/rectangle is not complete/);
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
  const p=setup(async(path,data)=>path==="search-profiles"?refs():path==="scan/state"?initial:new Promise(resolve=>{assert.equal(path,"scan/fault-statistics/reset");assert.deepEqual(data,{});finish=resolve;}));
  await p.ui.show();p.calls.length=0;
  const request=p.role("resetFaultStatistics").click();assert.equal(p.role("resetFaultStatistics").disabled,true);assert.equal(p.role("stop").disabled,false);
  finish({...initial,fault_statistics:{total:0,recovered:0,failed:0,by_axis:{top:0,bottom:0,insert:0},by_code:{},last:null,reset_at:1796666400}});await request;
  assert.deepEqual(p.calls,[["scan/fault-statistics/reset",{}]]);assert.equal(p.ui._test.state().run,run);assert.equal(p.ui._test.state().busy,true);assert.equal(p.role("faultTotal").textContent,"Faults recorded0");assert.equal(p.role("fault-last").hidden,true);assert.match(p.role("fault-detail").textContent,/Counters reset/);
  p.ui.hide();
});

test("a failed counter reset preserves statistics and search controls",async()=>{
  const initial={...ready(),fault_statistics:faults()};
  const p=setup(async path=>{if(path==="search-profiles")return refs();if(path==="scan/state")return initial;throw new Error("Counter storage unavailable");});
  await p.ui.show();await p.role("resetFaultStatistics").click();
  assert.equal(p.role("faultTotal").textContent,"Faults recorded4");assert.match(p.role("error").textContent,/Counter storage unavailable/);assert.equal(p.role("resetFaultStatistics").disabled,false);assert.equal(p.role("start").disabled,false);assert.equal(p.role("stop").disabled,false);p.ui.hide();
});

test("saved window selection is required, revision is pinned, and incomplete profiles cannot start",async()=>{
  const p=setup();p.windows({selected_id:null,profiles:[{id:"draft",complete:false,name:"Unfinished"}]});await p.ui.show();
  assert.equal(p.role("start").disabled,true);assert.match(p.role("readiness").textContent,/Create and save a rectangle/);assert.doesNotMatch(p.role("window").textContent,/Unfinished/);
  p.windows(windows());await p.ui._test.refreshWindows();assert.equal(p.role("start").disabled,false);
  assert.match(p.role("window-bounds").textContent,/X 1\.0000.*3\.0000.*Y 2\.0000.*4\.0000/);
  await p.role("start").click();assert.equal(p.calls.at(-1)[1].window_profile_revision,"window-rev1");
  assert.equal("max_tiles" in p.calls.at(-1)[1],false);assert.equal("centering_tolerance_px" in p.calls.at(-1)[1],false);
  p.windows({selected_id:null,profiles:[]});await p.ui._test.refreshWindows();assert.equal(p.role("start").disabled,true);p.ui.hide();
});

test("grid preview is read-only and shows the saved rectangle and bounded grid points",async()=>{
  const grid={total:4,rows:2,columns:2,completed:0,remaining:4,points:[{x:1,y:2},{x:3,y:2},{x:3,y:4},{x:1,y:4}]};
  const p=setup(path=>path==="search-profiles"?refs():path==="scan/plan"?{grid}:ready());await p.ui.show();p.calls.length=0;
  await p.role("gridPreview").click();assert.deepEqual(p.calls.map(c=>c.slice(0,2)),[["scan/plan",{window_profile_id:"window1",window_profile_revision:"window-rev1",step_px:642}]]);
  assert.match(p.role("preview-message").textContent,/4.*2 × 2/);
  assert.equal(walk(p.role("map")).filter(n=>n.getAttribute("class")==="sss-grid-point").length,4);
  assert.ok(walk(p.role("map")).some(n=>n.getAttribute("class")==="sss-window-outline"));
  assert.equal(p.role("max_tiles"),undefined);assert.equal(p.role("centering_tolerance_px"),undefined);
  p.role("step_px").type("8");assert.match(p.role("preview-message").textContent,/without moving/);p.ui.hide();
});

test("fixed grid progress replaces edge controls and retains below-threshold ranked captured views",async()=>{
  const p=setup();await p.ui.show();const run={...survey(),workflow:"fixed_window_v1",grid:{total:12,completed:5,remaining:7,rows:3,columns:4,points:[{x:1,y:2}]},window_profile:windows().profiles[0]};
  run.top_candidates.forEach(row=>{row.confidence_score=40;row.accepted=false;});p.ui._test.apply({...ready(),run});
  assert.equal(p.role("count-searched").textContent,"Completed grid positions5");assert.equal(p.role("count-readyViews").textContent,"Remaining7");assert.equal(p.role("count-gridTotal").textContent,"Planned positions12");assert.equal(p.role("count-gridShape").textContent,"Rows × columns3 × 4");
  assert.equal(p.role("boundary"),undefined);assert.equal(p.role("image-edge"),undefined);assert.equal(p.role("count-deferredViews"),undefined);
  const cards=walk(p.role("ranking-cards")).filter(n=>n.getAttribute("data-role")==="sss-ranked-candidate");assert.equal(cards.length,5);assert.match(cards[0].textContent,/40\.0 \/ 100Below threshold/);assert.doesNotMatch(cards[0].textContent,/Estimated target/);assert.doesNotMatch(p.role("ranking").textContent,/Finish the rectangle first/);
  p.ui._test.apply({...ready(),run:{...run,status:"completed",grid:{...run.grid,completed:12,remaining:0},result:{status:"best_view_positioned"},selection:{status:"positioned",candidate_id:"area0",actual_rotations:{x:1,y:2}},winning_view:{observation_id:"o0",position:{x:1,y:2,insert:3},confidence_score:40,footprint_rotations:[[0,1],[2,1],[2,3],[0,3]]}}});
  assert.match(p.role("winning-view").textContent,/1\.0000 \/ 2\.0000.*40\.0.*later 20×/);assert.match(p.role("result").textContent,/Returned to best captured view/);assert.match(p.role("ranking-status").textContent,/planned grid is complete/);assert(p.calls.every(c=>c.length===1));p.ui.hide();
});

test("historical adaptive reports remain readable but cannot resume",async()=>{
  const p=setup();await p.ui.show();
  assert.equal(p.role("scan_pace"),undefined);assert.equal(p.role("step_px").value,"642");
  assert.equal(p.role("step_px").getAttribute("min"),"1");assert.equal(p.role("step_px").getAttribute("max"),"2000");
  const grid={adaptive:true,total:null,remaining:null,total_min:12,total_max:48,rows:3,rows_completed:1,completed:6,current_gap_px:160,points:[{x:1,y:2}]};
  const run={...survey(),status:"paused",can_resume:true,workflow:"adaptive_fixed_window_v1",grid};
  p.ui._test.apply({...ready(),run});assert.match(p.role("spacing").textContent,/Saved adaptive gap: 160 px/);
  assert.equal(p.role("resume").disabled,true);assert.match(p.role("resume-reason").textContent,/Start a new constant-spacing search/);
  assert.equal(p.role("count-rowsDone").textContent,"Rows complete1 / 3");assert.equal(p.role("count-viewRange").textContent,"Possible view count12–48");
  assert.equal(p.role("count-gridTotal"),undefined);assert.equal(p.role("count-readyViews"),undefined);
  const cards=walk(p.role("ranking-cards")).filter(n=>n.getAttribute("data-role")==="sss-ranked-candidate");assert.equal(cards.length,5);assert.doesNotMatch(cards[0].textContent,/Estimated target/);
  p.ui.hide();
});

test("calibrated image geometry limits spacing before Start or Preview",async()=>{
  const p=setup();await p.ui.show();const current=parent();current.calibration.xy.profiles[0].bindings={width:2592,height:1944};p.ui.update(current);
  assert.equal(p.role("step_px").getAttribute("max"),"972");
  p.role("step_px").type("973");assert.equal(p.role("start").disabled,true);assert.equal(p.role("gridPreview").disabled,true);assert.match(p.role("readiness").textContent,/972 pixels/);
  p.role("step_px").type("800");assert.equal(p.role("start").disabled,false);await p.role("start").click();assert.equal(p.calls.at(-1)[1].step_px,800);assert.equal("scan_pace" in p.calls.at(-1)[1],false);
  p.ui.hide();
});

test("automatic search selects only a ready 5x profile without device commands",async()=>{
  const selections=[],p=setup(undefined,{onSelectProfile:id=>selections.push(id)});await p.ui.show();p.calls.length=0;
  const current=parent();current.calibration.xy.profiles.push({id:"draft",name:"Draft 5x",objective:"5x",complete:false},{id:"xy20",name:"XY 20x",objective:"20x",complete:true});p.ui.update(current);
  assert.doesNotMatch(p.role("profile-5x").textContent,/20x/);assert.equal(p.role("profile-5x").children.find(n=>n.value==="draft"||n.getAttribute("value")==="draft").disabled,true);
  await p.role("profile-5x").change("xy5");assert.deepEqual(selections,["xy5"]);assert.equal(p.calls.length,0);p.ui.hide();
});

const winningFootprint = [{x:1,y:2},{x:2,y:2.1},{x:2.2,y:3.1},{x:1.2,y:3}];
const completed5 = () => ({...survey(),id:"parent5",objective:"5x",status:"completed",workflow:"fixed_window_v1",finish_mode:"marked_center_v1",reference:{id:"ref5",revision:"revision1"},grid:{total:4,completed:4,remaining:0,rows:2,columns:2},winning_view:{observation_id:"o0",position_rotations:{x:1.5,y:2.5},confidence_score:40,footprint_rotations:winningFootprint}});
const linkedState = (child = null) => ({...ready(),run:child||completed5(),runs_by_objective:{"5x":completed5(),"20x":child},refinement:{ready:true,parent_run_id:"parent5",footprint_rotations:winningFootprint}});

test("winning card distinguishes the selected point, saved capture, requested center and measured final pose",async()=>{
  const p=setup();await p.ui.show();p.calls.length=0;
  const run=completed5(),winner=run.top_candidates[0];
  Object.assign(winner,{width:2592,height:1944,capture_position_rotations:{x:1.74560546875,y:2.30126953125},match:{anchor:[1197.9135,83.0363],polygon:[[0,0],[2000,0],[2000,1400],[0,1400]]}});
  run.winning_view={...run.winning_view,...winner,footprint_rotations:winningFootprint};
  run.selection={observation_id:winner.observation_id,status:"returning",target_rotations:{x:1.76276683019,y:2.12914614018}};
  p.ui._test.apply({...ready(),run});
  const first=p.role("ranking-cards").children[0];
  assert.match(first.textContent,/Selected target image/);assert.match(first.textContent,/Saved image before centering.*yellow circle.*selected target/);
  assert.match(first.textContent,/Captured X \/ Y \(rot\)1\.7456 \/ 2\.3013/);
  assert.equal(p.role("ranked-center-point").textContent,"1197.9135 / 83.0363");
  assert.equal(p.role("ranked-center-requested").textContent,"1.7628 / 2.1291");
  assert.equal(p.role("ranked-centering-status").textContent,"Returning");assert.equal(p.role("ranked-center-measured"),undefined);
  assert.equal(walk(first).find(n=>n.getAttribute("class")==="sss-match-anchor").getAttribute("cy"),"83.0363");
  run.selection={...run.selection,status:"positioned",actual_rotations:{x:1.7626953125,y:2.1298828125}};
  p.ui._test.apply({...ready(),run});
  assert.equal(p.role("ranked-center-measured").textContent,"1.7627 / 2.1299");
  assert.equal(p.role("ranked-centering-status").textContent,"Positioned");
  assert.match(p.role("winning-view").textContent,/Captured X \/ Y \(rot\): 1\.7456 \/ 2\.3013/);
  assert.equal(walk(p.role("ranking-cards").children[0]).find(n=>n.tagName==="img").getAttribute("src"),"/scan/thumb/0");
  assert.equal(walk(p.role("ranking-cards").children[1]).some(n=>n.getAttribute("data-role")==="sss-ranked-center-requested"),false);
  p.lang("zh");assert.match(p.role("ranked-before-centering").textContent,/采于居中移动前.*黄圈标记所选目标/);
  assert.match(p.role("ranking-cards").children[0].textContent,/移动后实测 X \/ Y/);
  assert.deepEqual(p.calls,[]);p.ui.hide();
});

function twoProfiles(p) {
  p.refs({sets:[{...refs().sets[0],lenses:{"5x":{},"20x":{}}}]});
  const current=parent();current.calibration.xy.profiles[0].objective="5x";current.calibration.xy.profiles.push({id:"xy20",name:"XY 20x",objective:"20x",complete:true,bindings:{width:1200,height:800}});current.calibration.xy.selected_ids["20x"]="xy20";p.ui.update(current);
}

test("20x is enabled by a completed 5x winner and uses its footprint without a window profile",async()=>{
  const p=setup();twoProfiles(p);await p.ui.show();assert.equal(p.role("objective-20x").disabled,true);
  p.ui._test.apply(linkedState());p.calls.length=0;p.role("objective-20x").click();
  assert.equal(p.role("objective-20x").getAttribute("aria-selected"),"true");assert.match(p.role("parent-summary").textContent,/parent5/);
  assert.match(p.role("profile-20x").textContent,/XY 20x/);assert.doesNotMatch(p.role("profile-20x").textContent,/XY 5x/);assert.equal(p.role("step_px").getAttribute("max"),"400");
  p.windows({profiles:[]});await p.ui._test.refreshWindows();assert.equal(p.role("start").disabled,false);
  p.role("step_px").type("100");await p.role("start").click();
  assert.deepEqual(p.calls.at(-1).slice(0,2),["scan/start",{reference_id:"ref5",reference_revision:"revision1",objective:"20x",parent_run_id:"parent5",search_method:"full_window",step_px:100,max_seconds:1800,confidence_threshold:60}]);
  assert.equal(p.calls.some(([path])=>/focus|objective|capture/.test(path)),false);p.ui.hide();
});

test("objective tabs preserve separate settings and show only the displayed image and report",async()=>{
  const p=setup();twoProfiles(p);await p.ui.show();p.ui._test.apply(linkedState());
  p.role("step_px").type("350");p.role("confidence_threshold").type("55");p.role("objective-20x").click();
  p.role("step_px").type("80");p.role("confidence_threshold").type("35");p.role("minutes").type("7");
  const child={id:"child20",objective:"20x",status:"completed",workflow:"fixed_window_v1",finish_mode:"marked_center_v1",latest_observation:{id:"c",width:1200,height:800,image_url:"/child.png"},winning_view:completed5().winning_view,selection:{observation_id:"c",status:"positioned",target_rotations:{x:1.6,y:2.6},actual_rotations:{x:1.59,y:2.61}},result:{status:"target_centered"}};
  const data=linkedState({...child,report_url:"/scan/child20/report.json"});
  data.runs_by_objective["5x"].report_url="/scan/parent5/report.json";
  p.ui._test.apply(data);assert.equal(p.role("image").getAttribute("src"),"/child.png");assert.match(p.role("run-status").textContent,/20×/);assert.deepEqual(reportLinks(p),["/scan/child20/report.json"]);
  assert.match(p.role("requested-center").textContent,/1\.6000 \/ 2\.6000/);assert.match(p.role("result").textContent,/1\.5900 \/ 2\.6100/);assert.doesNotMatch(p.role("result").textContent,/does not center/);
  p.role("objective-5x").click();assert.equal(p.role("step_px").value,"350");assert.equal(p.role("confidence_threshold").value,"55");assert.deepEqual(reportLinks(p),["/scan/parent5/report.json"]);assert.equal(p.role("image").getAttribute("src"),null);
  p.role("objective-20x").click();assert.equal(p.role("step_px").value,"80");assert.equal(p.role("confidence_threshold").value,"35");assert.equal(p.role("minutes").value,"7");p.ui.hide();
});

test("Stop remains global when viewing another objective and Clear cannot delete an active run",async()=>{
  const p=setup();twoProfiles(p);await p.ui.show();const child={id:"child20",objective:"20x",status:"running"};
  p.ui._test.apply({...linkedState(child),busy:true,has_control:false});p.calls.length=0;
  assert.equal(p.role("clear-search").disabled,true);assert.equal(p.role("pause").disabled,true);assert.equal(p.role("start").disabled,true);assert.equal(p.role("stop").disabled,false);
  await p.role("stop").click();assert.deepEqual(p.calls[0].slice(0,2),["scan/stop",{}]);
  p.ui.hide();
});

test("20x requires its image and the parent profile but can inspect an orphaned completed result",async()=>{
  const p=setup();twoProfiles(p);await p.ui.show();p.ui._test.apply(linkedState());p.role("objective-20x").click();
  p.ui.setReferenceProfiles({sets:refs().sets,selected:"ref5"});assert.equal(p.role("start").disabled,true);assert.match(p.role("readiness").textContent,/20× image/);
  p.ui.setReferenceProfiles({sets:refs().sets,selected:"ref20"});assert.equal(p.role("start").disabled,true);assert.match(p.role("readiness").textContent,/profile used for the completed 5×/);
  const child={id:"child20",objective:"20x",status:"completed",result:{status:"no_scored_view"}};
  p.ui._test.apply({...linkedState(child),refinement:{ready:false,message:"Parent removed"},runs_by_objective:{"5x":null,"20x":child}});
  assert.equal(p.role("start").disabled,true);assert.match(p.role("result").textContent,/no scored view/i);assert.equal(p.role("clear-search").disabled,false);p.ui.hide();
});

test("20x preview requests the parent and preserves its rotated outline",async()=>{
  const initial=linkedState(),grid={total:4,rows:2,columns:2,completed:0,remaining:4,polygon:winningFootprint,points:winningFootprint};
  const p=setup(path=>path==="search-profiles"?{sets:[{...refs().sets[0],lenses:{"5x":{},"20x":{}}}]}:path==="scan/plan"?{grid,objective:"20x",parent_run_id:"parent5",window_profile:{footprint_rotations:winningFootprint,bounds:{x:[1,2.2],y:[2,3.1]}}}:initial);
  twoProfiles(p);await p.ui.show();p.role("objective-20x").click();p.calls.length=0;await p.role("gridPreview").click();
  assert.deepEqual(p.calls,[["scan/plan",{objective:"20x",parent_run_id:"parent5",search_method:"full_window",step_px:264}]]);
  const polygon=walk(p.role("map")).find(n=>n.getAttribute("class")==="sss-window-outline");assert(polygon);assert.equal(polygon.getAttribute("points").split(" ").length,4);
  const shape=scan.logic.mapGeometry([],[],grid);assert.notEqual(shape.window[0][1],shape.window[1][1]);
  p.ui.hide();
});

test("20x result keeps the winning score without an empty duplicate confidence card",async()=>{
  const p=setup();twoProfiles(p);await p.ui.show();
  const child={...completed5(),id:"child20",objective:"20x",result:{status:"target_centered",confidence_threshold:60}};
  p.ui._test.apply(linkedState(child));p.role("objective-20x").click();
  assert.match(p.role("winning-view").textContent,/40\.0 \/ 100.*Saved image footprint \(rotations\)/);
  assert.doesNotMatch(p.role("winning-view").textContent,/later 20×/);
  assert.equal(p.role("result-confidence"),undefined);
  assert.doesNotMatch(p.role("result").textContent,/This report has no confidence score/);
  p.ui._test.apply(linkedState({...child,result:{...child.result,match:{status:"unconfirmed",candidates:[]}}}));
  assert.match(p.role("result-confidence").textContent,/This report has no confidence score/);
  p.role("objective-5x").click();assert.match(p.role("winning-view").textContent,/later 20×/);
  p.ui.hide();
});

const footprint20 = [{x:1.3,y:2.2},{x:1.7,y:2.3},{x:1.8,y:2.7},{x:1.4,y:2.6}];
const completed20 = () => ({...completed5(),id:"parent20",objective:"20x",parent_run_id:"parent5",winning_view:{...completed5().winning_view,footprint_rotations:footprint20}});
const linkedThree = (child = null) => ({...linkedState(),run:child||completed20(),runs_by_objective:{"5x":completed5(),"20x":completed20(),"50x":child},refinements_by_objective:{"20x":linkedState().refinement,"50x":{ready:true,parent_run_id:"parent20",footprint_rotations:footprint20}}});
function threeProfiles(p) {
  p.refs({sets:[{...refs().sets[0],lenses:{"5x":{},"20x":{},"50x":{}}}]});
  const current=parent();current.calibration.xy.profiles[0].objective="5x";
  for(const lens of ["20x","50x"]) {const id="xy"+lens.slice(0,-1);current.calibration.xy.profiles.push({id,name:"XY "+lens,objective:lens,complete:true,bindings:{width:800,height:600}});current.calibration.xy.selected_ids[lens]=id;}
  p.ui.update(current);
}

test("Operation groups all five calibration choices above the scans, even before refinements are enabled", async () => {
  const selections = [];
  const p = setup(null, { externalProfiles: true, onSelectProfile: (id, lens) => selections.push([id, lens]) });
  threeProfiles(p);
  await p.ui.show();
  p.calls.length = 0;
  const selectors = ["window", "profile-5x", "profile-20x", "profile-50x", "offset-profile"];
  assert.deepEqual(p.root.children.map(node => node.getAttribute("data-role")), [
    "sss-calibration-profiles", "sss-panel", "sss-full-automation", "sss-diagnostics",
  ]);
  assert.equal(p.role("objective-50x").disabled, true);
  assert.equal(p.role("profile-50x").disabled, false);
  for (const role of selectors) {
    assert.ok(walk(p.role("calibration-profiles")).includes(p.role(role)));
    assert.ok(!walk(p.role("panel")).includes(p.role(role)));
    assert.equal(walk(p.root).filter(n => n.getAttribute("data-role") === "sss-" + role).length, 1);
  }
  assert.equal(p.role("visuals").hidden, true);
  assert.equal(p.role("progress").hidden, true);
  assert.equal(p.role("status").hidden, true);
  await p.role("profile-50x").change("xy50");
  await p.role("profile-20x").change("xy20");
  assert.deepEqual(selections, [["xy50", "50x"], ["xy20", "20x"]]);
  assert.equal(p.role("objective-5x").getAttribute("aria-selected"), "true");
  p.ui._test.apply(linkedThree());
  for (const lens of ["20x", "50x", "5x"]) {
    p.role("objective-" + lens).click();
    assert.deepEqual(selectors.slice(0, 4).map(name => p.role(name).value), ["window1", "xy5", "xy20", "xy50"]);
  }
  assert.deepEqual(p.calls, []);
  p.ui._test.apply({ ...linkedThree(), busy: true });
  assert.ok(selectors.every(name => p.role(name).disabled));
  assert.equal(p.role("stop").disabled, false);
  p.ui.hide();
});

test("Diagnostics starts closed, preserves the visible failure summary and stays open during polling", async () => {
  const p = setup();
  await p.ui.show();
  const state = { ...ready(), fault_statistics: faults(),
    run: { ...survey(), status: "failed", reason: "feedback_stale", message: "Check the encoder." } };
  p.ui._test.apply(state);
  const details = p.role("diagnostics");
  assert.equal(details.tagName, "details");
  assert.equal(details.getAttribute("open"), null);
  assert.match(details.textContent, /Diagnostics.*Stage fault statistics/);
  for (const name of ["log", "fault-statistics", "reason"]) assert.ok(walk(details).includes(p.role(name)));
  assert.equal(p.role("status").hidden, false);
  assert.match(p.role("status").textContent, /Check the encoder/);
  assert.doesNotMatch(p.role("status").textContent, /feedback_stale/);
  assert.equal(p.role("progress").hidden, false);
  assert.equal(p.role("visuals").hidden, false);
  details.open = true;
  p.ui._test.apply(state);
  assert.equal(p.role("diagnostics").open, true);
  assert.equal(walk(p.role("full-automation")).some(n => ["button", "select", "input", "a"].includes(n.tagName)), false);
  p.lang("zh");
  assert.match(p.role("calibration-profiles").textContent, /校准配置.*5×.*20×.*50×/);
  assert.match(p.role("full-automation").textContent, /全自动搜索/);
  assert.match(p.role("diagnostics").textContent, /诊断信息/);
  p.ui.hide();
});

test("A rejected window selection leaves the prior window usable and refresh follows the saved selection", async () => {
  const p = setup(async path => {
    if (path === "windows/select") throw new Error("Unavailable window");
    return path === "search-profiles" ? refs() : ready();
  });
  const choices = windows();
  choices.profiles.push({ ...choices.profiles[0], id: "window2", name: "Second window" });
  p.windows(choices);
  await p.ui.show();
  await p.role("window").change("window2");
  assert.equal(p.role("window").value, "window1");
  assert.match(p.role("error").textContent, /Unavailable window/);
  choices.selected_id = "window2";
  await p.role("refresh").click();
  assert.equal(p.role("window").value, "window2");
  assert.ok(!p.calls.some(([path]) => path === "scan/start"));
  p.ui.hide();
});

function sliderClock() {
  let queued;
  return {
    setTimeout(fn,delay) { assert.equal(delay,300);queued=fn;return 1; },
    clearTimeout() { queued=null; },
    flush() { const fn=queued;queued=null;return fn?.(); },
  };
}

test("movement defaults to 33% / 642 px on every objective and remembers percentages and exact gaps separately",async()=>{
  const storage=new Map(),localStorage={getItem:key=>storage.get(key)??null,setItem:(key,value)=>storage.set(key,value)};
  async function open() {
    const p=setup(undefined,{localStorage});await p.ui.show();p.ui._test.apply(linkedThree());
    const current=parent(),xy=current.calibration.xy;
    xy.profiles=["5x","20x","50x"].map(lens=>({id:xy.selected_ids[lens]="xy-"+lens,name:lens,objective:lens,complete:true,bindings:{width:2592,height:1944}}));
    p.ui.update(current);return p;
  }
  const p=await open();
  for(const lens of ["5x","20x","50x"]) {
    p.role("objective-"+lens).click();const slider=p.role("movement");
    assert.equal(slider.getAttribute("type"),"range");assert.equal(slider.getAttribute("min"),"15");assert.equal(slider.getAttribute("max"),"50");
    assert.equal(slider.value,"33");assert.equal(slider.getAttribute("aria-valuetext"),"33% · 642 px");
    assert.equal(p.role("step_px").value,"642");assert.equal(p.role("overlapEstimate").textContent,"≈67%");
    if(lens==="5x") slider.type("40");
    else if(lens==="20x") p.role("step_px").type("180");
    else slider.type("50");
  }
  p.ui.hide();
  const q=await open();
  for(const [lens,gap] of [["5x","778"],["20x","180"],["50x","972"]]) {
    q.role("objective-"+lens).click();assert.equal(q.role("step_px").value,gap);
    assert.match(q.role("movement-value").textContent,new RegExp(gap+" px"));
  }
  q.lang("zh");assert.match(q.role("spacing-controls").textContent,/每次采集的移动距离/);
  q.ui.hide();
});

test("movement follows the shorter calibrated side, rounds ties up and respects the half-side cap",async()=>{
  const p=setup();await p.ui.show();const current=parent(),profile=current.calibration.xy.profiles[0];
  const update=(width,height)=>{profile.bindings={width,height};p.ui.update(current);};
  update(650,1280);assert.equal(p.role("step_px").value,"215");
  update(2592,1945);p.role("movement").type("50");assert.equal(p.role("step_px").value,"972");
  p.role("movement").type("15");assert.equal(p.role("step_px").value,"292");
  update(900,600);assert.equal(p.role("step_px").value,"90");
  p.role("step_px").type("650");assert.equal(p.role("start").disabled,true);
  update(2592,1944);assert.equal(p.role("step_px").value,"650");
  p.role("movement").type("33");await p.role("start").click();assert.equal(p.calls.at(-1)[1].step_px,642);p.ui.hide();
});

test("the selected scan profile supplies geometry without local bindings and missing timing stays explicit",async()=>{
  const clock=sliderClock(),state={...ready(),selected_xy_profiles:{"5x":{id:"xy5",width:960,height:640}}};
  const p=setup(path=>path==="search-profiles"?refs():path==="scan/plan"?{grid:{total:13}}:state,{clock});
  await p.ui.show();await clock.flush();
  assert.equal(p.role("step_px").value,"211");assert.equal(p.role("timeEstimate").textContent,"After first scan");
  assert.equal(p.role("captureEstimate").textContent,"13");p.ui.hide();
});

test("movement estimates debounce read-only plans and ignore stale replies and other objectives",async()=>{
  const clock=sliderClock(),data={...ready(),seconds_per_capture_by_objective:{"5x":8,"50x":70}};
  let finish;
  const p=setup((path,body)=>{
    if(path==="search-profiles")return refs();
    if(path==="scan/plan")return body.step_px===778?new Promise(resolve=>{finish=resolve;}):{grid:{total:15}};
    return data;
  },{clock});
  await p.ui.show();p.calls.length=0;
  p.role("movement").type("35");p.role("movement").type("40");const first=clock.flush();
  p.role("movement").type("42");await clock.flush();
  assert.deepEqual(p.calls.map(([path,request])=>[path,request.step_px]),[["scan/plan",778],["scan/plan",816]]);
  assert.equal(p.role("captureEstimate").textContent,"15");assert.equal(p.role("timeEstimate").textContent,"≈2.0 min");
  finish({grid:{total:80}});await first;await p.tick();await clock.flush();
  assert.equal(p.calls.length,3);assert.equal(p.role("captureEstimate").textContent,"15");
  p.role("movement").type("30");p.ui.hide();await clock.flush();assert.equal(p.calls.length,3);
});

test("a running grid uses its saved spacing and pace, while current-view skips planning",async()=>{
  const clock=sliderClock(),p=setup(undefined,{clock});threeProfiles(p);await p.ui.show();p.ui._test.apply(linkedThree());
  p.calls.length=0;p.role("objective-20x").click();p.role("search-method").change("match_current_view");await clock.flush();
  assert.deepEqual(p.calls,[]);assert.equal(p.role("spacing-controls").hidden,true);
  p.role("objective-5x").click();
  p.ui._test.apply({...ready(),busy:true,seconds_per_capture_by_objective:{"5x":8},run:{status:"running",workflow:"fixed_window_v1",elapsed_s:12,grid:{dimensions:[2592,1944],step_px:200,completed:3,remaining:5,total:8}}});
  assert.equal(p.role("movement").disabled,true);assert.match(p.role("movement-value").textContent,/200 px/);
  assert.equal(p.role("step_px").value,"200");
  assert.equal(p.role("timeEstimate").textContent,"≈20 s");await clock.flush();assert.deepEqual(p.calls,[]);
  p.ui._test.apply(ready());assert.equal(p.role("movement").value,"33");p.ui.hide();
});

test("50x requires a completed 20x winner and starts with its parent identity and own profile",async()=>{
  const selections=[],p=setup(undefined,{onSelectProfile:(id,lens)=>selections.push([id,lens])});threeProfiles(p);await p.ui.show();
  p.ui._test.apply(linkedState());assert.equal(p.role("objective-20x").disabled,false);assert.equal(p.role("objective-50x").disabled,true);
  p.ui._test.apply(linkedThree());p.role("objective-50x").click();assert.equal(p.role("objective-50x").getAttribute("aria-selected"),"true");
  assert.match(p.role("parent-summary").textContent,/Completed 20× search: parent20/);assert.match(p.role("method-help").textContent,/full winning 20× image window.*Set 50× and focus/);
  assert.equal(p.role("profile-50x").value,"xy50");assert.doesNotMatch(p.role("profile-50x").textContent,/XY 5x|XY 20x/);assert.equal(p.role("step_px").getAttribute("max"),"300");
  await p.role("profile-50x").change("xy50");assert.deepEqual(selections,[["xy50","50x"]]);
  p.windows({profiles:[]});await p.ui._test.refreshWindows();assert.equal(p.role("start").disabled,false);
  p.role("step_px").type("100");p.role("confidence_threshold").type("95");p.calls.length=0;await p.role("start").click();
  assert.deepEqual(p.calls.at(-1).slice(0,2),["scan/start",{reference_id:"ref5",reference_revision:"revision1",objective:"50x",parent_run_id:"parent20",search_method:"full_window",step_px:100,max_seconds:1800,confidence_threshold:95}]);
  assert.equal(p.calls.some(([path])=>/focus|objective|capture/.test(path)),false);p.ui.hide();
});

test("50x preview uses the winning 20x footprint and requires its saved reference image",async()=>{
  const state=linkedThree(),grid={total:4,rows:2,columns:2,completed:0,remaining:4,polygon:footprint20,points:footprint20};
  const p=setup(path=>path==="search-profiles"?{sets:[{...refs().sets[0],lenses:{"5x":{},"20x":{},"50x":{}}}]}:path==="scan/plan"?{grid,objective:"50x",parent_run_id:"parent20",window_profile:{footprint_rotations:footprint20,bounds:{x:[1.3,1.8],y:[2.2,2.7]}}}:state);
  threeProfiles(p);await p.ui.show();p.role("objective-50x").click();p.calls.length=0;await p.role("gridPreview").click();
  assert.deepEqual(p.calls,[["scan/plan",{objective:"50x",parent_run_id:"parent20",search_method:"full_window",step_px:198}]]);
  assert.match(p.role("window-bounds").textContent,/1\.3000.*1\.8000.*2\.2000.*2\.7000/);
  const polygon=walk(p.role("map")).find(n=>n.getAttribute("class")==="sss-window-outline");assert.equal(polygon.getAttribute("points"),scan.logic.mapGeometry([],[],grid).window.map(point=>point.join(",")).join(" "));
  p.ui.setReferenceProfiles({sets:refs().sets,selected:"ref5"});assert.equal(p.role("start").disabled,true);assert.match(p.role("readiness").textContent,/50× image/);
  p.ui.setReferenceProfiles({sets:[{id:"foreign",lenses:{"50x":{}}}],selected:"foreign"});assert.equal(p.role("start").disabled,true);assert.match(p.role("readiness").textContent,/profile used for the completed 20× search/);
  p.ui.hide();
});

test("three objective tabs preserve settings, pinned results, and separate confidence preferences",async()=>{
  const storage=new Map(),localStorage={getItem:key=>storage.get(key)??null,setItem:(key,value)=>storage.set(key,value)};
  const p=setup(undefined,{localStorage});threeProfiles(p);await p.ui.show();p.ui._test.apply(linkedThree());
  for(const [lens,gap,threshold] of [["5x",350,55],["20x",150,35],["50x",80,25]]) {p.role("objective-"+lens).click();p.role("step_px").type(String(gap));p.role("confidence_threshold").type(String(threshold));}
  const child={...completed20(),id:"child50",objective:"50x",parent_run_id:"parent20",latest_observation:{id:"c50",width:800,height:600,image_url:"/child50.png"},result:{status:"target_centered",confidence_threshold:25},selection:{observation_id:"c50",status:"positioned",target_rotations:{x:1.6,y:2.6},actual_rotations:{x:1.59,y:2.61}}};
  p.ui._test.apply(linkedThree({...child,report_url:"/scan/child50/report.json"}));assert.equal(p.role("image").getAttribute("src"),"/child50.png");assert.match(p.role("run-status").textContent,/50×/);assert.deepEqual(reportLinks(p),["/scan/child50/report.json"]);
  assert.match(p.role("result").textContent,/Target center positioning complete/);assert.match(p.role("winning-view").textContent,/Saved image footprint \(rotations\)/);assert.doesNotMatch(p.role("winning-view").textContent,/later 20×|future 50×/);
  for(const [lens,gap,threshold] of [["5x",350,55],["20x",150,35],["50x",80,25]]) {p.role("objective-"+lens).click();assert.equal(p.role("step_px").value,String(gap));assert.equal(p.role("confidence_threshold").value,String(threshold));}
  const next=setup(undefined,{localStorage});threeProfiles(next);await next.ui.show();next.ui._test.apply(linkedThree());next.role("objective-50x").click();assert.equal(next.role("confidence_threshold").value,"25");next.role("objective-20x").click();assert.equal(next.role("confidence_threshold").value,"35");
  p.ui.hide();next.ui.hide();
});

test("50x Pause Resume Clear use the displayed run while Stop remains global",async()=>{
  const p=setup();threeProfiles(p);await p.ui.show();const child={id:"child50",objective:"50x",status:"running"};
  p.ui._test.apply({...linkedThree(child),busy:true});p.calls.length=0;
  assert.equal(p.role("clear-search").disabled,true);assert.equal(p.role("pause").disabled,true);assert.equal(p.role("stop").disabled,false);
  p.role("objective-50x").click();assert.equal(p.role("pause").disabled,false);await p.role("pause").click();assert.deepEqual(p.calls[0].slice(0,2),["scan/pause",{id:"child50"}]);
  const orphan={...linkedThree({...child,status:"paused",can_resume:true}),runs_by_objective:{"5x":null,"20x":null,"50x":{...child,status:"paused",can_resume:true}},refinement:{ready:false},refinements_by_objective:{"20x":{ready:false},"50x":{ready:false}}};
  p.ui._test.apply(orphan);assert.equal(p.role("start").disabled,true);assert.equal(p.role("resume").disabled,false);assert.equal(p.role("objective-50x").disabled,false);
  await p.role("resume").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["scan/resume",{id:"child50"}]);
  p.ui._test.apply({...orphan,runs_by_objective:{...orphan.runs_by_objective,"50x":{...child,status:"completed"}}});await p.role("clear-search").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["scan/clear",{id:"child50"}]);
  p.ui._test.apply({...linkedThree(child),busy:true,has_control:false});p.role("objective-5x").click();await p.role("stop").click();assert.deepEqual(p.calls.at(-1).slice(0,2),["scan/stop",{}]);p.ui.hide();
});

test("20x and 50x method choices are independent, persisted, and never start work on selection",async()=>{
  const storage=new Map(),localStorage={getItem:key=>storage.get(key)??null,setItem:(key,value)=>storage.set(key,value)};
  const p=setup(undefined,{localStorage});threeProfiles(p);await p.ui.show();p.ui._test.apply(linkedThree());p.calls.length=0;
  assert.equal(p.role("method-field").hidden,true);p.role("search-method").change("match_current_view");
  assert.equal(p.role("search-method").value,"match_current_view");
  p.role("objective-20x").click();assert.equal(p.role("method-field").hidden,false);assert.equal(p.role("search-method").value,"full_window");
  p.role("search-method").change("match_current_view");assert.match(p.role("method-help").textContent,/No match means no movement or automatic scan/);
  p.role("objective-50x").click();assert.equal(p.role("search-method").value,"full_window");assert.match(p.role("method-help").textContent,/winning 20×/);
  p.role("search-method").change("match_current_view");p.role("objective-20x").click();assert.equal(p.role("search-method").value,"match_current_view");
  p.role("search-method").change("full_window");p.role("objective-50x").click();assert.equal(p.role("search-method").value,"match_current_view");
  assert.equal(p.calls.length,0);
  const q=setup(undefined,{localStorage});threeProfiles(q);await q.ui.show();q.ui._test.apply(linkedThree());q.role("objective-20x").click();assert.equal(q.role("search-method").value,"full_window");q.role("objective-50x").click();assert.equal(q.role("search-method").value,"match_current_view");
  q.lang("zh");assert.match(q.role("method-help").textContent,/无匹配时不移动，也不自动扫描/);assert.match(q.role("search-method").textContent,/完整窗口搜索.*匹配当前视图/);
  p.ui.hide();q.ui.hide();
});

test("current-view hides grid controls and sends only the explicit start request",async()=>{
  for(const [lens,parentRun] of [["20x","parent5"],["50x","parent20"]]) {
    const state=linkedThree(),p=setup(path=>path==="search-profiles"?{sets:[{...refs().sets[0],lenses:{"5x":{},"20x":{},"50x":{}}}]}:path==="scan/plan"?{grid:{total:9,rows:3,columns:3,points:footprint20}}:state);
    threeProfiles(p);await p.ui.show();p.role("objective-"+lens).click();p.role("search-method").change("match_current_view");p.calls.length=0;
    assert.match(p.role("readiness").textContent,/Ready to match the current view/);
    for(const role of ["spacing-controls","gridPreview","preview-message","window-bounds"])assert.equal(p.role(role).hidden,true,role);
    assert.equal(p.role("gridPreview").disabled,true);
    await p.role("gridPreview").click();await p.ui._test.previewGrid();assert.deepEqual(p.calls,[]);
    assert.equal(p.role("minutes").disabled,false);assert.equal(p.role("confidence_threshold").disabled,false);
    await p.role("start").click();assert.deepEqual(p.calls[0].slice(0,2),["scan/start",{reference_id:"ref5",reference_revision:"revision1",objective:lens,parent_run_id:parentRun,search_method:"match_current_view",step_px:200,max_seconds:1800,confidence_threshold:60}]);
    assert.equal(p.calls.length,1);p.ui.hide();
  }
});

test("quick alignment preserves its unswept grid and displays the review image and remaining pixel offset",async()=>{
  const p=setup();threeProfiles(p);await p.ui.show();p.ui._test.apply(linkedThree());p.role("objective-20x").click();
  const run={...completed20(),search_method:"match_current_view",alignment:{phase:"completed",fallback_started:false,review:{center_error_px:[3.5,-2]}},grid:{total:9,completed:0,remaining:9,rows:3,columns:3,points:footprint20},coverage:{survey_complete:false},latest_observation:{id:"review",width:800,height:600,image_url:"/review.png"},latest_match:{observation_id:"review",result:{status:"low_confidence",confidence_threshold:60,candidates:[{confidence_score:25,accepted:false}]}},result:{status:"current_view_aligned"}};
  p.ui._test.apply({...linkedThree(),runs_by_objective:{...linkedThree().runs_by_objective,"20x":run}});
  assert.equal(p.role("image").getAttribute("src"),"/review.png");assert.equal(p.role("coverage-counts").hidden,true);
  assert.match(p.role("ranking-status").textContent,/full window was not scanned/);assert.doesNotMatch(p.role("ranking-status").textContent,/planned grid is complete/);
  assert.match(p.role("counts-help").textContent,/Review the new image/);assert.match(p.role("alignment-review").textContent,/3\.5000 \/ -2\.0000/);
  assert.match(p.role("confidence").textContent,/25\.0 \/ 100.*Below threshold/);assert.doesNotMatch(p.role("result").textContent,/no final image verification/);
  assert.equal(walk(p.role("map")).filter(n=>n.getAttribute("class")==="sss-grid-point").length,0);
  assert.equal(walk(p.role("map")).filter(n=>n.getAttribute("class")==="sss-tile sss-tile-usable").length,1);
  assert.match(p.role("run-method").textContent,/Match current view/);p.role("search-method").change("full_window");assert.match(p.role("run-method").textContent,/Match current view/);
  p.ui._test.apply({...linkedThree(),runs_by_objective:{...linkedThree().runs_by_objective,"20x":{...run,alignment:{...run.alignment,review:{center_error_px:null}}}}});assert.match(p.role("alignment-review").textContent,/no usable match/);
  p.ui.hide();
});

test("historical fallback results remain readable without resuming or starting work",async()=>{
  const p=setup();threeProfiles(p);await p.ui.show();p.ui._test.apply(linkedThree());p.role("objective-50x").click();
  const run={...completed20(),id:"child50",objective:"50x",status:"paused",search_method:"match_current_view",alignment:{phase:"fallback",fallback_started:true},can_resume:false,resume_blocked_reason:"Start a new operation. Automatic fallback was removed.",grid:{total:4,completed:1,remaining:3,rows:2,columns:2,points:footprint20},coverage:{survey_complete:false},result:null};
  p.ui._test.apply(linkedThree(run));p.calls.length=0;
  assert.equal(p.role("resume").disabled,true);await p.role("resume").click();assert.match(p.role("resume-reason").textContent,/Automatic fallback was removed/);
  assert.equal(p.role("coverage-counts").hidden,false);assert.match(p.role("counts-help").textContent,/Historical result.*used a full-window fallback/);
  assert.equal(walk(p.role("map")).filter(n=>n.getAttribute("class")?.startsWith("sss-grid-point")).length,4);assert.equal(p.calls.length,0);
  assert.equal(p.role("ranking-status").hidden,true);p.ui.hide();
});

test("current-view no match reports one capture without centering or completed grid claims",async()=>{
  for(const lens of ["20x","50x"]){
    const p=setup();threeProfiles(p);await p.ui.show();p.ui._test.apply(linkedThree());p.role("objective-"+lens).click();p.role("search-method").change("match_current_view");
    const run={id:"no-match-"+lens,objective:lens,status:"completed",workflow:"fixed_window_v1",search_method:"match_current_view",reason:"current_view_no_match",result:{status:"current_view_no_match"},alignment:{phase:"no_match",fallback_started:false},views_used:1,can_resume:false,grid:{total:9,completed:0,remaining:9,rows:3,columns:3,points:footprint20},latest_observation:{id:"initial",width:800,height:600,image_url:"/initial.png"},latest_match:{observation_id:"initial",result:{status:"no_match",candidates:[]}}};
    const state=linkedThree();state.runs_by_objective[lens]=run;p.calls.length=0;p.ui._test.apply(state);
    assert.match(p.role("run-status").textContent,/No match in current view/);assert.match(p.role("phase").textContent,/No match in current view/);
    assert.equal(p.role("image").getAttribute("src"),"/initial.png");assert.equal(p.role("coverage-counts").hidden,true);assert.equal(p.role("ranking").hidden,true);
    assert.match(p.role("counts-help").textContent,/One image captured.*No stage movement or window scan/);
    assert.match(p.role("result").textContent,/No match in current view.*No stage movement was sent.*Choose Full window search and Start search/);
    assert.doesNotMatch(p.role("result").textContent,/alignment finished|positioning complete|grid is complete|Review the new image/);
    assert.equal(p.role("resume").disabled,true);assert.equal(p.role("start").disabled,false);assert.deepEqual(p.calls,[]);
    p.lang("zh");assert.match(p.role("result").textContent,/当前视图无匹配.*未发送位移指令.*完整窗口搜索/);
    p.role("search-method").change("full_window");assert.equal(p.role("spacing-controls").hidden,false);assert.equal(p.role("gridPreview").hidden,false);assert.deepEqual(p.calls,[]);
    p.ui.hide();
  }
});

test("hidden full-window spacing cannot block current-view and its saved value is preserved",async()=>{
  for(const [spacing,internal] of [["",200],["-1",200],["9999",200],["600",300]]){
    const p=setup();threeProfiles(p);await p.ui.show();p.ui._test.apply(linkedThree());p.role("objective-20x").click();p.role("step_px").type(spacing);
    assert.equal(p.role("start").disabled,true);p.role("search-method").change("match_current_view");assert.equal(p.role("start").disabled,false);
    p.calls.length=0;await p.role("start").click();assert.equal(p.calls[0][0],"scan/start");assert.equal(p.calls[0][1].step_px,internal);assert.equal(p.calls.length,1);
    assert.equal(p.ui._test.values().step_px,spacing);p.role("search-method").change("full_window");assert.equal(p.role("step_px").value,spacing);assert.equal(p.role("start").disabled,true);
    p.ui.hide();
  }
});

test("current-view still validates its visible time and confidence settings",async()=>{
  const p=setup();threeProfiles(p);await p.ui.show();p.ui._test.apply(linkedThree());p.role("objective-50x").click();p.role("search-method").change("match_current_view");
  p.role("minutes").type("0");assert.equal(p.role("start").disabled,true);p.role("minutes").type("2");assert.equal(p.role("start").disabled,false);
  p.role("confidence_threshold").type("101");assert.equal(p.role("start").disabled,true);p.role("confidence_threshold").type("20");assert.equal(p.role("start").disabled,false);
  p.ui.hide();
});

test("paused efficient run resumes its saved method even when a different method is selected for a new run",async()=>{
  const p=setup();threeProfiles(p);await p.ui.show();p.ui._test.apply(linkedThree());p.role("objective-50x").click();
  const run={id:"child50",objective:"50x",status:"paused",workflow:"fixed_window_v1",search_method:"match_current_view",alignment:{phase:"captured",fallback_started:false},can_resume:true};
  p.ui._test.apply(linkedThree(run));p.role("search-method").change("full_window");p.calls.length=0;
  assert.match(p.role("run-method").textContent,/Match current view/);await p.role("resume").click();assert.deepEqual(p.calls[0].slice(0,2),["scan/resume",{id:"child50"}]);p.ui.hide();
});

test("invalid or unavailable browser storage keeps full-window defaults",async()=>{
  for(const localStorage of [{getItem:()=>"unknown",setItem:()=>{}},{getItem:()=>{throw Error("Blocked");},setItem:()=>{throw Error("Blocked");}}]) {
    const p=setup(undefined,{localStorage});threeProfiles(p);await p.ui.show();p.ui._test.apply(linkedThree());p.role("objective-20x").click();assert.equal(p.role("search-method").value,"full_window");
    p.role("search-method").change("match_current_view");assert.equal(p.role("search-method").value,"match_current_view");p.ui.hide();
  }
});

const centerSources = () => ({"20x":{ready:true,source_objective:"5x",source_run_id:"parent5",observation_id:"o1"},"50x":{ready:true,source_objective:"20x",source_run_id:"parent20",observation_id:"o2"}});
const offsetParent = () => ({...parent(),calibration:{...parent().calibration,offset:{selected_id:"offset1",profiles:[{id:"offset1",revision:"offset-rev1",name:"Lens offsets",complete:true},{id:"offset-draft",revision:"draft-rev",name:"Draft offsets",complete:false}]}}});

test("every ranked 5x card can explicitly center its own marked point without sending coordinates",async()=>{
  const p=setup();await p.ui.show();p.ui._test.apply({...ready(),run:completed5()});p.calls.length=0;
  const buttons=walk(p.role("ranking-cards")).filter(n=>n.getAttribute("data-role")==="sss-center-candidate");
  assert.equal(buttons.length,5);assert.ok(buttons.every(button=>!button.disabled));
  assert.match(buttons[1].getAttribute("title"),/Set 5×.*selects this view/);assert.deepEqual(p.calls,[]);
  await buttons[1].click();assert.deepEqual(p.calls[0].slice(0,2),["scan/center-candidate",{id:"parent5",observation_id:"o1"}]);p.ui.hide();
});

test("candidate centering disables on busy control loss stale state or missing marked point",async()=>{
  const p=setup();await p.ui.show();const run=completed5();
  for(const value of [{...ready(),run,busy:true},{...ready(),run,has_control:false},{...ready(),run:{...run,status:"running"}}]){
    p.ui._test.apply(value);assert.equal(p.role("center-candidate").disabled,true);assert.equal(p.role("stop").disabled,false);
  }
  p.ui._test.apply({...ready(),run});p.ui.update({...parent(),stage_ready:false});assert.equal(p.role("center-candidate").disabled,true);
  p.ui.update(parent());run.top_candidates[0].match.anchor=null;p.ui._test.apply({...ready(),run});assert.equal(p.role("center-candidate").disabled,true);
  p.ui.hide();
});

test("manual target choice selects its card while preserving automatic ranking and score",async()=>{
  const p=setup();await p.ui.show();const run=completed5();run.target_choice={observation_id:"o1",status:"positioned",target_rotations:{x:2.25,y:2.5},actual_rotations:{x:2.249,y:2.501}};
  p.ui._test.apply({...ready(),run});const cards=p.role("ranking-cards").children;
  assert.doesNotMatch(cards[0].className,/sss-candidate-selected/);assert.match(cards[1].className,/sss-candidate-selected/);
  assert.match(cards[1].textContent,/Selected target image.*Requested target-center X \/ Y \(rot\)2\.2500 \/ 2\.5000/);
  assert.equal(run.winning_view.observation_id,"o0");assert.match(cards[0].textContent,/#190\.0 \/ 100/);p.ui.hide();
});

test("20x and 50x return buttons use their immediate parent and pinned lens-offset profile",async()=>{
  for(const lens of ["20x","50x"]){
    const p=setup();await p.ui.show();p.ui.update(offsetParent());p.ui._test.apply({...linkedThree(),centering_by_objective:centerSources()});
    assert.equal(p.role("center-parent").hidden,true);p.role("objective-"+lens).click();p.calls.length=0;
    assert.equal(p.role("center-parent").hidden,false);assert.equal(p.role("centerParent").disabled,false);assert.deepEqual(p.calls,[]);
    assert.equal(p.role("centerParent").textContent,lens==="20x"?"Return to 5× target":"Return to 20× target");
    assert.match(p.role("center-parent").textContent,lens==="20x"?/difference from 5× to 20×/:/difference from 20× to 50×/);
    await p.role("centerParent").click();assert.deepEqual(p.calls[0].slice(0,2),["scan/center-parent",{id:lens==="20x"?"parent5":"parent20",objective:lens,offset_profile_id:"offset1",offset_profile_revision:"offset-rev1"}]);p.ui.hide();
  }
});

test("offset selector is read-only until selected and does not start centering or scan",async()=>{
  const selections=[],p=setup(undefined,{onSelectOffsetProfile:id=>selections.push(id)});await p.ui.show();p.ui.update(offsetParent());
  p.ui._test.apply({...linkedThree(),centering_by_objective:centerSources()});p.role("objective-20x").click();p.calls.length=0;
  assert.equal(p.role("offset-profile").value,"offset1");assert.equal(p.role("offset-profile").children.find(n=>n.value==="offset-draft").disabled,true);
  await p.role("offset-profile").change("offset1");assert.deepEqual(selections,["offset1"]);assert.deepEqual(p.calls,[]);
  p.ui.update({...offsetParent(),calibration:{...offsetParent().calibration,offset:{...offsetParent().calibration.offset,selected_id:null}}});
  assert.equal(p.role("centerParent").disabled,true);assert.match(p.role("center-parent-reason").textContent,/Choose a saved lens offset/);p.ui.hide();
});

test("50x can expose manual return to a completed 20x target independently of scan eligibility",async()=>{
  const p=setup();await p.ui.show();p.ui.update(offsetParent());p.ui._test.apply({...linkedThree(),centering_by_objective:centerSources(),refinements_by_objective:{"20x":{ready:true,parent_run_id:"parent5"},"50x":{ready:false}}});
  assert.equal(p.role("objective-50x").disabled,false);p.role("objective-50x").click();
  assert.equal(p.role("centerParent").disabled,false);assert.equal(p.role("start").disabled,true);assert.match(p.role("readiness").textContent,/Complete a 20× search/);
  p.ui.hide();
});

test("positioning results distinguish requested coordinates from measurements and remain stoppable",async()=>{
  const p=setup();await p.ui.show();p.ui.update(offsetParent());const state={...linkedThree(),centering_by_objective:centerSources(),busy:true,positioning:{id:"position1",action:"center-parent",objective:"20x",source_run_id:"parent5",status:"running",message:"Moving Y, then X.",target_rotations:{x:1.7,y:2.3}}};
  p.ui._test.apply(state);p.role("objective-20x").click();assert.equal(p.role("positioning").hidden,false);
  assert.match(p.role("positioning").textContent,/Requested X \/ Y \(rot\): 1\.7000 \/ 2\.3000/);assert.doesNotMatch(p.role("positioning").textContent,/Measured after move/);
  assert.equal(p.role("centerParent").disabled,true);assert.equal(p.role("stop").disabled,false);
  p.ui._test.apply({...state,busy:false,positioning:{...state.positioning,status:"positioned",actual_rotations:{x:1.699,y:2.301}}});
  assert.match(p.role("positioning").textContent,/Measured after move X \/ Y \(rot\): 1\.6990 \/ 2\.3010/);
  p.lang("zh");assert.match(p.role("centerParent").textContent,/返回 5× 目标/);assert.match(p.role("positioning").textContent,/移动后实测/);p.ui.hide();
});

test("every ranked 20x and 50x target centers explicitly through its own saved observation",async()=>{
  const p=setup();await p.ui.show();const child={...completed20(),id:"child50",objective:"50x",parent_run_id:"parent20"};
  p.ui._test.apply({...linkedThree(child),centering_by_objective:centerSources()});p.role("objective-20x").click();p.calls.length=0;
  const buttons=walk(p.role("ranking-cards")).filter(n=>n.getAttribute("data-role")==="sss-center-candidate");
  assert.equal(buttons.length,5);assert.ok(buttons.every(button=>!button.disabled));
  assert.match(buttons[0].getAttribute("title"),/Set 20×.*selects this view/);assert.deepEqual(p.calls,[]);
  await buttons[2].click();assert.deepEqual(p.calls[0].slice(0,2),["scan/center-candidate",{id:"parent20",observation_id:"o2"}]);
  p.ui._test.apply({...linkedThree(child),centering_by_objective:centerSources()});p.role("objective-50x").click();
  p.calls.length=0;
  const finalButtons=walk(p.role("ranking-cards")).filter(n=>n.getAttribute("data-role")==="sss-center-candidate");
  assert.equal(finalButtons.length,5);assert.ok(finalButtons.every(button=>!button.disabled));
  assert.match(finalButtons[0].getAttribute("title"),/Set 50\u00d7.*selects this target/);assert.doesNotMatch(finalButtons[0].getAttribute("title"),/next search/);assert.deepEqual(p.calls,[]);
  await finalButtons[3].click();assert.deepEqual(p.calls[0].slice(0,2),["scan/center-candidate",{id:"child50",observation_id:"o3"}]);
  p.lang("zh");assert.equal(p.role("centerParent").textContent,"返回 20× 目标");p.ui.hide();
});

test("20x chosen target updates selected summary without changing ranking or issuing movement",async()=>{
  const p=setup();await p.ui.show();const run=completed20();
  p.ui._test.apply({...linkedThree(),runs_by_objective:{"5x":completed5(),"20x":run}});p.role("objective-20x").click();p.calls.length=0;
  run.target_choice={observation_id:"o2",status:"positioned",target_rotations:{x:1.55,y:2.55},actual_rotations:{x:1.549,y:2.551},view:{...run.top_candidates[2],footprint_rotations:footprint20}};
  p.ui._test.apply({...linkedThree(),runs_by_objective:{"5x":completed5(),"20x":run}});
  const cards=p.role("ranking-cards").children;
  assert.doesNotMatch(cards[0].className,/sss-candidate-selected/);assert.match(cards[2].className,/sss-candidate-selected/);
  assert.match(p.role("requested-center").textContent,/1\.5500 \/ 2\.5500/);
  assert.match(p.role("winning-view").textContent,/Selected captured view/);
  assert.equal(run.winning_view.observation_id,"o0");assert.match(cards[0].textContent,/#190\.0 \/ 100/);
  assert.deepEqual(p.calls,[]);p.ui.hide();
});

test("50x parent centering cannot use legacy 5x, missing, or unavailable source evidence",async()=>{
  const p=setup();await p.ui.show();p.ui.update(offsetParent());
  for(const source of [undefined,{ready:true,source_objective:"5x",source_run_id:"parent5"},{ready:true,source_objective:"20x"},{ready:false,source_objective:"20x",source_run_id:"parent20"}]){
    p.ui._test.apply({...linkedThree(),centering_by_objective:{...centerSources(),"50x":source}});
    p.role("objective-50x").click();p.calls.length=0;
    assert.equal(p.role("centerParent").disabled,true);
    assert.match(p.role("center-parent-reason").textContent,/Complete a 20× search/);
    await p.role("centerParent").click();assert.deepEqual(p.calls,[]);
  }
  p.ui.hide();
});

test("20x and 50x candidate buttons retain busy, ownership and marked-point guards",async()=>{
  for(const objective of ["20x","50x"]){
    const p=setup();await p.ui.show();const run={...completed20(),id:objective==="50x"?"child50":"parent20",objective},base={...linkedThree(),runs_by_objective:{...linkedThree().runs_by_objective,[objective]:run}};
    p.ui._test.apply(base);p.role("objective-"+objective).click();
    for(const change of [{busy:true},{has_control:false},{runs_by_objective:{[objective]:{...run,status:"running"}}}]){
      p.ui._test.apply({...base,...change});assert.equal(p.role("center-candidate").disabled,true);assert.equal(p.role("stop").disabled,false);
    }
    p.ui._test.apply(base);p.ui.update({...parent(),stage_ready:false});assert.equal(p.role("center-candidate").disabled,true);
    p.ui.update(parent());run.top_candidates[0].match.anchor=null;
    p.ui._test.apply(base);assert.equal(p.role("center-candidate").disabled,true);p.ui.hide();
  }
});
