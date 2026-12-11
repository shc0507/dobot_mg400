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

test("each grid line gets 1 label at its end nearest the image border", () => {
  const lines = [
    { axis: "x", mm: 300, segments: [[0.4, 0.3, 0.45, 0.2], [0.45, 0.2, 0.5, 0.02]] },
    { axis: "y", mm: -100, segments: [[0.9, 0.3, 0.98, 0.31]] },
    { axis: "x", mm: 350, segments: [] },
  ];
  assert.deepEqual(logic.labelPlaces(lines, 0.5625), [
    { axis: "x", mm: 300, x: 0.5, y: 0.02 },
    { axis: "y", mm: -100, x: 0.98, y: 0.31 },
  ]);
  assert.deepEqual(logic.labelPlaces(null, 0.5625), []);
  // Near labels: the line at a second step keeps its label.
  const near = [
    { axis: "x", mm: 50, segments: [[0.5, 0.01, 0.5, 0.2]] },
    { axis: "x", mm: 100, segments: [[0.52, 0.01, 0.52, 0.2]] },
    { axis: "x", mm: 150, segments: [[0.7, 0.01, 0.7, 0.2]] },
  ];
  assert.deepEqual(logic.labelPlaces(near, 0.5625, 0.05, 50).map(place => place.mm), [100, 150]);
});
