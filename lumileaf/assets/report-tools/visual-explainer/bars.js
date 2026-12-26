var VisualExplainer = (() => {
  var __defProp = Object.defineProperty;
  var __defProps = Object.defineProperties;
  var __getOwnPropDesc = Object.getOwnPropertyDescriptor;
  var __getOwnPropDescs = Object.getOwnPropertyDescriptors;
  var __getOwnPropNames = Object.getOwnPropertyNames;
  var __getOwnPropSymbols = Object.getOwnPropertySymbols;
  var __hasOwnProp = Object.prototype.hasOwnProperty;
  var __propIsEnum = Object.prototype.propertyIsEnumerable;
  var __defNormalProp = (obj, key, value) => key in obj ? __defProp(obj, key, { enumerable: true, configurable: true, writable: true, value }) : obj[key] = value;
  var __spreadValues = (a, b) => {
    for (var prop in b || (b = {}))
      if (__hasOwnProp.call(b, prop))
        __defNormalProp(a, prop, b[prop]);
    if (__getOwnPropSymbols)
      for (var prop of __getOwnPropSymbols(b)) {
        if (__propIsEnum.call(b, prop))
          __defNormalProp(a, prop, b[prop]);
      }
    return a;
  };
  var __spreadProps = (a, b) => __defProps(a, __getOwnPropDescs(b));
  var __export = (target, all) => {
    for (var name in all)
      __defProp(target, name, { get: all[name], enumerable: true });
  };
  var __copyProps = (to, from, except, desc) => {
    if (from && typeof from === "object" || typeof from === "function") {
      for (let key of __getOwnPropNames(from))
        if (!__hasOwnProp.call(to, key) && key !== except)
          __defProp(to, key, { get: () => from[key], enumerable: !(desc = __getOwnPropDesc(from, key)) || desc.enumerable });
    }
    return to;
  };
  var __toCommonJS = (mod) => __copyProps(__defProp({}, "__esModule", { value: true }), mod);

  // bars.mjs
  var bars_exports = {};
  __export(bars_exports, {
    render: () => render
  });

  // html.mjs
  var VOID = new Set("area base br col embed hr img input link meta source track wbr".split(" "));
  var ENTITIES = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: "\xA0" };
  var decode = (s) => s.replace(/&(#x[\da-f]+|#\d+|\w+);/gi, (m, e) => {
    var _a;
    return e[0] === "#" ? String.fromCodePoint(e[1].toLowerCase() === "x" ? parseInt(e.slice(2), 16) : +e.slice(1)) : (_a = ENTITIES[e.toLowerCase()]) != null ? _a : m;
  });
  var esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  var kids = (n) => n.children.filter((c) => c.name);
  var textOf = (n) => n.text !== void 0 ? n.comment ? "" : decode(n.text) : n.name === "script" || n.name === "style" ? "" : n.children.map(textOf).join("");
  var hasClass = (n, c) => {
    var _a, _b;
    return ((_b = (_a = n.attrs) == null ? void 0 : _a.class) != null ? _b : "").split(/\s+/).includes(c);
  };

  // tags.mjs
  var CH = 8;
  var withUnit = (v, unit) => unit ? "".concat(v).concat(unit.length > 1 ? "\xA0" : "").concat(unit) : v;
  function values(n, { errors, warnings, where }) {
    var _a;
    if (!n.attrs.label) warnings.push("".concat(where(n), ': add label="\u2026", one sentence a screen reader can read instead of the picture'));
    const rows = [];
    for (const k of kids(n)) {
      if (k.name !== "ve-bar") {
        errors.push("".concat(where(k), ": only <ve-bar> belongs in <").concat(n.name, ">"));
        continue;
      }
      const raw = ((_a = k.attrs.value) != null ? _a : "").trim(), value = Number(raw);
      if (raw === "" || !Number.isFinite(value)) errors.push("".concat(where(k), ': value="').concat(raw, '" is not a number'));
      else if (value < 0) errors.push("".concat(where(k), ': value="').concat(raw, '" is negative; bars start at zero'));
      else rows.push({ raw, value, name: textOf(k).trim(), hot: "hot" in k.attrs });
    }
    if (!rows.length && !kids(n).length) errors.push("".concat(where(n), ': needs at least one <ve-bar value="\u2026">'));
    return rows;
  }
  function bars(n, ctx) {
    const rows = values(n, ctx), unit = n.attrs.unit || "";
    let max = Math.max(0, ...rows.map((r) => r.value));
    if (n.attrs.max !== void 0) {
      const m = Number(n.attrs.max);
      if (!Number.isFinite(m) || m <= 0) ctx.errors.push("".concat(ctx.where(n), ': max="').concat(n.attrs.max, '" must be a number above zero'));
      else if (m < max) ctx.errors.push("".concat(ctx.where(n), ': max="').concat(n.attrs.max, '" is below the largest value, ').concat(max));
      else max = m;
    }
    if (!rows.length) return "";
    const shared = n.attrs.max !== void 0;
    if (shared) for (const r of rows) {
      if (r.name.length > 9) ctx.errors.push("".concat(ctx.where(n), ': "').concat(r.name, '" is longer than 9 characters, the label column of a shared scale'));
      if (withUnit(r.raw, unit).length > 6) ctx.errors.push("".concat(ctx.where(n), ': "').concat(withUnit(r.raw, unit), '" is longer than 6 characters, the value column of a shared scale'));
    }
    const labelW = shared ? 9 * CH + 12 : Math.max(...rows.map((r) => r.name.length)) * CH + 12;
    const valueW = shared ? 6 * CH + 8 : Math.max(...rows.map((r) => withUnit(r.raw, unit).length)) * CH + 8;
    const span = Math.max(240 - labelW - valueW, 60), width = labelW + span + valueW;
    const svg = rows.map((r, i) => {
      const y = 12 + i * 28, w = max ? Math.round(r.value / max * span * 100) / 100 : 0;
      return '<text y="'.concat(y, '">').concat(esc(r.name), "</text><rect").concat(r.hot ? ' class="hot"' : "", ' x="').concat(labelW, '" y="').concat(y - 7, '" width="').concat(w, '" height="14" rx="2"/><text x="').concat(labelW + w + 8, '" y="').concat(y, '">').concat(esc(withUnit(r.raw, unit)), "</text>");
    }).join("");
    const cap = width > 240 ? ' style="max-width:'.concat(Math.round(width / 240 * 1600) / 100, 'rem"') : "";
    return '<svg class="ve-bars"'.concat(cap, ' viewBox="0 0 ').concat(width, " ").concat(rows.length * 28 - 4, '" role="img" aria-label="').concat(esc(n.attrs.label || ""), '">').concat(svg, "</svg>");
  }
  function waffle(n, { errors, warnings, where }) {
    var _a;
    if (!n.attrs.label) warnings.push("".concat(where(n), ': add label="\u2026", one sentence a screen reader can read instead of the picture'));
    const raw = ((_a = n.attrs.value) != null ? _a : "").trim(), v = Number(raw);
    if (raw === "" || !Number.isInteger(v) || v < 0 || v > 100) {
      errors.push("".concat(where(n), ': value="').concat(raw, '" must be a whole number from 0 to 100'));
      return "";
    }
    const full = Math.floor(v / 10), part = v % 10, cells = [];
    const on = (x, y2, w, h) => w && h && cells.push('<rect x="'.concat(x, '" y="').concat(y2, '" width="').concat(w, '" height="').concat(h, '" fill="url(#ve-w-on)"/>'));
    const off = (x, y2, w, h) => w && h && cells.push('<rect x="'.concat(x, '" y="').concat(y2, '" width="').concat(w, '" height="').concat(h, '" fill="url(#ve-w-off)"/>'));
    on(0, 0, 100, full * 10);
    on(0, full * 10, part * 10, part ? 10 : 0);
    off(part * 10, full * 10, part ? 100 - part * 10 : 0, part ? 10 : 0);
    off(0, (full + (part ? 1 : 0)) * 10, 100, (10 - full - (part ? 1 : 0)) * 10);
    const y = full * 10 + 5;
    const note = n.attrs.note && v < 100 ? '<path class="ann" d="M104 '.concat(y, 'H114"/><text x="118" y="').concat(y, '">').concat(esc(n.attrs.note), "</text>") : "";
    return '<svg class="ve-waffle" viewBox="0 0 170 100" role="img" aria-label="'.concat(esc(n.attrs.label || ""), '">').concat(cells.join("")).concat(note, "</svg>");
  }
  function stack(n, ctx) {
    const rows = values(n, ctx), unit = n.attrs.unit || "";
    const total = rows.reduce((s, r) => s + r.value, 0);
    if (!rows.length) return "";
    if (!total) {
      ctx.errors.push("".concat(ctx.where(n), ": the values add up to zero; there is nothing to split"));
      return "";
    }
    const WIDTH = 800, BAR = 40, ROW = 24;
    let x = 0;
    const segs = rows.map((r) => {
      const w = r.value / total * WIDTH, s = __spreadProps(__spreadValues({}, r), { x, w });
      x += w;
      return s;
    });
    const ends = [];
    for (const s of segs) {
      const text = "".concat(s.name, " ").concat(withUnit(s.raw, unit)), tw = text.length * CH;
      const cx = Math.min(Math.max(s.x + s.w / 2, tw / 2), WIDTH - tw / 2);
      let row = 0;
      while (ends[row] !== void 0 && ends[row] + 12 > cx - tw / 2) row++;
      ends[row] = cx + tw / 2;
      Object.assign(s, { text, cx, row });
    }
    const rowsUsed = ends.length;
    const svg = segs.map((s) => {
      const r = (v) => Math.round(v * 100) / 100;
      const ly = BAR + 22 + s.row * ROW;
      const leader = s.row ? '<path class="ann" d="M'.concat(r(s.x + s.w / 2), " ").concat(BAR, "V").concat(ly - 12, '"/>') : "";
      return "<rect".concat(s.hot ? ' class="hot"' : "", ' x="').concat(r(s.x), '" y="0" width="').concat(r(s.w), '" height="').concat(BAR, '"/>').concat(leader, '<text x="').concat(r(s.cx), '" y="').concat(ly, '">').concat(esc(s.text), "</text>");
    }).join("");
    return '<svg class="ve-svg ve-stack" viewBox="0 0 '.concat(WIDTH, " ").concat(BAR + 30 + (rowsUsed - 1) * ROW, '" role="img" aria-label="').concat(esc(n.attrs.label || ""), '">').concat(svg, "</svg>");
  }
  var TAGS = { "ve-bars": bars, "ve-waffle": waffle, "ve-stack": stack };

  // flow.mjs
  var drawAuto = () => ({ errors: ["models disabled"] });
  var drawModel = drawAuto;
  var W = 140;
  var H = 64;
  var GY = 56;
  var PAD = 16;
  var RX = 14;
  var RT = 30;
  var CH2 = 8.4;
  var ifAttrs = (k, cls = "") => "".concat(k.attrs["data-if"] ? ' data-if="'.concat(esc(k.attrs["data-if"]), '"') : "").concat(cls || k.ifOff ? ' class="'.concat(cls).concat(k.ifOff ? "".concat(cls ? " " : "", "is-if-off") : "", '"') : "");
  var flags = (k, base) => [base, ...["key", "new", "gone", "hot", "async", "breaks", "may-break", "bug-path"].filter((f) => f in k.attrs).map((f) => "is-".concat(f))].join(" ");
  function expandFlow(n, { errors, warnings, where, ref, callout = () => "", page = false, root = process.cwd(), models = true }) {
    var _a, _b, _c;
    const GX = page ? 124 : 84;
    const boxes = /* @__PURE__ */ new Map(), edges = [], scripts = [], regions = /* @__PURE__ */ new Map(), before = errors.length;
    const place = (k, region) => {
      const m = (k.attrs.at || "").match(/^(\d+(?:\.5)?)[\s,]+(\d+(?:\.5)?)$/);
      if (!k.attrs.id || !m) errors.push("".concat(where(k), ': needs id="name" and at="column row", for example at="2 1"'));
      else if (boxes.has(k.attrs.id)) errors.push("".concat(where(k), ': id="').concat(k.attrs.id, '" is used twice'));
      else {
        boxes.set(k.attrs.id, { k, x: PAD + (m[1] - 1) * (W + GX), y: PAD + (m[2] - 1) * (H + GY) });
        region == null ? void 0 : region.ids.push(k.attrs.id);
      }
    };
    for (const k of kids(n)) {
      if (k.name === "ve-node") place(k);
      else if (k.name === "ve-region") {
        const g = { k, ids: [] };
        if (!k.attrs.id || regions.has(k.attrs.id)) errors.push("".concat(where(k), ': needs its own id="part", the part of state() it draws'));
        else regions.set(k.attrs.id, g);
        for (const c of kids(k)) if (c.name === "ve-node") place(c, g);
        else errors.push("".concat(where(c), ": only <ve-node> belongs in <ve-region>"));
        if (!kids(k).some((c) => c.name === "ve-node")) errors.push("".concat(where(k), ": a <ve-region> holds the <ve-node>s of its part; this one has none"));
      } else if (k.name === "ve-edge") edges.push(k);
      else if (k.name === "script" && "model" in k.attrs) {
        if (scripts.length) errors.push("".concat(where(k), ": one model per <ve-flow>"));
        scripts.push(k);
      } else errors.push("".concat(where(k), ': only <ve-node>, <ve-region>, <ve-edge>, and one <script type="text/plain" model> belong in <ve-flow>'));
    }
    if ("auto" in n.attrs) {
      if (!page) errors.push("".concat(where(n), ": auto draws only on a page; in a plan, place the states by hand with <ve-node>"));
      else if (boxes.size || regions.size || edges.length) errors.push("".concat(where(n), ": auto draws the whole walk; remove the nodes, or drop auto"));
      else if (!scripts.length) errors.push("".concat(where(n), ': auto draws the walk of one <script type="text/plain" model>; add it'));
      else if (!n.attrs.label) errors.push("".concat(where(n), ': add label="\u2026", one sentence a screen reader can read instead of the picture'));
      else if (errors.length === before) {
        const a = drawAuto(scripts[0], { root, models, where });
        if (a.errors) errors.push(...a.errors);
        else {
          n.auto = a;
          n.machine = { line: a.line };
        }
      }
      return "";
    }
    for (const [id, { k }] of regions) if (boxes.has(id)) errors.push("".concat(where(k), ': id="').concat(id, '" is also a <ve-node>; an arrow could not tell them apart'));
    for (const e of edges) for (const end of ["from", "to"]) if (!boxes.has(e.attrs[end])) errors.push("".concat(where(e), ": ").concat(end, '="').concat((_a = e.attrs[end]) != null ? _a : "", '" names no <ve-node>'));
    if (!n.attrs.label) warnings.push("".concat(where(n), ': add label="\u2026", one sentence a screen reader can read instead of the picture'));
    if (!boxes.size) {
      errors.push("".concat(where(n), ": needs at least one <ve-node>"));
      return "";
    }
    if (scripts.length && errors.length === before) {
      for (const e of edges) errors.push("".concat(where(e), ": a flow with a model draws its arrows from the walk; remove this <ve-edge>"));
      for (const { k } of boxes.values()) if ("data-s" in k.attrs) errors.push("".concat(where(k), ": a flow with a model takes its steps from the walk; remove data-s"));
      const m = drawModel(scripts[0], new Map([...boxes].map(([id, b]) => [id, b.k])), { root, models, where, regions });
      if (m.errors) {
        errors.push(...m.errors);
        return "";
      }
      for (const [id, attrs] of m.nodes) Object.assign(boxes.get(id).k.attrs, attrs);
      edges.splice(0, edges.length, ...m.edges);
      n.machine = m;
    }
    const pairs = new Set(edges.map((e) => "".concat(e.attrs.from, ">").concat(e.attrs.to)));
    const toks = [];
    const lifts = /* @__PURE__ */ new Map();
    const width = Math.max(...[...boxes.values()].map((b) => b.x)) + W + PAD, height = Math.max(...[...boxes.values()].map((b) => b.y)) + H + PAD;
    const rects = new Map([...regions].filter(([, g]) => g.ids.length).map(([id, g]) => {
      const bs = g.ids.map((i) => boxes.get(i)), x = Math.min(...bs.map((b) => b.x)) - RX, y = Math.min(...bs.map((b) => b.y)) - RT;
      return [id, { k: g.k, ids: g.ids, x, y, w: Math.max(...bs.map((b) => b.x)) + W + RX - x, h: Math.max(...bs.map((b) => b.y)) + H + RX - y }];
    }));
    let lo = 0, hi = width;
    const edgeSvg = edges.filter((e) => (boxes.has(e.attrs.from) || rects.has(e.attrs.from)) && boxes.has(e.attrs.to) && e.attrs.from !== e.attrs.to).map((e) => {
      var _a2, _b2, _c2, _d;
      const a = (_a2 = boxes.get(e.attrs.from)) != null ? _a2 : rects.get(e.attrs.from), b = boxes.get(e.attrs.to), lift = !boxes.has(e.attrs.from);
      let side = 0;
      if (lift) {
        const used = (_b2 = lifts.get(e.attrs.from)) != null ? _b2 : /* @__PURE__ */ new Set(), between = (s) => a.ids.find((id) => boxes.get(id) !== b && boxes.get(id).y === b.y && (s < 0 ? boxes.get(id).x < b.x : boxes.get(id).x > b.x));
        const clear = [-1, 1].filter((s) => !between(s));
        side = (_d = (_c2 = clear.find((s) => !used.has(s))) != null ? _c2 : clear[0]) != null ? _d : -1;
        if (!clear.length) warnings.push("".concat(where(e), ': the arrow "').concat(e.attrs.label, '" lifted to ').concat(e.attrs.to, " would run under ").concat(between(-1), "; put ").concat(e.attrs.to, ' at the end of its row in region "').concat(e.attrs.from, '"'));
        else if (used.has(side)) warnings.push("".concat(where(e), ': two lifted arrows leave region "').concat(e.attrs.from, '" on its ').concat(side < 0 ? "left" : "right", "; put ").concat(e.attrs.to, " at the other end of its row"));
        lifts.set(e.attrs.from, used.add(side));
      }
      const off = pairs.has("".concat(e.attrs.to, ">").concat(e.attrs.from)) ? e.attrs.from < e.attrs.to ? -12 : 12 : 0;
      const [ax, ay, bx, by] = [a.x + W / 2, a.y + H / 2, b.x + W / 2, b.y + H / 2];
      const x1 = bx > ax ? a.x + W : a.x, y2 = by > ay ? b.y : b.y + H;
      let d, mx, my, vertical = false;
      if (lift) {
        const out = Math.abs(a.y + a.h / 2 - by) < 20 ? a.y + a.h - 8 : a.y + a.h / 2, edge = side < 0 ? a.x : a.x + a.w;
        d = "M".concat(edge, " ").concat(out, "H").concat(edge + side * 32, "V").concat(by, "H").concat(side < 0 ? b.x : b.x + W);
        mx = edge + side * 32;
        my = (out + by) / 2;
        vertical = true;
      } else if (ay === by) {
        const x2 = bx > ax ? b.x : b.x + W;
        d = "M".concat(x1, " ").concat(ay + off, "H").concat(x2);
        mx = (x1 + x2) / 2;
        my = ay + off;
      } else if (ax === bx) {
        const y1 = by > ay ? a.y + H : a.y;
        d = "M".concat(ax + off, " ").concat(y1, "V").concat(y2);
        mx = ax + off;
        my = (y1 + y2) / 2;
        vertical = true;
      } else {
        d = "M".concat(x1, " ").concat(ay + off, "H").concat(bx + off, "V").concat(y2);
        mx = (x1 + bx) / 2;
        my = ay + off;
      }
      const r = ref(e);
      const draw = page && e.attrs["data-s"] && !/^\s*0\b/.test(e.attrs["data-s"]) ? ' pathLength="1"' : "";
      if (page && e.attrs["data-s"]) toks.push('<circle class="ve-tok" data-s="'.concat(esc(e.attrs["data-s"]), '" r="5" style="offset-path: path(\'').concat(d, "')\"/>"));
      if (page && e.attrs.label && !vertical && e.attrs.label.length * CH2 > Math.abs(bx - ax) - W - 8) warnings.push("".concat(where(e), ': label="').concat(e.attrs.label, '" is wider than the gap between its boxes; shorten it'));
      const left = lift ? side < 0 : vertical && off < 0, lx = vertical ? left ? mx - 8 : mx + 8 : mx;
      if (vertical && e.attrs.label) {
        const span = e.attrs.label.length * CH2 + 4;
        if (left) lo = Math.min(lo, lx - span);
        else hi = Math.max(hi, lx + span);
      }
      const label = e.attrs.label ? '<text class="ve-el'.concat(vertical ? left ? " l" : " r" : "", '"').concat(r, ' x="').concat(lx, '" y="').concat(vertical ? my + 5 : off > 0 ? my + 17 : my - 9, '">').concat(esc(e.attrs.label), "</text>") : "";
      return "<g".concat(ifAttrs(e), '><path class="').concat(flags(e, "ve-e"), '"').concat(r).concat(draw, ' d="').concat(d, '"/>').concat(label).concat("gone" in e.attrs ? '<text class="ve-x" x="'.concat(mx, '" y="').concat(my, '">\u2715</text>') : "", "</g>");
    });
    const nodeSvg = [], callouts = [];
    for (const { k, x, y } of boxes.values()) {
      const db = k.attrs.shape === "db", subs = kids(k).filter((s) => s.name === "small");
      if (k.attrs.sub) subs.unshift({ attrs: {}, children: [{ text: esc(k.attrs.sub) }] });
      const title = k.children.filter((c) => c.name !== "small").map(textOf).join("").trim();
      const ty = (subs.length ? 25 : 32) + (db ? 6 : 0);
      const shape = db ? '<path class="sh" d="M0 8V56A'.concat(W / 2, " 8 0 0 0 ").concat(W, ' 56V8"/><ellipse class="sh lid" cx="').concat(W / 2, '" cy="8" rx="').concat(W / 2, '" ry="8"/>') : '<rect class="sh" width="'.concat(W, '" height="').concat(H, '" rx="6"/>');
      const subSvg = subs.map((s) => "<text".concat(ifAttrs(s, hasClass(s, "is-if-off") ? "sub is-if-off" : "sub"), ' x="').concat(W / 2, '" y="').concat(ty + 21, '">').concat(esc(textOf(s).trim()), "</text>")).join("");
      nodeSvg.push("<g".concat(ifAttrs(k, flags(k, "ve-n"))).concat(ref(k), ' transform="translate(').concat(x, " ").concat(y, ')">').concat(shape, '<text x="').concat(W / 2, '" y="').concat(ty, '">').concat(esc(title), "</text>").concat(subSvg, "</g>"));
      callouts.push(callout(k, x, y));
    }
    const x0 = Math.floor(lo), w = Math.ceil(hi) - x0;
    const y0 = Math.min(0, ...[...rects.values()].map((r) => r.y - 4));
    const regionSvg = [...rects].map(([id, r]) => '<rect class="ve-bnd" x="'.concat(r.x, '" y="').concat(r.y, '" width="').concat(r.w, '" height="').concat(r.h, '" rx="8"/><text class="ve-bnd-t" x="').concat(r.x + 12, '" y="').concat(r.y + 20, '">').concat(esc(r.k.attrs.label || id), "</text>"));
    const size = page ? ' ve-flow" style="--min: '.concat(Math.ceil(w * 12 / 14), "px; --max: ").concat(Math.round(w * 1.3), "px") : "";
    return '<div class="frame"><svg class="ve-svg'.concat(size, '" viewBox="').concat(x0, " ").concat(y0, " ").concat(w, " ").concat(height - y0, '" role="img" aria-label="').concat(esc(n.attrs.label || ""), '">').concat(regionSvg.join("")).concat(edgeSvg.join("")).concat(toks.join("")).concat(nodeSvg.join("")).concat(callouts.join(""), "</svg></div>").concat((_c = (_b = n.machine) == null ? void 0 : _b.proof) != null ? _c : "");
  }

  // bars.mjs
  function render(rows, title, unit, kind = "bars") {
    const ctx = { errors: [], warnings: [], where: () => "report" };
    let svg;
    if (kind === "flow" || kind === "replay") {
      const children = [];
      for (let i = 0; i < rows.length; ++i) {
        const step = kind === "replay" ? { "data-s": String(i + 1) } : {};
        const pair = Math.floor(i / 2);
        const col = (pair % 2 ? 1 - i % 2 : i % 2) + 1;
        const label = rows[i][0];
        const cells = (s) => Array.from(s).reduce((w, c) => w + (c.codePointAt(0) > 255 ? 2 : 1), 0);
        const width = cells(label);
        let split = label.length;
        if (width > 16) {
          let best = Infinity;
          for (let k = 1; k < label.length; k++) {
            const a = cells(label.slice(0, k)), b = width - a;
            const cost = Math.abs(a - b) + (/\s/.test(label[k]) ? 0 : 4);
            if (a <= 16 && b <= 16 && cost <= best) {
              best = cost;
              split = k;
            }
          }
        }
        children.push({
          name: "ve-node",
          attrs: __spreadValues({ id: String(i), at: col + " " + (pair + 1), sub: label.slice(split) }, step),
          children: [{ text: esc(label.slice(0, split)) }]
        });
        if (i) children.push({ name: "ve-edge", attrs: __spreadValues({ from: String(i - 1), to: String(i) }, step), children: [] });
      }
      svg = expandFlow({ attrs: { label: title }, children }, __spreadProps(__spreadValues({}, ctx), {
        root: "",
        models: false,
        page: true,
        ref: (k) => k.attrs["data-s"] ? ' data-s="' + k.attrs["data-s"] + '"' : ""
      }));
    } else {
      const children = rows.map(([name2, value]) => ({
        name: "ve-bar",
        attrs: { value },
        children: [{ text: esc(name2) }]
      }));
      const name = "ve-" + kind;
      svg = TAGS[name]({ name, attrs: { label: title, unit, value: rows[0][1] }, children }, ctx);
    }
    return ctx.errors.length ? "" : svg;
  }
  return __toCommonJS(bars_exports);
})();
