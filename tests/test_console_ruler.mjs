import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const { logic } = require("../src/orchestrator/web/static/console/ruler.js");

const px = 1 / 600;
const width = text => text.length * 0.62 * logic.FONT_PX * px;

test("ruler labels never overlap and keep the corners free", () => {
  // 40 ticks 1 % apart: far too dense for a label on each.
  const ticks = Array.from({ length: 40 }, (_, i) => ({ x: 0.1 + i * 0.02, y: 0, mm: 10 * i }));
  const ruler = { axis: "x", edge: "top", ticks };
  const keep = logic.labelled(ruler, { aspect: 0.5625, px, width: tick => width(logic.label(ruler, tick)), step: 10 });
  const spans = [...keep].map(i => [ticks[i].x - width(String(ticks[i].mm)) / 2, ticks[i].x + width(String(ticks[i].mm)) / 2]).sort((a, b) => a[0] - b[0]);
  assert.ok(spans.length >= 5 && spans.length < 40);
  for (let i = 1; i < spans.length; i++) assert.ok(spans[i][0] >= spans[i - 1][1] + 8 * px - 1e-12);
  const corner = (logic.BAND_PX + 4) * px;
  assert.ok(spans.every(([a, b]) => a >= corner && b <= 1 - corner));
  // Every second step wins over the steps between.
  assert.ok([...keep].filter(i => ticks[i].mm % 20 === 0).length >= [...keep].filter(i => ticks[i].mm % 20 !== 0).length);
});

test("ruler text reads left to right or bottom to top at any turn", () => {
  assert.equal(logic.textAngle("top", 0), 0);
  assert.equal(logic.textAngle("left", 0), -90);
  for (const turn of [0, 45, 106.3, -170.6, 180, 270]) {
    for (const edge of ["top", "bottom", "left", "right"]) {
      const screen = logic.textAngle(edge, turn) + turn;
      const norm = ((screen % 360) + 540) % 360 - 180;
      assert.ok(norm >= -90 - 1e-9 && norm < 90 + 1e-9, `${edge} ${turn}: ${norm}`);
    }
  }
});

test("ruler labels drop a negative zero and follow the digits", () => {
  assert.equal(logic.label({ digits: 1 }, { mm: -0.00001 }), "0.0");
  assert.equal(logic.label({ digits: 0 }, { mm: -100 }), "-100");
  assert.deepEqual(logic.band("right", 0.5625, px), { x: 1 - 18 * px, y: 0, width: 18 * px, height: 0.5625 });
  assert.deepEqual(logic.inward("bottom", 0.5625, 0.3, 0.01), [0.3, 0.5525]);
});
