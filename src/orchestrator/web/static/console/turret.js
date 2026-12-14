/* Manual encoder turret calibration inside the process workspace. */
(function (root, factory) {
  "use strict";
  const logic = factory();
  if (typeof module === "object" && module.exports) module.exports = logic;
  else root.LabTurret = logic;
})(typeof window !== "undefined" ? window : globalThis, function () {
  "use strict";

  const OBJECTIVES = ["5x", "10x", "20x", "50x"];
  const MAX_UPLOAD = 2 * 1024 * 1024;
  const POLL_MS = 2000;
  const i18n = {
    en: {
      title: "Turret calibration", new: "New profile", upload: "Upload JSON", download: "Download", remove: "Delete", select: "Select", selected: "Selected",
      profiles: "Saved profiles", empty: "No saved profiles.", name: "Profile name", load: "Load for editing",
      draft: "Unsaved draft", saved: "Saved", save: "Save profile", saveUse: "Save & use", start: "Start calibration", finish: "Finish calibration", cancel: "End session",
      lensCalibration: "Lens calibration", noSelection: "No profile selected", selectionUnavailable: "Selected profile unavailable",
      savedSelected: "Calibration profile saved and selected.", savedNotSelected: "Profile saved, but not selected: {message}", notSelected: "The profile was not selected.",
      progress: "{count} of 4 positions recorded", manual: "Align 5× by hand and set zero. Then turn to each other lens by hand and record its position once.",
      startHelp: "Start releases both motors. Calibration records encoder positions without moving or powering either motor.",
      editHelp: "Record only the positions you want to change. Save to update the profile.",
      zero: "Set 5× zero", record: "Record position", retake: "Record again", recorded: "Recorded", pending: "Not recorded",
      review: "All 4 positions are recorded. Finish calibration, then save.",
      control: "Take microscope control to start calibration.", other: "Another client has an active calibration session.",
      ended: "Session ended. Save the draft to keep these positions.", file: "Profile JSON file", fileSize: "The JSON file must be 2 MiB or smaller.",
      fileJson: "Select a valid JSON profile file.", fileRead: "Could not read the JSON file.", loading: "Loading calibration…", unavailable: "Calibration state is unavailable.",
      incomplete: "Partial", complete: "Complete", clear: "Clear message", working: "Working…", savedNotice: "Calibration profile saved.",
      dirty: "Unsaved name", requiredName: "Enter a profile name.", ready: "Ready", legacy: "Camera profile · archived",
      legacyHelp: "This camera-based profile cannot drive the encoder turret. Create a new encoder profile. The original file remains available to download.",
      position: "Position from 5×", rotations: "{value} rot", encoder: "Turret encoder", reference: "5× reference", referenced: "Set for this boot", unreferenced: "Set zero after restart",
      encoderUnavailable: "Encoder unavailable", encoderFault: "Encoder not ready", encoderOffline: "Encoder offline · retrying", zeroLost: "Align 5× by hand and set zero", raw: "Raw counts: {value}", session: "Boot: {value} · Reference: {reference}",
      zeroHelp: "After a restart, align 5× by hand and set zero. Saved lens offsets stay unchanged.", zeroFirst: "Set 5× zero before recording the other lenses.",
    },
    zh: {
      title: "转盘校准", new: "新建配置", upload: "上传 JSON", download: "下载", remove: "删除", select: "选择", selected: "已选中",
      profiles: "已存配置", empty: "没有已存配置。", name: "配置名称", load: "加载以编辑",
      draft: "未保存草稿", saved: "已保存", save: "保存配置", saveUse: "保存并使用", start: "开始校准", finish: "完成校准", cancel: "结束会话",
      lensCalibration: "物镜校准", noSelection: "未选择配置", selectionUnavailable: "所选配置不可用",
      savedSelected: "校准配置已保存并选中。", savedNotSelected: "配置已保存，但未选中：{message}", notSelected: "未选中配置。",
      progress: "已记录 {count} / 4 个位置", manual: "手动对齐 5× 并设为零点，再手动转到其他物镜，各记录一次位置。",
      startHelp: "开始时释放两个电机。校准只记录编码器位置，不移动或启用电机。",
      editHelp: "只重新记录需要修改的位置。保存后更新配置。",
      zero: "设置 5× 零点", record: "记录位置", retake: "重新记录", recorded: "已记录", pending: "未记录",
      review: "已记录 4 个位置。完成校准后保存。",
      control: "先获取显微镜控制权，再开始校准。", other: "其他客户端正在校准。",
      ended: "会话已结束。保存草稿以保留位置。", file: "配置 JSON 文件", fileSize: "JSON 文件不得超过 2 MiB。",
      fileJson: "请选择有效的 JSON 配置文件。", fileRead: "无法读取 JSON 文件。", loading: "正在读取校准…", unavailable: "校准状态不可用。",
      incomplete: "未完成", complete: "已完成", clear: "清除消息", working: "处理中…", savedNotice: "校准配置已保存。",
      dirty: "名称未保存", requiredName: "请填写配置名称。", ready: "可用", legacy: "相机配置 · 已归档",
      legacyHelp: "此相机配置不能控制编码器转盘。请新建编码器配置。原文件仍可下载。",
      position: "相对 5× 的位置", rotations: "{value} 转", encoder: "转盘编码器", reference: "5× 参考", referenced: "本次启动已设零点", unreferenced: "重启后需设零点",
      encoderUnavailable: "编码器不可用", encoderFault: "编码器未就绪", encoderOffline: "编码器离线，正在重试", zeroLost: "请手动对准 5× 并设置零点", raw: "原始计数：{value}", session: "启动：{value} · 参考版本：{reference}",
      zeroHelp: "重启后，手动对齐 5× 并设置零点。已存物镜偏移保持不变。", zeroFirst: "先设置 5× 零点，再记录其他物镜。",
    },
  };

  function position(profile, id) {
    const value = profile?.alignment === "encoder_rotations" ? profile?.positions?.[String(id)] : null;
    return Number.isFinite(value?.rotations) ? value : null;
  }
  function legacy(profile) { return Boolean(profile && profile.alignment !== "encoder_rotations"); }
  function count(profile) { return OBJECTIVES.filter((_, id) => position(profile, id)).length; }
  function complete(profile) { return count(profile) === 4; }
  function profileId(profile) { return profile?.profile_id || profile?.id || null; }
  function defaultName(profiles = [], date = new Date()) {
    const day = [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"), String(date.getDate()).padStart(2, "0")].join("-");
    const base = "Turret Calibration " + day, names = new Set(profiles.map(item => item.name));
    let name = base, suffix = 2;
    while (names.has(name)) name = base + " (" + suffix++ + ")";
    return name;
  }
  function translate(lang, key, vars = {}) {
    return (i18n[lang]?.[key] || i18n.en[key] || key).replace(/\{(\w+)\}/g, (_, name) => String(vars[name] ?? ""));
  }

  function create(api, global = globalThis) {
    const h = api.el;
    const t = (key, vars) => translate(api.lang?.() || "en", key, vars);
    const element = h("section", { class: "lc-card tr-card", "data-role": "turret-calibration", "aria-labelledby": "tr-title" });
    const operationReference = h("div", { class: "tr-operation-reference", "data-role": "turret-operation-reference" });
    const profileSelector = h("div", { class: "tr-lens-calibration", "data-role": "turret-lens-calibration" });
    let state = null, active = false, timer = null, epoch = 0, busy = false, polling = false, microscopeBusy = false;
    let name = "", nameDirty = false, newDraft = false, dirty = false, error = "", selectionFailure = "";
    let dismissedError = "", dismissedSelection = "", pollError = false;
    let nodes = {}, lastKey = "";
    const draft = () => newDraft ? null : state?.draft;
    const mine = () => state?.session?.active === true && state?.session?.mine === true;
    const setError = (value, fromPoll = false) => {
      const message = value?.message || String(value || "");
      if (!fromPoll || message !== dismissedError) { error = message; dismissedError = ""; }
      pollError = fromPoll;
      if (!error) selectionFailure = "";
      renderStatus();
    };
    const button = (key, onclick, props = {}) => h("button", { type: "button", class: "lc-button", text: t(key), onclick, ...props });
    const role = (key, props = {}) => ({ "data-role": "turret-" + key, ...props });
    const newName = () => defaultName(state?.profiles, new (global.Date || Date)());
    const selectionSignature = () => state?.selection_error ? JSON.stringify([state.selected_profile, state.selection_error]) : "";
    const dismissError = () => { dismissedError = error; error = ""; selectionFailure = ""; renderStatus(); };
    const dismissSelection = () => { dismissedSelection = selectionSignature(); dismissError(); };
    const dismissButton = (key, action) => button("clear", action, { class: "lc-button lc-message-dismiss", ...role(key + "-dismiss") });

    function encoderSummary(prefix) {
      const rotations = h("strong", role(prefix + "-rotations"));
      const reference = h("strong", role(prefix + "-reference"));
      const raw = h("span", { class: "tr-note", ...role(prefix + "-raw") });
      const boot = h("span", { class: "tr-note tr-boot", ...role(prefix + "-boot") });
      const element = h("div", { class: "tr-encoder", ...role(prefix) },
        h("div", {}, h("span", { class: "tr-note", text: t("encoder") }), rotations),
        h("div", {}, h("span", { class: "tr-note", text: t("reference") }), reference), raw, boot);
      return { element, rotations, reference, raw, boot };
    }

    function build() {
      const n = nodes = {};
      const readyProfiles = (state?.profiles || []).filter(item => !item.legacy && (item.ready === true || item.ready === undefined && item.complete === true));
      const selected = state?.selected_profile || "", available = readyProfiles.some(item => profileId(item) === selected);
      n.profileSelect = h("select", { class: "pr-input", "aria-label": t("lensCalibration"), ...role("profile-select"), onchange: event => {
        const id = event.target.value; event.target.value = state?.selected_profile || "";
        if (id && id !== state?.selected_profile) return mutate("select", { id });
      } }, ...(!selected || !available ? [h("option", { value: selected, disabled: true, text: t(selected || state?.selection_error ? "selectionUnavailable" : "noSelection") })] : []),
      ...readyProfiles.map(item => h("option", { value: profileId(item), text: item.name })));
      n.profileError = h("span", { class: "tr-selector-error", role: "alert", hidden: true, ...role("profile-error") });
      n.profileMessage = h("div", { class: "tr-message", hidden: true }, n.profileError, dismissButton("profile-error", dismissSelection));
      profileSelector.replaceChildren(h("label", { class: "pr-field" }, t("lensCalibration"), n.profileSelect), n.profileMessage);
      n.operationEncoder = encoderSummary("operation-encoder");
      n.operationZero = button("zero", () => mutate("zero", {}), role("operation-zero"));
      n.operationError = h("span", role("operation-error"));
      n.operationMessage = h("div", { class: "tr-error", role: "alert", hidden: true }, n.operationError, dismissButton("operation-error", dismissError));
      operationReference.replaceChildren(n.operationEncoder.element,
        h("div", { class: "tr-row" }, n.operationZero, h("p", { class: "tr-note", text: t("zeroHelp") })), n.operationMessage);
      n.state = h("span", { class: "tr-status", ...role("draft-state") });
      n.name = h("input", { class: "pr-input tr-name", type: "text", maxlength: "80", autocomplete: "off", ...role("name"),
        oninput: event => { name = event.target.value; nameDirty = true; renderStatus(); } });
      n.name.value = name;
      n.new = button("new", startNew, role("new"));
      n.upload = button("upload", () => n.file.click(), role("upload"));
      n.file = h("input", { type: "file", accept: ".json,application/json", hidden: true, "aria-label": t("file"), onchange: upload, ...role("file") });
      n.message = h("div", { class: "tr-error", role: "alert", hidden: true, ...role("error") }, n.error = h("span"), dismissButton("error", dismissError));
      n.progress = h("span", { class: "tr-progress", ...role("progress") });
      n.start = button("start", begin, { class: "lc-button tr-primary", ...role("start") });
      n.finish = button("finish", () => mutate("finish", {}), role("finish"));
      n.cancel = button("cancel", () => mutate("cancel", {}), role("cancel"));
      n.save = button("save", save, { class: "lc-button tr-primary", ...role("save") });
      n.sessionNote = h("p", { class: "tr-note", ...role("session-note") });
      n.editHelp = h("p", { class: "tr-note", text: t("editHelp"), ...role("edit-help") });
      n.selectionError = h("span", { role: "alert", hidden: true, ...role("selection-error") });
      n.selectionMessage = h("div", { class: "tr-error", hidden: true }, n.selectionError, dismissButton("selection-error", dismissSelection));
      n.encoder = encoderSummary("encoder");
      n.legacy = h("p", { class: "tr-error", text: t("legacyHelp"), hidden: true, ...role("legacy") });
      n.rows = OBJECTIVES.map((lens, id) => {
        const record = position(draft(), id);
        const action = button(id === 0 ? "zero" : record ? "retake" : "record", () => mutate(id === 0 ? "zero" : "record", id === 0 ? {} : { objective_id: id }), role("record-" + id));
        return { action, element: h("div", { class: "tr-position-row", ...role("position-" + id) },
          h("strong", { class: "tr-lens", text: lens.replace("x", "×") }),
          h("div", { class: "tr-position-value" }, h("span", { class: "tr-note", text: t("position") }),
            h("strong", { text: record ? t("rotations", { value: record.rotations.toFixed(5) }) : "—", ...role("value-" + id) })),
          h("span", { class: "tr-note", text: t(record ? "recorded" : "pending") }), action) };
      });
      n.zeroFirst = h("p", { class: "tr-note", text: t("zeroFirst"), ...role("zero-first") });
      n.actions = [];
      const rows = (state?.profiles || []).map(item => {
        const id = profileId(item), selected = id === state?.selected_profile;
        const ready = !item.legacy && (item.ready === true || item.ready === undefined && item.complete === true);
        const choose = ready ? button(selected ? "selected" : "select", () => mutate("select", { id }), { ...role("select-" + id), disabled: selected }) : null;
        const load = !item.legacy ? button("load", () => mutate("load", { id }), role("load-" + id)) : null;
        const download = button("download", () => downloadProfile(id), role("download-" + id));
        const remove = button("remove", () => mutate("delete", { id }), role("delete-" + id));
        n.actions.push({ choose, load, download, remove, selected });
        return h("li", { class: "tr-profile" + (selected ? " tr-profile-selected" : ""), "aria-current": selected ? "true" : null },
          h("div", { class: "tr-profile-label" }, h("span", { class: "tr-profile-name", text: item.name }), h("small", { text: t(item.legacy ? "legacy" : ready ? "ready" : "incomplete") })),
          h("div", { class: "tr-row" }, choose, load, download, remove));
      });
      element.replaceChildren(
        h("div", { class: "lc-card-head tr-heading" }, h("div", { class: "tr-title" }, h("h2", { id: "tr-title", text: t("title") }), n.state), h("div", { class: "tr-row" }, n.new, n.upload)),
        n.file, n.message, n.legacy,
        h("div", { class: "tr-name-row" }, h("label", { class: "pr-field" }, t("name"), n.name), n.save, n.progress), n.editHelp,
        h("div", { class: "tr-session" }, h("div", { class: "tr-row" }, n.start, n.finish, n.cancel), n.sessionNote),
        n.startHelp = h("p", { class: "tr-note", text: t("startHelp"), ...role("start-help") }),
        n.encoder.element, h("p", { class: "tr-instruction", text: t("manual") }),
        h("div", { class: "tr-positions" }, ...n.rows.map(row => row.element)), n.zeroFirst, n.selectionMessage,
        h("div", { class: "tr-profiles" }, h("h3", { text: t("profiles") }), rows.length ? h("ul", { class: "tr-profile-list" }, ...rows) : h("p", { class: "tr-note", text: t("empty") })));
      renderStatus();
    }

    function renderStatus() {
      if (!nodes.state) return;
      const n = nodes, sessionActive = state?.session?.active === true, own = mine();
      const ready = complete(draft()), old = legacy(draft()), canStart = state && (state.demo || api.owns?.("microscope"));
      const saved = (state?.profiles || []).some(item => profileId(item) === profileId(draft()));
      n.editHelp.hidden = !saved || old;
      n.legacy.hidden = !old;
      n.state.textContent = busy ? t("working") : !state ? t("loading") : nameDirty ? t("dirty") : dirty || newDraft || sessionActive || !saved ? t("draft") : t("saved");
      n.progress.textContent = t("progress", { count: count(draft()) });
      const encoder = state?.encoder;
      for (const summary of [n.encoder, n.operationEncoder]) {
        summary.rotations.textContent = encoder?.available && Number.isFinite(encoder.position_rotations) ? t("rotations", { value: encoder.position_rotations.toFixed(5) }) : "—";
        summary.reference.textContent = !encoder?.available ? t("encoderUnavailable")
          : encoder.health === "offline" ? t("encoderOffline")
          : encoder.health === "untrusted" ? t("zeroLost")
          : !encoder.healthy ? t("encoderFault") : t(encoder.referenced ? "referenced" : "unreferenced");
        summary.reference.className = encoder?.healthy && encoder?.referenced ? "tr-ready" : "tr-warning";
        summary.raw.textContent = t("raw", { value: encoder?.health !== "offline" && Number.isFinite(encoder?.raw_counts) ? encoder.raw_counts : "—" });
        summary.boot.textContent = t("session", { value: encoder?.boot_id || encoder?.session || "—", reference: encoder?.reference_revision ?? "—" });
      }
      const zeroReadable = encoder?.healthy === true || encoder?.health === "untrusted";
      const canZero = canStart && encoder?.available === true && zeroReadable && !busy && (!microscopeBusy || own);
      n.operationZero.disabled = !canZero || sessionActive;
      const selection = selectionSignature();
      if (selection !== dismissedSelection) dismissedSelection = "";
      const selectionMessage = selection && selection !== dismissedSelection ? state.selection_error?.message || String(state.selection_error) : "";
      n.selectionMessage.hidden = n.selectionError.hidden = !selectionMessage;
      n.selectionError.textContent = selectionMessage;
      n.message.hidden = !error; n.error.textContent = error;
      n.operationMessage.hidden = !error; n.operationError.textContent = error;
      n.profileSelect.value = state?.selected_profile || "";
      n.profileSelect.disabled = busy || microscopeBusy || sessionActive || !canStart;
      n.profileError.textContent = selectionFailure || n.selectionError.textContent;
      n.profileMessage.hidden = n.profileError.hidden = !n.profileError.textContent;
      n.new.disabled = busy || sessionActive || !canStart;
      n.upload.disabled = n.file.disabled = busy || sessionActive || !canStart;
      n.name.disabled = busy || old;
      n.save.disabled = busy || sessionActive || !draft() || old || !name.trim() || !canStart || ready && microscopeBusy;
      n.save.textContent = t(ready ? "saveUse" : "save");
      n.start.hidden = sessionActive;
      n.start.disabled = busy || microscopeBusy || sessionActive || !canStart || old;
      n.rows.forEach((row, id) => { row.action.disabled = !own || old || !canZero || id !== 0 && (!position(draft(), 0) || encoder?.ready !== true); });
      n.zeroFirst.hidden = !own || Boolean(position(draft(), 0)) && encoder?.referenced === true;
      n.finish.hidden = n.cancel.hidden = !own;
      n.finish.disabled = busy || !ready;
      n.cancel.disabled = busy;
      n.sessionNote.textContent = sessionActive && !own ? t("other") : own && ready ? t("review")
        : !sessionActive && draft() && dirty ? t("ended") : !canStart ? t("control") : "";
      n.sessionNote.hidden = !n.sessionNote.textContent;
      for (const item of n.actions) {
        if (item.load) item.load.disabled = busy || sessionActive || microscopeBusy || !canStart;
        if (item.choose) item.choose.disabled = busy || sessionActive || microscopeBusy || !canStart || item.selected;
        item.remove.disabled = busy || sessionActive || !canStart;
        item.download.disabled = busy;
      }
    }

    function applyState(value, action) {
      if (!value || typeof value !== "object" || !Array.isArray(value.profiles)) throw new Error(t("unavailable"));
      const fresh = newDraft || !draft();
      state = value;
      if (action) {
        newDraft = false;
        if (action !== "delete" && !(action === "zero" && !mine())) dirty = !["save", "select", "load", "upload"].includes(action);
        if (["save", "select", "load", "upload"].includes(action) || action === "begin" && (fresh || !nameDirty)) { name = state.draft?.name || newName(); nameDirty = false; }
      } else if (!nameDirty && !newDraft) name = state.draft?.name || name || newName();
      const key = JSON.stringify([state.draft, state.profiles, state.selected_profile, state.selection_error, state.session, state.demo]);
      if (action || key !== lastKey) { lastKey = key; build(); }
      else renderStatus();
    }

    async function poll() {
      if (!active || busy || polling) return;
      polling = true;
      const token = epoch;
      try {
        const result = await api.request("turret");
        if (active && token === epoch && !busy) {
          if (pollError) { error = dismissedError = ""; pollError = false; }
          applyState(result);
        }
      }
      catch (failure) { if (active && token === epoch) setError(failure, true); }
      finally { polling = false; }
    }

    async function requestAction(action, data) {
      const result = await api.request("turret/" + action, data, { timeout: ["begin", "record"].includes(action) ? 20000 : 10000 });
      if (result?.error) throw new Error(result.error);
      if (action === "select" && (result?.selected_profile !== data.id || result?.selection_error)) throw new Error(result?.selection_error || t("notSelected"));
      applyState(result, action);
    }
    async function runMutation(operation, selects = false) {
      if (busy) return false;
      busy = true; epoch++; error = dismissedError = dismissedSelection = ""; selectionFailure = ""; pollError = false; renderStatus();
      try {
        await operation();
        return true;
      } catch (failure) { if (selects) selectionFailure = failure?.message || String(failure); setError(failure); return false; }
      finally { busy = false; renderStatus(); }
    }
    function mutate(action, data) { return runMutation(() => requestAction(action, data), action === "select"); }

    function startNew() {
      newDraft = true; dirty = true; name = newName(); nameDirty = false; error = ""; build(); nodes.name.focus?.();
    }
    async function begin() {
      return mutate("begin", newDraft || !draft() ? { name: name.trim() || newName(), new: true } : {});
    }
    async function save() {
      if (!name.trim()) { setError(t("requiredName")); return false; }
      const use = complete(draft());
      return runMutation(async () => {
        await requestAction("save", { name: name.trim() });
        if (use) {
          try { await requestAction("select", { id: profileId(draft()) }); }
          catch (failure) { throw new Error(t("savedNotSelected", { message: failure?.message || String(failure) })); }
        }
        api.notify?.(t(use ? "savedSelected" : "savedNotice"), "info");
      }, use);
    }
    async function upload(event) {
      const file = event.target?.files?.[0];
      event.target.value = "";
      if (!file) return false;
      if (file.size > MAX_UPLOAD) { setError(t("fileSize")); return false; }
      let contents;
      try { contents = await file.text(); } catch { setError(t("fileRead")); return false; }
      try { const parsed = JSON.parse(contents); if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error(); }
      catch { setError(t("fileJson")); return false; }
      return mutate("upload", { profile: contents });
    }
    async function downloadProfile(id) {
      try {
        const profile = await api.request("turret/profile/" + encodeURIComponent(id));
        const blob = new global.Blob([JSON.stringify(profile, null, 2) + "\n"], { type: "application/json" });
        const url = global.URL.createObjectURL(blob);
        const link = h("a", { href: url, download: String(profile.name || "turret").replace(/[^A-Za-z0-9_-]/g, "_") + ".json" });
        link.click();
        global.setTimeout(() => global.URL.revokeObjectURL(url), 1000);
        return true;
      } catch (failure) { setError(failure); return false; }
    }
    function show() {
      if (active) return;
      active = true; poll();
      timer = global.setInterval(poll, POLL_MS);
    }
    function hide() {
      active = false; epoch++;
      if (timer !== null) global.clearInterval(timer);
      timer = null;
    }
    api.onLanguage?.(build);
    api.onState?.(renderStatus);
    build();
    return { element, profileSelector, operationReference, show, hide, refresh: poll,
      isCalibrating: () => state?.session?.active === true, isDemo: () => state?.demo === true,
      setCalibrationVisible: () => {},
      setMicroscopeBusy: value => { microscopeBusy = Boolean(value); renderStatus(); },
      _test: { applyState, mutate, upload, downloadProfile, startNew, begin, save, state: () => state } };
  }

  return { create, i18n, logic: { OBJECTIVES, MAX_UPLOAD, position, legacy, count, complete, profileId, defaultName, translate } };
});
