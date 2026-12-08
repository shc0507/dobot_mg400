import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
const require = createRequire(import.meta.url);
const windowUI = require("../src/orchestrator/web/static/console/sample-search-window.js");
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
const corner=(x,y)=>({position_rotations:{x,y,insert:28},captured_at:1800000000});
const state=()=>({profiles:[{id:"w1",name:"Window one",revision:"r1",complete:true,bounds:{x:[1,2],y:[3,5]}}],draft:{id:"draft1",name:"5x Search Window 2026-12-08",corners:{a:corner(1,3),b:corner(2,5)}},loaded_revision:null,selected_id:"w1",current_position:{x:1.5,y:4,insert:28},record_ready:true,record_message:"",default_name:"5x Search Window 2026-12-08"});
function setup() {
  let response=state(),language="en",allowed=true,working=false,interval;
  const calls=[],downloads=[],revoked=[];
  const environment={document:{hidden:false,createElementNS:(_,tag)=>new Element(tag)},setInterval:fn=>{interval=fn;return 1;},clearInterval:()=>{interval=null;},Blob,URL:{createObjectURL:blob=>{downloads.push(blob);return "blob:test";},revokeObjectURL:url=>revoked.push(url)}};
  const api={el,lang:()=>language,request:async(path,...args)=>{calls.push([path,...args]);if(response instanceof Error)throw response;return response;}};
  const ui=windowUI.create({api,environment,canRecord:()=>allowed,isBusy:()=>working}),root=el("section");ui.mount(root);
  return {ui,root,calls,downloads,revoked,role:name=>walk(root).find(node=>node.getAttribute("data-role")==="ssw-"+name),response:value=>{response=value;},tick:()=>interval?.(),allow:value=>{allowed=value;ui.update();},busy:value=>{working=value;ui.update();},lang:value=>{language=value;ui.rebuild();}};
}

test("window editor opens with reads, live measured coordinates, two diagonal corners and no motor requests",async()=>{
  const p=setup();await p.ui.show();assert.deepEqual(p.calls,[["windows/state"]]);
  assert.match(p.role("current").textContent,/X1\.5000rotY4\.0000rotInsert28\.0000rot/);
  assert.match(p.role("corner-a").textContent,/1\.0000.*3\.0000/);assert.match(p.role("bounds").textContent,/X 1\.0000.*2\.0000.*Y 3\.0000.*5\.0000/);
  assert.ok(walk(p.role("preview")).some(n=>n.getAttribute("class")==="ssw-rectangle"));
  await p.role("record-a").click();await p.role("record-b").click();
  assert.deepEqual(p.calls.slice(1).map(c=>c.slice(0,2)),[["windows/corner",{slot:"a"}],["windows/corner",{slot:"b"}]]);
  assert.match(p.role("draft").textContent,/Unsaved/);assert(p.calls.every(c=>!(/move|capture|autofocus/.test(c[0]))));p.ui.hide();
});

test("date default, new, load, revision-safe save, copy, corner removal and profile deletion",async()=>{
  const p=setup();await p.ui.show();assert.equal(p.role("name").value,"5x Search Window 2026-12-08");
  p.role("name").type("Edited rectangle");await p.tick();assert.equal(p.role("name").value,"Edited rectangle");
  await p.role("save").click();assert.deepEqual(p.calls.at(-1),["windows/save",{name:"Edited rectangle",as_new:false}]);
  p.response({...state(),draft:{...state().draft,id:"w1",name:"Window one"},loaded_revision:"r1"});await p.role("load").click();assert.deepEqual(p.calls.at(-1),["windows/load",{id:"w1"}]);
  p.role("name").type("Changed saved window");await p.role("save").click();assert.deepEqual(p.calls.at(-1),["windows/save",{name:"Changed saved window",as_new:false,expected_revision:"r1"}]);
  await p.role("copy").click();assert.deepEqual(p.calls.at(-1),["windows/save",{name:"Window one",as_new:true}]);
  await p.role("clear-a").click();assert.deepEqual(p.calls.at(-1),["windows/corner-delete",{slot:"a"}]);
  await p.role("delete").click();assert.deepEqual(p.calls.at(-1),["windows/delete",{id:"w1"}]);
  await p.role("new").click();assert.deepEqual(p.calls.at(-1),["windows/new",{}]);p.ui.hide();
});

test("record is disabled for moving or unavailable readings and during other operations",async()=>{
  const p=setup();await p.ui.show();p.allow(false);assert.equal(p.role("record-a").disabled,true);
  p.allow(true);p.ui._test.apply({...state(),record_ready:false,record_message:"Stage moving."});assert.equal(p.role("record-b").disabled,true);assert.match(p.role("readiness").textContent,/Stage moving/);
  p.ui._test.apply(state());p.busy(true);for(const role of ["record-a","record-b","save","new","delete"])assert.equal(p.role(role).disabled,true);
  p.busy(false);p.response(new Error("No stage response"));await p.tick();assert.equal(p.role("record-a").disabled,true);assert.match(p.role("current").textContent,/—/);assert.equal(p.role("refresh").disabled,false);
  await p.role("clear").click();assert.equal(p.role("error").hidden,true);assert.equal(p.role("record-a").disabled,true);p.ui.hide();
});

test("upload validates JSON size, export uses the selected saved profile and cleans the object URL",async()=>{
  const p=setup();await p.ui.show();const upload=p.role("upload");
  upload.files=[{size:windowUI.logic.MAX_UPLOAD+1,text:async()=>"{}"}];await upload.change("bad");assert.match(p.role("error").textContent,/256 KiB/);
  upload.files=[{size:4,text:async()=>"oops"}];await upload.change("bad");assert.match(p.role("error").textContent,/valid JSON/);
  upload.files=[{size:2,text:async()=>"{}"}];await upload.change("profile.json");assert.deepEqual(p.calls.at(-1),["windows/upload",{profile:"{}"}]);
  p.response({id:"w1",name:"Window one",corners:state().draft.corners});await p.role("export").click();assert.equal(p.calls.at(-1)[0],"windows/profile/w1");assert.equal(p.downloads.length,1);assert.deepEqual(p.revoked,["blob:test"]);assert.equal(JSON.parse(await p.downloads[0].text()).id,"w1");p.ui.hide();
});

test("rectangle accepts either diagonal direction and never invents a zero-area window",()=>{
  assert.deepEqual(windowUI.logic.rectangle({a:corner(2,5),b:corner(1,3)}),{x:[1,2],y:[3,5]});
  for(const corners of [{},{a:corner(1,2)},{a:corner(1,2),b:corner(1,4)},{a:corner(1,2),b:corner(2,2)},{a:corner(NaN,2),b:corner(2,3)}])assert.equal(windowUI.logic.rectangle(corners),null);
  assert.equal(windowUI.logic.defaultName(new Date(2026,11,8)),"5x Search Window 2026-12-08");
});

test("language rebuild preserves draft input and hidden editor stops polling without commands",async()=>{
  const p=setup();await p.ui.show();p.role("name").type("My rectangle");p.lang("zh");assert.equal(p.role("name").value,"My rectangle");assert.match(p.role("editor").textContent,/记录角点 A/);
  p.calls.length=0;p.ui.hide();assert.equal(p.tick(),undefined);assert.deepEqual(p.calls,[]);
});
