/* Motion workspace (DSH-05): the robot arm, the motion cameras and the stage.
 * Every device command goes through the console relay (api.relay / api.stop).
 * The page reads device state from <base>/api/console/ws/motion/state.
 */
(function (root) {
  "use strict";

  const STEPS = [0.5, 2, 10];
  const AXES = ["x", "y", "z", "r"];
  const JOG = [
    { id: "y+", axis: "y", sign: 1, label: "+Y" }, { id: "x-", axis: "x", sign: -1, label: "−X" },
    { id: "x+", axis: "x", sign: 1, label: "+X" }, { id: "y-", axis: "y", sign: -1, label: "−Y" },
    { id: "z+", axis: "z", sign: 1, label: "Z ↑" }, { id: "r+", axis: "r", sign: 1, label: "R +" },
    { id: "z-", axis: "z", sign: -1, label: "Z ↓" }, { id: "r-", axis: "r", sign: -1, label: "R −" },
  ];
  const CAMERAS = ["camera2", "camera4"];
  // Each station shows the view of its own device first. Any of its views can take the frame.
  const STATION_VIEWS = { arm: [...CAMERAS, "camera1", "microscope", "thermal"], stage: ["microscope", "camera1", ...CAMERAS, "thermal"] };
  // Keyboard jog: the robot service moves while it sees a key held (lease 0.4 s).
  const KEYS = "WASDQERFZX";
  // The keyboard jog keys in pairs, each with the label of its pair. The first key of a pair moves out, +, up or opens.
  const KEY_PAIRS = [["W", "S", "pair.reach"], ["A", "D", "pair.j1"], ["R", "F", "pair.z"], ["Q", "E", "pair.j4"], ["Z", "X", "pair.suction"]];
  // The key that moves like each jog button, shown on the button while the keyboard is on. The letters R and Z
  // are keys here, not axes: R moves Z up, and Q turns R + (J4 +).
  const JOG_KEYS = { "z+": "R", "z-": "F", "r+": "Q", "r-": "E" };
  const KEYS_MS = 150;
  // Stage hold: the console keeps 1 axis moving while this page refreshes the hold (dead-man 0.5 s).
  // Each pair keeps its existing ccw / cw bindings. Physical directions match the original stage controller.
  const STAGE_KEYS = [["I", "K", "bottom"], ["J", "L", "top"], ["U", "O", "insert"]];
  const STAGE_DIRECTIONS = {
    bottom: { ccw: "up", cw: "down" },
    top: { ccw: "right", cw: "left" },
    insert: { ccw: "in", cw: "out" },
  };
  const HOLD_MS = 150;
  const POLL_MS = 250;
  const EVENTS_MS = 2000;
  const LOG_LIMIT = 40;
  const TARGET_MS = 5000;

  // Pure functions. Tests load them without a DOM.

  /** The actual pose [x, y, z, r] or null when any value is unknown. */
  function actualPose(robot) {
    const values = Array.isArray(robot?.actual) ? robot.actual.slice(0, 4) : [];
    return values.length === 4 && values.every(value => typeof value === "number" && Number.isFinite(value)) ? values : null;
  }

  /** Fresh encoder rotations only. No position is inferred from motor commands. */
  function encoderPosition(stage) {
    const result = { available: Boolean(stage?.connected && stage.closed_loop), values_rotations: {}, limits_rotations: {} };
    for (const [id, axis] of [["top", "x"], ["bottom", "y"], ["insert", "insert"]]) {
      const motor = stage?.motors?.find(item => item.id === id);
      if (!result.available || !motor || !encoderFresh(stage, motor)) continue;
      result.values_rotations[axis] = motor.position_rotations;
      if (motor.lower_limit_set && motor.upper_limit_set) result.limits_rotations[axis] = { min: motor.lower_limit_rotations, max: motor.upper_limit_rotations };
    }
    return result;
  }

  // A live report can carry an untrusted turn count. Keep it out of motion and position displays.
  function telemetryFresh(stage, motor) {
    const elapsed = stage?._receivedAt ? Math.max(0, Date.now() - stage._receivedAt) : 0;
    const fresh = age => typeof age === "number" && Number.isFinite(age) && age >= 0 && age + elapsed <= 1000;
    return Boolean(stage?.connected && stage.closed_loop && motor
      && (!stage.telemetry_streaming || fresh(motor.telemetry_age_ms)));
  }

  function encoderFresh(stage, motor) {
    return motor?.encoder === "ok" && telemetryFresh(stage, motor);
  }

  // Only calibration can move an axis that has lost its turn count. The controller
  // checks the encoder again before starting the switch search.
  function canRecoverByCalibration(stage, motor, mask) {
    const lost = motor.encoder === "untrusted" && motor.fault === "none";
    const encoderFault = motor.fault === "encoder" && ["ok", "untrusted"].includes(motor.encoder);
    return (lost || encoderFault) && !stage.busy && !stage.fault
      && stage.microstep === (stage.required_microstep ?? 8) && [0, 1, 2].includes(mask)
      && stage.motors.every(axis => axis.mode === "idle" && !(axis.cooldown > 0)
        && axis.warning !== "direction_pause" && !["lower", "upper", "center"].includes(axis.calibration));
  }

  /** Measured positions and configured travel ranges, in shaft rotations. */
  function stagePosition(snapshot) {
    const finite = value => typeof value === "number" && Number.isFinite(value);
    const axes = {};
    for (const axis of ["x", "y", "insert"]) {
      const value = snapshot?.available === true && finite(snapshot.values_rotations?.[axis]) ? snapshot.values_rotations[axis] : null;
      const limits = snapshot?.available === true ? snapshot.limits_rotations?.[axis] : null;
      const range = finite(limits?.min) && finite(limits?.max) && limits.max > limits.min ? limits : null;
      const fraction = value !== null && range ? (value - range.min) / (range.max - range.min) : null;
      axes[axis] = { value, range, fraction: fraction !== null && fraction >= 0 && fraction <= 1 ? fraction : null };
    }
    return axes;
  }

  /** Map viewport coordinates through the plot content box to absolute rotations. */
  function stageTargetAt(axes, kind, box, clientX, clientY) {
    const names = kind === "xy" ? ["x", "y"] : kind === "insert" ? ["insert"] : [];
    if (!names.length || !box || !Number.isFinite(clientX) || !(box.width > 0)
      || (kind === "xy" && (!Number.isFinite(clientY) || !(box.height > 0)))
      || names.some(name => !axes[name]?.range)) return null;
    const fraction = value => Math.max(0, Math.min(1, value));
    return Object.fromEntries(names.map(name => {
      const ratio = name === "y" ? 1 - fraction((clientY - box.top) / box.height) : fraction((clientX - box.left) / box.width);
      const { min, max } = axes[name].range;
      return [name, min + ratio * (max - min)];
    }));
  }

  function plotContentBox(node) {
    const rect = node?.getBoundingClientRect?.();
    if (!rect) return null;
    const style = typeof root.getComputedStyle === "function" ? root.getComputedStyle(node) : {};
    const size = key => parseFloat(style[key]) || 0;
    const sx = node.offsetWidth ? rect.width / node.offsetWidth : 1, sy = node.offsetHeight ? rect.height / node.offsetHeight : 1;
    const left = (size("borderLeftWidth") + size("paddingLeft")) * sx, right = (size("borderRightWidth") + size("paddingRight")) * sx;
    const top = (size("borderTopWidth") + size("paddingTop")) * sy, bottom = (size("borderBottomWidth") + size("paddingBottom")) * sy;
    return { left: rect.left + left, top: rect.top + top, width: rect.width - left - right, height: rect.height - top - bottom };
  }

  function stageTargetReady(stage, axes, names) {
    if (!stage?.available || !stage.connected || !stage.closed_loop || stage.locked || stage.fault || stage.busy) return false;
    if (!stage.motors?.length || stage.motors.some(motor => motor.mode !== "idle" || ["lower", "upper", "center"].includes(motor.calibration))) return false;
    return names.every(name => {
      const motor = stage.motors.find(item => item.id === ({ x: "top", y: "bottom", insert: "insert" })[name]);
      const axis = axes[name];
      return motor?.positioning_ready === true && encoderFresh(stage, motor) && (!motor.fault || motor.fault === "none")
        && axis?.fraction !== null && axis?.range && motor.lower_limit_set && motor.upper_limit_set
        && axis.range.min === motor.lower_limit_rotations && axis.range.max === motor.upper_limit_rotations;
    });
  }

  /** Fractional rotations and rotation rates. Reject blank, non-finite and exponent inputs. */
  function parseRotation(text, minimum, maximum) {
    const value = String(text ?? "").trim();
    if (!/^[-+]?(\d+\.?\d*|\.\d+)$/.test(value)) return null;
    const number = Number(value);
    return Number.isFinite(number) && number >= minimum && number <= maximum ? number : null;
  }

  function stageSpeedLimit(stage, motor) {
    return typeof motor?.max_speed === "number" && motor.max_speed > 0 ? motor.max_speed : stage?.limits?.speed || 0.5;
  }

  /** One jog: the actual pose plus one step on one axis. */
  function jogTarget(actual, axis, sign, step) {
    if (!Array.isArray(actual) || actual.length < 4 || !STEPS.includes(step) || (sign !== 1 && sign !== -1)) return null;
    const index = AXES.indexOf(axis);
    if (index < 0) return null;
    const target = {};
    AXES.forEach((name, i) => { target[name] = round3(actual[i] + (i === index ? sign * step : 0)); });
    return Object.values(target).every(Number.isFinite) ? target : null;
  }

  function round3(value) { return Math.round(value * 1000) / 1000; }

  /** Parse the 4 pose inputs. Return {x, y, z, r} or null. */
  function parsePose(values) {
    const target = {};
    for (const axis of AXES) {
      const text = String(values?.[axis] ?? "").trim();
      if (!/^[-+]?(\d+\.?\d*|\.\d+)$/.test(text)) return null;
      const number = Number(text);
      if (!Number.isFinite(number)) return null;
      target[axis] = number;
    }
    return target;
  }

  /** The execute speed cap from the robot's described schema, or null. */
  function speedCap(description) {
    const cap = description?.commands?.execute?.params?.properties?.speed?.maximum;
    return Number.isInteger(cap) && cap >= 1 ? cap : null;
  }

  function clampSpeed(value, cap) {
    const number = Math.round(Number(value));
    if (!Number.isFinite(number) || !cap) return 1;
    return Math.min(Math.max(number, 1), cap);
  }

  /** A whole pulse count from 1 to the stage limit, or null. */
  function parseCount(text, max) {
    const value = String(text ?? "").trim();
    if (!/^\d+$/.test(value)) return null;
    const number = Number(value);
    return number >= 1 && number <= max ? number : null;
  }

  /** The reference badge key and tone for one stage axis. */
  function axisReference(motor) {
    const switches = motor?.homing_available === true;
    if (motor?.automation_ready === true) return { key: switches ? "ref.homed" : "ref.zeroed", tone: "ok" };
    if (motor?.homed === null || motor?.homed === undefined) return { key: "ref.unavailable", tone: "off" };
    return { key: switches ? "ref.homeRequired" : "ref.zeroRequired", tone: "warn" };
  }

  /** A short port label: the description and the device name, without the /dev/serial/by-id/ path. */
  function portLabel(item) {
    const name = String(item?.device || "").split("/").pop();
    const short = name.length > 24 ? "" : name;
    return [item?.description, short].filter(Boolean).join(" · ") || String(item?.device || "");
  }

  function axisState(motor) {
    if (motor?.mode && motor.mode !== "idle") return { key: "axis.moving", tone: "info" };
    if (typeof motor?.cooldown === "number" && motor.cooldown > 0) return { key: "axis.cooldown", tone: "info" };
    return { key: "axis.idle", tone: "ok" };
  }

  /** Robot and stage events, newest first, merged with this page's own outcomes. */
  function activityRows(events, local, limit = LOG_LIMIT) {
    const rows = (Array.isArray(events) ? events : [])
      .filter(item => item && (item.service === "robot" || item.service === "stage"))
      .map(item => ({ ts: typeof item.ts_unix === "number" ? item.ts_unix : 0, src: item.service, level: item.level || "info", message: String(item.message ?? "") }));
    for (const item of local || []) rows.push(item);
    rows.sort((a, b) => b.ts - a.ts);
    return rows.slice(0, limit);
  }

  function clock(ts) {
    if (!ts) return "--:--:--";
    const date = new Date(ts * 1000);
    return [date.getHours(), date.getMinutes(), date.getSeconds()].map(value => String(value).padStart(2, "0")).join(":");
  }

  function fixed(value, digits = 3) {
    return typeof value === "number" && Number.isFinite(value) ? value.toFixed(digits) : "—";
  }

  /** The measured suction state: "suck", "blow", "off" or null, and held (true, false or null without a grip switch). */
  function vacuumView(vacuum) {
    const known = vacuum && typeof vacuum.suck === "boolean" && typeof vacuum.blow === "boolean";
    const state = !known ? null : vacuum.suck ? "suck" : vacuum.blow ? "blow" : "off";
    return { state, held: typeof vacuum?.held === "boolean" ? vacuum.held : null };
  }

  /** Gauge pressure of the suction line in hPa with 1 decimal and a sign, or null without a fresh reading. */
  function pressureText(pressure) {
    const value = pressure?.gauge_hpa;
    if (typeof value !== "number" || !Number.isFinite(value)) return null;
    const text = Math.abs(value).toFixed(1);
    return (value < 0 && Number(text) !== 0 ? "−" : "") + text;
  }

  /** The controller alarms as {id, text}: the description, the source and the solution. */
  function alarmRows(robot) {
    return (Array.isArray(robot?.alarms) ? robot.alarms : []).filter(item => item && typeof item === "object").map(item => {
      const source = item.source && item.source !== "controller" ? ` (${item.source})` : "";
      return { id: String(item.id ?? "?"), text: [String(item.description ?? "") + source, String(item.solution ?? "")].filter(Boolean).join(" ") };
    });
  }

  /** The keyboard speed cap from the robot's described schema, or null. */
  function keyboardCap(description) {
    const cap = description?.commands?.keyboard?.params?.properties?.speed?.maximum;
    return Number.isInteger(cap) && cap >= 1 ? cap : null;
  }

  /** The letter of one keyboard event from its physical key, so the layout does not matter. */
  function keyName(event) {
    const code = String(event?.code || "");
    return code.startsWith("Key") ? code.slice(3) : String(event?.key || "").toUpperCase();
  }

  /** The jog key of one keyboard event (W, A, …), or null. */
  function jogKey(event) {
    const key = keyName(event);
    return key.length === 1 && KEYS.includes(key) ? key : null;
  }

  /** The stage hold of one keyboard event: { key, motor, direction }, or null. */
  function holdKey(event) {
    const key = keyName(event);
    for (const [minus, plus, motor] of STAGE_KEYS) {
      if (key === minus || key === plus) return { key, motor, direction: key === minus ? "ccw" : "cw" };
    }
    return null;
  }

  /** A new stage hold id. The page is not a secure context, so no randomUUID. */
  function holdId() {
    let bytes;
    try { bytes = root.crypto.getRandomValues(new Uint8Array(12)); }
    catch { bytes = Array.from({ length: 12 }, () => Math.floor(Math.random() * 256)); }
    return "hold-" + Array.from(bytes, value => value.toString(16).padStart(2, "0")).join("");
  }

  /** The short stepping label: Full for full step, otherwise the step fraction. */
  function stepLabel(value, full) { return value === 1 ? full : "1/" + value; }

  const logic = { actualPose, stagePosition, encoderPosition, encoderFresh, stageTargetAt, plotContentBox, stageTargetReady, parseRotation, stageSpeedLimit, jogTarget, parsePose, speedCap, keyboardCap, jogKey, holdKey, holdId, clampSpeed, parseCount, axisReference, axisState, portLabel, activityRows, clock, fixed, stepLabel, STEPS, CAMERAS, STATION_VIEWS };

  const i18n = {
    en: {
      "message.clear": "Clear message", "message.fault": "Fault",
      "axis.encoderDetails": "Raw angle {raw} · I²C channel {channel} · magnet status {magnet} · remaining {remaining} rot · tolerance {tolerance} rot",
      "arm.title": "Robot arm", "stage.title": "Stage",
      "position.title": "Search map", "map.clear": "Clear map", "map.hint": "Double-click to move the stage here.",
      "scope.hint": "Double-click to centre this point.", "scope.stale": "Position stale", "scope.noGrid": "{lens} · no grid",
      "position.xy": "X/Y travel", "position.insert": "Insert travel", "position.out": "Fully out", "position.in": "Fully in",
     
      "target.hint": "Double-click a chart to select a target.", "target.confirm": "Confirm move",
      "target.pending": "Confirm within 5 seconds.", "target.sending": "Sending move…", "target.moving": "Moving…",
      "target.completed": "Target reached", "target.stopped": "Move stopped", "target.failed": "Move failed",
      "target.unknown": "Move result unknown. Check the stage.",
      "target.error": "Move failed: {message}", "target.readout": "Target · {coordinates}",
      "badge.demo": "DEMO",
      "dev.unconfigured": "Not configured", "dev.offline": "Not running", "dev.unreachable": "Not reachable", "dev.loading": "Loading…",
      "arm.enabled": "Enabled", "arm.disabled": "Disabled", "arm.busy": "Moving", "arm.alarm": "Alarm",
      "arm.locked": "Stop not confirmed", "arm.lockedHelp": "Check the arm, then press Recover.", "arm.errorOnly": "The controller reports an error.",
      "arm.recover": "Recover", "arm.noFeedback": "Not connected",
      "arm.stopped": "Stopped", "arm.stoppedHelp": "Press Disable to unlock the arm.",
      "arm.alarmHelp": "Fix the alarm cause, then press Clear alarm.", "arm.waitFeedback": "Waiting for fresh feedback.", "arm.hungHelp": "Controller hung: link up, no ARP reply. Power-cycle the controller, then start sync and press Recover.", "arm.cap": "speed cap {cap}",
      "ctl.take": "Take control", "ctl.release": "Release",
      "ctl.console": "In use by another page", "ctl.other": "In use by another client",
      "ctl.takeLabel": "Take control of {device}", "ctl.releaseLabel": "Release {device}",
      "arm.enable": "Enable", "arm.disable": "Disable", "arm.clear": "Clear alarm",
      "arm.stop": "Stop arm", "arm.home": "Home…", "arm.homeConfirm": "Clear the path of the arm. Home moves all 4 joints to 0°.",
      "arm.alarmItem": "Alarm {id}",
      "jog.title": "Jog", "jog.step": "Jog step, mm, or degrees for R", "jog.units": "mm · R in °", "jog.key": "Key {key}",
      "jog.move": "Move {label} by the jog step",
      "move.title": "Move to a pose", "move.speed": "Speed", "move.speedLabel": "Speed, 1 to {cap}",
      "move.useActual": "Use actual", "move.execute": "Execute", "move.invalid": "Enter 4 numbers for X, Y, Z and R.",
      "kb.switch": "Keyboard jog", "kb.keys": "Keyboard jog keys", "kb.speedLabel": "Keyboard speed, 1 to {cap}", "kb.off": "Off: {reason}",
      "key.Q": "J4 +", "key.W": "Reach out", "key.E": "J4 −", "key.R": "Z up", "key.A": "J1 +", "key.S": "Reach in",
      "key.D": "J1 −", "key.F": "Z down", "key.Z": "Suck", "key.X": "Drop",
      "pair.reach": "Out / In", "pair.j1": "J1 + / −", "pair.z": "Z up / down", "pair.j4": "J4 + / −", "pair.suction": "Suck / Drop",
      "pose.actual": "Actual pose", "pose.joints": "Joint angles", "fold.jog": "Jog buttons",
      "pose.xy": "X/Y position", "pose.current": "Current", "pose.last": "Last known", "pose.unknown": "No position",
      "wrist.view": "Wrist camera", "wrist.up": "Arm +X up", "wrist.cup": "Cup {mm} mm above", "wrist.twin": "Twin",
      "vac.title": "Suction", "vac.suck": "Suck", "vac.release": "Drop",
      "vac.state.suck": "Sucking", "vac.state.blow": "Blowing", "vac.state.off": "Off",
      "vac.held": "Held", "vac.notHeld": "Not held", "vac.label": "Suction: {action}", "vac.pressure": "Line pressure",
      "last": "Last: {action} · {result}", "last.message": "Last: {action} · {result} · {message}",
      "confirm": "Confirm", "cancel": "Cancel",
      "stage.stop": "Stop stage", "stage.connected": "Connected", "stage.disconnected": "Arduino not connected",
      "stage.stepping": "Stepping", "stage.full": "Full", "stage.keys": "Keys",
      "stage.steppingConfirm": "Set {mode}? This clears the zero and soft limits of all 3 axes.",
      "stage.zeroNone": "Set zero needs the stage calibration file and zero support in the firmware. Hold and step work without them.",
      "axis.bottom": "Bottom (Y)", "axis.top": "Top (X)", "axis.insert": "Insert",
      "direction.up": "Up", "direction.down": "Down", "direction.left": "Left", "direction.right": "Right",
      "direction.in": "In", "direction.out": "Out",
      "axis.idle": "Idle", "axis.moving": "Moving", "axis.cooldown": "Cooling down",
      "axis.pulses": "{n} pulses", "axis.mm": "{mm} mm",
      "ref.homed": "Homed", "ref.zeroed": "Zero confirmed", "ref.homeRequired": "Home required",
      "ref.zeroRequired": "Zero required", "ref.unavailable": "Reference unavailable",
      "axis.steps": "Steps", "axis.speed": "Pulses/s", "axis.speedUnit": "p/s",  "axis.unit": "pulses",
      "axis.badCount": "Enter whole steps from 1 to {max} and a speed from 1 to {speed}.",
      "axis.hold": "Hold {direction}", "axis.holdLabel": "Hold to move {axis} {direction}",
      "kb.stage": "Stage keyboard", "kb.axis": "{axis} − / +",
      "axis.home": "Home…", "axis.homeConfirm": "Clear the travel path. {axis} moves to its reference switch.",
      "axis.check": "Check reference", "axis.zero": "Set zero…", "axis.teach": "Teach reference…",
      "axis.teachConfirm": "Is {axis} at its safe zero position? The current marker position replaces the camera reference.",
      "axis.offset": "Marker offset {x}, {y} px", "axis.checkFailed": "Reference check failed: {error}",
      "stage.port": "Serial port", "stage.connect": "Connect", "stage.noPorts": "No serial port found",
      "pose.title": "Named poses", "pose.needRef": "Home or zero all 3 axes before a named pose.",
      "axis.zeroConfirm": "Set the current position of {axis} as zero. Check the physical position first.",
      "named.title": "Named positions",
      "named.go": "{axis} → {name}",
      "log.title": "Robot and stage activity", "log.none": "No activity yet.", "log.page": "this page",
      "out.accepted": "{device} {action}: sent", "out.refused": "{device} {action}: refused · {error}",
      "out.unknown": "{device} {action}: outcome unknown. Check the device. It is not retried.",
      "out.stop": "{device} stop: {outcome}",
      "res.confirmed": "confirmed", "res.pending": "pending", "res.unconfirmed": "not confirmed", "res.unknown": "unknown",
      "act.enable": "Enable", "act.disable": "Disable", "act.clear_alarm": "Clear alarm", "act.execute": "Move", "act.vacuum": "Suction",
      "act.home": "Home", "act.stage.home": "Home", "act.keyboard": "Keyboard", "act.keys": "Keyboard keys",
      "act.hold": "Hold", "act.connect": "Connect", "act.goto": "Named position", "act.move": "Step", "act.pose": "Named pose",
      "act.set_microstep": "Stepping", "act.teach_reference": "Teach reference", "act.zero": "Set zero",
      "act.stop": "Stop", "act.stop_sync": "Stop", "act.release_hold": "Release hold", "act.keepalive": "Hold refresh",
      "res.ok": "ok", "res.failed": "failed", "res.refused": "refused",
      "cam.offline": "OFFLINE",
      "view.arm": "Arm view", "view.stage": "Stage view", "view.camera2": "Insert rail", "view.camera4": "Crucible",
      "view.camera5": "Wrist", "view.microscope": "Microscope", "view.camera1": "Stage", "view.thermal": "Thermal",

      "position.waiting": "Waiting for fresh encoder feedback",
      "fold.stage": "Moves, limits and calibration",
      "axis.speedLabel": "{axis} speed, rotations/s",
      "axis.step": "Move {direction}",
      "axis.stepLabel": "Move {axis} {direction} by the rotations",
      "axis.badSpeed": "Enter a speed from 0.001 to {speed} rotations/s.",
      "stage.needControl": "Take stage control to change positions or limits.",
      "stage.encoderRequired": "Encoder firmware required. Stop and serial connection remain available.",
      "axis.rotations": "Relative rotations",
      "axis.target": "Target rotation",
      "axis.badRotations": "Enter rotations from 0.001 to 10000.",
      "axis.badTarget": "Enter a target within the calibrated limits.",
      "axis.reset": "Reset position",
      "axis.setLimit": "Set limit here",
      "axis.clearUpper": "Clear upper",
      "axis.clearLower": "Clear lower",
      "axis.clearFault": "Clear fault",
      "axis.calibrate": "Auto calibrate",
      "axis.goto": "Move to target",
      "axis.calibrationHelp": "Auto calibrate clears both limits and moves to lower, upper, then center. Reset position clears both limits. Set limit records a positive upper or negative lower position.",
      "axis.limits": "Limits {lower} → {upper} rot · {calibration}",
      "axis.stale": "Feedback stale",
      "axis.encoderState": "Encoder {encoder}",
      "axis.trackingLost": "Position tracking lost",
      "axis.recovery": "After tracking loss, Clear fault sets this axis to zero and removes both limits. For absolute moves, choose {section} → {calibrate}.",
      "axis.switches": "Switches: {switches}",
      "axis.switchUpper": "upper",
      "axis.switchLower": "lower",
      "axis.switchBoth": "both",
      "axis.switchUnknown": "unknown",
      "axis.fault": "Fault: {fault}",
      "axis.warning": "Direction pauses: {count}{retry}{recommend}",
      "axis.retry": " · retrying",
      "axis.recommend": " · calibration recommended",
      "axis.cal.none": "not calibrated",
      "axis.cal.lower": "seeking lower",
      "axis.cal.upper": "seeking upper",
      "axis.cal.center": "moving to center",
      "axis.cal.done": "calibrated",
      "axis.cal.cancelled": "calibration cancelled",
      "axis.cal.failed": "calibration failed",
      "act.move_to_position": "Move to target",
      "act.reset_position": "Reset position",
      "act.set_limit": "Set limit here",
      "act.clear_upper_limit": "Clear upper",
      "act.clear_lower_limit": "Clear lower",
      "act.clear_fault": "Clear fault",
      "act.calibrate": "Auto calibrate",
      "axis.maxSpeed": "Maximum {speed} rot/s",
    },
    zh: {
      "message.clear": "清除消息", "message.fault": "故障",
      "axis.encoderDetails": "原始角度 {raw} · I²C 通道 {channel} · 磁铁状态 {magnet} · 剩余 {remaining} 圈 · 容差 {tolerance} 圈",
      "position.title": "搜索图", "map.clear": "清除搜索图", "map.hint": "双击把位移台移到此处。",
      "scope.hint": "双击把此点移到中心。", "scope.stale": "位置过期", "scope.noGrid": "{lens} · 无网格",
      "position.xy": "X/Y 行程", "position.insert": "Insert 行程", "position.out": "完全退出", "position.in": "完全插入",
     
      "target.hint": "双击图表选择目标。", "target.confirm": "确认移动",
      "target.pending": "请在 5 秒内确认。", "target.sending": "正在发送移动…", "target.moving": "移动中…",
      "target.completed": "已到达目标", "target.stopped": "移动已停止", "target.failed": "移动失败",
      "target.unknown": "移动结果未知。请检查位移台。",
      "target.error": "移动失败：{message}", "target.readout": "目标 · {coordinates}",
      "arm.title": "机械臂", "stage.title": "位移台",
      "badge.demo": "演示",
      "dev.unconfigured": "未配置", "dev.offline": "未运行", "dev.unreachable": "无法连接", "dev.loading": "加载中…",
      "arm.enabled": "已使能", "arm.disabled": "未使能", "arm.busy": "运动中", "arm.alarm": "报警",
      "arm.locked": "停止未确认", "arm.lockedHelp": "检查机械臂，然后按“恢复”。", "arm.errorOnly": "控制器报告错误。",
      "arm.recover": "恢复", "arm.noFeedback": "未连接",
      "arm.stopped": "已停止", "arm.stoppedHelp": "按“下使能”恢复控制。",
      "arm.alarmHelp": "先排除报警，再按“清除报警”。", "arm.waitFeedback": "等待新的反馈。", "arm.hungHelp": "控制器死机：网线有连接，但没有 ARP 应答。请给控制器断电再上电，然后开始同步并按“恢复”。", "arm.cap": "速度上限 {cap}",
      "ctl.take": "获取控制权", "ctl.release": "释放",
      "ctl.console": "另一个页面正在使用", "ctl.other": "另一个客户端正在使用",
      "ctl.takeLabel": "获取{device}的控制权", "ctl.releaseLabel": "释放{device}",
      "arm.enable": "使能", "arm.disable": "下使能", "arm.clear": "清除报警",
      "arm.stop": "停止机械臂", "arm.home": "回原点…", "arm.homeConfirm": "请清空机械臂的运动路径。回原点会把 4 个关节都转到 0°。",
      "arm.alarmItem": "报警 {id}",
      "jog.title": "点动", "jog.step": "点动步长，mm，R 为度", "jog.units": "mm · R 为 °", "jog.key": "按键 {key}",
      "jog.move": "按点动步长移动 {label}",
      "move.title": "移动到位姿", "move.speed": "速度", "move.speedLabel": "速度，1 到 {cap}",
      "move.useActual": "使用当前值", "move.execute": "执行", "move.invalid": "请为 X、Y、Z 和 R 输入 4 个数字。",
      "kb.switch": "键盘点动", "kb.keys": "键盘点动按键", "kb.speedLabel": "键盘速度，1 到 {cap}", "kb.off": "已关闭：{reason}",
      "key.Q": "J4 +", "key.W": "伸出", "key.E": "J4 −", "key.R": "Z 上", "key.A": "J1 +", "key.S": "收回",
      "key.D": "J1 −", "key.F": "Z 下", "key.Z": "吸取", "key.X": "放下",
      "pair.reach": "伸出 / 收回", "pair.j1": "J1 + / −", "pair.z": "Z 上 / 下", "pair.j4": "J4 + / −", "pair.suction": "吸取 / 放下",
      "pose.actual": "实际位姿", "pose.joints": "关节角度", "fold.jog": "点动按钮",
      "pose.xy": "X/Y 位置", "pose.current": "当前位置", "pose.last": "最后位置", "pose.unknown": "无位置",
      "wrist.view": "腕部相机", "wrist.up": "机械臂 +X 朝上", "wrist.cup": "吸盘离表面 {mm} mm", "wrist.twin": "数字孪生",
      "vac.title": "吸盘", "vac.suck": "吸取", "vac.release": "放下",
      "vac.state.suck": "吸取中", "vac.state.blow": "吹气中", "vac.state.off": "已关闭",
      "vac.held": "已吸住", "vac.notHeld": "未吸住", "vac.label": "吸盘：{action}", "vac.pressure": "管路压力",
      "last": "上一条：{action} · {result}", "last.message": "上一条：{action} · {result} · {message}",
      "confirm": "确认", "cancel": "取消",
      "stage.stop": "停止位移台", "stage.connected": "已连接", "stage.disconnected": "Arduino 未连接",
      "stage.stepping": "细分", "stage.full": "整步", "stage.keys": "按键",
      "stage.steppingConfirm": "设为{mode}？这会清除全部 3 轴的零点和软限位。",
      "stage.zeroNone": "设零需要位移台标定文件和固件的设零支持。没有它们时，按住移动和步进仍可使用。",
      "axis.bottom": "底部轴 (Y)", "axis.top": "顶部轴 (X)", "axis.insert": "插入轴",
      "direction.up": "上", "direction.down": "下", "direction.left": "左", "direction.right": "右",
      "direction.in": "进", "direction.out": "出",
      "axis.idle": "空闲", "axis.moving": "运动中", "axis.cooldown": "冷却中",
      "axis.pulses": "{n} 脉冲", "axis.mm": "{mm} mm",
      "ref.homed": "已回零", "ref.zeroed": "零点已确认", "ref.homeRequired": "需要回零",
      "ref.zeroRequired": "需要设零", "ref.unavailable": "参考不可用",
      "axis.steps": "步数", "axis.speed": "脉冲/秒", "axis.speedUnit": "脉冲/秒",  "axis.unit": "脉冲",
      "axis.badCount": "请输入 1 到 {max} 的整数步数和 1 到 {speed} 的速度。",
      "axis.hold": "按住向{direction}", "axis.holdLabel": "按住使{axis}向{direction}移动",
      "kb.stage": "位移台键盘", "kb.axis": "{axis} − / +",
      "axis.home": "回零…", "axis.homeConfirm": "请清空行程。{axis}将移动到参考开关。",
      "axis.check": "检查参考", "axis.zero": "设零…", "axis.teach": "示教参考…",
      "axis.teachConfirm": "{axis}在安全零点吗？当前标记位置将替换摄像头参考。",
      "axis.offset": "标记偏移 {x}, {y} px", "axis.checkFailed": "参考检查失败：{error}",
      "stage.port": "串口", "stage.connect": "连接", "stage.noPorts": "未找到串口",
      "pose.title": "命名位姿", "pose.needRef": "使用命名位姿前，先让全部 3 轴回零或设零。",
      "axis.zeroConfirm": "把{axis}的当前位置设为零点。请先检查实际位置。",
      "named.title": "命名位置",
      "named.go": "{axis} → {name}",
      "log.title": "机械臂和位移台活动", "log.none": "暂无活动。", "log.page": "本页面",
      "out.accepted": "{device} {action}：已发送", "out.refused": "{device} {action}：被拒绝 · {error}",
      "out.unknown": "{device} {action}：结果未知。请检查设备。不会重试。",
      "out.stop": "{device} 停止：{outcome}",
      "res.confirmed": "已确认", "res.pending": "等待中", "res.unconfirmed": "未确认", "res.unknown": "未知",
      "act.enable": "使能", "act.disable": "下使能", "act.clear_alarm": "清除报警", "act.execute": "移动", "act.vacuum": "吸盘",
      "act.home": "回原点", "act.stage.home": "回零", "act.keyboard": "键盘", "act.keys": "键盘按键",
      "act.hold": "按住移动", "act.connect": "连接", "act.goto": "命名位置", "act.move": "步进", "act.pose": "命名位姿",
      "act.set_microstep": "细分", "act.teach_reference": "示教参考", "act.zero": "设零",
      "act.stop": "停止", "act.stop_sync": "停止", "act.release_hold": "松开按住", "act.keepalive": "刷新按住",
      "res.ok": "完成", "res.failed": "失败", "res.refused": "被拒绝",
      "cam.offline": "离线",
      "view.arm": "机械臂视图", "view.stage": "位移台视图", "view.camera2": "插入导轨", "view.camera4": "坩埚",
      "view.camera5": "腕部", "view.microscope": "显微镜", "view.camera1": "位移台", "view.thermal": "热像仪",

      "position.waiting": "等待编码器反馈",
      "fold.stage": "移动、限位和标定",
      "axis.speedLabel": "{axis}速度，圈/秒",
      "axis.step": "向{direction}移动",
      "axis.stepLabel": "{axis}按圈数向{direction}移动",
      "axis.badSpeed": "请输入 0.001 到 {speed} 圈/秒的速度。",
      "stage.needControl": "获取位移台控制权后可移动或设置限位。",
      "stage.encoderRequired": "需要编码器固件。仍可停止和连接串口。",
      "axis.rotations": "相对圈数",
      "axis.target": "目标圈数",
      "axis.badRotations": "请输入 0.001 到 10000 圈。",
      "axis.badTarget": "请输入标定范围内的目标。",
      "axis.reset": "位置归零",
      "axis.setLimit": "设当前位置为限位",
      "axis.clearUpper": "清除上限",
      "axis.clearLower": "清除下限",
      "axis.clearFault": "清除故障",
      "axis.calibrate": "自动标定",
      "axis.goto": "移到目标",
      "axis.calibrationHelp": "自动标定清除全部限位，依次移到下限、上限和中心。位置归零会清除全部限位。正位置可设为上限，负位置可设为下限。",
      "axis.limits": "限位 {lower} → {upper} 圈 · {calibration}",
      "axis.stale": "反馈过期",
      "axis.encoderState": "编码器 {encoder}",
      "axis.trackingLost": "位置跟踪丢失",
      "axis.recovery": "位置跟踪丢失后，清除故障会将该轴当前位置设为零，并清除上下限。要恢复绝对定位，请选择“{section}” → “{calibrate}”。",
      "axis.switches": "开关：{switches}",
      "axis.switchUpper": "上限",
      "axis.switchLower": "下限",
      "axis.switchBoth": "全部触发",
      "axis.switchUnknown": "未知",
      "axis.fault": "故障：{fault}",
      "axis.warning": "方向暂停次数：{count}{retry}{recommend}",
      "axis.retry": " · 重试中",
      "axis.recommend": " · 建议重新标定",
      "axis.cal.none": "未标定",
      "axis.cal.lower": "寻找下限",
      "axis.cal.upper": "寻找上限",
      "axis.cal.center": "移到中心",
      "axis.cal.done": "已标定",
      "axis.cal.cancelled": "标定已取消",
      "axis.cal.failed": "标定失败",
      "act.move_to_position": "移到目标",
      "act.reset_position": "位置归零",
      "act.set_limit": "设当前位置为限位",
      "act.clear_upper_limit": "清除上限",
      "act.clear_lower_limit": "清除下限",
      "act.clear_fault": "清除故障",
      "act.calibrate": "自动标定",
      "axis.maxSpeed": "最大 {speed} 圈/秒",
    },
  };

  Object.assign(logic, { vacuumView, pressureText, alarmRows });

  function workspace() {
    let api = null, rootNode = null, timer = null, eventsTimer = null, shown = false, refreshing = false;
    const data = { robot: null, stage: null, stagePosition: null, stageOperation: null, events: [], cap: null, kbCap: null, loaded: false };
    let targetTimer = null, removeLanguage, removeState;
    // on: this page armed the keyboard. seen: the service reported it on or arming since then.
    const kb = { on: false, seen: false, speed: null, held: new Set(), seq: 0, timer: null, pending: 0 };
    // on: the stage keyboard switch. active: this page's stage hold, 1 axis at a time.
    const sh = { on: false, active: null, timer: null };
    const model = {
      step: 2, speed: null, pose: { x: "", y: "", z: "", r: "" }, views: { arm: STATION_VIEWS.arm[0], stage: STATION_VIEWS.stage[0] },
      axis: {}, local: [], confirm: null, inflight: new Set(), describing: false,
      port: "", refView: {}, stageTarget: null, stopPresses: { robot: 0, stage: 0 }, messages: {},
    };
    let refs = {};

    const t = (key, vars) => api.t(key, vars);
    /** The label of one command in the activity text. A device can name an action its own way. */
    const actionName = (device, action) => {
      for (const key of ["act." + device + "." + action, "act." + action]) { const text = t(key); if (text !== key) return text; }
      return action;
    };
    const el = (tag, props, ...children) => api.el(tag, props, ...children);

    // Dismiss display text only. Device state and command admission stay unchanged.
    function messageView(key, className) {
      refs[key] = el("span", { class: "lc-message-text" });
      refs[key + "Clear"] = el("button", { type: "button", class: "lc-button lc-message-dismiss", text: t("message.clear"),
        onclick: () => { if (model.messages[key]) model.messages[key].dismissed = true; update(); } });
      return refs[key + "Box"] = el("div", { class: className + " lc-message-row", role: "status", hidden: true }, refs[key], refs[key + "Clear"]);
    }

    function messageHidden(key, message, identity = message) {
      const signature = message ? JSON.stringify(identity) : "";
      if (model.messages[key]?.signature !== signature) model.messages[key] = { signature, dismissed: false };
      return !message || model.messages[key]?.dismissed === true;
    }

    function updateMessage(key, text, identity = text, dismissible = true, collapsed = "") {
      const hidden = messageHidden(key, text, identity);
      const display = hidden && collapsed ? collapsed : text;
      if (refs[key].textContent !== display) refs[key].textContent = display;
      refs[key + "Box"].hidden = hidden && !collapsed;
      refs[key + "Clear"].hidden = !dismissible || hidden;
    }

    function commandMessage(key, device, command) {
      const result = command?.result;
      const text = result === "ok" ? "" : lastText(device, command);
      const uncertain = ["unknown", "unconfirmed"].includes(result);
      const failed = ["failed", "error", "refused", "rejected"].includes(result);
      refs[key].className = "lc-message-text" + (failed ? " mo-tone-bad" : "");
      updateMessage(key, text, command, failed || uncertain,
        uncertain ? lastText(device, { ...command, message: "" }) : "");
    }

    function note(src, level, message) {
      model.local.push({ ts: Date.now() / 1000, src, level, message, page: true });
      if (model.local.length > LOG_LIMIT) model.local.shift();
      renderLog();
    }

    /** One robot execute (jog or move). Sent once; never retried. */
    async function checked(path, body) {
      try {
        const result = await api.request(path, body, { accept: [409, 502], timeout: 8000 });
        if (result.outcome === "unknown") api.notify(t("out.unknown", { device: api.deviceName("robot"), action: actionName("robot", "execute") }), "error");
        return result.outcome ? result : { outcome: "refused", error: result.error };
      } catch (error) {
        if (error.status === 0) return { outcome: "unknown", error: error.message };
        return { outcome: "refused", error: error.message };
      }
    }

    async function send(device, action, params, key = action, path = null) {
      if (model.inflight.has(device + ":" + key)) return null;
      clearStageTarget();
      model.inflight.add(device + ":" + key);
      update();
      const presses = model.stopPresses[device];
      try {
        const result = path ? await checked(path, params) : await api.relay(device, action, params);
        const motion = key === "move" || key.startsWith("move-") || action === "calibrate";
        if (motion && result?.outcome !== "refused") stopAgain(device, presses);
        const vars = { device: api.deviceName(device), action: actionName(device, action), error: result?.error || "" };
        if (result?.outcome === "accepted") note(device, "info", t("out.accepted", vars));
        else if (result?.outcome === "refused") note(device, "warning", t("out.refused", vars));
        else note(device, "error", t("out.unknown", vars));
        return result;
      } finally {
        model.inflight.delete(device + ":" + key);
        refresh();
      }
    }

    /** A command can reach the console after a Stop that was pressed while it was in flight.
     * Then it can start after the Stop: stop the device once more. */
    function stopAgain(device, presses) {
      if (presses === undefined || model.stopPresses[device] === presses) return;
      api.stop(device).catch(() => {});
    }

    async function stopDevice(device) {
      if (device in model.stopPresses) model.stopPresses[device] += 1;
      clearStageTarget();
      if (device === "stage") holdEnd();
      // Stop arm also turns the service keyboard off; the switch follows at once.
      if (device === "robot" && kb.on) { kb.on = kb.seen = false; releaseKeys(); update(); }
      const result = await api.stop(device);
      const outcome = ["confirmed", "pending", "unconfirmed"].includes(result?.outcome) ? result.outcome : "unknown";
      note(device, outcome === "confirmed" ? "info" : "warning", t("out.stop", { device: api.deviceName(device), outcome: t("res." + outcome) }));
      refresh();
    }

    async function control(device) {
      if (device === "stage") clearStageTarget();
      try {
        if (api.owns(device)) await api.release(device);
        else await api.take(device);
      } catch (error) {
        api.notify(error.message, "warn");
      }
      refresh();
      if (device === "robot") describeRobot();
    }

    async function describeRobot() {
      if (model.describing || data.cap) return;
      model.describing = true;
      try {
        const description = await api.describe("robot");
        data.cap = speedCap(description);
        data.kbCap = keyboardCap(description);
        if (data.cap) model.speed = clampSpeed(model.speed || Math.min(10, data.cap), data.cap);
        if (data.kbCap) kb.speed = clampSpeed(kb.speed || Math.min(10, data.kbCap), data.kbCap);
      } catch { /* The robot may be offline. Try again on the next state. */ }
      finally { model.describing = false; }
      build();
    }

    async function refresh() {
      if (refreshing) { update(); return; }
      refreshing = true;
      try {
        const body = await api.request("state");
        data.robot = body.robot || null;
        data.stage = body.stage ? { ...body.stage, _receivedAt: Date.now() } : null;
        data.stagePosition = body.stage_position || null;
        data.stageOperation = body.stage_operation || null;
        data.microscope = body.microscope || null;
      } catch {
        data.robot = data.stage = { available: false, reason: "unreachable" };
        data.stagePosition = null;
        data.stageOperation = null;
        data.microscope = null;
      }
      refreshing = false;
      data.loaded = true;
      if (!data.cap && data.robot?.available) describeRobot();
      if (stageKey() !== refs.stageKey) buildStage();
      update();
    }

    async function refreshEvents() {
      try {
        const body = await api.consoleRequest("/api/console/events");
        data.events = Array.isArray(body.events) ? body.events : [];
      } catch { /* Keep the last list. */ }
      renderLog();
    }

    // An open confirmation takes the focus. Cancel, Esc and Confirm give it back to the button that opened it.
    function askConfirm(slot, text, run) {
      model.confirm = { slot, text, run, opener: root.document?.activeElement || null };
      renderConfirms();
      refs.confirms?.[slot]?.focus?.();
    }

    function closeConfirm() {
      const opener = model.confirm?.opener;
      model.confirm = null;
      renderConfirms();
      opener?.focus?.();
    }

    function renderConfirms() {
      for (const [slot, node] of Object.entries(refs.confirms || {})) {
        const item = model.confirm?.slot === slot ? model.confirm : null;
        if (!item) { node.replaceChildren(); node.hidden = true; node.removeAttribute("aria-label"); continue; }
        node.hidden = false;
        node.setAttribute("aria-label", item.text);
        node.replaceChildren(
          el("p", { text: item.text }),
          el("div", { class: "mo-grid2" },
            el("button", { type: "button", class: "mo-btn mo-danger", text: t("confirm"), onclick: () => { closeConfirm(); item.run(); } }),
            el("button", { type: "button", class: "mo-btn", text: t("cancel"), onclick: closeConfirm })));
      }
    }

    function confirmSlot(name) {
      const node = el("div", { class: "lc-confirm", role: "alertdialog", hidden: true, tabindex: "-1",
        onkeydown: event => { if (event.key === "Escape" && model.confirm?.slot === name) { event.preventDefault?.(); closeConfirm(); } } });
      refs.confirms[name] = node;
      return node;
    }

    /** Take control or Release. When another client holds the device, the button says so. */
    function controlButton(device) {
      const button = el("button", { type: "button", class: "mo-btn", onclick: () => control(device) });
      refs["ctl-" + device] = { button };
      return button;
    }

    function fold(title, ...content) {
      return el("details", { class: "mo-fold" }, el("summary", { text: title }), el("div", { class: "mo-fold-body" }, ...content));
    }

    // Arm station -----------------------------------------------------------

    function buildArm() {
      refs.armStatus = el("span", { class: "mo-state" });
      refs.armBadge = el("span", { class: "mo-badge", text: t("badge.demo"), hidden: true });
      refs.armStop = el("button", { type: "button", class: "mo-stop", text: t("arm.stop"), onclick: () => stopDevice("robot") });
      // One button follows the arm: Disable (no control needed) while the arm is enabled, moves or jogs; else Enable.
      refs.enable = el("button", { type: "button", class: "mo-btn", onclick: () => send("robot", model.armOn ? "disable" : "enable", {}) });
      refs.home = el("button", {
        type: "button", class: "mo-btn mo-primary", text: t("arm.home"),
        onclick: () => askConfirm("home", t("arm.homeConfirm"), () => send("robot", "home", {}, "move")),
      });
      refs.clear = el("button", { type: "button", class: "mo-btn", text: t("arm.clear"), onclick: () => send("robot", "clear_alarm", {}) });
      // The alarm note wins the eye: the alarm IDs, an unconfirmed stop and the button that clears them.
      refs.alarmTitle = el("p", { class: "mo-alarm-title" });
      refs.alarms = el("div", { class: "mo-alarm-items" });
      refs.alarmHelp = el("p", { hidden: true });
      refs.alarmDismiss = el("button", { type: "button", class: "lc-button lc-message-dismiss", text: t("message.clear"),
        onclick: () => { model.messages.alarm.dismissed = true; update(); } });
      refs.alarmNote = el("div", { class: "mo-alarm", role: "alert", hidden: true }, refs.alarmTitle, refs.alarms, refs.alarmHelp, el("div", { class: "mo-row" }, refs.clear, refs.alarmDismiss));
      messageView("armMessage", "mo-message");

      // Keyboard jog: the main arm control.
      refs.kbSwitch = el("button", { type: "button", role: "switch", class: "mo-switch", "aria-checked": "false", onclick: () => (kb.on ? disarm("user") : arm()) },
        el("span", { class: "mo-knob", "aria-hidden": "true" }), el("span", { text: t("kb.switch") }));
      refs.kbSpeed = el("input", {
        type: "range", min: "1", max: String(data.kbCap || 1), step: "1",
        "aria-label": t("kb.speedLabel", { cap: data.kbCap || 1 }),
        oninput: event => { kb.speed = clampSpeed(event.target.value, data.kbCap); update(); },
      });
      refs.kbSpeed.value = String(clampSpeed(kb.speed, data.kbCap));
      refs.kbSpeedText = el("span", { class: "mo-num-small" });
      refs.kbOff = el("p", { class: "mo-kb-off", role: "status" });
      refs.kbKeys = {};
      const cap = key => (refs.kbKeys[key] = el("kbd", { class: "mo-cap", title: t("key." + key) }, key));
      const kbBox = el("div", { class: "mo-kb" },
        el("div", { class: "mo-kb-head" }, refs.kbSwitch,
          el("label", { class: "mo-speed" }, el("span", { text: t("move.speed") }), refs.kbSpeed, refs.kbSpeedText)),
        refs.kbOff,
        el("div", { class: "mo-keyboard", role: "group", "aria-label": t("kb.keys") },
          ...KEY_PAIRS.map(([a, b, label]) => el("span", { class: "mo-pair" }, cap(a), cap(b), el("span", { text: t(label) })))));

      // Readout: pose, joints and suction.
      refs.pose = AXES.map(() => el("b", { class: "mo-num" }));
      refs.armXYState = el("span", { class: "mo-xy-state" });
      // Wrist camera with the arm X/Y grid from the twin, in place of an X/Y plot.
      refs.wristSlot = el("div", { class: "mo-wrist", role: "img", "aria-label": t("wrist.view") });
      refs.wristUp = el("button", { type: "button", role: "switch", class: "mo-switch mo-small", "aria-checked": "false",
        onclick: () => { model.armUp = !model.armUp; drawWrist(); } },
        el("span", { class: "mo-knob", "aria-hidden": "true" }), el("span", { text: t("wrist.up") }));
      refs.wristTwin = el("span", { class: "mo-wrist-twin", text: t("wrist.twin"), hidden: true });
      refs.wristCup = el("b", { class: "mo-wrist-cup", role: "status", hidden: true });
      const poseReading = (axis, i) => el("div", { class: "mo-reading" }, el("span", { text: axis.toUpperCase() }),
        el("span", { class: "mo-pose-value" }, refs.pose[i], el("span", { class: "mo-unit", text: axis === "r" ? "°" : "mm" })));
      refs.joints = [0, 1, 2, 3].map(() => el("b", { class: "mo-num-small mo-deg" }));
      refs.vacState = el("span", { class: "mo-vac-state" });
      // The grip switch is not installed yet. Held shows when the robot service reports it.
      refs.vacHeld = el("span", { class: "mo-vac-held", hidden: true });
      refs.vacPressure = el("b", { class: "mo-num-small" });
      refs.vac = Object.fromEntries(["suck", "release"].map(operation => [operation,
        el("button", { type: "button", class: "mo-btn", text: t("vac." + operation), "aria-label": t("vac.label", { action: t("vac." + operation) }),
          onclick: () => send("robot", "vacuum", { operation }, "vacuum") })]));
      const readout = el("div", { class: "mo-readout" },
        el("div", { class: "mo-arm-position", role: "group", "aria-label": t("pose.actual") },
          el("div", { class: "mo-xy-heading" }, el("span", { text: t("pose.xy") }), refs.armXYState),
          el("div", { class: "mo-pose" }, ...AXES.slice(0, 2).map(poseReading)),
          refs.wristSlot, el("div", { class: "mo-wrist-row" }, refs.wristUp, refs.wristTwin, refs.wristCup),
          el("div", { class: "mo-pose mo-zr-readings" }, poseReading("z", 2), poseReading("r", 3))),
        el("div", { class: "mo-joints", role: "group", "aria-label": t("pose.joints") },
          ...refs.joints.map((node, i) => el("div", { class: "mo-reading" }, el("span", { text: "J" + (i + 1) }), node))),
        el("div", { class: "mo-vac" }, el("span", { class: "mo-label", text: t("vac.title") }), refs.vacState, refs.vacHeld,
          el("span", { class: "mo-vac-pressure", title: t("vac.pressure"), "aria-label": t("vac.pressure") },
            refs.vacPressure, el("span", { class: "mo-unit", text: "hPa" }))),
        el("div", { class: "mo-grid2" }, refs.vac.suck, refs.vac.release));

      // Jog buttons: rarely used, so folded.
      refs.jog = {};
      refs.jogHints = [];
      const jogButton = item => {
        const key = JOG_KEYS[item.id];
        const hint = key ? el("kbd", { class: "mo-kcap mo-hint", text: key, title: t("jog.key", { key }), hidden: true }) : null;
        const button = el("button", { type: "button", class: "mo-jog", "aria-label": t("jog.move", { label: item.label }), onclick: () => jog(item) },
          el("span", { text: item.label }), hint);
        if (hint) refs.jogHints.push(hint);
        refs.jog[item.id] = button;
        return button;
      };
      const pad = el("div", { class: "mo-pad" },
        el("span"), jogButton(JOG[0]), el("span"),
        jogButton(JOG[1]), el("span", { class: "mo-pad-mid", text: "XY" }), jogButton(JOG[2]),
        el("span"), jogButton(JOG[3]), el("span"));
      const side = el("div", { class: "mo-zr" }, ...JOG.slice(4).map(jogButton));
      refs.steps = STEPS.map(step => el("button", {
        type: "button", role: "radio", class: "mo-seg-btn", text: String(step),
        onclick: () => { model.step = step; update(); },
      }));
      const jogFold = fold(t("fold.jog"),
        el("div", { class: "mo-jogrow" }, pad, side),
        el("div", { class: "mo-seg-row" },
          el("div", { class: "mo-seg", role: "radiogroup", "aria-label": t("jog.step") }, ...refs.steps),
          el("span", { class: "mo-muted", text: t("jog.units") })));

      // Move to a pose: rarely used, so folded.
      refs.inputs = {};
      const units = { x: "X mm", y: "Y mm", z: "Z mm", r: "R °" };
      const fields = AXES.map(axis => {
        const input = el("input", { type: "text", inputmode: "decimal", class: "mo-input", autocomplete: "off", oninput: event => { model.pose[axis] = event.target.value; } });
        input.value = model.pose[axis];
        refs.inputs[axis] = input;
        return el("label", { class: "mo-field" }, units[axis], input);
      });
      refs.speed = el("input", {
        type: "range", min: "1", max: String(data.cap || 1), step: "1",
        "aria-label": t("move.speedLabel", { cap: data.cap || 1 }),
        oninput: event => { model.speed = clampSpeed(event.target.value, data.cap); update(); },
      });
      refs.speed.value = String(clampSpeed(model.speed, data.cap));
      refs.speedText = el("span", { class: "mo-num-small" });
      refs.useActual = el("button", { type: "button", class: "mo-btn", text: t("move.useActual"), onclick: useActual });
      refs.execute = el("button", { type: "button", class: "mo-btn mo-primary", text: t("move.execute"), onclick: executePose });
      const moveFold = fold(t("move.title"),
        el("div", { class: "mo-fields" }, ...fields),
        el("label", { class: "mo-speed" }, el("span", { text: t("move.speed") }), refs.speed, refs.speedText),
        el("div", { class: "mo-grid2" }, refs.useActual, refs.execute));

      messageView("armLast", "mo-muted mo-last");

      return el("section", { class: "mo-station mo-station-arm", "aria-labelledby": "mo-arm-title" },
        el("div", { class: "mo-body" },
          el("div", { class: "mo-head" },
            el("h2", { id: "mo-arm-title", text: t("arm.title") }), refs.armStatus, refs.armBadge,
            el("span", { class: "mo-actions" }, refs.enable, refs.home, controlButton("robot"), refs.armStop)),
          refs.alarmNote, confirmSlot("home"),
          el("div", { class: "mo-armbody" },
            el("div", { class: "mo-arm-visual" }, buildView("arm"), kbBox), readout),
          el("div", { class: "mo-folds" }, jogFold, moveFold),
          refs.armMessageBox, refs.armLastBox));
    }

    function jog(item) {
      if (!jogTarget(actualPose(data.robot), item.axis, item.sign, model.step)) return;
      send("robot", "jog " + item.label, { axis: item.axis, direction: item.sign, step: model.step, speed: clampSpeed(model.speed, data.cap) }, "move", "jog");
    }

    // Keyboard jog ----------------------------------------------------------

    function focused() {
      const doc = root.document;
      return shown && (!doc || ((doc.visibilityState || "visible") === "visible" && (typeof doc.hasFocus !== "function" || doc.hasFocus())));
    }

    /** Arm the keyboard through the relay with this page's control. */
    async function arm() {
      if (kb.on || !api.owns("robot") || !data.kbCap) return;
      releaseKeys();
      kb.on = true;
      kb.seen = false;
      // A new disarm reason after this arm means the service turned keys off before the page saw them on.
      kb.reasonAtArm = data.robot?.keyboard_disarm_reason ?? null;
      const result = await send("robot", "keyboard", { enabled: true, seq: ++kb.seq, speed: clampSpeed(kb.speed, data.kbCap) }, "keyboard");
      if (result?.outcome !== "accepted" && kb.on) { kb.on = false; releaseKeys(); update(); }
    }

    /** Release every key, then disarm once. Without control the service already turned keys off. */
    function disarm(reason) {
      releaseKeys();
      if (!kb.on) return;
      kb.on = kb.seen = false;
      if (api.owns("robot")) send("robot", "keyboard", { enabled: false, seq: ++kb.seq, reason }, "keyboard-off");
      update();
    }

    /** Send the held set once. The robot service validates it and never retries. */
    async function sendKeys() {
      kb.pending++;
      let result = null;
      try { result = await api.request("keys", { seq: ++kb.seq, held: [...kb.held] }, { accept: [409, 502], timeout: 2000, socket: true }); }
      catch (error) { result = { outcome: error.status === 0 ? "unknown" : "refused", error: error.message }; }
      finally { kb.pending--; }
      if (result?.outcome !== "accepted" && kb.held.size) {
        note("robot", "warning", t(result?.outcome === "unknown" ? "out.unknown" : "out.refused", { device: api.deviceName("robot"), action: actionName("robot", "keys"), error: result?.error || "" }));
        releaseKeys();
      }
    }

    function releaseKeys() {
      if (kb.timer) clearInterval(kb.timer);
      kb.timer = null;
      if (!kb.held.size) return;
      kb.held.clear();
      sendKeys();
      renderKeys();
    }

    function keysChanged() {
      sendKeys();
      if (!kb.held.size && kb.timer) { clearInterval(kb.timer); kb.timer = null; }
      if (kb.held.size && !kb.timer) {
        kb.timer = setInterval(() => {
          if (!focused()) disarm("focus");
          else if (kb.pending < 2) sendKeys();
        }, KEYS_MS);
      }
      renderKeys();
    }

    function onKeyDown(event) {
      if (event.ctrlKey || event.metaKey || event.altKey || /^(Meta|Control|Alt|OS)/.test(String(event.code || event.key || ""))) {
        // A browser can drop the key-up of a held key while a shortcut modifier is down.
        if (kb.held.size || sh.active) { disarm("modifier"); stageOff(); }
        return;
      }
      const key = kb.on ? jogKey(event) : null;
      const stage = sh.on ? holdKey(event) : null;
      const tag = String(event.target?.tagName || "").toUpperCase();
      if ((!key && !stage) || tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return;
      event.preventDefault?.();
      if (event.repeat || !focused()) return;
      if (key && !kb.held.has(key) && api.owns("robot")) {
        clearStageTarget();
        kb.held.add(key);
        keysChanged();
      }
      if (stage) holdStart(stage.motor, stage.direction, stage.key);
    }

    function onKeyUp(event) {
      const key = jogKey(event);
      if (key && kb.held.delete(key)) keysChanged();
      const stage = holdKey(event);
      if (stage && sh.active?.source === stage.key) holdEnd();
    }

    function renderKeys() {
      for (const [key, node] of Object.entries(refs.kbKeys || {})) node.className = "mo-cap" + (kb.held.has(key) ? " mo-on" : "");
    }

    function updateKeyboard(robot, ready) {
      if (kb.on && !api.owns("robot")) { kb.on = kb.seen = false; releaseKeys(); }
      if (kb.on && robot && (robot.keyboard_enabled || robot.keyboard_arming)) kb.seen = true;
      // The service turned keys off (Stop, a button command, an alarm): follow it.
      else if (kb.on && robot && !model.inflight.has("robot:keyboard")
        && (kb.seen || (typeof robot.keyboard_disarm_reason === "string" && robot.keyboard_disarm_reason !== kb.reasonAtArm))) { kb.on = kb.seen = false; releaseKeys(); }
      refs.kbSwitch.setAttribute("aria-checked", kb.on ? "true" : "false");
      refs.kbSwitch.className = "mo-switch" + (kb.on ? " mo-on" : "");
      refs.kbSwitch.disabled = !kb.on && !(ready && robot.enabled === true && !robot.busy && data.kbCap && !model.inflight.has("robot:keyboard-off"));
      refs.kbSpeed.disabled = kb.on || !data.kbCap;
      refs.kbSpeedText.textContent = data.kbCap ? `${clampSpeed(kb.speed, data.kbCap)} / ${data.kbCap}` : "—";
      // The robot service says why it turned keys off (for example, late key updates).
      const reason = !kb.on && typeof robot?.keyboard_disarm_reason === "string" ? robot.keyboard_disarm_reason : "";
      refs.kbOff.textContent = reason ? t("kb.off", { reason }) : "";
      refs.kbOff.hidden = !reason;
      for (const hint of refs.jogHints || []) hint.hidden = !kb.on;
      renderKeys();
    }

    // Stage hold ------------------------------------------------------------

    /** Start 1 stage hold. The console sends hold and keepalive while this page refreshes it. */
    function holdStart(motor, direction, source) {
      if (sh.active || !api.owns("stage") || !focused()) return;
      const status = data.stage?.motors?.find(item => item.id === motor);
      if (!status?.motion_ready || !encoderFresh(data.stage, status)) return;
      const limit = stageSpeedLimit(data.stage, status);
      const speed = parseRotation(model.axis[motor]?.speed, data.stage?.limits?.min_speed || 0.001, limit);
      if (!speed) { api.notify(t("axis.badSpeed", { speed: limit }), "warn"); return; }
      clearStageTarget();
      const item = { id: holdId(), motor, direction, speed, source, pending: 0 };
      sh.active = item;
      sendHold(item);
      sh.timer = setInterval(() => {
        if (!focused()) stageOff();
        else if (item.pending < 2) sendHold(item);
      }, HOLD_MS);
      renderHold();
    }

    /** Send the hold once. The first send starts it and each later send refreshes it. Never retried. */
    async function sendHold(item) {
      item.pending++;
      let result = null;
      const body = { id: item.id, motor: item.motor, direction: item.direction, speed: item.speed };
      try { result = await api.request("stage/hold", body, { accept: [409, 502], timeout: 2000, socket: true }); }
      catch (error) { result = { outcome: error.status === 0 ? "unknown" : "refused", error: error.message }; }
      finally { item.pending--; }
      if (result?.outcome !== "accepted" && sh.active === item) {
        note("stage", "warning", t(result?.outcome === "unknown" ? "out.unknown" : "out.refused", { device: api.deviceName("stage"), action: actionName("stage", "hold"), error: result?.error || "" }));
        holdEnd();
      }
    }

    /** End this page's hold once. If the release is lost, the console stops the hold after 0.5 s. */
    function holdEnd() {
      if (sh.timer) clearInterval(sh.timer);
      sh.timer = null;
      const item = sh.active;
      if (!item) return;
      sh.active = null;
      api.request("stage/release", { id: item.id }, { timeout: 2000, socket: true }).catch(() => {});
      renderHold();
    }

    function buttonUp() {
      if (sh.active?.source === "button") holdEnd();
    }

    /** End the hold and turn the stage keyboard off. */
    function stageOff() {
      sh.on = false;
      holdEnd();
      renderHold();
    }

    function renderHold() {
      if (refs.stageKb) {
        refs.stageKb.setAttribute("aria-checked", sh.on ? "true" : "false");
        refs.stageKb.className = "mo-switch mo-small" + (sh.on ? " mo-on" : "");
      }
      for (const [key, node] of Object.entries(refs.holdKeys || {})) node.className = "mo-kcap" + (sh.active?.source === key ? " mo-on" : "");
      for (const [id, row] of Object.entries(refs.axes || {})) {
        for (const [direction, node] of [["ccw", row.holdMinus], ["cw", row.holdPlus]]) {
          const on = sh.active?.motor === id && sh.active.direction === direction;
          node.className = "mo-hold" + (on ? " mo-on" : "");
          node.setAttribute("aria-pressed", on ? "true" : "false");
        }
      }
    }

    function useActual() {
      const pose = actualPose(data.robot);
      if (!pose) return;
      AXES.forEach((axis, i) => { model.pose[axis] = pose[i].toFixed(3); refs.inputs[axis].value = model.pose[axis]; });
    }

    function executePose() {
      const target = parsePose(model.pose);
      if (!target) { api.notify(t("move.invalid"), "warn"); return; }
      send("robot", "execute", { targets: target, speed: clampSpeed(model.speed, data.cap) }, "move", "move");
    }

    // Station views -------------------------------------------------------
    // Each station frame shows 1 live view. Its tabs inside the frame pick the view.

    function viewTile(view) {
      const factory = root.LabCameras && typeof root.LabCameras.tile === "function" ? root.LabCameras.tile : null;
      let node = null;
      if (factory) {
        try { node = factory(view, { api, large: true }); } catch { node = null; }
      }
      return node || el("div", { class: "mo-cam-off", role: "img", "aria-label": t("view." + view) + ", " + t("cam.offline") },
        el("span", { class: "mo-cam-badge", text: t("cam.offline") }));
    }

    function buildView(station) {
      const slot = el("div", { class: "mo-view-media" });
      const tabs = el("div", { class: "mo-tabs", role: "group", "aria-label": t("view." + station) });
      refs.viewTabs[station] = STATION_VIEWS[station].map(view => {
        const button = el("button", { type: "button", class: "mo-tab", text: t("view." + view), "aria-pressed": "false", onclick: () => pickView(station, view) });
        tabs.append(button);
        return [view, button];
      });
      refs.views[station] = slot;
      return el("div", { class: "mo-view mo-view-" + station }, slot, tabs);
    }

    function dropTile(station) {
      const node = refs.tiles?.[station];
      if (node) { try { node.labCameras?.stop?.(); } catch { /* The camera engine stops a detached tile. */ } }
      if (refs.tiles) delete refs.tiles[station];
    }

    function dropTiles() {
      for (const station of Object.keys(refs.tiles || {})) dropTile(station);
    }

    function renderView(station) {
      const slot = refs.views?.[station];
      if (!slot) return;
      dropTile(station);
      const node = viewTile(model.views[station]);
      refs.tiles[station] = node;
      slot.replaceChildren(node);
      if (station === "stage") {
        const maps = root.LabStageMap;
        refs.scope = model.views.stage === "microscope" && maps?.overlay && node.labCameras?.stage
          ? maps.overlay(node.labCameras.stage, { t, onPick: target => chooseTarget(target, ["x", "y"]) }) : null;
        drawStageView();
      }
      for (const [view, button] of refs.viewTabs[station] || []) {
        const on = view === model.views[station];
        button.setAttribute("aria-pressed", on ? "true" : "false");
        button.className = "mo-tab" + (on ? " mo-on" : "");
      }
    }

    function renderCameras() {
      renderView("arm");
      renderView("stage");
      renderWrist();
    }

    // Wrist camera --------------------------------------------------------------------

    function renderWrist() {
      if (!refs.wristSlot) return;
      dropTile("wrist");
      const node = viewTile("camera5");
      refs.tiles.wrist = node;
      refs.wristSlot.replaceChildren(node);
      refs.wrist = root.LabArmView?.overlay && node.labCameras?.stage ? root.LabArmView.overlay(node.labCameras.stage, { t }) : null;
      drawWrist();
    }

    /** Ask for the twin overlay when the pose changes, at most 1 request at a time. */
    async function fetchWrist(pose) {
      if (!refs.wrist || model.wristBusy || !pose) return;
      const live = Boolean(refs.tiles?.wrist?.labCameras?.frame?.());
      const key = pose.slice(0, 4).map(value => Math.round(value * 2) / 2).join(",") + (live ? "" : ",render");
      if (key === model.wristKey && Date.now() - (model.wristAt || 0) < 10000) return;
      model.wristBusy = true;
      try {
        data.wrist = await api.request("wrist" + (live ? "" : "?render=1"));
        model.wristKey = key;
      } catch { data.wrist = null; model.wristKey = null; }
      finally { model.wristBusy = false; model.wristAt = Date.now(); }
      drawWrist();
    }

    function wristView() {
      const wrist = data.wrist?.available ? data.wrist : null;
      if (!wrist) return null;
      const live = Boolean(refs.tiles?.wrist?.labCameras?.frame?.());
      return {
        aspect: wrist.aspect, grid: wrist.grid, cup: wrist.cup, stale: !model.wristCurrent,
        up: model.armUp && typeof wrist.up_deg === "number" ? wrist.up_deg : 0,
        render: live ? null : wrist.render || null,
      };
    }

    function drawWrist() {
      if (refs.wristUp) {
        refs.wristUp.setAttribute("aria-checked", model.armUp ? "true" : "false");
        refs.wristUp.className = "mo-switch mo-small" + (model.armUp ? " mo-on" : "");
      }
      const view = wristView();
      refs.wrist?.update(view);
      if (refs.wristCup) {
        const cup = refs.wrist ? view?.cup : null;
        refs.wristCup.hidden = !cup;
        refs.wristCup.textContent = cup ? t("wrist.cup", { mm: cup.height_mm.toFixed(1) }) : "";
        refs.wristCup.setAttribute("data-stale", String(Boolean(view?.stale)));
        refs.wristTwin.hidden = !(refs.wrist && view?.render);
      }
    }

    function pickView(station, view) {
      if (model.views[station] === view) return;
      model.views[station] = view;
      renderView(station);
    }

    // Stage column ----------------------------------------------------------

    function stageKey() {
      return JSON.stringify((data.stage?.motors || []).map(motor => motor.id));
    }

    function buildStage() {
      refs.stageKey = stageKey();
      if (!refs.stageBody) return;
      const stage = data.stage?.available ? data.stage : null;
      refs.axes = {};
      refs.holdKeys = {};
      const rows = [], setup = [];
      for (const motor of stage?.motors || []) {
        const id = motor.id, axis = t("axis." + id);
        const directionLabel = direction => t("direction." + STAGE_DIRECTIONS[id][direction]);
        const directions = id === "top" ? ["cw", "ccw"] : ["ccw", "cw"];
        model.axis[id] ||= { rotations: String(stage?.defaults?.rotations || 0.25), speed: String(stage?.defaults?.speed || 0.25), target: "" };
        const row = refs.axes[id] = {};
        const input = (field, label) => {
          const node = el("input", { type: "text", inputmode: "decimal", class: "mo-input mo-narrow", autocomplete: "off", "aria-label": label,
            oninput: event => { model.axis[id][field] = event.target.value; } });
          node.value = model.axis[id][field];
          row[field + "Input"] = node;
          return node;
        };
        const speedValue = () => {
          const live = data.stage?.motors?.find(item => item.id === id);
          const maximum = stageSpeedLimit(data.stage, live);
          const speed = parseRotation(model.axis[id].speed, data.stage?.limits?.min_speed || 0.001, maximum);
          if (speed === null) api.notify(t("axis.badSpeed", { speed: maximum }), "warn");
          return speed;
        };
        const move = direction => () => {
          const rotations = parseRotation(model.axis[id].rotations, data.stage?.limits?.min_rotations || 0.001, data.stage?.limits?.rotations || 10000);
          const speed = speedValue();
          if (rotations === null) { api.notify(t("axis.badRotations"), "warn"); return; }
          if (speed !== null) send("stage", "move", { motor: id, direction, speed, rotations }, "move-" + id);
        };
        const button = (key, action, run) => el("button", { type: "button", class: "mo-btn", text: t(key),
          "aria-label": axis + ": " + t(key), onclick: run || (() => send("stage", action, { motor: id }, "ref-" + id)) });
        row.state = el("span", { class: "mo-axstate" });
        row.num = el("b", { class: "mo-num" });
        row.unit = el("span", { class: "mo-unit", text: "rot" });
        row.value = el("span", { class: "mo-axval" }, row.num, row.unit);
        row.telemetry = el("p", { class: "mo-encoder-status", role: "status" });
        row.warning = el("p", { class: "mo-encoder-warning", role: "status", hidden: true });
        row.limits = el("p", { class: "mo-encoder-limits" });
        row.minus = el("button", { type: "button", class: "mo-btn", text: t("axis.step", { direction: directionLabel("ccw") }),
          "aria-label": t("axis.stepLabel", { axis, direction: directionLabel("ccw") }), onclick: move("ccw") });
        row.plus = el("button", { type: "button", class: "mo-btn", text: t("axis.step", { direction: directionLabel("cw") }),
          "aria-label": t("axis.stepLabel", { axis, direction: directionLabel("cw") }), onclick: move("cw") });
        const holdButton = direction => el("button", { type: "button", class: "mo-hold", text: t("axis.hold", { direction: directionLabel(direction) }),
          "aria-label": t("axis.holdLabel", { axis, direction: directionLabel(direction) }),
          onpointerdown: event => {
            if (event.button) return;
            event.preventDefault?.();
            try { (event.currentTarget || event.target)?.setPointerCapture?.(event.pointerId); } catch { /* Window pointerup ends the hold. */ }
            holdStart(id, direction, "button");
          },
          onpointerup: buttonUp, onpointercancel: buttonUp, onlostpointercapture: buttonUp,
          oncontextmenu: event => event.preventDefault?.(),
        });
        row.holdMinus = holdButton("ccw");
        row.holdPlus = holdButton("cw");
        row.reset = button("axis.reset", "reset_position");
        row.setLimit = button("axis.setLimit", "set_limit");
        row.clearUpper = button("axis.clearUpper", "clear_upper_limit");
        row.clearLower = button("axis.clearLower", "clear_lower_limit");
        row.clearFault = button("axis.clearFault", "clear_fault");
        row.clearFault.className += " mo-clear-fault";
        row.calibrate = button("axis.calibrate", "calibrate", () => {
          const speed = speedValue();
          if (speed !== null) send("stage", "calibrate", { motor: id, speed }, "ref-" + id);
        });
        for (const node of [row.calibrate, row.reset, row.setLimit]) node.setAttribute("title", t("axis.calibrationHelp"));
        row.goto = button("axis.goto", "move_to_position", () => {
          const live = data.stage?.motors?.find(item => item.id === id);
          const position = parseRotation(model.axis[id].target, live?.lower_limit_rotations, live?.upper_limit_rotations);
          const speed = speedValue();
          if (position === null) { api.notify(t("axis.badTarget"), "warn"); return; }
          if (speed !== null) send("stage", "move_to_position", { motor: id, position, speed }, "move-" + id);
        });
        row.stop = el("button", { type: "button", class: "mo-stop", text: t("act.stop"), "aria-label": axis + ": " + t("act.stop"), onclick: () => stopDevice("stage") });
        const keys = STAGE_KEYS.find(([, , motor]) => motor === id);
        rows.push(el("div", { class: "mo-encoder-axis", role: "group", "aria-label": axis },
          el("div", { class: "mo-axis" }, el("span", { class: "mo-axname" }, el("b", { text: axis }), row.state),
            row.value, ...directions.map(direction => direction === "ccw" ? row.holdMinus : row.holdPlus),
            el("label", { class: "mo-axspeed" }, input("speed", t("axis.speedLabel", { axis })), el("span", { text: "rot/s" })),
            el("div", { class: "mo-axactions" }, row.clearFault,
              keys ? el("span", { class: "mo-axkeys", "aria-hidden": "true" }, ...directions.map(direction => {
              const key = keys[direction === "ccw" ? 0 : 1];
              return refs.holdKeys[key] = el("kbd", { class: "mo-kcap", text: key, title: directionLabel(direction) });
            })) : "")),
          row.telemetry, row.warning));
        setup.push(el("div", { class: "mo-encoder-setup", role: "group", "aria-label": axis + ": " + t("fold.stage") },
          el("div", { class: "mo-row" }, el("b", { class: "mo-label", text: axis }), row.stop),
          el("div", { class: "mo-row" },
            el("label", { class: "mo-inline" }, t("axis.rotations"), input("rotations", axis + ": " + t("axis.rotations"))),
            ...directions.map(direction => direction === "ccw" ? row.minus : row.plus)),
          el("div", { class: "mo-row" },
            el("label", { class: "mo-inline" }, t("axis.target"), input("target", axis + ": " + t("axis.target"))), row.goto),
          row.limits,
          el("div", { class: "mo-row" }, row.calibrate, row.reset, row.setLimit, row.clearUpper, row.clearLower)));
      }
      refs.stageKb = el("button", {
        type: "button", role: "switch", class: "mo-switch mo-small", "aria-label": t("kb.stage"), "aria-checked": "false",
        onclick: () => { if (sh.on) stageOff(); else if (api.owns("stage")) { sh.on = true; renderHold(); } },
      }, el("span", { class: "mo-knob", "aria-hidden": "true" }), el("span", { text: t("stage.keys") }));
      refs.zeroNote = el("p", { class: "mo-reason", hidden: true, text: t("stage.encoderRequired") });
      refs.recoveryNote = el("p", { class: "mo-encoder-warning", role: "status", hidden: true,
        text: t("axis.recovery", { section: t("fold.stage"), calibrate: t("axis.calibrate") }) });
      refs.setupNeed = el("p", { class: "mo-reason", hidden: true, text: t("stage.needControl") });
      refs.stageBody.replaceChildren(refs.zeroNote, ...rows, refs.recoveryNote);
      refs.namedBlock.hidden = true;
      refs.namedBlock.replaceChildren();
      refs.poseBlock.hidden = true;
      refs.poseBlock.replaceChildren();
      refs.stageFoot.replaceChildren(refs.stageKb, refs.stageFoldEl);
      refs.stageFold.replaceChildren(refs.setupNeed, ...setup);
    }

    function buildStageCard() {
      refs.stageStatus = el("span", { class: "mo-state" });
      refs.stageBadge = el("span", { class: "mo-badge", text: t("badge.demo"), hidden: true });
      refs.stageStop = el("button", { type: "button", class: "mo-stop", text: t("stage.stop"), onclick: () => stopDevice("stage") });
      refs.stageBody = el("div", { class: "mo-axes" });
      refs.stageFoot = el("div", { class: "mo-stagefoot" });
      refs.stageFold = el("div", { class: "mo-fold-body" });
      refs.stageFoldEl = el("details", { class: "mo-fold" }, el("summary", { text: t("fold.stage") }), refs.stageFold);
      refs.namedBlock = el("div", { class: "mo-named", hidden: true });
      refs.portSelect = el("select", { class: "mo-input", "aria-label": t("stage.port"), onchange: event => { model.port = event.target.value; } });
      refs.connect = el("button", { type: "button", class: "mo-btn mo-primary", text: t("stage.connect"), onclick: () => send("stage", "connect", { port: model.port }) });
      refs.connectRow = el("div", { class: "mo-row mo-connect", hidden: true }, el("label", { class: "mo-inline" }, t("stage.port"), refs.portSelect), refs.connect);
      messageView("stageLast", "mo-last");
      messageView("stageFault", "mo-tone-bad");
      refs.poseBlock = el("div", { class: "mo-named", hidden: true });
      const card = el("section", { class: "mo-station mo-station-stage", "aria-labelledby": "mo-stage-title" },
        buildView("stage"),
        el("div", { class: "mo-body" },
          el("div", { class: "mo-head" },
            el("h2", { id: "mo-stage-title", text: t("stage.title") }), refs.stageStatus, refs.stageBadge,
            el("span", { class: "mo-actions" }, controlButton("stage"), refs.stageStop)),
          refs.connectRow, refs.stageBody, refs.stageFoot, confirmSlot("stage"), refs.namedBlock, refs.poseBlock,
          refs.stageFaultBox, refs.stageLastBox));
      buildStage();
      return card;
    }

    // Activity --------------------------------------------------------------

    function renderLog() {
      if (!refs.log) return;
      const rows = activityRows(data.events, model.local);
      refs.log.replaceChildren(...(rows.length ? rows.map(row => el("div", { class: "lc-event level-" + row.level },
        el("span", { class: "lc-mono", text: clock(row.ts) }),
        el("span", { class: "lc-event-src", text: api.deviceName(row.src) + (row.page ? " · " + t("log.page") : "") }),
        el("span", { class: "mo-msg", text: row.message }))) : [el("p", { class: "mo-muted", text: t("log.none") })]));
    }

    // Whole workspace -------------------------------------------------------

    function targetAxes() { return stagePosition(data.stagePosition || encoderPosition(data.stage)); }
    function targetBounds(axes, names) { return JSON.stringify(names.map(name => [name, axes[name]?.range])); }
    function canSelectTarget(names, axes = targetAxes()) {
      return api.owns("stage") && !sh.active
        && ![...model.inflight].some(key => key.startsWith("stage:")) && data.stageOperation?.status !== "moving"
        && stageTargetReady(data.stage, axes, names);
    }

    function clearStageTarget() {
      if (targetTimer) clearTimeout(targetTimer);
      targetTimer = null;
      model.stageTarget = null;
      renderStageTarget();
    }

    function targetTimeout(item, delay) {
      if (targetTimer) clearTimeout(targetTimer);
      targetTimer = setTimeout(() => { if (model.stageTarget === item) clearStageTarget(); }, delay);
    }

    function selectStageTarget(kind, event) {
      const axes = targetAxes();
      const target = stageTargetAt(axes, kind, plotContentBox(refs.stagePosition.insertMap), event.clientX, event.clientY);
      if (!target) return;
      event.preventDefault?.();
      chooseTarget(target, ["insert"], axes);
    }

    /** A pending target from the insert bar, the microscope view or the search map. X and Y keep to their limits. */
    function chooseTarget(picked, names, axes = targetAxes()) {
      if (!canSelectTarget(names, axes) || ["sending", "moving"].includes(model.stageTarget?.status)) return;
      const target = {};
      for (const name of names) {
        const { min, max } = axes[name].range, value = picked?.[name];
        if (!Number.isFinite(value)) return;
        target[name] = Math.max(min, Math.min(max, value));
      }
      const item = { target, status: "pending", bounds: targetBounds(axes, names), stopEpoch: data.stage?.stop_epoch,
        previousOperationId: data.stageOperation?.id, expiresAt: Date.now() + TARGET_MS };
      model.stageTarget = item;
      targetTimeout(item, TARGET_MS);
      renderStageTarget();
    }

    function validStageTarget(item) {
      const names = Object.keys(item.target), axes = targetAxes();
      return Date.now() < item.expiresAt && item.stopEpoch === data.stage?.stop_epoch
        && item.bounds === targetBounds(axes, names) && canSelectTarget(names, axes);
    }

    function applyTargetOperation(item, operation) {
      if (model.stageTarget !== item || !operation || !["moving", "completed", "stopped", "failed"].includes(operation.status)) return;
      const changed = item.status !== operation.status;
      item.operationId = operation.id;
      item.status = operation.status;
      item.message = operation.message || "";
      if (changed && item.status !== "moving") {
        const message = item.status === "failed" && item.message ? t("target.error", { message: item.message }) : t("target." + item.status);
        note("stage", item.status === "failed" ? "warning" : "info", message);
        targetTimeout(item, TARGET_MS);
      }
    }

    async function confirmStageTarget() {
      const item = model.stageTarget;
      if (!item || item.status !== "pending") return;
      if (!validStageTarget(item)) { clearStageTarget(); return; }
      clearTimeout(targetTimer); targetTimer = null;
      item.status = "sending";
      model.inflight.add("stage:point");
      renderStageTarget();
      const presses = model.stopPresses.stage;
      try {
        // The console refuses the target when the stage stopped after it was chosen.
        const result = await api.request("stage/position", { target: item.target, stop_epoch: item.stopEpoch ?? null }, { timeout: 8000 });
        stopAgain("stage", presses);
        if (model.stageTarget !== item) return;
        if (!result.operation) throw new Error(result.error || t("target.failed"));
        data.stageOperation = result.operation;
        applyTargetOperation(item, result.operation);
      } catch (error) {
        if (error.status === 0) stopAgain("stage", presses);
        if (model.stageTarget !== item) return;
        if (item.operationId) return;
        if (error.status === 0) {
          item.status = "unknown";
          note("stage", "warning", t("target.unknown"));
          api.notify(t("target.unknown"), "warn");
          targetTimeout(item, TARGET_MS);
        } else {
          applyTargetOperation(item, { status: "failed", message: error.message });
          api.notify(t("target.error", { message: error.message }), "warn");
        }
      } finally {
        model.inflight.delete("stage:point");
        renderStageTarget();
        refresh();
      }
    }

    function renderStageTarget() {
      const position = refs.stagePosition;
      if (!position?.targetPanel) return;
      const axes = targetAxes();
      let item = model.stageTarget;
      if (item && (item.stopEpoch !== data.stage?.stop_epoch || (item.status === "pending" && !validStageTarget(item)))) {
        clearStageTarget(); return;
      }
      const operation = data.stageOperation;
      if (item && !item.operationId && ["sending", "unknown"].includes(item.status) && operation?.mine === true
        && operation.id && operation.id !== item.previousOperationId
        && Object.keys(operation.target || {}).length === Object.keys(item.target).length
        && Object.entries(item.target).every(([axis, value]) => operation.target[axis] === value)) {
        if (targetTimer) clearTimeout(targetTimer);
        targetTimer = null;
        applyTargetOperation(item, operation);
      } else if (item?.operationId && operation?.id === item.operationId) applyTargetOperation(item, operation);
      item = model.stageTarget;
      const active = ["pending", "sending", "moving", "unknown"].includes(item?.status);
      const node = position.insertTarget, insert = Boolean(item && "insert" in item.target);
      node.hidden = !insert;
      node.setAttribute("data-active", String(active));
      const range = axes.insert.range, ratio = insert && range ? (item.target.insert - range.min) / (range.max - range.min) : null;
      if (ratio === null || ratio < 0 || ratio > 1) { node.hidden = true; node.removeAttribute("style"); }
      else node.setAttribute("style", `left:${ratio * 100}%`);
      const ready = canSelectTarget(["insert"], axes) && !["sending", "moving"].includes(item?.status);
      position.insertMap.setAttribute("data-selectable", String(ready));
      position.insertMap.setAttribute("aria-disabled", String(!ready));
      position.insertMap.setAttribute("title", ready ? t("target.hint") : "");
      position.targetPanel.hidden = !item;
      position.targetReadout.textContent = item ? t("target.readout", { coordinates: Object.entries(item.target).map(([name, value]) => `${name === "insert" ? t("axis.insert") : name.toUpperCase()} ${fixed(value, 3)} rot`).join(" · ") }) : "";
      position.targetStatus.textContent = !item ? "" : item.status === "failed" && item.message ? t("target.error", { message: item.message }) : t("target." + item.status);
      position.targetStatus.className = "mo-target-status" + (item?.status === "failed" ? " mo-tone-bad" : "");
      const failedTarget = item?.status === "failed";
      const hiddenTarget = messageHidden("stageTarget", failedTarget ? item.message || "failed" : "", item);
      position.targetDismiss.hidden = !failedTarget || hiddenTarget;
      if (failedTarget && hiddenTarget) position.targetStatus.textContent = t("target.failed");
      position.targetConfirm.hidden = position.targetCancel.hidden = item?.status !== "pending";
      position.targetConfirm.disabled = item?.status !== "pending";
      drawStageView();
    }

    function buildStagePosition() {
      const position = refs.stagePosition = {};
      position.state = el("p", { class: "mo-position-state mo-tone-warn", role: "status", text: t("position.waiting") });
      position.mapHost = el("div", { class: "mo-map" });
      position.clear = el("button", { type: "button", class: "mo-btn mo-map-clear", text: t("map.clear"), onclick: () => position.map?.clear() });
      position.insertDot = el("span", { class: "mo-position-point", hidden: true });
      position.insertTarget = el("span", { class: "mo-position-target", hidden: true, "aria-hidden": "true" });
      position.insertMap = el("div", { class: "mo-position-insert", role: "img", "aria-label": t("position.insert"), ondblclick: event => selectStageTarget("insert", event) }, position.insertDot, position.insertTarget);
      position.insertRange = el("span", { class: "mo-position-range" });
      position.targetReadout = el("p", { class: "mo-target-readout" });
      position.targetStatus = el("p", { class: "mo-target-status", role: "status" });
      position.targetDismiss = el("button", { type: "button", class: "lc-button lc-message-dismiss", text: t("message.clear"), hidden: true,
        onclick: () => { model.messages.stageTarget.dismissed = true; updateStagePosition(); } });
      position.targetConfirm = el("button", { type: "button", class: "mo-btn mo-primary mo-target-confirm", text: t("target.confirm"), onclick: confirmStageTarget });
      position.targetCancel = el("button", { type: "button", class: "mo-btn mo-target-cancel", text: t("cancel"), onclick: clearStageTarget });
      position.targetPanel = el("div", { class: "mo-target-panel", hidden: true, onkeydown: event => { if (event.key === "Escape" && model.stageTarget?.status === "pending") clearStageTarget(); } },
        position.targetReadout, el("div", { class: "lc-message-row" }, position.targetStatus, position.targetDismiss), el("div", { class: "mo-row" }, position.targetConfirm, position.targetCancel));
      const maps = root.LabStageMap;
      position.map = maps?.searchMap && root.document?.createElement ? maps.searchMap(position.mapHost, { t, onPick: target => chooseTarget(target, ["x", "y"]) }) : null;
      return el("section", { class: "mo-station mo-position", "aria-labelledby": "mo-position-title" },
        el("div", { class: "mo-position-heading" }, el("h2", { id: "mo-position-title", text: t("position.title") }), position.clear),
        position.state, position.mapHost,
        el("div", { class: "mo-position-heading" }, el("h3", { text: t("position.insert") }), position.insertRange),
        el("div", { class: "mo-position-heading mo-position-ends" }, el("span", { text: t("position.out") }), el("span", { text: t("position.in") })), position.insertMap,
        position.targetPanel);
    }

    function updateStagePosition() {
      const position = refs.stagePosition, axes = targetAxes();
      position.state.hidden = Object.values(axes).some(axis => axis.value !== null);
      position.insertDot.hidden = axes.insert.fraction === null;
      if (axes.insert.fraction !== null) position.insertDot.setAttribute("style", `left:${axes.insert.fraction * 100}%`);
      else position.insertDot.removeAttribute("style");
      position.insertRange.textContent = axes.insert.range ? `${fixed(axes.insert.range.min, 1)}–${fixed(axes.insert.range.max, 1)} rot` : "";
      position.insertMap.setAttribute("aria-label", t("position.insert") + (axes.insert.fraction !== null ? `: ${fixed(axes.insert.value, 3)} rot` : ": " + t("pose.unknown")));
      renderStageTarget();
    }

    // Stage view: grid on the microscope, search map -------------------------------------

    // The calibration and search map apply only to the microscope, never to another station tab.
    function scopeCamera() {
      return model.views.stage === "microscope" ? refs.tiles?.stage?.labCameras : null;
    }

    /** The aspect (height / width) of the microscope frames; 3:4 until a frame decodes. */
    function scopeAspect() {
      const size = /^(\d+)×(\d+)$/.exec(scopeCamera()?.decodedMode?.() || "");
      return size ? Number(size[2]) / Number(size[1]) : 0.75;
    }

    function scopeView() {
      const scope = data.microscope?.available ? data.microscope : null;
      const scale = scope && scope.connected && !scope.busy && root.LabStageMap?.logic.validScale(scope.image_scale) ? scope.image_scale : null;
      const axes = targetAxes();
      const pos = axes.x.value !== null && axes.y.value !== null ? { x: axes.x.value, y: axes.y.value } : null;
      const mm = scope?.mm_per_rotation || 5;
      const item = model.stageTarget;
      const target = item && "x" in item.target && ["pending", "sending", "moving", "unknown"].includes(item.status) ? item.target : null;
      const stageOn = Boolean(data.stage?.available && data.stage.connected);
      return {
        aspect: scopeAspect(), mmPerRot: mm, scale: pos ? scale : null, pos, target,
        readout: !stageOn ? "" : pos ? `X ${fixed(pos.x * mm, 3)} · Y ${fixed(pos.y * mm, 3)} mm` : t("scope.stale"),
        stale: stageOn && !pos,
        lens: scope?.objective ? (scope.image_scale ? scope.objective : t("scope.noGrid", { lens: scope.objective })) : "",
        warn: Boolean(scope?.objective && !scope.image_scale),
        pickable: Boolean(pos && scale && canSelectTarget(["x", "y"], axes) && !["sending", "moving"].includes(item?.status)),
      };
    }

    /** Add the current frame to the map once the stage has rested 0.7 s at a fresh position. */
    function captureTile(view) {
      const stage = data.stage, map = refs.stagePosition?.map;
      const key = stage?.instance && Number.isInteger(stage.reference_revision) ? stage.instance + ":" + stage.reference_revision : null;
      if (map && key && refs.mapKey && key !== refs.mapKey) { map.clear(); refs.rest = null; }
      if (key) refs.mapKey = key;
      const frame = scopeCamera()?.frame?.();
      const idle = stage?.available && !stage.busy && !sh.active && data.stageOperation?.status !== "moving"
        && (stage.motors || []).every(motor => motor.mode === "idle");
      if (!map || !frame || !view.scale || !view.pos || !idle) { refs.rest = null; return; }
      const rest = refs.rest;
      const same = rest && Math.abs(rest.pos.x - view.pos.x) < 0.0005 && Math.abs(rest.pos.y - view.pos.y) < 0.0005 && rest.scale === JSON.stringify(view.scale);
      if (!same) { refs.rest = { pos: view.pos, scale: JSON.stringify(view.scale), since: Date.now(), taken: false }; return; }
      if (rest.taken || Date.now() - rest.since < 700) return;
      rest.taken = map.addTile(frame, view.pos, view.scale, view.aspect);
    }

    function drawStageView() {
      if (!refs.stagePosition) return;
      const view = scopeView();
      refs.scope?.update(refs.tiles?.stage?.labCameras ? view : null);
      captureTile(view);
      const map = refs.stagePosition.map;
      if (map) {
        map.draw(view);
        refs.stagePosition.mapHost.hidden = !map.count() && !view.scale;
        refs.stagePosition.clear.hidden = !map.count();
      } else {
        refs.stagePosition.mapHost.hidden = true;
        refs.stagePosition.clear.hidden = true;
      }
    }

    function build() {
      if (!rootNode) return;
      dropTiles();
      refs = { confirms: {}, tiles: {}, views: {}, viewTabs: {} };
      refs.log = el("div", { class: "lc-events mo-events" });
      rootNode.replaceChildren(
        el("div", { class: "mo-stations" }, buildStageCard(), buildStagePosition(), buildArm()),
        el("section", { class: "mo-log", "aria-labelledby": "mo-log-title" },
          el("h2", { id: "mo-log-title", text: t("log.title") }), refs.log));
      renderCameras();
      renderConfirms();
      renderLog();
      update();
    }

    function deviceStatus(device) {
      if (!data.loaded) return t("dev.loading");
      if (!device?.available) return t("dev." + (device?.reason || "unreachable"));
      return null;
    }

    function lastText(device, command) {
      if (!command?.action) return "";
      const result = command.result ? (t("res." + command.result) === "res." + command.result ? command.result : t("res." + command.result)) : "…";
      const vars = { action: actionName(device, command.action), result, message: command.message || "" };
      return t(command.message && command.result !== "ok" ? "last.message" : "last", vars);
    }

    function updateControl(device, info) {
      const item = refs["ctl-" + device];
      if (!item) return;
      const mine = api.owns(device);
      const other = !mine && Boolean(info?.available && info.holder && info.holder !== "mine");
      item.button.textContent = mine ? t("ctl.release") : other ? t(info.holder === "console" ? "ctl.console" : "ctl.other") : t("ctl.take");
      item.button.setAttribute("aria-label", t(mine ? "ctl.releaseLabel" : "ctl.takeLabel", { device: api.deviceName(device) }));
      item.button.className = "mo-btn" + (mine ? " mo-held" : "");
      // A demo device starts on its first Take control, so "offline" stays clickable.
      item.button.disabled = !mine && (info?.reason === "unconfigured" || other);
    }

    function update() {
      if (!rootNode || !refs.enable) return;
      updateStagePosition();
      const robot = data.robot?.available ? data.robot : null;
      const stage = data.stage?.available ? data.stage : null;
      const ownsRobot = api.owns("robot");
      const ownsStage = api.owns("stage");
      const busy = device => [...model.inflight].some(key => key.startsWith(device + ":"));

      // Arm.
      const pose = actualPose(robot);
      const missing = deviceStatus(data.robot);
      // Without fresh feedback the arm is not connected; its enabled flag is then old.
      const fresh = Boolean(robot?.feedback_fresh);
      refs.armStatus.textContent = missing || t(robot.busy ? "arm.busy" : !fresh ? "arm.noFeedback" : robot.enabled ? "arm.enabled" : "arm.disabled");
      refs.armStatus.className = "mo-state" + (missing ? "" : robot.busy ? " mo-info" : !fresh ? " mo-warn" : robot.enabled ? " mo-ok" : "");
      refs.armBadge.hidden = !(robot && robot.demo);
      updateControl("robot", data.robot);
      const ready = Boolean(robot && ownsRobot && robot.feedback_fresh && !robot.locked && !robot.stop_unconfirmed);
      // The robot service reports enabled only in modes 5 and 7, not while it jogs.
      // A locked arm unlocks only through a verified disable, so Disable stays offered.
      const enabled = model.armOn = Boolean(robot && (robot.enabled === true || robot.busy === true || robot.keyboard_enabled === true || robot.locked === true));
      refs.enable.textContent = t(enabled ? "arm.disable" : "arm.enable");
      refs.enable.disabled = enabled ? !robot : !ready || busy("robot");
      // Offer Clear alarm or Recover only in the states where the robot service accepts clear_alarm.
      const alarmNow = Boolean(fresh && (robot.robot_mode === 9 || robot.robot_error));
      const recoverable = robot?.recoverable === true;
      refs.clear.hidden = !(alarmNow || recoverable);
      refs.clear.disabled = !(ownsRobot && fresh && !robot.busy);
      refs.clear.textContent = t(alarmNow ? "arm.clear" : "arm.recover");
      refs.home.disabled = !(ready && robot.enabled === true && !robot.busy) || model.inflight.has("robot:move");
      // Change live regions only when the text changes, so a screen reader reads it once.
      const unconfirmed = robot?.stop_unconfirmed === true;
      const locked = Boolean(robot && (robot.locked || unconfirmed));
      const hung = robot?.controller_link?.hung === true;
      const help = !locked ? "" : !unconfirmed ? "arm.stoppedHelp" : recoverable ? "arm.lockedHelp" : alarmNow ? "arm.alarmHelp" : hung ? "arm.hungHelp" : "arm.waitFeedback";
      const alarms = alarmRows(robot).map(item => t("arm.alarmItem", { id: item.id }) + ": " + item.text);
      if (robot?.robot_error && !alarms.length) alarms.push(t("arm.errorOnly"));
      const alarmText = [help, ...alarms].join("\n");
      if (alarmText !== refs.alarmText) {
        refs.alarmText = alarmText;
        refs.alarmTitle.textContent = t(unconfirmed ? "arm.locked" : locked ? "arm.stopped" : "arm.alarm");
        refs.alarms.replaceChildren(...alarms.map(text => el("p", { text })));
        refs.alarmHelp.textContent = help ? t(help) : "";
      }
      const alarmDismissed = messageHidden("alarm", locked || alarms.length ? alarmText || "locked" : "", [locked, unconfirmed, alarms, robot?.robot_error, help]);
      refs.alarms.hidden = alarmDismissed;
      refs.alarmHelp.hidden = !locked;
      refs.alarmDismiss.hidden = alarmDismissed;
      refs.alarmNote.hidden = !locked && !alarms.length;
      const message = robot?.message ? String(robot.message) : "";
      updateMessage("armMessage", message, [message, robot?.last_command]);
      const joints = Array.isArray(robot?.joints) ? robot.joints : [];
      refs.joints.forEach((node, i) => {
        node.textContent = typeof joints[i] === "number" ? fixed(joints[i], 1) : "—";
        node.className = "mo-num-small mo-deg" + (fresh ? "" : " mo-stale");
      });
      // The robot service sends no pose while the arm moves. Keep the last pose, in grey, until a new one arrives.
      if (pose) model.lastPose = pose;
      const shownPose = pose || (robot?.busy ? model.lastPose : null);
      AXES.forEach((axis, i) => {
        refs.pose[i].textContent = shownPose ? fixed(shownPose[i], 2) : "—";
        // Old feedback stays visible in grey, so it never reads as the current pose.
        refs.pose[i].className = "mo-num" + (pose && fresh ? "" : " mo-stale");
      });
      const current = Boolean(pose && fresh);
      const positionState = t(!shownPose ? "pose.unknown" : current ? "pose.current" : "pose.last");
      refs.armXYState.textContent = positionState;
      refs.armXYState.setAttribute("data-stale", String(!current));
      model.wristCurrent = current;
      fetchWrist(pose);
      drawWrist();
      const canMove = ready && robot.enabled === true && !robot.busy && Boolean(pose) && !model.inflight.has("robot:move");
      for (const node of Object.values(refs.jog)) node.disabled = !canMove;
      refs.steps.forEach((node, i) => {
        const on = STEPS[i] === model.step;
        node.setAttribute("aria-checked", on ? "true" : "false");
        node.className = "mo-seg-btn" + (on ? " mo-on" : "");
      });
      refs.speed.disabled = !data.cap;
      refs.speedText.textContent = data.cap ? `${clampSpeed(model.speed, data.cap)} / ${data.cap}` : "—";
      refs.useActual.disabled = !pose;
      refs.execute.disabled = !canMove || !data.cap;
      // Suction: the measured outputs, never the last button pressed.
      const vac = vacuumView(robot?.vacuum);
      refs.vacState.textContent = vac.state ? t("vac.state." + vac.state) : "—";
      refs.vacState.className = "mo-vac-state" + (vac.state === "suck" ? " mo-info" : vac.state === "blow" ? " mo-warn" : "");
      refs.vacHeld.hidden = vac.held === null;
      refs.vacHeld.textContent = vac.held === null ? "" : t(vac.held ? "vac.held" : "vac.notHeld");
      refs.vacHeld.className = "mo-vac-held" + (vac.held ? " mo-ok" : "");
      refs.vacPressure.textContent = pressureText(robot?.pressure) ?? "—";
      const vacReady = ready && vac.state !== null && !robot.busy && !busy("robot");
      for (const [operation, node] of Object.entries(refs.vac)) {
        node.disabled = !vacReady;
        node.className = "mo-btn" + (operation === "suck" && vac.state === "suck" ? " mo-held" : "");
      }
      // The message line above already says what an ok command did.
      commandMessage("armLast", "robot", robot?.last_command);
      updateKeyboard(robot, ready);

      // Stage.
      const stageMissing = deviceStatus(data.stage);
      refs.stageStatus.textContent = stageMissing || (stage.connected ? t("stage.connected") : t("stage.disconnected"))
        + (stage.fault?.message ? " · " + t("message.fault") : "");
      updateMessage("stageFault", stage?.fault?.message || "", stage?.fault);
      refs.stageStatus.className = "mo-state" + (stageMissing ? "" : stage.fault?.message ? " mo-bad" : stage.connected ? " mo-ok" : " mo-warn");
      refs.stageBadge.hidden = !(stage && stage.demo);
      updateControl("stage", data.stage);
      if ((sh.on || sh.active) && !ownsStage) stageOff();
      const stageReady = Boolean(stage && ownsStage && stage.connected && stage.closed_loop && !stage.locked);
      for (const motor of stage?.motors || []) {
        const row = refs.axes?.[motor.id];
        if (!row) continue;
        const live = telemetryFresh(stage, motor);
        const fresh = live && motor.encoder === "ok";
        const calibrating = ["lower", "upper", "center"].includes(motor.calibration);
        const state = axisState(motor);
        row.state.textContent = calibrating ? t("axis.cal." + motor.calibration) : state.key === "axis.idle" ? "" : t(state.key);
        row.state.className = "mo-axstate mo-tone-" + state.tone;
        const known = fresh && typeof motor.position_rotations === "number" && Number.isFinite(motor.position_rotations);
        row.num.textContent = known ? fixed(motor.position_rotations, 3) : "—";
        row.unit.textContent = "rot";
        row.value.className = "mo-axval";
        const elapsed = Math.max(0, Date.now() - (stage._receivedAt || Date.now()));
        const switchFresh = typeof motor.limit_telemetry_age_ms === "number" && motor.limit_telemetry_age_ms >= 0 && motor.limit_telemetry_age_ms + elapsed <= 1000;
        const mask = stage.home_switches && switchFresh && Number.isInteger(motor.switch_mask) ? motor.switch_mask : null;
        const faulted = Boolean(motor.fault && motor.fault !== "none");
        // Show only problems: normal feedback, encoder and switch states stay hidden.
        const problems = [
          !live ? t("axis.stale") : "",
          live && !fresh ? t("axis.encoderState", { encoder: motor.encoder || "unknown" }) : "",
          stage.home_switches && mask !== 0 ? t("axis.switches", { switches: t("axis.switch" + ({ 1: "Upper", 2: "Lower", 3: "Both" }[mask] || "Unknown")) }) : "",
          faulted ? t("axis.fault", { fault: motor.fault }) : "",
        ].filter(Boolean);
        row.telemetry.hidden = !problems.length;
        row.telemetry.textContent = problems.join(" · ");
        row.telemetry.className = "mo-encoder-status " + (faulted ? "mo-tone-bad" : "mo-tone-warn");
        const count = Number.isInteger(motor.direction_warning_count) ? motor.direction_warning_count : 0;
        row.warning.hidden = !(motor.warning === "direction_pause" || count > 0 || motor.recalibration_recommended);
        row.warning.textContent = t("axis.warning", { count,
          retry: motor.warning === "direction_pause" && fresh && motor.mode === "continuous" ? t("axis.retry") : "",
          recommend: motor.recalibration_recommended ? t("axis.recommend") : "" });
        row.limits.textContent = t("axis.limits", {
          lower: motor.lower_limit_set ? fixed(motor.lower_limit_rotations, 3) : "—",
          upper: motor.upper_limit_set ? fixed(motor.upper_limit_rotations, 3) : "—",
          calibration: motor.encoder === "untrusted" ? t("axis.trackingLost") : t("axis.cal." + (motor.calibration || "none")),
        });
        row.limits.title = t("axis.encoderDetails", { raw: motor.encoder_raw ?? "—", channel: motor.encoder_channel ?? "—",
          magnet: motor.magnet_status ?? "—", remaining: fixed(motor.remaining_rotations, 3), tolerance: fixed(motor.tolerance, 4) });
        const pending = model.inflight.has("stage:move-" + motor.id) || model.inflight.has("stage:ref-" + motor.id);
        const canStep = stageReady && fresh && motor.motion_ready === true && motor.mode === "idle" && !calibrating && !pending;
        row.minus.disabled = row.plus.disabled = !canStep;
        row.holdMinus.disabled = row.holdPlus.disabled = !canStep && sh.active?.motor !== motor.id;
        const idle = motor.mode === "idle" && !calibrating && !(motor.cooldown > 0);
        const canSetup = stageReady && idle && !pending;
        row.reset.disabled = !canSetup || !fresh;
        row.setLimit.disabled = !canSetup || !fresh || !stage.travel_limits || !known || motor.position_rotations === 0;
        row.clearUpper.disabled = !canSetup || !stage.travel_limits || motor.upper_limit_set !== true;
        row.clearLower.disabled = !canSetup || !stage.travel_limits || motor.lower_limit_set !== true;
        row.clearFault.disabled = !canSetup || !live || !["ok", "untrusted"].includes(motor.encoder);
        const canRecover = canSetup && live && canRecoverByCalibration(stage, motor, mask);
        row.calibrate.disabled = !stage.auto_calibration || !(canStep || canRecover);
        row.goto.disabled = !canStep || motor.positioning_ready !== true;
        row.speedInput.setAttribute("title", t("axis.maxSpeed", { speed: stageSpeedLimit(stage, motor) }));
      }
      if (refs.stageKb) refs.stageKb.disabled = !sh.on && !stageReady;
      if (refs.zeroNote) refs.zeroNote.hidden = !stage?.connected || stage.closed_loop === true;
      if (refs.recoveryNote) refs.recoveryNote.hidden = !stage?.motors?.some(motor => motor.encoder === "untrusted" && telemetryFresh(stage, motor));
      if (refs.setupNeed) refs.setupNeed.hidden = !stage?.connected || ownsStage;
      renderHold();
      commandMessage("stageLast", "stage", stage?.last_command);
      const disconnected = Boolean(stage && stage.connected !== true);
      refs.connectRow.hidden = !disconnected;
      if (disconnected) renderPorts(stage.ports || []);
      refs.connect.disabled = !ownsStage || !model.port || busy("stage");
    }

    function renderPorts(ports) {
      // The state repeats the list at each poll; rebuild only on a change, so a choice stays open.
      // The key lives on the element: a rebuilt card has a new, empty select.
      const key = JSON.stringify(ports);
      if (key === refs.portSelect.dataset.ports) return;
      refs.portSelect.dataset.ports = key;
      if (!ports.some(item => item.device === model.port)) model.port = ports[0]?.device || "";
      refs.portSelect.replaceChildren(...(ports.length
        // The full by-id path is long; it goes in the tooltip.
        ? ports.map(item => el("option", { value: item.device, title: item.device, text: portLabel(item) }))
        : [el("option", { value: "", text: t("stage.noPorts") })]));
      refs.portSelect.value = model.port;
    }

    function start() {
      stop();
      refresh();
      refreshEvents();
      timer = setInterval(refresh, POLL_MS);
      eventsTimer = setInterval(refreshEvents, EVENTS_MS);
    }

    function stop() {
      if (timer) clearInterval(timer);
      if (eventsTimer) clearInterval(eventsTimer);
      timer = eventsTimer = null;
    }

    function onBlur() { clearStageTarget(); disarm("focus"); stageOff(); }
    function onVisibility() { if (root.document.visibilityState !== "visible") onBlur(); }
    function onGlobalStop(event) { if (event.target?.closest?.("#lc-stop-all")) clearStageTarget(); }

    return {
      id: "motion",
      i18n,
      mount(node, consoleApi) {
        api = consoleApi;
        rootNode = node;
        removeLanguage = api.onLanguage(build);
        removeState = api.onState(update);
        shown = true;
        if (typeof root.addEventListener === "function") {
          root.addEventListener("keydown", onKeyDown);
          root.addEventListener("keyup", onKeyUp);
          root.addEventListener("blur", onBlur);
          root.addEventListener("pagehide", onBlur);
          // A context menu or a drag takes the key-up events away from the page.
          root.addEventListener("contextmenu", onBlur);
          root.addEventListener("dragstart", onBlur);
          root.addEventListener("pointerup", buttonUp);
          root.addEventListener("pointercancel", buttonUp);
        }
        root.document?.addEventListener?.("visibilitychange", onVisibility);
        root.document?.addEventListener?.("click", onGlobalStop, true);
        build();
        start();
      },
      show() { shown = true; if (api) { renderCameras(); start(); } },
      hide() { onBlur(); shown = false; stop(); dropTiles(); for (const slot of Object.values(refs.views || {})) slot.replaceChildren(); },
      destroy() {
        this.hide();
        removeLanguage?.(); removeState?.();
        for (const [event, handler] of [["keydown", onKeyDown], ["keyup", onKeyUp], ["blur", onBlur], ["pagehide", onBlur], ["contextmenu", onBlur], ["dragstart", onBlur], ["pointerup", buttonUp], ["pointercancel", buttonUp]]) root.removeEventListener?.(event, handler);
        root.document?.removeEventListener?.("visibilitychange", onVisibility);
        root.document?.removeEventListener?.("click", onGlobalStop, true);
        rootNode = null;
      },
      _test: { data, model, kb, sh, refs: () => refs, refresh, update, send, pick: chooseTarget, view: scopeView, wrist: wristView },
    };
  }

  if (typeof module !== "undefined" && module.exports) module.exports = { logic, i18n, workspace };
  if (root && root.LabConsole && typeof root.LabConsole.register === "function") root.LabConsole.register(workspace());
})(typeof window !== "undefined" ? window : globalThis);
