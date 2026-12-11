/* Stage coordinates on the microscope view, and the search map, for the Motion workspace.
 *
 * A scale (from the Motion state, see orchestrator.stage_image) is a 2 x 2 matrix: row 0 is
 * the image shift of the sample for +1 rotation of stage X, row 1 for stage Y, in image widths
 * along image x (right) and y (down). Image points are in widths from the image centre.
 * The page shows stage coordinates in mm (rotations x mm_per_rotation). */
(function (root) {
  "use strict";

  const NS = "http://www.w3.org/2000/svg";
  const STEPS_MM = [0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10];
  const BARS_UM = [5, 10, 20, 50, 100, 200, 500, 1000, 2000];
  const MAX_TILES = 400;
  const TILE_PX = 240;

  function inverse(m) {
    const det = m[0][0] * m[1][1] - m[0][1] * m[1][0];
    if (!Number.isFinite(det) || Math.abs(det) < 1e-9) return null;
    return [[m[1][1] / det, -m[0][1] / det], [-m[1][0] / det, m[0][0] / det]];
  }

  function validScale(m) {
    return Array.isArray(m) && m.length === 2 && m.every(row => Array.isArray(row) && row.length === 2 && row.every(Number.isFinite))
      && inverse(m) !== null;
  }

  // row vector u times matrix m
  const times = (u, m) => [u[0] * m[0][0] + u[1] * m[1][0], u[0] * m[0][1] + u[1] * m[1][1]];

  /** The stage position (rotations) that puts image point u (widths from centre) at the centre. */
  function pixelToStage(m, pos, u) {
    const inv = inverse(m);
    const d = times(u, inv);
    return { x: pos.x - d[0], y: pos.y - d[1] };
  }

  /** The image point (widths from centre) of a stage position, seen from pos. */
  function stageToPixel(m, pos, target) {
    const s = times([target.x - pos.x, target.y - pos.y], m);
    return [-s[0], -s[1]];
  }

  /** The field size in mm: [mm across the image width, mm across the image height]. */
  function fieldMm(m, aspect, mmPerRot) {
    const inv = inverse(m);
    const across = u => Math.hypot(...times(u, inv)) * mmPerRot;
    return [across([1, 0]), across([0, aspect])];
  }

  /** Clip the line {u : a . u = c} to the box [x0, x1] x [y0, y1]. Returns 2 points or null. */
  function clipLine(a, c, box) {
    const [x0, y0, x1, y1] = box, points = [];
    const add = p => { if (!points.some(q => Math.hypot(q[0] - p[0], q[1] - p[1]) < 1e-9)) points.push(p); };
    if (Math.abs(a[1]) > 1e-12) for (const x of [x0, x1]) { const y = (c - a[0] * x) / a[1]; if (y >= y0 - 1e-9 && y <= y1 + 1e-9) add([x, y]); }
    if (Math.abs(a[0]) > 1e-12) for (const y of [y0, y1]) { const x = (c - a[1] * y) / a[0]; if (x >= x0 - 1e-9 && x <= x1 + 1e-9) add([x, y]); }
    return points.length >= 2 ? points.slice(0, 2) : null;
  }

  /** The grid step in mm: the largest step that gives at least `count` lines across `span` mm. */
  function gridStep(span, count = 4) {
    let step = STEPS_MM[0];
    for (const value of STEPS_MM) if (span / value >= count) step = value;
    return step;
  }

  /** Lines of constant stage X and Y (mm) over an image of height `aspect` widths.
   * Points are in widths from the top-left corner. */
  function gridLines(m, pos, aspect, mmPerRot) {
    const inv = inverse(m);
    if (!inv) return { step: null, lines: [] };
    const [w] = fieldMm(m, aspect, mmPerRot);
    const step = gridStep(w);
    const box = [-0.5, -aspect / 2, 0.5, aspect / 2];
    const lines = [];
    for (const [axis, k] of [["x", 0], ["y", 1]]) {
      // stage(u) = pos - (u . inv[:, k]); a line of value v: (u . inv[:, k]) = pos - v
      const a = [inv[0][k], inv[1][k]], here = (axis === "x" ? pos.x : pos.y);
      const corners = [[box[0], box[1]], [box[2], box[1]], [box[0], box[3]], [box[2], box[3]]].map(u => (here - (u[0] * a[0] + u[1] * a[1])) * mmPerRot);
      const low = Math.min(...corners), high = Math.max(...corners);
      for (let v = Math.ceil(low / step - 1e-9) * step; v <= high + 1e-9; v += step) {
        const ends = clipLine(a, here - v / mmPerRot, box);
        if (ends) lines.push({ axis, mm: Math.round(v / step) * step, a: [ends[0][0] + 0.5, ends[0][1] + aspect / 2], b: [ends[1][0] + 0.5, ends[1][1] + aspect / 2] });
      }
    }
    return { step, lines };
  }

  /** A scale bar of about 1/5 of the image width: { um, length } with length in widths. */
  function scaleBar(m, mmPerRot) {
    const umPerWidth = fieldMm(m, 1, mmPerRot)[0] * 1000;
    let um = BARS_UM[0];
    for (const value of BARS_UM) if (value <= umPerWidth / 5) um = value;
    return { um, length: um / umPerWidth };
  }

  /** The map plane: the image of the sample at the reference scale, in widths. */
  function planePoint(ref, pos) {
    const s = times([pos.x, pos.y], ref);
    return [-s[0], -s[1]];
  }

  function planeToStage(ref, point) {
    const d = times([-point[0], -point[1]], inverse(ref));
    return { x: d[0], y: d[1] };
  }

  /** The affine that draws one tile of scale m, taken at pos, on the map plane:
   * plane = centre + u . (inv(m) . ref) for image points u. */
  function tileAffine(ref, m, pos) {
    const inv = inverse(m);
    const k = [[inv[0][0] * ref[0][0] + inv[0][1] * ref[1][0], inv[0][0] * ref[0][1] + inv[0][1] * ref[1][1]],
      [inv[1][0] * ref[0][0] + inv[1][1] * ref[1][0], inv[1][0] * ref[0][1] + inv[1][1] * ref[1][1]]];
    return { centre: planePoint(ref, pos), k };
  }

  /** The plane box around tiles and the current field, with a margin and a minimum span. */
  function fitBox(rects, minSpan) {
    const xs = rects.flatMap(r => r.map(p => p[0])), ys = rects.flatMap(r => r.map(p => p[1]));
    if (!xs.length) return null;
    let x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const pad = Math.max(x1 - x0, y1 - y0) * 0.08;
    x0 -= pad; x1 += pad; y0 -= pad; y1 += pad;
    const grow = (lo, hi) => { const mid = (lo + hi) / 2, half = Math.max(hi - lo, minSpan) / 2; return [mid - half, mid + half]; };
    [x0, x1] = grow(x0, x1); [y0, y1] = grow(y0, y1);
    return [x0, y0, x1, y1];
  }

  function corners(affine, aspect) {
    return [[-0.5, -aspect / 2], [0.5, -aspect / 2], [0.5, aspect / 2], [-0.5, aspect / 2]]
      .map(u => { const d = times(u, affine.k); return [affine.centre[0] + d[0], affine.centre[1] + d[1]]; });
  }

  /** Rulers for the microscope grid: X lines where they meet the top edge, Y lines the left edge. */
  function edgeRulers(grid, aspect) {
    const digits = grid.step < 0.1 ? 2 : 1, near = 1e-6;
    const ends = (axis, test) => grid.lines.filter(line => line.axis === axis)
      .map(line => ({ line, end: [line.a, line.b].find(test) })).filter(item => item.end)
      .map(({ line, end }) => ({ x: end[0], y: end[1], mm: line.mm }));
    return [
      { axis: "x", edge: "top", digits, ticks: ends("x", p => p[1] <= near) },
      { axis: "y", edge: "left", digits, ticks: ends("y", p => p[0] <= near) },
    ].filter(ruler => ruler.ticks.length);
  }

  const logic = { inverse, validScale, pixelToStage, stageToPixel, fieldMm, clipLine, gridStep, gridLines, scaleBar, planePoint, planeToStage, tileAffine, fitBox, corners, edgeRulers };

  // Microscope overlay ---------------------------------------------------------------

  function svg(tag, attrs, parent) {
    const node = root.document.createElementNS(NS, tag);
    for (const [key, value] of Object.entries(attrs || {})) node.setAttribute(key, String(value));
    if (parent) parent.appendChild(node);
    return node;
  }

  /** Text with a dark rounded backing, sized in image widths. */
  function chip(parent, x, y, text, size, { anchor = "start", fill = "rgba(23, 19, 16, 0.8)", color = "#FFFFFF" } = {}) {
    const g = svg("g", {}, parent);
    const pad = size * 0.35, width = text.length * size * 0.6 + pad * 2, height = size * 1.45;
    const left = anchor === "end" ? x - width : anchor === "middle" ? x - width / 2 : x;
    svg("rect", { x: left, y: y - height / 2, width, height, rx: size * 0.35, fill }, g);
    const label = svg("text", { x: left + pad, y, "font-size": size, "font-weight": 700, fill: color, "dominant-baseline": "central" }, g);
    label.textContent = text;
    return g;
  }

  /** A grid layer on one microscope tile stage. update(view) redraws it; view is null to hide. */
  function overlay(stage, { onPick, t }) {
    if (!stage || !root.document?.createElementNS) return null;
    const layer = svg("svg", { class: "mo-scope", "aria-hidden": "true", preserveAspectRatio: "xMidYMid meet" });
    stage.appendChild(layer);
    let current = null;
    const point = event => {
      if (!current) return null;
      const rect = layer.getBoundingClientRect(), aspect = current.aspect;
      const scale = Math.min(rect.width, rect.height / aspect);
      if (!(scale > 0)) return null;
      const left = rect.left + (rect.width - scale) / 2, top = rect.top + (rect.height - scale * aspect) / 2;
      const u = [(event.clientX - left) / scale - 0.5, (event.clientY - top) / scale - aspect / 2];
      return Math.abs(u[0]) <= 0.5 && Math.abs(u[1]) <= aspect / 2 ? u : null;
    };
    stage.addEventListener("dblclick", event => {
      if (!current?.pickable) return;
      const u = point(event);
      if (!u) return;
      event.preventDefault?.(); event.stopPropagation?.();
      onPick(pixelToStage(current.scale, current.pos, u));
    });
    function update(view) {
      current = view;
      while (layer.firstChild) layer.removeChild(layer.firstChild);
      stage.classList.toggle("mo-scope-pick", Boolean(view?.pickable));
      stage.title = view?.pickable ? t("scope.hint") : "";
      if (!view) { layer.style.display = "none"; return; }
      layer.style.display = "";
      // Text keeps its screen size: s is 13 px in image widths.
      // The frame fills the layer's width or height ("meet"); px is 1 screen pixel in image widths.
      const { aspect } = view, rect = layer.getBoundingClientRect?.() || {};
      const shown = rect.width > 0 && rect.height > 0 ? Math.min(rect.width, rect.height / aspect) : 640;
      const px = 1 / Math.max(240, shown), s = 12 * px;
      layer.setAttribute("viewBox", `0 0 1 ${aspect}`);
      const top = svg("g", {}, layer);
      if (view.scale && view.pos) {
        const grid = gridLines(view.scale, view.pos, aspect, view.mmPerRot);
        // Thin grid lines; the values are on 2 edge rulers: X on the top edge, Y on the left.
        const lines = svg("g", { stroke: "#FFFFFF", "stroke-opacity": 0.35, "stroke-width": px }, layer);
        for (const line of grid.lines) svg("line", { x1: line.a[0], y1: line.a[1], x2: line.b[0], y2: line.b[1] }, lines);
        for (const ruler of edgeRulers(grid, aspect)) root.LabRuler?.draw(layer, ruler, { aspect, px, colour: "#FFFFFF", step: grid.step });
        const c = [0.5, aspect / 2], arm = 26 * px, gap = 7 * px;
        for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
          svg("line", { x1: c[0] + dx * gap, y1: c[1] + dy * gap, x2: c[0] + dx * arm, y2: c[1] + dy * arm, stroke: "#2E5BFF", "stroke-width": 4 * px, "stroke-linecap": "round" }, top);
        }
        svg("circle", { cx: c[0], cy: c[1], r: 3 * px, fill: "#2E5BFF" }, top);
        // Scale bar: top right, below the lens. The bottom stays free for the tile buttons.
        const bar = scaleBar(view.scale, view.mmPerRot), y = (root.LabRuler?.logic.BAND_PX || 18) * px + 46 * px, right = 1 - 12 * px;
        svg("rect", { x: right - bar.length, y, width: bar.length, height: 5 * px, rx: 2 * px, fill: "#FFFFFF", stroke: "rgba(0, 0, 0, 0.6)", "stroke-width": px }, top);
        chip(top, right, y - 12 * px, bar.um >= 1000 ? `${bar.um / 1000} mm` : `${bar.um} µm`, s * 0.85, { anchor: "end" });
        if (view.target) {
          const u = stageToPixel(view.scale, view.pos, view.target), x = u[0] + 0.5, ty = u[1] + aspect / 2;
          if (x > -0.05 && x < 1.05 && ty > -0.05 && ty < aspect + 0.05) {
            svg("line", { x1: c[0], y1: c[1], x2: x, y2: ty, stroke: "#8AA8FF", "stroke-width": 3 * px, "stroke-dasharray": `${8 * px} ${5 * px}` }, top);
            svg("circle", { cx: x, cy: ty, r: 14 * px, fill: "none", stroke: "#8AA8FF", "stroke-width": 4 * px }, top);
          }
        }
      }
      // Readout: loud, top left below the X ruler. Lens: top right. The bottom stays free.
      const band = (root.LabRuler?.logic.BAND_PX || 18) * px;
      if (view.readout) chip(top, band + 10 * px, band + 16 * px, view.readout, s * 1.25, { fill: view.stale ? "#8F6200" : "rgba(23, 19, 16, 0.8)" });
      if (view.lens) chip(top, 1 - 10 * px, band + 16 * px, view.lens, s * 1.05, { anchor: "end", fill: view.warn ? "#8F6200" : "rgba(23, 19, 16, 0.8)" });
    }
    return { update, layer };
  }

  // Search map ------------------------------------------------------------------------

  /** The search map: tiles of settled microscope frames placed at their stage positions.
   * draw(view) redraws it. addTile(source, pos, scale, aspect) copies 1 frame. */
  function searchMap(host, { onPick, t }) {
    const canvas = root.document.createElement("canvas");
    canvas.className = "mo-map-canvas";
    host.appendChild(canvas);
    const tiles = [];
    let last = null, box = null, ref = null;
    function addTile(source, pos, scale, aspect) {
      if (!ref) ref = scale;
      const affine = tileAffine(ref, scale, pos);
      // The tile keeps the middle 80% of the frame: the edges are dark and soft.
      const width = TILE_PX, height = Math.round(TILE_PX * aspect), keep = 0.8;
      const sw = source.videoWidth || source.naturalWidth || source.width, sh = source.videoHeight || source.naturalHeight || source.height;
      if (!(sw > 1 && sh > 1)) return false;
      const image = root.document.createElement("canvas");
      image.width = width; image.height = height;
      try { image.getContext("2d").drawImage(source, sw * (1 - keep) / 2, sh * (1 - keep) / 2, sw * keep, sh * keep, 0, 0, width, height); } catch { return false; }
      // A new frame at the same place and scale replaces the old one.
      const key = JSON.stringify(scale);
      const near = tiles.findIndex(tile => tile.scale === key && Math.hypot(tile.affine.centre[0] - affine.centre[0], tile.affine.centre[1] - affine.centre[1]) < 0.15);
      if (near >= 0) tiles.splice(near, 1);
      tiles.push({ image, affine, scale: key, aspect, keep });
      if (tiles.length > MAX_TILES) tiles.shift();
      if (last) draw(last);
      return true;
    }
    function clear() { tiles.length = 0; ref = null; if (last) draw(last); }
    function draw(view) {
      last = view;
      if (!ref && view?.scale) ref = view.scale;
      const width = Math.max(1, Math.round(host.clientWidth || 320)), height = Math.round(width * 0.8);
      const ratio = root.devicePixelRatio || 1;
      if (canvas.width !== Math.round(width * ratio)) { canvas.width = Math.round(width * ratio); canvas.height = Math.round(height * ratio); }
      canvas.style.height = height + "px";
      const ctx = canvas.getContext("2d");
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.fillStyle = "#171310";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      if (!ref) { box = null; return; }
      const aspect = view?.aspect || 0.75;
      const field = view?.scale && view.pos ? corners(tileAffine(ref, view.scale, view.pos), aspect) : null;
      const rects = tiles.map(tile => corners(tile.affine, tile.aspect).map(p => [
        tile.affine.centre[0] + (p[0] - tile.affine.centre[0]) * tile.keep, tile.affine.centre[1] + (p[1] - tile.affine.centre[1]) * tile.keep]));
      if (field) rects.push(field);
      const fit = fitBox(rects, 3);
      if (!fit) { box = null; return; }
      // Keep the aspect of the canvas.
      let [x0, y0, x1, y1] = fit;
      const want = height / width;
      if ((y1 - y0) / (x1 - x0) < want) { const mid = (y0 + y1) / 2, half = (x1 - x0) * want / 2; y0 = mid - half; y1 = mid + half; }
      else { const mid = (x0 + x1) / 2, half = (y1 - y0) / want / 2; x0 = mid - half; x1 = mid + half; }
      box = [x0, y0, x1, y1];
      const k = canvas.width / (x1 - x0);
      const toScreen = p => [(p[0] - x0) * k, (p[1] - y0) * k];
      for (const tile of tiles) {
        const { centre, k: a } = tile.affine, w = tile.image.width / tile.keep;
        ctx.setTransform(a[0][0] * k / w, a[0][1] * k / w, a[1][0] * k / w, a[1][1] * k / w, (centre[0] - x0) * k, (centre[1] - y0) * k);
        ctx.drawImage(tile.image, -w / 2, -tile.image.height / 2);
      }
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      // Grid in stage mm.
      const mm = view?.mmPerRot || 5;
      const stageAt = (px, py) => planeToStage(ref, [x0 + px / k, y0 + py / k]);
      const span = Math.hypot(stageAt(canvas.width, 0).x - stageAt(0, 0).x, stageAt(canvas.width, 0).y - stageAt(0, 0).y) * mm;
      const step = gridStep(span, 3);
      const font = Math.round(12 * ratio);
      ctx.font = `700 ${font}px system-ui, sans-serif`;
      ctx.lineWidth = ratio;
      ctx.setLineDash([4 * ratio, 4 * ratio]);
      const inv = inverse(ref);
      for (const [axis, col] of [["x", 0], ["y", 1]]) {
        // stage = -(plane . inv): a line of value v satisfies plane . inv[:, col] = -v / mm
        const a = [inv[0][col], inv[1][col]];
        const values = [[0, 0], [canvas.width, 0], [0, canvas.height], [canvas.width, canvas.height]].map(([px, py]) => stageAt(px, py)[axis] * mm);
        for (let v = Math.ceil(Math.min(...values) / step - 1e-9) * step; v <= Math.max(...values) + 1e-9; v += step) {
          const ends = clipLine(a, -v / mm, box);
          if (!ends) continue;
          const [p, q] = ends.map(toScreen);
          ctx.strokeStyle = "rgba(255, 255, 255, 0.45)";
          ctx.beginPath(); ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); ctx.stroke();
          const label = `${axis.toUpperCase()} ${(Math.round(v / step) * step).toFixed(step < 1 ? 1 : 0)}`;
          const at = axis === "x" ? (p[1] < q[1] ? p : q) : (p[0] < q[0] ? p : q);
          // Labels leave the top-left corner free, where the X and Y labels would meet.
          if (axis === "x" ? at[0] < 4 * font : at[1] < 3 * font) continue;
          const tx = axis === "x" ? Math.min(Math.max(at[0] - font, 2 * ratio), canvas.width - 4 * font) : 4 * ratio;
          const ty = axis === "x" ? font + 4 * ratio : Math.min(Math.max(at[1] + font / 3, 2 * font), canvas.height - 4 * ratio);
          ctx.fillStyle = "rgba(23, 19, 16, 0.8)";
          ctx.fillRect(tx - 3 * ratio, ty - font, ctx.measureText(label).width + 6 * ratio, font + 5 * ratio);
          ctx.fillStyle = "#FFFFFF";
          ctx.fillText(label, tx, ty);
        }
      }
      ctx.setLineDash([]);
      if (field) {
        const pts = field.map(toScreen);
        ctx.strokeStyle = "#2E5BFF"; ctx.lineWidth = 3 * ratio; ctx.fillStyle = "rgba(46, 91, 255, 0.14)";
        ctx.beginPath(); pts.forEach((p, i) => (i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1]))); ctx.closePath(); ctx.fill(); ctx.stroke();
      }
      if (view?.target) {
        const p = toScreen(planePoint(ref, view.target));
        ctx.strokeStyle = "#8AA8FF"; ctx.lineWidth = 3 * ratio;
        ctx.beginPath(); ctx.arc(p[0], p[1], 9 * ratio, 0, Math.PI * 2); ctx.stroke();
      }
    }
    canvas.addEventListener("dblclick", event => {
      if (!box || !last?.pickable) return;
      const rect = canvas.getBoundingClientRect();
      if (!(rect.width > 0)) return;
      const px = (event.clientX - rect.left) / rect.width, py = (event.clientY - rect.top) / rect.height;
      event.preventDefault?.();
      onPick(planeToStage(ref, [box[0] + px * (box[2] - box[0]), box[1] + py * (box[3] - box[1])]));
    });
    const api = { draw, addTile, clear, canvas, count: () => tiles.length };
    canvas.stageMap = api;  // Screenshot and test scripts reach the map through its canvas.
    canvas.title = t("map.hint");
    return api;
  }

  const exported = { logic, overlay, searchMap };
  root.LabStageMap = exported;
  if (typeof module === "object" && module.exports) module.exports = exported;
})(typeof window !== "undefined" ? window : globalThis);
