/* Calibration Test Images and image-only matching. No device commands. */
(function (root, factory) {
  const exported = factory(root);
  if (typeof module === "object" && module.exports) module.exports = exported;
  root.SampleSearchMatching = exported;
})(typeof window === "undefined" ? globalThis : window, function (root) {
  "use strict";
  const LENSES = ["5x", "20x", "50x"], MAX_IMAGE_BYTES = 20 * 1024 * 1024, MAX_IMAGE_PIXELS = 40_000_000;
  const CONFIDENCE_KEY = "ai-chemistry.sample-search.match-confidence-v1";
  const validThreshold = value => value !== "" && Number.isFinite(Number(value)) && Number(value) >= 0 && Number(value) <= 100;
  const i18n = {
    en: {
      threshold: "Acceptance threshold (0–100)", thresholdHelp: "Default 60. Lower values accept weaker evidence. Change this value, then select Test matching to calculate a new result.", thresholdInvalid: "Enter an acceptance threshold from 0 to 100.", thresholdChanged: "Threshold changed. Select Test matching to evaluate it. The result below still uses its saved threshold.", confidence: "Confidence score", confidenceHelp: "A combined matching-quality score, not a probability that the target is correct. Image geometry checks still apply.", accepted: "Meets threshold", belowThreshold: "Below threshold", low_confidence: "Below threshold", savedThreshold: "Result threshold", factors: "Score breakdown", agreement: "Consistent matches", support: "Number of supporting points", accuracy: "Geometric accuracy", spread: "Feature spread", weight: "weight", confidenceUnknown: "This report has no confidence score.",
      references: "Test Images", matching: "Test matching", set: "Test image set", name: "Set name", chip: "Chip ID (optional)", clear: "Clear message",
      newSet: "New test image set", save: "Save changes", remove: "Delete test image set", reload: "Reload test image set", none: "No saved test image sets", saved: "Saved", unsaved: "Unsaved changes", saving: "Saving…", revision: "Revision",
      deleteConfirm: "Delete this test image set and all its images?", discardConfirm: "Discard unsaved changes to this test image set?", nameError: "Enter a test image set name.",
      objective: "Objective", upload: "Upload test image", uploadTest: "Upload test image", fileHelp: "PNG or JPEG, up to 20 MiB.", fileError: "Select a PNG or JPEG image up to 20 MiB.", decodeError: "The image cannot be opened.",
      pixelLimit: "Image must contain at most 40,000,000 pixels.",
      referenceEmpty: "Upload a test image for this objective.", testEmpty: "Upload a test image or capture a microscope image.", anchor: "Anchor", roi: "Match region", exclusion: "Exclude region", clearExclusions: "Clear exclusions", fullImage: "Use full image",
      editHelp: "Click to place the anchor. Select Match region or Exclude region, then drag a rectangle. Coordinates use raw-image pixels.", anchorX: "Anchor X (px)", anchorY: "Anchor Y (px)", left: "Left (px)", top: "Top (px)", width: "Width (px)", height: "Height (px)",
      geometryError: "Keep the anchor inside the match region and outside excluded regions. Keep all rectangles inside the image with positive width and height. Use at most 32 excluded regions.", exclusions: "Excluded regions", noExclusions: "No excluded regions.", removeRegion: "Remove", imageMissing: "Image unavailable.",
      independent: "Each objective has its own test image, anchor, match region, and exclusions. Save changes to make them available for matching.",
      matchHelp: "Load a saved reference, then upload or capture a test image. Matching does not move equipment or verify the chip's physical position.", capture: "Capture microscope image", captureHelp: "Capture uses the current microscope objective. It does not run autofocus.",
      latestNone: "No captured raw frame is available.", lensMismatch: "The captured image uses a different objective. Select the matching objective and capture again.", selectedFrame: "Selected test image", uploaded: "Uploaded image", captured: "Captured raw frame", unknown: "Unavailable",
      start: "Test matching", cancel: "Cancel matching", idle: "Ready", running: "Matching…", complete: "Complete", failed: "Failed", cancelled: "Cancelled", noResult: "Run a test to inspect the result.",
      matched: "Matched", ambiguous: "Ambiguous", no_match: "No match", result: "Matching result", candidate: "Candidate", candidateHelp: "Candidate overlays are evidence for inspection. An ambiguous result remains ambiguous when a candidate is selected.",
      rotation: "Rotation (°)", scale: "Scale", inliers: "Inliers", error: "Reprojection error (px)", target: "Target anchor (px)", export: "Export result", rawJSON: "Result JSON", reference: "Reference", testImage: "Test image",
      points: "Correspondences", overlayHelp: "Yellow: anchor and matched region. Blue: match region. Red: excluded regions. Numbered dots pair corresponding features.", pendingCapture: "Waiting for a new microscope image…", refresh: "Refresh test images", stale: "The saved set changed. Reload it to discard these edits and use the saved version.",
      savedSets: "Saved test image sets", drafts: "Unsaved drafts", edit: "Load / Edit", resume: "Continue editing", discard: "Remove draft", draftHelp: "Drafts exist only in this page. They are unavailable in Test matching.",
      editorEmpty: "Load a saved set or create a new test image set.", noImages: "No images", load: "Load reference", loadFirst: "Select a saved set and objective, then click Load reference.", loaded: "Loaded saved reference", referenceChanged: "The loaded reference changed or was deleted. Load a saved reference again.",
      savedImageMissing: "This saved set has no image for the selected objective.", captureFailed: "The microscope image was not captured. Check acquisition status and try again.", captureInvalid: "The new capture has no usable image. Capture again.", previousResult: "Previous result (earlier inputs)", exportPrevious: "Export previous result", editor: "Test image editor", updated: "Updated",
    },
    zh: {
      threshold: "接受阈值（0–100）", thresholdHelp: "默认 60。降低阈值会接受较弱的证据。修改后点击测试匹配，重新计算结果。", thresholdInvalid: "请输入 0 到 100 的接受阈值。", thresholdChanged: "阈值已修改。点击测试匹配才能重算。下方结果仍使用已存阈值。", confidence: "置信分数", confidenceHelp: "这是综合匹配质量分数，不是目标正确的概率。图像几何检查仍适用。", accepted: "达到阈值", belowThreshold: "低于阈值", low_confidence: "低于阈值", savedThreshold: "结果阈值", factors: "分数明细", agreement: "一致匹配比例", support: "支持点数量", accuracy: "几何精度", spread: "特征分布", weight: "权重", confidenceUnknown: "此报告没有置信分数。",
      references: "测试图像", matching: "匹配测试", set: "测试图像集", name: "测试图像集名称", chip: "芯片 ID（可选）", clear: "清除消息",
      newSet: "新建测试图像集", save: "保存修改", remove: "删除测试图像集", reload: "重新加载已存测试图像集", none: "没有已存测试图像集", saved: "已保存", unsaved: "未保存", saving: "保存中…", revision: "版本",
      deleteConfirm: "删除此测试图像集及其全部图像？", discardConfirm: "放弃此测试图像集的未存修改？", nameError: "请输入测试图像集名称。",
      objective: "物镜", upload: "上传测试图像", uploadTest: "上传测试图像", fileHelp: "PNG 或 JPEG，最大 20 MiB。", fileError: "请选择不超过 20 MiB 的 PNG 或 JPEG 图像。", decodeError: "无法打开图像。",
      pixelLimit: "图像不得超过 40,000,000 像素。",
      referenceEmpty: "请上传此物镜的测试图像。", testEmpty: "上传测试图像，或采集显微镜图像。", anchor: "锚点", roi: "匹配区域", exclusion: "排除区域", clearExclusions: "清除排除区域", fullImage: "使用整张图像",
      editHelp: "点击设置锚点。选择匹配区域或排除区域后，拖动绘制矩形。坐标单位为原始图像像素。", anchorX: "锚点 X（px）", anchorY: "锚点 Y（px）", left: "左边界（px）", top: "上边界（px）", width: "宽度（px）", height: "高度（px）",
      geometryError: "锚点必须在匹配区域内，且不能在排除区域内。矩形必须在图像内，宽度和高度必须为正值。排除区域最多 32 个。", exclusions: "排除区域", noExclusions: "没有排除区域。", removeRegion: "移除", imageMissing: "图像不可用。",
      independent: "各物镜分别保存测试图像、锚点、匹配区域和排除区域。保存后才能加载修改内容进行匹配。",
      matchHelp: "加载已存参考图像，再上传或采集测试图像。匹配不移动设备，也不能确认芯片的实际位置。", capture: "采集显微镜图像", captureHelp: "采集使用显微镜当前物镜，不运行自动对焦。",
      latestNone: "没有已采集的原始图像。", lensMismatch: "已采集图像的物镜不同。请选择对应物镜，再重新采集。", selectedFrame: "所选测试图像", uploaded: "上传图像", captured: "已采集原始图像", unknown: "不可用",
      start: "测试匹配", cancel: "取消匹配", idle: "就绪", running: "匹配中…", complete: "已完成", failed: "失败", cancelled: "已取消", noResult: "运行测试后查看结果。",
      matched: "已匹配", ambiguous: "结果不确定", no_match: "未匹配", result: "匹配结果", candidate: "候选", candidateHelp: "可选择候选查看图像证据。选择候选不会改变不确定的结果。",
      rotation: "旋转（°）", scale: "缩放", inliers: "内点", error: "重投影误差（px）", target: "目标锚点（px）", export: "导出结果", rawJSON: "结果 JSON", reference: "参考图像", testImage: "测试图像",
      points: "对应特征点", overlayHelp: "黄色：锚点和匹配区域。蓝色：参考匹配区域。红色：排除区域。相同编号表示对应特征点。", pendingCapture: "等待新的显微镜图像…", refresh: "刷新测试图像集", stale: "已存测试图像集已更改。重新加载会放弃当前修改，并使用已存版本。",
      savedSets: "已存测试图像集", drafts: "未存草稿", edit: "加载 / 编辑", resume: "继续编辑", discard: "移除草稿", draftHelp: "草稿仅保留在当前页面，不能用于匹配测试。",
      editorEmpty: "请加载已存测试图像集，或新建测试图像集。", noImages: "没有图像", load: "加载参考图像", loadFirst: "选择已存测试图像集和物镜，再点击加载参考图像。", loaded: "已加载参考图像", referenceChanged: "已加载的测试图像集已更改或删除。请重新加载已存参考图像。",
      savedImageMissing: "此测试图像集没有所选物镜的图像。", captureFailed: "未采集到显微镜图像。请检查采集状态后重试。", captureInvalid: "新采集记录没有可用图像。请重新采集。", previousResult: "上次结果（较早的输入）", exportPrevious: "导出上次结果", editor: "测试图像编辑", updated: "更新时间",
    },
  };
  const copy = value => JSON.parse(JSON.stringify(value));
  const defaultName = (date = new Date()) => "Test Images " + [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"), String(date.getDate()).padStart(2, "0")].join("-");
  const finite = value => value !== "" && value !== null && value !== undefined && Number.isFinite(Number(value));
  const pointValid = (point, image) => Array.isArray(point) && point.length === 2 && point.every(finite) && point[0] >= 0 && point[1] >= 0 && point[0] < image?.width && point[1] < image?.height;
  const rectValid = (rect, image) => Array.isArray(rect) && rect.length === 4 && rect.every(finite) && rect[0] >= 0 && rect[1] >= 0 && rect[2] > 0 && rect[3] > 0 && Number(rect[0]) + Number(rect[2]) <= image?.width && Number(rect[1]) + Number(rect[3]) <= image?.height;
  const inside = (point, rect) => Number(point[0]) >= Number(rect[0]) && Number(point[1]) >= Number(rect[1]) && Number(point[0]) < Number(rect[0]) + Number(rect[2]) && Number(point[1]) < Number(rect[1]) + Number(rect[3]);
  const lensValid = lens => Boolean(lens && pointValid(lens.anchor, lens) && rectValid(lens.roi, lens) && inside(lens.anchor, lens.roi) && (lens.exclusions || []).length <= 32 && (lens.exclusions || []).every(rect => rectValid(rect, lens) && !inside(lens.anchor, rect)));
  const rectBetween = (a, b) => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.abs(a[0] - b[0]), Math.abs(a[1] - b[1])].map(value => Math.round(value * 100) / 100);
  function imagePoint(event, bounds, image) {
    if (!(bounds.width > 0 && bounds.height > 0 && image?.width > 0 && image?.height > 0)) return null;
    return [Math.max(0, Math.min(image.width - .01, (event.clientX - bounds.left) / bounds.width * image.width)), Math.max(0, Math.min(image.height - .01, (event.clientY - bounds.top) / bounds.height * image.height))].map(value => Math.round(value * 100) / 100);
  }
  const safeURL = value => typeof value === "string" && (value.startsWith("/") && !value.startsWith("//") && !/[\\\x00-\x20]/.test(value) || /^data:image\/(png|jpeg);base64,[A-Za-z0-9+/=]+$/.test(value)) ? value : null;
  const fmt = value => typeof value === "number" && Number.isFinite(value) ? Number(value.toFixed(3)).toString() : "—";
  const time = value => typeof value === "number" && Number.isFinite(value) ? new Date(value * 1000).toISOString() : typeof value === "string" ? value : "—";
  function draftOf(set) { return { set: copy(set), metadata: false, dirty: new Set(), uploads: {}, conflict: false }; }
  function lensPayload(draft, objective) {
    const lens = draft.set.lenses[objective];
    return { id: draft.set.id, expected_revision: draft.set.revision, objective, anchor: lens.anchor.map(Number), roi: lens.roi.map(Number), exclusions: lens.exclusions.map(rect => rect.map(Number)), ...(draft.uploads[objective] ? { image_base64: draft.uploads[objective] } : {}) };
  }
  function create({ api, environment = root, captureCurrent, canCapture = () => false }) {
    let host, nodes = {}, sets = [], drafts = new Map(), selected = "", objective = "5x", section = "references", mode = "anchor", error = "";
    let state = null, matching = { operation: { status: "idle" } }, source = null, snapshot = null, candidate = 0, pendingCapture = null;
    let matchSelected = "", matchObjective = "5x", loadedReference = null, referenceNotice = "", activeJob = null, previousResult = null;
    let visible = false, busy = false, polling = false, timer = null, generation = 0, referenceGeneration = 0, refreshQueued = false, newIndex = 0, renderSignature = "", dismissedStatus = "";
    let confidenceThreshold = "60";
    try { const saved = environment.localStorage?.getItem(CONFIDENCE_KEY); if (saved !== null && saved !== undefined && validThreshold(saved)) confidenceThreshold = saved; } catch (_) { /* Browser storage is optional. */ }
    const h = (tag, props, ...children) => api.el(tag, props, ...children);
    const t = key => i18n[api.lang?.() || "en"]?.[key] || i18n.en[key] || key;
    const displayTime = value => { const date = new Date(typeof value === "number" ? value * 1000 : value); return value && Number.isFinite(date.getTime()) ? date.toLocaleString(api.lang?.() === "zh" ? "zh-CN" : "en-US", { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "—"; };
    const button = (key, action, role = key, primary = false) => h("button", { type: "button", class: "ss-button" + (primary ? " ss-primary" : ""), text: t(key), "data-role": "ssm-" + role, onclick: action });
    const field = (key, control) => h("label", { class: "ss-field" }, h("span", { text: t(key) }), control);
    const input = (role, value, action, numeric = false) => h("input", { type: "text", ...(numeric ? { inputmode: "decimal" } : { maxlength: 120 }), value, "data-role": "ssm-" + role, oninput: event => action(event.target.value) });
    const draft = () => drafts.get(selected), lens = () => draft()?.set.lenses?.[objective];
    const dirty = value => Boolean(value && (value.metadata || value.dirty.size || !value.set.id));
    const running = () => matching.operation?.status === "running";
    const savedSet = (id = selected) => sets.find(set => set.id === id);
    const result = () => activeJob && matching.operation?.id === activeJob ? matching.operation?.result || matching.result : null;
    const sourceInfo = image => image ? [image.source === "upload" ? t("uploaded") : t("captured"), image.objective || image.observation?.objective || matchObjective, time(image.captured_at || image.created_at || image.observation?.captured_at), `${image.width} × ${image.height} px`].join(" · ") : t("latestNone");
    function setError(failure) { error = failure?.message || String(failure); render(); }
    function editMetadata(key, value) { draft().set[key] = value; draft().metadata = true; renderStatus(); }
    function editLens(key, value) { if (!lens() || busy) return; lens()[key] = value; draft().dirty.add(objective); renderStatus(); renderEditorOverlay(); }
    function clearResult() {
      if (result()) previousResult = copy(matching);
      activeJob = null; snapshot = null; candidate = 0; ++generation; dismissedStatus = ""; renderSignature = "";
    }
    function selectLens(value) { if (busy) return; objective = value; build(); }
    function selectSet(value) {
      if (busy) return;
      if (!drafts.has(value) && savedSet(value)) drafts.set(value, draftOf(savedSet(value)));
      selected = drafts.has(value) ? value : ""; error = ""; build();
    }
    function selectMatchSet(value) { if (busy || running()) return; matchSelected = value; loadedReference = null; referenceNotice = ""; clearResult(); build(); }
    function selectMatchLens(value) { if (busy || running()) return; matchObjective = value; loadedReference = null; referenceNotice = ""; source = null; pendingCapture = null; clearResult(); build(); }
    function newSet() {
      if (busy) return;
      selected = "new-" + ++newIndex;
      drafts.set(selected, draftOf({ id: null, name: defaultName(), chip_id: "", revision: null, lenses: {} }));
      renderSignature = ""; error = ""; build();
    }
    function checkLoadedReference() {
      if (loadedReference && savedSet(loadedReference.id)?.revision !== loadedReference.revision) {
        loadedReference = null; referenceNotice = t("referenceChanged"); clearResult();
      }
    }
    function reconcileReferences(value) {
      sets = copy(value.sets || []);
      for (const [id, item] of drafts) {
        if (!item.set.id) continue;
        const set = savedSet(id);
        if (dirty(item)) item.conflict = !set || item.set.revision !== set.revision;
        else if (set) drafts.set(id, draftOf(set));
        else drafts.delete(id);
      }
      if (!drafts.has(selected)) selected = "";
      if (!savedSet(matchSelected)) matchSelected = sets[0]?.id || "";
      checkLoadedReference();
    }
    async function readReferences() {
      const version = ++referenceGeneration, value = await api.request("references");
      if (version !== referenceGeneration) return false;
      reconcileReferences(value); return true;
    }
    async function refreshReferences() {
      if (busy) { refreshQueued = true; return false; }
      const accepted = await readReferences(); if (accepted) build(); return accepted;
    }
    async function finishMutation() {
      ++referenceGeneration; busy = false; build();
      if (refreshQueued) { refreshQueued = false; try { await refreshReferences(); } catch (failure) { setError(failure); } }
    }
    function saved(value) {
      const set = copy(value.set || value.reference || value);
      if (!set?.id || set.revision === undefined) throw new Error("Reference response is missing its identity or revision.");
      const index = sets.findIndex(item => item.id === set.id); if (index < 0) sets.push(set); else sets[index] = set;
      if (!matchSelected) matchSelected = set.id;
      checkLoadedReference();
      return set;
    }
    async function save() {
      const item = draft(); if (!item || busy) return;
      if (item.conflict) { setError(t("stale")); return; }
      if (!item.set.name.trim()) { setError(t("nameError")); return; }
      if ([...item.dirty].some(key => !lensValid(item.set.lenses[key]))) { setError(t("geometryError")); return; }
      busy = true; ++referenceGeneration; error = ""; render();
      try {
        if (!item.set.id) {
          const oldKey = selected, set = saved(await api.request("references/create", { name: item.set.name.trim(), chip_id: item.set.chip_id || "" }));
          item.set.id = set.id; item.set.revision = set.revision; item.metadata = false; drafts.delete(oldKey); selected = set.id; drafts.set(selected, item);
        } else if (item.metadata) {
          const set = saved(await api.request("references/update", { id: item.set.id, expected_revision: item.set.revision, name: item.set.name.trim(), chip_id: item.set.chip_id || "" }));
          item.set.revision = set.revision; item.metadata = false;
        }
        for (const key of [...item.dirty]) {
          const set = saved(await api.request("references/update", lensPayload(item, key)));
          item.set.revision = set.revision; item.set.lenses[key] = copy(set.lenses[key]); delete item.uploads[key]; item.dirty.delete(key);
        }
        drafts.set(item.set.id, draftOf(savedSet(item.set.id)));
      } catch (failure) { error = failure.message; if (/revision|changed|exist/i.test(error)) refreshQueued = true; }
      finally { await finishMutation(); }
    }
    async function remove(id = selected) {
      if (busy || !savedSet(id)) return;
      busy = true; ++referenceGeneration; render();
      try {
        await readReferences();
        const set = savedSet(id); if (!set) { error = t("referenceChanged"); return; }
        if (!environment.confirm?.(`${t("deleteConfirm")}\n${set.name}\n${t("updated")}: ${displayTime(set.updated_at)}`)) return;
        await api.request("references/delete", { id, expected_revision: set.revision });
        drafts.delete(id); sets = sets.filter(value => value.id !== id); if (selected === id) selected = "";
        if (matchSelected === id) matchSelected = sets[0]?.id || "";
        checkLoadedReference(); error = "";
      } catch (failure) { error = failure.message; refreshQueued = true; }
      finally { await finishMutation(); }
    }
    function discard(id) {
      if (busy) return;
      const item = drafts.get(id); if (!item || !environment.confirm?.(t("discardConfirm"))) return;
      drafts.delete(id); if (selected === id) selected = ""; error = ""; build();
    }
    async function reload() {
      const item = draft(), id = selected; if (!item?.set.id || busy || dirty(item) && !environment.confirm?.(t("discardConfirm"))) return;
      busy = true; render();
      try { await readReferences(); const set = savedSet(id); if (set) drafts.set(id, draftOf(set)); else { drafts.delete(id); selected = ""; } error = ""; }
      catch (failure) { error = failure.message; }
      finally { await finishMutation(); }
    }
    async function loadReference() {
      if (busy || running() || !matchSelected) return;
      const id = matchSelected, targetLens = matchObjective; busy = true; error = ""; referenceNotice = ""; clearResult(); loadedReference = null; render();
      try {
        await readReferences(); const set = savedSet(id);
        if (!set) throw new Error(t("referenceChanged"));
        if (!lensValid(set.lenses?.[targetLens])) throw new Error(t("savedImageMissing"));
        loadedReference = { id: set.id, revision: set.revision, name: set.name, objective: targetLens, lens: copy(set.lenses[targetLens]) }; referenceNotice = "";
      } catch (failure) { referenceNotice = failure.message; }
      finally { await finishMutation(); }
    }
    async function readImage(file) {
      if (!file || !["image/png", "image/jpeg"].includes(file.type) || file.size > MAX_IMAGE_BYTES) throw new Error(t("fileError"));
      const data = await new Promise((resolve, reject) => { const reader = new environment.FileReader(); reader.onload = () => resolve(reader.result); reader.onerror = () => reject(new Error(t("decodeError"))); reader.readAsDataURL(file); });
      const size = await new Promise((resolve, reject) => { const image = new environment.Image(); image.onload = () => resolve({ width: image.naturalWidth, height: image.naturalHeight }); image.onerror = () => reject(new Error(t("decodeError"))); image.src = data; });
      if (size.width * size.height > MAX_IMAGE_PIXELS) throw new Error(t("pixelLimit"));
      return { data, ...size };
    }
    async function upload(event, testImage) {
      const file = event.target.files?.[0]; event.target.value = ""; if (!file || busy || testImage && running()) return;
      const item = draft(), targetLens = testImage ? matchObjective : objective; if (!testImage && !item) return;
      if (testImage) { clearResult(); source = null; pendingCapture = null; }
      busy = true; ++referenceGeneration; error = ""; render();
      try {
        const image = await readImage(file);
        if (testImage) { const value = await api.request("matching/upload", { image_base64: image.data.split(",")[1] }); source = { ...value, source: "upload", objective: targetLens }; }
        else {
          item.set.lenses[targetLens] = { width: image.width, height: image.height, image_url: image.data, anchor: [Math.floor(image.width / 2), Math.floor(image.height / 2)], roi: [0, 0, image.width, image.height], exclusions: [] };
          item.uploads[targetLens] = image.data.split(",")[1]; item.dirty.add(targetLens);
        }
      } catch (failure) { error = failure.message; }
      finally { await finishMutation(); }
    }
    function useCaptured(image) {
      if (!image || image.objective !== matchObjective) { error = t("lensMismatch"); return; }
      if (!image.id || !safeURL(image.image_url) || !(image.width > 0 && image.height > 0)) { error = t("captureInvalid"); return; }
      clearResult(); source = { ...copy(image), observation_id: image.id, source: "capture" }; error = "";
    }
    async function capture() {
      if (busy || running() || pendingCapture || !canCapture() || !captureCurrent) return;
      clearResult(); source = null;
      const request = { observation: state?.observation?.id || "", operation: JSON.stringify(state?.operation), started: Date.now() };
      pendingCapture = request; error = ""; render();
      try { if (await captureCurrent() !== true && pendingCapture === request) { pendingCapture = null; error = t("captureFailed"); } }
      catch (failure) { if (pendingCapture === request) { pendingCapture = null; error = failure.message || t("captureFailed"); } }
      render();
    }
    async function start() {
      const reference = loadedReference;
      if (busy || running() || !reference || !source || source.objective !== reference.objective) return;
      if (!validThreshold(confidenceThreshold)) { setError(t("thresholdInvalid")); return; }
      if (savedSet(reference.id)?.revision !== reference.revision) { checkLoadedReference(); render(); return; }
      busy = true; ++generation; error = ""; dismissedStatus = ""; candidate = 0;
      snapshot = { reference: copy(reference.lens), image: copy(source), objective: reference.objective, reference_id: reference.id, revision: reference.revision };
      render();
      try { matching = await api.request("matching/start", { reference_id: reference.id, reference_revision: reference.revision, objective: reference.objective, confidence_threshold: Number(confidenceThreshold), ...(source.observation_id ? { observation_id: source.observation_id } : { image_id: source.image_id }) }); activeJob = matching.operation?.id || null; }
      catch (failure) { error = failure.message; if (/reference.*(changed|exist)/i.test(error)) { loadedReference = null; referenceNotice = t("referenceChanged"); refreshQueued = true; } }
      finally { await finishMutation(); }
    }
    async function cancel() { ++generation; try { matching = await api.request("matching/cancel", {}); error = ""; } catch (failure) { error = failure.message; } render(); }
    async function refreshMatching() {
      if (polling || busy) return; polling = true; const version = generation;
      try { const value = await api.request("matching/state"); if (version === generation) { if (value.operation?.id !== matching.operation?.id) candidate = 0; matching = value; render(); } }
      catch (failure) { if (version === generation) setError(failure); }
      finally { polling = false; }
    }
    function exportResult(value = matching) {
      if (!value?.operation?.result && !value?.result) return;
      const url = environment.URL.createObjectURL(new environment.Blob([JSON.stringify(value, null, 2) + "\n"], { type: "application/json" }));
      try { const link = h("a", { href: url, download: "sample-search-match.json" }); environment.document?.body?.append?.(link); link.click(); link.remove?.(); }
      finally { environment.URL.revokeObjectURL(url); }
    }
    function svg(tag, attrs, ...children) {
      const node = environment.document.createElementNS("http://www.w3.org/2000/svg", tag);
      for (const [key, value] of Object.entries(attrs || {})) node.setAttribute(key, String(value));
      for (const child of children) node.append(child); return node;
    }
    function overlay(image, options = {}) {
      if (!image?.width || !environment.document?.createElementNS) return null;
      const shapes = [], rect = (value, className) => { if (rectValid(value, image)) shapes.push(svg("rect", { x: value[0], y: value[1], width: value[2], height: value[3], class: className })); };
      if (options.reference) { rect(image.roi, "ssm-roi"); (image.exclusions || []).forEach(value => rect(value, "ssm-exclusion")); }
      if (Array.isArray(options.polygon) && options.polygon.every(point => Array.isArray(point) && point.every(Number.isFinite))) shapes.push(svg("polygon", { points: options.polygon.map(point => point.join(",")).join(" "), class: "ssm-polygon" }));
      const rawAnchor = options.anchor || (options.reference ? image.anchor : null), anchor = rawAnchor?.map(Number), radius = Math.max(image.width, image.height) * .012;
      if (pointValid(anchor, image)) shapes.push(svg("circle", { cx: anchor[0], cy: anchor[1], r: radius, class: "ssm-anchor" }), svg("path", { d: `M ${anchor[0] - radius * 1.6} ${anchor[1]} h ${radius * 3.2} M ${anchor[0]} ${anchor[1] - radius * 1.6} v ${radius * 3.2}`, class: "ssm-anchor" }));
      (options.points || []).slice(0, 80).forEach((point, index) => { if (pointValid(point, image)) { const label = svg("text", { x: point[0] + radius, y: point[1], "font-size": radius * 1.5, class: "ssm-point-label" }); label.textContent = index + 1; shapes.push(svg("circle", { cx: point[0], cy: point[1], r: radius * .35, class: "ssm-point" }), label); } });
      if (options.drag) rect(options.drag, mode === "exclusion" ? "ssm-exclusion" : "ssm-roi");
      return svg("svg", { viewBox: `0 0 ${image.width} ${image.height}`, class: "ssm-overlay", "aria-hidden": "true", preserveAspectRatio: "none" }, ...shapes);
    }
    function imageView(image, emptyKey, options = {}) {
      const url = safeURL(image?.image_url);
      if (!url) return h("div", { class: "ss-evidence ssm-empty", text: t(emptyKey) });
      const frame = h("div", { class: "ssm-image-frame" }), media = h("img", { src: url, alt: t(options.reference ? "reference" : "testImage"), draggable: "false", onerror: () => { frame.replaceChildren(h("p", { class: "ssm-empty", text: t("imageMissing") })); } });
      frame.append(media); const drawing = overlay(image, options); if (drawing) frame.append(drawing);
      if (options.editable) {
        let first = null;
        frame.setAttribute("data-role", "ssm-editor-image"); frame.setAttribute("class", "ssm-image-frame ssm-editable");
        const point = event => imagePoint(event, media.getBoundingClientRect(), lens());
        frame.addEventListener("pointerdown", event => { if (busy || event.button > 0) return; first = point(event); if (!first) return; event.preventDefault?.(); frame.setPointerCapture?.(event.pointerId); });
        frame.addEventListener("pointermove", event => { if (first && mode !== "anchor") renderEditorOverlay(rectBetween(first, point(event))); });
        frame.addEventListener("pointerup", event => {
          if (!first) return; const last = point(event), region = rectBetween(first, last); first = null;
          if (mode === "anchor") editLens("anchor", last);
          else if (region[2] > 0 && region[3] > 0) editLens(mode === "roi" ? "roi" : "exclusions", mode === "roi" ? region : [...lens().exclusions, region]);
          renderSignature = ""; build();
        });
        frame.addEventListener("pointercancel", () => { first = null; renderEditorOverlay(); });
      }
      return frame;
    }
    function renderEditorOverlay(drag) {
      const frame = nodes.editorImage; if (!frame?.replaceChildren || !lens()) return;
      const media = frame.children[0]; if (!media || media.tagName?.toLowerCase() !== "img") return;
      const drawing = overlay(lens(), { reference: true, drag }); frame.replaceChildren(media, ...drawing ? [drawing] : []);
    }
    function coordinates() {
      const image = lens(); if (!image) return null;
      const fields = (key, labels) => labels.map((label, index) => field(label, input(key + "-" + index, image[key]?.[index] ?? "", value => { const next = [...image[key]]; next[index] = value; editLens(key, next); }, true)));
      return h("div", { class: "ss-stack" }, h("div", { class: "ss-fields" }, ...fields("anchor", ["anchorX", "anchorY"])),
        h("details", {}, h("summary", { text: t("roi") }), h("div", { class: "ssm-rect-fields" }, ...fields("roi", ["left", "top", "width", "height"])), button("fullImage", () => { editLens("roi", [0, 0, image.width, image.height]); build(); })),
        h("details", {}, h("summary", { text: `${t("exclusions")} (${image.exclusions.length})` }), ...(image.exclusions.length ? image.exclusions.map((region, index) => h("div", { class: "ssm-exclusion-row" }, h("span", { text: `${index + 1}. ${region.map(fmt).join(" / ")} px` }), button("removeRegion", () => { editLens("exclusions", image.exclusions.filter((_, at) => at !== index)); build(); }, "remove-region-" + index))) : [h("p", { class: "ss-muted", text: t("noExclusions") })]), button("clearExclusions", () => { editLens("exclusions", []); build(); })));
    }
    function renderManager() {
      if (!nodes.savedList) return;
      nodes.managerButtons = [];
      const action = (key, handler, role) => { const control = button(key, handler, role); control.disabled = busy; nodes.managerButtons.push(control); return control; };
      nodes.savedList.replaceChildren(...(sets.length ? sets.map(set => h("div", { class: "ssm-set-row", "data-role": "ssm-saved-" + set.id },
        h("div", { class: "ss-stack ssm-set-summary" }, h("strong", { text: set.name }), h("span", { class: "ss-muted", text: `${LENSES.filter(value => set.lenses?.[value]).join(" · ") || t("noImages")} · ${t("updated")}: ${displayTime(set.updated_at)}` })),
        h("div", { class: "ss-row" }, action("edit", () => selectSet(set.id), "edit-" + set.id), action("remove", () => remove(set.id), "delete-" + set.id)))) : [h("p", { class: "ss-muted", text: t("none") })]));
      const local = [...drafts].filter(([, item]) => dirty(item));
      nodes.draftList.hidden = !local.length;
      nodes.draftList.replaceChildren(h("h3", { text: t("drafts") }), h("p", { class: "ss-muted", text: t("draftHelp") }), ...local.map(([id, item]) => h("div", { class: "ssm-set-row", "data-role": "ssm-draft-" + id },
        h("div", { class: "ss-stack ssm-set-summary" }, h("strong", { text: item.set.name }), h("span", { class: "ss-muted", text: t(item.conflict ? "stale" : "unsaved") })),
        h("div", { class: "ss-row" }, action("resume", () => selectSet(id), "resume-" + id), action("discard", () => discard(id), "discard-" + id)))));
    }
    function build() {
      if (!host) return; nodes = {}; renderSignature = "";
      nodes.errorText = h("span"); nodes.clearError = button("clear", () => { error = ""; render(); }, "clear-error");
      nodes.error = h("div", { class: "ss-status ssm-error ss-message-row", role: "alert", "data-role": "ssm-error" }, nodes.errorText, nodes.clearError);
      nodes.status = h("p", { class: "ss-muted", role: "status", "data-role": "ssm-save-state" });
      nodes.objective = h("select", { "data-role": "ssm-objective", onchange: event => selectLens(event.target.value) }, ...LENSES.map(value => h("option", { value, text: value })));
      nodes.objective.value = objective;
      nodes.referencePanel = h("section", { class: "ss-stack", id: "ss-panel-references", role: "tabpanel", "aria-labelledby": "ss-tab-references" });
      nodes.newSet = button("newSet", newSet); nodes.refresh = button("refresh", async () => { try { await refreshReferences(); error = ""; } catch (failure) { error = failure.message; } render(); });
      nodes.savedList = h("div", { class: "ss-stack", "data-role": "ssm-saved-list" }); nodes.draftList = h("div", { class: "ss-stack ssm-drafts", "data-role": "ssm-drafts" });
      nodes.referencePanel.append(h("section", { class: "ss-card" }, h("div", { class: "ss-toolbar-inline" }, h("h2", { text: t("savedSets") }), h("div", { class: "ss-row" }, nodes.newSet, nodes.refresh)), nodes.savedList, nodes.draftList));
      const item = draft();
      if (item) {
        nodes.name = input("name", item.set.name, value => editMetadata("name", value)); nodes.chip = input("chip", item.set.chip_id || "", value => editMetadata("chip_id", value));
        nodes.save = button("save", save, "save", true); nodes.reload = button("reload", reload);
        nodes.referenceUpload = h("input", { type: "file", accept: "image/png,image/jpeg,.png,.jpg,.jpeg", "data-role": "ssm-upload", onchange: event => upload(event, false) });
        nodes.modes = Object.fromEntries(["anchor", "roi", "exclusion"].map(key => [key, button(key, () => { mode = key; renderStatus(); }, "mode-" + key)]));
        nodes.editorImage = imageView(lens(), "referenceEmpty", { reference: true, editable: true });
        nodes.referencePanel.append(h("div", { class: "ssm-reference-grid" },
          h("section", { class: "ss-card" }, h("h2", { text: t("references") + " · " + objective }), h("div", { class: "ss-row" }, ...Object.values(nodes.modes)), nodes.editorImage, h("p", { class: "ss-muted", text: t("editHelp") }), coordinates()),
          h("section", { class: "ss-card" }, h("h2", { text: t("editor") }), nodes.status, field("name", nodes.name), field("chip", nodes.chip), field("objective", nodes.objective), h("div", { class: "ss-row" }, nodes.save),
            h("p", { class: "ss-muted", text: t("independent") }), field("upload", nodes.referenceUpload), h("p", { class: "ss-muted", text: t("fileHelp") }), nodes.reload)));
      } else nodes.referencePanel.append(h("p", { class: "ss-muted", text: t("editorEmpty") }));
      nodes.matchSet = h("select", { "data-role": "ssm-match-set", onchange: event => selectMatchSet(event.target.value) }, ...(sets.length ? sets.map(set => h("option", { value: set.id, text: set.name })) : [h("option", { value: "", text: t("none") })])); nodes.matchSet.value = matchSelected;
      nodes.matchObjective = h("select", { "data-role": "ssm-match-objective", onchange: event => selectMatchLens(event.target.value) }, ...LENSES.map(value => h("option", { value, text: value }))); nodes.matchObjective.value = matchObjective;
      nodes.load = button("load", loadReference);
      nodes.testUpload = h("input", { type: "file", accept: "image/png,image/jpeg,.png,.jpg,.jpeg", "data-role": "ssm-upload-test", onchange: event => upload(event, true) });
      nodes.capture = button("capture", capture); nodes.start = button("start", start, "start", true); nodes.cancel = button("cancel", cancel);
      nodes.threshold = h("input", { type: "number", min: 0, max: 100, step: "any", value: confidenceThreshold, "data-role": "ssm-confidence-threshold", oninput: event => { confidenceThreshold = event.target.value; if (validThreshold(confidenceThreshold)) { try { environment.localStorage?.setItem(CONFIDENCE_KEY, confidenceThreshold); } catch (_) { /* Browser storage is optional. */ } } render(); } });
      nodes.thresholdNotice = h("p", { class: "ss-muted", "data-role": "ssm-threshold-notice", role: "status" });
      nodes.sourceInfo = h("p", { class: "ss-muted", "data-role": "ssm-source-info" }); nodes.captureNote = h("p", { class: "ss-muted", "data-role": "ssm-capture-note" });
      nodes.matchReferenceStatus = h("p", { class: "ss-muted", "data-role": "ssm-match-reference-status" });
      nodes.matchStatus = h("span", { "data-role": "ssm-match-status" }); nodes.clearStatus = button("clear", () => { dismissedStatus = JSON.stringify(matching.operation); render(); }, "clear-status");
      const status = h("div", { class: "ss-status ss-message-row", role: "status", "aria-live": "polite" }, nodes.matchStatus, nodes.clearStatus);
      nodes.results = h("section", { class: "ss-card ssm-results", "data-role": "ssm-results" });
      nodes.matchPanel = h("section", { class: "ss-stack", id: "ss-panel-matching", role: "tabpanel", "aria-labelledby": "ss-tab-matching" },
        h("section", { class: "ss-card" }, h("h2", { text: t("matching") }), h("p", { class: "ss-muted", text: t("matchHelp") }),
          h("div", { class: "ss-row ssm-load-row" }, h("div", { class: "ssm-selectors" }, field("set", nodes.matchSet), field("objective", nodes.matchObjective)), nodes.load), nodes.matchReferenceStatus,
          h("div", { class: "ssm-input-grid" }, h("div", { class: "ss-stack" }, field("uploadTest", nodes.testUpload), h("p", { class: "ss-muted", text: t("fileHelp") })),
            h("div", { class: "ss-stack" }, h("div", { class: "ss-row" }, nodes.capture), nodes.captureNote)),
          nodes.sourceInfo, h("div", { class: "ssm-threshold-setting" }, field("threshold", nodes.threshold), h("p", { class: "ss-muted", text: t("thresholdHelp") })), nodes.thresholdNotice, h("div", { class: "ss-row" }, nodes.start, nodes.cancel), status), nodes.results);
      host.replaceChildren(nodes.error, nodes.referencePanel, nodes.matchPanel);
      render();
    }
    function renderStatus() {
      const item = draft();
      if (nodes.status) nodes.status.textContent = t(busy ? "saving" : item?.conflict ? "stale" : dirty(item) ? "unsaved" : "saved");
      if (nodes.matchReferenceStatus) nodes.matchReferenceStatus.textContent = loadedReference ? `${t("loaded")}: ${loadedReference.name} · ${loadedReference.objective}` : referenceNotice || t("loadFirst");
      for (const [key, control] of Object.entries(nodes.modes || {})) { control.setAttribute("aria-pressed", String(key === mode)); control.disabled = busy || !lens(); }
      if (nodes.save) nodes.save.disabled = busy || item?.conflict || !dirty(item);
      if (nodes.reload) nodes.reload.hidden = !item?.set.id;
      if (nodes.start) nodes.start.disabled = busy || running() || !loadedReference || !source || source.objective !== loadedReference.objective || !validThreshold(confidenceThreshold);
      renderManager();
    }
    function confidenceView(data, chosen) {
      const scored = Number.isFinite(chosen?.confidence_score), threshold = Number.isFinite(data?.confidence_threshold) ? data.confidence_threshold : null;
      const acceptance = typeof chosen?.accepted === "boolean" ? t(chosen.accepted ? "accepted" : "belowThreshold") : t("unknown");
      const factors = Object.entries(chosen?.confidence_factors || {}).filter(([, value]) => Number.isFinite(value?.score) && Number.isFinite(value?.weight));
      const factorCards = factors.map(([key, value]) => h("div", { class: "ss-confidence-factor" }, h("span", { text: t(key) }), h("meter", { min: 0, max: 100, value: value.score, "aria-label": t(key) }), h("span", { text: `${value.score.toFixed(1)} / 100 · ${t("weight")} ${Math.round(value.weight * 100)}%` })));
      return h("section", { class: "ss-confidence", "data-role": "ssm-confidence" },
        h("div", { class: "ss-confidence-summary" }, h("div", {}, h("span", { class: "ss-muted", text: t("confidence") }), h("strong", { text: scored ? chosen.confidence_score.toFixed(1) + " / 100" : "—" })),
          h("div", {}, h("span", { class: "ss-muted", text: t("savedThreshold") }), h("strong", { text: threshold === null ? t("unknown") : String(threshold) })), h("span", { class: "ss-badge", text: scored ? acceptance : t("unknown") })),
        h("p", { class: "ss-muted", text: scored ? t("confidenceHelp") : t("confidenceUnknown") }),
        ...(factors.length ? [h("details", {}, h("summary", { text: t("factors") }), h("div", { class: "ss-confidence-factors" }, ...factorCards)), h("small", { class: "ss-muted", text: data.confidence_version || t("unknown") })] : []));
    }
    function renderResults() {
      const data = result(), signature = JSON.stringify([data, candidate, source, loadedReference, previousResult?.operation?.id, api.lang?.()]); if (signature === renderSignature) return; renderSignature = signature;
      const options = data?.candidates || [], chosen = options[candidate] || data?.best || data;
      const reference = data ? matching.operation?.reference?.lens || data.reference_image || snapshot?.reference : loadedReference?.lens;
      const observed = data ? matching.operation?.test_image || data.test_image || snapshot?.image : source;
      const pairs = chosen?.correspondences || [], referencePoints = chosen?.reference_points || pairs.map(pair => pair.reference || pair.source), observedPoints = chosen?.observed_points || pairs.map(pair => pair.observed || pair.target || pair.test);
      const images = h("div", { class: "ssm-comparison" }, h("div", { class: "ss-stack" }, h("h3", { text: t("reference") }), imageView(reference, "loadFirst", { reference: true, points: referencePoints })),
        h("div", { class: "ss-stack" }, h("h3", { text: t("testImage") }), imageView(observed, "testEmpty", { anchor: chosen?.target_anchor || chosen?.anchor, polygon: chosen?.polygon || chosen?.projected_polygon, points: observedPoints })));
      if (!data) { nodes.results.replaceChildren(h("h2", { text: t("result") }), h("p", { class: "ss-muted", text: t("noResult") }), images, ...previousResult ? [h("div", { class: "ssm-previous ss-toolbar-inline" }, h("span", { class: "ss-muted", text: t("previousResult") }), button("exportPrevious", () => exportResult(previousResult)))] : []); return; }
      const candidateSelect = h("select", { "data-role": "ssm-candidate", onchange: event => { candidate = Number(event.target.value); renderResults(); } }, ...options.map((value, index) => h("option", { value: index, text: `${t("candidate")} ${index + 1} · ${Number.isFinite(value.confidence_score) ? value.confidence_score.toFixed(1) + " / 100 · " + t(value.accepted === true ? "accepted" : value.accepted === false ? "belowThreshold" : "unknown") : t("inliers") + ": " + (value.inliers ?? value.inlier_count ?? "—")}` })));
      candidateSelect.value = String(candidate);
      const metrics = [["rotation", chosen?.rotation_deg ?? chosen?.rotation], ["scale", chosen?.scale], ["inliers", chosen?.inliers ?? chosen?.inlier_count], ["error", chosen?.residual_px ?? chosen?.reprojection_error_px ?? chosen?.rms_error_px ?? chosen?.error_px]], anchor = chosen?.target_anchor || chosen?.anchor;
      const evidence = matching.operation?.reference;
      nodes.results.replaceChildren(...[h("div", { class: "ss-toolbar-inline" }, h("h2", { text: t("result") + " · " + t(data.status || data.outcome || "unknown"), "data-role": "ssm-result-outcome" }), button("export", () => exportResult())),
        confidenceView(data, chosen),
        evidence ? h("p", { class: "ss-muted", text: `${evidence.name} · ${evidence.objective} · ${t("revision")} ${evidence.revision}` }) : null,
        observed ? h("p", { class: "ss-muted", text: sourceInfo({ ...observed, objective: evidence?.objective || snapshot?.objective }) }) : null,
        data.message ? h("p", { class: "ss-muted", text: data.message }) : null, options.length ? field("candidate", candidateSelect) : null, options.length > 1 ? h("p", { class: "ss-muted", text: t("candidateHelp") }) : null,
        images, h("p", { class: "ss-muted", text: t("overlayHelp") }), h("div", { class: "ssm-metrics" }, ...metrics.map(([key, value]) => h("div", { class: "ss-reading" }, h("span", { class: "ss-muted", text: t(key) }), h("strong", { text: fmt(value) })))),
        Array.isArray(anchor) ? h("p", { class: "ss-muted", text: t("target") + ": " + anchor.map(fmt).join(" / ") }) : null,
        h("details", {}, h("summary", { text: t("rawJSON") }), h("pre", { class: "ss-matrix", text: JSON.stringify(matching, null, 2) }))].filter(Boolean));
    }
    function render() {
      if (!host || !nodes.error) return;
      nodes.referencePanel.hidden = section !== "references"; nodes.matchPanel.hidden = section !== "matching";
      nodes.error.hidden = !error; nodes.errorText.textContent = error;
      for (const key of ["objective", "name", "chip", "reload", "referenceUpload", "newSet", "refresh"]) if (nodes[key]) nodes[key].disabled = busy;
      for (const key of ["matchSet", "matchObjective", "testUpload", "threshold"]) nodes[key].disabled = busy || running() || pendingCapture !== null;
      const savedThreshold = result()?.confidence_threshold;
      nodes.thresholdNotice.textContent = !validThreshold(confidenceThreshold) ? t("thresholdInvalid") : Number.isFinite(savedThreshold) && Number(confidenceThreshold) !== savedThreshold ? t("thresholdChanged") : "";
      nodes.thresholdNotice.hidden = !nodes.thresholdNotice.textContent;
      nodes.load.disabled = busy || running() || !matchSelected;
      nodes.capture.disabled = busy || running() || pendingCapture !== null || !captureCurrent || !canCapture();
      nodes.cancel.disabled = !running();
      nodes.captureNote.textContent = pendingCapture !== null ? t("pendingCapture") : t("captureHelp");
      nodes.sourceInfo.textContent = t("selectedFrame") + ": " + (source ? sourceInfo(source) : t("testEmpty"));
      const operation = activeJob || running() ? matching.operation : null, message = dismissedStatus === JSON.stringify(operation) ? "" : operation?.message;
      nodes.matchStatus.textContent = t(operation?.status || "idle") + (message ? " · " + message : "");
      nodes.clearStatus.hidden = !message || !["failed", "cancelled", "complete"].includes(matching.operation?.status);
      renderStatus(); renderResults();
    }
    return {
      mount(node) { host = node; build(); },
      update(value) {
        state = value;
        if (pendingCapture && state?.observation?.id && state.observation.id !== pendingCapture.observation) { useCaptured(state.observation); pendingCapture = null; }
        if (pendingCapture && state?.operation?.status === "running") pendingCapture.running = true;
        if (pendingCapture && (pendingCapture.running || JSON.stringify(state?.operation) !== pendingCapture.operation) && ["failed", "cancelled", "stopped", "complete", "completed"].includes(state?.operation?.status)) {
          pendingCapture = null; error = ["complete", "completed"].includes(state.operation.status) ? t("captureInvalid") : state.operation.message || t("captureFailed");
        }
        if (pendingCapture && Date.now() - pendingCapture.started > 60000) { pendingCapture = null; error = t("captureFailed"); }
        render();
      },
      async show(value) { section = value; visible = true; render(); try { await refreshReferences(); } catch (failure) { setError(failure); } await refreshMatching(); if (visible && !timer) timer = environment.setInterval(() => { if (!environment.document?.hidden) refreshMatching(); }, 1000); },
      hide() { visible = false; ++generation; environment.clearInterval(timer); timer = null; },
      destroy() { this.hide(); host = null; drafts.clear(); },
      rebuild() { build(); },
      _test: { draft, lens, start, save, newSet, selectLens, selectSet, selectMatchLens, selectMatchSet, loadReference, refreshReferences, refreshMatching, source: () => source, loadedReference: () => loadedReference, sets: () => sets, applyMatching: value => { matching = value; activeJob = value.operation?.id || null; render(); }, editLens },
    };
  }
  return { create, i18n, logic: { defaultName, pointValid, rectValid, lensValid, rectBetween, imagePoint, safeURL, lensPayload, MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS } };
});
