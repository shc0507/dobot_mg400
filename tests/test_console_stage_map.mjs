import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const { logic } = require("../src/orchestrator/web/static/console/stage-map.js");

// The 5x scale of orchestrator.stage_image: image widths of sample shift per stage rotation.
const FIVE = [[1.998425, -0.051739], [-0.060229, -1.99193]];
const POS = { x: 1.74560546875, y: 2.092041015625 };
const close = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);

test("an image point and its stage position map both ways", () => {
  const target = logic.pixelToStage(FIVE, POS, [0.3, -0.2]);
  const back = logic.stageToPixel(FIVE, POS, target);
  close(back[0], 0.3); close(back[1], -0.2);
  // A point right of the centre needs less X: +X moves the sample to the right.
  assert.ok(target.x < POS.x);
  // The centre is the current position.
  assert.deepEqual(logic.pixelToStage(FIVE, POS, [0, 0]), POS);
});

test("the 5x field, grid and scale bar follow the measured scale", () => {
  const [w, h] = logic.fieldMm(FIVE, 0.75, 5);
  close(w, 2.5, 0.01); close(h, 1.88, 0.01);
  const grid = logic.gridLines(FIVE, POS, 0.75, 5);
  assert.equal(grid.step, 0.5);
  assert.deepEqual(grid.lines.filter(l => l.axis === "x").map(l => l.mm), [7.5, 8, 8.5, 9, 9.5, 10]);
  assert.deepEqual(grid.lines.filter(l => l.axis === "y").map(l => l.mm), [9.5, 10, 10.5, 11]);
  for (const line of grid.lines) for (const p of [line.a, line.b]) {
    assert.ok(p[0] >= -1e-9 && p[0] <= 1 + 1e-9 && p[1] >= -1e-9 && p[1] <= 0.75 + 1e-9);
    // Each end lies on its line.
    const at = logic.pixelToStage(FIVE, POS, [p[0] - 0.5, p[1] - 0.375]);
    close(at[line.axis] * 5, line.mm, 1e-6);
  }
  const bar = logic.scaleBar(FIVE, 5);
  assert.equal(bar.um, 500);
  close(bar.length, 500 / 2501.6, 0.002);
});

test("grid steps and clipping", () => {
  assert.equal(logic.gridStep(2.5), 0.5);
  assert.equal(logic.gridStep(0.6), 0.1);
  assert.equal(logic.gridStep(30, 3), 10);
  assert.deepEqual(logic.clipLine([1, 0], 0.25, [0, 0, 1, 1]), [[0.25, 0], [0.25, 1]]);
  assert.equal(logic.clipLine([1, 0], 2, [0, 0, 1, 1]), null);
});

test("map plane, tiles and fit", () => {
  const point = logic.planePoint(FIVE, POS);
  const back = logic.planeToStage(FIVE, point);
  close(back.x, POS.x); close(back.y, POS.y);
  // A tile at the reference scale keeps its image size on the plane.
  const affine = logic.tileAffine(FIVE, FIVE, POS);
  close(affine.k[0][0], 1); close(affine.k[1][1], 1); close(affine.k[0][1], 0); close(affine.k[1][0], 0);
  const box = logic.fitBox([logic.corners(affine, 0.75)], 3);
  close(box[2] - box[0], 3); close(box[3] - box[1], 3);
  assert.equal(logic.fitBox([], 3), null);
  assert.equal(logic.validScale(FIVE), true);
  assert.equal(logic.validScale([[1, 2], [2, 4]]), false);
  assert.equal(logic.validScale([[1, 0], [0]]), false);
  assert.equal(logic.validScale(null), false);
});

test("the microscope grid puts X values on the top ruler and Y values on the left ruler", () => {
  const grid = logic.gridLines(FIVE, POS, 0.75, 5);
  const rulers = logic.edgeRulers(grid, 0.75);
  assert.deepEqual(rulers.map(r => [r.axis, r.edge]), [["x", "top"], ["y", "left"]]);
  assert.deepEqual(rulers[0].ticks.map(t => t.mm), [7.5, 8, 8.5, 9, 9.5]);
  assert.ok(rulers[0].ticks.every(t => Math.abs(t.y) < 1e-9 && t.x > 0 && t.x < 1));
  assert.ok(rulers[1].ticks.every(t => Math.abs(t.x) < 1e-9 && t.y > 0 && t.y < 0.75));
  assert.equal(rulers[0].digits, 1);
});
