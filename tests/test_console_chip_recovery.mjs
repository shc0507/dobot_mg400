import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const chip = createRequire(import.meta.url)("../src/orchestrator/web/static/console/chip-transfer.js");
const code = "SERVO";
const solution = "Retry the original alignment once.";
const step = { time: "2026-12-21T14:00:30Z", handler: "ai", action: "resume", outcome: "pending", solution, tokens: 188, cost: 0.027 };
const state = () => ({
  available: true, holder: "mark", mine: true, demo: false, revision: 2, blocked: false,
  run: { status: "idle" }, account: { active: true, signer: "Mark" }, recovery: { enabled: true, rules_version: "chip-recovery-1", error: "" },
});
const sample = () => ({
  summary: { transfers: 4, incidents: 1, completed: 3, ai: 1, program: 0, operator: 0, resolved: 1, tokens: 188, cost: 0.027,
    image_count: 1, image_bytes: 1000, database_bytes: 4096 },
  groups: [{ code, count: 1, resolved: 1, handler: "ai", status: "ai_managed", notes: "", solution }],
  days: [{ date: "2026-12-21", incidents: 1, transfers: 4, completed: 3, ai: 1, operator: 0, resolved: 1, average_s: 84, tokens: 188 }],
  incidents: [{ id: 5, run_id: "first", time: step.time, code, message: "<b>Alignment failed</b>", direction: "in", phase: "recover",
    signer: "Mark", snapshot: { insert_rot: 0.02 }, has_image: true, handler: "ai", outcome: "resolved", simulated: true,
    steps: [step, { ...step, tokens: 0, cost: 0, solution: "One native resume.", outcome: "resolved", detail: "Placement recorded." }] }],
  offset: 0, limit: 25, total: 1,
});

// The same minimal surface as shell.el. Throw if the log interprets model or operator text as markup.
function el(tag, props = {}, ...items) {
  return {
    tag, props, value: "", hidden: !!props.hidden, disabled: !!props.disabled, children: items.flat().filter(Boolean),
    set innerHTML(_) { throw Error("Unexpected HTML"); },
    set textContent(value) { props.text = value; this.children = []; },
    get textContent() { return (props.text ?? "") + this.children.map(c => c.textContent ?? c).join(""); },
    replaceChildren(...nodes) { props.text = ""; this.children = nodes; },
    append(...nodes) { this.children.push(...nodes); },
    setAttribute(key, value) { props[key] = value; },
    click() { if (!this.disabled) return props.onclick?.({ target: this }); },
    edit(value) { this.value = value; return (props.oninput || props.onchange)?.({ target: this }); },
  };
}
const walk = node => [node, ...(node.children || []).flatMap(walk)];
async function page({ lang = "en", report = sample(), current = state(), history = () => report } = {}) {
  let tick;
  const toolbar = el("div"), panel = el("section"), calls = [];
  const connection = chip.create({ el, lang: () => lang, base: "/lab", request: async (path, data) => {
    calls.push([path, data]);
    if (path.startsWith("chip/history?")) return history(path);
    if (path.startsWith("chip/history/")) return { ok: true };
    if (path === "chip/recovery") current.recovery.enabled = data.enabled;
    return current;
  } }, { setInterval: fn => { tick = fn; return 1; }, clearInterval() {} });
  const nodes = () => [...walk(panel), ...walk(toolbar)];
  const get = role => nodes().find(c => c.props?.["data-role"] === "ct-" + role);
  connection.mount(panel, toolbar);
  await connection.show();
  return { get, nodes, calls, tick, report, panel, current };
}

test("Recovery toggles the next transfer through the Console only under control", async () => {
  const { current, calls, tick, get } = await page();
  assert.deepEqual(calls.map(c => c[0]), ["chip/state"]);
  get("tab-recovery").click();
  assert.equal(get("tab-recovery").props["aria-pressed"], "true");
  assert.equal(get("ai-toggle").props["aria-checked"], "true");
  await get("ai-toggle").click();
  assert.deepEqual(calls.at(-1), ["chip/recovery", { enabled: false }]);
  assert.equal(get("ai-toggle").props["aria-checked"], "false");
  current.mine = false;
  await tick();
  assert.equal(get("ai-toggle").disabled, true);
  current.mine = true;
  current.run = { action: "in", direction: "in", phase: "agent_resume", status: "running", recovery: step };
  await tick();
  assert.equal(get("ai-toggle").disabled, true);
  assert.ok(get("recovery-status").textContent.includes(solution));
  assert.equal(get("resume").hidden, true);
  assert.equal(get("stop").disabled, false);
});

test("Incident summary and details keep the AI decision, recorded result, evidence and filtered exports", async () => {
  const { calls, get, nodes } = await page();
  await get("tab-history").click();
  assert.equal(get("history").hidden, false);
  assert.match(get("history").textContent, /100%/);
  assert.match(get("history").textContent, /75%/);
  assert.match(get("history").textContent, /\$0\.027/);
  assert.match(get("incident-5").textContent, /<b>Alignment failed<\/b>/);
  assert.ok(get("incident-5").children[0].textContent.includes(solution));
  assert.ok(get("incident-5").textContent.includes("Placement recorded."));
  assert.ok(get("incident-5").textContent.includes("insert_rot"));
  assert.equal(nodes().find(el => el.tag === "img").props.src, "/lab/api/console/ws/sample-transfer/chip/history/5/image");
  await get("period").edit("7");
  await get("code-SERVO").click();
  await get("filter-handler").edit("ai");
  await get("filter-status").edit("ai_managed");
  await get("filter-outcome").edit("resolved");
  const query = new URLSearchParams(calls.at(-1)[0].split("?")[1]);
  assert.deepEqual(Object.fromEntries(query), { code, days: "7", handler: "ai", outcome: "resolved", status: "ai_managed", offset: "0", limit: "25" });
  for (const fmt of ["csv", "json"]) {
    const link = nodes().find(el => el.props?.href?.includes("history." + fmt));
    assert.ok(link.props.href.startsWith("/lab/api/console/ws/sample-transfer/chip/history."));
    assert.ok(link.props.href.includes("code=SERVO"));
    assert.ok(!link.props.href.includes("offset="));
  }
  assert.equal(calls.filter(([, data]) => data).length, 0);
});

test("Patch notes survive paging and heartbeat, and image removal requires confirmation", async () => {
  const { calls, tick, get, report } = await page({ current: { ...state(), mine: false } });
  report.total = 26;
  await get("tab-history").click();
  await get("code-SERVO").click();
  await get("patch").edit("patch_candidate");
  await get("notes").edit("Confirm the <image> and original chip.");
  await tick();
  await get("next").click();
  assert.match(calls.at(-1)[0], /offset=25/);
  assert.equal(get("notes").value, "Confirm the <image> and original chip.");
  await get("save-patch").click();
  assert.deepEqual(calls.at(-2), ["chip/history/SERVO", { status: "patch_candidate", notes: "Confirm the <image> and original chip." }]);
  get("remove-images").click();
  get("cancel-images").click();
  assert.equal(calls.filter(([p]) => p.endsWith("clear-images")).length, 0);
  get("remove-images").click();
  await get("confirm-images").click();
  assert.deepEqual(calls.at(-2), ["chip/history/clear-images", {}]);
  assert.equal(get("incident-5").tag, "details");
});

test("An old log response cannot supersede a newer period, interrupt the heartbeat or delay Stop", async () => {
  let resolve;
  const first = new Promise(done => { resolve = done; });
  const { calls, get, tick } = await page({ history: path => path.includes("days=0") ? first : sample() });
  const pending = get("tab-history").click();
  await tick();
  assert.deepEqual(calls.slice(-2).map(([p]) => p), ["chip/heartbeat", "chip/state"]);
  await get("stop").click();
  assert.deepEqual(calls.slice(-2).map(([p]) => p), ["chip/stop", "chip/state"]);
  await get("period").edit("30");
  resolve({ ...sample(), incidents: [], total: 0 });
  await pending;
  assert.ok(get("incident-5"));
  assert.equal(calls.some(([p]) => p === "chip/release"), false);
});

test("Empty log, failed log request and retry leave Stop available in Chinese", async () => {
  let failed = false;
  const { get } = await page({ lang: "zh", history: () => {
    if (failed) throw Error("Offline");
    return { ...sample(), days: [], incidents: [], groups: [], total: 0 };
  } });
  await get("tab-history").click();
  assert.ok(get("history").textContent.includes("这段时间内没有错误记录"));
  failed = true;
  await get("refresh-log").click();
  assert.ok(get("history").textContent.includes("Offline"));
  assert.equal(get("stop").disabled, false);
  failed = false;
  await get("refresh-log").click();
  assert.equal(get("history").textContent.includes("Offline"), false);
});
