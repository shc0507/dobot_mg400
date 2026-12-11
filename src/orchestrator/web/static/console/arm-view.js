/**
 * Wrist camera overlay of the Motion arm card.
 *
 * The Console route `GET motion/wrist` casts the wrist camera's pixel lines against the
 * bench twin. It gives thin lines of constant arm X and Y on the main flat surface, 1 edge
 * ruler for each axis (LabRuler), the point below the cup, the turn that puts arm +X up and,
 * on request, a grey render of the twin. Coordinates are in image widths from the top-left.
 * The image holds no floating labels: values are on the rulers, and the page shows the cup
 * height beside the view.
 *
 * overlay(stage) adds an SVG layer to the camera tile's stage element. update(view) redraws
 * it: view = { aspect, grid, cup, up, render, stale } or null to hide. up is the turn in
 * degrees (clockwise) of the picture and the layer, or 0.
 */
(function (root) {
  "use strict";

  const NS = "http://www.w3.org/2000/svg";

  /** The scale that keeps a picture of the given aspect inside its box after a turn. */
  function fitScale(box, aspect, degrees) {
    if (!degrees || !(box?.width > 0 && box?.height > 0)) return 1;
    const width = Math.min(box.width, box.height / aspect), height = width * aspect;
    const a = degrees * Math.PI / 180, c = Math.abs(Math.cos(a)), s = Math.abs(Math.sin(a));
    return Math.min(box.width / (width * c + height * s), box.height / (width * s + height * c));
  }

  const logic = { fitScale };

  function svg(tag, attrs, parent) {
    const node = root.document.createElementNS(NS, tag);
    for (const [key, value] of Object.entries(attrs || {})) node.setAttribute(key, String(value));
    if (parent) parent.appendChild(node);
    return node;
  }

  function overlay(stage) {
    if (!stage || !root.document?.createElementNS) return null;
    const layer = svg("svg", { class: "mo-wrist-layer", "aria-hidden": "true", preserveAspectRatio: "xMidYMid meet" });
    stage.appendChild(layer);
    let drawn = null, turn = 0;

    function media() { return [...stage.querySelectorAll?.(".lcam-media") || []]; }

    function place(view) {
      const box = stage.getBoundingClientRect?.();
      const k = fitScale(box, view?.aspect || 0.5625, turn);
      const transform = turn ? `rotate(${turn}deg) scale(${k})` : "";
      for (const node of [layer, ...media()]) node.style.transform = transform;
      return box?.width ? Math.min(box.width, box.height / (view?.aspect || 0.5625)) * k : 480;
    }

    function update(view) {
      turn = view?.up || 0;
      const shown = place(view);
      const key = view ? JSON.stringify([view.grid, view.cup, view.render, view.stale, turn, Math.round(shown)]) : null;
      if (key === drawn) return;
      drawn = key;
      while (layer.firstChild) layer.removeChild(layer.firstChild);
      if (!view) { layer.style.display = "none"; return; }
      layer.style.display = "";
      const { aspect } = view, px = 1 / Math.max(160, shown);
      layer.setAttribute("viewBox", `0 0 1 ${aspect}`);
      if (view.render) {
        svg("image", { href: view.render, x: 0, y: 0, width: 1, height: aspect, preserveAspectRatio: "none" }, layer);
      }
      const alpha = view.stale ? 0.2 : 0.35;
      const colours = { x: "#FFFFFF", y: "#FFD666" };
      const lines = svg("g", { "stroke-width": px, fill: "none", "stroke-opacity": alpha }, layer);
      for (const line of view.grid?.lines || []) {
        const d = line.segments.map(s => `M${s[0]} ${s[1]}L${s[2]} ${s[3]}`).join("");
        svg("path", { d, stroke: colours[line.axis] || colours.x }, lines);
      }
      for (const ruler of view.grid?.rulers || []) {
        root.LabRuler?.draw(layer, ruler, { aspect, px, turn, colour: colours[ruler.axis] || colours.x, step: view.grid.step_mm });
      }
      if (view.cup) {
        const { x, y } = view.cup, colour = view.stale ? "#D9A21B" : "#2E5BFF";
        svg("circle", { cx: x, cy: y, r: 12 * px, fill: "none", stroke: "#FFFFFF", "stroke-width": 6 * px, "stroke-opacity": 0.7 }, layer);
        svg("circle", { cx: x, cy: y, r: 12 * px, fill: "none", stroke: colour, "stroke-width": 3.5 * px }, layer);
        svg("circle", { cx: x, cy: y, r: 2.5 * px, fill: colour }, layer);
      }
    }

    return { update, layer };
  }

  const exported = { logic, overlay };
  root.LabArmView = exported;
  if (typeof module === "object" && module.exports) module.exports = exported;
})(typeof window !== "undefined" ? window : globalThis);
