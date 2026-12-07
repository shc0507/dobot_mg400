/* Automatic 5x search controls. Device commands stay in the Console executor. */
(function (root, factory) {
  const exported = factory(root);
  if (typeof module === "object" && module.exports) module.exports = exported;
  root.SampleSearchScan = exported;
})(typeof window === "undefined" ? globalThis : window, function (root) {
  "use strict";
  const DEFAULTS = { step_px: 200, max_tiles: 100, max_seconds: 1800, centering_tolerance_px: 10, initial_autofocus: true, confidence_threshold: 60 };
  const CONFIDENCE_KEY = "ai-chemistry.sample-search.scan-confidence-v1";
  const i18n = {
    en: {
      faultStatistics: "Stage fault statistics", faultStatisticsHelp: "Automatic searches only, across saved runs. Reset clears these counters. It does not clear device faults, delete search logs, or move equipment.", resetFaultStatistics: "Reset fault statistics", faultTotal: "Faults recorded", faultRecovered: "Recovered", faultFailed: "Recovery failed", faultTop: "X / Top", faultBottom: "Y / Bottom", faultInsert: "Insert", faultLast: "Last fault", faultTypes: "Fault types", faultResetAt: "Counters reset", faultRecovering: "Recovering stage fault", faultAttempt: "Attempt", fault_recovery: "Recovering stage fault", recovered: "Recovered", unresolved: "Not recovered",
      seed: "Starting view", initial_focus: "Initial focus", interior_route: "Observed route", anchor_recheck: "Route check", best_return: "Candidate return", best_position: "Candidate positioning", positioning_best: "Positioning best candidate", not_matched: "Not compared", verified: "Verified", unconfirmed: "Unconfirmed",
      survey_no_accepted_candidate: "Exploration finished · no eligible candidate meets the threshold", survey_best_positioned: "Best candidate positioned and checked", survey_best_unconfirmed: "Best candidate return · unconfirmed", survey_best_unpositioned: "Best candidate not positioned", finalMeasured: "Last measured X / Y (rot)", finalVerification: "Final image check", positioned_verified: "Positioned and checked", positioned_unconfirmed: "Return · unconfirmed", unpositioned: "Not positioned", returning: "Returning", positioning: "Positioning",
      rankedTitle: "Top 5 candidate areas", rankedHelp: "Ranking updates during exploration. After all reachable areas are searched and all four edge directions are observed, the stage returns to the highest-scoring eligible area if it meets your threshold.", rankedEmpty: "No geometric candidate has been recorded yet.", rankedLegacy: "This older search has no ranked survey evidence.", bestObserved: "Best observed score", capturePosition: "Captured X / Y (rot)", estimatedPosition: "Estimated target X / Y (rot)", selectedDestination: "Selected destination", ineligible: "Not eligible for automatic return", viewImage: "Open saved image", rankedPartial: "Partial results · exploration is not finished. No final destination has been selected.", rankedFinished: "Exploration finished within the inferred boundary. Review remaining evidence; this is not proof of complete physical chip coverage.", rankingLive: "Exploring · candidates are recorded without interrupting the scan.", ranking: "Ranking candidate areas", returning_best: "Returning to best candidate", best_positioning: "Positioning best candidate", best_verification: "Checking final view", survey_no_candidate: "Exploration finished · no eligible candidate meets the threshold", completed_best_positioned: "Best candidate positioned", completed_best_unverified: "Best candidate return · unconfirmed", no_scored_candidate: "No geometric score", captureLog: "Captured views and scores", captureLogHelp: "Every processed view retains its measured coordinates and matching result. A missing score means no geometric candidate was available; it does not mean zero confidence.", captureIndex: "View", captureTime: "Captured", capturePurpose: "Purpose", captureScore: "Best score", matchState: "Match result", insertPosition: "Insert (rot)", captureLogEmpty: "No processed views recorded.", scan: "Exploration", edge_return: "Edge return", transit: "Travel", anchor: "Route check", verification: "Verification", eligible: "Eligible", bestMatchVerified: "Final image match verified", bestMatchUnknown: "Final image match unconfirmed",
      confidenceThreshold: "Acceptance threshold (0–100)", confidenceHelp: "Default 60. Tune this value in Test matching. A lower threshold accepts weaker evidence. A new search saves this setting; Resume keeps the saved threshold.", confidence: "Confidence score", runThreshold: "Search threshold", confidenceUnknown: "This report has no confidence score.", confidenceMeaning: "Combined matching quality, not a probability. Geometry and movement checks still apply.", accepted: "Meets threshold", belowThreshold: "Below threshold", low_confidence: "Below threshold · search continues", no_match: "No geometric candidate", matched: "Matched", factors: "Score breakdown", agreement: "Consistent matches", support: "Number of supporting points", accuracy: "Geometric accuracy", spread: "Feature spread", weight: "weight", candidateEvidence: "Matching evidence", thresholdInvalid: "Enter an acceptance threshold from 0 to 100.",
      title: "Automatic 5× search", guide: "Start with a chip view inside the window at 5×. Select a saved reference and a 5× XY profile. Keep Insert fixed.",
      scope: "Explore the available area first. Record every view, then rank candidate areas and return to the best accepted area. X/Y uses calibrated steps and the initial focus height. 20× and 50× refinement are not included.",
      reference: "5× reference", emptyReferences: "No saved 5× reference", selectReference: "Choose a saved reference", refresh: "Refresh references", profile: "5× XY profile", noProfile: "Select a ready 5× profile below.",
      start: "Start search", pause: "Pause", resume: "Resume", stop: "Stop search", settings: "Search settings", step: "Scan step (raw px)", maxTiles: "Maximum views", maxMinutes: "Time budget (min)", tolerance: "Center tolerance (px)",
      clearSearch: "Clear search", clearSearchHelp: "Stop a running search first. Clear removes its map and results from this panel. Settings and saved reports remain. Select Start search to begin again from the current position.",
      settingsHelp: "The selected XY calibration converts pixel spacing to fixed encoder-rotation targets, including cross-axis effects. This sets distance, not speed. Limits or uncertain boundaries can leave the search incomplete.", pauseHelp: "Pause finishes the current bounded action. Stop cancels further work and requests device stops. The heavy stage can continue while it decelerates.",
      initialAutofocus: "Initial autofocus", initialAutofocusHelp: "On: autofocus once at the beginning. Off: use your manual focus. Later views, centering corrections, and Resume keep that height without autofocus.", focus: "Image focus", focusVerified: "Autofocus verified", focusAssumed: "Operator assumed · first view", focusRetained: "Initial height retained · focus not rechecked", focusUnverified: "Unverified",
      controlsRequired: "Take stage and microscope control before starting.", chooseReference: "Save a 5× image in Reference images, then select it here.", chooseObjective: "Select the physical 5× lens in Microscope controls before starting.", stageNotReady: "Check stage limits, faults, and fresh encoder readings in Motion.", ready: "Ready to start from the current view.",
      loading: "Loading search state…", unavailable: "Search state unavailable. Refresh before starting or resuming.", unknown: "Unavailable", idle: "Ready", running: "Searching", pausing: "Pausing", paused: "Paused", interrupted: "Interrupted", completed: "Complete", complete: "Complete", found: "5× candidate verified", incomplete: "Search incomplete", failed: "Failed", cancelled: "Cancelled", stopped: "Stopped", ambiguous: "Ambiguous", not_found: "Not found in covered area",
      preparing: "Preparing", moving: "Moving", settling: "Waiting for settlement", survey: "Inspecting the view", surveying: "Inspecting the view", focusing: "Focusing", capturing: "Capturing", matching: "Matching", centering: "Centering candidate", verifying: "Checking candidate", saving: "Saving progress", resuming: "Checking saved progress", storage_error: "Progress could not be saved",
      views: "Processed views", elapsed: "Elapsed", candidates: "Candidates", pending: "Pending views", coverage: "Search map", mapEmpty: "The map appears after the first captured view.", mapHelp: "Image footprints use calibrated encoder coordinates. Thumbnails are observations, not a stitched or complete window map.",
      usable: "Usable image", uncertain: "Usable · window uncertain", unusable: "Image unusable", blocked: "Usable · suspected rim", edge: "Dark edge detected", edgeHelp: "A broad dark border was detected. This is inferred edge evidence, not a confirmed window boundary.", candidate: "Candidate", current: "Current view", image: "Latest search image", imageEmpty: "No search image yet.", imageFailed: "The saved search image is unavailable.", imageHelp: "Saved raw image. Yellow marks show matching evidence, not the current live view.",
      evidence: "Search evidence", report: "Download report JSON", history: "Saved searches", noHistory: "No saved searches.", clear: "Clear message", result: "Result", resultHelp: "A verified 5× candidate does not prove uniqueness in unvisited regions. Review the image before higher-magnification work.",
      position: "X / Y (rot)", error: "Center error (px)", reason: "Reason", mitigation: "Next action", stopResults: "Stop results", stage: "Stage", microscope: "Microscope", noResult: "No candidate has been verified.",
      requestedStep: "Last requested step", pixelMove: "Image ΔX / ΔY (raw px)", targetPosition: "Target X / Y (rot)",
      waiting_for_readings: "Waiting for ready readings", recovering_stage_fault: "Recovering stage fault", detected: "Detected", recoveryCheck: "Readiness check", recoveryRemaining: "remaining", recoveryCause: "Cause", recoveryHelp: "Reading sensor status only. Physical commands are not repeated.",
      edge_detected: "Dark edge detected", edge_backtracking: "Turning back from edge", routing_inside: "Following the observed route", checking_anchor: "Checking a fresh view at the measured position",
      searched: "Searched fields", readyViews: "Ready", deferredViews: "Deferred", boundaryExcluded: "Edge-limited fields", countsHelp: "Searched fields are usable grid views compared with the reference. Edge-limited fields are included in Deferred and may be reconsidered. Processed views also include travel and verification captures.", deferred_frontier: "Deferred areas remain, but no observed approach route is available", frontier_exhausted: "No further grid views are scheduled; complete window coverage is unverified", view_budget: "View budget reached", tile_budget: "Grid-view budget reached", time_budget: "Time budget reached",
      boundaryDirections: "Window edge evidence", boundaryHelp: "Directions follow the raw camera image. The opening can be oval. Edge observations in all four directions do not prove complete coverage.", left: "Left", right: "Right", top: "Top", bottom: "Bottom", edgeObserved: "Edge observed", edgeNotObserved: "Not yet observed", missingDirections: "Still to observe", allDirections: "All four directions have inferred edge evidence. Coverage remains unverified.", boundaryUnknown: "Some directions have no recorded evidence.",
      log: "Warnings and errors", logHelp: "Saved with the search. Position warnings do not stop the search; check its current status above.", logEmpty: "No warnings or errors recorded.", logDropped: "Earlier entries omitted: {count}.", warning: "Warning", logError: "Error", info: "Information", logLegacy: "This older report has no event log. Its final message is shown.", axisUnits: "rotations", target: "Target", actual: "Measured", difference: "Difference (measured − target)", logTolerance: "Tolerance",
      invalidSettings: "Use an integer scan step from 1–2000 raw pixels, 1–500 views, 0.5–240 minutes, and 1–100 center tolerance pixels.", referenceChanged: "The selected reference changed. Review the saved reference before starting.", oldRun: "Saved search", noCoverage: "Window coverage is incomplete or unverified.", candidate_centered_5x: "5× candidate centered and checked",
    },
    zh: {
      faultStatistics: "位移台故障统计", faultStatisticsHelp: "仅统计自动搜索，跨搜索记录累计。重置只清除计数，不清除设备故障、不删除搜索日志，也不移动设备。", resetFaultStatistics: "重置故障统计", faultTotal: "故障次数", faultRecovered: "已恢复", faultFailed: "恢复失败", faultTop: "X / 上层", faultBottom: "Y / 下层", faultInsert: "Insert", faultLast: "最近故障", faultTypes: "故障类型", faultResetAt: "计数重置时间", faultRecovering: "正在恢复位移台故障", faultAttempt: "尝试", fault_recovery: "正在恢复位移台故障", recovered: "已恢复", unresolved: "未恢复",
      seed: "起始视图", initial_focus: "起始对焦", interior_route: "已观测路线", anchor_recheck: "路线检查", best_return: "返回候选", best_position: "候选定位", positioning_best: "定位最佳候选", not_matched: "未比较", verified: "已验证", unconfirmed: "未确认",
      survey_no_accepted_candidate: "探索结束 · 没有可用候选达到阈值", survey_best_positioned: "最佳候选已定位并检查", survey_best_unconfirmed: "返回最佳候选 · 未确认", survey_best_unpositioned: "最佳候选未定位", finalMeasured: "最近实测 X / Y（rot）", finalVerification: "最终图像检查", positioned_verified: "已定位并检查", positioned_unconfirmed: "返回 · 未确认", unpositioned: "未定位", returning: "返回中", positioning: "定位中",
      rankedTitle: "前 5 个候选区域", rankedHelp: "探索时持续更新排名。搜索完可到达区域并观测到 4 个边缘方向后，若最高分的可用候选达到阈值，位移台会返回该区域。", rankedEmpty: "尚未记录几何候选。", rankedLegacy: "此旧搜索没有排名扫描证据。", bestObserved: "已观测最高分", capturePosition: "采图 X / Y（rot）", estimatedPosition: "估计目标 X / Y（rot）", selectedDestination: "已选目的地", ineligible: "不能自动返回", viewImage: "打开已存图像", rankedPartial: "部分结果 · 探索尚未完成，未选择最终目的地。", rankedFinished: "推断边界内的探索已结束。请检查剩余证据；这不证明整个物理芯片已完全覆盖。", rankingLive: "探索中 · 记录候选，不中断扫描。", ranking: "候选区域排名", returning_best: "返回最佳候选", best_positioning: "定位最佳候选", best_verification: "检查最终视图", survey_no_candidate: "探索结束 · 没有可用候选达到阈值", completed_best_positioned: "最佳候选已定位", completed_best_unverified: "返回最佳候选 · 未确认", no_scored_candidate: "无几何分数", captureLog: "已采集视图和分数", captureLogHelp: "每个已处理视图都保存实测坐标和匹配结果。分数缺失表示没有几何候选，不表示置信度为零。", captureIndex: "视图", captureTime: "采集时间", capturePurpose: "用途", captureScore: "最高分", matchState: "匹配结果", insertPosition: "Insert（rot）", captureLogEmpty: "尚无已处理视图。", scan: "探索", edge_return: "边缘返回", transit: "移动", anchor: "路线检查", verification: "验证", eligible: "可用", bestMatchVerified: "最终图像匹配已验证", bestMatchUnknown: "最终图像匹配未确认",
      clearSearch: "清空搜索", clearSearchHelp: "运行中的搜索需先停止。清空会移除此面板的地图和结果，设置和已存报告保留。点击开始搜索，从当前位置重新开始。",
      confidenceThreshold: "接受阈值（0–100）", confidenceHelp: "默认 60。先在测试匹配中调整此值。降低阈值会接受较弱的证据。新搜索保存此配置，继续搜索沿用已存阈值。", confidence: "置信分数", runThreshold: "搜索阈值", confidenceUnknown: "此报告没有置信分数。", confidenceMeaning: "这是综合匹配质量，不是正确概率。几何和移动检查仍适用。", accepted: "达到阈值", belowThreshold: "低于阈值", low_confidence: "低于阈值 · 继续搜索", no_match: "没有几何候选", matched: "已匹配", factors: "分数明细", agreement: "一致匹配比例", support: "支持点数量", accuracy: "几何精度", spread: "特征分布", weight: "权重", candidateEvidence: "匹配证据", thresholdInvalid: "请输入 0 到 100 的接受阈值。",
      title: "自动 5× 搜索", guide: "先在 5× 下查看窗口内的芯片。选择已存参考图像和 5× XY 校准。保持 Insert 不动。",
      scope: "先探索可用区域。记录每个视图，再为候选区域排名并返回达到阈值的最佳区域。X/Y 使用校准步距并保持初始焦点高度。不含 20× 和 50× 精确定位。",
      reference: "5× 参考图像", emptyReferences: "没有已存 5× 参考图像", selectReference: "选择已存参考图像", refresh: "刷新参考集", profile: "5× XY 校准", noProfile: "请在下方选择就绪的 5× 校准。",
      start: "开始搜索", pause: "暂停", resume: "继续", stop: "停止搜索", settings: "搜索配置", step: "扫描步距（原始像素）", maxTiles: "最大视图数", maxMinutes: "时间预算（min）", tolerance: "居中容差（px）",
      settingsHelp: "所选 XY 校准将像素间距换算为固定编码器转数目标，包含轴间影响。此值设置距离，不是速度。限值或不确定边界可能使搜索不完整。", pauseHelp: "暂停会等待当前有界操作结束。停止会取消后续操作，并请求设备停止。重载位移台减速时仍会移动。",
      initialAutofocus: "起始自动对焦", initialAutofocusHelp: "开启：仅开始时自动对焦。关闭：使用手动焦点。后续视图、居中修正和继续搜索均保持该高度，不再自动对焦。", focus: "图像焦点", focusVerified: "自动对焦已验证", focusAssumed: "人工假定 · 起始视图", focusRetained: "保持初始高度 · 焦点未复测", focusUnverified: "未验证",
      controlsRequired: "开始前请取得位移台和显微镜控制权。", chooseReference: "请在参考图像中保存 5× 图像，然后在此选择。", chooseObjective: "请先在显微镜控制中选择实际的 5× 物镜。", stageNotReady: "请在运动页面检查限值、故障和编码器读数。", ready: "可以从当前视图开始。",
      loading: "正在读取搜索状态…", unavailable: "搜索状态不可用。刷新后才能开始或继续。", unknown: "不可用", idle: "就绪", running: "搜索中", pausing: "正在暂停", paused: "已暂停", interrupted: "已中断", completed: "已完成", complete: "已完成", found: "5× 候选已验证", incomplete: "搜索不完整", failed: "失败", cancelled: "已取消", stopped: "已停止", ambiguous: "结果不确定", not_found: "已覆盖区域未找到目标",
      preparing: "准备中", moving: "移动中", settling: "等待稳定", survey: "检查视图", surveying: "检查视图", focusing: "对焦中", capturing: "采集中", matching: "匹配中", centering: "候选居中", verifying: "检查候选", saving: "保存进度", resuming: "检查已存进度", storage_error: "进度保存失败",
      views: "已处理视图", elapsed: "用时", candidates: "候选", pending: "待采集视图", coverage: "搜索地图", mapEmpty: "采集第 1 个视图后显示地图。", mapHelp: "图像范围使用校准后的编码器坐标。缩略图不是拼接图，也不代表完整窗口。",
      usable: "可用图像", uncertain: "图像可用 · 窗口不确定", unusable: "图像不可用", blocked: "图像可用 · 疑似边框", edge: "检测到暗边缘", edgeHelp: "检测到宽暗边框。这是推断的边缘证据，不是已确认的窗口边界。", candidate: "候选", current: "当前视图", image: "最新搜索图像", imageEmpty: "尚无搜索图像。", imageFailed: "已存搜索图像不可用。", imageHelp: "此处显示已存原始图像。黄色标记表示匹配证据，不是当前实时画面。",
      evidence: "搜索证据", report: "下载报告 JSON", history: "已存搜索", noHistory: "没有已存搜索。", clear: "清除消息", result: "结果", resultHelp: "验证 5× 候选不能证明未访问区域没有相似目标。高倍操作前请检查图像。",
      position: "X / Y（rot）", error: "居中误差（px）", reason: "原因", mitigation: "下一步", stopResults: "停止结果", stage: "位移台", microscope: "显微镜", noResult: "尚未验证候选。",
      requestedStep: "上次请求步距", pixelMove: "图像 ΔX / ΔY（原始像素）", targetPosition: "目标 X / Y（rot）",
      waiting_for_readings: "等待读数就绪", recovering_stage_fault: "正在恢复位移台故障", detected: "已检测", recoveryCheck: "就绪检查", recoveryRemaining: "剩余", recoveryCause: "原因", recoveryHelp: "仅重读传感器状态，不重复发送设备动作命令。",
      edge_detected: "检测到暗边缘", edge_backtracking: "从边缘返回", routing_inside: "沿已观测路线移动", checking_anchor: "在实测位置检查新视图",
      searched: "已搜索视图", readyViews: "可搜索", deferredViews: "已推迟", boundaryExcluded: "边缘受限视图", countsHelp: "已搜索视图是已送入匹配的可用网格视图。边缘受限视图包含在已推迟中，之后可能重查。已处理视图还包含移动和验证采图。", deferred_frontier: "仍有推迟区域，但没有已观测到的可用接近路线", frontier_exhausted: "没有更多已安排的网格视图，完整窗口覆盖仍未验证", view_budget: "视图预算已用完", tile_budget: "网格视图预算已用完", time_budget: "时间预算已用完",
      boundaryDirections: "窗口边缘证据", boundaryHelp: "方向按相机原始图像定义。开口可以是椭圆形。4 个方向均观测到边缘，也不证明完整覆盖。", left: "左", right: "右", top: "上", bottom: "下", edgeObserved: "已观测边缘", edgeNotObserved: "尚未观测", missingDirections: "待观测方向", allDirections: "4 个方向均有推断的边缘证据，覆盖仍未验证。", boundaryUnknown: "部分方向没有已记录的证据。",
      log: "警告和错误", logHelp: "随搜索保存。位置偏差警告不会停止搜索，请查看上方当前状态。", logEmpty: "没有已记录的警告或错误。", logDropped: "已省略较早记录：{count} 条。", warning: "警告", logError: "错误", info: "信息", logLegacy: "此旧报告没有事件日志，仅显示最后一条消息。", axisUnits: "转数", target: "目标", actual: "实测", difference: "偏差（实测 − 目标）", logTolerance: "容差",
      invalidSettings: "扫描步距取 1–2000 原始像素的整数，视图数取 1–500，时间取 0.5–240 min，居中容差取 1–100 px。", referenceChanged: "所选参考集已更改。开始前请检查已存参考图像。", oldRun: "已存搜索", noCoverage: "窗口覆盖不完整，或尚未验证。", candidate_centered_5x: "5× 候选已居中并检查",
    },
  };
  const finite = value => typeof value === "number" && Number.isFinite(value);
  const number = value => finite(value) ? value.toFixed(4) : "—";
  const safeURL = value => typeof value === "string" && /^\/(?!\/)/.test(value) && !/[\r\n\\]/.test(value) ? value : null;
  const activeStatus = value => ["running", "pausing", "stopping"].includes(value);
  const settingsFrom = values => ({ step_px: Number(values.step_px ?? DEFAULTS.step_px), max_tiles: Number(values.max_tiles), max_seconds: Number(values.minutes) * 60, centering_tolerance_px: Number(values.centering_tolerance_px), initial_autofocus: values.initial_autofocus === undefined ? true : values.initial_autofocus, confidence_threshold: values.confidence_threshold === "" ? NaN : Number(values.confidence_threshold ?? DEFAULTS.confidence_threshold) });
  function validSettings(value) {
    return Number.isInteger(value.step_px) && value.step_px >= 1 && value.step_px <= 2000
      && Number.isInteger(value.max_tiles) && value.max_tiles >= 1 && value.max_tiles <= 500
      && finite(value.max_seconds) && value.max_seconds >= 30 && value.max_seconds <= 14400
      && finite(value.centering_tolerance_px) && value.centering_tolerance_px >= 1 && value.centering_tolerance_px <= 100
      && (value.confidence_threshold === undefined || finite(value.confidence_threshold) && value.confidence_threshold >= 0 && value.confidence_threshold <= 100)
      && (value.initial_autofocus === undefined || typeof value.initial_autofocus === "boolean");
  }
  function mapGeometry(tiles, candidates, edgeEvents = []) {
    const fields = tiles.filter(tile => Array.isArray(tile.footprint) && tile.footprint.length === 4 && tile.footprint.every(p => finite(p.x) && finite(p.y)));
    const edges = edgeEvents.filter(event => event.edge?.detected === true && finite(event.position_rotations?.x) && finite(event.position_rotations?.y));
    const points = [...fields.flatMap(tile => tile.footprint), ...edges.map(event => event.position_rotations)];
    if (!points.length) return null;
    let x0 = Math.min(...points.map(p => p.x)), x1 = Math.max(...points.map(p => p.x)), y0 = Math.min(...points.map(p => p.y)), y1 = Math.max(...points.map(p => p.y));
    const span = Math.max(x1 - x0, y1 - y0, 1e-9), pad = span * .06;
    x0 -= pad; x1 += pad; y0 -= pad; y1 += pad;
    const scale = Math.min(740 / (x1 - x0), 360 / (y1 - y0));
    const left = (800 - (x1 - x0) * scale) / 2, top = (420 - (y1 - y0) * scale) / 2;
    const project = p => [left + (p.x - x0) * scale, top + (y1 - p.y) * scale];
    return { fields: fields.map(tile => ({ tile, points: tile.footprint.map(project) })), candidates: candidates.filter(c => finite(c.position_rotations?.x) && finite(c.position_rotations?.y)).map(c => ({ candidate: c, point: project(c.position_rotations) })), edges: edges.map(event => ({ event, point: project(event.position_rotations) })), bounds: { x0, x1, y0, y1 } };
  }
  function create({ api, environment = root, canStart = () => true, onChange = () => {} }) {
    let host, nodes = {}, state = null, parent = null, sets = [], selected = "", available = false, pending = false, polling = false, visible = false, timer = null, generation = 0, refsGeneration = 0, error = "", dismissed = "", failedImage = "", signature = "", historySignature = "";
    let savedConfidence = null;
    try { const value = environment.localStorage?.getItem(CONFIDENCE_KEY); if (value !== null && value !== undefined && value !== "" && finite(Number(value)) && Number(value) >= 0 && Number(value) <= 100) savedConfidence = value; } catch (_) { /* Browser storage is optional. */ }
    let values = { step_px: "200", max_tiles: "100", minutes: "30", centering_tolerance_px: "10", initial_autofocus: true, confidence_threshold: savedConfidence ?? "60" }, touched = false, defaultsApplied = false, stopEvidence = null;
    let logSignature = "", rankingSignature = "", observationsSignature = "";
    const h = (tag, props, ...children) => api.el(tag, props, ...children);
    const t = key => i18n[api.lang?.() || "en"]?.[key] || i18n.en[key] || key;
    const text = (node, value) => { if (node && node.textContent !== String(value)) node.textContent = String(value); };
    const busy = () => pending || state?.busy === true || activeStatus(state?.run?.status);
    const button = (key, action, extra = "") => h("button", { type: "button", class: "ss-button " + extra, text: t(key), "data-role": "sss-" + key, onclick: action });
    const field = (key, node) => h("label", { class: "ss-field" }, h("span", { text: t(key) }), node);
    const selectedSet = () => sets.find(item => item.id === selected);
    const selectedProfile = () => { const c = parent?.calibration?.xy; return c?.profiles?.find(p => p.id === c.selected_ids?.["5x"]); };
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
      if (!profileReady()) return t("noProfile");
      if (parent?.objective !== "5x") return t("chooseObjective");
      if (!state?.has_control || !parent?.has_control) return t("controlsRequired");
      if (parent?.stage_ready === false) return parent.stage_message || t("stageNotReady");
      const threshold = settingsFrom(values).confidence_threshold;
      if (!finite(threshold) || threshold < 0 || threshold > 100) return t("thresholdInvalid");
      if (!validSettings(settingsFrom(values))) return t("invalidSettings");
      return t("ready");
    }
    function build() {
      if (!host) return;
      nodes = {}; signature = historySignature = logSignature = rankingSignature = observationsSignature = "";
      nodes.reference = h("select", { "data-role": "sss-reference", onchange: event => { selected = event.target.value; render(); } });
      nodes.refresh = button("refresh", refreshReferences);
      nodes.profile = h("p", { class: "ss-muted", "data-role": "sss-profile" });
      nodes.readiness = h("p", { class: "ss-muted", "data-role": "sss-readiness" });
      nodes.resumeReason = h("p", { class: "ss-muted", "data-role": "sss-resume-reason" });
      nodes.inputs = {};
      const inputs = [["step_px", "step"], ["max_tiles", "maxTiles"], ["minutes", "maxMinutes"], ["centering_tolerance_px", "tolerance"]].map(([key, label]) => {
        const node = h("input", { type: "text", inputmode: "decimal", value: values[key], "data-role": "sss-" + key, oninput: event => { values[key] = event.target.value; touched = true; render(); } }); nodes.inputs[key] = node; return field(label, node);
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
      nodes.boundarySides = h("div", { class: "sss-boundary-sides", "data-role": "sss-boundary-sides" });
      nodes.boundaryRemaining = h("p", { class: "ss-muted", "data-role": "sss-boundary-remaining" });
      nodes.boundary = h("section", { class: "sss-boundary", "data-role": "sss-boundary" }, h("h3", { text: t("boundaryDirections") }), nodes.boundarySides, nodes.boundaryRemaining, h("p", { class: "ss-muted", text: t("boundaryHelp") }));
      nodes.step = h("p", { class: "ss-muted", "data-role": "sss-planned-step" });
      nodes.map = h("div", { class: "sss-map", "data-role": "sss-map" });
      nodes.image = h("img", { class: "sss-image", alt: t("image"), "data-role": "sss-image", onerror: () => { failedImage = nodes.image.getAttribute("src"); render(); } });
      nodes.overlay = svg("svg", { class: "sss-overlay", "aria-hidden": "true" });
      nodes.imageWrap = h("div", { class: "sss-image-wrap" }, nodes.image, nodes.overlay);
      nodes.imageEmpty = h("p", { class: "ss-empty" });
      nodes.focus = h("p", { class: "ss-muted", "data-role": "sss-image-focus" });
      nodes.confidence = h("section", { class: "ss-confidence", "data-role": "sss-confidence" });
      nodes.edge = h("p", { class: "ss-muted", "data-role": "sss-image-edge" });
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
      nodes.faultStatistics = h("section", { class: "sss-fault-statistics", "data-role": "sss-fault-statistics" }, h("div", { class: "ss-toolbar-inline" }, h("h3", { text: t("faultStatistics") }), nodes.resetFaultStatistics), h("p", { class: "ss-muted", text: t("faultStatisticsHelp") }), nodes.faultCounts, nodes.faultRecovery, nodes.faultDetail, nodes.faultLast);
      const legend = h("div", { class: "sss-legend" }, ...["usable", "uncertain", "unusable", "blocked", "edge", "candidate"].map(key => h("span", { class: "sss-legend-" + key, text: t(key) })));
      host.replaceChildren(h("section", { class: "ss-card sss-card", "data-role": "sss-panel" }, h("div", { class: "ss-toolbar-inline" }, h("h2", { text: t("title") }), nodes.runStatus), h("p", { text: t("guide") }), h("p", { class: "ss-muted", text: t("scope") }),
        h("div", { class: "ss-objective-control" }, field("reference", nodes.reference), nodes.refresh), nodes.profile,
        h("div", { class: "ssm-threshold-setting" }, field("confidenceThreshold", nodes.inputs.confidence_threshold), h("p", { class: "ss-muted", text: t("confidenceHelp") })),
        h("details", {}, h("summary", { text: t("settings") }), h("div", { class: "ss-fields sss-settings" }, ...inputs), h("p", { class: "ss-muted", text: t("settingsHelp") })),
        h("div", { class: "sss-initial-focus" }, h("label", { class: "sss-toggle" }, nodes.initialAutofocus, h("span", { text: t("initialAutofocus") })), h("p", { class: "ss-muted", text: t("initialAutofocusHelp") })),
        h("div", { class: "ss-row" }, nodes.start, nodes.pause, nodes.resume, nodes.stop, nodes.clearSearch), nodes.readiness, h("p", { class: "ss-muted", text: t("pauseHelp") }), h("p", { class: "ss-muted", text: t("clearSearchHelp") }), nodes.resumeReason, nodes.notice, nodes.error,
        h("div", { class: "sss-progress", "data-role": "sss-progress" }, nodes.metrics, nodes.coverageCounts, h("p", { class: "ss-muted", text: t("countsHelp") }), nodes.boundary), nodes.step,
        h("div", { class: "sss-grid" }, h("section", { class: "ss-stack" }, h("h3", { text: t("coverage") }), nodes.map, legend, h("p", { class: "ss-muted", text: t("mapHelp") })), h("section", { class: "ss-stack" }, h("h3", { text: t("image") }), h("div", { class: "ss-evidence" }, nodes.imageWrap, nodes.imageEmpty), nodes.confidence, nodes.focus, nodes.edge, h("p", { class: "ss-muted", text: t("imageHelp") }))),
        nodes.ranking, nodes.result, nodes.observations, nodes.stops, h("details", {}, h("summary", { text: t("history") }), nodes.history), nodes.faultStatistics, nodes.log));
      renderReferences(); render();
    }
    function renderReferences() {
      if (!nodes.reference) return;
      const usable = sets.filter(item => item.lenses?.["5x"]);
      nodes.reference.replaceChildren(h("option", { value: "", text: t(usable.length ? "selectReference" : "emptyReferences") }), ...usable.map(item => h("option", { value: item.id, text: item.name })));
      nodes.reference.value = selected;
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
        values = { step_px: String(defaults.step_px), max_tiles: String(defaults.max_tiles), minutes: String(defaults.max_seconds / 60), centering_tolerance_px: String(defaults.centering_tolerance_px), initial_autofocus: typeof defaults.initial_autofocus === "boolean" ? defaults.initial_autofocus : true, confidence_threshold: savedConfidence ?? String(defaults.confidence_threshold) };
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
      if (!profileReady() || !selectedSet()?.lenses?.["5x"] || parent?.objective !== "5x" || parent?.stage_ready === false || !state?.has_control || !parent?.has_control) return;
      const settings = settingsFrom(values);
      if (!validSettings(settings)) { error = t("invalidSettings"); render(); return; }
      return command("start", { reference_id: selectedSet().id, reference_revision: selectedSet().revision, ...settings });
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
      const map = mapGeometry(run?.tiles || [], run?.candidates || [], run?.edge_events || []);
      if (!map) { nodes.map.replaceChildren(h("p", { class: "ss-empty", text: t("mapEmpty") })); return; }
      const parts = [], recent = new Set(map.fields.slice(-8).map(item => item.tile));
      for (const { tile, points } of map.fields) {
        const type = tile.visibility?.edge?.detected === true ? "edge" : !tile.usable ? "unusable" : tile.visibility?.classification === "rim_candidate" ? "blocked" : tile.visibility?.classification === "opening" ? "usable" : "uncertain";
        const image = safeURL(tile.thumbnail_url) || (recent.has(tile) ? safeURL(tile.image_url) : null);
        if (image) { const [p, q, , r] = points; parts.push(svg("image", { href: image, width: 1, height: 1, preserveAspectRatio: "none", opacity: .65, transform: `matrix(${q[0] - p[0]} ${q[1] - p[1]} ${r[0] - p[0]} ${r[1] - p[1]} ${p[0]} ${p[1]})` })); }
        const quality = type === "edge" ? " · " + t(tile.usable ? "usable" : "unusable") : "";
        const title = svg("title"); title.textContent = `${(tile.index ?? 0) + 1} · ${t(type)}${quality} · X ${number(tile.position_rotations?.x)} / Y ${number(tile.position_rotations?.y)} rot`;
        parts.push(svg("polygon", { points: points.map(p => p.join(",")).join(" "), class: "sss-tile sss-tile-" + type }, title));
        const center = points.reduce((a, p) => [a[0] + p[0] / 4, a[1] + p[1] / 4], [0, 0]);
        parts.push(svgText(String((tile.index ?? 0) + 1), { x: center[0], y: center[1], class: "sss-map-index", "text-anchor": "middle" }));
      }
      for (const { point, candidate } of map.candidates) { const title = svg("title"); title.textContent = `${t("candidate")} · ${candidate.status || t("unknown")}`; parts.push(svg("circle", { cx: point[0], cy: point[1], r: 7, class: "sss-map-candidate" }, title)); }
      for (const { point: [x, y], event } of map.edges) {
        const title = svg("title"); title.textContent = `${t("edge")} · X ${number(event.position_rotations.x)} / Y ${number(event.position_rotations.y)} rot`;
        parts.push(svg("polygon", { points: `${x},${y - 8} ${x + 8},${y} ${x},${y + 8} ${x - 8},${y}`, class: "sss-map-edge" }, title));
      }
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
      const tile = observation?.id ? [...(run?.tiles || []), ...(run?.motion_views || [])].findLast(item => item.observation_id === observation.id) : null;
      const edge = tile?.visibility?.edge || (observation?.id ? (run?.edge_events || []).findLast(item => item.observation_id === observation.id)?.edge : null);
      nodes.edge.hidden = edge?.detected !== true;
      const quality = typeof tile?.usable === "boolean" ? " · " + t(tile.usable ? "usable" : "unusable") : "";
      text(nodes.edge, `${t("edge")}${quality}. ${t("edgeHelp")}`);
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
      const value = JSON.stringify([run?.id, run?.workflow, run?.top_candidates, run?.selection, run?.coverage?.survey_complete, run?.status, run?.artifact_base, run?.settings?.confidence_threshold, api.lang?.()]);
      if (rankingSignature === value) return; rankingSignature = value;
      nodes.ranking.hidden = !run;
      const supported = run?.workflow === "survey_then_best_v1";
      text(nodes.rankingThreshold, t("runThreshold") + ": " + (supported && finite(run?.settings?.confidence_threshold) ? run.settings.confidence_threshold : t("unknown")));
      text(nodes.rankingStatus, t(!supported ? "rankedLegacy" : run?.coverage?.survey_complete === true ? "rankedFinished" : activeStatus(run?.status) ? "rankingLive" : "rankedPartial"));
      const rows = supported && Array.isArray(run?.top_candidates) ? run.top_candidates.slice(0, 5) : [];
      nodes.rankingCards.replaceChildren(...(rows.length ? rows.map((row, index) => {
        const url = evidenceURL(run, row), match = row.match || {}, width = row.width, height = row.height, parts = [];
        const decision = row.accepted === true ? "accepted" : row.accepted === false ? "belowThreshold" : "unknown";
        const chosen = run.selection?.candidate_id === row.id, image = h("img", { class: "sss-image", src: safeURL(row.thumbnail_url) || url, alt: t("candidate") + " " + (index + 1), loading: "lazy", decoding: "async" });
        const fallback = h("p", { class: "ss-empty", text: t("imageFailed"), hidden: Boolean(url) });
        if (finite(width) && finite(height) && width > 0 && height > 0) {
          if (Array.isArray(match.polygon) && match.polygon.length >= 3 && match.polygon.every(p => Array.isArray(p) && p.length === 2 && p.every(finite))) parts.push(svg("polygon", { points: match.polygon.map(p => p.join(",")).join(" "), class: "sss-match-region" }));
          if (Array.isArray(match.anchor) && match.anchor.length === 2 && match.anchor.every(finite)) parts.push(svg("circle", { cx: match.anchor[0], cy: match.anchor[1], r: Math.max(width, height) * .015, class: "sss-match-anchor" }));
        }
        const imageWrap = h("div", { class: "sss-image-wrap", hidden: !url }, image, svg("svg", { class: "sss-overlay", viewBox: `0 0 ${width || 1} ${height || 1}`, "aria-hidden": "true" }, ...parts));
        image.addEventListener("error", () => { imageWrap.hidden = true; fallback.hidden = false; });
        const capture = row.capture_position_rotations, target = row.position_rotations;
        return h("article", { class: "sss-candidate-card" + (chosen ? " sss-candidate-selected" : ""), "data-role": "sss-ranked-candidate" },
          h("div", { class: "sss-candidate-heading" }, h("strong", { text: "#" + (index + 1) }), h("strong", { text: finite(row.confidence_score) ? row.confidence_score.toFixed(1) + " / 100" : "—" })),
          h("div", { class: "ss-row" }, h("span", { class: "ss-badge", text: t(decision) }), ...(chosen ? [h("span", { class: "ss-badge", text: t("selectedDestination") })] : [])),
          imageWrap, fallback,
          h("dl", { class: "sss-candidate-coordinates" }, h("dt", { text: t("capturePosition") }), h("dd", { text: number(capture?.x) + " / " + number(capture?.y) }), h("dt", { text: t("estimatedPosition") }), h("dd", { text: number(target?.x) + " / " + number(target?.y) })),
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
      if (selection?.candidate_id) {
        const actual = selection.actual_rotations, verification = selection.verification;
        content.push(h("p", { "data-role": "sss-selection-status", text: t("selectedDestination") + " · " + t(selection.status || "unknown") }));
        if (actual) content.push(h("p", { text: `${t("finalMeasured")}: ${number(actual.x)} / ${number(actual.y)}` }));
        if (verification) content.push(h("p", { "data-role": "sss-final-verification", text: `${t("finalVerification")}: ${t(verification.status || "unknown")} · ${t("confidence")}: ${finite(verification.confidence_score) ? verification.confidence_score.toFixed(1) + " / 100" : "—"} · ${t("error")}: ${number(verification.error_px)}` }));
      }
      if (run && run.coverage?.coverage_complete !== true) content.push(h("p", { class: "ss-muted", text: t(run.coverage?.survey_complete === true ? "rankedFinished" : "noCoverage") }));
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
      nodes.start.disabled = working || !available || !canStart() || !profileReady() || !selectedSet()?.lenses?.["5x"] || parent?.objective !== "5x" || parent?.stage_ready === false || !state?.has_control || !parent?.has_control || !validSettings(settings);
      nodes.pause.disabled = pending || !available || !state?.has_control || !state?.busy || run?.status === "pausing";
      nodes.resume.disabled = working || !available || !state?.has_control || !run?.can_resume;
      nodes.clearSearch.disabled = working || !available || !run?.id;
      nodes.resumeReason.hidden = !run?.resume_blocked_reason; text(nodes.resumeReason, run?.resume_blocked_reason || "");
      nodes.reference.disabled = nodes.refresh.disabled = working;
      for (const input of Object.values(nodes.inputs)) input.disabled = working;
      nodes.initialAutofocus.checked = values.initial_autofocus; nodes.initialAutofocus.disabled = working;
      nodes.stop.disabled = false;
      text(nodes.runStatus, "5× · " + t(available ? run?.status || "idle" : "unavailable"));
      text(nodes.profile, t("profile") + ": " + (p?.name || t("noProfile"))); text(nodes.readiness, readiness()); nodes.readiness.hidden = Boolean(run && working);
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
      const coverage = run?.coverage || {};
      const counts = [["searched", coverage.searched], ["readyViews", coverage.ready ?? coverage.pending ?? coverage.pending_count], ["deferredViews", coverage.deferred], ["boundaryExcluded", coverage.boundary_excluded]];
      nodes.coverageCounts.replaceChildren(...counts.map(([key, value]) => h("div", { class: "ss-reading", "data-role": "sss-count-" + key }, h("span", { class: "ss-muted", text: t(key) }), h("strong", { text: Number.isInteger(value) && value >= 0 ? String(value) : "—" }))));
      const directions = ["left", "right", "top", "bottom"], sides = coverage.boundary_sides;
      nodes.boundary.hidden = !run;
      nodes.boundarySides.replaceChildren(...directions.map(side => {
        const observed = sides?.[side]?.status === "inferred", absent = sides?.[side]?.status === "not_observed";
        return h("div", { class: "sss-boundary-side" + (observed ? " sss-boundary-observed" : ""), "data-role": "sss-boundary-" + side }, h("strong", { text: t(side) }), h("span", { text: t(observed ? "edgeObserved" : absent ? "edgeNotObserved" : "unknown") }));
      }));
      const missing = directions.filter(side => sides?.[side]?.status === "not_observed"), allObserved = directions.every(side => sides?.[side]?.status === "inferred");
      text(nodes.boundaryRemaining, allObserved ? t("allDirections") : missing.length ? `${t("missingDirections")}: ${missing.map(t).join(" / ")}` : t("boundaryUnknown"));
      const step = run?.planned_step, delta = step?.pixel_delta, target = step?.target_rotations;
      const hasStep = Array.isArray(delta) && delta.length === 2 && delta.every(finite) && finite(target?.x) && finite(target?.y);
      nodes.step.hidden = !hasStep;
      text(nodes.step, hasStep ? `${t("requestedStep")} · ${t("pixelMove")}: ${number(delta[0])} / ${number(delta[1])} → ${t("targetPosition")}: ${number(target.x)} / ${number(target.y)}` : "");
      const next = JSON.stringify([run?.tiles, run?.edge_events, run?.motion_views, run?.candidates, run?.latest_observation, run?.latest_match, run?.result, run?.selection, run?.report_url, run?.coverage, run?.stop_results, stopEvidence, failedImage, api.lang?.()]);
      if (signature !== next) { signature = next; renderMap(run); renderImage(run); renderResult(run); }
      renderRanking(run); renderObservations(run); renderHistory(); renderLog(run); renderFaultStatistics(run);
    }
    return {
      mount(node) { host = node; build(); },
      update(value) { parent = value; render(); },
      busy,
      async show() { visible = true; await Promise.all([refreshReferences(), refresh()]); if (visible && !timer) timer = environment.setInterval(() => { if (!environment.document?.hidden) refresh(); }, 1000); },
      hide() { visible = false; ++generation; ++refsGeneration; pending = false; environment.clearInterval(timer); timer = null; },
      rebuild: build,
      _test: { apply, refresh, refreshReferences, start, stop, values: () => values, state: () => state },
    };
  }
  return { create, i18n, logic: { DEFAULTS, validSettings, settingsFrom, mapGeometry, safeURL } };
});
