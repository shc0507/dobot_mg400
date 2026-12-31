/* Shared agent API access. Credentials stay in the password input until submission. */
(function () {
  "use strict";

  const labels = {
    account: ["Account", "账户"],
    overview: ["Overview", "概览"],
    keys: ["API Keys", "API 密钥"],
    users: ["Users", "用户"],
    usage: ["Usage & Cost", "用量和费用"],
    activity: ["Activity Log", "活动日志"],
    preview: ["Simulated · no API calls", "模拟模式 · 不调用 API"],
    live: ["Live", "在线"],
    unavailable: ["Session status unavailable", "无法获取会话状态"],
    loading: ["Loading…", "加载中…"],
    retry: ["Retry", "重试"],
    clear: ["Clear message", "清除消息"],
    session: ["Agent session", "智能体会话"],
    enabled: ["Enabled", "已启用"],
    disabled: ["Disabled", "已停用"],
    profile: ["Key profile", "密钥配置"],
    chooseProfile: ["Select a key profile", "选择密钥配置"],
    actor: ["Your signature", "签名"],
    chooseName: ["Select your name", "选择你的姓名"],
    duration: ["Session length", "会话时长"],
    minutes: ["{n} minutes", "{n} 分钟"],
    hours: ["{n} hours", "{n} 小时"],
    custom: ["Custom duration", "自定义时长"],
    customMinutes: ["Minutes", "分钟"],
    unlimited: ["Unlimited · until disabled", "不限时 · 直到手动停用"],
    activate: ["Sign and enable API", "签名并启用 API"],
    agreement: ["Everyone can use the API. All requests count toward the signer’s usage.", "所有人都可以使用 API，全部请求都计入签名人的用量。"],
    personal: ["Only {name} can use this subscription in this browser.", "只有 {name} 可以在此浏览器中使用此订阅。"],
    elsewhere: ["Only the owner can use this profile in the browser that saved it.", "只有订阅者可以在保存配置的浏览器中使用此配置。"],
    otherBrowser: ["Other browser", "其他浏览器"],
    disable: ["Disable API", "停用 API"],
    extend: ["Extend session", "延长会话"],
    renew: ["New duration from now", "从现在起的时长"],
    renewAs: ["Only {name} can extend this session.", "只有 {name} 可以延长本次会话。"],
    longer: ["Select a duration longer than the time remaining.", "请选择比剩余时间更长的时长。"],
    signed: ["Signed by", "签名人"],
    started: ["Started", "开始时间"],
    expires: ["Expires", "到期时间"],
    remaining: ["Time left", "剩余时间"],
    expired: ["Expired", "已到期"],
    expiring: ["Less than 5 minutes left. Extend the session to keep the API enabled.", "剩余时间不足 5 分钟。如需继续使用 API，请延长会话。"],
    origin: ["Console", "控制台"],
    recent: ["Recent activity", "近期活动"],
    allActivity: ["View activity log", "查看活动日志"],
    allUsage: ["View usage", "查看用量"],
    totals: ["Usage summary", "用量概览"],
    today: ["Today", "今天"],
    "7d": ["Last 7 days", "近 7 天"],
    "30d": ["Last 30 days", "近 30 天"],
    month: ["This month", "本月"],
    all: ["All time", "全部时间"],
    current: ["This session", "本次会话"],
    requests: ["Requests", "请求次数"],
    input: ["Input tokens", "输入 Token"],
    output: ["Output tokens", "输出 Token"],
    tokens: ["Total tokens", "Token 总数"],
    cost: ["Cost (USD)", "费用（美元）"],
    cacheRead: ["Cache read tokens", "缓存读取 Token"],
    cacheWrite: ["Cache write tokens", "缓存写入 Token"],
    partial: ["Some token counts or costs are unavailable.", "部分 Token 数或费用暂无数据。"],
    addUser: ["Add user", "添加用户"],
    name: ["Display name", "姓名"],
    editUser: ["Rename user", "重命名用户"],
    addIntro: ["Add your name to sign for agent access.", "添加姓名后即可签名启用智能体。"],
    lastSigned: ["Last signed", "上次签名"],
    archive: ["Archive", "归档"],
    archived: ["Archived", "已归档"],
    restore: ["Restore", "恢复"],
    noUsers: ["No users yet.", "还没有用户。"],
    actions: ["Actions", "操作"],
    rename: ["Rename", "重命名"],
    cancel: ["Cancel", "取消"],
    save: ["Save changes", "保存更改"],
    addKey: ["Add API key", "添加 API 密钥"],
    manageKeys: ["Manage keys", "管理密钥"],
    keyIntro: ["Add a key profile to enable the API.", "添加密钥配置后即可启用 API。"],
    keyIntroDemo: ["Use a sample key to try a session.", "使用示例密钥试用会话。"],
    keyDisabled: ["Enable a key profile to start a session.", "请先启用密钥配置。"],
    editKey: ["Edit key profile", "编辑密钥配置"],
    edit: ["Edit", "编辑"],
    keyName: ["Profile name", "配置名称"],
    provider: ["Provider", "服务商"],
    setupToken: ["Claude setup token", "Claude 订阅令牌"],
    replaceToken: ["Replace setup token (optional)", "更换订阅令牌（可选）"],
    setupInstructions: ["Run claude setup-token in your terminal. Paste the token here. Only the signer can use this subscription in this browser.", "在终端运行 claude setup-token。将令牌粘贴到此处。只有签名人可以在此浏览器中使用此订阅。"],
    claudeDefault: ["Claude Code default", "Claude Code 默认模型"],
    credential: ["Token Station key (gw-…)", "Token Station 密钥（gw-…）"],
    replaceKey: ["Replace key (gw-…, optional)", "更换密钥（gw-…，可选）"],
    activeEdit: ["The next request uses the new model. Replacing the credential ends the session.", "下一次请求使用新模型。更换凭证会结束会话。"],
    activeChange: ["This action ends the session.", "此操作会结束会话。"],
    sample: ["Use a sample key", "使用示例密钥"],
    useKey: ["Use this key", "使用此密钥"],
    test: ["Test connection", "测试连接"],
    testing: ["Testing…", "测试中…"],
    testIntro: ["Start a session with this profile to test the connection.", "使用此配置启动会话后即可测试连接。"],
    testResult: ["Last test", "上次测试"],
    untested: ["Untested", "未测试"],
    added: ["Added by", "添加人"],
    created: ["Created", "创建时间"],
    active: ["In use", "使用中"],
    available: ["Available", "可用"],
    turnOn: ["Enable key", "启用密钥"],
    turnOff: ["Disable key", "停用密钥"],
    remove: ["Delete", "删除"],
    removeKey: ["Delete key", "删除密钥"],
    removeWarning: ["This permanently removes the saved key.", "此操作将永久删除已保存的密钥。"],
    saved: ["Changes saved.", "已保存更改。"],
    apiOn: ["API enabled.", "已启用 API。"],
    apiOff: ["API disabled.", "已停用 API。"],
    extended: ["Session extended.", "会话已延长。"],
    export: ["Export CSV", "导出 CSV"],
    range: ["Date range", "日期范围"],
    by: ["Group by", "分组方式"],
    by_user: ["User", "用户"],
    by_profile: ["Key profile", "密钥配置"],
    by_operation: ["Operation", "操作"],
    by_origin: ["Console", "控制台"],
    by_session: ["Session", "会话"],
    by_model: ["Model", "模型"],
    days: ["Day", "日期"],
    daily: ["Requests by day", "每日请求次数"],
    breakdown: ["Usage breakdown", "用量明细"],
    requestLog: ["Request details", "请求明细"],
    status: ["Status", "状态"],
    time: ["Time", "时间"],
    noRequests: ["No requests in this period.", "此期间没有请求。"],
    noEvents: ["No activity in this period.", "此期间没有活动。"],
    detail: ["Details", "详情"],
    event: ["Event", "事件"],
    latency: ["Duration (ms)", "耗时（毫秒）"],
    simulated: ["Simulated", "模拟"],
    ok: ["Success", "成功"],
    running: ["In progress", "进行中"],
    interrupted: ["Interrupted · outcome unknown", "连接中断，结果未知"],
    connection_test: ["Connection test", "连接测试"],
    claude_unavailable: ["Claude Code is unavailable on the Console host.", "控制台主机上的 Claude Code 不可用。"],
    claude_failed: ["Claude Code could not complete the request.", "Claude Code 无法完成请求。"],
    claude_auth: ["Check your subscription or replace the token from claude setup-token.", "请检查订阅，或更换用 claude setup-token 生成的令牌。"],
    claude_timeout: ["Claude Code timed out.", "Claude Code 超时。"],
    claude_invalid_response: ["Claude Code returned an invalid response.", "Claude Code 返回的响应无效。"],
    claude_invalid_model: ["Select a listed Claude Code model.", "请从列表中选择 Claude Code 模型。"],
    claude_limit: ["Claude Code reached a usage limit.", "Claude Code 已达到用量上限。"],
    personal_profile: ["Use your own Claude Code profile in the browser that saved it.", "请在保存配置的浏览器中使用自己的 Claude Code 配置。"],
    user_add: ["User added", "已添加用户"],
    user_rename: ["User renamed", "已重命名用户"],
    user_archive: ["User archived", "已归档用户"],
    user_restore: ["User restored", "已恢复用户"],
    profile_add: ["API key added", "已添加 API 密钥"],
    profile_edit: ["Key profile updated", "已更新密钥配置"],
    profile_delete: ["API key deleted", "已删除 API 密钥"],
    profile_deactivated: ["Session ended by key change", "更改密钥后会话已结束"],
    request_started: ["Request started", "已发出请求"],
    request_finished: ["Request finished", "请求已完成"],
    sessionEnabled: ["API enabled", "已启用 API"],
    sessionDisabled: ["API disabled", "已停用 API"],
    sessionExtended: ["Session extended", "已延长会话"],
    sessionExpired: ["Session expired", "会话已到期"],
  };
  const i18n = { en: {}, zh: {} };
  for (const [key, [en, zh]] of Object.entries(labels)) {
    i18n.en["account." + key] = en;
    i18n.zh["account." + key] = zh;
  }

  const tabs = ["overview", "keys", "users", "usage", "activity"];
  const periods = ["today", "7d", "30d", "month", "all"];
  const groups = ["by_user", "by_profile", "by_operation", "by_model", "by_origin", "by_session", "days"];
  const durations = [15, 30, 60, 120, 240, 480, 720, 1440];

  function minutes(value, custom) {
    if (value === "unlimited") return null;
    const count = Number(value === "custom" ? custom : value);
    return Number.isInteger(count) && count > 0 && count <= 525600 ? count : NaN;
  }

  function countdown(seconds) {
    const whole = Math.max(0, Math.ceil(seconds));
    const digits = n => String(n).padStart(2, "0");
    return [Math.floor(whole / 3600), Math.floor(whole / 60) % 60, whole % 60].map(digits).join(":");
  }

  const personal = item => item?.provider === "claude_code";
  const canUse = item => !personal(item) || item.personal_access === true;
  function selection(profiles, preferred) {
    const available = profiles.filter(p => p.enabled && canUse(p));
    return available.find(p => p.id === preferred) || (available.length === 1 ? available[0] : null);
  }

  function canExtend(session, actor, duration, now) {
    return canUse(session) && session.user_id === actor && session.expires_at !== null && session.expires_at > now
      && (duration === null || now + 60 * duration > session.expires_at);
  }

  let view;
  function mount(root, api) {
    const { el } = api;
    const t = (key, vars) => api.t("account." + key, vars);
    const local = value => Object.hasOwn(labels, value) ? t(value) : value;
    const eventLabels = { activate: "sessionEnabled", disable: "sessionDisabled", extend: "sessionExtended", expired: "sessionExpired" };
    const locale = () => api.lang() === "zh" ? "zh-CN" : "en-US";
    const time = n => Number.isFinite(n) ? new Date(n * 1000).toLocaleString(locale(),
      { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" }) : "—";
    const number = n => Number.isFinite(n) ? n.toLocaleString(locale()) : "—";
    const money = n => Number.isFinite(n) ? n.toLocaleString(locale(),
      { style: "currency", currency: "USD", maximumFractionDigits: 6 }) : "—";
    const line = (...nodes) => el("div", { class: "acct-line" }, ...nodes);
    const wrap = (cls, ...nodes) => el("div", { class: "acct-" + cls }, ...nodes);
    const title = (key, ...nodes) => el("div", { class: "lc-card-head" }, el("h2", { text: t(key) }), ...nodes);
    const card = (...nodes) => el("section", { class: "lc-card" }, ...nodes);
    const action = (key, handler, style = "", attrs = {}) => el("button", {
      class: "lc-button " + style, type: "button", text: t(key), onclick: handler, ...attrs,
    });
    const option = (value, text) => el("option", { value, text });
    const badge = (label, tone = "off") => el("span", { class: "acct-badge tone-" + tone },
      el("span", { class: "lc-dot" }), label);
    const field = (key, control) => el("label", { class: "acct-field" }, el("span", { text: t(key) }), control);
    const textInput = value => el("input", { value, required: true, maxlength: 64, autocomplete: "off" });
    const activeUsers = () => state.users.filter(user => !user.archived);
    const actorInput = profile => el("select", { required: true }, option("", t("chooseName")),
      ...activeUsers().filter(user => !personal(profile) || user.id === profile.owner_id).map(user => option(user.id, user.name)));
    const entry = (key, value) => el("div", {}, el("dt", { text: t(key) }), el("dd", { text: value }));
    const masked = profile => profile.name + " · " + profile.masked_key;
    const providers = () => state.providers || [{ id: "token_station", name: "Token Station",
      models: state.models, default_model: state.default_model }];
    const providerFor = item => providers().find(p => p.id === (item?.provider || "token_station"));
    const modelLabel = id => id === "claude-code/default" ? t("claudeDefault") :
      id?.replace(/^claude-code\/(.)/, (_, first) => first.toUpperCase());
    const providerError = error => Object.hasOwn(labels, error.body?.code) ? t(error.body.code) : error.message;
    const now = () => state.now + (Date.now() - received) / 1000;
    const table = (headers, rows, empty, style = "") => rows.length
      ? el("div", { class: "acct-scroll", tabindex: 0 }, el("table", { class: style },
        el("thead", {}, el("tr", {}, ...headers.map(key => el("th", { scope: "col", text: t(key) })))),
        el("tbody", {}, ...rows.map(row => el("tr", {}, ...row.map((cell, i) =>
          el("td", style ? { "data-label": t(headers[i]) } : {}, cell ?? "—")))))))
      : el("p", { class: "acct-empty", text: t(empty) });

    const nav = el("nav", { class: "acct-tabs", role: "tablist" });
    const heading = el("h1"), status = wrap("status"), message = wrap("message"), editor = wrap("editor");
    const offline = el("p", { class: "acct-warning", role: "status", hidden: true });
    const panel = el("div", { id: "acct-panel", role: "tabpanel" });
    root.replaceChildren(el("header", { class: "acct-heading" }, line(heading, status), nav), offline, message, editor, panel);
    const buttons = tabs.map((name, index) => el("button", {
      id: "acct-tab-" + name, type: "button", role: "tab", "aria-controls": panel.id,
      onclick: () => select(name),
      onkeydown(event) {
        const targets = { ArrowLeft: (index + tabs.length - 1) % tabs.length, ArrowRight: (index + 1) % tabs.length,
          Home: 0, End: tabs.length - 1 };
        if (!Object.hasOwn(targets, event.key)) return;
        event.preventDefault();
        select(tabs[targets[event.key]], true);
      },
    }));
    nav.replaceChildren(...buttons);
    let tab = "overview", summary = "today", range = "30d", group = "by_user";
    let state, report, received, timer, tick, editorOpener, testing;
    let visible = false, busy = false, waiting = false, serial = 0, preferred = "";

    function navigation() {
      heading.textContent = t("account");
      nav.setAttribute("aria-label", t("account"));
      buttons.forEach((button, index) => {
        const active = tabs[index] === tab;
        button.textContent = t(tabs[index]);
        button.tabIndex = active ? 0 : -1;
        button.setAttribute("aria-selected", String(active));
        if (active) panel.setAttribute("aria-labelledby", button.id);
      });
      offline.textContent = t("unavailable");
      status.replaceChildren(state ? badge(t(state.simulated ? "preview" : "live"), state.simulated ? "info" : "ok") : "");
    }
    function select(name, focus = false) {
      if (busy) return;
      closeEditor();
      message.replaceChildren();
      tab = name;
      report = null;
      render();
      if (focus) buttons[tabs.indexOf(name)].focus();
      refresh();
    }
    function notice(text, error = false) {
      message.replaceChildren(el("div", { class: "lc-message-row " + (error ? "acct-error" : "acct-notice") },
        el("span", { text, role: error ? "alert" : "status", class: "lc-message-text" }),
        action("clear", () => message.replaceChildren(), "lc-message-dismiss")));
    }
    function closeEditor(restore = false) {
      const input = editor.querySelector('input[type="password"]');
      if (input) input.value = "";
      editor.replaceChildren();
      if (restore) (editorOpener?.isConnected ? editorOpener : buttons[tabs.indexOf(tab)]).focus();
      editorOpener = null;
    }
    function openEditor(key, fields, submit, attrs = {}) {
      closeEditor();
      editorOpener = document.activeElement;
      message.replaceChildren();
      const form = el("form", { class: "lc-card", autocomplete: "off",
        onsubmit(event) { event.preventDefault(); submit(); },
        onkeydown(event) { if (!busy && event.key === "Escape") closeEditor(true); },
      }, title(key), ...fields, line(
        action(attrs.button || "save", null, attrs.danger ? "acct-danger" : "acct-primary", { type: "submit" }),
        action("cancel", () => closeEditor(true))));
      editor.replaceChildren(form);
      [...form.querySelectorAll("input, select")].find(control => !control.disabled)?.focus();
    }
    async function refresh() {
      if (!visible || busy) return;
      const token = ++serial;
      waiting = true;
      try {
        const fresh = await api.request("state");
        if (token !== serial) return;
        applyState(fresh);
        if (tab === "overview" || tab === "usage" || tab === "activity") {
          const payload = await api.request(tab === "overview" ? "activity?range=all" : tab + "?range=" + range);
          if (token !== serial) return;
          report = payload;
          renderReport();
        }
      } catch (error) {
        if (token !== serial) return;
        const target = panel.querySelector(".acct-report");
        if (!state) panel.replaceChildren(action("retry", refresh));
        else if (target) target.replaceChildren(action("retry", refresh));
        notice(error.message, true);
      } finally {
        if (token === serial) waiting = false;
      }
    }
    function applyState(fresh) {
      received = Date.now();
      offline.hidden = true;
      const changed = !state || state.version !== fresh.version || state.session?.personal_access !== fresh.session?.personal_access
        || state.profiles.some((p, i) => p.personal_access !== fresh.profiles[i]?.personal_access);
      if (state && state.session?.id !== fresh.session?.id) message.replaceChildren();
      // Usage changes on every request. Leave an in-progress signature alone
      // unless the session or the directory it belongs to actually changed.
      const sameSession = tab === "overview" && state?.session && fresh.session
        && JSON.stringify(state.session) === JSON.stringify(fresh.session)
        && JSON.stringify(state.users) === JSON.stringify(fresh.users);
      state = fresh;
      if (changed && sameSession) panel.querySelector(".acct-summary").replaceChildren(stats(state[summary]));
      else if (changed) render();
    }
    async function save(payload, result = "saved") {
      if (busy) return;
      busy = true;
      ++serial;
      waiting = false;
      message.replaceChildren();
      const submitters = [...root.querySelectorAll('button[type="submit"]')].filter(button => !button.disabled);
      for (const button of submitters) button.disabled = true;
      let saved;
      try {
        saved = await api.request("action", payload);
      } catch (error) {
        notice(providerError(error), true);
      } finally {
        busy = false;
        for (const button of submitters) button.disabled = false;
      }
      if (saved) {
        closeEditor();
        applyState(saved);
        notice(t(result));
        document.dispatchEvent(new CustomEvent("account-changed"));
      }
      refresh();
    }
    async function test(session, button) {
      if (testing || busy || !canUse(session)) return;
      testing = session.id;
      button.disabled = true;
      notice(t("testing"));
      try {
        const result = await api.request("test", { session_id: session.id }, { timeout: 90000 });
        if (visible && state.session?.id === session.id) notice(result.message);
      } catch (error) {
        if (visible && state.session?.id === session.id) notice(providerError(error), true);
      } finally {
        testing = null;
        document.dispatchEvent(new CustomEvent("account-changed"));
        if (visible) {
          const current = panel.querySelector(".acct-test");
          if (current) current.disabled = false;
          refresh();
        }
      }
    }
    const testButton = session => {
      if (!canUse(session)) return null;
      const button = action("test", () => test(session, button), "acct-test", {
        disabled: Boolean(testing), title: providerFor(session).name + " · " + modelLabel(session.model),
      });
      return button;
    };

    function durationPicker() {
      const picker = el("select", {}, ...durations.map(n => option(n,
        n > 60 ? t("hours", { n: n / 60 }) : t("minutes", { n }))),
      option("custom", t("custom")), option("unlimited", t("unlimited")));
      picker.value = "60";
      const input = el("input", { type: "number", min: 1, max: 525600, step: 1, value: 60, required: true });
      const extra = field("customMinutes", input);
      const toggle = () => { input.disabled = extra.hidden = picker.value !== "custom"; };
      picker.addEventListener("change", toggle);
      toggle();
      return { picker, extra, read: () => minutes(picker.value, input.value) };
    }
    function setup() {
      if (!activeUsers().length) {
        return wrap("intro", el("p", { text: t("addIntro") }),
          action("addUser", () => editUser(), "acct-primary"));
      }
      if (!state.profiles.length) {
        return wrap("intro", el("p", { text: t(state.simulated ? "keyIntroDemo" : "keyIntro") }),
          action("addKey", () => editKey(), "acct-primary"));
      }
      return wrap("intro", el("p", { text: t("keyDisabled") }),
        action("manageKeys", () => select("keys", true), "acct-primary"));
    }
    function startForm(provider, model) {
      const profiles = state.profiles.filter(p => p.enabled);
      if (!activeUsers().length || !profiles.length) return setup();
      if (!profiles.some(canUse)) return wrap("intro", el("p", { text: t("elsewhere") }),
        action("manageKeys", () => select("keys", true), "acct-primary"));
      const actor = actorInput();
      const duration = durationPicker();
      const profile = el("select", { required: true }, option("", t("chooseProfile")),
        ...profiles.map(item => el("option", { value: item.id, disabled: !canUse(item),
          text: masked(item) + (canUse(item) ? "" : " · " + t("otherBrowser")) })));
      profile.value = selection(profiles, preferred)?.id || "";
      const agreement = el("p");
      const submit = action("activate", null, "acct-primary", { type: "submit" });
      const allowed = item => item && canUse(item) && actor.value && (!personal(item) || item.owner_id === actor.value);
      function update() {
        const item = profiles.find(item => item.id === profile.value);
        provider.textContent = item ? providerFor(item).name : "";
        model.textContent = modelLabel(item?.model) || "";
        for (const choice of actor.children) {
          choice.disabled = !!choice.value && personal(item) && choice.value !== item.owner_id;
        }
        if (personal(item) && !allowed(item)) actor.value = "";
        agreement.hidden = !item;
        agreement.textContent = personal(item)
          ? t("personal", { name: state.users.find(user => user.id === item.owner_id)?.name || item.added_by })
          : t("agreement");
        submit.disabled = !allowed(item);
      }
      update();
      return el("form", { class: "acct-form", onchange: update, onsubmit(event) {
        event.preventDefault();
        const selected = profiles.find(entry => entry.id === profile.value);
        if (!allowed(selected) || Number.isNaN(duration.read())) return;
        save({ action: "activate", actor_id: actor.value, profile_id: selected.id,
          revision: selected.revision, duration_minutes: duration.read() }, "apiOn");
      } },
      wrap("fields", field("profile", profile), field("actor", actor), field("duration", duration.picker), duration.extra),
      agreement, line(submit));
    }
    function sessionControls(session) {
      const actor = actorInput();
      const duration = durationPicker();
      const remaining = el("strong", { class: "acct-clock" });
      const warning = el("p", { class: "acct-warning", text: t("expiring") });
      const progress = el("progress", { "aria-label": t("remaining") });
      const timed = session.expires_at !== null;
      const renewable = timed && canUse(session);
      const renew = action("extend", null, "", { type: "submit" });
      const disable = action("disable", () => {
        if (actor.value) save({ action: "disable", actor_id: actor.value, session_id: session.id }, "apiOff");
      }, "acct-danger");
      const durationField = field("renew", duration.picker);
      const note = el("p");
      const who = t("renewAs", { name: session.user_name });
      let expired = false;
      tick = () => {
        const left = session.expires_at - now();
        const signer = actor.value === session.user_id;
        const valid = !timed || left > 0;
        disable.disabled = !valid || !actor.value;
        if (!timed) return;
        warning.hidden = !renewable || !valid || left > 300;
        remaining.textContent = valid ? countdown(left) : t("expired");
        progress.max = Math.max(1, session.expires_at - session.started_at);
        progress.value = Math.max(0, left);
        durationField.hidden = !signer;
        duration.extra.hidden = !signer || duration.picker.value !== "custom";
        renew.disabled = !canExtend(session, actor.value, duration.read(), now());
        note.hidden = !actor.value || !renew.disabled;
        if (!note.hidden) note.textContent = signer ? t("longer") : who;
        if (!valid && !expired) { expired = true; refresh(); }
      };
      tick();
      return wrap("session",
        el("dl", { class: "acct-meta" }, entry("signed", session.user_name), entry("profile", session.profile_name),
          entry("origin", session.origin), entry("started", time(session.started_at)),
          entry("expires", timed ? time(session.expires_at) : t("unlimited")),
          timed ? el("div", {}, el("dt", { text: t("remaining") }), el("dd", {}, remaining)) : null),
        timed ? progress : null, timed ? warning : null,
        personal(session) ? el("p", { text: canUse(session) ? t("personal", { name: session.user_name }) : t("elsewhere") }) : null,
        el("form", { class: "acct-form", onchange: tick, oninput: tick, onsubmit(event) {
          event.preventDefault();
          if (!canExtend(session, actor.value, duration.read(), now())) return;
          save({ action: "extend", session_id: session.id, actor_id: actor.value,
            duration_minutes: duration.read() }, "extended");
        } }, wrap("fields", field("actor", actor),
          ...(renewable ? [durationField, duration.extra] : [])),
        renewable ? note : null, line(disable, renewable ? renew : null, testButton(session))));
    }
    function stats(data) {
      return wrap("stats",
        el("dl", { class: "acct-totals" },
          entry("requests", number(data.requests)), entry("cost", money(data.cost_usd)),
          entry("input", number(data.input_tokens)), entry("output", number(data.output_tokens))),
        data.partial && !state.simulated ? el("p", { class: "acct-warning", text: t("partial") }) : null);
    }
    function overview() {
      const { session } = state;
      if (!session && summary === "current") summary = "today";
      const metrics = wrap("summary", stats(state[summary]));
      const period = el("select", { "aria-label": t("range"),
        onchange(event) { summary = event.target.value; metrics.replaceChildren(stats(state[summary])); } },
      ...(session ? ["current", "today", "month"] : ["today", "month"]).map(k => option(k, t(k))));
      period.value = summary;
      const provider = el("strong", { class: "acct-provider", text: session ? providerFor(session).name : "" });
      const model = el("span", { class: "acct-model", text: modelLabel(session?.model) || "", "aria-live": "polite" });
      const controls = session ? sessionControls(session) : startForm(provider, model);
      panel.replaceChildren(
        wrap("overview",
          card(title("session", badge(t(session ? "enabled" : "disabled"), session ? "ok" : "off")),
            line(provider, model), controls),
          card(title("totals", period), metrics, line(action("allUsage", () => select("usage", true), "acct-link")))),
        card(title("recent", action("allActivity", () => select("activity", true), "acct-link")),
          wrap("report", el("p", { text: t("loading") }))));
    }

    function editUser(user) {
      const input = textInput(user?.name || "");
      openEditor(user ? "editUser" : "addUser", [field("name", input)], () => {
        const name = input.value.trim();
        save(user ? { action: "user_rename", user_id: user.id, name } : { action: "user_add", name });
      }, { button: user ? "save" : "addUser" });
    }
    function users() {
      const rows = state.users.map(user => {
        const active = state.session?.user_id === user.id;
        return [user.name, badge(t(user.archived ? "archived" : active ? "active" : "available"), active ? "ok" : "off"),
          time(user.last_session_at), line(action("rename", () => editUser(user), "", { disabled: active }),
            action(user.archived ? "restore" : "archive", () =>
              save({ action: user.archived ? "user_restore" : "user_archive", user_id: user.id }), "", { disabled: active }))];
      });
      panel.replaceChildren(card(title("users", action("addUser", () => editUser(), "acct-primary")),
        table(["name", "status", "lastSigned", "actions"], rows, "noUsers")));
    }
    function editKey(profile) {
      if (!canUse(profile)) return;
      const name = textInput(profile?.name || "");
      const actor = actorInput(profile);
      const provider = el("select", { name: "provider", required: true, disabled: !!profile },
        ...providers().map(item => option(item.id, item.name)));
      provider.value = providerFor(profile).id;
      const model = el("select", { name: "model", required: true });
      const hint = el("p", { class: "acct-notice", text: t("setupInstructions") });
      const input = el("input", { type: "password", autocomplete: "new-password", minlength: 8, maxlength: 4096,
        required: !profile, spellcheck: "false", autocapitalize: "none" });
      const inputLabel = el("span");
      const inputField = el("label", { class: "acct-field" }, inputLabel, input);
      const canSimulate = state.simulated && !profile;
      const sample = el("input", { type: "checkbox", onchange() {
        input.value = "";
        input.disabled = inputField.hidden = sample.checked;
        hint.hidden = sample.checked || provider.value !== "claude_code";
      } });
      input.disabled = inputField.hidden = sample.checked = canSimulate;
      function updateProvider() {
        const selected = providers().find(item => item.id === provider.value);
        const claude = provider.value === "claude_code";
        input.value = "";
        model.replaceChildren(...selected.models.map(id => option(id, modelLabel(id))));
        model.value = profile?.model || selected.default_model;
        hint.hidden = !claude || sample.checked;
        input.placeholder = profile?.masked_key || (claude ? "sk-ant-oat01-••••••••" : "gw-••••••••");
        inputLabel.textContent = t(claude ? (profile ? "replaceToken" : "setupToken") : (profile ? "replaceKey" : "credential"));
      }
      updateProvider();
      provider.addEventListener("change", updateProvider);
      const submit = () => {
        if (personal(profile) && actor.value !== profile.owner_id) return;
        const payload = { name: name.value.trim(), actor_id: actor.value, model: model.value };
        if (profile) Object.assign(payload, { action: "profile_edit", profile_id: profile.id, revision: profile.revision });
        else {
          payload.action = "profile_add";
          if (state.providers) payload.provider = provider.value;
        }
        if (canSimulate && sample.checked) payload.demo = true;
        else if (input.value) payload.key = input.value;
        input.value = "";
        save(payload);
      };
      openEditor(profile ? "editKey" : "addKey", [
        profile && state.session?.profile_id === profile.id ? el("p", { class: "acct-warning", text: t("activeEdit") }) : null,
        wrap("fields", state.providers ? field("provider", provider) : null, field("keyName", name), field("actor", actor)),
        wrap("fields", field("by_model", model), inputField),
        hint,
        canSimulate ? el("label", { class: "acct-line" }, sample, t("sample")) : null,
      ], submit, { button: profile ? "save" : "addKey" });
    }
    function changeKey(profile, remove = false) {
      const enabling = !remove && !profile.enabled;
      if (enabling && !canUse(profile)) return;
      const actor = actorInput(enabling ? profile : null);
      const label = remove ? "removeKey" : profile.enabled ? "turnOff" : "turnOn";
      openEditor(label, [el("strong", { text: masked(profile) }),
        state.session?.profile_id === profile.id ? el("p", { class: "acct-warning", text: t("activeChange") }) : null,
        remove ? el("p", { text: t("removeWarning") }) : null, field("actor", actor)], () => {
        if (enabling && personal(profile) && actor.value !== profile.owner_id) return;
        const details = { actor_id: actor.value, profile_id: profile.id, revision: profile.revision };
        save(remove ? { ...details, action: "profile_delete" }
          : { ...details, action: "profile_edit", enabled: !profile.enabled });
      }, { button: label, danger: remove });
    }
    function keys() {
      const rows = state.profiles.map(profile => {
        const active = state.session?.profile_id === profile.id;
        const available = activeUsers().length;
        const access = canUse(profile);
        const test = profile.test_status ? [local(profile.test_status), time(profile.last_test_at)].join(" · ") : t("untested");
        return [
          wrap("profile", el("strong", { text: profile.name }), el("span", { text: profile.masked_key })),
          wrap("profile", el("strong", { text: providerFor(profile).name }), el("span", { class: "acct-model", text: modelLabel(profile.model) })),
          badge(t(active ? "active" : !profile.enabled ? "disabled" : access ? "available" : "otherBrowser"),
            active ? "ok" : profile.enabled && access ? "info" : "off"),
          profile.added_by, time(profile.created_at), test,
          line(active ? testButton(state.session) : null,
            profile.enabled && access && !state.session ? action("useKey", () => {
              preferred = profile.id;
              select("overview", true);
            }, "acct-link", { title: t("testIntro"), disabled: !available }) : null,
            action("edit", () => editKey(profile), "", { disabled: !available || !access, title: access ? undefined : t("elsewhere") }),
            action(profile.enabled ? "turnOff" : "turnOn", () => changeKey(profile), "", { disabled: !available || (!access && !profile.enabled) }),
            action("remove", () => changeKey(profile, true), "acct-danger", { disabled: !available }))];
      });
      const canSign = activeUsers().length > 0;
      panel.replaceChildren(card(title("keys", canSign
        ? action("addKey", () => editKey(), "acct-primary") : action("addUser", () => editUser(), "acct-primary")),
      table(["profile", "by_model", "status", "added", "created", "testResult", "actions"],
        rows, !canSign ? "addIntro" : state.simulated ? "keyIntroDemo" : "keyIntro", "acct-key-list")));
    }

    function reportPage() {
      const date = el("select", { "aria-label": t("range"), onchange() {
        range = date.value; report = null; renderReport(); refresh();
        link.href = exportURL();
      } }, ...periods.map(k => option(k, t(k))));
      date.value = range;
      const exportURL = () => api.base + "/api/console/ws/account/" + tab + ".csv?range=" + range;
      const link = el("a", { class: "lc-button", href: exportURL(), download: true, text: t("export") });
      panel.replaceChildren(card(title(tab, line(date, link)), wrap("report")));
    }
    function dayChart(days) {
      const peak = days.reduce((max, d) => Math.max(max, d.requests), 0);
      if (!peak || days.length < 2) return null;
      return el("figure", { class: "acct-chart" },
        el("figcaption", { text: t("daily") }),
        wrap("bars", ...days.map(day => {
          const label = day.label + " · " + number(day.requests);
          const bar = el("span", { title: label, role: "img", "aria-label": label });
          bar.style.height = day.requests ? Math.max(2, day.requests * 100 / peak) + "%" : "0";
          return bar;
        })), el("div", { class: "lc-card-head" }, el("span", { text: days[0].label }),
          el("span", { text: days[days.length - 1].label })));
    }
    function usage() {
      const metrics = datum => [number(datum.input_tokens), number(datum.output_tokens),
        number(datum.total_tokens), money(datum.cost_usd)];
      const headers = ["input", "output", "tokens", "cost"];
      const breakdown = wrap("breakdown");
      const by = el("select", { "aria-label": t("by"), onchange: fill },
        ...groups.map(key => option(key, t(key))));
      by.value = group;
      function fill() {
        group = by.value;
        breakdown.replaceChildren(table([group, "requests", ...headers], report[group].map(datum =>
          [datum.label, number(datum.requests), ...metrics(datum)]), "noRequests"));
      }
      fill();
      const requests = report.requests.map(r => [
        time(r.at), r.user_name, r.profile_name, local(r.operation), r.origin,
        r.simulated ? t("simulated") + " · " + local(r.status) : local(r.status),
        ...metrics(r), number(r.cache_read_tokens), number(r.cache_write_tokens), number(r.duration_ms), r.model, r.session_id,
      ]);
      const details = el("details", {}, el("summary", { text: t("requestLog") }),
        table(["time", "by_user", "profile", "by_operation", "origin", "status",
          ...headers, "cacheRead", "cacheWrite", "latency", "by_model", "by_session"], requests, "noRequests"));
      return [stats(report.totals), dayChart(report.days), title("breakdown", by), breakdown, requests.length ? details : null];
    }
    function activity(compact) {
      const events = compact ? report.events.slice(0, 5) : report.events;
      const headers = ["time", "by_user", "event", "detail", "origin"];
      if (!compact) headers.push("by_session");
      return table(headers, events.map(e => {
        const detail = e.event.startsWith("request_") ? e.detail.split(" · ").map(local).join(" · ") : e.detail;
        const row = [time(e.at), e.actor, local(eventLabels[e.event] || e.event), detail, e.origin];
        if (!compact) row.push(e.session_id);
        return row;
      }), "noEvents");
    }
    function renderReport() {
      const target = panel.querySelector(".acct-report");
      if (!target) return;
      const children = !report ? [el("p", { text: t("loading") })]
        : tab === "usage" ? usage() : [activity(tab === "overview")];
      target.replaceChildren(...children.filter(Boolean));
    }
    function render() {
      navigation();
      tick = null;
      if (!state) { panel.replaceChildren(el("p", { text: t("loading") })); return; }
      if (tab === "overview") overview();
      else if (tab === "keys") keys();
      else if (tab === "users") users();
      else reportPage();
      renderReport();
    }

    document.addEventListener("account-status", ({ detail }) => {
      if (!visible) return;
      offline.hidden = Boolean(detail);
      if (!detail || busy || waiting) return;
      if (!state || detail.version !== state.version || detail.session?.personal_access !== state.session?.personal_access) refresh();
      else if (Number.isFinite(detail.now)) { received = Date.now(); state.now = detail.now; }
    });
    api.onLanguage(() => { closeEditor(); message.replaceChildren(); render(); });
    view = {
      show() {
        visible = true; render(); refresh();
        timer = setInterval(() => tick?.(), 1000);
      },
      hide() {
        visible = false; ++serial; waiting = false;
        offline.hidden = true;
        clearInterval(timer);
        closeEditor();
        message.replaceChildren();
        state = report = null;
        panel.replaceChildren();
      },
    };
  }
  window.LabConsole.register({
    id: "account", i18n, mount, show: () => view.show(), hide: () => view.hide(),
    logic: { minutes, countdown, selection, canExtend },
  });
})();
