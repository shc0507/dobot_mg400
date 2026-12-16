/* Human-recorded 5x rectangles. This editor sends no movement or autofocus. */
(function (root, factory) {
  const exported = factory(root);
  if (typeof module === "object" && module.exports) module.exports = exported;
  root.SampleSearchWindow = exported;
})(typeof window === "undefined" ? globalThis : window, function (root) {
  "use strict";
  const MAX_UPLOAD = 256 * 1024;
  const i18n = {
    en: {
      title: "5× Search Window", guide: "Record 2 opposite corners to define a rectangular search area. Keep Insert fixed.",
      stepA: "1. Select 5×. Use the XY arrows to reach one corner. Release the arrows and wait for the stage to stop.",
      stepB: "2. Record Corner A. Move to the diagonally opposite corner, then record Corner B.",
      stepC: "3. Review the rectangle and save the profile. Select it on Sample Search before starting.",
      recordA: "Record Corner A", recordB: "Record Corner B", cornerA: "Corner A", cornerB: "Corner B", clearCorner: "Clear corner",
      current: "Live encoder coordinates", unknown: "Unavailable", unrecorded: "Not recorded", name: "Profile name",
      new: "New profile", load: "Load profile", save: "Save changes", copy: "Save copy", upload: "Upload JSON", export: "Export JSON", delete: "Delete profile",
      saved: "Saved profiles", empty: "No saved profiles", select: "Select a profile to load", draft: "New draft", editing: "Editing saved profile", unsaved: "Unsaved changes",
      manage: "Save changes updates the loaded profile. Save copy creates a separate profile. Loading starts no movement.",
      preview: "Search rectangle", previewEmpty: "Record both corners at different X and Y coordinates.", bounds: "Bounds (rotations)",
      complete: "Rectangle ready", incomplete: "Record 2 diagonal corners", unavailable: "Window state is unavailable. Refresh before recording.",
      recordHelp: "Record reads the current encoder coordinates. It sends no movement, image capture, or autofocus.",
      wait: "Wait for the stage to stop and for fresh encoder readings.", busy: "Wait for the current operation to finish.",
      size: "Profile file must be 256 KiB or smaller.", file: "Select a valid JSON profile file.", nameError: "Enter a profile name.",
      clear: "Clear message", refresh: "Refresh profiles", renamed: "Profile name changed. Save to keep the change.",
    },
    zh: {
      title: "5× 搜索窗口", guide: "记录矩形的 2 个对角点，定义搜索区域。保持 Insert 不动。",
      stepA: "1. 选择 5×。用 XY 箭头移到一个角点。松开箭头，等待位移台停止。",
      stepB: "2. 记录角点 A。移到对角的另一个角点，再记录角点 B。",
      stepC: "3. 检查矩形并保存配置。开始搜索前，在样品搜索页选择此配置。",
      recordA: "记录角点 A", recordB: "记录角点 B", cornerA: "角点 A", cornerB: "角点 B", clearCorner: "清除角点",
      current: "实时编码器坐标", unknown: "不可用", unrecorded: "尚未记录", name: "配置名称",
      new: "新建配置", load: "加载配置", save: "保存修改", copy: "另存配置", upload: "上传 JSON", export: "导出 JSON", delete: "删除配置",
      saved: "已保存配置", empty: "没有已保存配置", select: "选择要加载的配置", draft: "新草稿", editing: "正在编辑已存配置", unsaved: "未保存修改",
      manage: "保存修改会更新已加载配置。另存配置会新建独立配置。加载配置不会移动设备。",
      preview: "搜索矩形", previewEmpty: "请记录 X 和 Y 坐标均不同的 2 个角点。", bounds: "范围（转）",
      complete: "矩形已就绪", incomplete: "请记录 2 个对角点", unavailable: "窗口状态不可用。请刷新后再记录。",
      recordHelp: "记录只读取当前编码器坐标，不会移动设备、采集图像或自动对焦。",
      wait: "等待位移台停止并收到新鲜编码器读数。", busy: "等待当前操作完成。",
      size: "配置文件不得超过 256 KiB。", file: "请选择有效的 JSON 配置文件。", nameError: "请输入配置名称。",
      clear: "清除消息", refresh: "刷新配置", renamed: "配置名称已修改。请保存。",
    },
  };
  const finite = value => typeof value === "number" && Number.isFinite(value);
  const number = value => finite(value) ? value.toFixed(4) : "—";
  const defaultName = (date = new Date()) => "5x Search Window " + [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"), String(date.getDate()).padStart(2, "0")].join("-");
  function rectangle(corners) {
    const a = corners?.a?.position_rotations, b = corners?.b?.position_rotations;
    if (![a?.x, a?.y, b?.x, b?.y].every(finite) || a.x === b.x || a.y === b.y) return null;
    return { x: [Math.min(a.x, b.x), Math.max(a.x, b.x)], y: [Math.min(a.y, b.y), Math.max(a.y, b.y)] };
  }
  function create({ api, environment = root, canRecord = () => true, isBusy = () => false, onChange = () => {} }) {
    let host, nodes = {}, state = null, available = false, visible = false, timer = null, pending = false, polling = false, generation = 0;
    let name = "", nameDirty = false, dataDirty = false, selected = "", error = "", signature = "";
    const h = (tag, props, ...children) => api.el(tag, props, ...children);
    const t = key => i18n[api.lang?.() || "en"]?.[key] || i18n.en[key] || key;
    const text = (node, value) => { if (node && node.textContent !== String(value)) node.textContent = String(value); };
    const busy = () => pending || isBusy();
    const button = (key, action, role = key, primary = false) => h("button", { type: "button", class: "ss-button" + (primary ? " ss-primary" : ""), text: t(key), "data-role": "ssw-" + role, onclick: action });
    const field = (key, node) => h("label", { class: "ss-field" }, h("span", { text: t(key) }), node);
    const selectedProfile = () => state?.profiles?.find(profile => profile.id === selected);
    const svg = (tag, attrs = {}, ...children) => {
      const node = environment.document?.createElementNS ? environment.document.createElementNS("http://www.w3.org/2000/svg", tag) : h(tag, {});
      for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
      node.append(...children); return node;
    };
    const label = (value, attrs) => { const node = svg("text", attrs); node.textContent = value; return node; };
    function build() {
      if (!host) return;
      nodes = {}; signature = "";
      nodes.message = h("div", { class: "ss-status ss-error ss-message-row", role: "alert", "data-role": "ssw-error" }, nodes.error = h("span"), button("clear", () => { error = ""; render(); }));
      nodes.current = h("div", { class: "ss-readings", "data-role": "ssw-current" });
      nodes.readiness = h("p", { class: "ss-muted", role: "status", "data-role": "ssw-readiness" });
      nodes.corner = {}; nodes.record = {}; nodes.clearCorner = {};
      const corners = ["a", "b"].map(slot => {
        nodes.corner[slot] = h("p", { class: "ssw-position", "data-role": "ssw-corner-" + slot });
        nodes.record[slot] = button(slot === "a" ? "recordA" : "recordB", () => command("corner", { slot }), "record-" + slot, true);
        nodes.clearCorner[slot] = button("clearCorner", () => command("corner-delete", { slot }), "clear-" + slot);
        return h("section", { class: "ssw-corner" }, h("h3", { text: t(slot === "a" ? "cornerA" : "cornerB") }), nodes.corner[slot], h("div", { class: "ss-row" }, nodes.record[slot], nodes.clearCorner[slot]));
      });
      nodes.preview = h("div", { class: "ssw-map", "data-role": "ssw-preview" });
      nodes.bounds = h("p", { class: "ss-muted", "data-role": "ssw-bounds" });
      nodes.name = h("input", { type: "text", maxlength: 120, value: name, "data-role": "ssw-name", oninput: event => { name = event.target.value; nameDirty = true; render(); } });
      nodes.new = button("new", () => command("new", {}));
      nodes.save = button("save", () => save(false), "save", true); nodes.copy = button("copy", () => save(true));
      nodes.draft = h("p", { class: "ss-muted", "data-role": "ssw-draft" });
      nodes.profiles = h("select", { "data-role": "ssw-profiles", onchange: event => { selected = event.target.value; render(); } });
      nodes.load = button("load", () => command("load", { id: selected }));
      nodes.export = button("export", download); nodes.delete = button("delete", () => command("delete", { id: selected }));
      nodes.refresh = button("refresh", refresh);
      nodes.upload = h("input", { type: "file", accept: "application/json,.json", "data-role": "ssw-upload", onchange: upload });
      host.replaceChildren(
        h("section", { class: "ss-card ss-stack", "data-role": "ssw-editor" }, h("h2", { text: t("title") }), h("p", { text: t("guide") }),
          h("ol", { class: "ssw-guide" }, ...["stepA", "stepB", "stepC"].map(key => h("li", { text: t(key).slice(3) }))), nodes.message,
          h("h3", { text: t("current") }), nodes.current, nodes.readiness, h("div", { class: "ssw-corners" }, ...corners), h("p", { class: "ss-muted", text: t("recordHelp") }),
          h("h3", { text: t("preview") }), nodes.preview, nodes.bounds),
        h("section", { class: "ss-card ss-stack" }, h("h2", { text: t("saved") }), nodes.draft, field("name", nodes.name), h("div", { class: "ss-row" }, nodes.new, nodes.save, nodes.copy), h("p", { class: "ss-muted", text: t("manage") }),
          field("saved", nodes.profiles), h("div", { class: "ss-row" }, nodes.load, nodes.export, nodes.delete, nodes.refresh),
          h("details", {}, h("summary", { text: t("upload") }), field("upload", nodes.upload)))
      );
      render();
    }
    function apply(value, reset = false) {
      const changed = state?.draft?.id !== value?.draft?.id;
      state = value; available = true;
      if (reset || changed || !name && !nameDirty) { name = state.draft?.name || state.default_name || defaultName(); nameDirty = dataDirty = false; if (nodes.name) nodes.name.value = name; }
      if (selected && !state.profiles?.some(profile => profile.id === selected)) selected = "";
      if (!selected) selected = state.draft?.id && state.profiles?.some(profile => profile.id === state.draft.id) ? state.draft.id : state.selected_id || state.profiles?.[0]?.id || "";
      render(); onChange(value);
    }
    async function refresh() {
      if (pending || polling) return;
      polling = true; const version = generation;
      try { const value = await api.request("windows/state"); if (version === generation) apply(value); }
      catch (failure) { if (version === generation) { available = false; error = failure.message; render(); } }
      finally { polling = false; }
    }
    async function command(action, body) {
      if (!available || busy() || action === "corner" && (!canRecord() || !state?.record_ready)) return;
      pending = true; error = ""; const version = ++generation; render();
      try {
        const value = await api.request("windows/" + action, body);
        if (version === generation) { const editing = ["corner", "corner-delete"].includes(action); apply(value, !editing); if (editing) dataDirty = true; }
      } catch (failure) { if (version === generation) error = failure.message; }
      finally { if (version === generation) pending = false; render(); }
    }
    function save(asNew) {
      if (!name.trim()) { error = t("nameError"); render(); return; }
      const body = { name: name.trim(), as_new: asNew };
      if (!asNew && state?.loaded_revision != null) body.expected_revision = state.loaded_revision;
      return command("save", body);
    }
    async function upload(event) {
      const file = event.target.files?.[0]; event.target.value = ""; if (!file) return;
      if (file.size > MAX_UPLOAD) { error = t("size"); render(); return; }
      let profile; try { profile = await file.text(); JSON.parse(profile); } catch { error = t("file"); render(); return; }
      return command("upload", { profile });
    }
    async function download() {
      const profile = selectedProfile(); if (!profile) return;
      try {
        const value = await api.request("windows/profile/" + encodeURIComponent(profile.id));
        const url = environment.URL.createObjectURL(new environment.Blob([JSON.stringify(value, null, 2) + "\n"], { type: "application/json" }));
        try { const link = h("a", { href: url, download: (profile.name || "search-window").replace(/[^a-zA-Z0-9_-]+/g, "-") + ".json" }); environment.document?.body?.append?.(link); link.click(); link.remove?.(); }
        finally { environment.URL.revokeObjectURL(url); }
      } catch (failure) { error = failure.message; render(); }
    }
    function renderPreview() {
      const corners = state?.draft?.corners, bounds = rectangle(corners);
      if (!bounds) { nodes.preview.replaceChildren(h("p", { class: "ss-empty", text: t("previewEmpty") })); text(nodes.bounds, ""); return; }
      const sx = bounds.x[1] - bounds.x[0], sy = bounds.y[1] - bounds.y[0], scale = Math.min(430 / sx, 220 / sy), w = sx * scale, height = sy * scale;
      const x0 = (520 - w) / 2, y0 = (300 - height) / 2;
      const project = p => [x0 + (p.x - bounds.x[0]) * scale, y0 + (bounds.y[1] - p.y) * scale];
      const items = [svg("rect", { x: x0, y: y0, width: w, height, class: "ssw-rectangle" })];
      for (const slot of ["a", "b"]) { const [x, y] = project(corners[slot].position_rotations); items.push(svg("circle", { cx: x, cy: y, r: 6, class: "ssw-point" }), label(slot.toUpperCase(), { x: x + 10, y: y - 10, class: "ssw-label" })); }
      const p = state?.current_position;
      if ([p?.x, p?.y].every(finite) && p.x >= bounds.x[0] && p.x <= bounds.x[1] && p.y >= bounds.y[0] && p.y <= bounds.y[1]) { const [x, y] = project(p); items.push(svg("circle", { cx: x, cy: y, r: 4, class: "ssw-current-point" })); }
      items.push(label("X · rot →", { x: 500, y: 292, "text-anchor": "end", class: "ssw-label" }), label("Y · rot ↑", { x: 10, y: 18, class: "ssw-label" }));
      nodes.preview.replaceChildren(svg("svg", { viewBox: "0 0 520 300", role: "img", "aria-label": t("preview") }, ...items));
      text(nodes.bounds, `${t("bounds")} · X ${number(bounds.x[0])} → ${number(bounds.x[1])} · Y ${number(bounds.y[0])} → ${number(bounds.y[1])}`);
    }
    function render() {
      if (!nodes.current) return;
      const working = busy(), bounds = rectangle(state?.draft?.corners);
      nodes.message.hidden = !error; text(nodes.error, error);
      nodes.current.replaceChildren(...["x", "y", "insert"].map(axis => h("div", { class: "ss-reading" }, h("span", { class: "ss-muted", text: axis === "insert" ? "Insert" : axis.toUpperCase() }), h("strong", { text: number(available ? state?.current_position?.[axis] : null) }), h("small", { text: "rot" }))));
      text(nodes.readiness, !available ? t("unavailable") : working ? t("busy") : state?.record_ready && canRecord() ? t(bounds ? "complete" : "incomplete") : state?.record_message || t("wait"));
      for (const slot of ["a", "b"]) {
        const p = state?.draft?.corners?.[slot]?.position_rotations;
        text(nodes.corner[slot], p ? `X ${number(p.x)} / Y ${number(p.y)} rot` : t("unrecorded"));
        nodes.record[slot].disabled = !available || working || !canRecord() || !state?.record_ready;
        nodes.clearCorner[slot].disabled = !available || working || !p;
      }
      for (const node of [nodes.name, nodes.new, nodes.save, nodes.copy, nodes.upload, nodes.profiles, nodes.refresh]) node.disabled = !available || working;
      nodes.refresh.disabled = working;
      for (const node of [nodes.load, nodes.delete, nodes.export]) node.disabled = !available || working || !selectedProfile();
      text(nodes.draft, t(state?.loaded_revision != null ? "editing" : "draft") + (nameDirty || dataDirty ? " · " + t("unsaved") : ""));
      const key = JSON.stringify(state?.profiles || []);
      if (signature !== key) { signature = key; nodes.profiles.replaceChildren(h("option", { value: "", text: t(state?.profiles?.length ? "select" : "empty") }), ...(state?.profiles || []).map(profile => h("option", { value: profile.id, text: profile.name + (profile.complete ? "" : " · " + t("incomplete")) }))); }
      nodes.profiles.value = selected;
      renderPreview();
    }
    return {
      mount(node) { host = node; build(); }, refresh, rebuild: build, update: render,
      async show() { visible = true; await refresh(); if (visible && !timer) timer = environment.setInterval(() => { if (!environment.document?.hidden) refresh(); }, 1000); },
      hide() { visible = false; ++generation; pending = false; environment.clearInterval(timer); timer = null; },
      _test: { apply, command, state: () => state },
    };
  }
  return { create, i18n, logic: { rectangle, defaultName, MAX_UPLOAD } };
});
