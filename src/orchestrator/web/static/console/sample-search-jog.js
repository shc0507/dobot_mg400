/* Sample Search XY holds use the existing Motion relay and native dead-man timer. */
(function (root, factory) {
  const exported = factory(root);
  if (typeof module === "object" && module.exports) module.exports = exported;
  root.SampleSearchJog = exported;
})(typeof window === "undefined" ? globalThis : window, function (root) {
  "use strict";
  const HOLD_MS = 150;
  const MOTORS = { x: "top", y: "bottom" };
  const DIRECTIONS = { left: ["x", "cw"], right: ["x", "ccw"], up: ["y", "ccw"], down: ["y", "cw"] };

  function create({ api, getStage, onChange = () => {}, onError = () => {}, env = root }) {
    let active = null, timer = null, visible = true, destroyed = false;
    const removers = [];
    const now = () => env.Date?.now?.() ?? Date.now();
    const focused = () => visible && !destroyed && env.document?.visibilityState !== "hidden"
      && (!env.document?.hasFocus || env.document.hasFocus());
    function limits(axis) {
      const stage = getStage(), motor = stage?.motors?.find(item => item.id === MOTORS[axis]);
      return { min: stage?.limits?.min_speed || 0.001,
        max: typeof motor?.max_speed === "number" && motor.max_speed > 0 ? motor.max_speed : stage?.limits?.speed || 0.5 };
    }
    function ready(axis, continuing = false) {
      const stage = getStage(), motor = stage?.motors?.find(item => item.id === MOTORS[axis]);
      const elapsed = stage?._receivedAt ? Math.max(0, now() - stage._receivedAt) : 0;
      const age = motor?.telemetry_age_ms;
      const calibrating = item => ["lower", "upper", "center"].includes(item?.calibration);
      // Motion's compact state omits direction. The hold ID and lease own the
      // active move; an optional reported direction must still agree with it.
      const sameDirection = motor?.direction === undefined || motor.direction === active?.direction;
      const nativeMode = continuing
        ? (motor?.mode === "idle" || (motor?.mode === "continuous" && sameDirection))
          && stage.motors.every(item => item.id === motor.id || (item.mode === "idle" && !calibrating(item)))
        : motor?.motion_ready && motor.mode === "idle";
      return Boolean(MOTORS[axis] && focused() && api.owns("stage") && stage?.connected
        && stage.closed_loop && !stage.locked && nativeMode && motor.encoder === "ok"
        && (!motor.fault || motor.fault === "none") && !calibrating(motor)
        && (!stage.telemetry_streaming || (Number.isFinite(age) && age >= 0 && age + elapsed <= 1000)));
    }
    function request(path, body, options) {
      return api.consoleRequest("/api/console/ws/motion/stage/" + path, body, options);
    }
    function stop() {
      if (timer !== null) env.clearInterval(timer);
      timer = null;
      const item = active;
      if (!item) return;
      active = null;
      Promise.resolve().then(() => request("release", { id: item.id }, { timeout: 2000, socket: true })).catch(() => {});
      try { item.target?.releasePointerCapture?.(item.pointerId); } catch { /* Already released. */ }
      onChange(null);
    }
    async function send(item) {
      item.pending++;
      let result;
      try {
        result = await request("hold", { id: item.id, motor: item.motor, direction: item.direction, speed: item.speed },
          { accept: [409, 502], timeout: 2000, socket: true });
      } catch (error) { result = { outcome: "unknown", error: error.message }; }
      finally { item.pending--; }
      if (active === item && result?.outcome !== "accepted") {
        stop();
        onError(result?.error || "Stage hold was not accepted.");
      }
    }
    function update() {
      if (!active) return;
      const bound = limits(active.axis);
      if (!ready(active.axis, true) || active.speed < bound.min || active.speed > bound.max) stop();
    }
    function start(axis, direction, speed, event) {
      if (active || !ready(axis) || !["cw", "ccw"].includes(direction) || (event && event.button !== 0)) return false;
      const text = String(speed ?? "").trim(), bound = limits(axis);
      if (!/^(\d+\.?\d*|\.\d+)$/.test(text) || !Number.isFinite(Number(text))
        || Number(text) < bound.min || Number(text) > bound.max) return false;
      let bytes;
      try { bytes = env.crypto.getRandomValues(new Uint8Array(12)); }
      catch { bytes = Array.from({ length: 12 }, () => Math.floor(Math.random() * 256)); }
      const item = { id: "hold-" + Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join(""),
        axis, motor: MOTORS[axis], direction, speed: Number(text), pending: 0,
        pointerId: event?.pointerId, target: event?.currentTarget || event?.target };
      event?.preventDefault?.();
      try { item.target?.setPointerCapture?.(item.pointerId); } catch { /* Global pointerup is also watched. */ }
      active = item;
      timer = env.setInterval(() => {
        update();
        if (active === item && item.pending < 2) send(item);
      }, HOLD_MS);
      onChange({ axis, direction, speed: item.speed });
      send(item);
      return true;
    }
    function pointerEnd(event) {
      if (active && (active.pointerId === undefined || event.pointerId === undefined || active.pointerId === event.pointerId)) stop();
    }
    function listen(target, name, callback) {
      target?.addEventListener?.(name, callback, true);
      removers.push(() => target?.removeEventListener?.(name, callback, true));
    }
    for (const name of ["pointerup", "pointercancel", "lostpointercapture"]) listen(env, name, pointerEnd);
    listen(env, "blur", stop);
    listen(env.document, "visibilitychange", update);
    const unsubscribe = api.onState?.(update);
    return { start, stop, update, ready, limits,
      get active() { return active ? { axis: active.axis, direction: active.direction, speed: active.speed } : null; },
      setVisible(value) { visible = Boolean(value); update(); },
      destroy() { stop(); destroyed = true; removers.forEach(remove => remove()); unsubscribe?.(); },
    };
  }
  return { create, HOLD_MS, MOTORS, DIRECTIONS };
});
