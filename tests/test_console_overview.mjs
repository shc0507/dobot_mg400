import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const shellPath = require.resolve("../src/orchestrator/web/static/console/shell.js");
const path = require.resolve("../src/orchestrator/web/static/console/overview.js");

class Element {
  constructor(tag) {
    Object.assign(this, { tagName: tag.toUpperCase(), children: [], attributes: {}, listeners: new Map(), hidden: false, disabled: false,
      className: "", ownText: "", value: "", scrollTop: 0 });
  }
  set textContent(value) { this.ownText = String(value); this.children = []; }
  get textContent() { return this.ownText + this.children.map(child => child.textContent).join(""); }
  set innerHTML(_value) { throw new Error("The workspace must not parse data as HTML."); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.ownText = ""; this.children = [...children]; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  addEventListener(event, callback) { this.listeners.set(event, callback); }
  click() { if (!this.disabled) this.listeners.get("click")?.({ preventDefault() {} }); }
  all() { return [this, ...this.children.flatMap(child => child.all())]; }
  button(text) { return this.all().find(node => node.tagName === "BUTTON" && node.textContent.startsWith(text)); }
}

function mount(snapshot) {
  delete require.cache[path];
  const shell = require(shellPath);
  let registered = null;
  globalThis.window = { LabConsole: { logic: shell.logic, SERVICES: shell.SERVICES, register: item => { registered = item; } } };
  globalThis.setInterval = () => 1;
  require(path);
  const calls = [];
  const listeners = { state: [], language: [] };
  const tables = { en: { ...shell.strings.en, ...registered.i18n.en } };
  const api = {
    t: (key, vars) => shell.logic.translate(tables, "en", key, vars),
    state: () => snapshot.value,
    onState: fn => listeners.state.push(fn),
    onLanguage: fn => listeners.language.push(fn),
    deviceName: id => id[0].toUpperCase() + id.slice(1),
    safetyStop: async action => { calls.push(["stop", action]); return {}; },
    take: async device => { calls.push(["take", device]); },
    release: async device => { calls.push(["release", device]); },
    releaseAll: async () => { calls.push(["release-all"]); },
    consoleRequest: async () => ({ events: [{ service: "robot", level: "warning", message: "Hot", ts_unix: 1 }], errors: {} }),
    notify: () => {},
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
  const root = new Element("section");
  registered.mount(root, api);
  return { root, calls, api, registered, refresh: () => listeners.state.forEach(fn => fn()), setLanguage: () => listeners.language.forEach(fn => fn()) };
}

test("the Overview updates in place, so a state update keeps every button", async () => {
  const snapshot = { value: { services: [{ id: "robot", phase: "ready" }], control: [] } };
  const page = mount(snapshot);
  const stop = page.root.button("Stop heat and gas");
  const take = page.root.all().find(node => node.getAttribute("aria-label") === "Take control of Robot");
  assert.equal(take.disabled, false);
  snapshot.value = { services: [{ id: "robot", phase: "ready" }], control: [{ device: "robot", mine: true, state: "held" }] };
  page.refresh();
  assert.equal(page.root.button("Stop heat and gas"), stop);
  assert.equal(take.textContent, "Release");
  assert.equal(take.getAttribute("aria-label"), "Release Robot");
  // A device that is not configured says so and offers no button.
  const stageRow = page.root.all().find(node => node.className === "lc-row" && node.textContent.startsWith("Stage"));
  assert.match(stageRow.textContent, /Not configured/);
  assert.equal(stageRow.children[2].hidden, true);
  await new Promise(resolve => setImmediate(resolve));
  assert.match(page.root.textContent, /Robotwarning.*Hot/);
});

test("a device held by an agent session names the agent holder", () => {
  const holder = "agent-chip-transfer-olares@olares-0123456789ab";
  const snapshot = { value: { services: [{ id: "robot", phase: "ready" }], control: [{ device: "robot", mine: false, state: "held", holder }] } };
  const page = mount(snapshot);
  const robotRow = () => page.root.all().find(node => node.className === "lc-row" && node.textContent.startsWith("Robot"));
  assert.equal(robotRow().children[1].textContent, holder);
  snapshot.value = { ...snapshot.value, control: [{ device: "robot", mine: false, state: "held", holder: "console-control-ab" }] };
  page.refresh();
  assert.equal(robotRow().children[1].textContent, "Console (other page)");
});

test("empty cards, free holders and info levels are hidden", async () => {
  const snapshot = { value: { services: [{ id: "robot", phase: "ready" }], control: [] } };
  const page = mount(snapshot);
  const card = id => page.root.all().find(node => node.tagName === "SECTION" && node.getAttribute("aria-labelledby") === id);
  assert.equal(card("ov-run").hidden, true);
  const robotRow = page.root.all().find(node => node.className === "lc-row" && node.textContent.startsWith("Robot"));
  assert.equal(robotRow.children[1].hidden, true);
  assert.doesNotMatch(page.root.textContent, /Free/);
  snapshot.value = { ...snapshot.value, run: { id: "r1", status: "running", steps: [] } };
  page.refresh();
  assert.equal(card("ov-run").hidden, false);
  await new Promise(resolve => setImmediate(resolve));
  const levels = page.root.all().filter(node => node.className === "lc-event-level");
  assert.deepEqual(levels.map(node => node.textContent), ["warning"]);
});

test("each Safety button acts on 1 press and is never disabled", () => {
  const page = mount({ value: { services: [], control: [] } });
  // STOP ALL MOTION is in the header on every page, not in the card.
  assert.equal(page.root.all().some(node => node.tagName === "BUTTON" && node.textContent.includes("STOP ALL MOTION")), false);
  for (const text of ["Stop heat and gas", "Stop all gas"]) {
    const button = page.root.button(text);
    button.click();
    button.click();
    assert.equal(button.disabled, false);
  }
  assert.deepEqual(page.calls, [["stop", "heat"], ["stop", "heat"], ["stop", "gas"], ["stop", "gas"]]);
});

test("event read errors can be dismissed without clearing history or changing control", async () => {
  const page = mount({ value: { services: [{ id: "robot", phase: "ready" }], control: [] } });
  await new Promise(resolve => setImmediate(resolve));
  let errors = { robot: "unreachable" };
  page.api.consoleRequest = async () => ({ events: [{ service: "robot", level: "error", message: "Saved history", ts_unix: 2 }], errors });
  const read = async () => { page.registered.hide(); page.registered.show(); await new Promise(resolve => setImmediate(resolve)); };
  await read();
  const box = page.root.all().find(node => node.className === "lc-muted lc-message-row");
  const calls = page.calls.length;
  assert.equal(box.hidden, false);
  box.button("Clear message").click();
  await read();
  assert.equal(box.hidden, true);
  assert.equal(page.calls.length, calls);
  assert.match(page.root.textContent, /Saved history/);
  assert.equal(page.root.button("Take control").disabled, false);
  errors = { robot: "another failure" };
  await read();
  assert.equal(box.hidden, false);
  errors = { robot: "unreachable" };
  await read();
  assert.equal(box.hidden, false);
  box.button("Clear message").click();
  errors = {};
  await read();
  errors = { robot: "unreachable" };
  await read();
  assert.equal(box.hidden, false);
  page.registered.hide();
});

test("the event filters update in place", () => {
  const page = mount({ value: { services: [], control: [] } });
  const select = page.root.all().find(node => node.tagName === "SELECT");
  select.listeners.get("change")({ target: { value: "stage" } });
  assert.equal(select.value, "stage");
  assert.equal(page.root.button("All").getAttribute("aria-pressed"), "false");
  page.root.button("Warnings").click();
  assert.equal(select.value, "");
  assert.equal(page.root.button("Warnings").getAttribute("aria-pressed"), "true");
});

test("the events poll runs one read at a time and only while the Overview shows", async () => {
  let intervals = 0, cleared = 0;
  const page = mount({ value: { services: [], control: [] } });
  await new Promise(resolve => setImmediate(resolve));
  let reads = 0, finish;
  page.api.consoleRequest = () => { reads++; return new Promise(resolve => { finish = resolve; }); };
  globalThis.setInterval = () => ++intervals;
  globalThis.clearInterval = () => { cleared++; };
  page.registered.hide();
  assert.equal(cleared, 1);
  page.registered.show(); page.registered.show();
  assert.equal(intervals, 1);
  assert.equal(reads, 1);
  finish({ events: [], errors: {} }); await new Promise(resolve => setImmediate(resolve));
  page.registered.hide(); page.registered.show();
  page.registered.show();
  assert.equal(reads, 2);
});
