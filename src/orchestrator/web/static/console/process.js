/* Furnace + microscope workspace (DSH-06). Described commands go through the console relay. */
(function (root, factory) {
  "use strict";
  const logic = factory();
  if (typeof module === "object" && module.exports) module.exports = logic;
  if (root && root.LabConsole) logic.install(root.LabConsole, root);
})(typeof window !== "undefined" ? window : globalThis, function () {
  "use strict";

  const POLL_MS = 1000;
  const LENS_OFFSET_PATH = "microscope/lens-offset";
  const DESCRIBE_RETRY_MS = 10000;
  const HISTORY_S = 3600;
  const CHART = { width: 560, height: 160, left: 40, right: 550, top: 20, bottom: 120 };
  // The temperature overlay on the microscope view: the last 30 minutes in the lower-left corner.
  const OVERLAY_S = 1800;
  const OVERLAY = { width: 300, height: 132, left: 12, right: 288, top: 50, bottom: 112 };
  const OVERLAY_KEY = "lab-process-temperature-overlay";
  const AF_LENSES = [
    { field: "five_x_half_range_pulses", label: "5×" },
    { field: "ten_x_half_range_pulses", label: "10×" },
    { field: "twenty_x_half_range_pulses", label: "20×" },
    { field: "fifty_x_half_range_pulses", label: "50×" },
  ];
  const AF_PRESETS = [100, 300, 500, 1500, 3000, 5000, 10000];
  const SVG_NS = "http://www.w3.org/2000/svg";
  const DEFAULT_STEP = { temperature_c: 100, ramp_rate_c_per_min: 5, hold_minutes: 10 };
  const ACTIVE_RECORDING = new Set(["starting", "recording"]);

  const i18n = {
    en: {
      "furnace.title": "Furnace · AI-808",
      "furnace.caps": "Caps {max} °C · {ramp} °C/min",
      "control.other": "another client has control",
      "control.take": "Take control", "control.release": "Release",
      "control.takeLabel": "Take control of the {device}", "control.releaseLabel": "Release the {device}",
      "furnace.stop": "Stop heat and gas", "furnace.connect": "Connect furnace", "furnace.connectFlow": "Connect gas flow",
      "furnace.linkLost": "Controller link lost at {time}. The readings are old. The service reconnects when the cable is back.",
      "tile.pv": "PV", "tile.sv": "SV", "tile.mode": "Mode", "tile.crucible": "Crucible (thermal)",
      "mode.HOLD": "Hold", "mode.RUN": "Run", "mode.STOPPED": "Stopped", "mode.DISCONNECTED": "Disconnected", "mode.UNKNOWN": "Unknown", "mode.RAMP": "Ramping",
      "chart.label": "Temperature over the last 60 minutes: PV {pv}, SV {sv}", "chart.start": "−60 min", "chart.now": "now",
      "overlay.button": "Temperature", "overlay.title": "Show PV and SV of the last 30 minutes on the microscope view", "overlay.start": "−30 min",
      "set.target": "Target °C", "set.ramp": "Ramp °C/min", "set.cap": "{label} ≤ {cap}", "set.apply": "Apply and run…",
      "set.confirm": "Heat the furnace to {target} °C at {ramp} °C/min?",
      "seq.title": "Sequence", "seq.add": "+ Add step", "seq.save": "Save sequence", "seq.start": "Start sequence…",
      "seq.step": "Step", "seq.target": "Target °C", "seq.ramp": "Ramp °C/min", "seq.hold": "Hold min",
      "seq.gas": "{gas} %", "seq.remove": "Remove step {n}", "seq.noChange": "No change",
      "seq.endGas": "End gas {gas} %", "seq.endUntil": "End gas until °C",
      "seq.confirm": "Start the {count}-step sequence? It heats the furnace.",
      "seq.state": "{phase}", "seq.stateRunning": "Step {n} · {phase}",
      "seq.holding": "Holding step {n}: {seconds} s left.", "seq.cooling": "End gas continues until the temperature is below {until} °C.",
      "seq.stepSlow": "Step {n} has not reached {target} °C after {minutes} min. The run continues.",
      "seq.endGasSlow": "The temperature is still above {until} °C after {hours} h of end gas. The run continues.",
      "seq.needEnd": "Enter an end-gas temperature when a step sets gas.", "seq.invalid": "Step {n}: enter a target, a ramp above 0 and a hold of 0 or more.",
      "seq.none": "Add at least 1 step.",
      "gas.title": "Gas", "gas.silent": "Gas box silent: no relay echo. Power cycle the gas box.", "gas.stopAll": "Stop all gas", "gas.flow": "Flow sccm for {gas}", "gas.send": "Send",
      "gas.colSet": "Set sccm", "gas.colFlow": "Flow sccm", "gas.colValve": "Valve",
      "gas.percentOf": "{percent} % of full scale {scale} sccm", "gas.scaleConfigured": "{percent} % of full scale {scale} sccm (configured: the MFC did not answer RFS)",
      "gas.entry": "0, or {min} to {max} sccm (2 % to 100 % of full scale)",
      "gas.noReply": "No reply", "gas.noReplyTitle": "The MFC does not answer the flow read.", "gas.notRead": "Not read yet",
      "gas.measuredAt": "Measured at {time} · MFC status: {status}",
      "gas.named": "Gas {n} · {gas}", "gasName.O2": "O2 oxygen", "gasName.H2": "H2 hydrogen (flammable)", "gasName.AR": "Ar argon",
      "mfcStatus.N": "normal", "mfcStatus.Z": "zero calibration", "mfcStatus.A": "alarm",
      "gas.identity": "MFC identity", "gas.fullScale": "Full scale {value}", "gas.fullScaleUnknown": "unknown",
      "gas.serial": "serial {value}", "gas.factor": "gas factor {value}",
      "mfcReply.silent": "no reply", "mfcReply.rejected": "NG", "mfcReply.error": "error", "mfcReply.skipped": "not sent",
      "gas.close": "Close", "gas.closeLabel": "Close {gas}", "gas.closeResult": "{gas} close: {outcome}",
      "valve.open": "Open", "valve.closed": "Closed", "valve.unknown": "Valve state unknown", "valve.unverified": "The gas relay did not echo this state.",
      "tile.ramp": "Ramp °C/min",
      "confirm.ok": "Confirm", "confirm.cancel": "Cancel",
      "scope.title": "Microscope",
      "scope.stop": "Stop", "scope.view": "Toupcam",
      "tile.offline": "OFFLINE",
      "obj.title": "Objective", "obj.name": "Objective {id}", "obj.named": "Objective {id}, {name}", "turret.title": "Turret",
      "obj.nudge": "Turn the turret {steps} full steps", "obj.offset": "Turret {offset} / ±{limit} full steps",
      "obj.offsetUnknown": "Turret offset unknown. Select another objective first.",
      "offset.title": "Lens offset", "offset.profile": "Lens Offsets profile", "offset.change": "Lens change",
      "offset.choose": "Select change", "offset.apply": "Apply offset", "offset.stop": "Stop stage",
      "offset.take": "Take stage control", "offset.release": "Release stage", "offset.other": "Stage in use",
      "offset.empty": "No ready profile", "offset.setup": "Save a profile in Sample Search → Calibration → Lens Offsets.",
      "offset.hint": "After switching lenses, select the change. Apply once to shift the current X/Y position.",
      "offset.control": "Take microscope and stage control to apply the offset.",
      "offset.demoControl": "Take stage control to try the offset in the preview.",
      "offset.wait": "Wait for the current operation to finish.", "offset.moving": "Moving the X/Y stage…",
      "offset.done": "Move completed. Measured X {x} · Y {y} rot", "offset.unavailable": "Lens offsets are unavailable.",
      "offset.failed": "The offset move did not finish. Check the stage position before trying again.",
      "focus.title": "Focus", "focus.jog": "Jog pulses", "focus.down": "Jog focus −", "focus.up": "Jog focus +",
      "focus.local": "Autofocus",
      "scope.operate": "Operation", "scope.calibration": "Calibration", "scope.tabs": "Microscope sections",
      "scope.profileRequired": "Select a complete encoder turret profile to switch lenses.",
      "scope.encoderRequired": "Align 5× by hand and set its zero reference before operating the turret.",
      "scope.sequence": "Focus 5× → 50×", "scope.sequenceHint": "Select any lens directly. The optional autofocus sequence runs 5× → 10× → 20× → 50×.",
      "focus.travel": "Manual travel limit", "focus.travelUnit": "quarter-step pulses", "focus.travelPresets": "Preset", "focus.travelCustom": "Custom",
      "focus.travelApply": "Apply", "focus.travelSaved": "Max focus travel saved.", "focus.travelInvalid": "Enter a whole number from 1 to 2147483647 pulses.",
      "focus.travelHelp": "Total focus movement allowed for manual jogs. Autofocus uses its own search budget. Neither setting is an absolute position limit.",
      "focus.travelCurrent": "Saved limit: {pulses} pulses", "focus.travelUnknown": "Saved limit unavailable",
      "af.title": "Autofocus status", "af.idle": "Not started", "af.waiting": "Waiting", "af.running": "Running", "af.verified": "Verified", "af.failed": "Failed", "af.stopped": "Stopped",
      "af.score": "Scan score {score}", "af.noScore": "No scan score", "af.phase": "{lens} · {phase}", "af.travel": "Total movement budget · {used} used / {limit} allowed pulses",
      "af.range": "Search half-range", "af.rangeLens": "Lens", "af.rangeSaved": "{lens} search range saved.", "af.rangeInvalid": "Enter a whole number from 4 to 1000000 pulses.",
      "af.rangeHelp": "{lens}: search ±{range} pulses around the starting point ({span} total span). Apply saves only this lens.",
      "af.rangeCurrent": "Saved ranges · quarter-step pulses", "af.rangeUnknown": "Search range unavailable", "af.rangeDirty": "Unsaved value for {lens}",
      "af.scanRange": "Scan half-range ±{range} pulses · {span} total span",
      "power.objective": "Turret", "power.focus": "Focus", "power.sleeping": "Asleep", "power.enabled": "Enabled", "power.disabled": "Released", "power.unknown": "Unknown",
      "rec.title": "Recording", "rec.off": "off", "rec.snapshot": "Save snapshot", "rec.start": "Start recording", "rec.stop": "Stop recording",
      "rec.arm": "Record next furnace sequence", "rec.disarm": "Cancel sequence recording",
      "rec.stabOn": "Turn stabilization on", "rec.stabOff": "Turn stabilization off",
      "rec.stabilization": "Image stabilization", "rec.stabEnabled": "On", "rec.stabDisabled": "Off", "rec.stabUnknown": "Unavailable",
      "camera.title": "Camera settings", "camera.auto": "Auto exposure", "camera.exposure": "Exposure (ms)", "camera.gain": "Gain (%)",
      "camera.apply": "Apply", "camera.white": "Auto white balance", "camera.refresh": "Refresh", "camera.read": "Open or refresh to read the camera settings.",
      "camera.help": "Apply changes the exposure settings. Auto white balance sends one request.", "camera.dirty": "Unapplied changes", "camera.loading": "Reading camera settings…",
      "camera.range": "Range: {min}–{max}", "camera.unsupported": "Unavailable on this camera", "camera.manual": "Turn Auto exposure off to edit exposure and gain.",
      "camera.readback": "Last read · Auto exposure: {auto} · Exposure: {exposure} ms · Gain: {gain} %", "camera.on": "On", "camera.off": "Off",
      "camera.invalid": "Enter a value within the camera range. Exposure must use whole microseconds; gain must be an integer.", "camera.control": "Take microscope control to change camera settings.",
      "camera.stale": "Camera session changed. Refresh before applying settings.", "camera.pending": "Request accepted. Waiting for the camera service.",
      "camera.applied": "Camera settings applied.", "camera.whiteRequested": "White balance requested.", "camera.unknown": "Command completion is unknown. Refresh the readback before another request.",
      "rec.state": "Recording: {status} · {frames} frames", "rec.armed": "Armed for the next furnace sequence.",
      "rec.path": "Snapshot path", "rec.pathInvalid": "Use a relative snapshot path without empty, . or .. parts.",
      "rec.name": "Run name", "rec.mode": "Mode", "rec.timeLapse": "Time lapse", "rec.live": "Live",
      "rec.interval": "Interval s", "rec.fps": "Output fps", "rec.error": "Recording error: {error}",
      "rec.invalid": "Enter a run name of at most 80 characters, an interval from 0.1 to 3600 s and an output rate from 0.1 to 120 fps.",
      "sent": "{action} sent.",
      "act.apply_setpoint": "Apply and run", "act.connect": "Connect furnace", "act.connect_flow": "Connect gas flow",
      "act.set_gas_flow": "Send flow", "act.set_sequence": "Save sequence", "act.start_sequence": "Start sequence",
      "act.autofocus": "Autofocus", "act.focus_move": "Focus jog", "act.objective_nudge": "Turret nudge",
      "act.record_with_sequence": "Record next furnace sequence", "act.select_objective": "Objective", "act.autofocus_sequence": "Focus 5× → 50×",
      "act.set_stabilization": "Stabilization", "act.snapshot": "Save snapshot", "act.start_recording": "Start recording",
      "act.stop_recording": "Stop recording", "refused": "Refused: {error}", "unknown": "The outcome is unknown. Check the device before you send it again.",
      "stop.result": "{device} stop: {outcome}",
      "outcome.confirmed": "confirmed", "outcome.pending": "pending", "outcome.unconfirmed": "not confirmed", "outcome.unknown": "unknown",
      "status.stale": "Data is stale ({age} s).", "status.unavailable": "Status is unavailable.",
      "fault": "Fault: {message}. Make sure the controller shows STOP, then acknowledge.",
      "fault.ack": "Acknowledge fault…", "fault.confirm": "Is the furnace safe and the controller at STOP? Acknowledging clears the fault.",
      "scope.fault": "Fault: {message}. Only Stop is allowed.",
      "scope.failed": "{action} failed: {message}",
      "message.clear": "Clear message", "scope.faultActive": "Fault. Only Stop is allowed.",
      "phase.idle": "Idle", "phase.ramping": "Ramping", "phase.holding": "Holding", "phase.cooling": "Cooling",
      "phase.stopped": "Stopped", "phase.fault": "Fault", "phase.applying": "Applying", "phase.complete": "Complete",
      "none": "—",
    },
    zh: {
      "furnace.title": "炉子 · AI-808",
      "furnace.caps": "上限 {max} °C · {ramp} °C/min",
      "control.other": "其他客户端有控制权",
      "control.take": "获取控制权", "control.release": "释放",
      "control.takeLabel": "获取{device}控制权", "control.releaseLabel": "释放{device}",
      "furnace.stop": "停止加热和气体", "furnace.connect": "连接炉子", "furnace.connectFlow": "连接气体流量计",
      "furnace.linkLost": "控制器连接在 {time} 中断。读数是旧的。线缆接回后，服务自动重新连接。",
      "tile.pv": "PV", "tile.sv": "SV", "tile.mode": "模式", "tile.crucible": "坩埚（热像）",
      "mode.HOLD": "保持", "mode.RUN": "运行", "mode.STOPPED": "已停止", "mode.DISCONNECTED": "未连接", "mode.UNKNOWN": "未知", "mode.RAMP": "升温中",
      "chart.label": "最近 60 分钟温度：PV {pv}，SV {sv}", "chart.start": "−60 分钟", "chart.now": "现在",
      "overlay.button": "温度", "overlay.title": "在显微镜画面上显示最近 30 分钟的 PV 和 SV", "overlay.start": "−30 分钟",
      "set.target": "目标 °C", "set.ramp": "速率 °C/min", "set.cap": "{label} ≤ {cap}", "set.apply": "应用并运行…",
      "set.confirm": "以 {ramp} °C/min 把炉子加热到 {target} °C？",
      "seq.title": "程序", "seq.add": "+ 添加步骤", "seq.save": "保存程序", "seq.start": "启动程序…",
      "seq.step": "步骤", "seq.target": "目标 °C", "seq.ramp": "速率 °C/min", "seq.hold": "保持 min",
      "seq.gas": "{gas} %", "seq.remove": "删除步骤 {n}", "seq.noChange": "不变",
      "seq.endGas": "结束气体 {gas} %", "seq.endUntil": "结束气体直到 °C",
      "seq.confirm": "启动 {count} 步程序？炉子会加热。",
      "seq.state": "{phase}", "seq.stateRunning": "步骤 {n} · {phase}",
      "seq.holding": "步骤 {n} 保持中：剩余 {seconds} s。", "seq.cooling": "结束气体持续到温度低于 {until} °C。",
      "seq.stepSlow": "步骤 {n} 在 {minutes} min 后仍未到达 {target} °C。程序继续运行。",
      "seq.endGasSlow": "结束气体 {hours} h 后温度仍高于 {until} °C。程序继续运行。",
      "seq.needEnd": "步骤设置了气体时，填写结束气体温度。", "seq.invalid": "步骤 {n}：填写目标温度、大于 0 的速率和不小于 0 的保持时间。",
      "seq.none": "至少添加 1 个步骤。",
      "gas.title": "气体", "gas.silent": "气体箱无回复：继电器没有回显。请给气体箱断电重启。", "gas.stopAll": "停止全部气体", "gas.flow": "{gas} 流量 sccm", "gas.send": "发送",
      "gas.colSet": "设定 sccm", "gas.colFlow": "实测 sccm", "gas.colValve": "阀门",
      "gas.percentOf": "满量程 {scale} sccm 的 {percent} %", "gas.scaleConfigured": "满量程 {scale} sccm 的 {percent} %（配置值：MFC 未回复 RFS）",
      "gas.entry": "0，或 {min} 至 {max} sccm（满量程的 2 % 至 100 %）",
      "gas.noReply": "无回复", "gas.noReplyTitle": "MFC 不回复流量读取。", "gas.notRead": "尚未读取",
      "gas.measuredAt": "{time} 实测 · MFC 状态：{status}",
      "gas.named": "气体 {n} · {gas}", "gasName.O2": "O2 氧气", "gasName.H2": "H2 氢气（易燃）", "gasName.AR": "Ar 氩气",
      "mfcStatus.N": "正常", "mfcStatus.Z": "零点校准", "mfcStatus.A": "报警",
      "gas.identity": "MFC 信息", "gas.fullScale": "满量程 {value}", "gas.fullScaleUnknown": "未知",
      "gas.serial": "序列号 {value}", "gas.factor": "气体系数 {value}",
      "mfcReply.silent": "无回复", "mfcReply.rejected": "NG", "mfcReply.error": "错误", "mfcReply.skipped": "未发送",
      "gas.close": "关闭", "gas.closeLabel": "关闭 {gas}", "gas.closeResult": "{gas} 关闭：{outcome}",
      "valve.open": "开", "valve.closed": "关", "valve.unknown": "阀门状态未知", "valve.unverified": "气体继电器没有回显此状态。",
      "tile.ramp": "速率 °C/min",
      "confirm.ok": "确认", "confirm.cancel": "取消",
      "scope.title": "显微镜",
      "scope.stop": "停止", "scope.view": "Toupcam",
      "tile.offline": "离线",
      "obj.title": "物镜", "obj.name": "物镜 {id}", "obj.named": "物镜 {id}，{name}", "turret.title": "转盘",
      "obj.nudge": "转盘转动 {steps} 整步", "obj.offset": "转盘 {offset} / ±{limit} 整步",
      "obj.offsetUnknown": "转盘偏移未知。先选择其他物镜。",
      "offset.title": "物镜偏移", "offset.profile": "物镜偏移配置", "offset.change": "物镜切换",
      "offset.choose": "选择切换方向", "offset.apply": "应用偏移", "offset.stop": "停止位移台",
      "offset.take": "获取位移台控制权", "offset.release": "释放位移台", "offset.other": "位移台使用中",
      "offset.empty": "暂无可用配置", "offset.setup": "请先在样品搜索 → 校准 → 物镜偏移中保存配置。",
      "offset.hint": "切换物镜后，选择切换方向。应用一次偏移，从当前 X/Y 位置移动。",
      "offset.control": "请先获取显微镜和位移台控制权。",
      "offset.demoControl": "请先获取位移台控制权，再预览偏移效果。",
      "offset.wait": "请等待当前操作完成。", "offset.moving": "正在移动 X/Y 位移台…",
      "offset.done": "移动完成。实测 X {x} · Y {y} 转", "offset.unavailable": "无法读取物镜偏移配置。",
      "offset.failed": "偏移移动未完成。重试前请检查位移台位置。",
      "focus.title": "对焦", "focus.jog": "点动脉冲", "focus.down": "对焦点动 −", "focus.up": "对焦点动 +",
      "focus.local": "自动对焦",
      "scope.operate": "操作", "scope.calibration": "校准", "scope.tabs": "显微镜分区",
      "scope.profileRequired": "选择完整的编码器转盘配置后，才能切换物镜。",
      "scope.encoderRequired": "手动对齐 5× 并设置零点后，再操作转盘。",
      "scope.sequence": "对焦 5× → 50×", "scope.sequenceHint": "可以直接选择任意物镜。也可以按 5× → 10× → 20× → 50× 运行自动对焦序列。",
      "focus.travel": "手动行程上限", "focus.travelUnit": "四分之一步脉冲", "focus.travelPresets": "预设", "focus.travelCustom": "自定义",
      "focus.travelApply": "应用", "focus.travelSaved": "已保存最大对焦行程。", "focus.travelInvalid": "请输入 1 到 2147483647 之间的整数脉冲。",
      "focus.travelHelp": "手动点动允许的对焦总移动量。自动对焦使用独立搜索预算。两种设置都不是绝对位置上限。",
      "focus.travelCurrent": "已存上限：{pulses} 脉冲", "focus.travelUnknown": "已存上限不可用",
      "af.title": "自动对焦状态", "af.idle": "尚未开始", "af.waiting": "等待", "af.running": "运行中", "af.verified": "已验证", "af.failed": "失败", "af.stopped": "已停止",
      "af.score": "扫描评分 {score}", "af.noScore": "暂无扫描评分", "af.phase": "{lens} · {phase}", "af.travel": "累计移动预算 · 已用 {used} / 允许 {limit} 脉冲",
      "af.range": "搜索半范围", "af.rangeLens": "物镜", "af.rangeSaved": "已保存 {lens} 搜索范围。", "af.rangeInvalid": "请输入 4 到 1000000 之间的整数脉冲。",
      "af.rangeHelp": "{lens}：在起点两侧搜索 ±{range} 脉冲（总跨度 {span}）。应用只保存当前物镜。",
      "af.rangeCurrent": "已存范围 · 四分之一步脉冲", "af.rangeUnknown": "搜索范围不可用", "af.rangeDirty": "{lens} 有未保存的值",
      "af.scanRange": "扫描半范围 ±{range} 脉冲 · 总跨度 {span}",
      "power.objective": "转盘", "power.focus": "对焦", "power.sleeping": "休眠", "power.enabled": "已启用", "power.disabled": "已释放", "power.unknown": "未知",
      "rec.title": "录制", "rec.off": "关", "rec.snapshot": "保存快照", "rec.start": "开始录制", "rec.stop": "停止录制",
      "rec.arm": "录制下一次炉子程序", "rec.disarm": "取消程序录制",
      "rec.stabOn": "开启防抖", "rec.stabOff": "关闭防抖",
      "rec.stabilization": "图像防抖", "rec.stabEnabled": "开", "rec.stabDisabled": "关", "rec.stabUnknown": "不可用",
      "camera.title": "相机设置", "camera.auto": "自动曝光", "camera.exposure": "曝光时间（毫秒）", "camera.gain": "增益（%）",
      "camera.apply": "应用", "camera.white": "自动白平衡", "camera.refresh": "刷新", "camera.read": "展开或刷新以读取相机设置。",
      "camera.help": "点击应用以设置曝光。自动白平衡只发送一次请求。", "camera.dirty": "有未应用的修改", "camera.loading": "正在读取相机设置…",
      "camera.range": "范围：{min}–{max}", "camera.unsupported": "此相机不支持", "camera.manual": "关闭自动曝光后可编辑曝光时间和增益。",
      "camera.readback": "上次读取 · 自动曝光：{auto} · 曝光：{exposure} 毫秒 · 增益：{gain} %", "camera.on": "开", "camera.off": "关",
      "camera.invalid": "请输入相机范围内的值。曝光时间须对应整数微秒，增益须为整数。", "camera.control": "修改相机设置前请取得显微镜控制权。",
      "camera.stale": "相机会话已改变。应用设置前请刷新。", "camera.pending": "请求已接受，等待相机服务完成。",
      "camera.applied": "相机设置已应用。", "camera.whiteRequested": "已请求白平衡。", "camera.unknown": "无法确认指令是否完成。再次请求前请刷新读数。",
      "rec.state": "录制：{status} · {frames} 帧", "rec.armed": "已准备录制下一次炉子程序。",
      "rec.path": "快照路径", "rec.pathInvalid": "快照路径必须是相对路径，不能有空段、. 或 ..。",
      "rec.name": "运行名称", "rec.mode": "模式", "rec.timeLapse": "延时", "rec.live": "实时",
      "rec.interval": "间隔 s", "rec.fps": "输出帧率", "rec.error": "录制错误：{error}",
      "rec.invalid": "运行名称最多 80 个字符，间隔为 0.1 到 3600 s，输出帧率为 0.1 到 120 fps。",
      "sent": "已发送 {action}。",
      "act.apply_setpoint": "应用并运行", "act.connect": "连接炉子", "act.connect_flow": "连接气体流量计",
      "act.set_gas_flow": "发送流量", "act.set_sequence": "保存程序", "act.start_sequence": "启动程序",
      "act.autofocus": "自动对焦", "act.focus_move": "对焦点动", "act.objective_nudge": "转盘微调",
      "act.record_with_sequence": "录制下一次炉子程序", "act.select_objective": "物镜", "act.autofocus_sequence": "对焦 5× → 50×",
      "act.set_stabilization": "防抖", "act.snapshot": "保存快照", "act.start_recording": "开始录制",
      "act.stop_recording": "停止录制", "refused": "已拒绝：{error}", "unknown": "结果未知。再次发送前先检查设备。",
      "stop.result": "{device}停止：{outcome}",
      "outcome.confirmed": "已确认", "outcome.pending": "等待中", "outcome.unconfirmed": "未确认", "outcome.unknown": "未知",
      "status.stale": "数据已过期（{age} s）。", "status.unavailable": "状态不可用。",
      "fault": "故障：{message}。确认控制器显示 STOP 后再确认故障。",
      "fault.ack": "确认故障…", "fault.confirm": "炉子安全且控制器处于 STOP 吗？确认后将清除故障。",
      "scope.fault": "故障：{message}。只允许停止。",
      "scope.failed": "{action} 失败：{message}",
      "message.clear": "清除消息", "scope.faultActive": "故障。只允许停止。",
      "phase.idle": "空闲", "phase.ramping": "升温中", "phase.holding": "保持中", "phase.cooling": "冷却中",
      "phase.stopped": "已停止", "phase.fault": "故障", "phase.applying": "应用中", "phase.complete": "已完成",
      "none": "—",
    },
  };

  // Pure logic ---------------------------------------------------------------

  function degrees(value) { return finite(value) === null ? "—" : fmt(value) + " °C"; }

  function finite(value) { return typeof value === "number" && Number.isFinite(value) ? value : null; }

  function cameraRange(settings, key) {
    const range = settings?.ranges?.[key];
    return range && Number.isSafeInteger(range.min) && Number.isSafeInteger(range.max) && range.min >= 0 && range.max >= range.min ? range : null;
  }

  function cameraParameters(snapshot, draft, dirty) {
    const settings = snapshot?.settings, supported = settings?.supported || {}, params = {};
    if (dirty.has("auto_exposure") && supported.auto_exposure && typeof draft.auto_exposure === "boolean") params.auto_exposure = draft.auto_exposure;
    if (draft.auto_exposure === false) {
      for (const [field, key, factor] of [["exposure_ms", "exposure_us", 1000], ["gain", "gain", 1]]) {
        if (!dirty.has(field)) continue;
        const range = cameraRange(settings, key), raw = Number(draft[field]) * factor, value = Math.round(raw);
        if (!supported[key] || !range || !String(draft[field]).trim() || !Number.isSafeInteger(value) || Math.abs(raw - value) > 1e-7 || value < range.min || value > range.max) return null;
        params[key] = value;
        if (supported.auto_exposure) params.auto_exposure = false;
      }
    }
    return Object.keys(params).length ? params : null;
  }

  function fmt(value, digits = 1) {
    const number = finite(value);
    return number === null ? "—" : number.toFixed(digits);
  }

  /** Scale the history to SVG points. Rows are [unix_s, pv, sv]. The span and the box default to the furnace chart. */
  function chartModel(history, now, span = HISTORY_S, box = CHART) {
    const rows = (Array.isArray(history) ? history : []).filter(row => Array.isArray(row) && finite(row[0]) !== null && now - row[0] <= span);
    const values = rows.flatMap(row => [finite(row[1]), finite(row[2])]).filter(value => value !== null);
    const top = Math.max(600, Math.ceil(Math.max(0, ...values) / 300) * 300);
    const x = stamp => box.left + (box.right - box.left) * (1 - Math.min(span, Math.max(0, now - stamp)) / span);
    const y = value => box.bottom - (box.bottom - box.top) * Math.max(0, value) / top;
    const line = index => rows.filter(row => finite(row[index]) !== null).map(row => `${x(row[0]).toFixed(1)},${y(row[index]).toFixed(1)}`).join(" ");
    return { top, pv: line(1), sv: line(2), count: rows.length };
  }

  /** Build the set_sequence parameters from editor rows; throw {key, vars} on invalid input. */
  function sequenceParams(rows, endGas, endUntil) {
    if (!rows.length) throw { key: "seq.none" };
    const steps = rows.map((row, index) => {
      const step = {
        temperature_c: Number(row.temperature_c),
        ramp_rate_c_per_min: Number(row.ramp_rate_c_per_min),
        hold_minutes: Number(row.hold_minutes),
      };
      if (String(row.temperature_c).trim() === "" || !Number.isFinite(step.temperature_c) || step.temperature_c < 0
        || !Number.isFinite(step.ramp_rate_c_per_min) || step.ramp_rate_c_per_min <= 0
        || String(row.hold_minutes).trim() === "" || !Number.isFinite(step.hold_minutes) || step.hold_minutes < 0) {
        throw { key: "seq.invalid", vars: { n: index + 1 } };
      }
      const gas = {};
      for (const [channel, value] of Object.entries(row.gas || {})) {
        if (String(value).trim() === "") continue;
        const number = Number(value);
        if (!Number.isFinite(number) || number < 0 || number > 100) throw { key: "seq.invalid", vars: { n: index + 1 } };
        gas[channel] = number;
      }
      if (Object.keys(gas).length) step.gas = gas;
      return step;
    });
    const params = { steps };
    const until = String(endUntil ?? "").trim();
    if (steps.some(step => step.gas) && until === "") throw { key: "seq.needEnd" };
    if (until !== "") {
      params.end_gas_until_c = Number(until);
      params.end_gas = {};
      for (const [channel, value] of Object.entries(endGas || {})) params.end_gas[channel] = Number(value) || 0;
    }
    return params;
  }

  function editorRows(sequence) {
    const steps = Array.isArray(sequence?.steps) && sequence.steps.length ? sequence.steps : [DEFAULT_STEP];
    return steps.map(step => ({
      temperature_c: String(step.temperature_c ?? ""),
      ramp_rate_c_per_min: String(step.ramp_rate_c_per_min ?? ""),
      hold_minutes: String(step.hold_minutes ?? ""),
      gas: Object.fromEntries([0, 1, 2].map(channel => [String(channel), step.gas?.[channel] ?? step.gas?.[String(channel)] ?? ""]).map(([k, v]) => [k, String(v)])),
    }));
  }

  /** The editor form of a furnace sequence, to see when another client changed it. */
  function sequenceKey(sequence) {
    return JSON.stringify([editorRows(sequence), sequence?.end_gas_until_c ?? null, sequence?.end_gas ?? null]);
  }

  function modeKey(furnace) {
    const mode = furnace?.control_mode || "DISCONNECTED";
    if (mode === "RUN" && furnace?.waiting_for_program_step_2) return "mode.RAMP";
    return i18n.en["mode." + mode] ? "mode." + mode : "mode.UNKNOWN";
  }

  /** The text of a sequence warning from the furnace service, or "". */
  function seqWarning(warning) {
    if (!warning || typeof warning !== "object") return "";
    const t = view.api.t;
    if (warning.code === "step_slow") {
      return t("seq.stepSlow", { n: (warning.step_index ?? 0) + 1, target: fmt(warning.target_c, 0), minutes: warning.minutes });
    }
    if (warning.code === "end_gas_slow") return t("seq.endGasSlow", { until: fmt(warning.end_gas_until_c, 0), hours: warning.hours });
    return typeof warning.message === "string" ? warning.message : "";
  }

  function recordingId(cryptoObject) {
    const bytes = cryptoObject.getRandomValues(new Uint8Array(16));
    return Array.from(bytes, value => value.toString(16).padStart(2, "0")).join("");
  }

  function objectiveIds(description) {
    const ids = description?.commands?.select_objective?.params?.properties?.id?.enum;
    return Array.isArray(ids) && ids.every(Number.isSafeInteger) ? ids.slice(0, 8) : [0, 1, 2, 3];
  }

  /** The described objective name for an ID, such as "10x". Null when the service gives none. */
  function objectiveName(description, id) {
    const name = description?.commands?.select_objective?.params?.properties?.id?.names?.[String(id)];
    return typeof name === "string" && name.trim() ? name.trim().slice(0, 12) : null;
  }

  /** The described turret nudges in full steps, ascending. None when the service has no objective_nudge. */
  function nudgeSteps(description) {
    const steps = description?.commands?.objective_nudge?.params?.properties?.steps?.enum;
    return Array.isArray(steps) && steps.every(Number.isSafeInteger) ? steps.slice(0, 8).sort((a, b) => a - b) : [];
  }

  function signed(value) { return value > 0 ? "+" + value : value < 0 ? "−" + Math.abs(value) : "0"; }

  /** The snapshot params: {} for the service default, {path} for a relative path, or null. */
  function snapshotParams(text) {
    const value = String(text ?? "").trim();
    if (!value) return {};
    if (value.length > 4096 || value.startsWith("/") || value.includes("\\") || /[\x00-\x1f\x7f]/.test(value)
      || value.split("/").some(part => !part || part === "." || part === "..")) return null;
    return { path: value };
  }

  /** The start_recording options from the page fields; throw {key} on invalid input. */
  function recordingParams(fields) {
    const params = { mode: fields?.mode === "live" ? "live" : "time_lapse" };
    const name = String(fields?.name ?? "").trim();
    if (name.length > 80 || /[\x00-\x1f\x7f]/.test(name)) throw { key: "rec.invalid" };
    if (name) params.run_name = name;
    const number = (text, max) => {
      const value = String(text ?? "").trim();
      const result = Number(value);
      return /^(?:\d+(?:\.\d*)?|\.\d+)$/.test(value) && result >= 0.1 && result <= max ? result : null;
    };
    params.output_fps = number(fields?.fps, 120);
    if (params.output_fps === null) throw { key: "rec.invalid" };
    if (params.mode === "time_lapse") {
      params.capture_interval_seconds = number(fields?.interval, 3600);
      if (params.capture_interval_seconds === null) throw { key: "rec.invalid" };
    }
    return params;
  }

  /** The valve state word key of 1 gas channel (null when unknown) and whether the relay echoed it. */
  function valveState(valve) {
    if (valve?.open !== true && valve?.open !== false) return { key: null, confirmed: false };
    return { key: valve.open ? "valve.open" : "valve.closed", confirmed: valve.verified === true };
  }

  function caps(description) {
    const props = description?.commands?.apply_setpoint?.params?.properties || {};
    return { max: finite(props.temperature_c?.maximum), ramp: finite(props.ramp_rate_c_per_min?.maximum) };
  }

  function holder(api, device) {
    const entry = api.controls().find(item => item.device === device && item.state === "held");
    if (api.owns(device)) return "mine";
    const card = (api.state()?.services || []).find(item => item.id === device);
    return entry || card?.lease_holder ? "other" : "free";
  }

  // Workspace ----------------------------------------------------------------

  function install(LabConsole, root) {
    LabConsole.register({ id: "process", i18n, mount: (node, api) => mount(node, api, root), show, hide });
  }

  const view = { api: null, root: null, global: null, timer: null, status: null, describe: {}, describeAt: {}, rows: null, dirty: false,
    endGas: { 0: "0", 1: "0", 2: "0" }, endUntil: "", target: "200", ramp: "10", jog: "100", flows: { 0: "0", 1: "0", 2: "0" },
    confirm: null, busy: new Set(), scopeTile: null, overlay: null, overlayOn: false, nodes: {}, open: {}, scopeTab: "operate", turretCalibration: null,
    lensOffset: { state: null, profile: "", change: "", error: "", reading: false, epoch: 0, readAt: 0 },
    focusTravel: "20000", focusTravelDirty: false, focusTravelSaved: null, focusTravelRead: false,
    cameraSettings: null, cameraDraft: { auto_exposure: null, exposure_ms: "", gain: "" }, cameraDirty: new Set(), cameraReadAttempted: false,
    cameraReading: false, cameraReadEpoch: 0, cameraDraftEpoch: 0, cameraPending: null, cameraError: "", cameraMessage: "", cameraUnknown: false,
    afLens: 0, afDrafts: {}, afDirty: new Set(), afSettings: null, afSettingsRead: false, afSettingsEpoch: 0, afSettingsPending: false, afPollSequence: 0, afAcceptedSequence: 0,
    messages: {}, snapPath: "", rec: { name: "", mode: "time_lapse", interval: "30", fps: "1" } };

  function show() {
    if (!view.api || view.timer) return;
    view.lensOffset.readAt = 0;
    view.turretCalibration?.show();
    view.turretCalibration?.setCalibrationVisible?.(view.scopeTab === "calibration");
    poll();
    view.timer = setInterval(poll, POLL_MS);
  }

  function hide() {
    view.turretCalibration?.hide();
    if (view.timer) clearInterval(view.timer);
    view.timer = null;
  }

  async function poll() {
    // Keep status and settings reads in one poll so older replies cannot replace them.
    if (view.polling) return;
    view.polling = true;
    if (view.scopeTab === "operate") readLensOffset();
    try {
      const afEpoch = view.afSettingsEpoch, afPollSequence = ++view.afPollSequence;
      const currentSettingsRead = () => afEpoch === view.afSettingsEpoch && afPollSequence >= view.afAcceptedSequence;
      const acceptSettings = settings => {
        if (currentSettingsRead()) { view.afSettings = settings; view.afAcceptedSequence = afPollSequence; }
      };
      try { view.status = await view.api.request("status"); }
      catch { view.status = null; }
      const travel = view.status?.microscope?.focus_travel_limit_pulses;
      if (Number.isSafeInteger(travel) && travel > 0) {
        view.focusTravelSaved = travel;
        if (!view.focusTravelDirty) view.focusTravel = String(travel);
      } else if (!view.focusTravelRead) {
        view.focusTravelRead = true;
        try {
          const result = await view.api.request("microscope/focus-travel-limit");
          if (Number.isSafeInteger(result?.focus_travel_limit_pulses)) {
            view.focusTravelSaved = result.focus_travel_limit_pulses;
            if (!view.focusTravelDirty) view.focusTravel = String(view.focusTravelSaved);
          }
        } catch { view.focusTravelRead = false; }
      }
      if (currentSettingsRead()) {
        const settings = view.status?.microscope?.autofocus_settings;
        const matchesSaved = AF_LENSES.every(({ field }) => settings?.[field] === view.afSettings?.[field]);
        if (view.afSettingsPending && !matchesSaved) {
          // A Console cache can lag a successful save. Read the settings endpoint until it catches up.
          try {
            const fresh = await view.api.request("microscope/autofocus-settings");
            acceptSettings(fresh);
          } catch { /* Keep the last confirmed settings while the direct read is unavailable. */ }
        } else if (Number.isSafeInteger(settings?.five_x_half_range_pulses)) {
          acceptSettings(settings); view.afSettingsPending = false;
        } else if (!view.afSettingsRead) {
          view.afSettingsRead = true;
          try {
            const fresh = await view.api.request("microscope/autofocus-settings");
            acceptSettings(fresh);
          } catch { view.afSettingsRead = false; }
        }
      }
      syncAutofocusDrafts();
      await trackCameraCommand();
    } finally { view.polling = false; }
    // Read each description once; retry a missing one at most every DESCRIBE_RETRY_MS.
    const at = Date.now();
    for (const device of ["furnace", "microscope"]) {
      if (view.describe[device] || at - (view.describeAt[device] || -Infinity) < DESCRIBE_RETRY_MS) continue;
      view.describeAt[device] = at;
      view.api.describe(device).then(value => { view.describe[device] = value; build(); }).catch(() => {});
    }
    const names = gasNames().join("|");
    if (view.gasKey !== names) { view.gasKey = names; build(); }
    // An unedited editor follows the furnace sequence, also when another client replaces it.
    const furnaceSeq = view.status?.furnace?.sequence;
    if (!view.rows || (!view.dirty && furnaceSeq && sequenceKey(furnaceSeq) !== view.loaded)) {
      view.rows = editorRows(furnaceSeq);
      if (furnaceSeq) {
        view.loaded = sequenceKey(furnaceSeq);
        const seq = furnaceSeq;
        if (seq.end_gas_until_c !== null && seq.end_gas_until_c !== undefined) view.endUntil = String(seq.end_gas_until_c);
        for (const channel of [0, 1, 2]) view.endGas[channel] = String(seq.end_gas?.[channel] ?? seq.end_gas?.[String(channel)] ?? 0);
      }
      buildSequence();
    }
    update();
  }

  function syncAutofocusDrafts() {
    for (const { field } of AF_LENSES) {
      const value = view.afSettings?.[field];
      if (!view.afDirty.has(field) && Number.isSafeInteger(value)) view.afDrafts[field] = String(value);
    }
  }

  function mount(node, api, global) {
    view.root = node;
    view.api = api;
    view.global = global || {};
    view.turretCalibration = view.global.LabTurret?.create(api, view.global) || null;
    view.rows = editorRows(null);
    api.onLanguage(() => build());
    api.onState(() => update());
    build();
    show();
  }

  // Building ---------------------------------------------------------------

  function input(props, value, onChange) {
    const node = view.api.el("input", { ...props, oninput: event => onChange(event.target.value) });
    node.value = value;
    return node;
  }

  function button(text, onclick, props = {}) {
    return view.api.el("button", { type: "button", class: "lc-button", text, onclick, ...props });
  }

  function messageNode(key, className) {
    const message = view.messages[key] ||= {};
    message.text = view.api.el("span", { "data-role": key });
    message.dismiss = button(view.api.t("message.clear"), () => {
      message.dismissed = message.signature;
      update();
    }, { class: "lc-button lc-message-dismiss", "data-role": key + "-dismiss" });
    message.element = view.api.el("div", { class: className + " pr-message", role: "status", hidden: true }, message.text, message.dismiss);
    return message.element;
  }

  function updateMessage(key, signature, text, collapsed = "") {
    const message = view.messages[key];
    // Missing status is not recovery. A confirmed clear state starts a new occurrence.
    if (signature !== undefined) {
      if (signature !== message.signature) delete message.dismissed;
      message.signature = signature;
    }
    const dismissed = signature != null && message.dismissed === signature;
    const visible = signature != null && (!dismissed || Boolean(collapsed));
    message.element.hidden = message.text.hidden = !visible;
    message.dismiss.hidden = !visible || dismissed;
    setText(message.text, visible ? dismissed ? collapsed : text : "");
  }

  // The button that opens each confirmation. Cancel, Esc and Confirm give the focus back to it.
  const OPENERS = { apply: "apply", start: "start-sequence", ack: "acknowledge" };

  function confirmBox(id, text, onConfirm, extra) {
    const { el, t } = view.api;
    if (view.confirm !== id) return el("div", { hidden: true });
    return el("div", { class: "lc-confirm", role: "alertdialog", "aria-label": text, tabindex: "-1", "data-role": "dialog-" + id,
      onkeydown: event => { if (event.key === "Escape") { event.preventDefault?.(); closeConfirm(); } } },
      el("p", { text }),
      el("div", { class: "pr-row" },
        extra || button(t("confirm.ok"), () => { closeConfirm(); onConfirm(); }, { class: "lc-danger pr-danger", "data-role": "confirm-" + id }),
        button(t("confirm.cancel"), closeConfirm, { "data-role": "cancel-" + id })));
  }

  function ask(id) {
    view.confirm = id;
    build();
    findRole(view.root, "dialog-" + id)?.focus?.();
  }

  function closeConfirm() {
    const opener = OPENERS[view.confirm];
    view.confirm = null;
    build();
    if (opener) findRole(view.root, opener)?.focus?.();
  }

  function microscopeTile() {
    if (view.scopeTile) return view.scopeTile;
    const { el, t } = view.api;
    let tile = null;
    const overlay = overlayNode();
    try { tile = view.global.LabCameras?.tile?.("microscope", { api: view.api, large: true, buttons: [overlay.button] }) || null; } catch { tile = null; }
    if (tile?.labCameras?.stage) {
      tile.labCameras.stage.append(overlay.root);
      view.overlay = overlay;
    }
    if (!tile) {
      const label = t("scope.view");
      tile = el("div", { class: "pr-view pr-offline", role: "img", "aria-label": label + " · " + t("tile.offline") },
        el("span", { class: "pr-badge", text: "● " + t("tile.offline") }),
        el("span", { class: "pr-view-name", text: label }));
    }
    view.scopeTile = tile;
    return tile;
  }

  function buildCameraSettings() {
    const { el, t } = view.api, n = view.nodes;
    const edit = (key, value) => { view.cameraDraft[key] = value; view.cameraDirty.add(key); view.cameraDraftEpoch++; update(); };
    n.cameraAuto = el("input", { type: "checkbox", "data-role": "camera-auto", onchange: event => edit("auto_exposure", event.target.checked) });
    n.cameraExposure = input({ type: "number", class: "pr-input", step: "0.001", "data-role": "camera-exposure" }, view.cameraDraft.exposure_ms, value => edit("exposure_ms", value));
    n.cameraGain = input({ type: "number", class: "pr-input", step: "1", "data-role": "camera-gain" }, view.cameraDraft.gain, value => edit("gain", value));
    n.cameraExposureRange = el("span", { class: "lc-muted", "data-role": "camera-exposure-range" });
    n.cameraGainRange = el("span", { class: "lc-muted", "data-role": "camera-gain-range" });
    n.cameraReadback = el("p", { class: "lc-muted pr-mono", "data-role": "camera-readback" });
    n.cameraHint = el("p", { class: "lc-muted", "data-role": "camera-hint" });
    n.cameraDirty = el("span", { class: "pr-summary-state", "data-role": "camera-dirty" });
    n.cameraResult = el("p", { class: "lc-muted", role: "status", "data-role": "camera-result" });
    n.cameraApply = button(t("camera.apply"), () => sendCameraSettings(), { class: "lc-button pr-primary", "data-role": "camera-apply" });
    n.cameraWhite = button(t("camera.white"), () => sendCameraSettings(true), { "data-role": "camera-white" });
    n.cameraRefresh = button(t("camera.refresh"), () => refreshCameraSettings(), { "data-role": "camera-refresh" });
    const node = disclosure("camera-settings", t("camera.title"), n.cameraDirty,
      el("p", { class: "lc-muted", text: t("camera.help") }),
      el("label", { class: "pr-camera-auto" }, n.cameraAuto, el("span", { text: t("camera.auto") })),
      el("div", { class: "pr-camera-fields" },
        el("label", { class: "pr-field" }, el("span", { text: t("camera.exposure") }), n.cameraExposure, n.cameraExposureRange),
        el("label", { class: "pr-field" }, el("span", { text: t("camera.gain") }), n.cameraGain, n.cameraGainRange)),
      n.cameraHint,
      el("div", { class: "pr-row" }, n.cameraApply, n.cameraWhite, n.cameraRefresh),
      n.cameraReadback, n.cameraResult, messageNode("camera-error", "pr-note"));
    node.addEventListener("toggle", () => {
      view.open["camera-settings"] = node.open === true;
      if (node.open) refreshCameraSettings();
    });
    return node;
  }

  /** A closed group for rarely used controls. It keeps its open state across rebuilds. */
  function disclosure(id, title, state, ...body) {
    const { el } = view.api;
    const node = el("details", { class: "pr-details", "data-role": "group-" + id },
      el("summary", { class: "pr-summary" }, el("span", { class: "pr-summary-title", text: title }), state),
      el("div", { class: "pr-details-body" }, ...body));
    node.open = view.open[id] === true;
    node.addEventListener("toggle", () => { view.open[id] = node.open === true; });
    return node;
  }

  /** Suspend the microscope stream while the encoder calibration is visible. */
  function showScopeTab(tab) {
    view.scopeTab = tab === "calibration" ? "calibration" : "operate";
    const calibration = view.scopeTab === "calibration", n = view.nodes;
    if (n.operatePanel) n.operatePanel.hidden = calibration;
    if (n.calibrationPanel) n.calibrationPanel.hidden = !calibration;
    n.tabButtons?.forEach((button, index) => {
      const selected = (index === 1) === calibration;
      button.setAttribute("aria-selected", String(selected));
      button.setAttribute("tabindex", "0");
    });
    view.turretCalibration?.setCalibrationVisible?.(calibration);
    if (calibration) view.scopeTile?.labCameras?.stop?.();
  }

  function capped(label, cap) {
    return cap === null || cap === undefined ? label : view.api.t("set.cap", { label, cap: fmt(cap, 0) });
  }

  function controlButtons(device) {
    const { t, deviceName } = view.api;
    const name = deviceName(device);
    return [
      button(t("control.take"), () => act("take-" + device, async () => { await view.api.take(device); delete view.describeAt[device]; }), { "data-role": "take-" + device, "aria-label": t("control.takeLabel", { device: name }) }),
      button(t("control.release"), () => act("release-" + device, () => view.api.release(device)), { "data-role": "release-" + device, "aria-label": t("control.releaseLabel", { device: name }) }),
    ];
  }

  function buildLensOffset() {
    const { el, t } = view.api, n = view.nodes, panel = view.lensOffset;
    const field = (name, pick) => el("select", { class: "pr-input", "data-role": "offset-" + name,
      onchange: event => { pick(event.target.value); panel.error = ""; update(); } });
    n.offsetProfile = field("profile", value => { panel.profile = value; panel.change = ""; });
    n.offsetChange = field("change", value => { panel.change = value; });
    n.offsetControl = button("", () => act("offset-control", async () => {
      if (view.api.owns("stage")) await view.api.release("stage");
      else await view.api.take("stage");
    }), { "data-role": "offset-control" });
    n.offsetApply = button(t("offset.apply"), applyLensOffset, { class: "lc-button pr-primary", "data-role": "offset-apply" });
    n.offsetDelta = el("span", { class: "pr-mono", "data-role": "offset-delta" });
    n.offsetState = el("span", { "data-role": "offset-state", role: "status" });
    return el("section", { class: "pr-lens-offset", "aria-labelledby": "pr-offset-title" },
      el("div", { class: "pr-row pr-end" },
        el("label", { class: "pr-field pr-offset-profile" }, t("offset.profile"), n.offsetProfile),
        el("label", { class: "pr-field" }, t("offset.change"), n.offsetChange),
        n.offsetApply),
      el("div", { class: "pr-row" }, n.offsetControl,
        button(t("offset.stop"), () => stopDevice("stage"), { class: "lc-danger pr-danger", "data-role": "offset-stop" }),
        n.offsetDelta),
      n.offsetState, messageNode("offset-error", "pr-note"));
  }

  const changeKey = change => change.source_objective + "→" + change.destination_objective;

  function setLensOffsetState(state) {
    const panel = view.lensOffset;
    if (!Array.isArray(state?.profiles)) throw new Error(view.api.t("offset.unavailable"));
    const profiles = state.profiles.filter(item => item.complete);
    const previous = panel.state?.profiles.find(item => item.id === panel.profile);
    const chosen = profiles.find(item => item.id === panel.profile) || profiles.find(item => item.id === state.selected_id) || profiles[0];
    if (previous?.id !== chosen?.id || previous?.revision !== chosen?.revision) panel.change = "";
    panel.profile = chosen?.id || "";
    panel.state = state;
    panel.readAt = Date.now();
    panel.readError = "";
  }

  async function readLensOffset() {
    const panel = view.lensOffset, epoch = panel.epoch;
    if (panel.reading || view.busy.has("lens-offset")) return;
    if (!panel.state?.busy && panel.state?.operation?.status !== "running" && Date.now() - panel.readAt < 5000) return;
    panel.reading = true;
    try {
      const state = await view.api.request(LENS_OFFSET_PATH);
      if (panel.epoch === epoch) setLensOffsetState(state);
    } catch (error) {
      if (panel.epoch === epoch) panel.readError = error.message || view.api.t("offset.unavailable");
    } finally { panel.reading = false; update(); }
  }

  function updateLensOffset(idle, scopeMoving, moving) {
    const { el, t } = view.api, panel = view.lensOffset, n = view.nodes;
    const state = panel.state, operation = state?.operation;
    const profiles = state?.profiles.filter(item => item.complete) || [];
    const selected = profiles.find(item => item.id === panel.profile);
    const changes = selected?.changes || [], change = changes.find(item => changeKey(item) === panel.change);
    const signature = JSON.stringify([profiles.map(p => [p.id, p.revision, p.name]), panel.profile]);
    if (n.offsetSignature !== signature) {
      n.offsetSignature = signature;
      const option = (value, text) => el("option", { value, text });
      n.offsetProfile.replaceChildren(...(profiles.length ? profiles.map(p => option(p.id, p.name)) : [option("", t("offset.empty"))]));
      n.offsetChange.replaceChildren(option("", t("offset.choose")), ...changes.map(item =>
        option(changeKey(item), changeKey(item).replaceAll("x", "×").replace("→", " → "))));
    }
    n.offsetProfile.value = panel.profile;
    n.offsetChange.value = panel.change;
    const stage = holder(view.api, "stage"), owned = stage === "mine" && (state?.demo || view.api.owns("microscope"));
    setText(n.offsetControl, t(stage === "mine" ? "offset.release" : stage === "other" ? "offset.other" : "offset.take"));
    n.offsetControl.disabled = stage === "other" || view.busy.has("offset-control");
    n.offsetProfile.disabled = n.offsetChange.disabled = moving || !selected;
    const waiting = state?.busy || scopeMoving || (!state?.demo && !idle);
    n.offsetApply.disabled = !owned || !change || moving || waiting || !!panel.readError || view.busy.has("offset-control");
    const delta = change?.offset_rotations;
    const rotation = v => (v > 0 ? "+" : "") + fmt(v, 5);
    setText(n.offsetDelta, delta ? "ΔX " + rotation(delta.x) + " · ΔY " + rotation(delta.y) + " rot" : "");
    const actual = operation?.measured_position_rotations;
    const done = operation?.status === "completed" && actual && !change && !moving && !panel.error &&
      operation.profile_id === selected?.id && operation.profile_revision === selected?.revision;
    setText(n.offsetState, moving ? t("offset.moving")
      : done ? t("offset.done", { x: fmt(actual.x, 5), y: fmt(actual.y, 5) })
      : !state ? "" : !selected ? t("offset.setup") : !owned ? t(state.demo ? "offset.demoControl" : "offset.control")
      : waiting ? t("offset.wait") : t("offset.hint"));
    n.offsetState.className = done ? "pr-offset-done" : "";
    const failure = ["failed", "cancelled"].includes(operation?.status) && !change && !moving;
    const error = panel.readError || panel.error || (failure && (operation.message || t("offset.failed")));
    updateMessage("offset-error", error || null, error || "");
  }

  function applyLensOffset() {
    const panel = view.lensOffset;
    const profile = panel.state?.profiles.find(item => item.id === panel.profile);
    const pair = profile?.changes.find(item => changeKey(item) === panel.change);
    if (!pair || view.nodes.offsetApply.disabled) return;
    return act("lens-offset", async () => {
      // The offset is relative to the current position. Never resend it on a timeout.
      panel.epoch++;
      panel.change = "";
      panel.error = "";
      delete view.messages["offset-error"].dismissed;
      try {
        setLensOffsetState(await view.api.request(LENS_OFFSET_PATH, {
          profile_id: profile.id, profile_revision: profile.revision,
          source_objective: pair.source_objective, destination_objective: pair.destination_objective,
        }, { timeout: 45000 }));
      } catch (error) {
        panel.error = error.message || view.api.t("offset.failed");
        panel.readAt = 0;
      }
    });
  }

  function build() {
    if (!view.api) return;
    const { el, t } = view.api;
    const n = view.nodes = {};
    const furnaceCaps = caps(view.describe.furnace);

    // Furnace.
    n.furnaceSub = el("span", { class: "pr-holder" });
    n.furnaceNote = messageNode("furnace-note", "pr-note");
    n.linkLost = el("p", { class: "pr-alert", role: "status", "data-role": "controller-link-lost", hidden: true });
    n.tiles = {};
    const tiles = ["pv", "sv", "crucible"].map(key => {
      n.tiles[key] = el("span", { class: "pr-tile-value" });
      return el("div", { class: "pr-tile" }, el("span", { class: "pr-tile-label", text: t("tile." + key) }), n.tiles[key]);
    });
    n.tiles.mode = el("span", { class: "pr-tile-value" });
    n.tiles.ramp = el("span", { class: "pr-tile-value" });
    n.chart = chartNode();
    n.connect = button(t("furnace.connect"), () => send("furnace", "connect", {}), { "data-role": "connect" });
    n.connectFlow = button(t("furnace.connectFlow"), () => send("furnace", "connect_flow", {}), { "data-role": "connect-flow" });
    n.apply = button(t("set.apply"), () => { view.applyValues = { target: view.target, ramp: view.ramp }; ask("apply"); }, { class: "lc-button pr-primary", "data-role": "apply" });
    const target = input({ type: "number", min: "0", step: "1", max: furnaceCaps.max ?? undefined, class: "pr-input", "data-role": "target" }, view.target, value => { view.target = value; });
    const ramp = input({ type: "number", min: "0.1", step: "0.1", max: furnaceCaps.ramp ?? undefined, class: "pr-input", "data-role": "ramp" }, view.ramp, value => { view.ramp = value; });
    const setpoint = el("div", { class: "pr-row pr-end" },
      // The caps show at the fields that they limit.
      el("label", { class: "pr-field" }, capped(t("set.target"), furnaceCaps.max), target),
      el("label", { class: "pr-field" }, capped(t("set.ramp"), furnaceCaps.ramp), ramp),
      n.apply);
    // Confirm sends the values that the confirmation shows, not values typed after it opened.
    const shown = view.applyValues || { target: view.target, ramp: view.ramp };
    const applyConfirm = confirmBox("apply", t("set.confirm", shown), () => applySetpoint(shown));

    n.seqState = el("span", { class: "pr-summary-state", "data-role": "seq-state" });
    n.seqProgress = el("p", { class: "pr-progress" });
    n.seqWarning = el("p", { class: "pr-alert", "data-role": "seq-warning", hidden: true });
    n.gasSilent = el("p", { class: "pr-alert", role: "status", "data-role": "gas-box-silent", text: t("gas.silent"), hidden: true });
    n.add = button(t("seq.add"), () => { view.rows.push(editorRows(null)[0]); view.dirty = true; buildSequence(); update(); }, { "data-role": "add-step" });
    n.save = button(t("seq.save"), () => sendSequence("set_sequence"), { "data-role": "save-sequence" });
    n.start = button(t("seq.start"), () => ask("start"), { class: "lc-button pr-strong", "data-role": "start-sequence" });
    n.sequenceBody = el("tbody");
    n.sequenceTable = el("div", { class: "pr-table-wrap" }, el("table", { class: "pr-table" },
      el("thead", {}, el("tr", {}, ...[t("seq.step"), t("seq.target"), t("seq.ramp"), t("seq.hold"), ...gasNames().map(gas => t("seq.gas", { gas })), ""].map(text => el("th", { scope: "col", text })))),
      n.sequenceBody));
    const endGas = el("div", { class: "pr-row pr-end" },
      ...[0, 1, 2].map(channel => el("label", { class: "pr-field" }, t("seq.endGas", { gas: gasNames()[channel] }),
        input({ type: "number", min: "0", max: "100", step: "0.1", class: "pr-input pr-narrow" }, view.endGas[channel], value => { view.endGas[channel] = value; view.dirty = true; }))),
      el("label", { class: "pr-field" }, t("seq.endUntil"),
        input({ type: "number", min: "0", step: "1", class: "pr-input pr-narrow", "data-role": "end-until" }, view.endUntil, value => { view.endUntil = value; view.dirty = true; })));
    const startConfirm = confirmBox("start", t("seq.confirm", { count: view.rows?.length || 0 }), () => sendSequence("start_sequence"));

    // 1 grid row per channel: name, setpoint, measured flow, valve, then the flow controls.
    // Each value cell carries its column label for the narrow layout.
    const columns = ["gas.colSet", "gas.colFlow", "gas.colValve"].map(key => t(key));
    n.gasRows = [0, 1, 2].map(channel => {
      const cell = (label, role) => el("span", { class: "pr-gas-value", "data-label": label, "data-role": role + "-" + channel });
      const row = { name: el("span", { class: "pr-gas-name" }), set: cell(columns[0], "gas-set"), flow: cell(columns[1], "gas-flow"), valve: cell(columns[2], "gas-valve") };
      row.send = button(t("gas.send"), () => sendFlow(channel), { "data-role": "send-flow-" + channel, title: t("act.set_gas_flow") });
      row.input = input({ type: "number", min: "0", step: "0.1", class: "pr-input pr-gas-input", "aria-label": t("gas.flow", { gas: gasNames()[channel] }) }, view.flows[channel], value => { view.flows[channel] = value; });
      row.close = button(t("gas.close"), () => closeGas(channel), { class: "lc-danger pr-danger", "data-role": "close-gas-" + channel, "aria-label": t("gas.closeLabel", { gas: gasNames()[channel] }) });
      row.node = el("div", { class: "pr-gas" }, row.name, row.set, row.flow, row.valve, row.input, row.send, row.close);
      return row;
    });
    n.gasHead = el("div", { class: "pr-gas pr-gas-head", "aria-hidden": "true" },
      el("span"), ...columns.map(text => el("span", { class: "pr-gas-col", text })), el("span"), el("span"), el("span"));
    // MFC identity shows only after read_mfc_identity, folded away from the flow controls.
    n.identityBody = el("div", { class: "pr-identity" });
    n.identity = disclosure("mfc-identity", t("gas.identity"), el("span"), n.identityBody);

    const furnace = el("section", { class: "lc-card pr-card pr-furnace", "aria-labelledby": "pr-furnace-title" },
      el("div", { class: "lc-card-head" },
        el("div", { class: "pr-head" }, el("h2", { id: "pr-furnace-title", text: t("furnace.title") }), n.furnaceSub),
        el("div", { class: "pr-row" }, ...controlButtons("furnace"))),
      el("button", { type: "button", class: "lc-stop pr-stop-wide", "data-role": "stop-furnace", text: t("furnace.stop"), onclick: stopFurnace }),
      n.linkLost,
      n.furnaceNote,
      n.seqWarning,
      n.ack = button(t("fault.ack"), () => ask("ack"), { class: "lc-danger pr-danger", "data-role": "acknowledge", hidden: true }),
      confirmBox("ack", t("fault.confirm"), () => send("furnace", "acknowledge", {})),
      n.connectRow = el("div", { class: "pr-row" }, n.connect),
      el("div", { class: "pr-tiles" }, ...tiles),
      el("p", { class: "pr-state" },
        n.tiles.mode,
        n.rampItem = el("span", { class: "pr-state-item" }, el("span", { class: "pr-state-label", text: t("tile.ramp") }), n.tiles.ramp)),
      n.chart.figure,
      setpoint, applyConfirm,
      el("div", { class: "pr-block pr-gas-block" },
        el("div", { class: "lc-card-head" }, el("h3", { text: t("gas.title") }),
          el("div", { class: "pr-row" }, n.connectFlow,
            button(t("gas.stopAll"), stopGas, { class: "lc-danger pr-danger", "data-role": "stop-gas" }))),
        n.gasSilent,
        el("div", { class: "pr-gas-wrap" }, el("div", { class: "pr-gas-list" }, n.gasHead, ...n.gasRows.map(row => row.node))),
        n.identity),
      disclosure("sequence", t("seq.title"), n.seqState,
        el("div", { class: "pr-row" }, n.add, n.save, n.start),
        n.sequenceTable, endGas, n.seqProgress, startConfirm));

    // Microscope.
    n.scopeSub = el("span", { class: "pr-holder" });
    n.scopeNote = messageNode("scope-note", "pr-note");
    n.objectives = objectiveIds(view.describe.microscope).map(id => {
      const name = objectiveName(view.describe.microscope, id);
      const node = el("button", { type: "button", class: "lc-button pr-objective", role: "radio", "aria-checked": "false", "aria-label": name ? t("obj.named", { id, name }) : t("obj.name", { id }), "data-role": "objective-" + id, text: name ?? String(id), onclick: () => send("microscope", "select_objective", { id }) });
      node.dataset.id = String(id);
      return node;
    });
    n.nudges = nudgeSteps(view.describe.microscope).map(steps => {
      const node = button(signed(steps), () => send("microscope", "objective_nudge", { steps }, "nudge"),
        { class: "lc-button pr-mono-button", "data-role": "nudge-" + (steps > 0 ? "up-" : "down-") + Math.abs(steps), "aria-label": t("obj.nudge", { steps: signed(steps) }) });
      node.dataset.steps = String(steps);
      return node;
    });
    n.offset = el("span", { class: "pr-mono", "data-role": "nudge-offset" });
    n.nudgeRow = el("div", { class: "pr-row", "data-role": "nudge-row", hidden: true }, ...n.nudges, n.offset);
    n.focusTravel = input({ type: "number", min: "1", max: "2147483647", step: "1", class: "pr-input pr-travel-input", "data-role": "focus-travel" }, view.focusTravel, value => { view.focusTravel = value; view.focusTravelDirty = true; update(); });
    n.focusTravelPreset = el("select", { class: "pr-input", "aria-label": t("focus.travelPresets"), "data-role": "focus-travel-preset", onchange: event => {
      if (!event.target.value) return;
      view.focusTravel = event.target.value; view.focusTravelDirty = true; update();
    } }, el("option", { value: "", text: t("focus.travelCustom") }), ...[200, 500, 1000, 2000, 20000].map(value => el("option", { value: String(value), text: String(value) })));
    n.focusTravelApply = button(t("focus.travelApply"), applyFocusTravel, { "data-role": "focus-travel-apply" });
    n.focusTravelCurrent = el("span", { class: "pr-profile-note", "data-role": "focus-travel-current" });
    n.afLens = el("select", { class: "pr-input", "data-role": "af-range-lens", onchange: event => {
      const index = Number(event.target.value);
      if (Number.isInteger(index) && AF_LENSES[index]) { view.afLens = index; update(); }
    } }, ...AF_LENSES.map((lens, index) => el("option", { value: String(index), text: lens.label })));
    n.afRange = input({ type: "number", min: "4", max: "1000000", step: "1", class: "pr-input pr-travel-input", "data-role": "af-range" }, view.afDrafts[AF_LENSES[view.afLens].field] || "", value => {
      const field = AF_LENSES[view.afLens].field; view.afDrafts[field] = value; view.afDirty.add(field); update();
    });
    n.afPreset = el("select", { class: "pr-input", "aria-label": t("focus.travelPresets"), "data-role": "af-range-preset", onchange: event => {
      if (!event.target.value) return;
      const field = AF_LENSES[view.afLens].field; view.afDrafts[field] = event.target.value; view.afDirty.add(field); update();
    } }, el("option", { value: "", text: t("focus.travelCustom") }), ...AF_PRESETS.map(value => el("option", { value: String(value), text: "±" + value })));
    n.afApply = button(t("focus.travelApply"), applyAutofocusRange, { "data-role": "af-range-apply" });
    n.afRangeCurrent = el("span", { class: "pr-profile-note", "data-role": "af-range-current" });
    n.afRangeHelp = el("p", { class: "pr-profile-note", "data-role": "af-range-help" });
    n.afSavedRanges = el("div", { class: "pr-af-saved", "data-role": "af-saved-ranges" });
    n.afDraftNote = el("span", { class: "pr-profile-note", "data-role": "af-draft-note" });
    const jog = input({ type: "number", min: "1", step: "1", class: "pr-step-input", "data-role": "jog", "aria-label": t("focus.jog") }, view.jog, value => { view.jog = value; });
    n.motion = [
      button("−", () => jogFocus(-1), { class: "pr-step-button", "data-role": "jog-down", "aria-label": t("focus.down") }),
      button("+", () => jogFocus(1), { class: "pr-step-button", "data-role": "jog-up", "aria-label": t("focus.up") }),
      button(t("focus.local"), () => send("microscope", "autofocus", { mode: "local" }), { "data-role": "af-local" }),
    ];
    n.snapshot = button(t("rec.snapshot"), saveSnapshot, { "data-role": "snapshot" });
    n.snapPath = input({ type: "text", maxlength: "4096", class: "pr-input pr-wide", autocomplete: "off", "data-role": "snapshot-path" }, view.snapPath, value => { view.snapPath = value; });
    n.record = button(t("rec.start"), toggleRecording, { "data-role": "record" });
    n.arm = button(t("rec.arm"), toggleArm, { "data-role": "arm" });
    n.stabState = el("span", { class: "pr-stab-state", "aria-hidden": "true", "data-role": "stabilization-state" });
    n.stab = button("", () => send("microscope", "set_stabilization", { enabled: view.status?.microscope?.stabilization !== true }, "stab"), { class: "lc-button pr-stabilization", "data-role": "stabilization" });
    n.stab.append(el("span", { class: "pr-stab-track", "aria-hidden": "true" }),
      el("span", { text: t("rec.stabilization") }), n.stabState);
    n.recSummary = el("span", { class: "pr-summary-state" });
    n.recState = el("p", { class: "lc-muted", "data-role": "rec-state" });
    n.recError = messageNode("rec-error", "pr-warn");
    n.recName = input({ type: "text", maxlength: "80", class: "pr-input pr-wide", autocomplete: "off", "data-role": "rec-name" }, view.rec.name, value => { view.rec.name = value; });
    n.recMode = el("select", { class: "pr-input", "data-role": "rec-mode", onchange: event => {
      view.rec.mode = event.target.value === "live" ? "live" : "time_lapse";
      view.rec.fps = view.rec.mode === "live" ? "30" : "1";
      build();
    } }, ...[["time_lapse", "rec.timeLapse"], ["live", "rec.live"]].map(([value, key]) => el("option", { value, text: t(key), selected: view.rec.mode === value ? "selected" : null })));
    n.recMode.value = view.rec.mode;
    n.recInterval = input({ type: "number", min: "0.1", max: "3600", step: "0.1", class: "pr-input pr-narrow", "data-role": "rec-interval" }, view.rec.interval, value => { view.rec.interval = value; });
    n.recFps = input({ type: "number", min: "0.1", max: "120", step: "0.1", class: "pr-input pr-narrow", "data-role": "rec-fps" }, view.rec.fps, value => { view.rec.fps = value; });

    const preview = el("div", { class: "pr-pane", "data-view": "microscope" }, microscopeTile());

    n.profileNote = el("p", { class: "pr-profile-note", "data-role": "profile-note", role: "status" });
    n.power = el("div", { class: "pr-power", "data-role": "motor-power" });
    n.afSequence = button(t("scope.sequence"), () => send("microscope", "autofocus_sequence", {}), { "data-role": "autofocus-sequence" });
    n.afPhase = el("strong", { "data-role": "af-phase" });
    n.afScore = el("span", { class: "pr-mono", "data-role": "af-score" });
    n.afTravel = el("span", { class: "pr-profile-note", "data-role": "af-travel" });
    n.afScanRange = el("p", { class: "pr-profile-note", "data-role": "af-scan-range" });
    n.afSteps = el("ol", { class: "pr-af-steps", "data-role": "af-steps" });
    n.afError = messageNode("af-error", "pr-warn");
    const afStatus = el("section", { class: "pr-af-status", "data-role": "af-status", "aria-label": t("af.title") },
      el("div", { class: "pr-row" }, el("span", { class: "pr-band-label", text: t("af.title") }), n.afPhase), n.afSteps,
      el("div", { class: "pr-row" }, n.afScore), n.afScanRange,
      el("div", { class: "pr-row" }, n.afTravel), n.afError);
    n.tabButtons = ["operate", "calibration"].map(tab => button(t("scope." + tab), () => showScopeTab(tab), {
      class: "pr-tab", role: "tab", id: "pr-tab-" + tab, "aria-controls": "pr-panel-" + tab,
      "aria-selected": String(view.scopeTab === tab), "data-role": "scope-tab-" + tab,
    }));
    const scope = el("section", { class: "lc-card pr-card pr-scope", "aria-labelledby": "pr-scope-title" },
      el("div", { class: "lc-card-head" },
        el("div", { class: "pr-head" }, el("h2", { id: "pr-scope-title", text: t("scope.title") }), n.scopeSub),
        el("div", { class: "pr-row" }, ...controlButtons("microscope"),
          el("button", { type: "button", class: "lc-danger pr-danger", "data-role": "stop-microscope", text: t("scope.stop"), onclick: stopMicroscope }))),
      n.scopeNote, n.power,
      el("div", { class: "pr-tabs", role: "tablist", "aria-label": t("scope.tabs") }, ...n.tabButtons),
      n.operatePanel = el("div", { class: "pr-operate", id: "pr-panel-operate", role: "tabpanel", "aria-labelledby": "pr-tab-operate", "data-role": "scope-operate" },
      preview, el("div", { class: "pr-row pr-camera-controls" }, n.stab), buildCameraSettings(), n.profileNote, afStatus,
      el("div", { class: "pr-band" },
        el("span", { class: "pr-band-label", id: "pr-obj-title", text: t("obj.title") }),
        el("div", { class: "tr-objective-controls" },
          el("div", { class: "pr-objectives", role: "radiogroup", "aria-labelledby": "pr-obj-title" }, ...n.objectives),
          view.turretCalibration?.profileSelector,
          view.turretCalibration?.operationReference),
        el("span", { class: "pr-band-label", id: "pr-offset-title", text: t("offset.title") }),
        buildLensOffset(),
        el("span", { class: "pr-band-label", text: t("focus.title") }),
        el("div", { class: "pr-focus" },
          el("div", { class: "pr-row" },
            el("div", { class: "pr-stepper" }, n.motion[0], jog, n.motion[1]),
            n.motion[2],
            el("span", { class: "pr-push" })),
          el("div", { class: "pr-row pr-focus-actions" }, n.afSequence),
          el("p", { class: "pr-profile-note pr-af-hint", text: t("scope.sequenceHint") }),
          el("div", { class: "pr-focus-budget" },
            el("div", { class: "pr-row pr-end" }, el("label", { class: "pr-field" }, t("af.rangeLens"), n.afLens),
              el("label", { class: "pr-field" }, t("af.range"), n.afRange),
              el("label", { class: "pr-field" }, t("focus.travelPresets"), n.afPreset), n.afApply,
              el("span", { class: "pr-profile-note", text: t("focus.travelUnit") })), n.afRangeHelp, n.afDraftNote,
            n.afRangeCurrent, n.afSavedRanges),
          el("div", { class: "pr-focus-budget" },
            el("div", { class: "pr-row pr-end" }, el("label", { class: "pr-field" }, t("focus.travel"), n.focusTravel),
              el("label", { class: "pr-field" }, t("focus.travelPresets"), n.focusTravelPreset), n.focusTravelApply,
              el("span", { class: "pr-profile-note", text: t("focus.travelUnit") })),
            n.focusTravelCurrent, el("p", { class: "pr-profile-note", text: t("focus.travelHelp") })))),
      el("div", { class: "pr-more" },
        n.turret = disclosure("turret", t("turret.title"), null, n.nudgeRow),
        disclosure("recording", t("rec.title"), n.recSummary,
          el("div", { class: "pr-row pr-end" }, el("label", { class: "pr-field" }, t("rec.path"), n.snapPath), n.snapshot),
          el("div", { class: "pr-row pr-end" },
            el("label", { class: "pr-field" }, t("rec.name"), n.recName),
            el("label", { class: "pr-field" }, t("rec.mode"), n.recMode),
            el("label", { class: "pr-field" }, t("rec.interval"), n.recInterval),
            el("label", { class: "pr-field" }, t("rec.fps"), n.recFps)),
          el("div", { class: "pr-row" }, n.record, n.arm),
          n.recState, n.recError))),
      n.calibrationPanel = el("div", { id: "pr-panel-calibration", role: "tabpanel", "aria-labelledby": "pr-tab-calibration", "data-role": "scope-calibration" }, view.turretCalibration?.element));

    view.root.replaceChildren(el("div", { class: "pr-workspace" }, n.stale = el("p", { class: "pr-warn", hidden: true }),
      el("div", { class: "pr-layout" }, scope, furnace)));
    showScopeTab(view.scopeTab);
    buildSequence();
    update();
  }

  function gasNames() {
    const channels = view.status?.furnace?.flow?.gas_channels || [];
    return [0, 1, 2].map(channel => gasLabel(channels.find(item => item.channel_index === channel), channel));
  }

  /** The name the MFC reports (RGN) wins over the configured label. */
  function gasLabel(item, channel) {
    const { t } = view.api;
    const mfc = typeof item?.mfc_gas_name === "string" ? item.mfc_gas_name.trim() : "";
    if (!mfc) return item?.gas_name || `Gas ${channel + 1}`;
    const key = "gasName." + mfc.toUpperCase();
    return t("gas.named", { n: channel + 1, gas: i18n.en[key] ? t(key) : mfc });
  }

  /** Local clock time (HH:MM:SS) of a Unix time in seconds, or "—". */
  function clockTime(seconds) {
    const stamp = finite(seconds);
    return stamp === null ? "—" : new Date(stamp * 1000).toTimeString().slice(0, 8);
  }

  /** A flow in sccm with its percent of full scale as the tooltip; percent alone without a full scale. */
  function gasSccm(item, percent, sccm) {
    const { t } = view.api;
    const scale = finite(item.full_scale_sccm);
    const value = finite(sccm) ?? (scale === null ? null : percent * scale / 100);
    if (scale === null || value === null) return { text: fmt(percent, 2) + " %", title: "" };
    const key = item.full_scale_source === "RFS" ? "gas.percentOf" : "gas.scaleConfigured";
    return { text: fmt(value, 1), title: t(key, { percent: fmt(percent, 2), scale: fmt(scale, 0) }) };
  }

  /** The measured flow cell (RFR reply): the value, a loud word for a silent MFC or an MFC alarm, and the diagnostics as a tooltip. */
  function gasFlowCell(item) {
    const { t } = view.api;
    if (item.readback === "measured" && finite(item.actual_percent) !== null) {
      const status = String(item.controller_status || "?");
      const word = i18n.en["mfcStatus." + status] ? t("mfcStatus." + status) : status;
      const flow = gasSccm(item, item.actual_percent, item.actual_sccm);
      const title = t("gas.measuredAt", { time: clockTime(item.measured_at), status: word }) + (flow.title ? " · " + flow.title : "");
      const value = flow.text;
      if (status === "N") return { text: value, tone: "", title };
      return { text: value + " " + word, tone: status === "A" ? " pr-bad" : " pr-doubt", title };
    }
    if (item.readback === "unverified") return { text: t("gas.noReply"), tone: " pr-doubt", title: t("gas.noReplyTitle") };
    return { text: t("none"), tone: "", title: t("gas.notRead") };
  }

  /** The identity lines of 1 channel after read_mfc_identity, or null before it. */
  function gasIdentityLines(item, channel) {
    const { t } = view.api;
    const identity = item?.identity && typeof item.identity === "object" ? item.identity : null;
    if (!identity) return null;
    const scale = finite(identity.full_scale_sccm);
    const parts = [t("gas.fullScale", { value: scale === null ? t("gas.fullScaleUnknown") : fmt(scale, Number.isInteger(scale) ? 0 : 2) + " sccm" })];
    if (identity.serial_number) parts.push(t("gas.serial", { value: String(identity.serial_number) }));
    if (finite(identity.gas_factor) !== null) parts.push(t("gas.factor", { value: fmt(identity.gas_factor, 3) }));
    const reads = Object.values(identity.reads || {}).map(read => {
      const reply = read.reply === "answered" ? String(read.raw ?? "") : t("mfcReply." + read.reply);
      return `${read.command} ${reply}`;
    });
    return { name: gasLabel(item, channel), summary: parts.join(" · "), reads: reads.join(" · ") };
  }

  function svgTools() {
    const doc = view.global.document;
    const svg = make => (doc && doc.createElementNS ? doc.createElementNS(SVG_NS, make) : view.api.el(make));
    const attrs = (node, values) => { for (const [key, value] of Object.entries(values)) node.setAttribute(key, String(value)); return node; };
    return { svg, attrs };
  }

  function overlayOn() {
    try { return view.global.localStorage?.getItem(OVERLAY_KEY) === "1"; } catch { return false; }
  }

  /** The temperature overlay and its tile button. The page builds it once with the microscope tile. */
  function overlayNode() {
    const { el, t } = view.api;
    const { svg, attrs } = svgTools();
    const box = OVERLAY;
    const root = attrs(svg("svg"), { viewBox: `0 0 ${box.width} ${box.height}`, class: "pr-overlay pr-off", "aria-hidden": "true", "data-role": "temperature-overlay" });
    root.append(attrs(svg("rect"), { x: 0, y: 0, width: box.width, height: box.height, rx: 10, class: "pr-overlay-back" }));
    for (const y of [box.top, box.bottom]) root.append(attrs(svg("line"), { x1: box.left, x2: box.right, y1: y, y2: y, class: "pr-overlay-grid" }));
    const pvText = attrs(svg("text"), { x: box.left, y: 32, class: "pr-overlay-pv-text" });
    const svText = attrs(svg("text"), { x: box.right, y: 32, "text-anchor": "end", class: "pr-overlay-sv-text" });
    const top = attrs(svg("text"), { x: box.right, y: box.top - 4, "text-anchor": "end", class: "pr-overlay-axis" });
    const start = attrs(svg("text"), { x: box.left, y: box.height - 6, class: "pr-overlay-axis" });
    start.textContent = t("overlay.start");
    const sv = attrs(svg("polyline"), { fill: "none", class: "pr-overlay-sv", points: "" });
    const pv = attrs(svg("polyline"), { fill: "none", class: "pr-overlay-pv", points: "" });
    root.append(pvText, svText, top, start, sv, pv);
    view.overlayOn = overlayOn();
    const button = el("button", { type: "button", class: "lc-button lcam-small pr-overlay-toggle", text: t("overlay.button"), title: t("overlay.title"),
      "aria-pressed": String(view.overlayOn), "data-role": "temperature-overlay-toggle",
      onclick: event => {
        event?.stopPropagation?.();
        view.overlayOn = !view.overlayOn;
        try { view.global.localStorage?.setItem(OVERLAY_KEY, view.overlayOn ? "1" : "0"); } catch { /* Browser storage is optional. */ }
        update();
      } });
    return { root, button, pv, sv, pvText, svText, top, start };
  }

  /** Paint the overlay from the same history as the chart; hidden while it is off. */
  function updateOverlay(furnace, history, now, dim) {
    const overlay = view.overlay;
    if (!overlay) return;
    const t = view.api.t;
    setText(overlay.button, t("overlay.button"));
    overlay.button.setAttribute("title", t("overlay.title"));
    overlay.button.setAttribute("aria-pressed", String(view.overlayOn));
    overlay.root.setAttribute("class", "pr-overlay" + (view.overlayOn ? "" : " pr-off") + dim);
    if (!view.overlayOn) return;
    const model = chartModel(history, now, OVERLAY_S, OVERLAY);
    overlay.pv.setAttribute("points", model.pv);
    overlay.sv.setAttribute("points", model.sv);
    setText(overlay.pvText, "PV " + degrees(furnace?.pv));
    setText(overlay.svText, "SV " + degrees(furnace?.sv));
    setText(overlay.top, model.top + " °C");
    setText(overlay.start, t("overlay.start"));
  }

  function chartNode() {
    const { el, t } = view.api;
    const { svg, attrs } = svgTools();
    const root = attrs(svg("svg"), { viewBox: `0 0 ${CHART.width} ${CHART.height}`, role: "img", class: "pr-chart" });
    const grid = [];
    for (const y of [CHART.top, (CHART.top + CHART.bottom) / 2, CHART.bottom]) {
      root.append(attrs(svg("line"), { x1: CHART.left, x2: CHART.right, y1: y, y2: y, class: "pr-grid" }));
      const label = attrs(svg("text"), { x: 4, y: y + 4, class: "pr-axis" });
      grid.push(label);
      root.append(label);
    }
    const start = attrs(svg("text"), { x: CHART.left, y: 148, class: "pr-axis" });
    start.textContent = t("chart.start");
    const end = attrs(svg("text"), { x: 516, y: 148, class: "pr-axis" });
    end.textContent = t("chart.now");
    const pv = attrs(svg("polyline"), { fill: "none", class: "pr-pv", points: "" });
    const sv = attrs(svg("polyline"), { fill: "none", class: "pr-sv", points: "" });
    root.append(start, end, pv, sv);
    const figure = el("figure", { class: "pr-figure" }, root);
    return { figure, root, grid, pv, sv };
  }

  function buildSequence() {
    const n = view.nodes;
    if (!n.sequenceBody || !view.rows) return;
    const { el, t } = view.api;
    const field = (row, key, props) => el("td", {}, input({ type: "number", class: "pr-input pr-cell", ...props }, row[key], value => { row[key] = value; view.dirty = true; }));
    n.sequenceBody.replaceChildren(...view.rows.map((row, index) => {
      const number = index + 1;
      return el("tr", { "data-role": "step" },
        el("td", { class: "pr-mono", text: String(number) }),
        field(row, "temperature_c", { min: "0", step: "1", "aria-label": `${t("seq.step")} ${number} ${t("seq.target")}` }),
        field(row, "ramp_rate_c_per_min", { min: "0.1", step: "0.1", "aria-label": `${t("seq.step")} ${number} ${t("seq.ramp")}` }),
        field(row, "hold_minutes", { min: "0", step: "0.1", "aria-label": `${t("seq.step")} ${number} ${t("seq.hold")}` }),
        ...[0, 1, 2].map(channel => el("td", {}, input({ type: "number", min: "0", max: "100", step: "0.1", class: "pr-input pr-cell", placeholder: "—", title: t("seq.noChange"), "aria-label": `${t("seq.step")} ${number} ${t("seq.gas", { gas: gasNames()[channel] })}` },
          row.gas[channel] ?? "", value => { row.gas[channel] = value; view.dirty = true; }))),
        el("td", {}, button("×", () => { view.rows.splice(index, 1); view.dirty = true; buildSequence(); update(); }, { "aria-label": t("seq.remove", { n: number }), "data-role": "remove-step" })));
    }));
  }

  // Updating ---------------------------------------------------------------

  function setText(node, text) { if (node && node.textContent !== text) node.textContent = text; }

  function update() {
    const n = view.nodes;
    if (!n.stale || !view.api) return;
    const { t } = view.api;
    const status = view.status;
    const furnace = status?.furnace || null;
    const scope = status?.microscope || null;
    const busy = key => view.busy.has(key);

    const age = status?.age_s;
    n.stale.hidden = Boolean(status) && !(typeof age === "number" && age > 3);
    setText(n.stale, status ? t("status.stale", { age: fmt(age, 0) }) : t("status.unavailable"));

    // Furnace.
    const furnaceCaps = caps(view.describe.furnace);
    const fHolder = holder(view.api, "furnace");
    const fMine = fHolder === "mine";
    // The buttons show this page's control; only another holder needs a line.
    setText(n.furnaceSub, fHolder === "other" ? t("control.other") : "");
    const fault = furnace?.locked ? furnace?.fault?.message || furnace?.error || "locked" : null;
    updateMessage("furnace-note", furnace ? fault ? JSON.stringify([furnace.fault, fault]) : null : undefined,
      fault ? t("fault", { message: fault }) : "", t("phase.fault"));
    n.ack.hidden = !fault;
    n.ack.disabled = !fMine || busy("acknowledge");
    setDisabled("take-furnace", fMine || fHolder === "other" || busy("take-furnace"));
    setDisabled("release-furnace", !fMine || busy("release-furnace"));
    const ready = fMine && furnace?.connected === true && !furnace?.locked;
    // A lost controller link reconnects by itself; Connect is for a service that never connected.
    const link = furnace?.controller_link;
    const lost = link?.state === "lost";
    n.linkLost.hidden = !lost;
    setText(n.linkLost, lost ? t("furnace.linkLost", { time: clockTime(link.lost_at) }) : "");
    // Readings from before a lost link are old, like stale data.
    const old = !status || (typeof age === "number" && age > 3) || lost;
    n.connect.hidden = !furnace || furnace.connected === true || lost;
    n.connect.disabled = !fMine || busy("connect");
    n.connectRow.hidden = n.connect.hidden;
    n.connectFlow.hidden = !furnace || furnace.flow?.connected === true;
    n.connectFlow.disabled = !fMine || busy("connect_flow");
    setText(n.tiles.pv, degrees(furnace?.pv));
    setText(n.tiles.sv, degrees(furnace?.sv));
    setText(n.tiles.mode, furnace ? t(modeKey(furnace)) : t("none"));
    setText(n.tiles.ramp, finite(furnace?.ramp) === null ? t("none") : fmt(furnace.ramp));
    // The controller ramp matters only while the furnace heats.
    n.rampItem.hidden = !["mode.RUN", "mode.RAMP", "mode.HOLD"].includes(modeKey(furnace));
    const crucible = status?.crucible;
    setText(n.tiles.crucible, degrees(crucible?.max_c));
    // Old or missing data dims the readings and the chart. The warning above says how old.
    const dim = old ? " pr-stale" : "";
    for (const key of ["pv", "sv", "crucible"]) n.tiles[key].className = "pr-tile-value" + (key === "pv" || key === "sv" ? " pr-tone-" + key : "") + dim;
    n.tiles.mode.className = "pr-state-mode" + dim;
    n.tiles.ramp.className = "pr-mono" + dim;
    n.chart.figure.className = "pr-figure" + dim;

    const chart = chartModel(status?.history, finite(status?.now) ?? 0);
    n.chart.pv.setAttribute("points", chart.pv);
    n.chart.sv.setAttribute("points", chart.sv);
    n.chart.grid.forEach((label, index) => setText(label, String([chart.top, chart.top / 2, 0][index])));
    n.chart.root.setAttribute("aria-label", t("chart.label", { pv: fmt(furnace?.pv), sv: fmt(furnace?.sv) }));
    updateOverlay(furnace, status?.history, finite(status?.now) ?? 0, dim);

    const seq = furnace?.sequence || {};
    n.apply.disabled = !ready || seq.running === true || busy("apply_setpoint");
    n.save.disabled = !fMine || seq.running === true || busy("set_sequence");
    n.start.disabled = !ready || seq.running === true || seq.phase === "cooling" || busy("start_sequence");
    const phase = seq.phase ? (i18n.en["phase." + seq.phase] ? t("phase." + seq.phase) : String(seq.phase)) : "";
    setText(n.seqState, phase ? (seq.running ? t("seq.stateRunning", { n: (seq.current_index ?? 0) + 1, phase }) : t("seq.state", { phase })) : "");
    setText(n.seqProgress, seq.phase === "holding" && finite(seq.hold_remaining_seconds) !== null
      ? t("seq.holding", { n: (seq.current_index ?? 0) + 1, seconds: Math.ceil(seq.hold_remaining_seconds) })
      : seq.phase === "cooling" ? t("seq.cooling", { until: fmt(seq.end_gas_until_c, 0) }) : "");
    const warning = seqWarning(seq.warning);
    n.seqWarning.hidden = !warning;
    setText(n.seqWarning, warning);
    // Mark the running step only when the editor shows the running sequence.
    const shownSeq = seq.running === true && JSON.stringify(view.rows) === JSON.stringify(editorRows(seq));
    Array.from(n.sequenceBody.children || []).forEach((row, index) => { row.className = shownSeq && index === seq.current_index ? "pr-current" : ""; });

    // A silent relay board still switches valves; only a power cycle at the box clears it.
    n.gasSilent.hidden = furnace?.flow?.gas_box?.state !== "silent";
    const channels = furnace?.flow?.gas_channels || [];
    const valves = furnace?.flow?.gas_valves || [];
    const identities = [];
    n.gasRows.forEach((row, channel) => {
      const item = channels.find(value => value.channel_index === channel) || {};
      setText(row.name, gasLabel(item, channel));
      const set = finite(item.target_percent) === null ? null : gasSccm(item, item.target_percent, item.target_sccm);
      setText(row.set, set ? set.text : t("none"));
      row.set.setAttribute("title", set ? set.title : "");
      const scale = finite(item.full_scale_sccm);
      row.input.setAttribute("max", scale === null ? "" : String(scale));
      row.input.setAttribute("title", scale === null ? "" : t("gas.entry", { min: fmt(scale * 0.02, 1), max: fmt(scale, 0) }));
      const flow = gasFlowCell(item);
      setText(row.flow, flow.text);
      row.flow.className = "pr-gas-value" + flow.tone;
      row.flow.setAttribute("title", flow.title);
      // Open is blue; a state that the relay did not echo is amber, with the reason as a tooltip.
      const valve = valveState(valves.find(value => value.channel_index === channel));
      setText(row.valve, valve.key ? t(valve.key) : t("none"));
      row.valve.className = "pr-gas-value" + (!valve.key ? "" : !valve.confirmed ? " pr-doubt" : valve.key === "valve.open" ? " pr-on" : "");
      row.valve.setAttribute("title", !valve.key ? t("valve.unknown") : valve.confirmed ? "" : t("valve.unverified"));
      row.send.disabled = !fMine || !furnace?.flow?.connected || busy("flow-" + channel);
      row.close.disabled = busy("close-gas-" + channel);
      const identity = gasIdentityLines(item, channel);
      if (identity) identities.push(identity);
    });
    n.identity.hidden = identities.length === 0;
    const identityKey = JSON.stringify(identities);
    if (n.identityBody.dataset.key !== identityKey) {
      n.identityBody.dataset.key = identityKey;
      n.identityBody.replaceChildren(...identities.map(item => view.api.el("div", { class: "pr-identity-row" },
        view.api.el("span", { class: "pr-strong", text: item.name }),
        view.api.el("span", { text: item.summary }),
        ...(item.reads ? [view.api.el("span", { class: "pr-mono", text: item.reads })] : []))));
    }

    // Microscope.
    const mHolder = holder(view.api, "microscope");
    const mMine = mHolder === "mine";
    // Encoder profiles locate the lens; autofocus starts at the operator-prepared height.
    setText(n.scopeSub, mHolder === "other" ? t("control.other") : "");
    const scopeFault = scope?.locked ? scope?.fault?.message || "locked" : null;
    const failed = !scopeFault && scope?.last_command?.result === "failed" ? scope.last_command : null;
    updateMessage("scope-note", scope ? scopeFault || failed ? JSON.stringify([scope.fault, scopeFault, failed]) : null : undefined,
      scopeFault ? t("scope.fault", { message: scopeFault })
        : failed ? t("scope.failed", { action: failed.action || "", message: failed.message || "" }) : "",
      scopeFault ? t("scope.faultActive") : "");
    setDisabled("take-microscope", mMine || mHolder === "other" || busy("take-microscope"));
    setDisabled("release-microscope", !mMine || busy("release-microscope"));
    const offsetMoving = busy("lens-offset") || view.lensOffset.state?.operation?.status === "running";
    const idle = mMine && scope?.connected === true && !scope?.busy && !scope?.locked && !offsetMoving;
    const scopeMoving = scope?.busy || ["select_objective", "nudge", "focus_move", "autofocus", "autofocus_sequence"].some(key => view.busy.has(key));
    view.turretCalibration?.setMicroscopeBusy(scopeMoving || offsetMoving);
    updateLensOffset(idle, scopeMoving, offsetMoving);
    const profileReady = scope?.turret_profile?.ready === true;
    const encoderReady = scope?.turret_encoder?.ready === true;
    const canMove = idle && profileReady && encoderReady;
    n.profileNote.hidden = profileReady && encoderReady;
    setText(n.profileNote, t(profileReady ? "scope.encoderRequired" : "scope.profileRequired"));
    const power = scope?.motor_power || {};
    n.power.replaceChildren(...["objective", "focus"].map(axis => {
      const value = power[axis];
      const status = value?.sleeping === true ? "sleeping" : value?.enabled === true ? "enabled" : value?.enabled === false ? "disabled" : "unknown";
      return view.api.el("span", { class: "pr-power-chip pr-power-" + status, text: t("power." + axis) + " · " + t("power." + status) });
    }));
    const visual = scope?.visual_focus;
    // The service resolves lens identity from the current encoder reference.
    n.afSequence.disabled = !canMove;
    const af = scope?.autofocus_run || {};
    const afLens = Number.isInteger(af.objective_id) ? ["5×", "10×", "20×", "50×"][af.objective_id] : "—";
    const afPhase = typeof af.phase === "string" ? af.phase.replaceAll("_", " ") : t("af.idle");
    setText(n.afPhase, af.phase ? t("af.phase", { lens: afLens, phase: [afPhase, af.stage].filter(Boolean).join(" · ") }) : t("af.idle"));
    setText(n.afScore, finite(af.score) === null ? t("af.noScore") : t("af.score", { score: fmt(af.score, 2) }));
    const completed = new Set((Array.isArray(af.completed) ? af.completed : []).map(item => Number.isInteger(item) ? item : item?.objective_id));
    n.afSteps.replaceChildren(...["5×", "10×", "20×", "50×"].map((lens, id) => {
      const current = af.objective_id === id, failed = current && (Boolean(af.error) || af.phase === "failed"), stopped = current && ["stopped", "cancelled"].includes(af.phase);
      const status = failed ? "failed" : stopped ? "stopped" : completed.has(id) || current && af.verified === true ? "verified" : current && af.phase && !["idle", "complete", "completed"].includes(af.phase) ? "running" : "waiting";
      return view.api.el("li", { class: "pr-af-step pr-af-" + status, "data-role": "af-step-" + id }, view.api.el("strong", { text: lens }), view.api.el("span", { text: t("af." + status) }));
    }));
    updateMessage("af-error", scope ? af.error ? JSON.stringify([af.phase, af.objective_id, af.error, scope.last_command?.id, scope.last_command?.finished_at]) : null : undefined,
      af.error || "");
    const travelUsed = finite(visual?.travel_used_pulses), travelLimit = finite(visual?.travel_limit_pulses);
    n.afTravel.hidden = travelUsed === null || travelLimit === null;
    setText(n.afTravel, t("af.travel", { used: travelUsed ?? "—", limit: travelLimit ?? "—" }));
    const scanRange = Number.isSafeInteger(af.search_half_range_pulses) ? af.search_half_range_pulses : null;
    n.afScanRange.hidden = scanRange === null;
    setText(n.afScanRange, t("af.scanRange", { range: scanRange ?? "—", span: scanRange === null ? "—" : scanRange * 2 }));
    for (const node of n.objectives) {
      const selected = scope?.objective_id === Number(node.dataset.id);
      node.setAttribute("aria-checked", selected ? "true" : "false");
      node.className = "lc-button pr-objective" + (selected ? " pr-selected" : "");
      node.disabled = !canMove;
    }
    // Nudges stay inside ±limit full steps of the objective that select_objective aligned.
    const limit = scope?.objective_offset_limit_steps;
    const offset = scope?.objective_offset_steps;
    const counted = Number.isSafeInteger(offset) && Number.isSafeInteger(scope?.objective_id);
    n.nudgeRow.hidden = !n.nudges.length || !Number.isSafeInteger(limit) || limit <= 0;
    n.turret.hidden = n.nudgeRow.hidden;
    for (const node of n.nudges) node.disabled = !canMove || !counted || Math.abs(offset + Number(node.dataset.steps)) > limit || busy("nudge");
    setText(n.offset, counted ? t("obj.offset", { offset: signed(offset), limit: String(limit) }) : t("obj.offsetUnknown"));
    n.motion[0].disabled = n.motion[1].disabled = !idle;
    n.motion[2].disabled = !canMove;
    n.focusTravel.value = view.focusTravel;
    n.focusTravelPreset.value = ["200", "500", "1000", "2000", "20000"].includes(view.focusTravel) ? view.focusTravel : "";
    n.focusTravel.disabled = n.focusTravelPreset.disabled = n.focusTravelApply.disabled = (!mMine && !view.turretCalibration?.isDemo?.()) || Boolean(scope?.busy) || busy("focus-travel") || view.turretCalibration?.isCalibrating?.() === true;
    setText(n.focusTravelCurrent, view.focusTravelSaved === null ? t("focus.travelUnknown") : t("focus.travelCurrent", { pulses: view.focusTravelSaved }));
    const editedLens = AF_LENSES[view.afLens], draftRange = view.afDrafts[editedLens.field] || "";
    const proposedRange = draftRange.trim() && Number.isSafeInteger(Number(draftRange)) && Number(draftRange) >= 4 && Number(draftRange) <= 1000000 ? Number(draftRange) : null;
    n.afLens.value = String(view.afLens);
    n.afRange.value = draftRange;
    n.afPreset.value = AF_PRESETS.map(String).includes(draftRange) ? draftRange : "";
    n.afLens.disabled = n.afRange.disabled = n.afPreset.disabled = n.afApply.disabled = n.focusTravel.disabled;
    setText(n.afRangeCurrent, t("af.rangeCurrent"));
    setText(n.afRangeHelp, proposedRange === null ? t("af.rangeInvalid") : t("af.rangeHelp", { lens: editedLens.label, range: proposedRange, span: proposedRange * 2 }));
    n.afDraftNote.hidden = !view.afDirty.has(editedLens.field);
    setText(n.afDraftNote, t("af.rangeDirty", { lens: editedLens.label }));
    n.afSavedRanges.replaceChildren(...AF_LENSES.map(lens => {
      const saved = view.afSettings?.[lens.field];
      return view.api.el("span", { class: "pr-af-saved-lens", text: lens.label + " · " + (Number.isSafeInteger(saved) ? "±" + saved : "—") });
    }));
    const recording = scope?.recording || {};
    const armed = scope?.recording_sequence?.armed === true;
    const active = ACTIVE_RECORDING.has(recording.status);
    n.snapshot.disabled = !idle || busy("snapshot");
    setText(n.record, t(active ? "rec.stop" : "rec.start"));
    n.record.disabled = !mMine || !scope?.connected || busy("record") || (!active && (armed || !idle));
    setText(n.arm, t(armed ? "rec.disarm" : "rec.arm"));
    n.arm.disabled = !mMine || !scope?.connected || busy("arm") || (!armed && (active || !idle));
    const stabilizationKnown = typeof scope?.stabilization === "boolean";
    setText(n.stabState, t(!stabilizationKnown ? "rec.stabUnknown" : scope.stabilization ? "rec.stabEnabled" : "rec.stabDisabled"));
    n.stab.setAttribute("role", stabilizationKnown ? "switch" : "button");
    if (stabilizationKnown) n.stab.setAttribute("aria-checked", String(scope.stabilization));
    else n.stab.removeAttribute("aria-checked");
    n.stab.setAttribute("aria-label", t("rec.stabilization") + (stabilizationKnown ? "" : ": " + t("rec.stabUnknown")));
    n.stab.setAttribute("aria-busy", String(busy("stab")));
    n.stab.setAttribute("title", t(!stabilizationKnown ? "rec.stabUnknown" : scope.stabilization ? "rec.stabOff" : "rec.stabOn"));
    n.stab.disabled = !idle || !stabilizationKnown || busy("stab");
    updateCameraSettings(idle);
    setText(n.recState, armed ? t("rec.armed") : recording.status && recording.status !== "idle"
      ? t("rec.state", { status: recording.status, frames: String(recording.frame_count ?? 0) }) : "");
    setText(n.recSummary, armed ? t("rec.armed") : active ? t("rec.state", { status: recording.status, frames: String(recording.frame_count ?? 0) }) : t("rec.off"));
    n.recSummary.className = "pr-summary-state" + (active || armed ? " pr-live" : "");
    for (const node of [n.recName, n.recMode, n.recFps]) node.disabled = active || armed;
    n.recInterval.disabled = active || armed || view.rec.mode === "live";
    updateMessage("rec-error", scope ? recording.error ? JSON.stringify([recording.id, recording.status, recording.error]) : null : undefined,
      recording.error ? t("rec.error", { error: String(recording.error) }) : "");
  }

  function setDisabled(role, value) {
    const node = findRole(view.root, role);
    if (node) node.disabled = Boolean(value);
  }

  function findRole(node, role) {
    if (!node) return null;
    if (node.getAttribute?.("data-role") === role) return node;
    for (const child of node.children || []) {
      const found = findRole(child, role);
      if (found) return found;
    }
    return null;
  }

  // Actions ----------------------------------------------------------------

  function cameraStale() {
    const snapshot = view.cameraSettings, scope = view.status?.microscope;
    return Boolean(snapshot && scope && (snapshot.instance !== scope.instance || snapshot.camera_session !== scope.camera_session));
  }

  function updateCameraSettings(idle) {
    const { t } = view.api, n = view.nodes, settings = view.cameraSettings?.settings, supported = settings?.supported || {}, stale = cameraStale();
    const blocked = !idle || stale || view.cameraReading || Boolean(view.cameraPending) || view.cameraUnknown || view.busy.has("camera-command");
    n.cameraAuto.checked = view.cameraDraft.auto_exposure === true;
    n.cameraAuto.disabled = blocked || !supported.auto_exposure;
    const manual = view.cameraDraft.auto_exposure === false;
    for (const [node, hint, key, factor] of [[n.cameraExposure, n.cameraExposureRange, "exposure_us", 1000], [n.cameraGain, n.cameraGainRange, "gain", 1]]) {
      const range = cameraRange(settings, key), usable = Boolean(supported[key] && range);
      node.disabled = blocked || !manual || !usable;
      if (range) { node.min = String(range.min / factor); node.max = String(range.max / factor); }
      setText(hint, usable ? t("camera.range", { min: range.min / factor, max: range.max / factor }) : t("camera.unsupported"));
    }
    n.cameraApply.disabled = blocked || !cameraParameters(view.cameraSettings, view.cameraDraft, view.cameraDirty);
    n.cameraWhite.disabled = blocked || !supported.white_balance;
    n.cameraRefresh.disabled = view.cameraReading || Boolean(view.cameraPending) || view.busy.has("camera-command");
    setText(n.cameraDirty, view.cameraDirty.size ? t("camera.dirty") : "");
    setText(n.cameraHint, stale ? t("camera.stale") : !view.cameraSettings ? t("camera.read") : !view.api.owns("microscope") ? t("camera.control") : !manual ? t("camera.manual") : view.cameraDirty.size && !cameraParameters(view.cameraSettings, view.cameraDraft, view.cameraDirty) ? t("camera.invalid") : "");
    n.cameraHint.hidden = !n.cameraHint.textContent;
    const values = settings?.values;
    setText(n.cameraReadback, values ? t("camera.readback", {
      auto: typeof values.auto_exposure === "boolean" ? t(values.auto_exposure ? "camera.on" : "camera.off") : "—",
      exposure: finite(values.exposure_us) === null ? "—" : values.exposure_us / 1000,
      gain: finite(values.gain) === null ? "—" : values.gain,
    }) : "");
    setText(n.cameraResult, view.cameraReading ? t("camera.loading") : view.cameraPending ? t("camera.pending") : view.cameraMessage);
    const reported = Object.entries(settings?.errors || {}).map(([key, value]) => `${key}: ${value}`).join(" · ");
    const error = view.cameraError || reported;
    updateMessage("camera-error", error || null, error);
  }

  async function refreshCameraSettings() {
    if (view.cameraReading || view.cameraPending) return;
    view.cameraReading = view.cameraReadAttempted = true; view.cameraError = "";
    delete view.messages["camera-error"]?.dismissed;
    const epoch = ++view.cameraReadEpoch;
    update();
    try {
      const snapshot = await view.api.request("microscope/camera-settings");
      if (epoch !== view.cameraReadEpoch) return;
      if (!snapshot?.instance || !snapshot?.camera_session || !snapshot.settings?.values || !snapshot.settings?.supported) throw new Error(view.api.t("camera.unsupported"));
      view.cameraSettings = snapshot; view.cameraUnknown = false;
      const values = snapshot.settings.values;
      for (const [field, value] of [["auto_exposure", values.auto_exposure], ["exposure_ms", finite(values.exposure_us) === null ? "" : String(values.exposure_us / 1000)], ["gain", finite(values.gain) === null ? "" : String(values.gain)]]) {
        if (!view.cameraDirty.has(field)) view.cameraDraft[field] = value;
      }
      if (view.nodes.cameraExposure) view.nodes.cameraExposure.value = view.cameraDraft.exposure_ms;
      if (view.nodes.cameraGain) view.nodes.cameraGain.value = view.cameraDraft.gain;
    } catch (error) {
      view.cameraSettings = null; view.cameraError = error?.message || String(error);
    } finally { if (epoch === view.cameraReadEpoch) { view.cameraReading = false; update(); } }
  }

  async function sendCameraSettings(white = false) {
    const node = view.nodes[white ? "cameraWhite" : "cameraApply"];
    if (!node || node.disabled) return;
    const params = white ? {} : cameraParameters(view.cameraSettings, view.cameraDraft, view.cameraDirty);
    if (!params) { view.cameraError = view.api.t("camera.invalid"); update(); return; }
    const action = white ? "auto_white_balance" : "set_camera_settings", draftEpoch = view.cameraDraftEpoch;
    view.cameraError = view.cameraMessage = ""; delete view.messages["camera-error"]?.dismissed;
    return act("camera-command", async () => {
      try {
        const result = await view.api.relay("microscope", action, params);
        if (result?.outcome === "accepted" && result.command_id && result.instance) {
          view.cameraPending = { id: result.command_id, instance: result.instance, client: result.client, action, draftEpoch, started: Date.now() };
        } else {
          view.cameraUnknown = result?.outcome !== "refused";
          view.cameraError = result?.error || view.api.t(view.cameraUnknown ? "camera.unknown" : "camera.invalid");
        }
      } catch (error) { view.cameraUnknown = true; view.cameraError = error?.message || view.api.t("camera.unknown"); }
    });
  }

  async function trackCameraCommand() {
    const pending = view.cameraPending, scope = view.status?.microscope;
    if (!pending) return;
    const command = scope?.last_command;
    if (scope?.instance && scope.instance !== pending.instance || Date.now() - pending.started > 30000) {
      view.cameraPending = null; view.cameraUnknown = true; view.cameraError = view.api.t("camera.unknown"); return;
    }
    if (scope?.instance !== pending.instance || command?.id !== pending.id || command.action !== pending.action || pending.client && command.client !== pending.client || !["ok", "failed", "rejected", "stopped"].includes(command.result)) return;
    view.cameraPending = null;
    if (command.result === "ok") {
      view.cameraMessage = view.api.t(pending.action === "auto_white_balance" ? "camera.whiteRequested" : "camera.applied");
      if (pending.action === "set_camera_settings" && view.cameraDraftEpoch === pending.draftEpoch) view.cameraDirty.clear();
    } else view.cameraError = command.message || view.api.t("camera.unknown");
    const error = view.cameraError;
    await refreshCameraSettings();
    if (error) view.cameraError = error;
  }

  async function act(key, work) {
    if (view.busy.has(key)) return undefined;
    view.busy.add(key);
    update();
    try { return await work(); }
    catch (error) { view.api.notify(error?.message || String(error), "error"); return undefined; }
    finally { view.busy.delete(key); update(); }
  }

  /** Send one relay command once. Never retry; the shell shows an unknown outcome. */
  async function send(device, action, params, key = action) {
    if (!view.busy.has(key)) {
      for (const name of device === "furnace" ? ["furnace-note"] : ["scope-note", "af-error", "rec-error"]) delete view.messages[name]?.dismissed;
    }
    return act(key, async () => {
      const result = await view.api.relay(device, action, params);
      const key = "act." + action;
      const name = view.api.t(key) === key ? action : view.api.t(key);
      if (result?.outcome === "accepted") view.api.notify(view.api.t("sent", { action: name }), "info");
      else if (result?.outcome === "refused") view.api.notify(view.api.t("refused", { error: result.error || "" }), "error");
      return result;
    });
  }

  function applySetpoint({ target, ramp }) {
    const temperature = Number(target);
    const rate = Number(ramp);
    const limit = caps(view.describe.furnace);
    if (String(target).trim() === "" || !Number.isFinite(temperature) || temperature < 0 || (limit.max !== null && temperature > limit.max)
      || !Number.isFinite(rate) || rate <= 0 || (limit.ramp !== null && rate > limit.ramp)) {
      view.api.notify(view.api.t("refused", { error: view.api.t("furnace.caps", { max: fmt(limit.max, 0), ramp: fmt(limit.ramp, 0) }) }), "error");
      return undefined;
    }
    return send("furnace", "apply_setpoint", { temperature_c: temperature, ramp_rate_c_per_min: rate });
  }

  function sendSequence(action) {
    let params;
    try { params = sequenceParams(view.rows, view.endGas, view.endUntil); }
    catch (error) { view.api.notify(view.api.t(error.key || "seq.none", error.vars), "error"); return undefined; }
    return send("furnace", action, params).then(result => { if (result?.outcome === "accepted") view.dirty = false; return result; });
  }

  /** The entry is sccm; the service takes percent of full scale and refuses 0 < percent < 2. */
  function sendFlow(channel) {
    const sccm = Number(view.flows[channel]);
    const item = (view.status?.furnace?.flow?.gas_channels || []).find(value => value.channel_index === channel);
    const scale = finite(item?.full_scale_sccm);
    if (!Number.isFinite(sccm) || sccm < 0 || scale === null || scale <= 0 || sccm > scale) {
      view.api.notify(view.api.t("refused", { error: scale === null ? "" : view.api.t("gas.entry", { min: fmt(scale * 0.02, 1), max: fmt(scale, 0) }) }), "error");
      return undefined;
    }
    const percent = Math.round(sccm / scale * 10000) / 100;
    return send("furnace", "set_gas_flow", { channel_index: channel, flow_percent: percent }, "flow-" + channel);
  }

  function jogFocus(direction) {
    const steps = Math.trunc(Number(view.jog));
    if (!Number.isSafeInteger(steps) || steps <= 0) return undefined;
    return send("microscope", "focus_move", { steps: direction * steps }, "jog");
  }

  function applyFocusTravel() {
    const pulses = Number(view.focusTravel);
    if (!view.focusTravel.trim() || !Number.isSafeInteger(pulses) || pulses < 1 || pulses > 2147483647) {
      view.api.notify(view.api.t("focus.travelInvalid"), "error");
      return undefined;
    }
    return act("focus-travel", async () => {
      const result = await view.api.request("microscope/focus-travel-limit", { pulses });
      if (result?.focus_travel_limit_pulses !== pulses) throw new Error(result?.error || view.api.t("unknown"));
      view.focusTravelSaved = pulses; view.focusTravelDirty = false;
      if (view.status?.microscope) view.status.microscope.focus_travel_limit_pulses = pulses;
      view.api.notify(view.api.t("focus.travelSaved"), "info");
      return result;
    });
  }

  function applyAutofocusRange() {
    const lens = AF_LENSES[view.afLens], draft = view.afDrafts[lens.field] || "", pulses = Number(draft);
    if (!draft.trim() || !Number.isSafeInteger(pulses) || pulses < 4 || pulses > 1000000) {
      view.api.notify(view.api.t("af.rangeInvalid"), "error");
      return undefined;
    }
    return act("focus-travel", async () => {
      const result = await view.api.request("microscope/autofocus-settings", { [lens.field]: pulses });
      if (result?.[lens.field] !== pulses) throw new Error(result?.error || view.api.t("unknown"));
      view.afSettingsEpoch++; view.afSettingsPending = true;
      view.afSettings = result; view.afDirty.delete(lens.field); syncAutofocusDrafts();
      if (view.status?.microscope) view.status.microscope.autofocus_settings = result;
      view.api.notify(view.api.t("af.rangeSaved", { lens: lens.label }), "info");
      return result;
    });
  }

  function saveSnapshot() {
    const params = snapshotParams(view.snapPath);
    if (!params) { view.api.notify(view.api.t("rec.pathInvalid"), "error"); return undefined; }
    return send("microscope", "snapshot", params).then(result => {
      // The service refuses a path that exists, so a saved path is cleared for the next snapshot.
      if (result?.outcome === "accepted" && params.path && view.snapPath.trim() === params.path) {
        view.snapPath = "";
        if (view.nodes.snapPath) view.nodes.snapPath.value = "";
      }
      return result;
    });
  }

  /** The recording fields, or null after a notice. */
  function recordingFields() {
    try { return recordingParams(view.rec); }
    catch (error) { view.api.notify(view.api.t(error.key || "rec.invalid"), "error"); return null; }
  }

  function toggleRecording() {
    const recording = view.status?.microscope?.recording || {};
    if (ACTIVE_RECORDING.has(recording.status) && recording.id) return send("microscope", "stop_recording", { recording_id: recording.id }, "record");
    const fields = recordingFields();
    if (!fields) return undefined;
    return send("microscope", "start_recording", { recording_id: recordingId(view.global.crypto), ...fields }, "record");
  }

  function toggleArm() {
    const armed = view.status?.microscope?.recording_sequence;
    if (armed?.armed && armed.id) return send("microscope", "record_with_sequence", { recording_id: armed.id, enabled: false }, "arm");
    const fields = recordingFields();
    if (!fields) return undefined;
    return send("microscope", "record_with_sequence", { recording_id: recordingId(view.global.crypto), enabled: true, ...fields }, "arm");
  }

  /** Close 1 gas channel through the workspace gas-stop route. No control; sent once, never retried. */
  function closeGas(channel) {
    return act("close-gas-" + channel, async () => {
      const result = await view.api.request("gas-stop", { channel_index: channel }, { accept: [409, 502], timeout: 8000 });
      const outcome = ["confirmed", "unconfirmed"].includes(result?.outcome) ? result.outcome : "unknown";
      const t = view.api.t;
      view.api.notify(t("gas.closeResult", { gas: gasNames()[channel], outcome: t("outcome." + outcome) }), outcome === "confirmed" ? "info" : "warn");
      return result;
    });
  }

  /** Send every Stop press, also while an earlier Stop is pending; stops are never blocked. */
  async function stopDevice(device) {
    try {
      const result = await view.api.stop(device);
      const outcome = result?.outcome || "unknown";
      view.api.notify(view.api.t("stop.result", { device: view.api.deviceName(device), outcome: view.api.t("outcome." + outcome) }), outcome === "confirmed" ? "info" : "warn");
      return result;
    } catch (error) { view.api.notify(error?.message || String(error), "error"); return undefined; }
  }

  /** Stop heat and gas holds the run like the Overview button. The stop result band shows the outcome. */
  function stopFurnace() { return view.api.safetyStop("heat").catch(() => {}); }
  function stopMicroscope() { return stopDevice("microscope"); }

  /** The Overview gas route: every gas channel, no control needed, sent once. */
  function stopGas() { return view.api.safetyStop("gas").catch(() => {}); }

  return {
    install, i18n, view,
    logic: { chartModel, sequenceParams, editorRows, modeKey, recordingId, objectiveIds, objectiveName, nudgeSteps, signed, caps, fmt, snapshotParams, recordingParams, valveState },
    _internal: { mount, build, update, poll, show, hide, findRole },
  };
});
