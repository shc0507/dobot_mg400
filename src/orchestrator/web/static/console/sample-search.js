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
    "xyGuide": "Choose the objective to calibrate. Select that lens in Microscope controls, then find a clear chip landmark with XY jog. Keep Insert fixed. Mark the same landmark at least 4 times at distinct positions spread across X and Y. Wait for the heavy stage to settle after each move.",
    "step0": "Wait for the stage to settle. Click the landmark in the live image. Review or adjust the new captured frame, then select Mark point.",
    "step1": "Hold an X arrow briefly, then release. Keep the landmark visible. Wait for the stage to settle. Click it in the live image, review the new captured frame, then select Mark point.",
    "step2": "Hold a Y arrow briefly, then release. Wait for the stage to settle. Click the same landmark in the live image, review the new captured frame, then select Mark point.",
    "step3": "Use the X and Y arrows to reach another position that differs in both X and Y. Release and wait for the stage to settle. Click the same landmark in the live image, review the new captured frame, then select Mark point.",
    "step4": "Calibration passed. Review the result and save this objective profile. Other objective profiles stay unchanged.",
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
    "xyGuide": "选择要校准的物镜，并在显微镜控制区切换到该物镜。用 XY 点动找到清晰的芯片特征点。保持插入轴不动。在至少 4 个不同的 X/Y 位置标记同一特征点，位置须沿 X 和 Y 分散。每次移动后，等待重型位移台稳定。",
    "step0": "等待位移台稳定。点击实时画面中的特征点。检查或调整新采集图像上的标记，再点击标记点。",
    "step1": "短按 X 箭头后松开，保持特征点可见。等待位移台稳定。点击实时画面中的同一特征点，检查新采集图像，再点击标记点。",
    "step2": "短按 Y 箭头后松开。等待位移台稳定。点击实时画面中的同一特征点，检查新采集图像，再点击标记点。",
    "step3": "用 X 和 Y 箭头移到两个轴位置都不同的另一处。松开后等待位移台稳定。点击实时画面中的同一特征点，检查新采集图像，再点击标记点。",
    "step4": "校准通过。检查结果并保存此物镜的配置。其他物镜的配置保持不变。",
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
  Object.assign(i18n.en, { takeStage: "Take stage control", jogTake: "Take stage control before using the arrows. Use the control button above or Motion.", jogWait: "Wait for the current operation or image capture to finish.", jogAxisUnavailable: "{axes} is not ready. Check its feedback and fault status in Motion." });
  Object.assign(i18n.zh, { takeStage: "获取位移台控制权", jogTake: "使用箭头前，请用上方控制按钮或运动页获取位移台控制权。", jogWait: "等待当前操作或图像采集完成。", jogAxisUnavailable: "{axes} 未就绪。请到运动页检查反馈和故障状态。" });
  Object.assign(i18n.en, { independent: "Each objective has its own profiles and draft. Choosing one here does not move the lens or stage.", collect: "1. Collect landmark points", calculate: "2. Calculate calibration", manage: "3. Save and manage profiles", calibrate: "Calibrate", result: "Calibration result", notCalculated: "Not calculated", calculateNext: "The points are collected. Select Calibrate to calculate and check this objective's mapping.", calculated: "Calibration passed", calculationFailed: "Calibration needs correction", minimumPoints: "Collect at least 4 points before calibration. Spread them in both X and Y.", calculationNote: "Uses all recorded points. Adding, editing, or deleting a point clears the result. Calculate again before using the profile.", errorType: "Error type", recovery: "How to fix", matrix: "Pixel-to-stage conversion", matrixHelp: "Rows: stage X, Y. Columns: image X, Y. Units: rotations per pixel.", residual: "Error (px)", pendingCalculation: "Calculate to check the mapping.", profileObjective: "Calibration objective", selectedObjective: "{lens} XY profile", savedProfiles: "Saved profiles", profileIndependent: "Save this objective independently. Incomplete drafts can be saved, but cannot be selected for Sample Search.", mismatchObjective: "This draft is for {lens}. Select that lens in Microscope controls before recording points.", combined: "Previous combined profile", combinedHelp: "Edit extracts this objective into a new profile. The original combined profile is preserved.", needRerun: "Points changed. Select Calibrate again." });
  Object.assign(i18n.zh, { independent: "每个物镜有独立的配置和草稿。此处选择物镜不会移动物镜或位移台。", collect: "1. 收集特征点", calculate: "2. 计算校准", manage: "3. 保存与管理配置", calibrate: "计算校准", result: "校准结果", notCalculated: "尚未计算", calculateNext: "已收集测量点。点击计算校准，计算并检查此物镜的映射。", calculated: "校准通过", calculationFailed: "校准需要修正", minimumPoints: "至少收集 4 个点后才能计算校准。测量位置须在 X 和 Y 方向分散。", calculationNote: "使用全部测量点。添加、修改或删除点会清除结果。使用配置前请重新计算。", errorType: "错误类型", recovery: "处理方法", matrix: "像素到位移台换算", matrixHelp: "行：位移台 X、Y。列：图像 X、Y。单位：转/像素。", residual: "误差（px）", pendingCalculation: "计算后检查映射。", profileObjective: "校准物镜", selectedObjective: "{lens} XY 配置", savedProfiles: "已保存配置", profileIndependent: "独立保存此物镜的配置。可保存未完成的草稿，但不能将其用于样品搜索。", mismatchObjective: "此草稿用于 {lens}。记录点前，请在显微镜控制区切换到此物镜。", combined: "旧版合并配置", combinedHelp: "编辑会提取此物镜并新建独立配置，原合并配置保留。", needRerun: "测量点已更改。请重新计算校准。" });
  Object.assign(i18n.en, {
    usableWarning: "Usable with warning", warningUse: "You can save and use this calibration. Review the mismatch before relying on its accuracy.", warningType: "Warning type",
    legacyMethod: "Previous paired calibration", legacyMethodHelp: "This profile keeps its paired measurements and conversion. Its points are read-only. Start a new 4-point calibration to collect new measurements.",
    newFourPoint: "New 4-point calibration", viewPoint: "View point", pairedCount: "{count} recorded points",
    pair: "Pair {pair}", pairCode: "Code", before: "A · Before move", after: "B · After move", recorded: "Recorded", emptySlot: "Not recorded",
    meanConversion: "Mean conversion · rotations per pixel", pairConversion: "Pair conversion X / Y (rot/px)", stageDelta: "Stage ΔX / ΔY (rot)", pixelDelta: "Image ΔX / ΔY (px)", pairError: "Displacement error (px)",
    approximation: "This method maps image X to stage X and image Y to stage Y separately. It does not correct axis mixing from a rotated camera."
  });
  Object.assign(i18n.zh, {
    usableWarning: "可用，但有警告", warningUse: "仍可保存并使用此校准。依赖其精度前，请检查偏差。", warningType: "警告类型",
    legacyMethod: "旧版成对校准", legacyMethodHelp: "此配置保留成对测量和换算，测量点只读。如需采集新测量，请新建 4 点校准。",
    newFourPoint: "新建 4 点校准", viewPoint: "查看测量点", pairedCount: "已记录 {count} 个点",
    pair: "第 {pair} 组", pairCode: "错误代码", before: "A · 移动前", after: "B · 移动后", recorded: "已记录", emptySlot: "未记录",
    meanConversion: "平均换算 · 转/像素", pairConversion: "本组换算 X / Y（转/像素）", stageDelta: "位移台 ΔX / ΔY（转）", pixelDelta: "图像 ΔX / ΔY（像素）", pairError: "位移误差（像素）",
    approximation: "此方法分别将图像 X 对应位移台 X、图像 Y 对应位移台 Y，不能修正相机旋转造成的轴向混合。"
  });
  Object.assign(i18n.en, { deleteCombined: "Delete combined profile", combinedScope: "Includes {lenses}. Deleting this combined profile removes it for all these objectives." });
  Object.assign(i18n.zh, { deleteCombined: "删除合并配置", combinedScope: "包含 {lenses}。删除此合并配置会同时移除这些物镜的配置。" });
  Object.assign(i18n.en, { references: "Reference images", matching: "Test matching" });
  Object.assign(i18n.zh, { references: "参考图像", matching: "匹配测试" });
  Object.assign(i18n.en, {
    coordinatePreview: "Coordinate preview", coordinateHelp: "Select a feature in the captured raw frame. Calculate its centering adjustment in encoder rotations. This calculation starts no motion.",
    calculateAdjustment: "Calculate adjustment", destination: "Destination objective", currentLens: "Captured objective", previewEmpty: "Select a feature, then calculate the adjustment.",
    previewInvalid: "The input changed. Calculate the adjustment again.", adjustment: "Centering adjustment X / Y (rotations)", predictedTarget: "Calculated position X / Y (rotations)",
    footprint: "Image span X / Y (rotations)", footprintNote: "Axis-aligned spans of the mapped raw image.", capturedPosition: "Captured X / Y / Insert (rotations)",
    observation: "Capture ID", commonPosition: "Equivalent 5x position X / Y (rotations)", destinationPosition: "{lens} position X / Y (rotations)", warnings: "Warnings",
    waiting: "Waiting for the stage to stop…", settling: "Waiting for the stage to settle…", capturing: "Capturing a raw frame…",
    binding_stage_instance: "Stage service identity changed or is unavailable.", binding_stage_reference_revision: "Stage reference changed or is unavailable.",
    binding_camera_session: "Camera session changed or is unavailable.", binding_width: "Raw image width changed.", binding_height: "Raw image height changed.",
    binding_image_space: "Image coordinates differ from the calibration.", binding_turret_profile_id: "Turret profile changed or is unavailable.",
    binding_turret_profile_revision: "Turret profile revision changed or is unavailable.", bindingUnknown: "Calibration evidence differs: {field}.",
    lensFreshCapture: "Capture a fresh {lens} frame to check this profile.", binding_insert_rotations: "Insert position differs from the calibration.",
    binding_microscope_instance: "Microscope service identity changed or is unavailable.", binding_camera_settings: "Camera settings differ from the calibration.",
    binding_calibration_incomplete: "Calibration is incomplete.", binding_no_profile_selected: "No profile is selected."
  });
  Object.assign(i18n.zh, {
    coordinatePreview: "坐标预览", coordinateHelp: "在已采集的原始图像中选择特征点，计算居中调整量。单位为编码器转数。计算不会启动运动。",
    calculateAdjustment: "计算调整量", destination: "目标物镜", currentLens: "采集时的物镜", previewEmpty: "选择特征点后计算调整量。",
    previewInvalid: "输入已更改。请重新计算调整量。", adjustment: "居中调整量 X / Y（转）", predictedTarget: "计算位置 X / Y（转）",
    footprint: "图像跨度 X / Y（转）", footprintNote: "图像映射范围沿 X、Y 轴的跨度。", capturedPosition: "采集位置 X / Y / Insert（转）",
    observation: "采集标识", commonPosition: "等效 5x 位置 X / Y（转）", destinationPosition: "{lens} 位置 X / Y（转）", warnings: "警告",
    waiting: "等待位移台停止…", settling: "等待位移台稳定…", capturing: "正在采集原始图像…",
    binding_stage_instance: "位移台服务标识已更改或不可用。", binding_stage_reference_revision: "位移台参考已更改或不可用。",
    binding_camera_session: "相机会话已更改或不可用。", binding_width: "原始图像宽度已更改。", binding_height: "原始图像高度已更改。",
    binding_image_space: "图像坐标与校准不一致。", binding_turret_profile_id: "物镜转盘配置已更改或不可用。",
    binding_turret_profile_revision: "物镜转盘配置版本已更改或不可用。", bindingUnknown: "校准记录不一致：{field}。",
    lensFreshCapture: "请采集新的 {lens} 图像以检查此配置。", binding_insert_rotations: "Insert 位置与校准不一致。",
    binding_microscope_instance: "显微镜服务标识已更改或不可用。", binding_camera_settings: "相机配置与校准不一致。",
    binding_calibration_incomplete: "校准尚未完成。", binding_no_profile_selected: "尚未选择配置。"
  });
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
  const PAIRS = ["pair-1", "pair-2", "pair-3"];
  const timestamp = value => typeof value === "number" && Number.isFinite(value) && Math.abs(value) < 8.64e12 ? new Date(value * 1000).toISOString() : typeof value === "string" ? value : "—";
  const defaultName = (kind, date = new Date()) => (kind === "xy" ? "XY Calibration " : "Lens Offsets ") + [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"), String(date.getDate()).padStart(2, "0")].join("-");
  function workspace(environment = root) {
    let api, host, nodes = {}, state = null, section = "acquisition", selectedLens = "5x", reviewLens = "5x", historical = null;
    let visible = false, timer = null, pending = false, polling = false, available = false, error = "", generation = 0, stopResults = null, followCapture = false;
    let tableSignature = "", profileSignature = "", progressSignature = "", selectionSignature = "", resultSignature = "", failedImage = null;
    let dismissedPollError = "", dismissedOperation = "", availabilityKnown = false;
    let coordinateResult = null, coordinateContext = "", coordinateChanged = false, destination = "";
    const emptyName = () => ({ value: "", dirty: false, initialized: false, dataDirty: false });
    const xyNames = Object.fromEntries(LENSES.map(lens => [lens, emptyName()]));
    const names = { get xy() { return xyNames[state?.calibration?.xy?.objective || "5x"]; }, offset: emptyName() }, marks = new Map();
    let liveTile = null, jog = null, stage = null, stagePolling = false, stageTimer = null, liveSelection = null, liveEpoch = 0, reviewNote = "", matching = null, scan = null;
    const imageOnly = () => section === "references" || section === "matching";
    const calibrationTab = () => section === "xy" || section === "offset";
    const jogSpeed = { x: "0.01", y: "0.01" };
    const invalidateLive = () => { liveEpoch++; liveSelection = null; reviewNote = ""; };
    const stageIdle = () => !jog?.active && (!api?.consoleRequest || Boolean(stage?.connected && Date.now() - stage._receivedAt <= 1500 && stage.motors?.every(motor => motor.mode === "idle")));
    const captureReady = () => !jog?.active && (!api?.consoleRequest || Boolean(stage?.connected && Date.now() - stage._receivedAt <= 1500 && !stage.locked && !stage.fault
      && !(stage.last_command?.result === "running" && /home|calibrat/.test(stage.last_command.action))
      && stage.motors?.length && stage.motors.every(motor => ["idle", "continuous", "moving"].includes(motor.mode) && !["lower", "upper", "center"].includes(motor.calibration) && (!motor.fault || motor.fault === "none"))));
    const focusROI = { x: "0.1", y: "0.1", width: "0.8", height: "0.8" };
    const h = (tag, props, ...children) => api.el(tag, props, ...children);
    const t = (key, vars = {}) => (i18n[api.lang?.() || "en"]?.[key] || i18n.en[key] || key).replace(/\{(\w+)\}/g, (_, name) => String(vars[name] ?? ""));
    const busy = () => pending || state?.scan_busy || scan?.busy() || ["running", "moving", "focusing", "waiting", "capturing", "settling", "stopping"].includes(state?.operation?.status);
    const controlDevices = () => state?.demo === true ? ["stage"] : ["stage", "microscope"];
    const ownsDevices = () => !api.owns || controlDevices().every(device => api.owns(device));
    const writable = () => available && state?.has_control === true && ownsDevices() && !jog?.active && !busy();
    const jogWritable = () => available && (api.owns ? api.owns("stage") : state?.has_control === true) && !busy();
    const metadataWritable = () => available && !busy();
    const kind = () => section === "offset" ? "offset" : "xy";
    const calibration = value => state?.calibration?.[value] || {};
    const xyObjective = () => calibration("xy").objective || "5x";
    const matchingObjective = () => section !== "xy" || state?.objective === xyObjective();
    const profileDefault = value => value === "xy" ? state?.defaults?.xy_by_objective?.[xyObjective()] || `XY Calibration ${xyObjective()} ${defaultName("xy").slice(15)}` : state?.defaults?.offset || defaultName("offset");
    const lensProfiles = (value, lens = xyObjective()) => (calibration(value).profiles || []).filter(profile => value !== "xy" || profile.objective === lens || !profile.objective && (!profile.lenses || profile.lenses.includes(lens)));
    const isComplete = (profile, lens) => profile?.complete_by_objective?.[lens] ?? profile?.complete;
    const lensProgress = (value = kind(), lens = reviewLens) => calibration(value).progress?.[lens] || {};
    const points = lens => calibration("xy").progress?.[lens]?.points || [];
    const paired = () => calibration("xy").draft?.schema_version === 3;
    const pairs = () => PAIRS.map(id => {
      const data = points(xyObjective()), a = data.find(point => point.pair_id === id && point.slot === "a"), b = data.find(point => point.pair_id === id && point.slot === "b");
      return { id, a, b, complete: Boolean(a && b) };
    });
    const conversion = value => typeof value === "number" && Number.isFinite(value) ? value.toPrecision(6) : "—";
    const axisValues = (value, formatter = number) => ["x", "y"].map(axis => formatter(value?.[axis])).join(" / ");
    const shown = () => historical ? { ...historical.point, id: historical.point.observation_id, objective: historical.objective } : state?.observation;
    const markKey = () => historical ? "sample:" + calibration("xy").draft?.id + ":" + historical.objective + ":" + historical.point.id : "frame:" + state?.observation?.id;
    const mark = () => { const key = markKey(); if (!marks.has(key)) marks.set(key, historical ? historical.point.pixel.map(String) : ["", ""]); return marks.get(key); };
    const pixel = () => mark().map(numeric);
    const coordinateKey = () => JSON.stringify([state?.observation, pixel(), destination, state?.objective,
      ...KINDS.map(kind => { const value = calibration(kind); return [value.selected_ids || value.selected_id, (value.profiles || []).filter(profile => Object.values(value.selected_ids || { selected: value.selected_id }).includes(profile.id)).map(profile => [profile.id, profile.revision])]; })]);
    const invalidateCoordinates = () => { if (coordinateResult) coordinateChanged = true; coordinateResult = null; coordinateContext = ""; };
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
        form.value = calibration(value).draft?.name || profileDefault(value);
        form.dirty = false; form.dataDirty = false; form.initialized = true;
        if (nodes.name && value === kind()) nodes.name.value = form.value;
      }
    }
    function apply(value) {
      const previousMark = markKey(), newFrame = state?.observation?.id !== value?.observation?.id, changedLens = state?.objective !== value?.objective, changedDraft = calibration("xy").draft?.id !== value?.calibration?.xy?.draft?.id;
      if (changedLens || (state?.has_control && !value?.has_control)) invalidateLive();
      state = value; available = availabilityKnown = true; dismissedPollError = "";
      if (!state?.coordinate_preview) invalidateCoordinates();
      if (operationFailure() !== dismissedOperation) dismissedOperation = "";
      if (changedDraft) historical = null;
      for (const value of KINDS) syncName(value);
      if (newFrame && followCapture) { historical = null; followCapture = false; if (kind() === "offset") reviewLens = state?.observation?.objective || reviewLens; }
      if (kind() === "xy") reviewLens = xyObjective();
      else if (changedLens && !historical && LENSES.includes(state?.objective)) reviewLens = state.objective;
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
    function changeSection(value) { invalidateLive(); jog?.stop(); section = value; if (kind() === "xy") reviewLens = xyObjective(); jog?.setVisible(visible && calibrationTab()); if (imageOnly()) { liveTile?.labCameras?.stop?.(); matching?.show(section); } else matching?.hide(); if (visible && section === "acquisition") scan?.show(); historical = null; tableSignature = profileSignature = progressSignature = ""; if (nodes.name) nodes.name.value = names[kind()].value; syncMarkInputs(); render(); }
    async function reviewObjective(lens) {
      if (!metadataWritable()) return;
      invalidateLive(); jog?.stop(); historical = null;
      if (kind() === "xy") await command("profile/objective", { kind: "xy", objective: lens }, false);
      else reviewLens = lens;
      syncMarkInputs(); if (nodes.name) nodes.name.value = names[kind()].value;
      tableSignature = profileSignature = progressSignature = ""; render();
    }
    function build() {
      nodes = {}; tableSignature = profileSignature = progressSignature = selectionSignature = resultSignature = "";
      nodes.tabs = Object.fromEntries(["acquisition", "xy", "offset", ...(matching ? ["references", "matching"] : [])].map(key => [key, button(key, () => changeSection(key), "tab-" + key)]));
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
        const image = shown(); if (!image || busy() || !stageIdle() || section === "xy" && paired()) return;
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
      nodes.destination = h("select", { value: destination, "data-role": "ss-coordinate-destination", onchange: event => { destination = event.target.value; renderCoordinates(); } },
        h("option", { value: "", text: t("currentLens") }), ...LENSES.map(lens => h("option", { value: lens, text: lens })));
      nodes.calculateAdjustment = button("calculateAdjustment", calculateAdjustment, "calculate-adjustment", "ss-primary");
      nodes.coordinateDetails = h("dl", { class: "ss-details ss-coordinate-values", "data-role": "ss-coordinate-details" });
      nodes.coordinateMessage = h("p", { class: "ss-muted", "data-role": "ss-coordinate-message", role: "status", "aria-live": "polite" });
      nodes.coordinateWarnings = h("div", { class: "ss-status ss-error", "data-role": "ss-coordinate-warnings" });
      nodes.coordinates = h("section", { class: "ss-card", "data-role": "ss-coordinate-preview" }, h("h2", { text: t("coordinatePreview") }),
        h("p", { class: "ss-muted", text: t("coordinateHelp") }), h("div", { class: "ss-objective-control" }, field("destination", nodes.destination), nodes.calculateAdjustment),
        nodes.coordinateMessage, nodes.coordinateDetails, nodes.coordinateWarnings);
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
        onpointerdown: event => { if (calibrationTab() && !liveSelection && jogWritable()) jog?.start(axis, direction, jogSpeed[axis], event); }, onpointerup: () => jog?.stop(), onpointercancel: () => jog?.stop(), onlostpointercapture: () => jog?.stop(), oncontextmenu: event => { event.preventDefault(); jog?.stop(); } });
      nodes.jogHelp = h("p", { class: "ss-muted" });
      nodes.jogPanel = h("section", { class: "ss-stack ss-divider", "data-role": "ss-jog-panel" }, h("h3", { text: t("jog") }), h("div", { class: "ss-fields" }, ...jogFields), h("div", { class: "ss-row ss-jog" }, ...Object.values(nodes.jogButtons)), nodes.jogHelp);
      const live = h("section", { class: "ss-card ss-live-card" }, h("h2", { text: t("live") }), liveTile || h("p", { text: t("liveUnavailable") }), h("p", { class: "ss-muted", text: t("liveHelp") }),
        nodes.jogPanel);
      nodes.lens = h("select", { value: selectedLens, "data-role": "ss-objective", onchange: event => { invalidateLive(); selectedLens = event.target.value; } }, ...LENSES.map(lens => h("option", { value: lens, text: lens })));
      nodes.selectLens = button("selectObjective", () => command("objective", { objective: selectedLens }));
      nodes.focus = button("autofocus", autofocus); nodes.capture = button("capture", capture, "capture", "ss-primary");
      const roiFields = Object.entries(focusROI).map(([key, value]) => field("roi" + key[0].toUpperCase() + key.slice(1), input("roi-" + key, value, next => { focusROI[key] = next; })));
      const acquisition = h("section", { class: "ss-card ss-device-controls" }, h("h2", { text: t("microscopeControls") }), h("div", { class: "ss-objective-control" }, field("objective", nodes.lens), nodes.selectLens), h("div", { class: "ss-row" }, nodes.focus, nodes.capture),
        h("details", {}, h("summary", { text: t("focusRegion") }), h("p", { class: "ss-muted", text: t("roiNote") }), h("div", { class: "ss-fields" }, ...roiFields)), h("p", { class: "ss-muted", text: t("focusNote") }));
      nodes.selects = {}; nodes.selectionInfo = {};
      nodes.acquisition = h("section", { class: "ss-card", role: "tabpanel", id: "ss-panel-acquisition", "aria-labelledby": "ss-tab-acquisition" }, h("h2", { text: t("selectedProfiles") }), ...[...LENSES, "offset"].map(key => {
        const value = key === "offset" ? "offset" : "xy", lens = value === "xy" ? key : null;
        nodes.selects[key] = h("select", { "data-role": "ss-select-" + key, onchange: event => command("profile/select", { kind: value, ...(lens ? { objective: lens } : {}), id: event.target.value || null }, false) });
        nodes.selectionInfo[key] = h("p", { class: "ss-muted", "data-role": "ss-selected-" + key });
        return h("div", { class: "ss-selection" }, h("label", { class: "ss-field" }, h("span", { text: lens ? t("selectedObjective", { lens }) : t("offsetSelect") }), nodes.selects[key]), nodes.selectionInfo[key]);
      }), h("p", { class: "ss-muted", text: t("selectedHelp") }));
      nodes.next = h("p", { "data-role": "ss-next" }); nodes.count = h("strong", { "data-role": "ss-point-count" }); nodes.guide = h("p", { class: "ss-muted" });
      nodes.lensTabs = Object.fromEntries(LENSES.map(lens => [lens, h("button", { type: "button", class: "ss-button", text: lens, "data-role": "ss-review-" + lens, onclick: () => reviewObjective(lens) })]));
      nodes.calibrate = button("calibrate", () => command("calibration/fit", { objective: xyObjective() }, false), "calibrate", "ss-primary");
      nodes.fit = h("div", { class: "ss-status", role: "status", "aria-live": "polite", "data-role": "ss-fit" });
      nodes.resultDetails = h("div", { class: "ss-stack", "data-role": "ss-result-details" });
      nodes.resultTitle = h("h3", { text: t("calculate") }); nodes.calculationNote = h("p", { class: "ss-muted" });
      nodes.resultCard = h("section", { class: "ss-result" }, h("div", { class: "ss-toolbar-inline" }, nodes.resultTitle, nodes.calibrate), nodes.fit, nodes.resultDetails, nodes.calculationNote); nodes.draftCompatibility = h("p", { class: "ss-status ss-error", "data-role": "ss-draft-compatibility" });
      nodes.table = h("div", { class: "ss-table-wrap", "data-role": "ss-samples" }); nodes.progress = h("ul", { class: "ss-progress", "data-role": "ss-progress" });
      nodes.calibrationHeading = h("section", { class: "ss-card ss-calibration-heading" }, h("div", { class: "ss-toolbar-inline" }, h("h2", { text: t("profileObjective") }), h("div", { class: "ss-row", "aria-label": t("profileObjective") }, ...Object.values(nodes.lensTabs))), nodes.guide);
      nodes.objectiveHelp = h("p", { class: "ss-status ss-error", "data-role": "ss-objective-help" });
      nodes.newFourPoint = button("newFourPoint", () => profileAction("profile/new"), "new-four-point", "ss-primary");
      nodes.legacyMethod = h("section", { class: "ss-next", "data-role": "ss-legacy-method" }, h("h3", { text: t("legacyMethod") }), h("p", { text: t("legacyMethodHelp") }), nodes.newFourPoint);
      nodes.collectTitle = h("h3", { text: t("collect") });
      nodes.calibration = h("section", { class: "ss-card" }, h("div", { class: "ss-next" }, h("div", { class: "ss-toolbar-inline" }, nodes.collectTitle, nodes.count), nodes.next),
        nodes.legacyMethod, nodes.objectiveHelp, nodes.draftCompatibility, nodes.table, nodes.resultCard, nodes.progress,
        h("details", {}, h("summary", { text: t("motion") }), h("p", { class: "ss-muted", text: t("motionNote") }), h("a", { class: "ss-button ss-motion-link", href: "#motion", text: t("motion"), "data-role": "ss-motion" })));
      nodes.name = h("input", { type: "text", value: names[kind()].value, maxlength: 120, "data-role": "ss-name", oninput: event => { names[kind()].value = event.target.value; names[kind()].dirty = true; renderDraftState(); } });
      nodes.newProfile = button("new", () => profileAction("profile/new")); nodes.save = button("save", () => saveProfile(false), "save", "ss-primary"); nodes.copy = button("copy", () => saveProfile(true));
      nodes.draftState = h("span", { class: "ss-muted", "data-role": "ss-draft-state" });
      nodes.upload = h("input", { type: "file", accept: "application/json,.json", "data-role": "ss-upload", onchange: upload }); nodes.profiles = h("ul", { class: "ss-profiles", "data-role": "ss-profiles" }); nodes.profileTitle = h("h2");
      nodes.profileHelp = h("p", { class: "ss-muted" });
      nodes.profileCard = h("section", { class: "ss-card ss-profile-card" }, nodes.profileTitle, nodes.draftState, field("name", nodes.name), h("div", { class: "ss-row" }, nodes.newProfile, nodes.save, nodes.copy), nodes.profileHelp, h("details", {}, h("summary", { text: t("upload") }), field("upload", nodes.upload)), h("h3", { text: t("savedProfiles") }), nodes.profiles);
      nodes.legacyList = h("ul", { class: "ss-profiles" }); nodes.legacy = h("details", { class: "ss-card" }, h("summary", { text: t("legacy") }), h("p", { class: "ss-muted", text: t("legacyHelp") }), nodes.legacyList);
      nodes.equipment = h("div", { class: "ss-grid", "data-role": "ss-equipment" }, h("div", { class: "ss-stack" }, live, evidence, nodes.coordinates), h("div", { class: "ss-stack" }, acquisition, nodes.acquisition, nodes.calibration, nodes.profileCard));
      nodes.matching = h("div", { class: "ss-stack", "data-role": "ss-image-tools" }); matching?.mount(nodes.matching);
      nodes.scan = h("div", { class: "ss-stack", "data-role": "ss-automatic-search" }); scan?.mount(nodes.scan);
      host.replaceChildren(h("div", { class: "ss-toolbar" }, h("div", { class: "ss-tabs", role: "tablist", "aria-label": t("title") }, ...Object.values(nodes.tabs)), h("div", { class: "ss-row" }, nodes.demo, nodes.control, button("stop", stop, "stop", "ss-stop"))),
        nodes.status, nodes.error, nodes.stageHelp, nodes.stops, nodes.calibrationHeading, nodes.scan, nodes.equipment, nodes.legacy, nodes.matching);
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
      nodes.record.disabled = paired() || !matchingObjective() || image?.objective !== xyObjective() || !stageIdle() || !writable() || state?.stage_ready === false || !valid || recorded || state?.observation?.capture_kind !== "xy";
      nodes.savePoint.disabled = paired() || !stageIdle() || !metadataWritable() || !valid || !historical;
      nodes.center.disabled = !stageIdle() || !writable() || state?.stage_ready === false || !valid || Boolean(historical) || state?.observation?.capture_kind !== "offset" || Math.hypot(values[0] - image.width / 2, values[1] - image.height / 2) > 10;
      text(nodes.pointNote, section !== "acquisition" && !historical && state?.observation?.capture_kind !== kind() ? t("captureHere") : section === "offset" ? t("centerTolerance") : section === "xy" && recorded && !historical ? t("alreadyRecorded") : "");
      renderCoordinates();
    }
    function bindingMessage(value, lens) {
      if (!value) return t("unknown"); if (value.compatible) return t("compatible");
      const differences = value.mismatches || [];
      return differences.some(key => ["fresh_capture_required", "capture_required_for_objective"].includes(key)) ? t(lens ? "lensFreshCapture" : "freshCapture", { lens }) : t("mismatch") + (differences.length ? ": " + differences.map(key => i18n.en["binding_" + key] ? t("binding_" + key) : t("bindingUnknown", { field: key.replaceAll("_", " ") })).join(" ") : "");
    }
    function renderCoordinates() {
      if (!nodes.coordinates) return;
      if (coordinateResult && coordinateContext !== coordinateKey()) invalidateCoordinates();
      nodes.coordinates.hidden = section !== "acquisition";
      nodes.calculateAdjustment.disabled = !metadataWritable() || Boolean(historical) || !validPixel(pixel(), shown());
      nodes.destination.disabled = busy();
      const result = coordinateResult, image = state?.observation;
      nodes.coordinateDetails.hidden = !result; nodes.coordinateMessage.hidden = Boolean(result);
      text(nodes.coordinateMessage, t(coordinateChanged ? "previewInvalid" : "previewEmpty"));
      const details = result ? [[t("observation"), result.observation_id], [t("frame"), `${image?.frame_id ?? "—"} / ${image?.camera_session ?? "—"}`],
        [t("capturedPosition"), ["x", "y", "insert"].map(axis => number(image?.position_rotations?.[axis])).join(" / ")],
        [t("adjustment"), axisValues(result.delta_rotations)], [t("predictedTarget"), axisValues(result.target_rotations)],
        [t("footprint"), `${number(result.image_footprint_rotations?.x_span)} / ${number(result.image_footprint_rotations?.y_span)}`]] : [];
      if (result?.common_5x_rotations) details.push([t("commonPosition"), axisValues(result.common_5x_rotations)]);
      if (result?.destination_target_rotations) details.push([t("destinationPosition", { lens: result.destination }), axisValues(result.destination_target_rotations)]);
      nodes.coordinateDetails.replaceChildren(...details.flatMap(([key, value]) => [h("dt", { text: key }), h("dd", { text: value ?? t("unknown") })]), ...(result ? [h("dt", { text: "" }), h("dd", { class: "ss-muted", text: t("footprintNote") })] : []));
      nodes.coordinateWarnings.hidden = !result?.warnings?.length;
      text(nodes.coordinateWarnings, result?.warnings?.length ? t("warnings") + ": " + result.warnings.join(" ") : "");
    }
    async function calculateAdjustment() {
      if (section !== "acquisition" || historical || !validPixel(pixel(), shown())) return;
      invalidateCoordinates(); const context = coordinateKey();
      await command("coordinates/preview", { observation_id: shown().id, point: pixel(), ...(destination ? { destination } : {}) }, false, () => {
        if (context === coordinateKey()) { coordinateResult = state?.coordinate_preview || null; coordinateContext = context; coordinateChanged = false; }
      });
    }
    function readiness(item) { return t(item?.ready || item?.complete ? "ready" : "incomplete"); }
    function renderSelection() {
      const signature = JSON.stringify([calibration("xy"), calibration("offset").profiles, calibration("offset").selected_id, calibration("offset").compatibility, busy(), available]);
      if (signature === selectionSignature) return; selectionSignature = signature;
      for (const key of [...LENSES, "offset"]) {
        const value = key === "offset" ? "offset" : "xy", current = calibration(value), list = lensProfiles(value, key);
        const selected = value === "xy" ? current.selected_ids?.[key] : current.selected_id, chosen = list.find(item => item.id === selected);
        const compatibility = value === "xy" ? current.compatibility_by_objective?.[key] : current.compatibility;
        nodes.selects[key].replaceChildren(h("option", { value: "", text: t("none") }), ...list.map(item => h("option", { value: item.id, disabled: !isComplete(item, key), text: `${item.name} · ${t(isComplete(item, key) ? "ready" : "incomplete")}` })));
        nodes.selects[key].value = selected || ""; nodes.selects[key].disabled = !metadataWritable();
        text(nodes.selectionInfo[key], chosen ? `${t(isComplete(chosen, key) ? "ready" : "incomplete")} · ${bindingMessage(compatibility, value === "xy" ? key : null)}` : t("notSelected"));
      }
    }
    function renderDraftState() { if (nodes.draftState) text(nodes.draftState, t("editing") + ": " + t(names[kind()].dirty || names[kind()].dataDirty || calibration(kind()).dirty ? "unsaved" : calibration(kind()).loaded_revision != null ? "saved" : "newDraft")); }
    function renderProfiles() {
      const current = calibration(kind()), list = lensProfiles(kind()), signature = JSON.stringify([kind(), xyObjective(), current.profiles, current.loaded_revision, current.draft?.id, state?.legacy_profiles, busy(), available]);
      renderDraftState(); text(nodes.profileTitle, kind() === "xy" ? t("manage") + " · " + xyObjective() : t("offsetProfiles"));
      text(nodes.profileHelp, t(kind() === "xy" ? "profileIndependent" : "profileHelp"));
      nodes.newProfile.disabled = !metadataWritable(); nodes.save.disabled = !metadataWritable() || !current.draft; nodes.copy.disabled = !metadataWritable() || !current.draft; nodes.upload.disabled = !metadataWritable();
      nodes.name.disabled = !metadataWritable();
      if (signature === profileSignature) return; profileSignature = signature;
      nodes.profiles.replaceChildren(...(list.length ? list.map(profile => {
        const edit = button("editProfile", () => profileAction("profile/load", { id: profile.id }), "edit-profile-" + profile.id);
        const downloadButton = button("download", () => download(kind(), profile), "download-" + profile.id);
        const remove = button(profile.combined ? "deleteCombined" : "remove", () => profileAction("profile/delete", { id: profile.id }), "delete-profile-" + profile.id);
        edit.disabled = remove.disabled = !metadataWritable();
        return h("li", { class: "ss-profile" }, h("div", {}, h("strong", { text: profile.name || profile.id }), h("p", { class: "ss-muted", text: `${readiness({ complete: isComplete(profile, xyObjective()) })}${profile.combined ? " · " + t("combined") : kind() === "xy" && profile.schema_version === 3 ? " · " + t("legacyMethod") : ""}` }), profile.combined ? h("p", { class: "ss-muted", text: t("combinedHelp") + " " + t("combinedScope", { lenses: (profile.lenses || []).join(", ") }) }) : null), h("div", { class: "ss-row" }, edit, downloadButton, remove));
      }) : [h("li", { class: "ss-muted", text: t("noProfiles") })]));
      nodes.legacy.hidden = !(state?.legacy_profiles?.length) || !calibrationTab();
      nodes.legacyList.replaceChildren(...(state?.legacy_profiles || []).map(profile => h("li", { class: "ss-profile" }, h("strong", { text: profile.name || profile.id }), ...KINDS.map(value => {
        const action = button(value === "xy" ? "importXY" : "importOffset", () => profileAction("profile/import-legacy", { id: profile.id }, value), "import-" + value + "-" + profile.id); action.disabled = !metadataWritable(); return action;
      }))));
    }
    function inspectPoint(lens, point) { historical = { objective: lens, point }; reviewLens = lens; syncMarkInputs(); tableSignature = ""; render(); }
    function renderTable() {
      const current = lensProgress(), signature = JSON.stringify([kind(), reviewLens, paired(), current, historical?.point.id, available, busy()]);
      if (signature === tableSignature) return; tableSignature = signature;
      if (kind() === "xy") {
        const records = current.points || [];
        if (paired()) { renderPairs(current); return; }
        if (!records.length) { nodes.table.replaceChildren(h("p", { class: "ss-muted", text: t("noSamples") })); return; }
        nodes.table.replaceChildren(h("table", { class: "ss-table" }, h("thead", {}, h("tr", {}, ...["sample", "position", "pixel", "residual"].map(key => h("th", { scope: "col", text: t(key) })), h("th", { scope: "col", text: "" }))), h("tbody", {}, ...records.map((point, index) => {
          const edit = button("editPoint", () => inspectPoint(reviewLens, point), "edit-point-" + point.id);
          edit.disabled = busy();
          edit.setAttribute("aria-pressed", String(historical?.point.id === point.id));
          const remove = button("deletePoint", () => command("calibration/point-delete", { objective: reviewLens, id: point.id }, false), "delete-point-" + point.id); remove.disabled = !metadataWritable();
          return h("tr", {}, h("td", {}, h("strong", { text: String(index + 1) }), h("small", { text: timestamp(point.captured_at) })), h("td", { text: `${number(point.position_rotations?.x)} / ${number(point.position_rotations?.y)}` }), h("td", { text: `${number(point.pixel?.[0])} / ${number(point.pixel?.[1])}` }), h("td", { text: number(current.fit?.residuals_px?.[index]) }), h("td", {}, h("div", { class: "ss-row" }, edit, remove)));
        }))));
      } else {
        const records = current.pairs || current.fit?.pairs || [];
        nodes.table.replaceChildren(...(records.length ? records.map((pair, index) => {
          const remove = button("deletePair", () => command("offset/pair-delete", { objective: reviewLens, index }, false), "delete-pair-" + index); remove.disabled = !metadataWritable();
          return h("div", { class: "ss-profile" }, h("span", { text: `${index + 1} · 5x: ${number(pair.base_5x_rotations?.[0])} / ${number(pair.base_5x_rotations?.[1])} → ${reviewLens}: ${number(pair.lens_rotations?.[0])} / ${number(pair.lens_rotations?.[1])} rot` }), remove);
        }) : [h("p", { class: "ss-muted", text: t("noPairs") })]));
      }
    }
    function renderPairs(current) {
      nodes.table.replaceChildren(...pairs().map((pair, index) => {
        const result = current.fit?.pair_results?.find(row => row.id === pair.id);
        return h("section", { class: "ss-pair-card", "data-role": "ss-" + pair.id },
          h("div", { class: "ss-toolbar-inline" }, h("h3", { text: t("pair", { pair: index + 1 }) }), h("span", { class: "ss-badge", text: pair.complete ? "2 / 2" : pair.a || pair.b ? "1 / 2" : "0 / 2" })),
          h("div", { class: "ss-pair-slots" }, ...["a", "b"].map(slot => {
            const point = pair[slot];
            const view = point ? button("viewPoint", () => inspectPoint(reviewLens, point), "view-point-" + point.id) : null;
            if (view) { view.disabled = busy(); view.setAttribute("aria-pressed", String(historical?.point.id === point.id)); }
            return h("div", { class: "ss-pair-slot" }, h("strong", { text: t(slot === "a" ? "before" : "after") }),
              point ? h("div", { class: "ss-pair-evidence" }, h("span", { class: "ss-muted", text: t("recorded") }), h("span", { text: axisValues(point.position_rotations) + " rot" }), h("span", { text: point.pixel.map(number).join(" / ") + " px" }), view)
                : h("span", { class: "ss-muted", text: t("emptySlot") }));
          })),
          result ? h("dl", { class: "ss-details ss-pair-result" }, ...[["stageDelta", axisValues(result.delta_stage_rotations)], ["pixelDelta", axisValues(result.delta_pixel)], ["pairConversion", axisValues(result.rotations_per_px, conversion)], ["pairError", number(result.residual_px)], ...(result.error_code ? [["pairCode", result.error_code]] : [])].flatMap(([key, value]) => [h("dt", { text: t(key) }), h("dd", { text: value })])) : null);
      }));
    }
    function renderCalibration() {
      const current = lensProgress(), count = (current.points || []).length, fit = current.fit, xy = kind() === "xy";
      nodes.calibration.hidden = nodes.calibrationHeading.hidden = !calibrationTab(); nodes.calibration.setAttribute("id", "ss-panel-" + kind()); nodes.calibration.setAttribute("role", "tabpanel"); nodes.calibration.setAttribute("aria-labelledby", "ss-tab-" + kind());
      text(nodes.guide, xy ? t("independent") + " " + t(paired() ? "legacyMethodHelp" : "xyGuide") : t("offsetGuide"));
      text(nodes.collectTitle, t(xy ? paired() ? "legacyMethod" : "collect" : "offsets"));
      for (const [lens, node] of Object.entries(nodes.lensTabs)) { node.setAttribute("aria-pressed", String(lens === reviewLens)); node.disabled = !metadataWritable(); }
      nodes.calibrate.hidden = !xy || paired(); nodes.calibrate.disabled = paired() || !metadataWritable() || count < 4;
      nodes.legacyMethod.hidden = !xy || !paired();
      nodes.newFourPoint.disabled = !metadataWritable(); text(nodes.resultTitle, t(paired() ? "result" : "calculate"));
      text(nodes.calculationNote, t(paired() ? "legacyMethodHelp" : "calculationNote"));
      nodes.resultCard.hidden = !xy; nodes.progress.hidden = xy; nodes.resultDetails.hidden = !xy || !fit;
      nodes.objectiveHelp.hidden = !xy || matchingObjective(); text(nodes.objectiveHelp, t("mismatchObjective", { lens: xyObjective() }));
      if (xy) {
        const warning = fit?.severity === "warning";
        text(nodes.count, reviewLens + " · " + t(paired() ? "pairedCount" : "pointCount", { count }));
        text(nodes.next, t(paired() ? "legacyMethodHelp" : count < 4 ? "step" + count : fit?.ready ? warning ? "warningUse" : "step4" : fit ? "reviewFit" : "calculateNext"));
        text(nodes.fit, fit ? (fit.ready ? t(warning ? "usableWarning" : "calculated") : t("calculationFailed")) + (fit.message ? " · " + fit.message : "") : t("notCalculated") + " · " + t(paired() ? "legacyMethodHelp" : count < 4 ? "minimumPoints" : "pendingCalculation"));
        nodes.fit.className = "ss-status " + (fit ? fit.ready && !warning ? "ss-success" : "ss-error" : "");
        const matrix = fit?.matrix_rotations_per_px;
        const resultKey = JSON.stringify([xyObjective(), fit]);
        if (resultSignature !== resultKey) { resultSignature = resultKey; nodes.resultDetails.replaceChildren(...(fit ? [
          h("div", { class: "ss-fit-metrics" }, ...[["rms", fit.rms_px], ["maximum", fit.max_px]].map(([key, value]) => h("div", { class: "ss-reading" }, h("span", { class: "ss-muted", text: t(key) }), h("strong", { text: number(value) + " px" })))),
          fit.conversions_rotations_per_px ? h("div", { class: "ss-mean-conversion" }, h("h3", { text: t("meanConversion") }), h("strong", { text: "X: " + conversion(fit.conversions_rotations_per_px.x) + " · Y: " + conversion(fit.conversions_rotations_per_px.y) }), h("p", { class: "ss-muted", text: t("approximation") })) : null,
          !fit.ready || fit.severity === "warning" ? h("div", { class: "ss-result-error", role: "status" }, h("strong", { text: t(fit.ready ? "warningType" : "errorType") + ": " + (fit.error_type || fit.error_code || t("unknown")) }), fit.error_code ? h("code", { text: fit.error_code }) : null, h("p", { text: t("recovery") + ": " + (fit.mitigation || fit.message || t("reviewFit")) }), fit.ready ? h("p", { text: t("warningUse") }) : null) : null,
          matrix ? h("details", {}, h("summary", { text: t("matrix") }), h("p", { class: "ss-muted", text: t("matrixHelp") }), h("pre", { class: "ss-matrix", text: matrix.map(row => row.map(value => Number(value).toPrecision(6)).join("    ")).join("\n") })) : null,
        ].filter(Boolean) : [])); }
      } else {
        const base = calibration("offset").pending_center, missing = ["20x", "50x"].filter(lens => !base?.used?.includes(lens));
        text(nodes.count, t("pendingCenter") + ": " + (base ? base.position.map(number).join(" / ") + " rot" : t("none")));
        text(nodes.next, t(!base ? "offsetBase" : missing.length ? "offsetLens" : "offsetAgain", { lenses: missing.join(", ") }));
      }
      nodes.draftCompatibility.hidden = !calibration(kind()).draft || calibration(kind()).draft_compatibility?.compatible !== false;
      text(nodes.draftCompatibility, bindingMessage(calibration(kind()).draft_compatibility));
      renderTable();
      const signature = JSON.stringify([kind(), calibration(kind()).progress]);
      if (signature !== progressSignature) {
        progressSignature = signature;
        nodes.progress.replaceChildren(...["20x", "50x"].map(lens => {
          const data = lensProgress("offset", lens), values = data.fit || data;
          return h("li", {}, h("strong", { text: `${lens} · ${readiness(data)}` }), h("span", { class: "ss-muted", text: `${t("pairs")}: ${data.offset_count ?? 0} · ${t("offsetMean")}: ${(values.offset_rotations || []).map(number).join(" / ") || "—"} · ${t("repeatability")}: ${number(values.repeatability_rms_rotations)}` }));
        }));
      }
    }
    function render() {
      if (!nodes.status) return;
      nodes.demo.hidden = !state?.demo; text(nodes.control, t(state?.has_control ? "release" : state?.demo === true ? "takeStage" : "take")); nodes.control.disabled = !available || busy();
      const failure = operationFailure(), operationMessage = failure && failure === dismissedOperation ? "" : state?.operation?.message;
      const progress = state?.operation?.progress, progressMessage = !failure && progress ? (["waiting", "settling", "capturing"].includes(progress.phase) ? t(progress.phase) : progress.message) : "";
      text(nodes.statusText, !available ? t(availabilityKnown ? "unavailable" : "loading") : progressMessage || operationMessage || (busy() ? t("busy") : t(state?.operation?.status || "idle")));
      nodes.operationDismiss.hidden = !available || !failure || !operationMessage;
      nodes.status.hidden = imageOnly();
      nodes.error.hidden = !error; text(nodes.errorText, error); nodes.stops.hidden = !stopResults;
      nodes.stageHelp.hidden = !calibrationTab() || state?.stage_ready !== false;
      text(nodes.stageHelp, state?.stage_message || t("motionNote"));
      if (stopResults) text(nodes.stops, [t("stopResults"), ...["stage", "microscope"].map(key => t(key) + ": " + (stopResults[key]?.outcome || stopResults[key]?.stop || stopResults[key] || "unknown"))].join(" · "));
      for (const [key, tab] of Object.entries(nodes.tabs)) tab.setAttribute("aria-selected", String(key === section));
      nodes.equipment.hidden = imageOnly(); nodes.matching.hidden = !imageOnly(); matching?.update(state);
      nodes.scan.hidden = section !== "acquisition" || !scan; scan?.update(state);
      nodes.jogPanel.hidden = !calibrationTab();
      nodes.acquisition.hidden = section !== "acquisition"; nodes.profileCard.hidden = section === "acquisition";
      for (const node of [nodes.focus, nodes.capture, nodes.selectLens]) node.disabled = !writable();
      nodes.lens.disabled = busy(); nodes.pixelX.disabled = nodes.pixelY.disabled = busy() || section === "xy" && paired();
      if (section === "xy" && paired() || !matchingObjective() || !captureReady()) nodes.capture.disabled = true;
      if (jog?.active) { nodes.focus.disabled = true; nodes.selectLens.disabled = true; }
      nodes.reviewNote.hidden = !reviewNote && !liveSelection; text(nodes.reviewNote, liveSelection ? t("liveWaiting") : reviewNote ? t(reviewNote) : "");
      renderJog();
      const image = shown(), url = image?.image_url, imageSafe = typeof url === "string" && url.startsWith("/") && !url.startsWith("//");
      const imageAvailable = imageSafe && failedImage !== url;
      nodes.imageWrap.hidden = !imageAvailable; nodes.empty.hidden = imageAvailable; nodes.historyNote.hidden = nodes.latest.hidden = !historical;
      text(nodes.empty, imageSafe && failedImage === url ? t(section === "xy" && paired() ? "legacyMethodHelp" : "imageUnavailable") : t("empty"));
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
      if (event.target?.closest?.("button,a,input") || !visible || imageOnly() || section === "xy" && paired() || !matchingObjective() || !writable() || !stageIdle() || state?.stage_ready === false) return;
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
      if (path !== "coordinates/preview") invalidateCoordinates();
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
      try { const action = state?.has_control ? "release" : "take"; for (const device of controlDevices()) await api[action](device); }
      catch (failure) { controlError = failure.message; }
      finally { pending = false; await refresh(); if (controlError) error = controlError; render(); }
    }
    function autofocus() {
      const region = Object.fromEntries(Object.entries(focusROI).map(([key, value]) => [key, numeric(value)]));
      if (!(region.x >= 0 && region.y >= 0 && region.width > 0 && region.height > 0 && region.x !== null && region.y !== null && region.x + region.width <= 1 && region.y + region.height <= 1)) { error = t("roiError"); render(); return; }
      return command("autofocus", { focus_roi: region });
    }
    async function capture() { invalidateLive(); if (section === "xy" && paired() || !matchingObjective() || !captureReady()) return; followCapture = true; if (!await command("capture", section === "acquisition" ? {} : { kind: kind() })) followCapture = false; }
    function recordPoint() {
      if (!matchingObjective() || state?.observation?.objective !== xyObjective() || !stageIdle() || state?.stage_ready === false || !validPixel(pixel(), state?.observation)) { error = t("noPoint"); render(); return; }
      if (paired()) return;
      return command("calibration/point", { observation_id: state.observation.id, pixel: pixel() });
    }
    function savePoint() {
      if (paired() || !stageIdle() || !historical || !validPixel(pixel(), shown())) return;
      return command("calibration/point-edit", { objective: historical.objective, id: historical.point.id, pixel: pixel() }, false);
    }
    function recordCenter() { if (!stageIdle() || state?.stage_ready === false || !validPixel(pixel(), state?.observation)) return; return command("offset/center", { observation_id: state.observation.id, pixel: pixel() }); }
    function profileAction(path, extra = {}, value = kind()) {
      const data = { kind: value, ...(value === "xy" ? { objective: xyObjective() } : {}), ...extra }, deletingCurrent = path === "profile/delete" && extra.id === calibration(value).draft?.id;
      if (path === "profile/new") data.name = names[value].dirty && names[value].value.trim() ? names[value].value.trim() : profileDefault(value);
      return command(path, data, false, () => { if (path !== "profile/delete" || deletingCurrent) { if (value === "xy") for (const key of marks.keys()) if (key.startsWith("sample:")) marks.delete(key); syncName(value, true); historical = null; syncMarkInputs(); } });
    }
    function saveProfile(asNew) {
      const value = kind(), name = names[value].value.trim();
      if (!name) { error = t("nameError"); render(); return; }
      const data = { kind: value, ...(value === "xy" ? { objective: xyObjective() } : {}), name, as_new: asNew };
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
        matching = environment.SampleSearchMatching?.create({ api, environment, canCapture: () => writable() && captureReady(), captureCurrent: () => { invalidateLive(); if (captureReady()) return command("capture", {}); } });
        scan = environment.SampleSearchScan?.create({ api, environment, canStart: writable, onChange: render });
        jog = environment.SampleSearchJog?.create({ api, getStage: () => stage, onChange: () => { invalidateLive(); render(); }, onError: message => { error = message; render(); } });
        api.onState?.(() => { if (!ownsDevices()) { invalidateLive(); jog?.update(); render(); } });
        environment.document?.addEventListener?.("visibilitychange", () => { if (environment.document.hidden) { invalidateLive(); jog?.setVisible(false); } else jog?.setVisible(visible && calibrationTab()); });
        build(); api.onLanguage?.(() => { jog?.stop(); invalidateLive(); build(); }); },
      async show() { visible = true; jog?.setVisible(calibrationTab()); if (imageOnly()) matching?.show(section); await Promise.all([refresh(), refreshStage(), scan?.show()]); if (visible && !timer) timer = environment.setInterval(() => { if (!environment.document?.hidden) refresh(); }, 1000); if (visible && !stageTimer && api.consoleRequest) stageTimer = environment.setInterval(() => { if (!environment.document?.hidden) refreshStage(); }, 250); },
      hide() { visible = false; invalidateLive(); jog?.setVisible(false); matching?.hide(); scan?.hide(); liveTile?.labCameras?.stop?.(); ++generation; environment.clearInterval(timer); environment.clearInterval(stageTimer); timer = stageTimer = null; },
      _test: { apply, refresh, refreshStage, liveClick, state: () => state, shown },
    };
  }
  return { workspace, i18n, logic: { containPoint, pixelAt, validPixel, numeric, number, timestamp, defaultName, LENSES, MAX_UPLOAD } };
});
