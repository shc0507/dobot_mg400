/**
 * Edge rulers for the camera overlays of the Motion page (microscope stage grid and wrist view).
 *
 * A ruler is a thin dark band on 1 edge of the image with a tick where each grid line meets
 * that edge. Labels sit in the band, along the edge, and never overlap: a label that does
 * not fit keeps only its tick. The corners of the band stay free, so 2 rulers never meet.
 * Coordinates are in image widths from the top-left corner; aspect = height / width.
 *
 * draw(parent, ruler, { aspect, px, turn, colour }) adds the SVG. ruler = { axis, edge,
 * ticks: [{ x, y, mm }], digits }. turn is the clockwise turn of the layer in degrees: the
 * text turns with the edge and stays readable (never upside down).
 */
(function (root) {
  "use strict";

  const NS = "http://www.w3.org/2000/svg";
  const BAND_PX = 18, FONT_PX = 11, TICK_PX = 5, GAP_PX = 8, CHAR = 0.62;
  const EDGES = { top: [1, 0], bottom: [1, 0], left: [0, 1], right: [0, 1] };

  /** Text angle in the image frame that reads left to right (or bottom to top) on the screen. */
  function textAngle(edge, turn) {
    const [dx, dy] = EDGES[edge];
    let screen = Math.atan2(dy, dx) * 180 / Math.PI + (turn || 0);
    screen = ((screen + 90) % 180 + 180) % 180 - 90;
    return screen - (turn || 0);
  }

  function along(edge, tick) { return edge === "top" || edge === "bottom" ? tick.x : tick.y; }

  /**
   * Which ticks get a label: majors (every second step) first, then the rest where they fit.
   * Returns a Set of tick indices. width(tick) is the label length in image widths.
   */
  function labelled(ruler, { aspect, px, width, step }) {
    const length = ruler.edge === "top" || ruler.edge === "bottom" ? 1 : aspect;
    const start = (BAND_PX + 4) * px + tagLength(ruler, px), end = length - (BAND_PX + 4) * px, gap = GAP_PX * px;
    const order = ruler.ticks.map((tick, i) => i);
    const major = i => (step ? Math.round(ruler.ticks[i].mm / step) % 2 === 0 : true);
    order.sort((a, b) => Number(major(b)) - Number(major(a)) || along(ruler.edge, ruler.ticks[a]) - along(ruler.edge, ruler.ticks[b]));
    const kept = [], spans = [];
    for (const i of order) {
      const at = along(ruler.edge, ruler.ticks[i]), half = width(ruler.ticks[i]) / 2;
      if (at - half < start || at + half > end) continue;
      if (spans.some(([a, b]) => at - half < b + gap && at + half > a - gap)) continue;
      spans.push([at - half, at + half]);
      kept.push(i);
    }
    return new Set(kept);
  }

  function tagLength(ruler, px) { return (FONT_PX * CHAR * ruler.axis.length + 10) * px; }

  function label(ruler, tick) {
    const value = Number(tick.mm).toFixed(ruler.digits || 0);
    return value === "-0" || /^-0\.0+$/.test(value) ? value.slice(1) : value;
  }

  /** The band rectangle of an edge, in image widths. */
  function band(edge, aspect, px) {
    const b = BAND_PX * px;
    if (edge === "top") return { x: 0, y: 0, width: 1, height: b };
    if (edge === "bottom") return { x: 0, y: aspect - b, width: 1, height: b };
    if (edge === "left") return { x: 0, y: 0, width: b, height: aspect };
    return { x: 1 - b, y: 0, width: b, height: aspect };
  }

  /** The point at distance d into the image from the edge, at position a along it. */
  function inward(edge, aspect, a, d) {
    if (edge === "top") return [a, d];
    if (edge === "bottom") return [a, aspect - d];
    if (edge === "left") return [d, a];
    return [1 - d, a];
  }

  const logic = { textAngle, labelled, label, band, inward, BAND_PX, FONT_PX };

  function svg(tag, attrs, parent) {
    const node = root.document.createElementNS(NS, tag);
    for (const [key, value] of Object.entries(attrs || {})) node.setAttribute(key, String(value));
    if (parent) parent.appendChild(node);
    return node;
  }

  function draw(parent, ruler, { aspect, px, turn = 0, colour = "#FFFFFF", step = null }) {
    if (!ruler?.edge || !EDGES[ruler.edge]) return;
    const g = svg("g", { class: "lab-ruler" }, parent);
    const box = band(ruler.edge, aspect, px);
    svg("rect", { ...box, fill: "rgba(23, 19, 16, 0.55)" }, g);
    const font = FONT_PX * px, angle = textAngle(ruler.edge, turn);
    const width = tick => (label(ruler, tick).length * CHAR * FONT_PX) * px;
    const keep = labelled(ruler, { aspect, px, width, step });
    const text = (x, y, value, weight, fill) => {
      const node = svg("text", { x, y, "font-size": font, "font-weight": weight, fill, "text-anchor": "middle", "dominant-baseline": "central",
        transform: `rotate(${angle} ${x} ${y})` }, g);
      node.textContent = value;
    };
    ruler.ticks.forEach((tick, i) => {
      const a = along(ruler.edge, tick);
      const [x1, y1] = inward(ruler.edge, aspect, a, 0), [x2, y2] = inward(ruler.edge, aspect, a, TICK_PX * px);
      svg("line", { x1, y1, x2, y2, stroke: colour, "stroke-width": 1.5 * px, "stroke-opacity": 0.9 }, g);
      if (keep.has(i)) {
        const [x, y] = inward(ruler.edge, aspect, a, (BAND_PX / 2 + 2) * px);
        text(x, y, label(ruler, tick), 600, colour);
      }
    });
    // The axis name, just past the start corner of the band.
    const [x, y] = inward(ruler.edge, aspect, (BAND_PX + 4) * px + tagLength(ruler, px) / 2, (BAND_PX / 2) * px);
    text(x, y, ruler.axis.toUpperCase(), 800, colour);
  }

  const exported = { logic, draw };
  root.LabRuler = exported;
  if (typeof module === "object" && module.exports) module.exports = exported;
})(typeof window !== "undefined" ? window : globalThis);
