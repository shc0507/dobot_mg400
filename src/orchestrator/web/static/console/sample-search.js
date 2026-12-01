/* Human-guided calibration with shared live video and native XY holds. */
(function (root, factory) {
  const exported = factory(root);
  if (typeof module === "object" && module.exports) module.exports = exported;
  if (root.LabConsole) root.LabConsole.register(exported.workspace());
})(typeof window === "undefined" ? globalThis : window, function (root) {
  "use strict";
  const LENSES = ["5x", "20x", "50x"];
  const MAX_UPLOAD = 256 * 1024;
  const i18n = {
  "en": {
    "microscopeControls": "Microscope controls",
    "selectedProfiles": "Selected calibration profiles",
    "acquisition": "Sample Search",
    "stop": "STOP",
    "take": "Take stage + microscope control",
    "release": "Release control",
    "title": "Sample Search",
    "demo": "DEMO",
    "loading": "Loading…",
    "dismiss": "Clear message",
    "failed": "Failed",
    "cancelled": "Cancelled",
    "unavailable": "State unavailable. Refresh before another action.",
    "idle": "Ready",
    "busy": "Working…",
    "raw": "Raw frame evidence",
    "empty": "Capture a raw frame to inspect the chip.",
    "imageUnavailable": "This saved image is unavailable. You can still edit its recorded pixel coordinates or delete the point.",
    "captureHere": "Capture a new frame on this calibration tab before recording.",
    "capture": "Capture raw frame",
    "autofocus": "Autofocus at current height",
    "focusNote": "Autofocus starts at the current height. The operator establishes clearance. Focus does not measure clearance.",
    "focusRegion": "Focus region",
    "roiNote": "Normalized raw-image coordinates, from 0 to 1. The default region is the center 80%.",
    "roiX": "Left",
    "roiY": "Top",
    "roiWidth": "Width",
    "roiHeight": "Height",
    "roiError": "Keep the focus region inside the raw image with positive width and height.",
    "objective": "Objective",
    "selectObjective": "Select objective",
    "currentObjective": "Recorded objective",
    "focus": "Focus evidence",
    "frame": "Frame / camera session",
    "dimensions": "Raw dimensions",
    "source": "Position evidence",
    "unknown": "Unavailable",
    "pointHint": "Click the same landmark on the moving chip in each raw frame. Do not use a mark on the chamber window.",
    "pixelX": "Landmark X (px)",
    "pixelY": "Landmark Y (px)",
    "noPoint": "Select a landmark in this frame.",
    "record": "Mark point",
    "next": "Next action",
    "progress": "Objective progress",
    "fit": "Mapping",
    "verification": "Check",
    "offsets": "Offset pairs",
    "ready": "Ready",
    "pending": "Pending",
    "center": "Record center",
    "centerTolerance": "Record only when the landmark is within 10 px of the raw image center.",
    "name": "Profile name",
    "new": "New profile",
    "save": "Save changes",
    "upload": "Upload JSON",
    "remove": "Delete profile",
    "noProfiles": "No saved profiles.",
    "fileSize": "Profile file must be 256 KiB or smaller.",
    "fileError": "Select a valid JSON profile file.",
    "nameError": "Enter a profile name.",
    "deltaError": "Enter positive X and Y moves in rotations.",
    "stopResults": "Stop results",
    "stage": "Stage",
    "microscope": "Microscope",
    "unverified": "Unverified",
    "verified": "Verified",
    "freshCapture": "Capture a fresh frame to check bindings.",
    "rms": "RMS error",
    "xy": "XY Calibration",
    "offset": "Lens Offsets",
    "historical": "Saved sample image — not the current view",
    "latest": "Show latest frame",
    "editPoint": "Edit point",
    "savePoint": "Save point",
    "deletePoint": "Delete point",
    "alreadyRecorded": "This frame is already recorded. Use Edit point to change its landmark.",
    "xyGuide": "Start at 5x. Choose a clear chip landmark and center it roughly with XY jog. Keep Insert fixed. Record the same landmark at 4 distinct X/Y positions. Selecting a tab or profile does not move the stage.",
    "step0": "Wait for the stage to settle. Click the landmark in the live image. Review or adjust the new captured frame, then select Mark point.",
    "step1": "Hold an X arrow briefly, then release. Keep the landmark visible. Wait for the stage to settle. Click it in the live image, review the new captured frame, then select Mark point.",
    "step2": "Hold a Y arrow briefly, then release. Wait for the stage to settle. Click the same landmark in the live image, review the new captured frame, then select Mark point.",
    "step3": "Use the X and Y arrows to reach another position that differs in both X and Y. Release and wait for the stage to settle. Click the same landmark in the live image, review the new captured frame, then select Mark point.",
    "step4": "The mapping is ready. Review the points, save the profile, then repeat at the next objective.",
    "reviewFit": "Review the points and fit result. Correct a mistaken mark, or add a frame at a different X/Y position.",
    "pointCount": "{count} / 4 points",
    "estimate": "Estimate",
    "incomplete": "Incomplete",
    "notSelected": "No profile selected",
    "noSamples": "No points recorded for this objective.",
    "maximum": "Maximum error",
    "sample": "Point",
    "position": "X / Y (rot)",
    "pixel": "Landmark (px)",
    "motion": "Open Motion · Full stage controls",
    "motionNote": "Use XY jog beside the live image. Hold an arrow to move, then release and wait for the stage to settle. Keep the same chip landmark visible. Motion provides optional full stage controls.",
    "offsetGuide": "Use XY jog to center the same chip landmark at 5x, 20x, and 50x. Release and wait for the stage to settle. Click the landmark in the live image. Review the new captured frame, then select Record center. Repeat at least 2 trials, each starting with a fresh 5x center.",
    "offsetBase": "Select 5x and autofocus. Use XY jog to center the landmark. Release and wait for the stage to settle. Click it in the live image, review the new captured frame, then select Record center.",
    "offsetLens": "The 5x reference is recorded. Use XY jog to center the same landmark at the remaining objectives: {lenses}. Release and wait. Click the live image, review the new captured frame, then select Record center.",
    "offsetAgain": "This trial is complete. Start another trial with a fresh centered 5x frame, or save the completed profile.",
    "pendingCenter": "Current 5x reference",
    "none": "None",
    "pairs": "Offset pairs",
    "offsetMean": "Mean offset X / Y (rot)",
    "repeatability": "Repeatability RMS (rot)",
    "deletePair": "Delete pair",
    "noPairs": "No offset pairs recorded for this objective.",
    "xyProfiles": "XY calibration profiles",
    "offsetProfiles": "Lens offset profiles",
    "xySelect": "XY calibration profile",
    "offsetSelect": "Lens offset profile",
    "selectedHelp": "Selection chooses a saved profile for Sample Search. It does not load or replace an editing draft, and it starts no motion.",
    "compatible": "Bindings match",
    "mismatch": "Bindings do not match",
    "copy": "Save copy",
    "editProfile": "Edit profile",
    "download": "Download",
    "editing": "Editing draft",
    "unsaved": "Unsaved changes",
    "saved": "Saved",
    "newDraft": "New draft",
    "profileHelp": "Save changes updates the loaded profile. Save copy creates a separate profile. Sample Search selects saved profiles independently.",
    "legacy": "Import legacy profiles",
    "legacyHelp": "Earlier profiles remain available as copies. Recalibrate in a new profile if the setup cannot be verified.",
    "importXY": "Import XY calibration",
    "importOffset": "Import lens offsets"
  },
  "zh": {
    "microscopeControls": "显微镜控制",
    "selectedProfiles": "所选校准配置",
    "acquisition": "样品搜索",
    "stop": "停止",
    "take": "获取位移台和显微镜控制权",
    "release": "释放控制权",
    "title": "样品搜索",
    "demo": "演示",
    "loading": "加载中…",
    "dismiss": "清除消息",
    "failed": "失败",
    "cancelled": "已取消",
    "unavailable": "状态不可用。请先刷新。",
    "idle": "就绪",
    "busy": "处理中…",
    "raw": "原始图像",
    "empty": "采集原始图像后查看芯片。",
    "imageUnavailable": "此已存图像不可用。仍可编辑已记录的像素坐标，或删除该点。",
    "captureHere": "请在此校准页采集新帧后再记录。",
    "capture": "采集原始图像",
    "autofocus": "从当前高度自动对焦",
    "focusNote": "自动对焦从当前高度开始。操作者确认安全间距。对焦不能测量间距。",
    "focusRegion": "对焦区域",
    "roiNote": "使用原始图像的归一化坐标，范围为 0 到 1。默认区域为中央 80%。",
    "roiX": "左边界",
    "roiY": "上边界",
    "roiWidth": "宽度",
    "roiHeight": "高度",
    "roiError": "对焦区域必须在原始图像内，宽度和高度必须为正值。",
    "objective": "物镜",
    "selectObjective": "切换物镜",
    "currentObjective": "记录物镜",
    "focus": "对焦记录",
    "frame": "帧 / 相机会话",
    "dimensions": "原始尺寸",
    "source": "位置记录",
    "unknown": "不可用",
    "pointHint": "在每张原始图像中点击芯片上的同一特征点。不要选择腔体窗口上的标记。",
    "pixelX": "特征点 X (px)",
    "pixelY": "特征点 Y (px)",
    "noPoint": "请在此帧中选择特征点。",
    "record": "标记点",
    "next": "下一步",
    "progress": "物镜进度",
    "fit": "映射",
    "verification": "检查",
    "offsets": "偏移配对",
    "ready": "就绪",
    "pending": "待完成",
    "center": "记录中心",
    "centerTolerance": "特征点距原始图像中心不超过 10 px 时才能记录。",
    "name": "配置名称",
    "new": "新建配置",
    "save": "保存修改",
    "upload": "上传 JSON",
    "remove": "删除配置",
    "noProfiles": "没有已存配置。",
    "fileSize": "配置文件不得超过 256 KiB。",
    "fileError": "请选择有效的 JSON 配置文件。",
    "nameError": "请输入配置名称。",
    "deltaError": "请输入正的 X 和 Y 移动量，单位为转。",
    "stopResults": "停止结果",
    "stage": "位移台",
    "microscope": "显微镜",
    "unverified": "未经验证",
    "verified": "已验证",
    "freshCapture": "采集新帧以检查绑定。",
    "rms": "均方根误差",
    "xy": "XY 校准",
    "offset": "物镜偏移",
    "historical": "已存样本图像，不是当前画面",
    "latest": "显示最新帧",
    "editPoint": "编辑点",
    "savePoint": "保存点",
    "deletePoint": "删除点",
    "alreadyRecorded": "此帧已记录。使用编辑点修改标记。",
    "xyGuide": "从 5x 开始。选择清晰的芯片特征点，用 XY 点动大致居中。保持插入轴不动。在不同 X/Y 位置记录同一特征点，共 4 个点。选择页签或配置不会移动位移台。",
    "step0": "等待位移台稳定。点击实时画面中的特征点。检查或调整新采集图像上的标记，再点击标记点。",
    "step1": "短按 X 箭头后松开，保持特征点可见。等待位移台稳定。点击实时画面中的同一特征点，检查新采集图像，再点击标记点。",
    "step2": "短按 Y 箭头后松开。等待位移台稳定。点击实时画面中的同一特征点，检查新采集图像，再点击标记点。",
    "step3": "用 X 和 Y 箭头移到两个轴位置都不同的另一处。松开后等待位移台稳定。点击实时画面中的同一特征点，检查新采集图像，再点击标记点。",
    "step4": "映射已就绪。检查记录点，保存配置，再校准下一个物镜。",
    "reviewFit": "检查标记和拟合结果。修正错误标记，或在不同 X/Y 位置增加图像。",
    "pointCount": "{count} / 4 个点",
    "estimate": "估计值",
    "incomplete": "未完成",
    "notSelected": "未选择配置",
    "noSamples": "此物镜尚未记录点。",
    "maximum": "最大误差",
    "sample": "点",
    "position": "X / Y (rot)",
    "pixel": "特征点 (px)",
    "motion": "打开 Motion · 完整位移台控制",
    "motionNote": "使用实时画面旁的 XY 点动。按住箭头移动，松开后等待位移台稳定。保持同一芯片特征点可见。需要完整位移台控制时，可打开 Motion。",
    "offsetGuide": "用 XY 点动，在 5x、20x、50x 下居中同一芯片特征点。松开后等待位移台稳定。点击实时画面中的特征点。检查新采集图像，再点击记录中心。至少重复 2 次，每次先记录新的 5x 中心。",
    "offsetBase": "切换到 5x 并对焦。用 XY 点动居中特征点。松开后等待位移台稳定。点击实时画面中的特征点，检查新采集图像，再点击记录中心。",
    "offsetLens": "已记录 5x 参考。用 XY 点动，在其他物镜下居中同一特征点：{lenses}。松开后等待稳定。点击实时画面，检查新采集图像，再点击记录中心。",
    "offsetAgain": "本次测量完成。用新的 5x 居中帧开始下一次，或保存已完成配置。",
    "pendingCenter": "当前 5x 参考",
    "none": "无",
    "pairs": "偏移配对",
    "offsetMean": "平均偏移 X / Y (rot)",
    "repeatability": "重复性均方根 (rot)",
    "deletePair": "删除配对",
    "noPairs": "此物镜尚无偏移配对。",
    "xyProfiles": "XY 校准配置",
    "offsetProfiles": "物镜偏移配置",
    "xySelect": "XY 校准配置",
    "offsetSelect": "物镜偏移配置",
    "selectedHelp": "选择已存配置用于采集。不会加载或替换编辑中的草稿，也不会启动设备。",
    "compatible": "绑定匹配",
    "mismatch": "绑定不匹配",
    "copy": "另存配置",
    "editProfile": "编辑配置",
    "download": "下载",
    "editing": "编辑草稿",
    "unsaved": "未保存修改",
    "saved": "已保存",
    "newDraft": "新草稿",
    "profileHelp": "保存修改会更新已加载配置。另存配置会创建独立配置。样品搜索页单独选择已存配置。",
    "legacy": "导入旧配置",
    "legacyHelp": "旧配置可保留为副本。如果无法验证设备配置，请新建配置并重新校准。",
    "importXY": "导入 XY 校准",
    "importOffset": "导入物镜偏移"
  }
};
  Object.assign(i18n.en, { live: "Live microscope", liveHelp: "Click the live image after the stage stops. A new raw frame is captured for review; it is not the displayed video frame.", reviewHint: "Tentative point on a newly captured frame. Check or adjust it below, then select Mark point or Record center.", reviewMismatch: "The live image and raw frame have different geometry. Click the landmark on the captured frame below.", liveWaiting: "Capturing a new frame for review…", liveUnavailable: "Live microscope view is unavailable.", jog: "XY jog", jogHelp: "Hold an arrow to move. Release to stop. Wait for the stage to settle before selecting a landmark.", speed: "Jog speed (rot/s)", left: "← X", right: "X →", up: "Y ↑", down: "Y ↓", jogUnavailable: "XY jog needs stage control and fresh, ready encoder feedback." });
  Object.assign(i18n.zh, { live: "显微镜实时画面", liveHelp: "位移台停止后点击实时画面。系统会另采一张原始图像供检查，不是刚才显示的视频帧。", reviewHint: "标记暂放在新采集的图像上。请检查或调整，再点击标记点或记录中心。", reviewMismatch: "实时画面与原始图像的几何尺寸不同。请在下方采集图像上点击特征点。", liveWaiting: "正在采集图像供检查…", liveUnavailable: "显微镜实时画面不可用。", jog: "XY 点动", jogHelp: "按住箭头移动，松开停止。位移台稳定后再选择特征点。", speed: "点动速度（rot/s）", left: "← X", right: "X →", up: "Y ↑", down: "Y ↓", jogUnavailable: "XY 点动需要位移台控制权和新鲜、就绪的编码器反馈。" });
  Object.assign(i18n.en, { jogTake: "Take stage control before using the arrows. Use the control button above or Motion.", jogWait: "Wait for the current operation or image capture to finish.", jogAxisUnavailable: "{axes} is not ready. Check its feedback and fault status in Motion." });
  Object.assign(i18n.zh, { jogTake: "使用箭头前，请用上方控制按钮或运动页获取位移台控制权。", jogWait: "等待当前操作或图像采集完成。", jogAxisUnavailable: "{axes} 未就绪。请到运动页检查反馈和故障状态。" });
  function containPoint(event, bounds, width, height) {
    if (!(width > 0 && height > 0 && bounds.width > 0 && bounds.height > 0)) return null;
    const scale = Math.min(bounds.width / width, bounds.height / height), w = width * scale, h = height * scale;
    const x = (event.clientX - bounds.left - (bounds.width - w) / 2) / w, y = (event.clientY - bounds.top - (bounds.height - h) / 2) / h;
    return x >= 0 && x < 1 && y >= 0 && y < 1 ? [x, y] : null;
  }
  const number = value => typeof value === "number" && Number.isFinite(value) ? value.toFixed(4) : "—";
  const numeric = value => String(value).trim() !== "" && Number.isFinite(Number(value)) ? Number(value) : null;
  function pixelAt(event, bounds, width, height) {
    if (!(bounds.width > 0 && bounds.height > 0 && width > 0 && height > 0)) return null;
    return [Math.max(0, Math.min(width - 1, (event.clientX - bounds.left) * width / bounds.width)), Math.max(0, Math.min(height - 1, (event.clientY - bounds.top) * height / bounds.height))];
  }
  function validPixel(pixel, observation) {
    return Array.isArray(pixel) && pixel.length === 2 && pixel.every(Number.isFinite) && pixel[0] >= 0 && pixel[1] >= 0 && pixel[0] < observation?.width && pixel[1] < observation?.height;
  }
  const KINDS = ["xy", "offset"];
  const timestamp = value => typeof value === "number" && Number.isFinite(value) && Math.abs(value) < 8.64e12 ? new Date(value * 1000).toISOString() : typeof value === "string" ? value : "—";
  const defaultName = (kind, date = new Date()) => (kind === "xy" ? "XY Calibration " : "Lens Offsets ") + [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"), String(date.getDate()).padStart(2, "0")].join("-");
  function workspace(environment = root) {
    let api, host, nodes = {}, state = null, section = "acquisition", selectedLens = "5x", reviewLens = "5x", historical = null;
    let visible = false, timer = null, pending = false, polling = false, available = false, error = "", generation = 0, stopResults = null, followCapture = false;
    let tableSignature = "", profileSignature = "", progressSignature = "", selectionSignature = "", failedImage = null;
    let dismissedPollError = "", dismissedOperation = "", availabilityKnown = false;
    const names = { xy: { value: "", dirty: false, initialized: false, dataDirty: false }, offset: { value: "", dirty: false, initialized: false, dataDirty: false } }, marks = new Map();
    let liveTile = null, jog = null, stage = null, stagePolling = false, stageTimer = null, liveSelection = null, liveEpoch = 0, reviewNote = "";
    const jogSpeed = { x: "0.01", y: "0.01" };
    const invalidateLive = () => { liveEpoch++; liveSelection = null; reviewNote = ""; };
    const stageIdle = () => !jog?.active && (!api?.consoleRequest || Boolean(stage?.connected && Date.now() - stage._receivedAt <= 1500 && stage.motors?.every(motor => motor.mode === "idle")));
    const focusROI = { x: "0.1", y: "0.1", width: "0.8", height: "0.8" };
    const h = (tag, props, ...children) => api.el(tag, props, ...children);
    const t = (key, vars = {}) => (i18n[api.lang?.() || "en"]?.[key] || i18n.en[key] || key).replace(/\{(\w+)\}/g, (_, name) => String(vars[name] ?? ""));
    const busy = () => pending || ["running", "moving", "focusing", "capturing", "settling", "stopping"].includes(state?.operation?.status);
    const writable = () => available && state?.has_control === true && (!api.owns || (api.owns("stage") && api.owns("microscope"))) && !jog?.active && !busy();
    const jogWritable = () => available && (api.owns ? api.owns("stage") : state?.has_control === true) && !busy();
    const metadataWritable = () => available && !busy();
    const kind = () => section === "offset" ? "offset" : "xy";
    const calibration = value => state?.calibration?.[value] || {};
    const lensProgress = (value = kind(), lens = reviewLens) => calibration(value).progress?.[lens] || {};
    const points = lens => calibration("xy").progress?.[lens]?.points || [];
    const shown = () => historical ? { ...historical.point, id: historical.point.observation_id, objective: historical.objective } : state?.observation;
    const markKey = () => historical ? "sample:" + calibration("xy").draft?.id + ":" + historical.objective + ":" + historical.point.id : "frame:" + state?.observation?.id;
    const mark = () => { const key = markKey(); if (!marks.has(key)) marks.set(key, historical ? historical.point.pixel.map(String) : ["", ""]); return marks.get(key); };
    const pixel = () => mark().map(numeric);
    const button = (key, action, role = key, extra = "") => h("button", { type: "button", class: "ss-button " + extra, text: t(key), "data-role": "ss-" + role, onclick: action });
    const field = (key, input) => h("label", { class: "ss-field" }, h("span", { text: t(key) }), input);
    const text = (node, value) => { if (node.textContent !== String(value)) node.textContent = String(value); };
    const operationFailure = () => ["failed", "cancelled"].includes(state?.operation?.status) ? JSON.stringify(state.operation) : "";
    function clearMessage() { dismissedPollError = error; error = ""; dismissedOperation = operationFailure(); render(); }
    function beginAttempt() { error = ""; dismissedPollError = dismissedOperation = ""; }
    const input = (role, value, handler) => h("input", { type: "text", inputmode: "decimal", value, "data-role": "ss-" + role, oninput: event => handler(event.target.value) });
    function syncName(value, force = false) {
      const form = names[value];
      if (force || !form.initialized) {
        form.value = calibration(value).draft?.name || state?.defaults?.[value] || defaultName(value, new (environment.Date || Date)());
        form.dirty = false; form.dataDirty = false; form.initialized = true;
        if (nodes.name && value === kind()) nodes.name.value = form.value;
      }
    }
    function apply(value) {
      const previousMark = markKey(), newFrame = state?.observation?.id !== value?.observation?.id, changedLens = state?.objective !== value?.objective, changedDraft = calibration("xy").draft?.id !== value?.calibration?.xy?.draft?.id;
      if (changedLens || (state?.has_control && !value?.has_control)) invalidateLive();
      state = value; available = availabilityKnown = true; dismissedPollError = "";
      if (operationFailure() !== dismissedOperation) dismissedOperation = "";
      if (changedDraft) historical = null;
      for (const value of KINDS) syncName(value);
      if (newFrame && followCapture) { historical = null; followCapture = false; reviewLens = state?.observation?.objective || reviewLens; }
      if (changedLens && !historical && LENSES.includes(state?.objective)) reviewLens = state.objective;
      if (historical && !points(historical.objective).some(point => point.id === historical.point.id)) historical = null;
      if (newFrame && liveSelection && liveSelection.epoch === liveEpoch && visible && state?.has_control && state?.observation?.objective === liveSelection.objective) {
        const image = state.observation, selection = liveSelection; historical = null; liveSelection = null;
        if (Math.abs(selection.aspect - image.width / image.height) < 1e-9) {
          marks.set(markKey(), selection.point.map((value, index) => String(Math.min((index ? image.height : image.width) - 1, Math.round(value * (index ? image.height : image.width) * 100) / 100))));
          reviewNote = "reviewHint";
        } else { marks.set(markKey(), ["", ""]); reviewNote = "reviewMismatch"; }
      }
      if (["failed", "cancelled", "stopped"].includes(state?.operation?.status)) invalidateLive();
      if (previousMark !== markKey()) syncMarkInputs();
      render();
    }
    function changeSection(value) { invalidateLive(); jog?.stop(); section = value; jog?.setVisible(visible && section !== "acquisition"); historical = null; tableSignature = profileSignature = progressSignature = ""; if (nodes.name) nodes.name.value = names[kind()].value; syncMarkInputs(); render(); }
    function build() {
      nodes = {}; tableSignature = profileSignature = progressSignature = selectionSignature = "";
      nodes.tabs = Object.fromEntries(["acquisition", "xy", "offset"].map(key => [key, button(key, () => changeSection(key), "tab-" + key)]));
      for (const [key, node] of Object.entries(nodes.tabs)) { node.setAttribute("role", "tab"); node.setAttribute("aria-controls", "ss-panel-" + key); node.setAttribute("id", "ss-tab-" + key); }
      nodes.control = button("take", control); nodes.demo = h("span", { class: "ss-badge", text: t("demo") });
      nodes.statusText = h("span", { "data-role": "ss-status-text" });
      nodes.operationDismiss = h("button", { type: "button", class: "lc-button lc-message-dismiss", text: t("dismiss"), "data-role": "ss-dismiss-operation", onclick: clearMessage });
      nodes.status = h("div", { class: "ss-status ss-message-row", role: "status", "aria-live": "polite", "data-role": "ss-status" }, nodes.statusText, nodes.operationDismiss);
      nodes.errorText = h("span", { "data-role": "ss-error-message" });
      nodes.error = h("div", { class: "ss-status ss-error ss-message-row", role: "alert", "data-role": "ss-error" }, nodes.errorText,
        h("button", { type: "button", class: "lc-button lc-message-dismiss", text: t("dismiss"), "data-role": "ss-dismiss", onclick: clearMessage }));
      nodes.stageHelp = h("div", { class: "ss-status ss-error", role: "status", "data-role": "ss-stage-help" });
      nodes.stops = h("div", { class: "ss-status", role: "status", "data-role": "ss-stop-results" });
      nodes.image = h("img", { class: "ss-image", alt: t("raw"), "data-role": "ss-image", onerror: () => { failedImage = nodes.image.getAttribute("src"); render(); }, onclick: event => {
        const image = shown(); if (!image || busy() || !stageIdle()) return;
        const selected = pixelAt(event, nodes.image.getBoundingClientRect(), image.width, image.height);
        if (selected) { marks.set(markKey(), selected.map(value => String(Math.round(value * 100) / 100))); syncMarkInputs(); renderPoint(); }
      } });
      nodes.marker = h("span", { class: "ss-marker", "aria-hidden": "true" });
      nodes.imageWrap = h("div", { class: "ss-image-wrap" }, nodes.image, nodes.marker);
      nodes.empty = h("p", { class: "ss-empty", text: t("empty") });
      nodes.historyNote = h("p", { class: "ss-status ss-error", text: t("historical"), "data-role": "ss-historical" });
      nodes.latest = button("latest", () => { historical = null; syncMarkInputs(); tableSignature = ""; render(); });
      nodes.position = Object.fromEntries(["x", "y", "insert"].map(key => [key, h("strong", { "data-role": "ss-position-" + key })]));
      nodes.details = h("dl", { class: "ss-details" });
      nodes.pixelX = input("pixel-x", mark()[0], value => { mark()[0] = value; renderPoint(); });
      nodes.pixelY = input("pixel-y", mark()[1], value => { mark()[1] = value; renderPoint(); });
      nodes.record = button("record", recordPoint, "record", "ss-primary"); nodes.savePoint = button("savePoint", savePoint); nodes.center = button("center", recordCenter, "center", "ss-primary");
      nodes.pointNote = h("p", { class: "ss-muted", "data-role": "ss-point-note" });
      nodes.reviewNote = h("p", { class: "ss-status", "data-role": "ss-review-note" });
      const evidence = h("section", { class: "ss-card ss-evidence-card" }, h("h2", { text: t("raw") }), nodes.reviewNote, nodes.historyNote, nodes.latest,
        h("div", { class: "ss-evidence" }, nodes.imageWrap, nodes.empty),
        h("div", { class: "ss-readings" }, ...Object.entries(nodes.position).map(([key, node]) => h("div", { class: "ss-reading" }, h("span", { class: "ss-muted", text: key === "insert" ? "Insert" : key.toUpperCase() }), node, h("small", { class: "ss-muted", text: "rot" })))),
        nodes.details, h("p", { class: "ss-muted", text: t("pointHint") }), h("div", { class: "ss-fields" }, field("pixelX", nodes.pixelX), field("pixelY", nodes.pixelY)),
        h("div", { class: "ss-row" }, nodes.record, nodes.savePoint, nodes.center), nodes.pointNote);
      const liveFactory = environment.LabCameras?.tile || environment.LabCameraTiles?.tile;
      if (!liveTile && liveFactory) {
        liveTile = liveFactory("microscope", { api, large: true, preferH264: true });
        liveTile.addEventListener("click", liveClick);
      }
      nodes.jogButtons = {}; nodes.jogLimits = {};
      const jogFields = ["x", "y"].map(axis => {
        const speed = input("jog-speed-" + axis, jogSpeed[axis], value => { jogSpeed[axis] = value; renderJog(); });
        nodes.jogLimits[axis] = h("span", { class: "ss-muted" });
        return h("label", { class: "ss-field" }, h("span", { text: axis.toUpperCase() + " · " + t("speed") }), speed, nodes.jogLimits[axis]);
      });
      const directions = { left: ["x", "cw"], right: ["x", "ccw"], up: ["y", "ccw"], down: ["y", "cw"] };
      for (const [name, [axis, direction]] of Object.entries(directions)) nodes.jogButtons[name] = h("button", { type: "button", class: "ss-button", text: t(name), "data-role": "ss-jog-" + name,
        onpointerdown: event => { if (section !== "acquisition" && !liveSelection && jogWritable()) jog?.start(axis, direction, jogSpeed[axis], event); }, onpointerup: () => jog?.stop(), onpointercancel: () => jog?.stop(), onlostpointercapture: () => jog?.stop(), oncontextmenu: event => { event.preventDefault(); jog?.stop(); } });
      nodes.jogHelp = h("p", { class: "ss-muted" });
      nodes.jogPanel = h("section", { class: "ss-stack ss-divider", "data-role": "ss-jog-panel" }, h("h3", { text: t("jog") }), h("div", { class: "ss-fields" }, ...jogFields), h("div", { class: "ss-row ss-jog" }, ...Object.values(nodes.jogButtons)), nodes.jogHelp);
      const live = h("section", { class: "ss-card ss-live-card" }, h("h2", { text: t("live") }), liveTile || h("p", { text: t("liveUnavailable") }), h("p", { class: "ss-muted", text: t("liveHelp") }),
        nodes.jogPanel);
      nodes.lens = h("select", { value: selectedLens, "data-role": "ss-objective", onchange: event => { invalidateLive(); selectedLens = event.target.value; } }, ...LENSES.map(lens => h("option", { value: lens, text: lens })));
      nodes.selectLens = button("selectObjective", () => command("objective", { objective: selectedLens }));
      nodes.focus = button("autofocus", autofocus); nodes.capture = button("capture", capture, "capture", "ss-primary");
      const roiFields = Object.entries(focusROI).map(([key, value]) => field("roi" + key[0].toUpperCase() + key.slice(1), input("roi-" + key, value, next => { focusROI[key] = next; })));
      const acquisition = h("section", { class: "ss-card" }, h("h2", { text: t("microscopeControls") }), field("objective", nodes.lens), nodes.selectLens, nodes.focus, nodes.capture,
        h("details", {}, h("summary", { text: t("focusRegion") }), h("p", { class: "ss-muted", text: t("roiNote") }), h("div", { class: "ss-fields" }, ...roiFields)), h("p", { class: "ss-muted", text: t("focusNote") }));
      nodes.selects = {}; nodes.selectionInfo = {};
      nodes.acquisition = h("section", { class: "ss-card", role: "tabpanel", id: "ss-panel-acquisition", "aria-labelledby": "ss-tab-acquisition" }, h("h2", { text: t("selectedProfiles") }), ...KINDS.flatMap(value => {
        nodes.selects[value] = h("select", { "data-role": "ss-select-" + value, onchange: event => command("profile/select", { kind: value, id: event.target.value || null }, false) });
        nodes.selectionInfo[value] = h("p", { class: "ss-status", "data-role": "ss-selected-" + value });
        return [field(value + "Select", nodes.selects[value]), nodes.selectionInfo[value]];
      }), h("p", { class: "ss-muted", text: t("selectedHelp") }));
      nodes.next = h("p", { "data-role": "ss-next" }); nodes.count = h("strong", { "data-role": "ss-point-count" }); nodes.guide = h("p", { class: "ss-muted" });
      nodes.lensTabs = Object.fromEntries(LENSES.map(lens => [lens, h("button", { type: "button", class: "ss-button", text: lens, "data-role": "ss-review-" + lens, onclick: () => { invalidateLive(); jog?.stop(); reviewLens = lens; historical = null; syncMarkInputs(); tableSignature = ""; render(); } })]));
      nodes.fit = h("div", { class: "ss-status", "data-role": "ss-fit" }); nodes.draftCompatibility = h("p", { class: "ss-status ss-error", "data-role": "ss-draft-compatibility" });
      nodes.table = h("div", { class: "ss-table-wrap", "data-role": "ss-samples" }); nodes.progress = h("ul", { class: "ss-progress", "data-role": "ss-progress" });
      nodes.calibration = h("section", { class: "ss-card" }, nodes.guide, h("div", { class: "ss-next" }, h("div", { class: "ss-toolbar-inline" }, h("h3", { text: t("next") }), nodes.count), nodes.next),
        h("a", { class: "ss-button ss-motion-link", href: "#motion", text: t("motion"), "data-role": "ss-motion" }), h("p", { class: "ss-muted", text: t("motionNote") }),
        h("div", { class: "ss-row", "aria-label": t("objective") }, ...Object.values(nodes.lensTabs)), nodes.fit, nodes.draftCompatibility, nodes.table, nodes.progress);
      nodes.name = h("input", { type: "text", value: names[kind()].value, maxlength: 120, "data-role": "ss-name", oninput: event => { names[kind()].value = event.target.value; names[kind()].dirty = true; renderDraftState(); } });
      nodes.newProfile = button("new", () => profileAction("profile/new")); nodes.save = button("save", () => saveProfile(false), "save", "ss-primary"); nodes.copy = button("copy", () => saveProfile(true));
      nodes.draftState = h("span", { class: "ss-muted", "data-role": "ss-draft-state" });
      nodes.upload = h("input", { type: "file", accept: "application/json,.json", "data-role": "ss-upload", onchange: upload }); nodes.profiles = h("ul", { class: "ss-profiles", "data-role": "ss-profiles" }); nodes.profileTitle = h("h2");
      nodes.profileCard = h("section", { class: "ss-card" }, nodes.profileTitle, nodes.draftState, field("name", nodes.name), h("div", { class: "ss-row" }, nodes.newProfile, nodes.save, nodes.copy), h("p", { class: "ss-muted", text: t("profileHelp") }), field("upload", nodes.upload), nodes.profiles);
      nodes.legacyList = h("ul", { class: "ss-profiles" }); nodes.legacy = h("details", { class: "ss-card" }, h("summary", { text: t("legacy") }), h("p", { class: "ss-muted", text: t("legacyHelp") }), nodes.legacyList);
      host.replaceChildren(h("div", { class: "ss-toolbar" }, h("div", { class: "ss-tabs", role: "tablist", "aria-label": t("title") }, ...Object.values(nodes.tabs)), h("div", { class: "ss-row" }, nodes.demo, nodes.control, button("stop", stop, "stop", "ss-stop"))),
        nodes.status, nodes.error, nodes.stageHelp, nodes.stops, h("div", { class: "ss-grid" }, h("div", { class: "ss-stack" }, live, evidence), h("div", { class: "ss-stack" }, acquisition, nodes.acquisition, nodes.calibration)), nodes.profileCard, nodes.legacy);
      render();
    }
    function syncMarkInputs() { if (nodes.pixelX) { nodes.pixelX.value = mark()[0]; nodes.pixelY.value = mark()[1]; } }
    function renderPoint() {
      if (!nodes.record) return;
      const image = shown(), values = pixel(), valid = validPixel(values, image);
      nodes.marker.hidden = !valid;
      if (valid) nodes.marker.setAttribute("style", `left:${values[0] / image.width * 100}%;top:${values[1] / image.height * 100}%`);
      const recorded = points(image?.objective).some(point => point.observation_id === image?.id);
      nodes.record.hidden = section !== "xy" || Boolean(historical); nodes.savePoint.hidden = section !== "xy" || !historical; nodes.center.hidden = section !== "offset";
      nodes.record.disabled = !stageIdle() || !writable() || state?.stage_ready === false || !valid || recorded || state?.observation?.capture_kind !== "xy";
      nodes.savePoint.disabled = !stageIdle() || !metadataWritable() || !valid || !historical;
      nodes.center.disabled = !stageIdle() || !writable() || state?.stage_ready === false || !valid || Boolean(historical) || state?.observation?.capture_kind !== "offset" || Math.hypot(values[0] - image.width / 2, values[1] - image.height / 2) > 10;
      text(nodes.pointNote, section !== "acquisition" && !historical && state?.observation?.capture_kind !== kind() ? t("captureHere") : section === "offset" ? t("centerTolerance") : section === "xy" && recorded && !historical ? t("alreadyRecorded") : "");
    }
    function bindingMessage(value) { if (!value) return t("unknown"); if (value.compatible) return t("compatible"); const differences = value.mismatches || []; return differences.includes("fresh_capture_required") ? t("freshCapture") : t("mismatch") + (differences.length ? ": " + differences.join("; ") : ""); }
    function readiness(item) { return t(item?.ready || item?.complete ? "ready" : "incomplete"); }
    function renderSelection() {
      const signature = JSON.stringify(KINDS.map(value => [calibration(value).profiles, calibration(value).selected_id, calibration(value).compatibility, busy(), available]));
      if (signature === selectionSignature) return; selectionSignature = signature;
      for (const value of KINDS) {
        const current = calibration(value), list = current.profiles || [], chosen = list.find(item => item.id === current.selected_id);
        nodes.selects[value].replaceChildren(h("option", { value: "", text: t("none") }), ...list.map(item => h("option", { value: item.id, text: `${item.name} · ${readiness(item)}` })));
        nodes.selects[value].value = current.selected_id || ""; nodes.selects[value].disabled = !metadataWritable();
        text(nodes.selectionInfo[value], chosen ? `${chosen.name} · ${readiness(chosen)} · ${bindingMessage(current.compatibility)}` : t("notSelected"));
      }
    }
    function renderDraftState() { if (nodes.draftState) text(nodes.draftState, t("editing") + ": " + t(names[kind()].dirty || names[kind()].dataDirty || calibration(kind()).dirty ? "unsaved" : calibration(kind()).loaded_revision != null ? "saved" : "newDraft")); }
    function renderProfiles() {
      const current = calibration(kind()), signature = JSON.stringify([kind(), current.profiles, current.loaded_revision, current.draft?.id, state?.legacy_profiles, busy(), available]);
      renderDraftState(); text(nodes.profileTitle, t(kind() + "Profiles"));
      nodes.newProfile.disabled = !metadataWritable(); nodes.save.disabled = !metadataWritable() || !current.draft; nodes.copy.disabled = !metadataWritable() || !current.draft; nodes.upload.disabled = !metadataWritable();
      if (signature === profileSignature) return; profileSignature = signature;
      nodes.profiles.replaceChildren(...((current.profiles || []).length ? current.profiles.map(profile => {
        const edit = button("editProfile", () => profileAction("profile/load", { id: profile.id }), "edit-profile-" + profile.id);
        const downloadButton = button("download", () => download(kind(), profile), "download-" + profile.id);
        const remove = button("remove", () => profileAction("profile/delete", { id: profile.id }), "delete-profile-" + profile.id);
        edit.disabled = remove.disabled = !metadataWritable();
        return h("li", { class: "ss-profile" }, h("div", {}, h("strong", { text: profile.name || profile.id }), h("p", { class: "ss-muted", text: readiness(profile) })), h("div", { class: "ss-row" }, edit, downloadButton, remove));
      }) : [h("li", { class: "ss-muted", text: t("noProfiles") })]));
      nodes.legacy.hidden = !(state?.legacy_profiles?.length) || section === "acquisition";
      nodes.legacyList.replaceChildren(...(state?.legacy_profiles || []).map(profile => h("li", { class: "ss-profile" }, h("strong", { text: profile.name || profile.id }), ...KINDS.map(value => {
        const action = button(value === "xy" ? "importXY" : "importOffset", () => profileAction("profile/import-legacy", { id: profile.id }, value), "import-" + value + "-" + profile.id); action.disabled = !metadataWritable(); return action;
      }))));
    }
    function inspectPoint(lens, point) { historical = { objective: lens, point }; reviewLens = lens; syncMarkInputs(); tableSignature = ""; render(); }
    function renderTable() {
      const current = lensProgress(), signature = JSON.stringify([kind(), reviewLens, current, historical?.point.id, available, busy()]);
      if (signature === tableSignature) return; tableSignature = signature;
      if (kind() === "xy") {
        const records = current.points || [];
        if (!records.length) { nodes.table.replaceChildren(h("p", { class: "ss-muted", text: t("noSamples") })); return; }
        nodes.table.replaceChildren(h("table", { class: "ss-table" }, h("thead", {}, h("tr", {}, ...["sample", "position", "pixel"].map(key => h("th", { scope: "col", text: t(key) })), h("th", { scope: "col", text: "" }))), h("tbody", {}, ...records.map((point, index) => {
          const edit = button("editPoint", () => inspectPoint(reviewLens, point), "edit-point-" + point.id);
          edit.setAttribute("aria-pressed", String(historical?.point.id === point.id));
          const remove = button("deletePoint", () => command("calibration/point-delete", { objective: reviewLens, id: point.id }, false), "delete-point-" + point.id); remove.disabled = !metadataWritable();
          return h("tr", {}, h("td", {}, h("strong", { text: String(index + 1) }), h("small", { text: timestamp(point.captured_at) })), h("td", { text: `${number(point.position_rotations?.x)} / ${number(point.position_rotations?.y)}` }), h("td", { text: `${number(point.pixel?.[0])} / ${number(point.pixel?.[1])}` }), h("td", {}, h("div", { class: "ss-row" }, edit, remove)));
        }))));
      } else {
        const records = current.pairs || current.fit?.pairs || [];
        nodes.table.replaceChildren(...(records.length ? records.map((pair, index) => {
          const remove = button("deletePair", () => command("offset/pair-delete", { objective: reviewLens, index }, false), "delete-pair-" + index); remove.disabled = !metadataWritable();
          return h("div", { class: "ss-profile" }, h("span", { text: `${index + 1} · 5x: ${number(pair.base_5x_rotations?.[0])} / ${number(pair.base_5x_rotations?.[1])} → ${reviewLens}: ${number(pair.lens_rotations?.[0])} / ${number(pair.lens_rotations?.[1])} rot` }), remove);
        }) : [h("p", { class: "ss-muted", text: t("noPairs") })]));
      }
    }
    function renderCalibration() {
      const current = lensProgress(), count = (current.points || []).length, fit = current.fit;
      nodes.calibration.hidden = section === "acquisition"; nodes.calibration.setAttribute("id", "ss-panel-" + kind()); nodes.calibration.setAttribute("role", "tabpanel"); nodes.calibration.setAttribute("aria-labelledby", "ss-tab-" + kind());
      text(nodes.guide, t(kind() === "xy" ? "xyGuide" : "offsetGuide"));
      for (const [lens, node] of Object.entries(nodes.lensTabs)) node.setAttribute("aria-pressed", String(lens === reviewLens));
      if (kind() === "xy") {
        text(nodes.count, reviewLens + " · " + t("pointCount", { count }));
        text(nodes.next, t(count < 4 ? "step" + count : fit?.ready || current.ready ? "step4" : "reviewFit"));
        text(nodes.fit, `${t("fit")}: ${t(fit?.ready || current.ready ? "ready" : count >= 3 && fit?.matrix_px_per_rotation ? "estimate" : "incomplete")}` + (fit ? ` · ${t("rms")}: ${number(fit.rms_px)} px · ${t("maximum")}: ${number(fit.max_px)} px` : "") + (fit?.message ? " · " + fit.message : ""));
      } else {
        const base = calibration("offset").pending_center, missing = ["20x", "50x"].filter(lens => !base?.used?.includes(lens));
        text(nodes.count, t("pendingCenter") + ": " + (base ? base.position.map(number).join(" / ") + " rot" : t("none")));
        text(nodes.next, t(!base ? "offsetBase" : missing.length ? "offsetLens" : "offsetAgain", { lenses: missing.join(", ") }));
        const values = fit || current;
        text(nodes.fit, `${reviewLens} · ${t("pairs")}: ${current.offset_count ?? (current.pairs || []).length} · ${readiness(current)}\n${t("offsetMean")}: ${(values.offset_rotations || []).map(number).join(" / ") || "—"} · ${t("repeatability")}: ${number(values.repeatability_rms_rotations)}`);
      }
      nodes.draftCompatibility.hidden = !calibration(kind()).draft || calibration(kind()).draft_compatibility?.compatible !== false;
      text(nodes.draftCompatibility, bindingMessage(calibration(kind()).draft_compatibility));
      renderTable();
      const signature = JSON.stringify([kind(), calibration(kind()).progress]);
      if (signature !== progressSignature) {
        progressSignature = signature;
        nodes.progress.replaceChildren(...(kind() === "xy" ? LENSES : ["20x", "50x"]).map(lens => { const data = lensProgress(kind(), lens); return h("li", {}, h("strong", { text: `${lens} · ${readiness(data)}` }), h("span", { class: "ss-muted", text: kind() === "xy" ? t("pointCount", { count: (data.points || []).length }) : t("pairs") + ": " + (lens === "5x" ? "—" : data.offset_count ?? 0) })); }));
      }
    }
    function render() {
      if (!nodes.status) return;
      nodes.demo.hidden = !state?.demo; text(nodes.control, t(state?.has_control ? "release" : "take")); nodes.control.disabled = !available || busy();
      const failure = operationFailure(), operationMessage = failure && failure === dismissedOperation ? "" : state?.operation?.message;
      text(nodes.statusText, !available ? t(availabilityKnown ? "unavailable" : "loading") : operationMessage || (busy() ? t("busy") : t(state?.operation?.status || "idle")));
      nodes.operationDismiss.hidden = !available || !failure || !operationMessage;
      nodes.error.hidden = !error; text(nodes.errorText, error); nodes.stops.hidden = !stopResults;
      nodes.stageHelp.hidden = section === "acquisition" || state?.stage_ready !== false;
      text(nodes.stageHelp, state?.stage_message || t("motionNote"));
      if (stopResults) text(nodes.stops, [t("stopResults"), ...["stage", "microscope"].map(key => t(key) + ": " + (stopResults[key]?.outcome || stopResults[key]?.stop || stopResults[key] || "unknown"))].join(" · "));
      for (const [key, tab] of Object.entries(nodes.tabs)) tab.setAttribute("aria-selected", String(key === section));
      nodes.jogPanel.hidden = section === "acquisition";
      nodes.acquisition.hidden = section !== "acquisition"; nodes.profileCard.hidden = section === "acquisition";
      for (const node of [nodes.focus, nodes.capture, nodes.selectLens]) node.disabled = !writable();
      if (!stageIdle() || (section !== "acquisition" && state?.stage_ready === false)) nodes.capture.disabled = true;
      if (jog?.active) { nodes.focus.disabled = true; nodes.selectLens.disabled = true; }
      nodes.reviewNote.hidden = !reviewNote && !liveSelection; text(nodes.reviewNote, liveSelection ? t("liveWaiting") : reviewNote ? t(reviewNote) : "");
      renderJog();
      const image = shown(), url = image?.image_url, imageSafe = typeof url === "string" && url.startsWith("/") && !url.startsWith("//");
      const imageAvailable = imageSafe && failedImage !== url;
      nodes.imageWrap.hidden = !imageAvailable; nodes.empty.hidden = imageAvailable; nodes.historyNote.hidden = nodes.latest.hidden = !historical;
      text(nodes.empty, imageSafe && failedImage === url ? t("imageUnavailable") : t("empty"));
      if (imageSafe && nodes.image.getAttribute("src") !== url) nodes.image.setAttribute("src", url);
      for (const [axis, node] of Object.entries(nodes.position)) text(node, number(image?.position_rotations?.[axis]));
      const details = [["currentObjective", image?.objective], ["dimensions", image ? `${image.width} × ${image.height} px` : null], ["frame", image ? `${image.frame_id ?? "—"} / ${image.camera_session ?? "—"}` : null], ["focus", typeof image?.focus === "object" ? t(image.focus.status || (image.focus.verified === true ? "verified" : "unverified")) : image?.focus], ["source", image ? (image.demo || state?.demo ? "DEMO · " : "") + timestamp(image.captured_at) : null]];
      nodes.details.replaceChildren(...details.flatMap(([key, value]) => [h("dt", { text: t(key) }), h("dd", { text: value || t("unknown") })]));
      renderSelection(); renderCalibration(); renderProfiles(); renderPoint();
    }
    function renderJog() {
      if (!nodes.jogButtons) return;
      for (const [name, node] of Object.entries(nodes.jogButtons)) {
        const axis = name === "left" || name === "right" ? "x" : "y", limits = jog?.limits(axis), speed = numeric(jogSpeed[axis]);
        const active = jog?.active, direction = name === "left" || name === "down" ? "cw" : "ccw";
        node.disabled = active ? !(active.axis === axis && active.direction === direction) : !jog?.ready(axis) || !jogWritable() || Boolean(liveSelection) || speed === null || speed < limits?.min || speed > limits?.max;
      }
      for (const axis of ["x", "y"]) { const limits = jog?.limits(axis); text(nodes.jogLimits[axis], limits ? `${limits.min}–${limits.max} rot/s` : "—"); }
      const owned = api.owns ? api.owns("stage") : state?.has_control === true;
      const unavailableAxes = ["x", "y"].filter(axis => !jog?.ready(axis)).map(axis => axis.toUpperCase());
      text(nodes.jogHelp, t(!owned ? "jogTake" : busy() || liveSelection ? "jogWait" : jog?.active ? "jogHelp"
        : unavailableAxes.length ? "jogAxisUnavailable" : "jogHelp", { axes: unavailableAxes.join(" / ") }));
    }
    async function refreshStage() {
      if (!api.consoleRequest || stagePolling) return;
      stagePolling = true;
      try { const value = await api.consoleRequest("/api/console/ws/motion/state"); stage = value.stage ? { ...value.stage, _receivedAt: Date.now() } : null; }
      catch { stage = null; }
      finally { stagePolling = false; jog?.update(); if (!stageIdle()) invalidateLive(); render(); }
    }
    async function liveClick(event) {
      if (event.target?.closest?.("button,a,input") || !visible || !writable() || !stageIdle() || state?.stage_ready === false) return;
      const media = liveTile?.querySelector?.("video:not([hidden])") || liveTile?.querySelector?.("img:not([hidden])");
      if (!media || (media.tagName?.toLowerCase() === "video" && media.readyState < 2)) return;
      const width = media.videoWidth || media.naturalWidth, height = media.videoHeight || media.naturalHeight;
      const point = containPoint(event, media.getBoundingClientRect(), width, height); if (!point) return;
      invalidateLive(); const epoch = liveEpoch;
      liveSelection = { point, aspect: width / height, epoch, objective: state?.objective }; reviewNote = ""; followCapture = true;
      if (!await command("capture", section === "acquisition" ? {} : { kind: kind() })) { if (epoch === liveEpoch) invalidateLive(); followCapture = false; render(); }
    }
    async function refresh() {
      if (polling || pending) return; polling = true; const version = generation;
      try { const value = await api.request("state"); if (version === generation) { error = ""; apply(value); } }
      catch (failure) { if (version === generation) { available = false; availabilityKnown = true; invalidateLive(); if (failure.message !== dismissedPollError) dismissedPollError = ""; error = failure.message === dismissedPollError ? "" : failure.message; render(); } }
      finally { polling = false; }
    }
    async function command(path, data, equipment = true, after) {
      if (equipment ? !writable() : !metadataWritable()) return;
      pending = true; beginAttempt(); const version = ++generation; render();
      try { const value = await api.request(path, data, { timeout: 45000 }); if (version === generation) { if (path.startsWith("calibration/")) names.xy.dataDirty = true; if (path.startsWith("offset/")) names.offset.dataDirty = true; apply(value); after?.(); } return true; }
      catch (failure) { if (version === generation) { error = failure.message; available = false; } return false; }
      finally { pending = false; render(); }
    }
    async function stop() {
      invalidateLive(); jog?.stop(); const version = ++generation; beginAttempt();
      try { const value = await api.request("stop", {}, { timeout: 45000 }); if (version === generation) { stopResults = value.stop || { stage: "unknown", microscope: "unknown" }; apply(value); } }
      catch (failure) { if (version === generation) { stopResults = { stage: "unknown", microscope: "unknown" }; error = failure.message; render(); } }
    }
    async function control() {
      if (!metadataWritable()) return; invalidateLive(); jog?.stop(); pending = true; ++generation; beginAttempt(); render(); let controlError = "";
      try { const action = state?.has_control ? "release" : "take"; for (const device of ["stage", "microscope"]) await api[action](device); }
      catch (failure) { controlError = failure.message; }
      finally { pending = false; await refresh(); if (controlError) error = controlError; render(); }
    }
    function autofocus() {
      const region = Object.fromEntries(Object.entries(focusROI).map(([key, value]) => [key, numeric(value)]));
      if (!(region.x >= 0 && region.y >= 0 && region.width > 0 && region.height > 0 && region.x !== null && region.y !== null && region.x + region.width <= 1 && region.y + region.height <= 1)) { error = t("roiError"); render(); return; }
      return command("autofocus", { focus_roi: region });
    }
    async function capture() { invalidateLive(); if (!stageIdle()) return; followCapture = true; if (!await command("capture", section === "acquisition" ? {} : { kind: kind() })) followCapture = false; }
    function recordPoint() {
      if (!stageIdle() || state?.stage_ready === false || !validPixel(pixel(), state?.observation)) { error = t("noPoint"); render(); return; }
      return command("calibration/point", { observation_id: state.observation.id, pixel: pixel() });
    }
    function savePoint() {
      if (!stageIdle() || !historical || !validPixel(pixel(), shown())) return;
      return command("calibration/point-edit", { objective: historical.objective, id: historical.point.id, pixel: pixel() }, false);
    }
    function recordCenter() { if (!stageIdle() || state?.stage_ready === false || !validPixel(pixel(), state?.observation)) return; return command("offset/center", { observation_id: state.observation.id, pixel: pixel() }); }
    function profileAction(path, extra = {}, value = kind()) {
      const data = { kind: value, ...extra }, deletingCurrent = path === "profile/delete" && extra.id === calibration(value).draft?.id;
      if (path === "profile/new") data.name = names[value].dirty && names[value].value.trim() ? names[value].value.trim() : state?.defaults?.[value] || defaultName(value);
      return command(path, data, false, () => { if (path !== "profile/delete" || deletingCurrent) { if (value === "xy") for (const key of marks.keys()) if (key.startsWith("sample:")) marks.delete(key); syncName(value, true); historical = null; syncMarkInputs(); } });
    }
    function saveProfile(asNew) {
      const value = kind(), name = names[value].value.trim();
      if (!name) { error = t("nameError"); render(); return; }
      const data = { kind: value, name, as_new: asNew };
      if (!asNew && calibration(value).loaded_revision != null) data.expected_revision = calibration(value).loaded_revision;
      return command("profile/save", data, false, () => syncName(value, true));
    }
    async function upload(event) {
      const value = kind(), file = event.target.files?.[0]; event.target.value = ""; if (!file) return;
      if (file.size > MAX_UPLOAD) { error = t("fileSize"); render(); return; }
      let profile; try { profile = await file.text(); JSON.parse(profile); } catch { error = t("fileError"); render(); return; }
      return profileAction("profile/upload", { profile }, value);
    }
    async function download(value, profile) {
      try {
        const result = await api.request(`profile/${value}/${encodeURIComponent(profile.id)}`);
        const url = environment.URL.createObjectURL(new environment.Blob([JSON.stringify(result, null, 2) + "\n"], { type: "application/json" }));
        try { const link = h("a", { href: url, download: (profile.name || value).replace(/[^a-zA-Z0-9_-]+/g, "-") + ".json" }); environment.document?.body?.append?.(link); link.click(); link.remove?.(); }
        finally { environment.URL.revokeObjectURL(url); }
      } catch (failure) { error = failure.message; render(); }
    }
    return {
      id: "sample-search", i18n: {},
      mount(node, shellApi) { host = node; api = shellApi;
        jog = environment.SampleSearchJog?.create({ api, getStage: () => stage, onChange: () => { invalidateLive(); render(); }, onError: message => { error = message; render(); } });
        api.onState?.(() => { if (api.owns && (!api.owns("stage") || !api.owns("microscope"))) { invalidateLive(); jog?.update(); render(); } });
        environment.document?.addEventListener?.("visibilitychange", () => { if (environment.document.hidden) { invalidateLive(); jog?.setVisible(false); } else jog?.setVisible(visible && section !== "acquisition"); });
        build(); api.onLanguage?.(() => { jog?.stop(); invalidateLive(); build(); }); },
      async show() { visible = true; jog?.setVisible(section !== "acquisition"); await Promise.all([refresh(), refreshStage()]); if (visible && !timer) timer = environment.setInterval(() => { if (!environment.document?.hidden) refresh(); }, 1000); if (visible && !stageTimer && api.consoleRequest) stageTimer = environment.setInterval(() => { if (!environment.document?.hidden) refreshStage(); }, 250); },
      hide() { visible = false; invalidateLive(); jog?.setVisible(false); liveTile?.labCameras?.stop?.(); ++generation; environment.clearInterval(timer); environment.clearInterval(stageTimer); timer = stageTimer = null; },
      _test: { apply, refresh, refreshStage, liveClick, state: () => state, shown },
    };
  }
  return { workspace, i18n, logic: { containPoint, pixelAt, validPixel, numeric, number, timestamp, defaultName, LENSES, MAX_UPLOAD } };
});
