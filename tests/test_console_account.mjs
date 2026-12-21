import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

let workspace;
globalThis.window = { LabConsole: { register(value) { workspace = value; } } };
createRequire(import.meta.url)("../src/orchestrator/web/static/console/account.js");
const { minutes, countdown, selection, canExtend } = workspace.logic;
const flush = () => new Promise(resolve => setImmediate(resolve));

test("Account has both languages and deliberately distinct time limits", () => {
  assert.equal(workspace.id, "account");
  assert.deepEqual(Object.keys(workspace.i18n.en), Object.keys(workspace.i18n.zh));
  assert.equal(minutes("60"), 60);
  assert.equal(minutes("custom", "3"), 3);
  for (const value of ["", "1.5", -1, 0, "unlimited", 525601]) assert.ok(Number.isNaN(minutes("custom", value)));
  assert.equal(minutes("unlimited"), null);
  assert.equal(countdown(3599.7), "01:00:00");
  assert.equal(countdown(-1), "00:00:00");
  assert.equal(countdown(76), "00:01:16");
});

test("key selection does not replace a choice with another when several keys are available", () => {
  const keys = [{ id: "A", enabled: false }, { id: "B", enabled: true }, { id: "C", enabled: true }];
  assert.equal(selection(keys, "A"), null);
  assert.equal(selection(keys, "C").id, "C");
  assert.equal(selection(keys.slice(0, 2)).id, "B");
  assert.equal(selection(keys.slice(0, 1)), null);
});

test("only the current signer can extend a timed session, including to unlimited", () => {
  const session = { user_id: "A", expires_at: 5000 };
  assert.ok(!canExtend(session, "A", 60, 1000));
  assert.ok(canExtend(session, "A", 120, 1000));
  assert.ok(canExtend(session, "A", null, 1000));
  assert.ok(!canExtend(session, "B", null, 1000));
  assert.ok(!canExtend(session, "A", null, 5000));
  assert.ok(!canExtend({ ...session, expires_at: null }, "A", 120, 1000));
});

class Element {
  constructor(tag, props, children) {
    this.tag = tag;
    this.value = "";
    this.textContent = "";
    this.listeners = {};
    this.style = {};
    for (const [name, value] of Object.entries(props)) {
      if (name === "text") this.textContent = String(value);
      else if (name.startsWith("on")) this.addEventListener(name.slice(2), value);
      else this.setAttribute(name, value);
    }
    this.replaceChildren(...children);
  }
  set innerHTML(_) { throw new Error("Render user input with textContent."); }
  setAttribute(name, value) { this[name] = value; }
  addEventListener(name, cb) { this.listeners[name] = cb; }
  replaceChildren(...items) { this.children = items.flat().filter(item => item instanceof Element); }
  focus() {}
  all() { return [this, ...this.children.flatMap(child => child.all())]; }
  querySelectorAll(selector) {
    return this.all().filter(node => selector.split(", ").some(part => {
      if (part.startsWith(".")) return node.class?.split(" ").includes(part.slice(1));
      const [tag, type] = part.split('[type="');
      return node.tag === tag && (!type || node.type === type.split('"')[0]);
    }));
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0]; }
  fire(name) { return this.listeners[name]?.({ preventDefault() {}, target: this }); }
}
const el = (tag, props = {}, ...children) => new Element(tag, props, children);
const totals = { requests: 0, input_tokens: 0, output_tokens: 0, total_tokens: 0, cost_usd: null };
const gpt = "openai/gpt-6.1-sol", opus = "anthropic/claude-opus-5-5", kimi = "kimi/kimi-k3";
const demo = () => ({
  version: "1", now: 1000, session: null, provider: "Token Station", model: opus,
  models: [gpt, opus, kimi], default_model: opus,
  simulated: true, users: [{ id: "A", name: "<a>" }, { id: "B", name: "Bruce" }, { id: "C", name: "Gone", archived: true }],
  profiles: [{ id: "P", revision: 2, name: "<profile>", enabled: true, masked_key: "gw-••••demo", model: gpt }],
  today: totals, current: totals, month: totals,
});
const claudeModels = ["claude-code/default", "claude-code/opus", "claude-code/sonnet", "claude-code/haiku"];
function withClaude(access = true) {
  const state = demo();
  state.providers = [
    { id: "token_station", name: "Token Station", models: state.models, default_model: opus },
    { id: "claude_code", name: "Claude Code", models: claudeModels, default_model: claudeModels[0] },
  ];
  state.profiles[0].provider = "token_station";
  state.profiles.push({ id: "C1", name: "Claude profile", provider: "claude_code", model: claudeModels[2],
    owner_id: "B", added_by: "Bruce", masked_key: "sk-ant-oat01-••••demo", enabled: true,
    personal_access: access, revision: 1 });
  return state;
}

async function mount(t, state = demo()) {
  globalThis.document = new EventTarget();
  const root = el("div"), posts = [];
  const request = async (path, data) => {
    if (path === "state") return structuredClone(state);
    if (path.startsWith("activity?")) return { events: [] };
    if (path.startsWith("usage?")) return { totals, by_user: [], days: [], requests: [] };
    posts.push({ path, ...data });
    if (path === "test") return { message: "Simulated test succeeded" };
    state.version = String(Number(state.version) + 1);
    return structuredClone(state);
  };
  workspace.mount(root, { el, base: "/console", t: key => workspace.i18n.en[key], lang: () => "en", onLanguage() {}, request });
  workspace.show();
  t.after(() => { workspace.hide(); delete globalThis.document; });
  await flush();
  const button = text => root.all().find(node => node.tag === "button" && node.textContent === text);
  return { root, posts, button, state };
}

test("signature is explicit, disabled until selected and must be chosen again for another session", async t => {
  const { root, posts, button, state } = await mount(t);
  const form = root.querySelector("form");
  const [profile, actor, duration] = form.querySelectorAll("select");
  assert.equal(profile.value, "P");
  assert.equal(root.querySelector(".acct-model").textContent, gpt);
  assert.equal(actor.value, "");
  assert.deepEqual(actor.children.map(n => n.textContent), ["Select your name", "<a>", "Bruce"]);
  assert.equal(duration.value, "60");
  assert.ok(button("Sign and enable API").disabled);
  form.fire("submit");
  assert.equal(posts.length, 0);
  actor.value = "A";
  form.fire("change");
  assert.ok(!button("Sign and enable API").disabled);
  state.session = { id: "S", user_id: "A", user_name: "<a>", profile_id: "P", profile_name: "<profile>",
    started_at: 1000, expires_at: 4600, origin: "8082", model: gpt };
  form.fire("submit");
  await flush();
  assert.deepEqual(posts[0], { path: "action", action: "activate", profile_id: "P",
    actor_id: "A", duration_minutes: 60, revision: 2 });
  assert.ok(button("Disable API").disabled);
  await button("Test connection").fire("click");
  await flush();
  assert.ok(!button("Test connection").disabled);
  assert.deepEqual(posts[1], { path: "test", session_id: "S" });
  const controls = root.querySelector("form");
  controls.querySelector("select").value = "B";
  controls.fire("change");
  state.version = "3";
  state.today = { ...totals, requests: 14 };
  document.dispatchEvent(new CustomEvent("account-status", { detail: state }));
  await flush();
  assert.equal(root.querySelector("form"), controls, "new usage must not interrupt an in-progress signature");
  assert.ok(root.all().some(node => node.textContent === "14"));
  assert.ok(button("Extend session").disabled);
  assert.ok(!button("Disable API").disabled);
  state.session = null;
  button("Disable API").fire("click");
  await flush();
  assert.deepEqual(posts[2], { path: "action", action: "disable", actor_id: "B", session_id: "S" });
  assert.ok(button("Sign and enable API").disabled);
});

test("a saved credential is sent once and the field is cleared, including on navigation", async t => {
  const { root, posts, button, state } = await mount(t, { ...demo(), simulated: false });
  button("API Keys").fire("click");
  await flush();
  button("Add API key").fire("click");
  const form = root.querySelector("form");
  const password = form.querySelector('input[type="password"]');
  assert.equal(password.autocomplete, "new-password");
  form.querySelector("input").value = "Spare key";
  const [actor, model] = form.querySelectorAll("select");
  assert.equal(model.value, opus);
  assert.deepEqual(model.children.map(o => o.value), state.models);
  actor.value = "B";
  model.value = kimi;
  password.value = "gw-fake-test-value";
  form.fire("submit");
  assert.equal(password.value, "");
  await flush();
  assert.deepEqual(posts, [{ path: "action", action: "profile_add", actor_id: "B", name: "Spare key",
    model: kimi, key: "gw-fake-test-value" }]);
  assert.ok(!root.all().some(node => String(node.textContent).includes("gw-fake-test-value")));
  button("Add API key").fire("click");
  const second = root.querySelector('input[type="password"]');
  second.value = "gw-other-test-value";
  button("Usage & Cost").fire("click");
  assert.equal(second.value, "");
  await flush();
  assert.equal(root.querySelector("a").href, "/console/api/console/ws/account/usage.csv?range=30d");
  assert.equal(posts.length, 1);
});

test("changing provider clears the credential and offers only that provider's models", async t => {
  const { root, posts, button, state } = await mount(t, { ...withClaude(), simulated: false });
  button("API Keys").fire("click");
  await flush();
  button("Add API key").fire("click");
  const form = root.querySelector("form");
  const [provider, actor, model] = form.querySelectorAll("select");
  const secret = form.querySelector('input[type="password"]');
  const instructions = form.querySelector(".acct-notice");
  assert.equal(provider.value, "token_station");
  assert.deepEqual(provider.children.map(node => node.textContent), ["Token Station", "Claude Code"]);
  assert.equal(model.value, opus);
  assert.equal(instructions.hidden, true);
  const change = id => { provider.value = id; provider.fire("change"); };
  secret.value = "gw-demo-0001";
  change("claude_code");
  assert.equal(secret.value, "");
  assert.equal(instructions.hidden, false);
  assert.match(instructions.textContent, /claude setup-token/);
  assert.equal(model.value, "claude-code/default");
  assert.deepEqual(model.children.map(node => node.value), claudeModels);
  assert.match(secret.placeholder, /^sk-ant-oat01-/);
  secret.value = "sk-ant-oat01-demo-test";
  change("token_station");
  assert.equal(secret.value, "");
  assert.deepEqual(model.children.map(node => node.value), state.models);
  assert.equal(instructions.hidden, true);
  change("claude_code");
  form.querySelector("input").value = "My subscription";
  actor.value = "B";
  model.value = claudeModels[3];
  secret.value = "sk-ant-oat01-demo-test";
  form.fire("submit");
  assert.equal(secret.value, "");
  await flush();
  assert.deepEqual(posts, [{ path: "action", action: "profile_add", provider: "claude_code", actor_id: "B",
    name: "My subscription", model: claudeModels[3], key: "sk-ant-oat01-demo-test" }]);
  assert.ok(!root.all().some(node => String(node.textContent).includes("sk-ant-oat01-demo-test")));
});

test("both providers support simulated setup without a real token", async t => {
  const { root, posts, button } = await mount(t, withClaude());
  button("API Keys").fire("click");
  await flush();
  for (const id of ["token_station", "claude_code"]) {
    button("Add API key").fire("click");
    const form = root.querySelector("form");
    const [provider, actor] = form.querySelectorAll("select");
    provider.value = id;
    provider.fire("change");
    assert.equal(form.querySelector('input[type="password"]').disabled, true);
    assert.equal(form.querySelector(".acct-notice").hidden, true);
    form.querySelector("input").value = "Trial";
    actor.value = "B";
    form.fire("submit");
    await flush();
    assert.deepEqual(posts.at(-1), { path: "action", action: "profile_add", provider: id, actor_id: "B",
      name: "Trial", model: id === "token_station" ? opus : claudeModels[0], demo: true });
  }
});

test("only the named owner can sign and edit a Claude profile in its browser", async t => {
  const { root, posts, button, state } = await mount(t, withClaude());
  const form = root.querySelector("form");
  const [profile, actor] = form.querySelectorAll("select");
  actor.value = "A";
  profile.value = "C1";
  form.fire("change");
  assert.equal(actor.value, "");
  assert.equal(actor.children[1].disabled, true);
  assert.equal(root.querySelector(".acct-provider").textContent, "Claude Code");
  assert.equal(root.querySelector(".acct-model").textContent, "Sonnet");
  assert.ok(form.all().some(node => node.textContent.includes("this browser")));
  actor.value = "A";
  form.fire("submit");
  assert.deepEqual(posts, []);
  actor.value = "B";
  form.fire("change");
  state.session = { id: "S", user_id: "B", user_name: "Bruce", profile_id: "C1", profile_name: "Claude profile",
    provider: "claude_code", personal_access: true, started_at: 1000, expires_at: 4600, origin: "8082", model: claudeModels[2] };
  form.fire("submit");
  await flush();
  assert.deepEqual(posts[0], { path: "action", action: "activate", actor_id: "B", profile_id: "C1", revision: 1,
    duration_minutes: 60 });
  assert.match(button("Test connection").title, /Claude Code · Sonnet/);
  await button("Test connection").fire("click");
  await flush();
  assert.deepEqual(posts[1], { path: "test", session_id: "S" });
  button("API Keys").fire("click");
  await flush();
  root.all().filter(node => node.textContent === "Edit")[1].fire("click");
  const edit = root.querySelector("form");
  const [provider, owner, model] = edit.querySelectorAll("select");
  assert.equal(provider.disabled, true);
  assert.equal(provider.value, "claude_code");
  assert.deepEqual(owner.children.map(o => o.value), ["", "B"]);
  assert.equal(model.value, claudeModels[2]);
  owner.value = "B";
  model.value = claudeModels[1];
  edit.fire("submit");
  await flush();
  assert.deepEqual(posts[2], { path: "action", action: "profile_edit", profile_id: "C1", revision: 1,
    actor_id: "B", name: "Claude profile", model: claudeModels[1] });
});

test("a different browser can end the session but cannot use, edit, test or extend Claude", async t => {
  const { root, posts, button, state } = await mount(t, withClaude(false));
  const [profile, actor] = root.querySelector("form").querySelectorAll("select");
  assert.equal(profile.value, "P");
  assert.equal(profile.children.at(-1).disabled, true);
  actor.value = "B";
  profile.value = "C1";
  root.querySelector("form").fire("submit");
  assert.deepEqual(posts, []);
  state.profiles.shift();
  state.session = { id: "S", user_id: "B", user_name: "Bruce", profile_id: "C1", profile_name: "Claude profile",
    provider: "claude_code", personal_access: false, started_at: 1000, expires_at: 4600, origin: "8082", model: claudeModels[2] };
  state.version = "2";
  document.dispatchEvent(new CustomEvent("account-status", { detail: state }));
  await flush();
  button("API Keys").fire("click");
  await flush();
  assert.equal(button("Edit").disabled, true);
  assert.ok(!button("Test connection"));
  assert.ok(!button("Disable key").disabled);
  assert.ok(!button("Delete").disabled);
  button("Overview").fire("click");
  await flush();
  assert.ok(!button("Test connection"));
  assert.ok(!button("Extend session"));
  assert.ok(!canExtend(state.session, "B", 120, 1001));
  const controls = root.querySelector("form");
  controls.querySelector("select").value = "A";
  controls.fire("change");
  assert.ok(!button("Disable API").disabled);
  button("Disable API").fire("click");
  await flush();
  assert.deepEqual(posts, [{ path: "action", action: "disable", actor_id: "A", session_id: "S" }]);
});

test("Overview shows the saved model for the key about to be signed", async t => {
  const state = demo();
  state.profiles.push({ ...state.profiles[0], id: "Q", name: "Second", model: kimi });
  const { root, posts } = await mount(t, state);
  const form = root.querySelector("form");
  const model = root.querySelector(".acct-model");
  assert.equal(model.textContent, "");
  for (const [id, value] of [["Q", kimi], ["P", gpt], ["", ""]]) {
    form.querySelector("select").value = id;
    form.fire("change");
    assert.equal(model.textContent, value);
  }
  assert.deepEqual(posts, []);
});

test("editing the active model keeps the saved key and updates the shared session display", async t => {
  const state = demo();
  state.session = { id: "S", user_id: "B", user_name: "Bruce", profile_id: "P", profile_name: "<profile>",
    started_at: 1000, expires_at: null, origin: "8082", model: gpt };
  const { root, posts, button } = await mount(t, state);
  assert.equal(root.querySelector(".acct-model").textContent, gpt);
  button("API Keys").fire("click");
  await flush();
  assert.equal(root.querySelector(".acct-model").textContent, gpt);
  button("Edit").fire("click");
  const form = root.querySelector("form");
  const [actor, model] = form.querySelectorAll("select");
  assert.equal(model.value, gpt);
  assert.equal(form.querySelector('input[type="password"]').required, false);
  actor.value = "B";
  model.value = kimi;
  form.fire("submit");
  await flush();
  assert.deepEqual(posts, [{ path: "action", action: "profile_edit", actor_id: "B", name: "<profile>",
    model: kimi, profile_id: "P", revision: 2 }]);
  button("Overview").fire("click");
  await flush();
  state.session.model = state.profiles[0].model = kimi;
  state.version = "3";
  document.dispatchEvent(new CustomEvent("account-status", { detail: state }));
  await flush();
  assert.equal(root.querySelector(".acct-model").textContent, kimi);
  assert.ok(button("Test connection"));
});

test("shared status updates refresh the signer and discard pending activation", async t => {
  const { root, button, state, posts } = await mount(t);
  const unavailable = root.all().find(node => node.textContent === "Session status unavailable");
  assert.equal(unavailable.hidden, true);
  document.dispatchEvent(new CustomEvent("account-status", { detail: null }));
  assert.equal(unavailable.hidden, false);
  root.querySelector("form").querySelectorAll("select")[1].value = "B";
  state.session = { id: "other", user_id: "A", user_name: "Alex", profile_id: "P",
    profile_name: "Lab", started_at: 1000, expires_at: null, origin: "8080", model: gpt };
  state.version = "2";
  document.dispatchEvent(new CustomEvent("account-status", { detail: state }));
  await flush();
  assert.equal(unavailable.hidden, true);
  assert.ok(!button("Sign and enable API"));
  assert.ok(!button("Extend session"));
  assert.ok(button("Disable API").disabled);
  assert.ok(root.all().some(node => node.textContent === "Alex"));
  assert.equal(posts.length, 0);
});
