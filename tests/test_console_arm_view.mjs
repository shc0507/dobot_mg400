import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const { logic } = require("../src/orchestrator/web/static/console/arm-view.js");

test("a turned picture shrinks to stay inside its box", () => {
  const box = { width: 320, height: 180 };
  assert.equal(logic.fitScale(box, 0.5625, 0), 1);
  // A quarter turn puts the 320 px width along the 180 px height.
  assert.ok(Math.abs(logic.fitScale(box, 0.5625, 90) - 0.5625) < 1e-9);
  const k = logic.fitScale(box, 0.5625, 106.3), a = 106.3 * Math.PI / 180;
  assert.ok(320 * k * Math.abs(Math.cos(a)) + 180 * k * Math.abs(Math.sin(a)) <= 320 + 1e-9);
  assert.ok(320 * k * Math.abs(Math.sin(a)) + 180 * k * Math.abs(Math.cos(a)) <= 180 + 1e-9);
  assert.equal(logic.fitScale({ width: 0, height: 0 }, 0.5625, 30), 1);
});
