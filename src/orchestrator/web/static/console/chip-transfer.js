/* Chip Transfer is a child of Sample Transfer. One run belongs to the server. */
(function (root, factory) {
  const component = factory();
  if (typeof module === "object" && module.exports) module.exports = component;
  else root.LabChipTransfer = component;
})(typeof window === "undefined" ? globalThis : window, function () {
  "use strict";
  const i18n = {
    en: {
      in: "Transfer Chip In", out: "Transfer Chip Out", direction: "Transfer direction",
      take: "Take control", release: "Release", holder: "Control held by {name}", own: "You have control", stop: "Stop transfer",
      demo: "Demo", scenarios: "Try a simulated transfer", example: "Chip 1 goes into the crucible. Chip 2 stops for review and offers one resume. Chip 3 requires a new selection. Transfer out returns a chip to the tray.",
      unavailable: "Chip Transfer is unavailable.", loading: "Reading transfer status…", offline: "Transfer status unavailable. Check the connection.",
      unknownAction: "Command outcome unknown. Check the run before continuing.", dismiss: "Clear message",
      tray: "Tray", trench: "Crucible", cup: "Suction cup", unknown: "Unknown", location: "Last recorded location",
      record: "Refresh record", collapse: "Reduce image", pending: "Pending", locationReview: "Check the arm, chip and cup before starting a new transfer.",
      camera5: "Wrist", camera4: "Crucible", live: "Live camera", cameraMissing: "No camera feed",
      trayFrame: "Tray image", crucibleFrame: "Crucible image", placementFrame: "Placement image", frozen: "Captured", expand: "Enlarge image",
      originalTray: "Original tray", newTray: "Updated tray", signer: "AI signer",
      zoomIn: "Zoom in", zoomOut: "Zoom out", fit: "Fit", lostImage: "Could not load the captured image. Refresh the view.",
      prepare: "Move arm and stage to tray view", capture: "Capture tray", refresh: "Refresh tray", inspect: "Check crucible", recheck: "Check again",
      chip: "Chip {id}", pick: "Select a numbered chip", clear: "Clear selection", detected: "Chips on the tray", noChips: "No eligible chip in this image.",
      choose: "Capture a tray image to select a chip.", selected: "Chip {id} selected", review: "Needs review", ready: "Ready to start",
      startIn: "Start transfer in", startOut: "Start transfer out", resume: "Resume once", reset: "New transfer",
      controlNeeded: "Take control to start.", destination: "Destination", source: "Source", freeSpot: "Free tray position",
      status: "Transfer status", running: "In progress", stopping: "Stop requested", stopped: "Stopped", done: "Run finished",
      result: "Result", gap: "Wall gaps", yaw: "Chip angle", offset: "Center offset X / Y", releaseXY: "Release position X / Y",
      arm: "Arm", robot: "Arm", stage: "Stage", hold: "Cup hold", held: "Hold reported", unheld: "No hold reported",
      confirmed: "Confirmed", unconfirmed: "Unconfirmed", stops: "Stop results", failed: "Failed",
      account: "Account", active: "AI · {signer} · {left}", inactive: "AI off", aiDemo: "Simulated AI", minutes: "{n} min left", unlimited: "Unlimited",
      agent: "Agent advice", operator: "Operator review", simulation: "Simulated advice",
      run: "Run", events: "Activity", reason: "Reason", updated: "Last update", phase: "Step", empty: "No activity yet.",
      check: "Check", pickup: "Pickup", carry: "Carry", place: "Place", verify: "Review",
      prepareStep: "Preparing tray view", inspectStep: "Checking the crucible", trayStep: "Locating tray chips",
      inspectOut: "The arm and stage can move to inspect the crucible before pickup.",
      extractOnStart: "If Insert reads 0.05 rot or more, starting the transfer automatically pulls the crucible out to 0 rot.",
      extracting: "Extracting", extractWait: "Extracting the crucible to 0 rotations. Waiting for the stage.",
      sections: "Chip Transfer", operation: "Operation", recovery: "Recovery", history: "Error Log",
      automatic: "Automatic recovery", program: "Program", ai: "AI", manual: "Operator", on: "On", off: "Off",
      builtIn: "Program recovery", always: "Always on", nextRun: "AI recovery for new transfers", policy: "Recovery rules",
      signedOut: "Enable an Account session before you start a transfer to use AI recovery.",
      permissions: "The agent can review a fault, request a stationary camera check or resume once when the transfer permits it.",
      limits: "If the result is uncertain or the original session ends, the operator reviews the transfer.",
      programRule: "The Console tries known corrections first. These actions use no AI tokens.",
      controlRecovery: "Take control to change AI recovery.", noRecovery: "No recovery recorded for this run.",
      lastRecovery: "Latest recovery", openLog: "Open Error Log", agent_recheck: "Checking the camera image",
      agent_resume: "AI requested a resume", prepare_stage: "Preparing the stage", agent_review: "AI review in progress",
      stage_cooldown: "Stage cooldown",
      recoveryOn: "AI recovery on", recoveryOff: "AI recovery off", logLoading: "Reading error log…",
      extract_insert: "Extract Insert", extractSolution: "Move Insert to 0 rotations.", triage: "Review", solution: "AI solution",
      logIssue: "Error log unavailable", refreshLog: "Refresh", noHistory: "No errors recorded for this period.",
      noResults: "No incidents match the filters.", period: "Period", allTime: "All time", lastDays: "Last {n} days",
      transfers: "Transfers", completed: "Completed", incidents: "Incidents", resolved: "Resolved", aiCases: "AI interventions",
      operatorCases: "Operator cases", tokens: "AI tokens", cost: "Cost (USD)", average: "Mean duration", completion: "Completion rate",
      trends: "Daily trends · UTC", per100: "Errors per 100 transfers", perRun: "Tokens per transfer", date: "Date", rate: "Recovery rate",
      types: "Error types", code: "Error code", count: "Cases", handler: "Last handler", outcome: "Outcome", action: "Action",
      statusFilter: "Patch status", patchNote: "Patch notes", savePatch: "Save changes", patchSaved: "Changes saved.",
      latestSolution: "Latest solution", patchTime: "Patched", patchCount: "Before / after patch", allTypes: "All error types",
      new: "New", investigating: "Investigating", ai_managed: "AI managed", patch_candidate: "Patch candidate", patched: "Patched",
      regression: "Regression", closed: "Closed", unresolved: "Unresolved", reviewCase: "Needs review",
      all: "All", filters: "Incident filters", clearFilters: "Clear filters", prev: "Previous", next: "Next", range: "{from}–{to} of {total}",
      snapshot: "Equipment readings", evidence: "Incident image", historySteps: "Recovery steps", incident: "Incident", version: "Version",
      csv: "Export CSV", json: "Export JSON", storage: "Log storage", database: "Database", images: "Saved images", removeImages: "Delete images",
      confirmImages: "Delete all Chip Transfer log images for all dates? The entries and notes will stay.",
      cancel: "Cancel", deletedImages: "Deleted the log images.", lostEvidence: "Image unavailable. Refresh the log.",
    },
    zh: {
      in: "放入芯片", out: "取出芯片", direction: "搬运方向",
      take: "获取控制权", release: "释放控制权", holder: "控制方为 {name}", own: "当前页面有控制权", stop: "停止搬运",
      demo: "演示", scenarios: "模拟搬运", example: "选芯片 1 可正常放入坩埚。选芯片 2 会中途停止，可继续 1 次。选芯片 3 后需重新选择。取出芯片时，机械臂将芯片放回托盘。",
      unavailable: "芯片搬运不可用。", loading: "正在读取搬运状态…", offline: "无法获取搬运状态。请检查连接。",
      unknownAction: "命令结果未知。请先检查运行状态。", dismiss: "清除消息",
      tray: "托盘", trench: "坩埚", cup: "吸盘", unknown: "未知", location: "上次记录的位置",
      record: "刷新记录", collapse: "缩小图像", pending: "等待结果", locationReview: "再次搬运前，请检查机械臂、芯片和吸盘。",
      camera5: "腕部", camera4: "坩埚", live: "实时画面", cameraMissing: "无实时画面",
      trayFrame: "托盘图像", crucibleFrame: "坩埚图像", placementFrame: "放置结果", frozen: "拍摄时间", expand: "放大图像",
      originalTray: "原托盘图像", newTray: "新托盘图像", signer: "AI 签名人",
      zoomIn: "放大", zoomOut: "缩小", fit: "适应窗口", lostImage: "无法加载图像。请刷新画面。",
      prepare: "将机械臂和位移台移到托盘观察位置", capture: "拍摄托盘", refresh: "刷新托盘图像", inspect: "检查坩埚", recheck: "重新检查",
      chip: "芯片 {id}", pick: "按编号选择芯片", clear: "取消选择", detected: "托盘上的芯片", noChips: "图中没有可取的芯片。",
      choose: "先拍摄托盘，再选择芯片。", selected: "已选芯片 {id}", review: "请检查", ready: "可以开始",
      startIn: "开始放入", startOut: "开始取出", resume: "继续 1 次", reset: "新建搬运",
      controlNeeded: "请先获取控制权。", destination: "目标", source: "起点", freeSpot: "托盘空位",
      status: "搬运状态", running: "搬运中", stopping: "已请求停止", stopped: "已停止", done: "运行结束",
      result: "结果", gap: "两侧间隙", yaw: "芯片角度", offset: "中心偏移 X / Y", releaseXY: "释放位置 X / Y",
      arm: "机械臂", robot: "机械臂", stage: "位移台", hold: "吸附状态", held: "报告已吸附", unheld: "未报告吸附",
      confirmed: "已确认", unconfirmed: "未确认", stops: "停止结果", failed: "失败",
      account: "账户", active: "AI · {signer} · {left}", inactive: "AI 已关闭", aiDemo: "模拟 AI", minutes: "剩余 {n} 分钟", unlimited: "不限时",
      agent: "智能体建议", operator: "请操作员检查", simulation: "模拟建议",
      run: "运行", events: "活动记录", reason: "原因", updated: "上次更新", phase: "步骤", empty: "暂无记录。",
      check: "检查", pickup: "取片", carry: "搬运", place: "放置", verify: "复核",
      prepareStep: "准备托盘视角", inspectStep: "检查坩埚", trayStep: "定位芯片",
      inspectOut: "取片前，机械臂和位移台可能移动，以便检查坩埚。",
      extractOnStart: "开始搬运时，若插入轴读数达到或超过 0.05 转，系统会自动将坩埚移出到 0 转位置。",
      extracting: "正在移出", extractWait: "正在将坩埚移出到 0 转位置，等待位移台到位。",
      sections: "芯片搬运", operation: "操作", recovery: "恢复", history: "错误日志",
      automatic: "自动恢复", program: "程序", ai: "AI", manual: "操作员", on: "开启", off: "关闭",
      builtIn: "程序恢复", always: "始终开启", nextRun: "新任务的 AI 恢复", policy: "恢复规则",
      signedOut: "要使用 AI 恢复，请在开始搬运前进入账户页，签名启用 AI。",
      permissions: "智能体可以检查故障、请求原位复拍，也可以在程序允许时继续搬运 1 次。",
      limits: "如果结果不确定或原签名会话已结束，则由操作员检查搬运情况。",
      programRule: "系统会先尝试已知的纠正方法。这些操作不消耗 AI 令牌。",
      controlRecovery: "请先获取控制权，再修改 AI 恢复设置。", noRecovery: "本次运行暂无恢复记录。",
      lastRecovery: "最近的恢复操作", openLog: "打开错误日志", agent_recheck: "正在检查相机图像",
      agent_resume: "AI 已请求继续搬运", prepare_stage: "正在准备位移台", agent_review: "AI 正在检查故障",
      stage_cooldown: "位移台冷却",
      recoveryOn: "AI 恢复已开启", recoveryOff: "AI 恢复已关闭", logLoading: "正在读取错误日志…",
      extract_insert: "移出坩埚", extractSolution: "将插入轴移到 0 转位置。", triage: "检查故障", solution: "AI 处理方案",
      logIssue: "无法读取错误日志", refreshLog: "刷新", noHistory: "这段时间内没有错误记录。",
      noResults: "没有符合条件的记录。", period: "时间范围", allTime: "全部时间", lastDays: "最近 {n} 天",
      transfers: "搬运次数", completed: "已完成", incidents: "错误记录", resolved: "已解决", aiCases: "AI 介入次数",
      operatorCases: "人工处理次数", tokens: "AI 令牌数", cost: "费用（美元）", average: "平均时长", completion: "完成率",
      trends: "每日趋势 · UTC", per100: "每 100 次搬运的错误数", perRun: "每次搬运的令牌数", date: "日期", rate: "恢复成功率",
      types: "错误类型", code: "错误代码", count: "次数", handler: "最后处理方", outcome: "处理结果", action: "操作",
      statusFilter: "修复状态", patchNote: "修复备注", savePatch: "保存更改", patchSaved: "已保存更改。",
      latestSolution: "最近的处理方法", patchTime: "修复时间", patchCount: "修复前 / 后次数", allTypes: "全部错误类型",
      new: "新增", investigating: "调查中", ai_managed: "AI 处理", patch_candidate: "待修复", patched: "已修复",
      regression: "故障复现", closed: "已关闭", unresolved: "未解决", reviewCase: "需要检查",
      all: "全部", filters: "筛选错误记录", clearFilters: "清除筛选条件", prev: "上一页", next: "下一页", range: "第 {from}–{to} 条，共 {total} 条",
      snapshot: "设备读数", evidence: "错误发生时的图像", historySteps: "恢复步骤", incident: "错误记录", version: "版本",
      csv: "导出 CSV", json: "导出 JSON", storage: "日志存储", database: "数据库", images: "已保存图像", removeImages: "删除图像",
      confirmImages: "要删除芯片搬运错误日志中所有日期的图像吗？系统将保留日志和备注。",
      cancel: "取消", deletedImages: "已删除日志图像。", lostEvidence: "无法读取图像。请刷新日志。",
    },
  };
  const moving = run => ["running", "stopping"].includes(run?.status);
  const transfer = run => ["start", "resume", "in", "out"].includes(run?.action);
  const steps = ["check", "pickup", "carry", "place", "verify"];
  const phaseGroups = [
    ["precheck", "extract_insert", "prepare_stage", "start", "prepare", "enable", "park_to_look", "to_park_stage_out", "inspect", "tray"],
    ["tray_pick", "recover", "pickup", "pick"],
    ["carry_stage_out", "empty_reference_stage_in", "carry"],
    ["place", "drop", "release"],
    ["verify", "stage_in_home", "review", "done"],
  ];
  function stepIndex(run) {
    if (run.status === "done") return 4;
    if (run.phase === "trench_reference") return run.direction === "in" ? 2 : 0;
    return phaseGroups.findIndex(parts => parts.includes(run.phase));
  }
  function remaining(expires, now) {
    if (expires == null) return Infinity;
    const until = typeof expires === "number" ? expires * 1000 : Date.parse(expires);
    return Math.max(0, Math.ceil((until - now) / 60000)) || 0;
  }
  function chipList(frame) {
    if (frame?.kind !== "tray" || !Array.isArray(frame.chips)) return [];
    return frame.chips.filter(p => Number.isSafeInteger(p?.id) &&
      [p.x, p.y].every(value => Number.isFinite(value) && value >= 0 && value <= 1));
  }
  const clock = elapsed => Number.isFinite(elapsed) ? Math.floor(elapsed / 60) + ":" + String(Math.floor(elapsed % 60)).padStart(2, "0") : "";
  const stamp = time => time && Number.isFinite(Date.parse(time)) ? new Date(time).toLocaleTimeString() : "";
  const mm = pair => Array.isArray(pair) && pair.length === 2 && pair.every(Number.isFinite) ? pair.map(n => n.toFixed(2)).join(" / ") + " mm" : "";
  const sections = ["operation", "recovery", "history"];
  const patchStatuses = ["new", "investigating", "ai_managed", "patch_candidate", "patched", "regression", "closed"];
  const outcomes = ["pending", "resolved", "unresolved", "review", "unknown", "failed"];
  const handlers = ["program", "ai", "operator"];
  const count = value => Number.isFinite(value) ? value.toLocaleString() : "—";
  const money = value => Number.isFinite(value) ? value.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 6 }) : "—";
  const dateTime = value => value && Number.isFinite(Date.parse(value)) ? new Date(value).toLocaleString() : "—";
  const percent = (value, total) => total && Number.isFinite(value) ? Math.round(100 * value / total) + "%" : "—";
  function display(t, key) {
    if (key === "operator") return t("manual");
    if (key === "review") return t("reviewCase");
    return typeof key === "string" && key ? t(key) : t("unknown");
  }
  function recoveryText(t, step) {
    const action = step.action === "review" ? t("triage") : step.action && t(step.action).replaceAll("_", " ");
    return [display(t, step.handler), action, display(t, step.outcome)].filter(Boolean).join(" · ");
  }
  const solutionText = (t, step) => step?.solution === i18n.en.extractWait ? t("extractSolution") : step?.solution;
  // The log has a separate request sequence so a slow read can never delay Stop or the heartbeat.
  function errorLog(api, { filters, drafts }, { t, el, button, message }) {
    const h = api.el, endpoint = (api.base || "") + "/api/console/ws/sample-transfer/chip/history";
    const label = (key, value) => el("div", "ct-field", h("span", { text: t(key) }), h("strong", { text: value }));
    const alert = h("div", { class: "ct-notice", role: "alert" });
    const notice = h("div", { class: "ct-saved", role: "status" });
    const header = el("div", "st-heading");
    const body = el("div", "ct-stack");
    const node = h("section", { class: "ct-history ct-stack", "data-role": "ct-history" }, header, alert, notice, body);
    let serial = 0, saving = false, trendsOpen = false, storageOpen = false;
    const controls = (key, list, selected, fn, title = key) => {
      const input = h("select", { "data-role": "ct-" + key, onchange: event => fn(event.target.value) },
        list.map(([value, text]) => h("option", { value, text })));
      input.value = String(selected);
      return el("label", "ct-filter", h("span", { text: t(title) }), input);
    };
    const options = values => values.map(k => [k, display(t, k)]);
    const filter = (key, values, title = key) => controls("filter-" + key,
      [["", t("all")], ...options(values)], filters[key], value => select({ [key]: value }), title);
    const pill = key => h("strong", { class: "ct-pill", "data-state": key, text: display(t, key) });
    const bytes = value => Number.isFinite(value) ? (value / 1048576).toFixed(2) + " MiB" : "—";
    const query = () => new URLSearchParams(Object.entries(filters).filter(([, value]) => value !== "")).toString();
    const pageSize = 25;
    function select(change) {
      Object.assign(filters, { offset: 0 }, change);
      return refresh();
    }
    function pause() {
      serial++;
      message(alert, "");
      message(notice, "");
    }
    async function refresh(success = "") {
      const id = ++serial;
      message(alert, "");
      message(notice, t("logLoading"));
      try {
        const report = await api.request("chip/history?" + query() + "&limit=" + pageSize);
        if (id !== serial) return;
        if (filters.offset > 0 && report.total <= filters.offset) return select({});
        draw(report);
        message(notice, success);
      } catch (error) {
        if (id !== serial) return;
        message(notice, "");
        body.replaceChildren();
        message(alert, t("logIssue") + " · " + error.message);
      }
    }
    async function save(path, data, success, result) {
      if (saving) return;
      saving = true;
      const id = ++serial;
      message(alert, "");
      message(notice, "");
      try {
        await api.request("chip/history/" + path, data);
        result?.();
        if (id === serial) await refresh(success);
      } catch (error) {
        if (id === serial) message(alert, error.message);
      } finally { saving = false; }
    }
    function metrics(summary) {
      const stat = (title, value, info) => el("div", "ct-stat", h("span", { text: t(title) }),
        h("strong", { text: typeof value === "string" ? value : count(value) }), h("span", { text: info }));
      return el("div", "ct-stats",
        stat("transfers", summary.transfers, [t("completed"), count(summary.completed)].join(" · ")),
        stat("incidents", summary.incidents, [t("resolved"), count(summary.resolved)].join(" · ")),
        stat("rate", percent(summary.resolved, summary.incidents), [t("program"), count(summary.program)].join(" · ")),
        stat("aiCases", summary.ai, [t("operatorCases"), count(summary.operator)].join(" · ")),
        stat("tokens", summary.tokens, [t("cost"), money(summary.cost)].join(" · ")));
    }
    function trends(days) {
      const bar = (value, total) => h("td", {}, h("span", { class: "ct-rate", text: percent(value, total),
        style: "--ct-rate:" + (total && Number.isFinite(value) ? Math.max(0, Math.min(100, 100 * value / total)) : 0) + "%" }));
      const ratio = (n, d) => d && Number.isFinite(n) ? (n / d).toFixed(1) : "—";
      const cols = ["date", "transfers", "completion", "average", "incidents", "per100", "rate", "aiCases", "operatorCases", "perRun"];
      const details = h("details", { class: "ct-trends", ontoggle: ev => { trendsOpen = ev.target.open; } },
        h("summary", { text: t("trends") }), el("div", "ct-scroll", h("table", {},
          h("thead", {}, h("tr", {}, cols.map(key => h("th", { text: t(key), scope: "col" })))),
          h("tbody", {}, days.map(day => h("tr", {},
            h("th", { scope: "row", text: day.date }), h("td", { text: count(day.transfers) }),
            bar(day.completed, day.transfers), h("td", { text: clock(day.average_s) || "—" }),
            h("td", { text: count(day.incidents) }), h("td", { text: ratio(day.incidents * 100, day.transfers) }),
            bar(day.resolved, day.incidents), h("td", { text: count(day.ai) }), h("td", { text: count(day.operator) }),
            h("td", { text: ratio(day.tokens, day.transfers) })))))));
      details.open = trendsOpen;
      return details;
    }
    function storage(summary) {
      const clear = button("remove-images", "removeImages", () => {
        confirm.hidden = false; clear.hidden = true; cancel.focus?.();
      });
      const cancel = button("cancel-images", "cancel", () => {
        confirm.hidden = true; clear.hidden = false; clear.focus?.();
      });
      const yes = button("confirm-images", "removeImages", async () => {
        yes.disabled = true;
        try { await save("clear-images", {}, t("deletedImages")); }
        finally { yes.disabled = false; }
      });
      const confirm = h("div", { class: "ct-notice st-row", hidden: true,
        onkeydown: e => { if (e.key === "Escape") cancel.click(); } }, t("confirmImages"), cancel, yes);
      const details = h("details", { class: "ct-storage", ontoggle: ev => { storageOpen = ev.target.open; } },
        h("summary", { text: t("storage") }),
        el("div", "st-row", label("database", bytes(summary.database_bytes)),
          label("images", count(summary.image_count) + " · " + bytes(summary.image_bytes)),
          summary.image_count > 0 && clear, confirm));
      details.open = storageOpen;
      return details;
    }
    function types(groups) {
      const rows = groups.map(group => {
        const active = filters.code === group.code;
        return h("button", { type: "button", class: "ct-group", "aria-pressed": String(active),
          "data-role": "ct-code-" + group.code, onclick: () => select({ code: active ? "" : group.code }) },
          h("strong", { text: group.code }), h("span", { text: count(group.count) }),
          h("span", { text: percent(group.resolved, group.count) }), h("span", { text: display(t, group.handler) }),
          pill(group.status));
      });
      const labels = ["code", "count", "rate", "handler", "statusFilter"];
      return el("section", "ct-stack", h("h2", { text: t("types") }),
        el("div", "ct-scroll", el("div", "ct-group ct-head", labels.map(key => h("span", { text: t(key) }))), ...rows));
    }
    function editor(group) {
      const code = group.code;
      const draft = drafts.get(code) || { status: group.status, notes: group.notes || "" };
      const patch = (key, value) => {
        draft[key] = value;
        drafts.set(code, draft);
        saveButton.disabled = draft.status === group.status && draft.notes === (group.notes || "");
      };
      const status = controls("patch", options(patchStatuses), draft.status, value => patch("status", value), "statusFilter");
      const notes = h("textarea", { rows: 2, maxlength: 1000, "data-role": "ct-notes",
        oninput: e => patch("notes", e.target.value) });
      notes.value = draft.notes;
      const saveButton = button("save-patch", "savePatch", async () => {
        if (saving) return;
        saveButton.disabled = true;
        const sent = { ...draft };
        try {
          await save(encodeURIComponent(code), sent, t("patchSaved"), () => {
            if (sent.notes === draft.notes && sent.status === draft.status) drafts.delete(code);
          });
        } finally { saveButton.disabled = false; }
      }, "st-primary");
      saveButton.disabled = !drafts.has(code);
      return el("section", "ct-block",
        el("div", "st-heading", h("h2", { text: code }), button("all-types", "allTypes", () => select({ code: "" }))),
        group.solution && label("latestSolution", solutionText(t, group)),
        group.patched_at && el("div", "st-row", label("patchTime", dateTime(group.patched_at)),
          label("patchCount", [count(group.before_patch), count(group.after_patch)].join(" / "))),
        el("div", "ct-edit", status, el("label", "ct-filter", t("patchNote"), notes), saveButton));
    }
    function incident(row) {
      const steps = row.steps || [];
      const latest = steps.findLast(s => s.handler === "ai" && s.solution && (s.tokens == null || s.tokens > 0 || s.outcome === "pending")) || steps.at(-1);
      const title = [row.code, "#" + row.id, row.simulated && t("demo")].filter(Boolean).join(" · ");
      const line = [dateTime(row.time), display(t, row.handler), row.signer].filter(Boolean).join(" · ");
      const metadata = [t("run") + " " + row.run_id, t(row.direction || "unknown"), row.phase,
        row.selection != null && t("chip", { id: row.selection }), row.version && t("version") + " " + row.version,
        row.rule_version && t("policy") + " " + row.rule_version].filter(Boolean).join(" · ");
      const details = el("div", "ct-stack", h("strong", { text: row.message }), h("p", { text: metadata }));
      if (steps.length) {
        details.append(h("h3", { text: t("historySteps") }), h("ol", { class: "ct-solutions" },
          steps.map(step => h("li", {},
            h("strong", { text: recoveryText(t, step) }),
            step.solution && h("p", { text: solutionText(t, step) }),
            step.detail && step.detail !== step.solution && h("p", { text: step.detail }),
            h("span", { text: [dateTime(step.time), step.handler === "ai" && t("tokens") + " " + count(step.tokens),
              step.handler === "ai" && money(step.cost)].filter(Boolean).join(" · ") })))));
      }
      if (row.snapshot && Object.keys(row.snapshot).length) {
        details.append(h("details", {}, h("summary", { text: t("snapshot") }),
          h("pre", { text: JSON.stringify(row.snapshot, null, 2) })));
      }
      if (row.has_image) {
        const url = endpoint + "/" + encodeURIComponent(row.id) + "/image";
        details.append(h("a", { href: url, target: "_blank", rel: "noopener" },
          h("img", { loading: "lazy", alt: t("evidence"), src: url, onerror: e => { e.target.alt = t("lostEvidence"); } })));
      }
      return h("details", { class: "ct-incident", "data-role": "ct-incident-" + row.id },
        h("summary", {}, el("span", "ct-item", h("strong", { text: title }), pill(row.outcome),
          h("span", { text: line }), h("span", { text: solutionText(t, latest) || row.message, class: "ct-solution" }))), details);
    }
    function incidents(report) {
      const download = fmt => {
        const params = new URLSearchParams(query());
        params.delete("offset");
        return h("a", { class: "st-button", download: true, href: endpoint + "." + fmt + "?" + params, text: t(fmt) });
      };
      const clear = button("clear-filters", "clearFilters", () => select({ handler: "", status: "", outcome: "", code: "" }));
      clear.disabled = !(filters.code || filters.handler || filters.status || filters.outcome);
      const prev = button("prev", "prev", () => select({ offset: Math.max(0, report.offset - report.limit) }));
      const next = button("next", "next", () => select({ offset: report.offset + report.limit }));
      const end = report.offset + report.incidents.length;
      prev.disabled = report.offset <= 0; next.disabled = end >= report.total;
      const page = t("range", { from: report.offset + 1, to: end, total: report.total });
      return el("section", "ct-stack ct-line",
        el("div", "st-heading", h("h2", { text: t("incidents") + " · " + count(report.total) }),
          el("div", "st-row", download("csv"), download("json"))),
        h("div", { class: "ct-filters", role: "group", "aria-label": t("filters") },
          filter("handler", handlers), filter("outcome", outcomes), filter("status", patchStatuses, "statusFilter"), clear),
        report.incidents.length ? el("div", "ct-entries", ...report.incidents.map(incident)) : h("p", { text: t("noResults") }),
        report.total > report.limit && el("div", "st-heading", prev, h("strong", { text: page }), next));
    }
    function draw(report) {
      const group = report.groups.find(g => g.code === filters.code);
      const blocks = [metrics(report.summary), report.days.length && trends(report.days),
        report.groups.length ? types(report.groups) : h("p", { text: t("noHistory") }),
        group && editor(group), report.groups.length && incidents(report), storage(report.summary)];
      body.replaceChildren(...blocks.filter(Boolean));
    }
    header.replaceChildren(h("h2", { text: t("history") }), el("div", "st-row",
      controls("period", [0, 7, 30, 90].map(n => [n, n ? t("lastDays", { n }) : t("allTime")]),
        filters.days, days => select({ days: Number(days), code: "" }), "period"),
      button("refresh-log", "refreshLog", () => refresh())));
    return { node, refresh, pause };
  }

  function create(api, env) {
    let visible = false, timer = null, state = null, pending = null, stopping = 0, serial = 0, polling = false, beating = false;
    let n = {}, direction = "in", selected = null, view = "camera5", camera = null;
    let stale = true, failure = "", heartbeatFailure = "", frameId = null, loaded = false, imageFailed = false, zoom = 1;
    const h = api.el;
    const imageUrl = url => url.startsWith("/api/") ? (api.base || "") + url : url;
    let section = "operation";
    const logState = { filters: { days: 0, code: "", handler: "", status: "", outcome: "", offset: 0 }, drafts: new Map() };
    const t = (key, values = {}) => {
      if (!Object.hasOwn(i18n.en, key)) return String(key);
      return (i18n[api.lang?.()]?.[key] || i18n.en[key]).replace(/\{(\w+)\}/g, (_, k) => String(values[k] ?? ""));
    };
    const el = (tag, cls, ...children) => h(tag, { class: cls }, ...children);
    const button = (id, label, fn, cls = "") => h("button", { type: "button", "data-role": "ct-" + id, text: t(label), class: "st-button " + cls, onclick: fn });
    const text = (node, value) => { if (node.textContent !== String(value)) node.textContent = String(value); };
    const message = (node, value) => { node.hidden = !value; text(node, value || ""); };
    const pressed = (node, on) => node.setAttribute("aria-pressed", String(on));
    const mode = () => !stale && state?.available && state?.mine && !pending && !stopping && !moving(state?.run);
    const canPick = () => mode() && !state.blocked && direction === "in" && loaded && state.frame?.kind === "tray" && !transfer(state.run);
    const field = (label, id = label) => {
      n[id] = h("strong", { "data-role": "ct-" + id });
      return n[id + "Field"] = el("div", "ct-field", h("span", { text: t(label) }), n[id]);
    };
    const toggle = (id, value) => { n[id + "Field"].hidden = !value; text(n[id], value || ""); };
    function selectSection(id) {
      section = id;
      if (id !== "operation") dropCamera();
      if (id !== "history") n.history.pause();
      render();
      if (id === "history") return n.history.refresh();
    }
    function recoveryPanel() {
      n.aiToggle = button("ai-toggle", "off", () => {
        if (mode() && state.recovery) return action("recovery", { enabled: !state.recovery.enabled });
      }, "ct-option");
      n.aiToggle.setAttribute("role", "switch");
      n.aiToggle.setAttribute("aria-label", t("nextRun"));
      n.aiInfo = el("div", "ct-notice");
      n.rules = h("strong");
      n.latest = el("div", "ct-stack");
      return el("div", "ct-recovery",
        el("section", "ct-block",
          el("div", "st-heading", h("h2", { text: t("automatic") }), n.rules),
          el("div", "st-heading", h("strong", { text: t("builtIn") }), h("strong", { text: t("always") })),
          h("p", { text: t("programRule") }),
          el("div", "st-heading ct-line", h("strong", { text: t("nextRun") }), n.aiToggle), n.aiInfo,
          h("p", { text: t("permissions") }), h("p", { text: t("limits") })),
        el("section", "ct-block", el("div", "st-heading", h("h2", { text: t("lastRecovery") }),
          button("open-log", "openLog", () => selectSection("history"))), n.latest));
    }
    function renderRecovery(run, preferences) {
      const enabled = preferences?.enabled;
      n.aiToggle.disabled = !mode() || typeof enabled !== "boolean";
      n.aiToggle.setAttribute("aria-checked", String(enabled === true));
      text(n.aiToggle, typeof enabled === "boolean" ? t(enabled ? "on" : "off") : "—");
      message(n.rules, preferences?.rules_version && t("policy") + " · " + preferences.rules_version);
      const signed = state?.account?.active && remaining(state.account.expires_at, Date.now()) > 0;
      message(n.aiInfo, !state?.mine ? t("controlRecovery") : enabled && !signed && t("signedOut"));
      message(n.recoveryFlag, typeof enabled === "boolean" && signed && !transfer(run) &&
        t(enabled && !preferences?.error ? "recoveryOn" : "recoveryOff"));
      const step = run.recovery;
      const progress = moving(run) && ["agent_resume", "agent_review", "agent_recheck", "prepare_stage"].includes(run.phase);
      const key = JSON.stringify([step, run.code, run.signer, run.message, progress && run.phase]);
      if (key === n.recoveryKey) return;
      n.recoveryKey = key;
      const summary = step && recoveryText(t, step);
      const solution = solutionText(t, step);
      n.recoveryStatus.hidden = !step || (progress && run.phase === "agent_review");
      text(n.recoveryTitle, progress ? t(run.phase) : summary || "");
      message(n.solution, solution !== run.message && solution);
      n.latest.replaceChildren(...[
        run.code && h("strong", { text: run.code }),
        progress && h("strong", { text: t(run.phase) }),
        step && h("strong", { text: summary }),
        solution && h("p", { text: solution }),
        step?.detail && h("p", { text: step.detail }),
        run.signer && h("span", { text: t("signer") + " · " + run.signer }),
        step?.handler === "ai" && h("span", { text: t("tokens") + " · " + count(step.tokens) }),
        !step && !progress && h("p", { text: t("noRecovery") }),
      ].filter(Boolean));
    }
    function mount(panel, toolbar) {
      dropCamera();
      n.history?.pause();
      n = {};
      frameId = null;
      n.demo = el("strong", "st-badge", t("demo"));
      n.holder = el("span", "ct-holder");
      n.control = button("control", "take", () => action(state?.mine ? "release" : "take"));
      n.stop = button("stop", "stop", () => stop(), "st-stop");
      toolbar.replaceChildren(n.demo, n.holder, n.control, n.stop);
      n.in = button("in", "in", () => choose("in"), "st-tab");
      n.out = button("out", "out", () => choose("out"), "st-tab");
      n.account = h("a", { href: "#account", class: "ct-account", "data-role": "ct-account" });
      n.tabs = sections.map(id => button("tab-" + id, id, () => selectSection(id), "ct-tab"));
      const top = el("div", "st-heading",
        h("div", { class: "ct-tabs", role: "group", "aria-label": t("sections") }, ...n.tabs), n.account);
      n.recoveryFlag = h("strong");
      n.direction = el("div", "st-heading",
        h("div", { class: "st-tabs", role: "group", "aria-label": t("direction") }, n.in, n.out), n.recoveryFlag);
      n.recoveryPanel = recoveryPanel();
      n.history = errorLog(api, logState, { t, el, button, message });
      n.warning = h("div", { class: "ct-notice", role: "alert" });
      n.issue = h("span");
      n.issueBox = h("div", { class: "st-error", role: "alert" }, n.issue, button("dismiss", "dismiss", () => { failure = ""; render(); }));
      n.stops = h("div", { class: "ct-notice", role: "status", "data-role": "ct-stops" });
      n.capture = button("tray", "capture", () => action("tray"));
      n.prepare = button("prepare", "prepare", () => action("prepare", { revision: state.revision }));
      n.inspect = button("inspect", "inspect", () => action("inspect"));
      n.frameHead = el("strong", "ct-frame-heading");
      n.open = button("expand", "expand", () => {
        n.expanded = !n.expanded;
        render(); setZoom(zoom);
      });
      n.minus = button("zoom-out", "−", () => setZoom(zoom - 0.5));
      n.plus = button("zoom-in", "+", () => setZoom(zoom + 0.5));
      n.minus.setAttribute("aria-label", t("zoomOut")); n.plus.setAttribute("aria-label", t("zoomIn"));
      n.fit = button("fit", "fit", () => setZoom(1));
      n.zoom = el("div", "st-row ct-zoom", n.open, n.minus, n.fit, n.plus);
      n.viewport = el("div", "ct-viewport");
      n.markers = h("div", { class: "ct-picks", role: "group", "aria-label": t("detected") });
      n.frozen = el("section", "ct-frozen", el("div", "st-heading", n.frameHead, n.zoom), n.viewport, n.markers);
      n.camera5 = button("camera5", "camera5", () => switchCamera("camera5"), "st-tab");
      n.camera4 = button("camera4", "camera4", () => switchCamera("camera4"), "st-tab");
      n.video = el("div", "ct-video");
      n.live = el("section", "ct-live", el("div", "st-heading", h("strong", { text: t("live") }),
        h("div", { class: "st-tabs", role: "group", "aria-label": t("live") }, n.camera5, n.camera4)), n.video);
      n.tools = el("div", "st-row ct-tools", n.capture, n.prepare, n.inspect);
      n.media = el("div", "ct-media", n.frozen, n.live);
      n.heading = h("h2", { "data-role": "ct-heading" });
      n.timer = el("strong", "ct-timer");
      n.route = el("div", "ct-route", field("source", "from"), h("span", { text: "→", "aria-hidden": "true" }), field("destination", "to"));
      n.crop = el("div", "ct-crop");
      n.size = h("strong");
      n.selected = h("strong");
      n.clear = button("clear", "clear", () => pick(null));
      n.pick = el("div", "ct-choice", n.crop, el("div", "ct-size", n.selected, n.size), n.clear);
      n.previous = h("div", { class: "ct-previous", "data-role": "ct-previous" });
      n.steps = h("ol", { class: "ct-steps", "aria-label": t("status") }, steps.map(key => h("li", { text: t(key) })));
      n.message = h("div", { role: "status", "data-role": "ct-message", class: "ct-message" });
      n.readings = el("div", "ct-readings", field("location"), field("hold"), field("arm"), field("stage"));
      n.outcome = el("div", "ct-result", field("gap"), field("yaw"), field("offset"), field("releaseXY"));
      n.adviceTitle = h("strong"); n.adviceBody = h("p");
      n.advice = el("div", "ct-advice", n.adviceTitle, n.adviceBody);
      n.recoveryTitle = h("strong"); n.solution = h("p");
      n.recoveryStatus = h("div", { class: "ct-advice", role: "status", "data-role": "ct-recovery-status" }, n.recoveryTitle, n.solution);
      n.otherStatus = h("div", { class: "ct-message", role: "status" });
      n.extract = h("div", { class: "ct-notice", "data-role": "ct-extract", id: "ct-extract", text: t("extractOnStart") });
      n.start = button("start", "startIn", start, "st-primary");
      n.start.setAttribute("aria-describedby", "ct-extract");
      n.resume = button("resume", "resume", () => action("resume", { revision: state.revision }), "st-primary");
      n.reset = button("reset", "reset", () => action("reset"));
      n.record = button("record", "record", () => action("record"));
      n.next = el("div", "ct-next", n.start, n.resume, n.record, n.reset);
      n.info = el("section", "ct-info", el("div", "st-heading", n.heading, n.timer), n.route,
        n.pick, n.steps, n.message, n.previous, n.recoveryStatus, n.advice, n.outcome, n.extract, n.next, n.readings);
      n.log = h("ol", { class: "ct-log" });
      n.activity = h("details", { "data-role": "ct-activity", class: "ct-activity" }, h("summary", { text: t("events") }), n.log);
      n.example = h("details", { class: "ct-activity" }, h("summary", { text: t("scenarios") }), h("p", { text: t("example") }));
      n.grid = el("div", "ct-grid", n.tools, n.media, n.info);
      panel.replaceChildren(el("section", "st-card ct-card", top, n.warning, n.issueBox, n.stops, n.otherStatus,
        n.direction, n.grid, n.recoveryPanel, n.history.node, n.activity, n.example));
      render();
      if (visible && section === "history") n.history.refresh();
    }

    function choose(value) {
      if (direction === value || moving(state?.run) || pending) return;
      direction = value; selected = null; failure = "";
      switchCamera(value === "in" ? "camera5" : "camera4");
      render();
    }
    function switchCamera(value) {
      if (view !== value) { dropCamera(); view = value; }
      if (visible && section === "operation" && !camera) {
        camera = env.LabCameras?.tile?.(view, { api, large: true }) ||
          h("p", { class: "ct-camera-missing", text: t("cameraMissing") });
        n.video.replaceChildren(camera);
      }
      for (const id of ["camera5", "camera4"]) pressed(n[id], view === id);
    }
    function dropCamera() {
      camera?.labCameras?.stop?.(); camera = null;
      n.video?.replaceChildren();
    }
    function pick(value) {
      if (!canPick()) return;
      selected = value; render();
    }
    function setZoom(next) {
      zoom = Math.min(5, Math.max(1, next));
      if (!n.photo) return;
      n.photo.setAttribute("style", "--ct-zoom:" + zoom + ";--ct-ratio:" + (n.ratio || 16 / 9));
      text(n.fit, zoom === 1 ? t("fit") : Math.round(zoom * 100) + "%");
      n.minus.disabled = zoom <= 1; n.plus.disabled = zoom >= 5;
      const chip = chipList(state.frame).find(p => p.id === selected);
      const box = n.viewport;
      box.scrollLeft = Math.max(0, n.photo.clientWidth * (chip?.x ?? .5) - box.clientWidth / 2);
      box.scrollTop = Math.max(0, n.photo.clientHeight * (chip?.y ?? .5) - box.clientHeight / 2);
    }
    function buildImage(frame) {
      frameId = frame.id; imageFailed = loaded = false;
      n.buttons = []; n.ratio = null; n.cropId = null;
      const url = imageUrl(frame.url);
      const img = h("img", { alt: t(frame.kind + "Frame"), draggable: "false", src: url,
        onload: () => {
          if (n.image !== img) return;
          n.ratio = img.naturalWidth / img.naturalHeight; loaded = true; imageFailed = false;
          setZoom(zoom); render();
        },
        onerror: () => { if (n.image === img) { imageFailed = true; loaded = false; render(); } },
      });
      n.image = img;
      const points = [], buttons = [];
      for (const p of chipList(frame)) {
        const label = t("chip", p);
        const marker = button("chip-" + p.id, String(p.id), () => pick(p.id), "ct-mark");
        marker.setAttribute("aria-label", label);
        marker.setAttribute("style", "left:" + p.x * 100 + "%;top:" + p.y * 100 + "%");
        const option = button("pick-" + p.id, label, () => pick(p.id), "ct-option");
        n.buttons.push({ p, marker, option });
        points.push(marker); buttons.push(option);
      }
      n.markers.replaceChildren(...buttons);
      n.photo = el("div", "ct-photo", img, ...points);
      n.viewport.replaceChildren(n.photo);
      setZoom(1);
    }
    function renderImage(frame, run) {
      const showFrame = frame && frame.url && (direction === "in" || frame.kind !== "tray");
      const previous = run.code === "CHIP_CHANGED" && state?.previous_frame;
      n.previous.hidden = !previous?.url;
      if (previous?.id !== n.previousId) {
        n.previousId = previous?.id;
        n.previous.replaceChildren();
        if (previous?.url) {
          const label = [t("originalTray"), t("selected", { id: run.selection }), stamp(previous.time)].filter(Boolean).join(" · ");
          n.previous.append(h("strong", { text: label }), h("img", { alt: label, src: imageUrl(previous.url) }));
        }
      }
      n.frozen.hidden = !showFrame;
      n.media.setAttribute("data-live-first", String(!showFrame || moving(run)));
      if (!showFrame || moving(run)) n.expanded = false;
      n.grid.setAttribute("data-expand", String(!!n.expanded));
      text(n.open, t(n.expanded ? "collapse" : "expand"));
      pressed(n.open, !!n.expanded);
      n.pick.hidden = true;
      if (!showFrame) return;
      if (frameId !== frame.id) buildImage(frame);
      const when = stamp(frame.time);
      const title = previous && frame.kind === "tray" ? "newTray" : frame.kind + "Frame";
      text(n.frameHead, [t(title), when && t("frozen") + " " + when].filter(Boolean).join(" · "));
      n.zoom.hidden = !loaded; n.markers.hidden = !canPick() || !n.buttons.length;
      const chosen = transfer(run) ? run.selection : selected;
      for (const { p, marker, option } of n.buttons) {
        const on = chosen === p.id;
        marker.hidden = !loaded || (!canPick() && !on);
        pressed(marker, on); pressed(option, on);
        if (!on || !loaded) continue;
        n.pick.hidden = false;
        text(n.selected, t("selected", p));
        n.clear.hidden = !canPick();
        text(n.size, mm([p.width_mm, p.height_mm]).replace(" / ", " × "));
        if (n.cropId !== p.id) {
          n.cropId = p.id;
          const style = "transform:translate(" + (-100 * p.x) + "%," + (-100 * p.y) + "%)";
          n.crop.replaceChildren(h("img", { alt: t("chip", p), src: n.image.getAttribute("src"), style }));
        }
      }
    }
    function renderAccount(account) {
      const left = remaining(account?.expires_at, Date.now());
      const active = account?.active && left > 0;
      const summary = active ? t("active", { signer: account.signer, left: left === Infinity ? t("unlimited") : t("minutes", { n: left }) }) : t("inactive");
      text(n.account, summary + " · " + t("account"));
    }
    function renderActivity(run) {
      const key = JSON.stringify([run.id, run.signer, run.phase, run.code, run.events]);
      if (n.logKey === key) return;
      n.logKey = key;
      const entries = [[t("run"), run.id], [t("signer"), run.signer], [t("phase"), run.phase], [t("reason"), run.code],
        ...(run.events || []).map(e => [stamp(e.time), e.message])];
      const rows = entries.filter(([, value]) => value).map(([k, v]) => h("li", {}, h("strong", { text: k }), h("span", { text: v })));
      n.log.replaceChildren(...(rows.length ? rows : [h("li", { text: t("empty") })]));
    }
    function render() {
      const { run = {}, available, holder, mine, blocked, demo, account, frame, reason, stop_results } = state || {};
      const active = moving(run), tracking = transfer(run), terminal = tracking && !active && run.status !== "idle";
      const possiblyHeld = run.held === true || run.chip_at === "cup";
      const busy = !!pending || !!stopping || active;
      const isIn = direction === "in", atTray = frame?.kind === "tray", picking = isIn && atTray && !tracking;
      n.control.disabled = busy || stale || (!mine && (!available || !!holder));
      text(n.control, t(mine ? "release" : "take"));
      message(n.holder, !stale && (mine ? t("own") : holder && t("holder", { name: holder })));
      n.demo.hidden = !demo;
      n.example.hidden = !demo || section !== "operation";
      n.tabs.forEach((tab, index) => pressed(tab, section === sections[index]));
      n.direction.hidden = n.grid.hidden = section !== "operation";
      n.history.node.hidden = section !== "history";
      n.activity.hidden = section === "history";
      n.recoveryPanel.hidden = section !== "recovery";
      renderRecovery(run, state?.recovery);
      renderAccount(account);
      const warnings = [stale && (state || failure ? t("offline") : t("loading")), heartbeatFailure,
        state?.recovery?.error,
        reason || (state && !available && t("unavailable")), imageFailed && !n.frozen.hidden && t("lostImage")];
      message(n.warning, warnings.filter(Boolean).join(" · "));
      n.issueBox.hidden = !failure; text(n.issue, failure);
      const stops = Object.entries(stop_results || {}).map(([id, info]) => t(id) + " · " + t(info?.outcome || info || "unknown"));
      message(n.stops, stops.length ? t("stops") + "   /   " + stops.join("   /   ") : "");
      n.in.disabled = n.out.disabled = busy || terminal;
      pressed(n.in, isIn); pressed(n.out, !isIn);
      n.prepare.hidden = n.capture.hidden = !isIn || active || terminal;
      n.prepare.disabled = n.capture.disabled = !mode() || blocked;
      text(n.capture, t(atTray ? "refresh" : "capture"));
      n.inspect.hidden = active || (!blocked && (isIn || (terminal && run.status === "done")));
      n.inspect.disabled = !mode();
      text(n.inspect, t(!isIn && frame && !atTray ? "recheck" : "inspect"));
      n.tools.hidden = n.prepare.hidden && n.inspect.hidden;
      if (visible) switchCamera(view);
      renderImage(frame, run);
      const heading = stopping ? "stopping" : run.review_required && run.status === "done" ? "review" : active || terminal ? run.status :
        run.status === "stopped" || blocked ? "review" : !mine || stale || !available ? direction :
        isIn && selected === null ? "pick" : "ready";
      text(n.heading, t(heading)); n.info.setAttribute("data-status", heading === "review" ? "review" : run.status || "idle");
      message(n.timer, (active || terminal) && clock(run.elapsed_s));
      n.route.hidden = tracking || active;
      text(n.from, t(isIn ? "tray" : "trench")); text(n.to, t(isIn ? "trench" : "freeSpot"));
      n.steps.hidden = !tracking;
      const at = stepIndex(run);
      Array.from(n.steps.children).forEach((item, i) => {
        item.setAttribute("aria-current", at === i ? "step" : "false");
        item.setAttribute("data-complete", String(i < at || run.status === "done"));
      });
      let detail = run.phase === "extract_insert" && run.status === "running" && run.message === i18n.en.extractWait
        ? t("extractWait") : run.message;
      if (!active && !terminal && !blocked && run.status !== "stopped") {
        if (!mine) detail = t("controlNeeded");
        else if (isIn && !picking) detail = t("choose");
        else if (picking) detail = !n.buttons?.length ? t("noChips") : "";
        else if (!detail || atTray) detail = t("inspectOut");
      }
      message(n.message, !stale && available && detail);
      message(n.otherStatus, !stale && section !== "operation" && (active || terminal || blocked) &&
        [t(heading), detail].filter(Boolean).join(" · "));
      n.advice.hidden = !run.advice || (!!run.recovery && run.advice.message === run.recovery.solution);
      if (run.advice) {
        text(n.adviceTitle, t(run.advice.source)); text(n.adviceBody, run.advice.message);
      }
      n.extract.hidden = n.start.hidden = active || terminal || blocked;
      n.start.disabled = !mode() || blocked || (isIn && (!canPick() || selected === null));
      text(n.start, t(isIn ? "startIn" : "startOut"));
      n.resume.hidden = !run.resume_allowed || active || run.status !== "stopped";
      n.resume.disabled = !mode();
      n.record.hidden = active || !possiblyHeld; n.record.disabled = !mode();
      n.reset.hidden = possiblyHeld || (!terminal && run.status !== "unknown"); n.reset.disabled = !mode();
      n.next.hidden = n.start.hidden && n.resume.hidden && n.reset.hidden && n.record.hidden;
      text(n.arm, state?.arm || t("unknown"));
      text(n.stage, state?.stage === "Extracting" ? t("extracting") : state?.stage || t("unknown"));
      const recorded = run.recorded_at && new Date(run.recorded_at);
      const time = recorded && Number.isFinite(+recorded) ? recorded.toLocaleString() : "";
      text(n.location, [t(run.chip_at || "unknown"), time].filter(Boolean).join(" · "));
      text(n.hold, t(run.held === true ? "held" : run.held === false ? "unheld" : "unknown"));
      n.hold.setAttribute("data-held", String(run.held === true));
      const { placed, tray_place } = run.result || {}, gap = placed?.gap_to_rims_mm;
      const rows = {
        gap: mm([gap?.["-Y"], gap?.["+Y"]]), offset: mm(placed?.offset_from_trench_centre), releaseXY: mm(tray_place),
        yaw: Number.isFinite(placed?.yaw_to_arm_x_deg) ? placed.yaw_to_arm_x_deg.toFixed(2) + "°" : "",
      };
      n.outcome.hidden = !Object.values(rows).some(Boolean);
      for (const [id, value] of Object.entries(rows)) toggle(id, value);
      renderActivity(run);
    }

    function apply(value) {
      if (value.frame?.id !== state?.frame?.id || !value.mine || transfer(value.run)) selected = null;
      if (value.run?.direction && transfer(value.run) && direction !== value.run.direction) {
        direction = value.run.direction;
        switchCamera(direction === "in" ? "camera5" : "camera4");
      }
      state = value; stale = false;
      if (!value.mine) heartbeatFailure = "";
      render();
    }
    async function refresh() {
      if (!visible || polling || pending || stopping) return;
      const version = serial;
      polling = true;
      try {
        const value = await api.request("chip/state", undefined, { timeout: 3500 });
        if (visible && version === serial) apply(value);
      } catch (error) {
        if (visible && version === serial) { stale = true; failure = error.message; render(); }
      } finally { polling = false; }
    }
    const heartbeat = body => api.request("chip/heartbeat", body, { socket: true, keepalive: true, timeout: 1800 });
    async function beat() {
      if (!visible || !state?.mine || beating) return;
      beating = true;
      try { await heartbeat({}); heartbeatFailure = ""; }
      catch (error) { if (visible) { heartbeatFailure = error.message; render(); } }
      finally { beating = false; }
    }
    function start() {
      if (!mode() || state.blocked || transfer(state.run)) return;
      const inbound = direction === "in";
      if (inbound && (!canPick() || selected === null)) return;
      return action("start", { direction, revision: state.revision, selection: inbound ? selected : null, frame: inbound ? state.frame.id : null });
    }
    async function action(name, body = {}) {
      if (!visible || pending || stopping || moving(state?.run) || stale) return;
      const version = ++serial;
      const intent = { name, moving: ["prepare", "start", "resume"].includes(name) };
      pending = intent; failure = ""; render();
      try {
        const value = await api.request("chip/" + name, body, { timeout: 20000 });
        if (visible && version === serial) {
          if (name === "reset" || name === "tray") selected = null;
          if (name === "tray" || name === "inspect") frameId = null;
          apply(value);
          // Bind control to this page's socket before the next browser timer tick.
          if (name === "take") beat();
        } else if (intent.moving && value.mine && moving(value.run)) {
          // The request reached the server after Stop or leave. Do not lose the stop.
          await stop(true);
        } else if (name === "take" && value.mine && !visible) {
          await api.request("chip/release", {}, { keepalive: true });
        }
      } catch (error) {
        if (visible && version === serial) {
          const unknown = intent.moving && (!error.status || error.status >= 500);
          stale = unknown; failure = unknown ? t("unknownAction") : error.message;
        }
      } finally { pending = null; render(); }
    }
    async function stop(keepalive = false) {
      const version = ++serial;
      stopping++; render();
      try {
        // Acknowledgement does not establish that either device has stopped.
        await api.request("chip/stop", {}, { keepalive, timeout: 15000 });
        if (version === serial) stale = true;
      } catch (error) {
        if (version === serial) { stale = true; failure = t("stops") + " · " + t("unknown") + ". " + error.message; }
      } finally {
        stopping--; render();
        if (visible && version === serial) await refresh();
      }
    }
    async function hide() {
      if (!visible) return;
      visible = false; serial++; selected = null; stale = true; n.history.pause();
      env.clearInterval(timer); timer = null; dropCamera();
      // A held chip can prevent release. End socket renewals independently of Stop.
      if (state?.mine) heartbeat({ detach: true }).catch(() => {});
      if (pending?.moving || (state?.mine && moving(state?.run))) return stop(true);
      if (state?.mine && !state.blocked && pending?.name !== "release") {
        try { await api.request("chip/release", {}, { keepalive: true }); }
        catch (error) { failure = error.message; }
      }
    }
    function show() {
      if (visible) return refresh();
      visible = true; render();
      if (section === "history") n.history.refresh();
      timer = env.setInterval(() => {
        beat();
        if (!env.document?.hidden) return refresh();
      }, 1000);
      return refresh();
    }
    return { mount, show, hide };
  }
  return { create, logic: { remaining, stepIndex, chipList, clock } };
});
