/* Operation image profiles. Uploads and profile edits do not operate equipment. */
(function (root, factory) {
  const exported = factory(root);
  if (typeof module === "object" && module.exports) module.exports = exported;
  root.SampleSearchProfiles = exported;
})(typeof window === "undefined" ? globalThis : window, function (root) {
  "use strict";
  const LENSES = ["5x", "20x", "50x"], MAX_BYTES = 20 * 1024 * 1024, MAX_PIXELS = 40_000_000;
  const copy = value => JSON.parse(JSON.stringify(value));
  const defaultName = (date = new Date()) => "Search Images " + [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"), String(date.getDate()).padStart(2, "0")].join("-");
  const safeURL = value => typeof value === "string" && value.startsWith("/") && !value.startsWith("//") && !/[\r\n\\]/.test(value) ? value : null;
  function imagePoint(event, box, width, height) {
    if (![event?.clientX, event?.clientY, box?.left, box?.top, box?.width, box?.height, width, height].every(Number.isFinite) || Math.min(box.width, box.height, width, height) <= 0) return null;
    const scale = Math.min(box.width / width, box.height / height);
    const x = (event.clientX - box.left - (box.width - width * scale) / 2) / scale;
    const y = (event.clientY - box.top - (box.height - height * scale) / 2) / scale;
    return x >= 0 && y >= 0 && x < width && y < height ? [x, y] : null;
  }
  const i18n = {
    en: { title: "Search image profiles", help: "Group the same target at 5×, 20×, and 50×. The current scan uses 5×.", profile: "Saved profile", none: "Choose a profile", name: "Profile name", new: "New profile", load: "Load profile", save: "Save changes", copy: "Save copy", delete: "Delete profile", refresh: "Refresh profiles", upload: "Upload image", replace: "Replace image", remove: "Remove image", empty: "No image", required: "Required for 5× search", later: "Saved for later refinement", saved: "Saved", draft: "New draft", dirty: "Unsaved changes — save before starting", stale: "This profile changed elsewhere. Load it again before saving.", loaded: "Loaded for search", missing: "Upload a 5× image to use this profile for search.", clear: "Clear message", fileError: "Select a PNG or JPEG image up to 20 MiB.", decodeError: "The image cannot be opened.", sizeError: "The image exceeds 40,000,000 pixels.", nameError: "Enter a profile name.", deleteConfirm: "Delete this search image profile?", dimensions: "px" },
    zh: { title: "搜索图像配置", help: "将同一目标的 5×、20× 和 50× 图像存入一个配置。当前扫描使用 5×。", profile: "已存配置", none: "选择配置", name: "配置名称", new: "新建配置", load: "加载配置", save: "保存修改", copy: "保存副本", delete: "删除配置", refresh: "刷新配置", upload: "上传图像", replace: "替换图像", remove: "移除图像", empty: "无图像", required: "5× 搜索必需", later: "保存供后续精定位", saved: "已保存", draft: "新草稿", dirty: "修改未保存，请先保存再搜索", stale: "此配置已在其他页面修改。请重新加载后保存。", loaded: "已加载用于搜索", missing: "请上传 5× 图像后使用此配置搜索。", clear: "清除消息", fileError: "请选择不超过 20 MiB 的 PNG 或 JPEG 图像。", decodeError: "无法打开图像。", sizeError: "图像不能超过 40,000,000 像素。", nameError: "请输入配置名称。", deleteConfirm: "删除此搜索图像配置？", dimensions: "px" }
  };
  Object.assign(i18n.en, { help: "Save the same target at 5×, 20×, and 50×. Click each image to mark the point that should end at the center of the microscope view.", required: "Used for 5× search", refinement: "Used for 20× search after 5×", finalRefinement: "Used for 50× search after 20×", markCenter: "Mark target center", center: "Target center", resetCenter: "Use image center" });
  Object.assign(i18n.zh, { help: "保存同一目标的 5×、20× 和 50× 图像。点击图像，标记搜索后需要移到显微镜视野中心的点。", required: "用于 5× 搜索", refinement: "5× 完成后用于 20× 搜索", finalRefinement: "20× 完成后用于 50× 搜索", markCenter: "标记目标中心", center: "目标中心", resetCenter: "使用图像中心" });
  function create({ api, environment = root, isBusy = () => false, onChange = () => {} }) {
    let host, nodes = {}, sets = [], selected = "", active = "", draft = null, uploads = {}, anchors = {}, removed = new Set(), busy = false, dirty = false, error = "", generation = 0, imageGeneration = 0, unfinishedCopy = false;
    const h = (tag, props, ...children) => api.el(tag, props, ...children);
    const t = key => i18n[api.lang?.() || "en"]?.[key] || i18n.en[key] || key;
    const locked = () => busy || isBusy();
    const saved = id => sets.find(value => value.id === id);
    const notify = () => onChange({ sets: copy(sets), selected: active, dirty, busy });
    const button = (key, action) => h("button", { type: "button", class: "ss-button" + (key === "save" ? " ss-primary" : ""), "data-role": "ssp-" + key, text: t(key), onclick: action });
    const field = (key, node) => h("label", { class: "ss-field" }, h("span", { text: t(key) }), node);
    const svg = (tag, props = {}, ...children) => {
      const node = environment.document?.createElementNS ? environment.document.createElementNS("http://www.w3.org/2000/svg", tag) : h(tag, {});
      for (const [key, value] of Object.entries(props)) node.setAttribute(key, value);
      node.append(...children); return node;
    };
    function setDraft(value) { ++imageGeneration; draft = value ? copy(value) : { id: null, name: defaultName(), lenses: {} }; uploads = {}; anchors = {}; removed = new Set(); dirty = !value; unfinishedCopy = false; active = value?.id || ""; error = ""; }
    const discardDraft = () => !dirty || !draft?.id && !Object.keys(uploads).length && !removed.size && draft?.name === defaultName() || Boolean(environment.confirm?.(api.lang?.() === "zh" ? "放弃未保存的修改？" : "Discard unsaved changes?"));
    function newProfile() { if (locked() || !discardDraft()) return; selected = ""; setDraft(null); build(); notify(); }
    async function refresh() {
      if (busy) return;
      const version = ++generation;
      try {
        const value = await api.request("search-profiles");
        if (version !== generation) return;
        sets = Array.isArray(value.sets) ? value.sets : [];
        if (active && !saved(active)) { active = ""; if (draft?.id && !dirty) draft = null; }
        if (selected && !saved(selected)) selected = "";
        if (!draft && sets.length) { selected = sets[0].id; setDraft(sets[0]); }
        if (draft?.id && !dirty && saved(draft.id)) draft = copy(saved(draft.id));
        render(); notify();
      } catch (failure) { if (version === generation) { error = failure.message; render(); } }
    }
    async function load() {
      if (locked() || !selected || !discardDraft()) return;
      await refresh();
      const value = saved(selected); if (!value) return;
      setDraft(value); build(); notify();
    }
    async function imageFile(lens, file) {
      if (!file || locked() || !draft) return;
      if (!["image/png", "image/jpeg"].includes(file.type) || file.size > MAX_BYTES || file.size < 1) { error = t("fileError"); render(); return; }
      const version = ++imageGeneration;
      busy = true; render(); notify();
      try {
        const url = await new Promise((resolve, reject) => { const reader = new environment.FileReader(); reader.onload = () => resolve(reader.result); reader.onerror = () => reject(new Error(t("decodeError"))); reader.readAsDataURL(file); });
        const size = await new Promise((resolve, reject) => { const image = new environment.Image(); image.onload = () => resolve([image.naturalWidth, image.naturalHeight]); image.onerror = () => reject(new Error(t("decodeError"))); image.src = url; });
        if (size[0] < 1 || size[1] < 1 || size[0] * size[1] > MAX_PIXELS) throw new Error(t("sizeError"));
        if (version !== imageGeneration) return;
        uploads[lens] = { url, data: url.split(",")[1], width: size[0], height: size[1] };
        anchors[lens] = [size[0] / 2, size[1] / 2];
        removed.delete(lens); dirty = true; error = "";
      } catch (failure) { if (version === imageGeneration) error = failure.message; }
      finally { busy = false; render(); notify(); }
    }
    const lensImage = lens => removed.has(lens) ? null : uploads[lens] || draft?.lenses?.[lens];
    const lensAnchor = lens => { const image = lensImage(lens); return anchors[lens] || image?.anchor || [image?.width / 2, image?.height / 2]; };
    function setAnchor(lens, point) {
      const image = lensImage(lens);
      if (locked() || !image || !Array.isArray(point) || point.length !== 2 || !point.every(Number.isFinite) || point[0] < 0 || point[1] < 0 || point[0] >= image.width || point[1] >= image.height) return;
      anchors[lens] = point.slice(); dirty = true; render(); notify();
    }
    function removeImage(lens) { if (locked() || !draft) return; delete uploads[lens]; delete anchors[lens]; removed.add(lens); dirty = true; render(); notify(); }
    function remember(value) { const index = sets.findIndex(item => item.id === value.id); if (index < 0) sets.unshift(value); else sets[index] = value; active = selected = value.id; }
    async function save(asCopy = false) {
      if (locked() || !draft) return;
      if (!draft.name.trim()) { error = t("nameError"); render(); return; }
      if (draft.id && saved(draft.id)?.revision !== draft.revision) { error = t("stale"); render(); return; }
      busy = true; error = ""; render(); notify();
      try {
        let value = draft.id ? copy(saved(draft.id)) : (await api.request("search-profiles/create", { name: draft.name })).set;
        if (draft.id && asCopy && !unfinishedCopy) { value = (await api.request("search-profiles/copy", { id: draft.id, expected_revision: draft.revision, name: draft.name + " copy" })).set; unfinishedCopy = true; }
        remember(value); draft.id = value.id; draft.revision = value.revision;
        if (asCopy) draft.name = value.name;
        if (value.name !== draft.name && !asCopy) value = (await api.request("search-profiles/update", { id: value.id, expected_revision: value.revision, name: draft.name })).set;
        remember(value); draft.revision = value.revision;
        for (const lens of LENSES) {
          if (!uploads[lens] && !anchors[lens] && !(removed.has(lens) && value.lenses?.[lens])) continue;
          const change = removed.has(lens) ? { remove_image: true } : { ...(uploads[lens] ? { image_base64: uploads[lens].data } : {}), ...(anchors[lens] ? { anchor: anchors[lens] } : {}) };
          value = (await api.request("search-profiles/update", { id: value.id, expected_revision: value.revision, objective: lens, ...change })).set;
          remember(value); draft.revision = value.revision; draft.lenses = copy(value.lenses); delete uploads[lens]; delete anchors[lens]; removed.delete(lens);
        }
        setDraft(value); remember(value);
      } catch (failure) { error = failure.message; }
      finally { busy = false; build(); notify(); }
    }
    async function remove() {
      if (locked() || !draft?.id) return;
      if (environment.confirm && !environment.confirm(t("deleteConfirm") + "\n" + draft.name)) return;
      busy = true; render(); notify();
      try {
        await api.request("search-profiles/delete", { id: draft.id, expected_revision: draft.revision });
        sets = sets.filter(value => value.id !== draft.id); selected = active = ""; setDraft(null);
      } catch (failure) { error = failure.message; }
      finally { busy = false; build(); notify(); }
    }
    function build() {
      if (!host) return;
      nodes = {};
      nodes.select = h("select", { "data-role": "ssp-select", onchange: event => { selected = event.target.value; render(); } });
      nodes.name = h("input", { type: "text", maxlength: 120, value: draft?.name || "", "data-role": "ssp-name", oninput: event => { if (!draft) return; draft.name = event.target.value; dirty = true; render(); notify(); } });
      for (const [key, action] of Object.entries({ new: newProfile, load, save: () => save(), copy: () => save(true), delete: remove, refresh })) nodes[key] = button(key, action);
      nodes.status = h("p", { class: "ss-muted", role: "status", "data-role": "ssp-status" });
      nodes.error = h("div", { class: "ss-status ss-error ss-message-row", role: "alert", "data-role": "ssp-error" }, nodes.errorText = h("span"), button("clear", () => { error = ""; render(); }));
      nodes.lenses = {};
      const cards = LENSES.map(lens => {
        const row = nodes.lenses[lens] = {};
        row.image = h("img", { class: "ssp-image", alt: lens + " search image", onerror: () => { row.image.hidden = true; row.empty.hidden = false; } });
        row.empty = h("p", { class: "ss-muted", text: t("empty") });
        row.overlay = svg("svg", { class: "ssp-anchor-overlay", "aria-hidden": "true" });
        row.preview = h("button", { type: "button", class: "ssp-image-preview", "data-role": "ssp-mark-" + lens, "aria-label": lens + " · " + t("markCenter"), onclick: event => { const image = lensImage(lens); if (!image) return; const point = imagePoint(event, row.preview.getBoundingClientRect?.(), image.width, image.height); if (point) setAnchor(lens, point); } }, row.image, row.empty, row.overlay);
        row.center = h("span", { class: "ss-muted", "data-role": "ssp-center-" + lens });
        row.reset = h("button", { type: "button", class: "ss-button", text: t("resetCenter"), "data-role": "ssp-center-reset-" + lens, onclick: () => { const image = lensImage(lens); if (image) setAnchor(lens, [image.width / 2, image.height / 2]); } });
        row.dimensions = h("span", { class: "ss-muted" });
        row.upload = h("input", { type: "file", accept: "image/png,image/jpeg", "data-role": "ssp-upload-" + lens, onchange: event => imageFile(lens, event.target.files?.[0]) });
        row.remove = h("button", { type: "button", class: "ss-button", text: t("remove"), "data-role": "ssp-remove-" + lens, onclick: () => removeImage(lens) });
        return h("article", { class: "ssp-image-card", "data-role": "ssp-image-" + lens }, h("div", { class: "ss-toolbar-inline" }, h("strong", { text: lens.replace("x", "×") }), row.dimensions), row.preview, row.center, h("small", { class: "ss-muted", text: t(lens === "5x" ? "required" : lens === "20x" ? "refinement" : "finalRefinement") }), field("upload", row.upload), h("div", { class: "ss-row" }, row.reset, row.remove));
      });
      host.replaceChildren(h("section", { class: "ss-card ssp-card" }, h("div", { class: "ss-toolbar-inline" }, h("h2", { text: t("title") }), nodes.new), h("p", { class: "ss-muted", text: t("help") }), h("div", { class: "ssp-picker" }, field("profile", nodes.select), h("div", { class: "ss-row" }, nodes.load, nodes.refresh)), field("name", nodes.name), h("div", { class: "ssp-images" }, ...cards), h("div", { class: "ss-row" }, nodes.save, nodes.copy, nodes.delete), nodes.status, nodes.error));
      render();
    }
    function render() {
      if (!host) return;
      const currentOptions = JSON.stringify(sets.map(value => [value.id, value.name]));
      if (nodes.options !== currentOptions) { nodes.options = currentOptions; nodes.select.replaceChildren(h("option", { value: "", text: t("none") }), ...sets.map(value => h("option", { value: value.id, text: value.name }))); }
      nodes.select.value = selected;
      nodes.select.disabled = nodes.new.disabled = nodes.refresh.disabled = locked();
      nodes.load.disabled = locked() || !selected;
      nodes.name.disabled = locked() || !draft;
      nodes.save.disabled = locked() || !draft || !draft.name.trim() || !dirty;
      nodes.copy.disabled = locked() || !draft || !draft.name.trim();
      nodes.delete.disabled = locked() || !draft?.id;
      nodes.error.hidden = !error; nodes.errorText.textContent = error;
      const stale = draft?.id && saved(draft.id)?.revision !== draft.revision;
      nodes.status.textContent = stale ? t("stale") : dirty ? t("dirty") : draft?.id ? `${t("loaded")}: ${draft.name}` + (draft.lenses?.["5x"] ? "" : " · " + t("missing")) : t("draft");
      for (const lens of LENSES) {
        const row = nodes.lenses[lens], image = lensImage(lens), url = uploads[lens]?.url || safeURL(image?.image_url);
        row.image.hidden = !url; row.empty.hidden = Boolean(url);
        if (url && row.image.getAttribute("src") !== url) row.image.setAttribute("src", url);
        if (!url) row.image.removeAttribute?.("src");
        row.dimensions.textContent = image ? `${image.width} × ${image.height} px` : "";
        row.preview.disabled = row.reset.disabled = locked() || !image;
        row.overlay.replaceChildren(); row.overlay.hidden = !image;
        row.center.textContent = "";
        if (image) {
          const [x, y] = lensAnchor(lens), radius = Math.min(image.width, image.height) * .025;
          row.overlay.setAttribute("viewBox", `0 0 ${image.width} ${image.height}`);
          row.overlay.append(svg("circle", { cx: x, cy: y, r: radius }), svg("path", { d: `M ${x - radius * 1.6} ${y} H ${x + radius * 1.6} M ${x} ${y - radius * 1.6} V ${y + radius * 1.6}` }));
          row.center.textContent = `${t("center")}: ${x.toFixed(1)} / ${y.toFixed(1)} px`;
        }
        row.upload.disabled = locked() || !draft; row.remove.disabled = locked() || !image;
      }
    }
    return { mount(node) { host = node; if (!draft) setDraft(null); build(); }, show: refresh, hide() { ++generation; }, update: render, rebuild: build, dirty: () => dirty, busy: () => busy,
      _test: { newProfile, load, refresh, imageFile, setAnchor, lensAnchor, removeImage, save, remove, draft: () => draft, selected: () => active, sets: () => sets } };
  }
  return { create, i18n, logic: { defaultName, safeURL, imagePoint, MAX_BYTES, MAX_PIXELS } };
});
