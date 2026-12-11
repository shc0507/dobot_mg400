/**
 * Wrist camera overlay of the Motion arm card.
 *
 * The Console route `GET motion/wrist` casts the wrist camera's pixel lines against the
 * bench twin. It gives lines of constant arm X and Y on flat surfaces, the point below the
 * cup with the cup height above it, the turn that puts arm +X up and, on request, a grey
 * render of the twin. Coordinates are in image widths from the top-left corner.
 *
 * overlay(stage, { t }) adds an SVG layer to the camera tile's stage element. update(view)
 * redraws it: view = { aspect, grid, cup, up, render, stale } or null to hide. up is the
 * turn in degrees (clockwise) of the picture and the layer, or 0.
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

  /**
   * Label places: the segment end of each line nearest the image border. Labels keep gap
   * (image widths) from each other; lines at every second step win.
   */
  function labelPlaces(lines, aspect, gap = 0, step = null) {
    const places = (lines || []).map(line => {
      let best = null;
      for (const s of line.segments || []) {
        for (const [x, y] of [[s[0], s[1]], [s[2], s[3]]]) {
          const edge = Math.min(x, 1 - x, y, aspect - y);
          if (!best || edge < best.edge) best = { x, y, edge };
        }
      }
      return best ? { axis: line.axis, mm: line.mm, x: best.x, y: best.y } : null;
    }).filter(Boolean);
    const major = place => (step ? (place.mm / step) % 2 === 0 : true);
    // X and Y take turns, so both axes get labels.
    const alternate = list => {
      const xs = list.filter(place => place.axis === "x"), ys = list.filter(place => place.axis === "y");
      return Array.from({ length: Math.max(xs.length, ys.length) }, (_, i) => [xs[i], ys[i]]).flat().filter(Boolean);
    };
    const kept = [];
    for (const place of [...alternate(places.filter(major)), ...alternate(places.filter(place => !major(place)))]) {
      if (kept.every(other => Math.hypot(other.x - place.x, other.y - place.y) >= gap)) kept.push(place);
    }
    return places.filter(place => kept.includes(place));
  }

  const logic = { fitScale, labelPlaces };

  function svg(tag, attrs, parent) {
    const node = root.document.createElementNS(NS, tag);
    for (const [key, value] of Object.entries(attrs || {})) node.setAttribute(key, String(value));
    if (parent) parent.appendChild(node);
    return node;
  }

  /** Text with a dark rounded backing, kept upright when the layer turns and inside the image. */
  function chip(parent, x, y, text, size, turn, { fill = "rgba(23, 19, 16, 0.82)", anchor = "middle", aspect = 1 } = {}) {
    const pad = size * 0.35, width = text.length * size * 0.6 + pad * 2, height = size * 1.45;
    if (!turn) {
      x = Math.min(Math.max(x, anchor === "start" ? 0 : width / 2), anchor === "start" ? 1 - width : 1 - width / 2);
      y = Math.min(Math.max(y, height / 2), aspect - height / 2);
    }
    const g = svg("g", { transform: `rotate(${-turn} ${x} ${y})` }, parent);
    const left = anchor === "start" ? x : x - width / 2;
    svg("rect", { x: left, y: y - height / 2, width, height, rx: size * 0.35, fill }, g);
    const label = svg("text", { x: left + pad, y, "font-size": size, "font-weight": 700, fill: "#FFFFFF", "dominant-baseline": "central" }, g);
    label.textContent = text;
    return g;
  }

  function overlay(stage, { t }) {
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
      const { aspect } = view, px = 1 / Math.max(160, shown), size = 12 * px;
      layer.setAttribute("viewBox", `0 0 1 ${aspect}`);
      if (view.render) {
        svg("image", { href: view.render, x: 0, y: 0, width: 1, height: aspect, preserveAspectRatio: "none" }, layer);
      }
      const colour = view.stale ? "rgba(255, 255, 255, 0.45)" : "rgba(255, 255, 255, 0.8)";
      const lines = svg("g", { stroke: colour, "stroke-width": 1.5 * px, "stroke-dasharray": `${6 * px} ${4 * px}`, fill: "none" }, layer);
      for (const line of view.grid?.lines || []) {
        const d = line.segments.map(s => `M${s[0]} ${s[1]}L${s[2]} ${s[3]}`).join("");
        svg("path", { d, stroke: line.axis === "x" ? colour : "rgba(255, 214, 102, 0.85)" }, lines);
      }
      for (const label of labelPlaces(view.grid?.lines, aspect, 64 * px, view.grid?.step_mm)) {
        chip(layer, label.x, label.y, `${label.axis.toUpperCase()} ${label.mm}`, size * 0.9, turn, { aspect });
      }
      if (view.cup) {
        const { x, y } = view.cup, r = 12 * px;
        svg("circle", { cx: x, cy: y, r, fill: "none", stroke: "#2E5BFF", "stroke-width": 4 * px }, layer);
        svg("circle", { cx: x, cy: y, r: 3 * px, fill: "#2E5BFF" }, layer);
        chip(layer, x, y + r + 14 * px, t("wrist.cup", { mm: view.cup.height_mm.toFixed(1) }), size * 1.1, turn,
          { fill: view.stale ? "#8F6200" : "rgba(23, 19, 16, 0.82)", aspect });
      }
      if (view.render) chip(layer, 10 * px, 18 * px, t("wrist.twin"), size, turn, { anchor: "start", fill: "#8F6200" });
    }

    return { update, layer };
  }

  const exported = { logic, overlay };
  root.LabArmView = exported;
  if (typeof module === "object" && module.exports) module.exports = exported;
})(typeof window !== "undefined" ? window : globalThis);
