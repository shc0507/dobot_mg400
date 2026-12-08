/* Automatic 5x search controls. Device commands stay in the Console executor. */
(function (root, factory) {
  const exported = factory(root);
  if (typeof module === "object" && module.exports) module.exports = exported;
  root.SampleSearchScan = exported;
})(typeof window === "undefined" ? globalThis : window, function (root) {
  "use strict";
  const DEFAULTS = { step_px: 200, max_seconds: 1800, initial_autofocus: true, confidence_threshold: 60 };
  const CONFIDENCE_KEY = "ai-chemistry.sample-search.scan-confidence-v1";
  const i18n = {
    en: {
      faultStatistics: "Stage fault statistics", faultStatisticsHelp: "Automatic searches only, across saved runs. Reset clears these counters. It does not clear device faults, delete search logs, or move equipment.", resetFaultStatistics: "Reset fault statistics", faultTotal: "Faults recorded",
      faultRecovered: "Recovered", faultFailed: "Recovery failed", faultTop: "X / Top", faultBottom: "Y / Bottom",
      faultInsert: "Insert", faultLast: "Last fault", faultTypes: "Fault types", faultResetAt: "Counters reset",
      faultRecovering: "Recovering stage fault", faultAttempt: "Attempt", fault_recovery: "Recovering stage fault", recovered: "Recovered",
      unresolved: "Not recovered", seed: "Starting view", initial_focus: "Initial focus", best_return: "Best-view return",
      best_position: "Best-view positioning", positioning_best: "Positioning best candidate", not_matched: "Not compared", verified: "Verified",
      unconfirmed: "Unconfirmed", finalMeasured: "Last measured X / Y (rot)", finalVerification: "Final image check", positioned_verified: "Positioned and checked",
      positioned_unconfirmed: "Return · unconfirmed", unpositioned: "Not positioned", returning: "Returning", positioning: "Positioning",
      rankedTitle: "Top 5 captured views", rankedHelp: "Finish the rectangle first. Return to the highest-scoring captured view, even below threshold. No centering or 20× movement follows.", rankedEmpty: "No geometric candidate has been recorded yet.", rankedLegacy: "This older search has no ranked survey evidence.",
      bestObserved: "Best observed score", capturePosition: "Captured X / Y (rot)", estimatedPosition: "Estimated target X / Y (rot)", selectedDestination: "Selected destination",
      ineligible: "Not eligible for automatic return", viewImage: "Open saved image", rankedPartial: "Partial results · the grid is unfinished. No final destination has been selected.", rankedFinished: "The planned grid is complete. Review the saved images and scores; this does not prove complete physical chip coverage.",
      rankingLive: "Scanning · scores update without interrupting the grid.", ranking: "Ranking captured views", returning_best: "Returning to best captured view", best_positioning: "Positioning best candidate",
      best_verification: "Checking final view", completed_best_positioned: "Best candidate positioned", completed_best_unverified: "Best candidate return · unconfirmed", no_scored_candidate: "No geometric score",
      captureLog: "Captured views and scores", captureLogHelp: "Every processed view retains its measured coordinates and matching result. A missing score means no geometric candidate was available; it does not mean zero confidence.", captureIndex: "View", captureTime: "Captured",
      capturePurpose: "Purpose", captureScore: "Best score", matchState: "Match result", insertPosition: "Insert (rot)",
      captureLogEmpty: "No processed views recorded.", scan: "Grid capture", transit: "Travel", verification: "Verification",
      eligible: "Eligible", bestMatchVerified: "Final image match verified", bestMatchUnknown: "Final image match unconfirmed", confidenceThreshold: "Comparison threshold (0–100)",
      confidenceHelp: "This value labels matching evidence. It does not exclude views or block return to the highest-scoring captured view.", confidence: "Confidence score", runThreshold: "Search threshold", confidenceUnknown: "This report has no confidence score.",
      confidenceMeaning: "Combined matching quality, not a probability. The threshold is informational during this fixed-window search.", accepted: "Meets threshold", belowThreshold: "Below threshold", low_confidence: "Below threshold · search continues",
      no_match: "No geometric candidate", matched: "Matched", factors: "Score breakdown", agreement: "Consistent matches",
      support: "Number of supporting points", accuracy: "Geometric accuracy", spread: "Feature spread", weight: "weight",
      candidateEvidence: "Matching evidence", thresholdInvalid: "Enter an acceptance threshold from 0 to 100.", title: "Automatic 5× search", guide: "Select a saved search window, reference image, and 5× XY calibration. Keep Insert fixed.",
      scope: "Sweep the saved window, then return to the highest-scoring captured view. Keep Insert fixed.", reference: "5× reference", emptyReferences: "No saved 5× reference", selectReference: "Choose a saved reference",
      refresh: "Refresh profiles", profile: "5× XY profile", noProfile: "Choose a ready 5× profile", start: "Start search",
      pause: "Pause", resume: "Resume", stop: "Stop search", settings: "Search settings",
      scanSpacing: "Scan spacing (pixels)", spacingHelp: "Larger gaps mean fewer captures and a faster scan. Smaller gaps give denser coverage. The uniform grid can be slightly tighter to fit the rectangle and encoder counts. Motor speed stays unchanged.", currentGap: "Saved search spacing", spacingPending: "Preview the grid before starting. Spacing stays fixed throughout the scan.", historicalGap: "Saved adaptive gap", fixedGap: "Fixed spacing", spacingLimit: "Maximum for this calibration: {value} pixels.", spacingGeometry: "Maximum: 2000 pixels, also limited to half the smaller raw image dimension.", adaptiveRetired: "Adaptive scanning was removed. Start a new constant-spacing search.",
      rows: "rows", rowsDone: "Rows complete", viewRange: "Possible view count", operationHelp: "Operation notes", maxMinutes: "Time budget (min)", clearSearch: "Clear search", clearSearchHelp: "Stop a running search first. Clear removes its map and results from this panel. Settings and saved reports remain.",
      pauseHelp: "Pause retains progress after the current action. Stop requests stage and microscope stops. Read each result. The stage can continue while decelerating.", initialAutofocus: "Initial autofocus", initialAutofocusHelp: "Focus once at the start, or turn off to use manual focus. Resume keeps the same height.",
      focus: "Image focus", focusVerified: "Autofocus verified", focusAssumed: "Operator assumed · first view", focusRetained: "Initial height retained · focus not rechecked",
      focusUnverified: "Unverified", controlsRequired: "Take stage and microscope control before starting.", chooseReference: "Save a 5× image in Reference images, then select it here.", chooseObjective: "Select the physical 5× lens in 5× Search Window before starting.",
      stageNotReady: "Check stage limits, faults, and fresh encoder readings in Motion.", ready: "Ready to scan the saved rectangle.", loading: "Loading search state…", unavailable: "Search state unavailable. Refresh before starting or resuming.",
      unknown: "Unavailable", idle: "Ready", running: "Searching", pausing: "Pausing",
      paused: "Paused", interrupted: "Interrupted", completed: "Complete", complete: "Complete",
      found: "5× candidate verified", incomplete: "Search incomplete", failed: "Failed", cancelled: "Cancelled",
      stopped: "Stopped", ambiguous: "Ambiguous", not_found: "Not found in covered area", preparing: "Preparing",
      moving: "Moving", settling: "Waiting for settlement", survey: "Inspecting the view", surveying: "Inspecting the view",
      focusing: "Focusing", capturing: "Capturing", matching: "Matching", saving: "Saving progress",
      resuming: "Checking saved progress", storage_error: "Progress could not be saved", views: "Processed views", elapsed: "Elapsed",
      candidates: "Candidates", pending: "Pending views", coverage: "Search map", mapEmpty: "Select a window and preview the grid, or start a search.",
      mapHelp: "Dots show committed positions. Image footprints show measured captures. The outline marks the saved window.", usable: "Usable image", unusable: "Image unusable", candidate: "Candidate",
      current: "Current view", image: "Latest search image", imageEmpty: "No search image yet.", imageFailed: "The saved search image is unavailable.",
      imageHelp: "Saved raw image. Yellow marks show matching evidence, not the current live view.", evidence: "Search evidence", report: "Download report JSON", history: "Saved searches",
      noHistory: "No saved searches.", clear: "Clear message", result: "Result", resultHelp: "The destination is the measured camera position of the best scored view. This run does not center the target or switch objectives.",
      position: "X / Y (rot)", error: "Center error (px)", reason: "Reason", mitigation: "Next action",
      stopResults: "Stop results", stage: "Stage", microscope: "Microscope", noResult: "No candidate has been verified.",
      requestedStep: "Last requested step", initialPositioning: "Positioning at the first grid point · Y then X", bestViewReturn: "Returning to the best image · Y then X", pixelMove: "Image ΔX / ΔY (raw px)", targetPosition: "Target X / Y (rot)", waiting_for_readings: "Waiting for ready readings",
      recovering_stage_fault: "Recovering stage fault", detected: "Detected", recoveryCheck: "Readiness check", recoveryRemaining: "remaining",
      recoveryCause: "Cause", recoveryHelp: "Reading sensor status only. Physical commands are not repeated.", searched: "Completed grid positions", readyViews: "Remaining",
      countsHelp: "The saved grid fixes the capture positions. Scores do not change the spacing or window.", historicalCountsHelp: "Historical adaptive search. Its recorded count bounds remain unchanged. New searches use constant spacing.", time_budget: "Time budget reached", log: "Warnings and errors", logHelp: "Saved with the search. Position warnings do not stop the search; check its current status above.",
      logEmpty: "No warnings or errors recorded.", logDropped: "Earlier entries omitted: {count}.", warning: "Warning", logError: "Error",
      info: "Information", logLegacy: "This older report has no event log. Its final message is shown.", axisUnits: "rotations", target: "Target",
      actual: "Measured", difference: "Difference (measured − target)", logTolerance: "Tolerance", invalidSettings: "Use an integer spacing from 1 to 2000 pixels and a time budget from 0.5 to 240 minutes.",
      referenceChanged: "The selected reference changed. Review the saved reference before starting.", oldRun: "Saved search", noCoverage: "The planned rectangle is not complete.", window: "5× search window",
      chooseWindow: "Create and save a rectangle on 5× Search Window, then select it here.", emptyWindows: "No saved search windows", selectWindow: "Choose a saved window", windowChanged: "The saved window changed. Review its bounds before starting.",
      windowBounds: "Window bounds (rot)", gridTotal: "Planned positions", gridShape: "Rows × columns", best_view_positioned: "Returned to best captured view",
      positioned: "Positioned", no_scored_view: "Grid complete · no scored view", best_view_unpositioned: "Best captured view not reached", gridPreview: "Preview grid",
      previewHelp: "Preview the grid and exact capture count without moving equipment.", previewReady: "Scan plan", winningView: "Winning captured view", winningFootprint: "Saved image footprint for later 20× alignment",
    },
    zh: {
      faultStatistics: "位移台故障统计", faultStatisticsHelp: "仅统计自动搜索，跨搜索记录累计。重置只清除计数，不清除设备故障、不删除搜索日志，也不移动设备。", resetFaultStatistics: "重置故障统计", faultTotal: "故障次数",
      faultRecovered: "已恢复", faultFailed: "恢复失败", faultTop: "X / 上层", faultBottom: "Y / 下层",
      faultInsert: "Insert", faultLast: "最近故障", faultTypes: "故障类型", faultResetAt: "计数重置时间",
      faultRecovering: "正在恢复位移台故障", faultAttempt: "尝试", fault_recovery: "正在恢复位移台故障", recovered: "已恢复",
      unresolved: "未恢复", seed: "起始视图", initial_focus: "起始对焦", best_return: "返回最佳视图",
      best_position: "最佳视图定位", positioning_best: "定位最佳候选", not_matched: "未比较", verified: "已验证",
      unconfirmed: "未确认", finalMeasured: "最近实测 X / Y（rot）", finalVerification: "最终图像检查", positioned_verified: "已定位并检查",
      positioned_unconfirmed: "返回 · 未确认", unpositioned: "未定位", returning: "返回中", positioning: "定位中",
      rankedTitle: "前 5 个采图视图", rankedHelp: "先扫描完整矩形，再返回最高分采图位置，即使分数低于阈值。不会继续居中或切换到 20×。", rankedEmpty: "尚未记录几何候选。", rankedLegacy: "此旧搜索没有排名扫描证据。",
      bestObserved: "已观测最高分", capturePosition: "采图 X / Y（rot）", estimatedPosition: "估计目标 X / Y（rot）", selectedDestination: "已选目的地",
      ineligible: "不能自动返回", viewImage: "打开已存图像", rankedPartial: "部分结果 · 网格尚未完成，未选择最终目的地。", rankedFinished: "计划网格已完成。请检查已存图像和分数，这不证明整个物理芯片已完全覆盖。",
      rankingLive: "扫描中 · 持续更新分数，不中断网格扫描。", ranking: "采图视图排名", returning_best: "返回最佳采图位置", best_positioning: "定位最佳候选",
      best_verification: "检查最终视图", completed_best_positioned: "最佳候选已定位", completed_best_unverified: "返回最佳候选 · 未确认", no_scored_candidate: "无几何分数",
      captureLog: "已采集视图和分数", captureLogHelp: "每个已处理视图都保存实测坐标和匹配结果。分数缺失表示没有几何候选，不表示置信度为零。", captureIndex: "视图", captureTime: "采集时间",
      capturePurpose: "用途", captureScore: "最高分", matchState: "匹配结果", insertPosition: "Insert（rot）",
      captureLogEmpty: "尚无已处理视图。", scan: "网格采图", transit: "移动", verification: "验证",
      eligible: "可用", bestMatchVerified: "最终图像匹配已验证", bestMatchUnknown: "最终图像匹配未确认", clearSearch: "清空搜索",
      clearSearchHelp: "运行中的搜索需先停止。清空会移除此面板的地图和结果，设置和已存报告保留。点击开始搜索，从当前位置重新开始。", confidenceThreshold: "比较阈值（0–100）", confidenceHelp: "阈值只标注匹配证据，不排除视图，也不阻止返回最高分采图位置。", confidence: "置信分数",
      runThreshold: "搜索阈值", confidenceUnknown: "此报告没有置信分数。", confidenceMeaning: "这是综合匹配质量，不是概率。固定窗口搜索中的阈值仅供参考。", accepted: "达到阈值",
      belowThreshold: "低于阈值", low_confidence: "低于阈值 · 继续搜索", no_match: "没有几何候选", matched: "已匹配",
      factors: "分数明细", agreement: "一致匹配比例", support: "支持点数量", accuracy: "几何精度",
      spread: "特征分布", weight: "权重", candidateEvidence: "匹配证据", thresholdInvalid: "请输入 0 到 100 的接受阈值。",
      title: "自动 5× 搜索", guide: "选择已存搜索窗口、参考图像和 5× XY 校准。保持 Insert 不动。", scope: "扫描已存窗口，再返回分数最高的采图位置。保持 Insert 不动。", reference: "5× 参考图像",
      emptyReferences: "没有已存 5× 参考图像", selectReference: "选择已存参考图像", refresh: "刷新配置", profile: "5× XY 校准",
      noProfile: "选择就绪的 5× 校准", start: "开始搜索", pause: "暂停", resume: "继续",
      stop: "停止搜索", settings: "搜索配置", scanSpacing: "扫描间距（像素）", spacingHelp: "间距越大，采图越少，扫描越快。间距越小，覆盖越密。为适应矩形范围和编码器计数，均匀网格的间距可能略小。电机速度不变。", currentGap: "已存搜索间距", spacingPending: "开始前请预览网格。扫描期间间距不变。", historicalGap: "已存自适应间距", fixedGap: "固定间距", spacingLimit: "此校准允许的最大间距：{value} 像素。", spacingGeometry: "最大 2000 像素，且不得超过原始图像较短边的一半。", adaptiveRetired: "自适应扫描已移除。请新建固定间距搜索。",
      rows: "行", rowsDone: "已完成行数", viewRange: "视图数量范围", operationHelp: "操作说明", maxMinutes: "时间预算（min）",
      pauseHelp: "暂停在当前动作结束后保留进度。停止会请求位移台和显微镜停止，请分别检查结果。减速时位移台仍会移动。", initialAutofocus: "起始自动对焦", initialAutofocusHelp: "开始前对焦 1 次，关闭则使用手动焦点。继续搜索保持原高度。",
      focus: "图像焦点", focusVerified: "自动对焦已验证", focusAssumed: "人工假定 · 起始视图", focusRetained: "保持初始高度 · 焦点未复测",
      focusUnverified: "未验证", controlsRequired: "开始前请取得位移台和显微镜控制权。", chooseReference: "请在参考图像中保存 5× 图像，然后在此选择。", chooseObjective: "请先在 5× 搜索窗口页选择实际的 5× 物镜。",
      stageNotReady: "请在运动页面检查限值、故障和编码器读数。", ready: "可以开始扫描已存矩形。", loading: "正在读取搜索状态…", unavailable: "搜索状态不可用。刷新后才能开始或继续。",
      unknown: "不可用", idle: "就绪", running: "搜索中", pausing: "正在暂停",
      paused: "已暂停", interrupted: "已中断", completed: "已完成", complete: "已完成",
      found: "5× 候选已验证", incomplete: "搜索不完整", failed: "失败", cancelled: "已取消",
      stopped: "已停止", ambiguous: "结果不确定", not_found: "已覆盖区域未找到目标", preparing: "准备中",
      moving: "移动中", settling: "等待稳定", survey: "检查视图", surveying: "检查视图",
      focusing: "对焦中", capturing: "采集中", matching: "匹配中", saving: "保存进度",
      resuming: "检查已存进度", storage_error: "进度保存失败", views: "已处理视图", elapsed: "用时",
      candidates: "候选", pending: "待采集视图", coverage: "搜索地图", mapEmpty: "选择窗口并预览网格，或开始搜索。",
      mapHelp: "圆点表示已确定的位置，图像范围表示实测采图，外框表示已存窗口。", usable: "可用图像", unusable: "图像不可用", candidate: "候选",
      current: "当前视图", image: "最新搜索图像", imageEmpty: "尚无搜索图像。", imageFailed: "已存搜索图像不可用。",
      imageHelp: "此处显示已存原始图像。黄色标记表示匹配证据，不是当前实时画面。", evidence: "搜索证据", report: "下载报告 JSON", history: "已存搜索",
      noHistory: "没有已存搜索。", clear: "清除消息", result: "结果", resultHelp: "目的地是最高分视图的实测采图位置。本次运行不居中目标，也不切换物镜。",
      position: "X / Y（rot）", error: "居中误差（px）", reason: "原因", mitigation: "下一步",
      stopResults: "停止结果", stage: "位移台", microscope: "显微镜", noResult: "尚未验证候选。",
      requestedStep: "上次请求步距", initialPositioning: "移至首个网格点 · 先 Y 后 X", bestViewReturn: "返回最佳图像位置 · 先 Y 后 X", pixelMove: "图像 ΔX / ΔY（原始像素）", targetPosition: "目标 X / Y（rot）", waiting_for_readings: "等待读数就绪",
      recovering_stage_fault: "正在恢复位移台故障", detected: "已检测", recoveryCheck: "就绪检查", recoveryRemaining: "剩余",
      recoveryCause: "原因", recoveryHelp: "仅重读传感器状态，不重复发送设备动作命令。", searched: "已完成网格位置", readyViews: "剩余",
      countsHelp: "已存网格确定采图位置。分数不会改变间距或窗口。", historicalCountsHelp: "历史自适应搜索。已记录的数量范围保持不变。新搜索使用固定间距。", time_budget: "时间预算已用完", log: "警告和错误", logHelp: "随搜索保存。位置偏差警告不会停止搜索，请查看上方当前状态。",
      logEmpty: "没有已记录的警告或错误。", logDropped: "已省略较早记录：{count} 条。", warning: "警告", logError: "错误",
      info: "信息", logLegacy: "此旧报告没有事件日志，仅显示最后一条消息。", axisUnits: "转数", target: "目标",
      actual: "实测", difference: "偏差（实测 − 目标）", logTolerance: "容差", invalidSettings: "扫描间距须为 1–2000 像素的整数，时间预算须为 0.5–240 分钟。",
      referenceChanged: "所选参考集已更改。开始前请检查已存参考图像。", oldRun: "已存搜索", noCoverage: "计划矩形尚未完成。", window: "5× 搜索窗口",
      chooseWindow: "请先在 5× 搜索窗口页创建并保存矩形，再在此选择。", emptyWindows: "没有已存搜索窗口", selectWindow: "选择已存窗口", windowChanged: "已存窗口已更改。开始前请检查范围。",
      windowBounds: "窗口范围（转）", gridTotal: "计划位置", gridShape: "行 × 列", best_view_positioned: "已返回最佳采图位置",
      positioned: "已定位", no_scored_view: "网格完成 · 没有带分数的视图", best_view_unpositioned: "尚未到达最佳采图位置", gridPreview: "预览网格",
      previewHelp: "预览网格和准确采图数量，不移动设备。", previewReady: "扫描计划", winningView: "最高分采图视图", winningFootprint: "已存图像范围，供后续 20× 对齐使用",
    },
  };
  const finite = value => typeof value === "number" && Number.isFinite(value);
  const number = value => finite(value) ? value.toFixed(4) : "—";
  const safeURL = value => typeof value === "string" && /^\/(?!\/)/.test(value) && !/[\r\n\\]/.test(value) ? value : null;
  const activeStatus = value => ["running", "pausing", "stopping"].includes(value);
  const settingsFrom = values => ({ step_px: Number(values.step_px ?? DEFAULTS.step_px), max_seconds: Number(values.minutes) * 60, initial_autofocus: values.initial_autofocus === undefined ? true : values.initial_autofocus, confidence_threshold: values.confidence_threshold === "" ? NaN : Number(values.confidence_threshold ?? DEFAULTS.confidence_threshold) });
  function validSettings(value) {
    return Number.isInteger(value.step_px) && value.step_px >= 1 && value.step_px <= 2000
      && finite(value.max_seconds) && value.max_seconds >= 30 && value.max_seconds <= 14400
      && (value.confidence_threshold === undefined || finite(value.confidence_threshold) && value.confidence_threshold >= 0 && value.confidence_threshold <= 100)
      && (value.initial_autofocus === undefined || typeof value.initial_autofocus === "boolean");
  }
  function mapGeometry(tiles, candidates, grid = null, bounds = null) {
    const fields = tiles.filter(tile => Array.isArray(tile.footprint) && tile.footprint.length === 4 && tile.footprint.every(p => finite(p.x) && finite(p.y)));
    const planned = (grid?.points || []).filter(p => finite(p.x) && finite(p.y));
    const window = Array.isArray(bounds?.x) && Array.isArray(bounds?.y) && [...bounds.x, ...bounds.y].every(finite) ? [{ x: bounds.x[0], y: bounds.y[0] }, { x: bounds.x[1], y: bounds.y[0] }, { x: bounds.x[1], y: bounds.y[1] }, { x: bounds.x[0], y: bounds.y[1] }] : [];
    const points = [...fields.flatMap(tile => tile.footprint), ...planned, ...window];
    if (!points.length) return null;
    let x0 = Math.min(...points.map(p => p.x)), x1 = Math.max(...points.map(p => p.x)), y0 = Math.min(...points.map(p => p.y)), y1 = Math.max(...points.map(p => p.y));
    const span = Math.max(x1 - x0, y1 - y0, 1e-9), pad = span * .06;
    x0 -= pad; x1 += pad; y0 -= pad; y1 += pad;
    const scale = Math.min(740 / (x1 - x0), 360 / (y1 - y0));
    const left = (800 - (x1 - x0) * scale) / 2, top = (420 - (y1 - y0) * scale) / 2;
    const project = p => [left + (p.x - x0) * scale, top + (y1 - p.y) * scale];
    return { fields: fields.map(tile => ({ tile, points: tile.footprint.map(project) })), candidates: candidates.filter(c => finite(c.position_rotations?.x) && finite(c.position_rotations?.y)).map(c => ({ candidate: c, point: project(c.position_rotations) })), planned: planned.map((p, index) => ({ point: project(p), completed: index < (grid?.completed || 0) })), window: window.map(project), bounds: { x0, x1, y0, y1 } };
  }
  function create({ api, environment = root, canStart = () => true, onChange = () => {}, onSelectProfile = () => {} }) {
    let host, nodes = {}, state = null, parent = null, sets = [], selected = "", available = false, pending = false, polling = false, visible = false, timer = null, generation = 0, refsGeneration = 0, error = "", dismissed = "", failedImage = "", signature = "", historySignature = "";
    let savedConfidence = null;
    try { const value = environment.localStorage?.getItem(CONFIDENCE_KEY); if (value !== null && value !== undefined && value !== "" && finite(Number(value)) && Number(value) >= 0 && Number(value) <= 100) savedConfidence = value; } catch (_) { /* Browser storage is optional. */ }
    let values = { step_px: "200", minutes: "30", initial_autofocus: true, confidence_threshold: savedConfidence ?? "60" }, touched = false, defaultsApplied = false, stopEvidence = null;
    let windows = [], selectedWindow = "", windowsGeneration = 0, gridPreview = null, gridPending = false;
    let logSignature = "", rankingSignature = "", observationsSignature = "";
    const h = (tag, props, ...children) => api.el(tag, props, ...children);
    const t = key => i18n[api.lang?.() || "en"]?.[key] || i18n.en[key] || key;
    const text = (node, value) => { if (node && node.textContent !== String(value)) node.textContent = String(value); };
    const busy = () => pending || state?.busy === true || activeStatus(state?.run?.status);
    const button = (key, action, extra = "") => h("button", { type: "button", class: "ss-button " + extra, text: t(key), "data-role": "sss-" + key, onclick: action });
    const field = (key, node) => h("label", { class: "ss-field" }, h("span", { text: t(key) }), node);
    const selectedSet = () => sets.find(item => item.id === selected);
    const windowProfile = () => windows.find(item => item.id === selectedWindow && item.complete);
    const selectedProfile = () => { const c = parent?.calibration?.xy; return c?.profiles?.find(p => p.id === c.selected_ids?.["5x"]); };
    const spacingMaximum = () => { const b = selectedProfile()?.bindings, dimensions = [b?.width, b?.height]; return dimensions.every(v => Number.isInteger(v) && v > 0) ? Math.min(2000, Math.floor(Math.min(...dimensions) / 2)) : 2000; };
    const validSpacing = value => validSettings(value) && value.step_px <= spacingMaximum();
    const planKey = () => JSON.stringify([windowProfile()?.id, windowProfile()?.revision, selectedProfile()?.id, selectedProfile()?.revision, settingsFrom(values).step_px]);
    const profileReady = () => { const p = selectedProfile(); return Boolean(p && (p.complete_by_objective?.["5x"] ?? p.complete)); };
    const runKey = () => JSON.stringify([state?.run?.id, state?.run?.status, state?.run?.reason, state?.run?.message]);
    const svg = (tag, props = {}, ...children) => {
      const node = environment.document?.createElementNS ? environment.document.createElementNS("http://www.w3.org/2000/svg", tag) : h(tag, {});
      for (const [key, value] of Object.entries(props)) if (value != null) node.setAttribute(key, value);
      node.append(...children); return node;
    };
    const svgText = (value, props) => { const node = svg("text", props); node.textContent = value; return node; };
    function readiness() {
      if (!available) return t(state ? "unavailable" : "loading");
      if (!selectedSet()?.lenses?.["5x"]) return t("chooseReference");
      if (!windowProfile()) return t("chooseWindow");
      if (!profileReady()) return t("noProfile");
      if (parent?.objective !== "5x") return t("chooseObjective");
      if (!state?.has_control || !parent?.has_control) return t("controlsRequired");
      if (parent?.stage_ready === false) return parent.stage_message || t("stageNotReady");
      const threshold = settingsFrom(values).confidence_threshold;
      if (!finite(threshold) || threshold < 0 || threshold > 100) return t("thresholdInvalid");
      if (!validSettings(settingsFrom(values))) return t("invalidSettings");
      if (!validSpacing(settingsFrom(values))) return t("spacingLimit").replace("{value}", spacingMaximum());
      return t("ready");
    }
    function build() {
      if (!host) return;
      nodes = {}; signature = historySignature = logSignature = rankingSignature = observationsSignature = "";
      nodes.reference = h("select", { "data-role": "sss-reference", onchange: event => { selected = event.target.value; render(); } });
      nodes.refresh = button("refresh", () => Promise.all([refreshReferences(), refreshWindows()]));
      nodes.window = h("select", { "data-role": "sss-window", onchange: async event => { selectedWindow = event.target.value; gridPreview = null; render(); try { await api.request("windows/select", { id: selectedWindow || null }); } catch (failure) { error = failure.message; render(); } } });
      nodes.windowBounds = h("p", { class: "ss-muted", "data-role": "sss-window-bounds" });
      nodes.preview = button("gridPreview", previewGrid, "ss-primary");
      nodes.previewMessage = h("p", { class: "ss-muted", "data-role": "sss-preview-message" });
      nodes.profile = h("select", { "data-role": "sss-profile", onchange: async event => { gridPreview = null; await onSelectProfile(event.target.value); render(); } });
      nodes.spacing = h("p", { class: "ss-status sss-spacing", "data-role": "sss-spacing", role: "status", "aria-live": "polite" });
      nodes.spacingLimit = h("p", { class: "ss-muted", "data-role": "sss-spacing-limit" });
      nodes.countsHelp = h("p", { class: "ss-muted", "data-role": "sss-counts-help" });
      nodes.readiness = h("p", { class: "ss-muted", "data-role": "sss-readiness" });
      nodes.resumeReason = h("p", { class: "ss-muted", "data-role": "sss-resume-reason" });
      nodes.inputs = {};
      const inputs = [["step_px", "scanSpacing"], ["minutes", "maxMinutes"]].map(([key, label]) => {
        const node = h("input", { type: "number", min: key === "step_px" ? 1 : .5, max: key === "step_px" ? 2000 : 240, step: key === "step_px" ? 1 : .5, value: values[key], "data-role": "sss-" + key, oninput: event => { values[key] = event.target.value; touched = true; gridPreview = null; render(); } }); nodes.inputs[key] = node; return field(label, node);
      });
      nodes.inputs.confidence_threshold = h("input", { type: "number", min: 0, max: 100, step: "any", value: values.confidence_threshold, "data-role": "sss-confidence_threshold", oninput: event => { values.confidence_threshold = event.target.value; touched = true; const threshold = settingsFrom(values).confidence_threshold; if (finite(threshold) && threshold >= 0 && threshold <= 100) { try { environment.localStorage?.setItem(CONFIDENCE_KEY, String(threshold)); } catch (_) { /* Browser storage is optional. */ } } render(); } });
      nodes.initialAutofocus = h("input", { type: "checkbox", "data-role": "sss-initial-autofocus", onchange: event => { values.initial_autofocus = event.target.checked; touched = true; render(); } });
      nodes.start = button("start", start, "ss-primary"); nodes.pause = button("pause", () => command("pause", { id: state?.run?.id })); nodes.resume = button("resume", () => command("resume", { id: state?.run?.id })); nodes.stop = button("stop", stop, "ss-stop");
      nodes.clearSearch = button("clearSearch", clearSearch); nodes.clearSearch.setAttribute("data-role", "sss-clear-search");
      nodes.phase = h("strong", { "data-role": "sss-phase" }); nodes.message = h("span", { "data-role": "sss-message" }); nodes.reason = h("span", { class: "ss-muted", "data-role": "sss-reason" });
      nodes.recovery = h("div", { class: "sss-recovery", "data-role": "sss-recovery" }, nodes.recoveryCount = h("strong", { "data-role": "sss-recovery-count" }), nodes.recoveryCause = h("span", { "data-role": "sss-recovery-cause" }), h("span", { class: "ss-muted", text: t("recoveryHelp") }));
      nodes.clear = button("clear", () => { error = ""; dismissed = runKey(); render(); });
      nodes.notice = h("div", { class: "ss-status ss-message-row", role: "status", "aria-live": "polite", "data-role": "sss-status" }, h("div", { class: "ss-stack sss-notice" }, nodes.phase, nodes.message, nodes.reason, nodes.recovery), nodes.clear);
      nodes.error = h("div", { class: "ss-status ss-error ss-message-row", role: "alert", "data-role": "sss-error" }, nodes.errorText = h("span"), button("clear", () => { error = ""; render(); }));
      nodes.metrics = h("div", { class: "sss-metrics", "data-role": "sss-metrics" });
      nodes.coverageCounts = h("div", { class: "sss-coverage-counts", "data-role": "sss-coverage-counts" });
      nodes.step = h("p", { class: "ss-muted", "data-role": "sss-planned-step" });
      nodes.map = h("div", { class: "sss-map", "data-role": "sss-map" });
      nodes.image = h("img", { class: "sss-image", alt: t("image"), "data-role": "sss-image", onerror: () => { failedImage = nodes.image.getAttribute("src"); render(); } });
      nodes.overlay = svg("svg", { class: "sss-overlay", "aria-hidden": "true" });
      nodes.imageWrap = h("div", { class: "sss-image-wrap" }, nodes.image, nodes.overlay);
      nodes.imageEmpty = h("p", { class: "ss-empty" });
      nodes.focus = h("p", { class: "ss-muted", "data-role": "sss-image-focus" });
      nodes.confidence = h("section", { class: "ss-confidence", "data-role": "sss-confidence" });
      nodes.result = h("div", { class: "ss-stack", "data-role": "sss-result" });
      nodes.rankingStatus = h("p", { class: "ss-muted", "data-role": "sss-ranking-status" });
      nodes.rankingThreshold = h("span", { class: "ss-badge", "data-role": "sss-ranking-threshold" });
      nodes.rankingCards = h("div", { class: "sss-ranked-grid", "data-role": "sss-ranking-cards" });
      nodes.ranking = h("section", { class: "sss-ranking ss-stack", "data-role": "sss-ranking" }, h("div", { class: "ss-toolbar-inline" }, h("h3", { text: t("rankedTitle") }), nodes.rankingThreshold), h("p", { class: "ss-muted", text: t("rankedHelp") }), nodes.rankingStatus, nodes.rankingCards);
      nodes.observationRows = h("div", { class: "sss-observations", tabindex: "0", "aria-label": t("captureLog"), "data-role": "sss-observations" });
      nodes.observations = h("details", { class: "sss-capture-log", "data-role": "sss-capture-log" }, h("summary", { text: t("captureLog") }), h("p", { class: "ss-muted", text: t("captureLogHelp") }), nodes.observationRows);
      nodes.stops = h("p", { class: "ss-status", "data-role": "sss-stop-results" });
      nodes.history = h("div", { class: "ss-stack", "data-role": "sss-history" });
      nodes.runStatus = h("span", { class: "ss-badge", "data-role": "sss-run-status" });
      nodes.logItems = h("div", { class: "sss-log-items", tabindex: "0", "aria-label": t("log"), "data-role": "sss-log-items" });
      nodes.log = h("section", { class: "sss-log", "data-role": "sss-log" }, h("h3", { text: t("log") }), h("p", { class: "ss-muted", text: t("logHelp") }), nodes.logItems);
      nodes.resetFaultStatistics = button("resetFaultStatistics", resetFaultStatistics);
      nodes.faultCounts = h("div", { class: "sss-fault-counts", "data-role": "sss-fault-counts" });
      nodes.faultRecovery = h("div", { class: "sss-fault-recovery", role: "status", "aria-live": "polite", "data-role": "sss-fault-recovery" }, nodes.faultRecoveryStatus = h("strong"), nodes.faultRecoveryMessage = h("span"));
      nodes.faultDetail = h("p", { class: "ss-muted", "data-role": "sss-fault-detail" });
      nodes.faultLast = h("p", { class: "ss-muted", "data-role": "sss-fault-last" });
      nodes.faultStatistics = h("section", { class: "sss-fault-statistics", "data-role": "sss-fault-statistics" }, h("div", { class: "ss-toolbar-inline" }, h("h3", { text: t("faultStatistics") }), nodes.resetFaultStatistics), h("p", { class: "ss-muted", text: t("faultStatisticsHelp") }), nodes.faultCounts, nodes.faultDetail, nodes.faultLast);
      const legend = h("div", { class: "sss-legend" }, ...["usable", "unusable", "candidate"].map(key => h("span", { class: "sss-legend-" + key, text: t(key) })));
      host.replaceChildren(h("section", { class: "ss-card sss-card", "data-role": "sss-panel" }, h("div", { class: "ss-toolbar-inline" }, h("h2", { text: t("title") }), nodes.runStatus), h("p", { class: "ss-muted", text: t("scope") }),
        h("div", { class: "ss-fields sss-profile-fields" }, field("window", nodes.window), field("reference", nodes.reference), field("profile", nodes.profile)),
        h("div", { class: "sss-spacing-setting" }, inputs[0], h("div", { class: "ss-muted" }, h("p", { text: t("spacingHelp") }), nodes.spacingLimit), nodes.spacing),
        h("div", { class: "ss-row" }, nodes.preview, nodes.refresh), nodes.windowBounds, nodes.previewMessage,
        h("details", { class: "sss-options" }, h("summary", { text: t("settings") }), h("div", { class: "ss-fields sss-settings" }, inputs[1], field("confidenceThreshold", nodes.inputs.confidence_threshold)), h("p", { class: "ss-muted", text: t("confidenceHelp") })),
        h("div", { class: "sss-initial-focus" }, h("label", { class: "sss-toggle" }, nodes.initialAutofocus, h("span", { text: t("initialAutofocus") })), h("p", { class: "ss-muted", text: t("initialAutofocusHelp") })),
        h("div", { class: "ss-row sss-actions" }, nodes.start, nodes.pause, nodes.resume, nodes.stop, nodes.clearSearch), nodes.readiness, nodes.resumeReason, nodes.faultRecovery, nodes.notice, nodes.error,
        h("div", { class: "sss-progress", "data-role": "sss-progress" }, nodes.metrics, nodes.coverageCounts, nodes.countsHelp), nodes.step,
        h("div", { class: "sss-grid" }, h("section", { class: "ss-stack" }, h("h3", { text: t("coverage") }), nodes.map, legend, h("p", { class: "ss-muted", text: t("mapHelp") })), h("section", { class: "ss-stack" }, h("h3", { text: t("image") }), h("div", { class: "ss-evidence" }, nodes.imageWrap, nodes.imageEmpty), nodes.confidence, nodes.focus, h("p", { class: "ss-muted", text: t("imageHelp") }))),
        nodes.ranking, nodes.result, nodes.observations, nodes.stops, h("details", {}, h("summary", { text: t("history") }), nodes.history), nodes.log,
        h("details", { class: "sss-options" }, h("summary", { text: t("faultStatistics") }), nodes.faultStatistics),
        h("details", { class: "sss-options" }, h("summary", { text: t("operationHelp") }), h("p", { class: "ss-muted", text: t("guide") }), h("p", { class: "ss-muted", text: t("pauseHelp") }), h("p", { class: "ss-muted", text: t("clearSearchHelp") }))));
      renderReferences(); renderWindows(); render();
    }
    function renderReferences() {
      if (!nodes.reference) return;
      const usable = sets.filter(item => item.lenses?.["5x"]);
      nodes.reference.replaceChildren(h("option", { value: "", text: t(usable.length ? "selectReference" : "emptyReferences") }), ...usable.map(item => h("option", { value: item.id, text: item.name })));
      nodes.reference.value = selected;
    }
    function renderWindows() {
      if (!nodes.window) return;
      const usable = windows.filter(profile => profile.complete);
      nodes.window.replaceChildren(h("option", { value: "", text: t(usable.length ? "selectWindow" : "emptyWindows") }), ...usable.map(profile => h("option", { value: profile.id, text: profile.name })));
      nodes.window.value = selectedWindow;
    }
    async function refreshWindows() {
      const version = ++windowsGeneration;
      try {
        const value = await api.request("windows/state"); if (version !== windowsGeneration) return;
        const previous = windowProfile(); windows = Array.isArray(value.profiles) ? value.profiles : [];
        if (!windows.some(profile => profile.id === selectedWindow && profile.complete)) selectedWindow = windows.find(profile => profile.id === value.selected_id && profile.complete)?.id || "";
        if (previous && previous.revision !== windowProfile()?.revision) { gridPreview = null; error = t("windowChanged"); }
        renderWindows(); render();
      } catch (failure) { if (version === windowsGeneration) { windows = []; error = failure.message; renderWindows(); render(); } }
    }
    async function previewGrid() {
      const profile = windowProfile(), settings = settingsFrom(values);
      if (!profile || !profileReady() || busy() || gridPending || !validSpacing(settings)) return;
      gridPending = true; error = ""; const version = generation, key = planKey(); render();
      try { const result = await api.request("scan/plan", { window_profile_id: profile.id, window_profile_revision: profile.revision, step_px: settings.step_px });
        if (version === generation && key === planKey()) { gridPreview = result; signature = ""; }
      } catch (failure) { if (version === generation) error = failure.message; }
      finally { gridPending = false; render(); }
    }
    async function refreshReferences() {
      const version = ++refsGeneration;
      try { const value = await api.request("references"); if (version !== refsGeneration) return;
        const previous = selectedSet(); sets = Array.isArray(value.sets) ? value.sets : [];
        if (selected && !sets.some(item => item.id === selected && item.lenses?.["5x"])) selected = "";
        if (!selected) selected = sets.find(item => item.lenses?.["5x"])?.id || "";
        if (previous && previous.revision !== selectedSet()?.revision) error = t("referenceChanged");
        renderReferences(); render();
      } catch (failure) { if (version === refsGeneration) { error = failure.message; render(); } }
    }
    function apply(value) {
      if (value.run?.id !== state?.run?.id) stopEvidence = null;
      if (value.stop) stopEvidence = value.stop;
      state = value; available = true;
      if (!defaultsApplied && !touched) {
        const defaults = { ...DEFAULTS, ...(value.defaults || {}) };
        values = { step_px: String(defaults.step_px), minutes: String(defaults.max_seconds / 60), initial_autofocus: typeof defaults.initial_autofocus === "boolean" ? defaults.initial_autofocus : true, confidence_threshold: savedConfidence ?? String(defaults.confidence_threshold) };
        for (const [key, input] of Object.entries(nodes.inputs || {})) input.value = values[key];
      }
      defaultsApplied = true;
      if (dismissed !== runKey()) dismissed = "";
      render(); onChange();
    }
    async function refresh() {
      if (polling || pending) return; polling = true; const version = generation;
      try { const value = await api.request("scan/state"); if (version === generation) apply(value); }
      catch (failure) { if (version === generation) { available = false; error = failure.message; render(); onChange(); } }
      finally { polling = false; }
    }
    async function command(action, data) {
      if (pending || !available || (action === "start" ? busy() || !canStart() : action === "pause" ? !busy() : !state?.has_control)) return;
      pending = true; error = dismissed = ""; const version = ++generation; render(); onChange();
      try { const value = await api.request("scan/" + action, data, { timeout: 45000 }); if (version === generation) apply(value); }
      catch (failure) { if (version === generation) { error = failure.message; available = false; } }
      finally { if (version === generation) pending = false; render(); onChange(); }
    }
    async function start() {
      if (!windowProfile() || !profileReady() || !selectedSet()?.lenses?.["5x"] || parent?.objective !== "5x" || parent?.stage_ready === false || !state?.has_control || !parent?.has_control) return;
      const settings = settingsFrom(values);
      if (!validSpacing(settings)) { error = readiness(); render(); return; }
      gridPreview = null;
      return command("start", { reference_id: selectedSet().id, reference_revision: selectedSet().revision, window_profile_id: windowProfile().id, window_profile_revision: windowProfile().revision, ...settings });
    }
    async function clearSearch() {
      if (!available || busy() || !state?.run?.id) return;
      const identifier = state.run.id, version = ++generation;
      pending = true; render(); onChange();
      try {
        const value = await api.request("scan/clear", { id: identifier });
        if (version === generation) { error = dismissed = failedImage = ""; stopEvidence = null; apply(value); }
      } catch (failure) {
        if (version === generation) { error = failure.message; available = false; }
      } finally { if (version === generation) pending = false; render(); onChange(); }
    }
    async function resetFaultStatistics() {
      if (!available || pending || !state?.fault_statistics) return;
      const version = ++generation; pending = true; error = ""; render();
      try { const value = await api.request("scan/fault-statistics/reset", {}); if (version === generation) apply(value); }
      catch (failure) { if (version === generation) error = failure.message; }
      finally { if (version === generation) pending = false; render(); }
    }
    async function stop() {
      const version = ++generation; pending = false; error = dismissed = ""; render(); onChange();
      try { const value = await api.request("scan/stop", {}, { timeout: 45000 }); if (version === generation) apply(value); }
      catch (failure) { if (version === generation) { error = failure.message; available = false; render(); } }
      onChange();
    }
    function renderMap(run) {
      const grid = gridPreview?.grid || gridPreview || run?.grid;
      const bounds = gridPreview ? windowProfile()?.bounds : run?.window_profile?.bounds || windowProfile()?.bounds;
      const map = mapGeometry(gridPreview ? [] : run?.tiles || [], gridPreview ? [] : run?.candidates || [], grid, bounds);
      if (!map) { nodes.map.replaceChildren(h("p", { class: "ss-empty", text: t("mapEmpty") })); return; }
      const parts = [], recent = new Set(map.fields.slice(-8).map(item => item.tile));
      if (map.window.length) parts.push(svg("polygon", { points: map.window.map(p => p.join(",")).join(" "), class: "sss-window-outline" }));
      for (const { point: [x, y], completed } of map.planned) parts.push(svg("circle", { cx: x, cy: y, r: 2.5, class: "sss-grid-point" + (completed ? " sss-grid-point-done" : "") }));
      for (const { tile, points } of map.fields) {
        const type = tile.usable === false || tile.match_status === "image_unusable" ? "unusable" : "usable";
        const image = safeURL(tile.thumbnail_url) || (recent.has(tile) ? safeURL(tile.image_url) : null);
        if (image) { const [p, q, , r] = points; parts.push(svg("image", { href: image, width: 1, height: 1, preserveAspectRatio: "none", opacity: .65, transform: `matrix(${q[0] - p[0]} ${q[1] - p[1]} ${r[0] - p[0]} ${r[1] - p[1]} ${p[0]} ${p[1]})` })); }
        const title = svg("title"); title.textContent = `${(tile.index ?? 0) + 1} · ${t(type)} · X ${number(tile.position_rotations?.x)} / Y ${number(tile.position_rotations?.y)} rot`;
        parts.push(svg("polygon", { points: points.map(p => p.join(",")).join(" "), class: "sss-tile sss-tile-" + type }, title));
        const center = points.reduce((a, p) => [a[0] + p[0] / 4, a[1] + p[1] / 4], [0, 0]);
        parts.push(svgText(String((tile.index ?? 0) + 1), { x: center[0], y: center[1], class: "sss-map-index", "text-anchor": "middle" }));
      }
      for (const { point, candidate } of map.candidates) { const title = svg("title"); title.textContent = `${t("candidate")} · ${candidate.status || t("unknown")}`; parts.push(svg("circle", { cx: point[0], cy: point[1], r: 7, class: "sss-map-candidate" }, title)); }
      parts.push(svgText("X · rot →", { x: 775, y: 410, "text-anchor": "end", class: "sss-map-axis" }), svgText("Y · rot ↑", { x: 12, y: 20, class: "sss-map-axis" }));
      nodes.map.replaceChildren(svg("svg", { viewBox: "0 0 800 420", role: "img", "aria-label": t("coverage") }, ...parts));
    }
    function confidenceContent(data, threshold, prefix = "", continues = false) {
      const candidates = data?.candidates || (data?.candidate ? [data.candidate] : finite(data?.confidence_score) ? [data] : []);
      const pinned = finite(data?.confidence_threshold) ? data.confidence_threshold : finite(threshold) ? threshold : null;
      const status = data?.status === "low_confidence" && !continues ? "belowThreshold" : data?.status;
      const header = h("div", { class: "ss-toolbar-inline" }, h("strong", { text: t("candidateEvidence") + (status ? " · " + t(status) : "") }), h("span", { class: "ss-muted", text: t("runThreshold") + ": " + (pinned === null ? t("unknown") : pinned) }));
      const rows = candidates.map((item, index) => {
        const scored = finite(item.confidence_score), decision = item.accepted === true ? "accepted" : item.accepted === false ? "belowThreshold" : "unknown";
        const factors = Object.entries(item.confidence_factors || {}).filter(([, value]) => finite(value?.score) && finite(value?.weight));
        return h("div", { class: "ss-confidence-candidate", "data-role": "sss-" + prefix + "confidence-candidate" }, h("div", { class: "ss-confidence-summary" }, h("span", { text: t("candidate") + " " + (index + 1) }), h("strong", { text: scored ? item.confidence_score.toFixed(1) + " / 100" : t("unknown") }), h("span", { class: "ss-badge", text: t(decision) })),
          ...(factors.length ? [h("details", {}, h("summary", { text: t("factors") }), h("div", { class: "ss-confidence-factors" }, ...factors.map(([key, value]) => h("div", { class: "ss-confidence-factor" }, h("span", { text: t(key) }), h("meter", { min: 0, max: 100, value: value.score, "aria-label": t(key) }), h("span", { text: `${value.score.toFixed(1)} / 100 · ${t("weight")} ${Math.round(value.weight * 100)}%` })))))] : []));
      });
      return [header, ...rows, h("p", { class: "ss-muted", text: t(candidates.some(item => finite(item.confidence_score)) ? "confidenceMeaning" : "confidenceUnknown") })];
    }
    function renderImage(run) {
      const observation = run?.latest_observation, url = safeURL(observation?.image_url);
      const latest = run?.latest_match, match = latest?.observation_id && latest.observation_id !== observation?.id ? null : latest?.result || latest;
      nodes.confidence.hidden = !match;
      nodes.confidence.replaceChildren(...(match ? confidenceContent(match, run?.settings?.confidence_threshold, "", run?.status === "running" && !["centering", "verifying"].includes(run?.phase)) : []));
      nodes.focus.hidden = !observation;
      text(nodes.focus, t("focus") + ": " + t(observation?.focus?.status === "height_retained" ? "focusRetained" : observation?.focus?.status === "operator_assumed" ? "focusAssumed" : observation?.focus?.verified === true ? "focusVerified" : "focusUnverified"));
      const hasImage = url && url !== failedImage;
      nodes.imageWrap.hidden = !hasImage; nodes.imageEmpty.hidden = Boolean(hasImage); text(nodes.imageEmpty, t(url === failedImage ? "imageFailed" : "imageEmpty"));
      if (!hasImage) return;
      if (nodes.image.getAttribute("src") !== url) nodes.image.setAttribute("src", url);
      const width = observation.width, height = observation.height, parts = [];
      if (finite(width) && finite(height) && width > 0 && height > 0) {
        nodes.overlay.setAttribute("viewBox", `0 0 ${width} ${height}`);
        const candidates = match?.candidates || [];
        for (const candidate of candidates) {
          if (candidate.polygon?.every(p => Array.isArray(p) && p.length === 2 && p.every(finite))) parts.push(svg("polygon", { points: candidate.polygon.map(p => p.join(",")).join(" "), class: "sss-match-region" }));
          if (Array.isArray(candidate.anchor) && candidate.anchor.length === 2 && candidate.anchor.every(finite)) parts.push(svg("circle", { cx: candidate.anchor[0], cy: candidate.anchor[1], r: Math.max(width, height) * .012, class: "sss-match-anchor" }));
        }
      }
      nodes.overlay.replaceChildren(...parts);
    }
    function evidenceURL(run, row) {
      const explicit = safeURL(row?.image_url);
      if (explicit) return explicit;
      const base = safeURL(run?.artifact_base), artifact = row?.artifact;
      return base && typeof artifact === "string" && /^[0-9a-f]{32}\.png$/.test(artifact) ? base.replace(/\/$/, "") + "/" + artifact : null;
    }
    function renderRanking(run) {
      const value = JSON.stringify([run?.id, run?.workflow, run?.top_candidates, run?.winning_view, run?.selection, run?.grid, run?.coverage?.survey_complete, run?.status, run?.artifact_base, run?.settings?.confidence_threshold, api.lang?.()]);
      if (rankingSignature === value) return; rankingSignature = value;
      nodes.ranking.hidden = !run;
      const supported = ["adaptive_fixed_window_v1", "fixed_window_v1", "survey_then_best_v1"].includes(run?.workflow);
      text(nodes.rankingThreshold, t("runThreshold") + ": " + (supported && finite(run?.settings?.confidence_threshold) ? run.settings.confidence_threshold : t("unknown")));
      text(nodes.rankingStatus, t(!supported ? "rankedLegacy" : run?.grid?.remaining === 0 || run?.coverage?.survey_complete === true ? "rankedFinished" : activeStatus(run?.status) ? "rankingLive" : "rankedPartial"));
      const rows = supported && Array.isArray(run?.top_candidates) ? run.top_candidates.slice(0, 5) : [];
      nodes.rankingCards.replaceChildren(...(rows.length ? rows.map((row, index) => {
        const url = evidenceURL(run, row), match = row.match || {}, width = row.width, height = row.height, parts = [];
        const decision = row.accepted === true ? "accepted" : row.accepted === false ? "belowThreshold" : "unknown";
        const chosen = Boolean(run.selection?.candidate_id && run.selection.candidate_id === row.id || run.winning_view?.observation_id && run.winning_view.observation_id === row.observation_id), image = h("img", { class: "sss-image", src: safeURL(row.thumbnail_url) || url, alt: t("candidate") + " " + (index + 1), loading: "lazy", decoding: "async" });
        const fallback = h("p", { class: "ss-empty", text: t("imageFailed"), hidden: Boolean(url) });
        if (finite(width) && finite(height) && width > 0 && height > 0) {
          if (Array.isArray(match.polygon) && match.polygon.length >= 3 && match.polygon.every(p => Array.isArray(p) && p.length === 2 && p.every(finite))) parts.push(svg("polygon", { points: match.polygon.map(p => p.join(",")).join(" "), class: "sss-match-region" }));
          if (Array.isArray(match.anchor) && match.anchor.length === 2 && match.anchor.every(finite)) parts.push(svg("circle", { cx: match.anchor[0], cy: match.anchor[1], r: Math.max(width, height) * .015, class: "sss-match-anchor" }));
        }
        const imageWrap = h("div", { class: "sss-image-wrap", hidden: !url }, image, svg("svg", { class: "sss-overlay", viewBox: `0 0 ${width || 1} ${height || 1}`, "aria-hidden": "true" }, ...parts));
        image.addEventListener("error", () => { imageWrap.hidden = true; fallback.hidden = false; });
        const capture = row.capture_position_rotations || row.position_rotations, target = row.position_rotations;
        return h("article", { class: "sss-candidate-card" + (chosen ? " sss-candidate-selected" : ""), "data-role": "sss-ranked-candidate" },
          h("div", { class: "sss-candidate-heading" }, h("strong", { text: "#" + (index + 1) }), h("strong", { text: finite(row.confidence_score) ? row.confidence_score.toFixed(1) + " / 100" : "—" })),
          h("div", { class: "ss-row" }, h("span", { class: "ss-badge", text: t(decision) }), ...(chosen ? [h("span", { class: "ss-badge", text: t("selectedDestination") })] : [])),
          imageWrap, fallback,
          h("dl", { class: "sss-candidate-coordinates" }, h("dt", { text: t("capturePosition") }), h("dd", { text: number(capture?.x) + " / " + number(capture?.y) }), ...(["adaptive_fixed_window_v1", "fixed_window_v1"].includes(run.workflow) ? [] : [h("dt", { text: t("estimatedPosition") }), h("dd", { text: number(target?.x) + " / " + number(target?.y) })])),
          ...(row.eligible === false ? [h("p", { class: "ss-muted", text: t("ineligible") + (row.eligibility_reason ? " · " + row.eligibility_reason : "") })] : []),
          ...(url ? [h("a", { href: url, target: "_blank", rel: "noopener", text: t("viewImage") })] : []));
      }) : [h("p", { class: "ss-muted", text: t(supported ? "rankedEmpty" : "rankedLegacy") })]));
    }
    function renderObservations(run) {
      const value = JSON.stringify([run?.id, run?.observations, run?.artifact_base, api.lang?.()]);
      if (observationsSignature === value) return; observationsSignature = value;
      nodes.observations.hidden = !run;
      const rows = Array.isArray(run?.observations) ? run.observations : [];
      const labels = ["captureIndex", "captureTime", "capturePosition", "insertPosition", "captureScore", "matchState", "capturePurpose", "image"];
      nodes.observationRows.replaceChildren(...(rows.length ? [h("table", { class: "ss-table" }, h("thead", {}, h("tr", {}, ...labels.map(key => h("th", { scope: "col", text: t(key) })))), h("tbody", {}, ...rows.map((row, index) => {
        const pose = row.position_rotations, url = evidenceURL(run, row);
        return h("tr", {}, h("td", { text: String(index + 1) }), h("td", { text: row.captured_at || "—" }), h("td", { text: number(pose?.x) + " / " + number(pose?.y) }), h("td", { text: number(pose?.insert) }), h("td", { text: finite(row.confidence_score) ? row.confidence_score.toFixed(1) + " / 100" : "—" }), h("td", { text: row.usable === false ? t("unusable") : t(row.match_status === "low_confidence" ? "belowThreshold" : row.match_status || "unknown") }), h("td", { text: t(row.purpose || "unknown") }), h("td", {}, ...(url ? [h("a", { href: url, target: "_blank", rel: "noopener", text: t("viewImage") })] : [h("span", { text: "—" })])));
      }))) ] : [h("p", { class: "ss-muted", text: t("captureLogEmpty") })]));
    }
    function renderResult(run) {
      const result = run?.result, content = [];
      if (result) {
        const position = result.position_rotations || result.target_rotations || result.position;
        content.push(h("h3", { text: t("result") + " · " + t(result.status || run.status) }), h("p", { class: "ss-muted", text: result.message || t("resultHelp") }));
        if (position) content.push(h("p", { text: `${t("position")}: ${number(position.x)} / ${number(position.y)}` }));
        if (finite(result.error_px)) content.push(h("p", { text: `${t("error")}: ${number(result.error_px)}` }));
        const evidence = result.match || result.matching || result;
        if (evidence.confidence_score !== undefined || evidence.confidence_threshold !== undefined || evidence.candidate || evidence.candidates) content.push(h("section", { class: "ss-confidence", "data-role": "sss-result-confidence" }, ...confidenceContent(evidence, result.confidence_threshold ?? run?.settings?.confidence_threshold, "result-")));
      }
      const selection = run?.selection;
      if (selection?.candidate_id || run?.winning_view) {
        const actual = selection?.actual_rotations, verification = selection?.verification;
        content.push(h("p", { "data-role": "sss-selection-status", text: t("selectedDestination") + " · " + t(selection?.status || "unknown") }));
        if (actual) content.push(h("p", { text: `${t("finalMeasured")}: ${number(actual.x)} / ${number(actual.y)}` }));
        if (verification) content.push(h("p", { "data-role": "sss-final-verification", text: `${t("finalVerification")}: ${t(verification.status || "unknown")} · ${t("confidence")}: ${finite(verification.confidence_score) ? verification.confidence_score.toFixed(1) + " / 100" : "—"} · ${t("error")}: ${number(verification.error_px)}` }));
      }
      const winning = run?.winning_view;
      if (winning) {
        const pose = winning.position || winning.position_rotations;
        content.push(h("section", { class: "ss-status ss-stack", "data-role": "sss-winning-view" }, h("h3", { text: t("winningView") }), h("p", { text: `${t("capturePosition")}: ${number(pose?.x)} / ${number(pose?.y)} · ${t("confidence")}: ${finite(winning.confidence_score) ? winning.confidence_score.toFixed(1) + " / 100" : t("unknown")}` }), h("p", { class: "ss-muted", text: t("winningFootprint") }), h("p", { text: Array.isArray(winning.footprint_rotations) ? winning.footprint_rotations.map(point => `${number(Array.isArray(point) ? point[0] : point.x)} / ${number(Array.isArray(point) ? point[1] : point.y)}`).join(" · ") : t("unknown") })));
      }
      if (run && run.grid?.remaining !== 0 && run.coverage?.coverage_complete !== true) content.push(h("p", { class: "ss-muted", text: t(run.coverage?.survey_complete === true ? "rankedFinished" : "noCoverage") }));
      const report = safeURL(run?.report_url);
      if (report) content.push(h("a", { class: "ss-button", text: t("report"), href: report, download: "sample-search-" + run.id + ".json" }));
      nodes.result.replaceChildren(...content); nodes.result.hidden = !content.length;
      const results = stopEvidence || run?.stop_results;
      const rows = Array.isArray(results) ? results : Object.entries(results || {}).map(([device, value]) => ({ device, ...value }));
      nodes.stops.hidden = !rows.length; text(nodes.stops, [t("stopResults"), ...rows.map(row => `${t(row.device)}: ${row.outcome || row.stop || row.status || t("unknown")}`)].join(" · "));
    }
    function renderHistory() {
      const rows = state?.history || [], value = JSON.stringify([rows, api.lang?.(), busy(), state?.has_control, available]);
      if (value === historySignature) return; historySignature = value;
      nodes.history.replaceChildren(...(rows.length ? rows.map(row => {
        const report = safeURL(row.report_url), controls = [];
        if (report) controls.push(h("a", { class: "ss-button", text: t("report"), href: report, download: "sample-search-" + row.id + ".json" }));
        if (row.can_resume) { const resume = button("resume", () => command("resume", { id: row.id })); resume.disabled = busy() || !available || !state?.has_control; controls.push(resume); }
        const stamp = finite(row.started_at) ? new Date(row.started_at * 1000).toLocaleString(api.lang?.() === "zh" ? "zh-CN" : "en-US") : row.started_at || "—";
        return h("div", { class: "ss-profile" }, h("div", {}, h("strong", { text: t(row.status) }), h("p", { class: "ss-muted", text: stamp + " · " + (row.message || row.id) })), h("div", { class: "ss-row" }, ...controls));
      }) : [h("p", { class: "ss-muted", text: t("noHistory") })]));
    }
    function renderLog(run) {
      const value = JSON.stringify([run?.id, run?.log, run?.log_dropped, Array.isArray(run?.log) ? null : [run?.reason, run?.status, run?.message, run?.updated_at], api.lang?.()]);
      if (value === logSignature) return; logSignature = value;
      const rows = Array.isArray(run?.log) ? run.log.filter(row => row && typeof row === "object") : [];
      const legacy = !Array.isArray(run?.log) && run?.reason && !activeStatus(run?.status);
      if (legacy) rows.push({ timestamp: run.updated_at, severity: run.status === "failed" ? "error" : run.status === "completed" ? "info" : "warning", code: run.reason, message: run.message });
      const content = legacy ? [h("p", { class: "ss-muted", text: t("logLegacy") })] : [];
      if (Number.isInteger(run?.log_dropped) && run.log_dropped > 0) content.push(h("p", { class: "ss-muted", text: t("logDropped").replace("{count}", String(run.log_dropped)) }));
      for (const row of rows.slice().reverse()) {
        const severity = ["warning", "error", "info"].includes(row.severity) ? row.severity : "info";
        const date = new Date(finite(row.timestamp) ? row.timestamp * 1000 : row.timestamp || NaN);
        const validDate = Number.isFinite(date.getTime());
        const stamp = validDate ? date.toLocaleString(api.lang?.() === "zh" ? "zh-CN" : "en-US", { timeZoneName: "short" }) : row.timestamp || "—";
        const details = row.details || {}, axes = [];
        for (const axis of ["x", "y", "insert"]) {
          const data = details.axes?.[axis] || { target: details.target_rotations?.[axis], actual: details.actual_rotations?.[axis], delta: details.difference_rotations?.[axis], tolerance: details.tolerance_rotations?.[axis] };
          if (![data.target, data.actual, data.delta, data.tolerance].some(finite)) continue;
          const readings = [["target", data.target], ["actual", data.actual], ["difference", data.delta], ["logTolerance", data.tolerance]];
          const cells = readings.map(([key, amount]) => h("div", {}, h("dt", { text: t(key) }), h("dd", { text: finite(amount) ? amount.toFixed(6) : "—" })));
          axes.push(h("div", { class: "sss-log-axis" }, h("strong", { text: axis.toUpperCase() + " · " + t("axisUnits") }), h("dl", { class: "sss-log-values" }, ...cells)));
        }
        content.push(h("article", { class: "sss-log-entry sss-log-" + severity }, h("div", { class: "sss-log-meta" }, h("strong", { text: t(severity === "error" ? "logError" : severity) }), h("time", { text: stamp, datetime: validDate ? date.toISOString() : null }), h("code", { text: row.code || "" })), h("p", { text: row.message || row.code || t("unknown") }), ...axes));
      }
      if (!content.length) content.push(h("p", { class: "ss-muted", text: t("logEmpty") }));
      nodes.logItems.replaceChildren(...content);
    }
    function renderFaultStatistics(run) {
      const stats = state?.fault_statistics, recovery = run?.fault_recovery;
      const count = value => Number.isInteger(value) && value >= 0 ? String(value) : "—";
      const axis = motor => t({ top: "faultTop", bottom: "faultBottom", insert: "faultInsert" }[motor] || motor || "unknown");
      const stamp = value => { const date = new Date(finite(value) ? value * 1000 : value || NaN); return Number.isFinite(date.getTime()) ? date.toLocaleString(api.lang?.() === "zh" ? "zh-CN" : "en-US") : "—"; };
      nodes.resetFaultStatistics.disabled = pending || !available || !stats;
      nodes.faultCounts.replaceChildren(...[["faultTotal", stats?.total], ["faultRecovered", stats?.recovered], ["faultFailed", stats?.failed], ["faultTop", stats?.by_axis?.top], ["faultBottom", stats?.by_axis?.bottom], ["faultInsert", stats?.by_axis?.insert]].map(([key, value]) => h("div", { class: "ss-reading", "data-role": "sss-" + key }, h("span", { class: "ss-muted", text: t(key) }), h("strong", { text: count(value) }))));
      nodes.faultRecovery.hidden = !available || recovery?.active !== true;
      text(nodes.faultRecoveryStatus, `${t("faultRecovering")} · ${axis(recovery?.motor)} · ${recovery?.code || "—"} · ${t("faultAttempt")} ${count(recovery?.attempt)} / ${count(recovery?.limit)}${finite(recovery?.remaining_s) ? " · " + Math.max(0, recovery.remaining_s).toFixed(1) + " s " + t("recoveryRemaining") : ""}`);
      text(nodes.faultRecoveryMessage, recovery?.message || "");
      const codes = Object.entries(stats?.by_code || {}).map(([code, value]) => `${code}: ${count(value)}`).join(" · ");
      nodes.faultDetail.hidden = !codes && !stats?.reset_at;
      text(nodes.faultDetail, [codes ? t("faultTypes") + ": " + codes : "", stats?.reset_at ? t("faultResetAt") + ": " + stamp(stats.reset_at) : ""].filter(Boolean).join(" · "));
      const last = stats?.last; nodes.faultLast.hidden = !last;
      text(nodes.faultLast, last ? `${t("faultLast")}: ${axis(last.motor)} · ${last.code || "—"} · ${t(last.outcome || "unknown")} · ${stamp(last.at)}${last.message ? " · " + last.message : ""}` : "");
    }
    function render() {
      if (!nodes.start) return;
      const run = state?.run, working = busy(), settings = settingsFrom(values), p = selectedProfile();
      nodes.start.disabled = working || !available || !windowProfile() || !canStart() || !profileReady() || !selectedSet()?.lenses?.["5x"] || parent?.objective !== "5x" || parent?.stage_ready === false || !state?.has_control || !parent?.has_control || !validSpacing(settings);
      nodes.pause.disabled = pending || !available || !state?.has_control || !state?.busy || run?.status === "pausing";
      nodes.resume.disabled = working || !available || !state?.has_control || !run?.can_resume || run?.workflow === "adaptive_fixed_window_v1";
      nodes.clearSearch.disabled = working || !available || !run?.id;
      const resumeReason = run?.resume_blocked_reason || (run?.workflow === "adaptive_fixed_window_v1" ? t("adaptiveRetired") : "");
      nodes.resumeReason.hidden = !resumeReason; text(nodes.resumeReason, resumeReason);
      nodes.inputs.step_px.setAttribute("max", spacingMaximum());
      text(nodes.spacingLimit, [p?.bindings?.width, p?.bindings?.height].every(v => Number.isInteger(v) && v > 0) ? t("spacingLimit").replace("{value}", spacingMaximum()) : t("spacingGeometry"));
      nodes.reference.disabled = nodes.refresh.disabled = nodes.window.disabled = working; nodes.profile.disabled = working || !parent;
      nodes.preview.disabled = working || gridPending || !windowProfile() || !profileReady() || !validSpacing(settings);
      const bounds = windowProfile()?.bounds;
      text(nodes.windowBounds, bounds ? `${t("windowBounds")} · X ${number(bounds.x?.[0])} → ${number(bounds.x?.[1])} · Y ${number(bounds.y?.[0])} → ${number(bounds.y?.[1])}` : t("chooseWindow"));
      const preview = gridPreview?.grid || gridPreview;
      const count = value => Number.isInteger(value) && value >= 0 ? String(value) : "—";
      text(nodes.previewMessage, preview ? preview.adaptive ? `${t("previewReady")}: ${count(preview.rows)} ${t("rows")} · ${t("viewRange")}: ${count(preview.total_min)}–${count(preview.total_max)}` : `${t("previewReady")}: ${preview.total} · ${preview.rows} × ${preview.columns}` : t("previewHelp"));
      const spacing = preview || run?.grid, gap = spacing?.adaptive ? spacing.current_gap_px : spacing?.step_px ?? (!preview ? run?.settings?.step_px : settings.step_px);
      text(nodes.spacing, finite(gap) ? `${t(spacing?.adaptive ? "historicalGap" : preview ? "scanSpacing" : "currentGap")}: ${Number(gap.toFixed(1))} px${spacing?.adaptive ? "" : " · " + t("fixedGap")}` : t("spacingPending"));
      for (const input of Object.values(nodes.inputs)) input.disabled = working;
      nodes.initialAutofocus.checked = values.initial_autofocus; nodes.initialAutofocus.disabled = working;
      nodes.stop.disabled = false;
      text(nodes.runStatus, "5× · " + t(available ? run?.status || "idle" : "unavailable"));
      const profiles = (parent?.calibration?.xy?.profiles || []).filter(item => !item.objective || item.objective === "5x");
      const profileKey = JSON.stringify([profiles, p?.id, api.lang?.()]);
      if (nodes.profile._profileKey !== profileKey) {
        nodes.profile.replaceChildren(h("option", { value: "", text: t("noProfile") }), ...profiles.map(item => h("option", { value: item.id, disabled: !(item.complete_by_objective?.["5x"] ?? item.complete), text: item.name })));
        nodes.profile.value = p?.id || ""; nodes.profile._profileKey = profileKey;
      } text(nodes.readiness, readiness()); nodes.readiness.hidden = Boolean(run && working);
      text(nodes.phase, !available ? t(state ? "unavailable" : "loading") : t(run?.phase || run?.status || "idle"));
      const reason = run?.reason && t(run.reason) !== run.reason ? `${t(run.reason)} (${run.reason})` : run?.reason;
      text(nodes.message, dismissed === runKey() ? "" : run?.message || ""); text(nodes.reason, dismissed === runKey() || !reason ? "" : `${t("reason")}: ${reason}`);
      const recovery = run?.movement_feedback?.active === true ? run.movement_feedback : run?.recovery;
      nodes.recovery.hidden = !available || !activeStatus(run?.status) || recovery?.active !== true;
      const attempts = Number.isInteger(recovery?.attempts) && recovery.attempts >= 0 ? recovery.attempts : "—";
      const remaining = finite(recovery?.remaining_s) ? Math.max(0, recovery.remaining_s).toFixed(1) + " s" : "—";
      text(nodes.recoveryCount, `${t("recoveryCheck")} ${attempts} · ${remaining} ${t("recoveryRemaining")}`);
      text(nodes.recoveryCause, `${t("recoveryCause")}: ${recovery?.message || recovery?.reason || t("unknown")}`);
      nodes.clear.hidden = !run?.message || dismissed === runKey() || working;
      nodes.error.hidden = !error; text(nodes.errorText, error);
      nodes.metrics.replaceChildren(...[["views", run?.views_used ?? run?.tiles?.length ?? 0], ["elapsed", finite(run?.elapsed_s) ? (run.elapsed_s / 60).toFixed(1) + " min" : "0.0 min"], ["candidates", run?.candidates?.length ?? 0]].map(([key, value]) => h("div", { class: "ss-reading" }, h("span", { class: "ss-muted", text: t(key) }), h("strong", { text: String(value) }))));
      const grid = run?.grid;
      text(nodes.countsHelp, t(grid?.adaptive ? "historicalCountsHelp" : "countsHelp"));
      const counts = grid?.adaptive ? [["searched", count(grid.completed)], ["rowsDone", `${count(grid.rows_completed)} / ${count(grid.rows)}`], [grid.done ? "gridTotal" : "viewRange", grid.done ? count(grid.total) : `${count(grid.total_min)}–${count(grid.total_max)}`]] : [["searched", count(grid?.completed)], ["readyViews", count(grid?.remaining)], ["gridTotal", count(grid?.total)], ["gridShape", Number.isInteger(grid?.rows) && Number.isInteger(grid?.columns) ? `${grid.rows} × ${grid.columns}` : "—"]];
      nodes.coverageCounts.replaceChildren(...counts.map(([key, value]) => h("div", { class: "ss-reading", "data-role": "sss-count-" + key }, h("span", { class: "ss-muted", text: t(key) }), h("strong", { text: value }))));
      const step = run?.planned_step, delta = step?.pixel_delta, target = step?.target_rotations;
      const hasStep = Array.isArray(delta) && delta.length === 2 && delta.every(finite) && finite(target?.x) && finite(target?.y);
      nodes.step.hidden = !hasStep;
      const stepLabel = step?.motion_mode === "direct" ? ({initial_positioning: "initialPositioning", best_view_return: "bestViewReturn"}[step.purpose] || "requestedStep") : "requestedStep";
      text(nodes.step, hasStep ? `${t(stepLabel)} · ${t("pixelMove")}: ${number(delta[0])} / ${number(delta[1])} → ${t("targetPosition")}: ${number(target.x)} / ${number(target.y)}` : "");
      const next = JSON.stringify([gridPreview, windowProfile(), run?.grid, run?.window_profile, run?.winning_view, run?.tiles, run?.motion_views, run?.candidates, run?.latest_observation, run?.latest_match, run?.result, run?.selection, run?.report_url, run?.coverage, run?.stop_results, stopEvidence, failedImage, api.lang?.()]);
      if (signature !== next) { signature = next; renderMap(run); renderImage(run); renderResult(run); }
      renderRanking(run); renderObservations(run); renderHistory(); renderLog(run); renderFaultStatistics(run);
    }
    return {
      mount(node) { host = node; build(); },
      update(value) { const previous = planKey(); parent = value; if (previous !== planKey()) gridPreview = null; render(); },
      busy,
      async show() { visible = true; await Promise.all([refreshReferences(), refreshWindows(), refresh()]); if (visible && !timer) timer = environment.setInterval(() => { if (!environment.document?.hidden) refresh(); }, 1000); },
      hide() { visible = false; ++generation; ++refsGeneration; ++windowsGeneration; pending = false; environment.clearInterval(timer); timer = null; },
      rebuild: build,
      _test: { apply, refresh, refreshReferences, refreshWindows, previewGrid, start, stop, values: () => values, state: () => state },
    };
  }
  return { create, i18n, logic: { DEFAULTS, validSettings, settingsFrom, mapGeometry, safeURL } };
});
