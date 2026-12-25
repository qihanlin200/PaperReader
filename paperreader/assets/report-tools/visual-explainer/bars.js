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

  // tags.mjs
  var CH = 8;
  var withUnit = (v, unit) => unit ? `${v}${unit.length > 1 ? "\xA0" : ""}${unit}` : v;
  function values(n, { errors, warnings, where }) {
    var _a;
    if (!n.attrs.label) warnings.push(`${where(n)}: add label="\u2026", one sentence a screen reader can read instead of the picture`);
    const rows = [];
    for (const k of kids(n)) {
      if (k.name !== "ve-bar") {
        errors.push(`${where(k)}: only <ve-bar> belongs in <${n.name}>`);
        continue;
      }
      const raw = ((_a = k.attrs.value) != null ? _a : "").trim(), value = Number(raw);
      if (raw === "" || !Number.isFinite(value)) errors.push(`${where(k)}: value="${raw}" is not a number`);
      else if (value < 0) errors.push(`${where(k)}: value="${raw}" is negative; bars start at zero`);
      else rows.push({ raw, value, name: textOf(k).trim(), hot: "hot" in k.attrs });
    }
    if (!rows.length && !kids(n).length) errors.push(`${where(n)}: needs at least one <ve-bar value="\u2026">`);
    return rows;
  }
  function bars(n, ctx) {
    const rows = values(n, ctx), unit = n.attrs.unit || "";
    let max = Math.max(0, ...rows.map((r) => r.value));
    if (n.attrs.max !== void 0) {
      const m = Number(n.attrs.max);
      if (!Number.isFinite(m) || m <= 0) ctx.errors.push(`${ctx.where(n)}: max="${n.attrs.max}" must be a number above zero`);
      else if (m < max) ctx.errors.push(`${ctx.where(n)}: max="${n.attrs.max}" is below the largest value, ${max}`);
      else max = m;
    }
    if (!rows.length) return "";
    const shared = n.attrs.max !== void 0;
    if (shared) for (const r of rows) {
      if (r.name.length > 9) ctx.errors.push(`${ctx.where(n)}: "${r.name}" is longer than 9 characters, the label column of a shared scale`);
      if (withUnit(r.raw, unit).length > 6) ctx.errors.push(`${ctx.where(n)}: "${withUnit(r.raw, unit)}" is longer than 6 characters, the value column of a shared scale`);
    }
    const labelW = shared ? 9 * CH + 12 : Math.max(...rows.map((r) => r.name.length)) * CH + 12;
    const valueW = shared ? 6 * CH + 8 : Math.max(...rows.map((r) => withUnit(r.raw, unit).length)) * CH + 8;
    const span = Math.max(240 - labelW - valueW, 60), width = labelW + span + valueW;
    const svg = rows.map((r, i) => {
      const y = 12 + i * 28, w = max ? Math.round(r.value / max * span * 100) / 100 : 0;
      return `<text y="${y}">${esc(r.name)}</text><rect${r.hot ? ' class="hot"' : ""} x="${labelW}" y="${y - 7}" width="${w}" height="14" rx="2"/><text x="${labelW + w + 8}" y="${y}">${esc(withUnit(r.raw, unit))}</text>`;
    }).join("");
    const cap = width > 240 ? ` style="max-width:${Math.round(width / 240 * 1600) / 100}rem"` : "";
    return `<svg class="ve-bars"${cap} viewBox="0 0 ${width} ${rows.length * 28 - 4}" role="img" aria-label="${esc(n.attrs.label || "")}">${svg}</svg>`;
  }
  function waffle(n, { errors, warnings, where }) {
    var _a;
    if (!n.attrs.label) warnings.push(`${where(n)}: add label="\u2026", one sentence a screen reader can read instead of the picture`);
    const raw = ((_a = n.attrs.value) != null ? _a : "").trim(), v = Number(raw);
    if (raw === "" || !Number.isInteger(v) || v < 0 || v > 100) {
      errors.push(`${where(n)}: value="${raw}" must be a whole number from 0 to 100`);
      return "";
    }
    const full = Math.floor(v / 10), part = v % 10, cells = [];
    const on = (x, y2, w, h) => w && h && cells.push(`<rect x="${x}" y="${y2}" width="${w}" height="${h}" fill="url(#ve-w-on)"/>`);
    const off = (x, y2, w, h) => w && h && cells.push(`<rect x="${x}" y="${y2}" width="${w}" height="${h}" fill="url(#ve-w-off)"/>`);
    on(0, 0, 100, full * 10);
    on(0, full * 10, part * 10, part ? 10 : 0);
    off(part * 10, full * 10, part ? 100 - part * 10 : 0, part ? 10 : 0);
    off(0, (full + (part ? 1 : 0)) * 10, 100, (10 - full - (part ? 1 : 0)) * 10);
    const y = full * 10 + 5;
    const note = n.attrs.note && v < 100 ? `<path class="ann" d="M104 ${y}H114"/><text x="118" y="${y}">${esc(n.attrs.note)}</text>` : "";
    return `<svg class="ve-waffle" viewBox="0 0 170 100" role="img" aria-label="${esc(n.attrs.label || "")}">${cells.join("")}${note}</svg>`;
  }
  function stack(n, ctx) {
    const rows = values(n, ctx), unit = n.attrs.unit || "";
    const total = rows.reduce((s, r) => s + r.value, 0);
    if (!rows.length) return "";
    if (!total) {
      ctx.errors.push(`${ctx.where(n)}: the values add up to zero; there is nothing to split`);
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
      const text = `${s.name} ${withUnit(s.raw, unit)}`, tw = text.length * CH;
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
      const leader = s.row ? `<path class="ann" d="M${r(s.x + s.w / 2)} ${BAR}V${ly - 12}"/>` : "";
      return `<rect${s.hot ? ' class="hot"' : ""} x="${r(s.x)}" y="0" width="${r(s.w)}" height="${BAR}"/>${leader}<text x="${r(s.cx)}" y="${ly}">${esc(s.text)}</text>`;
    }).join("");
    return `<svg class="ve-svg ve-stack" viewBox="0 0 ${WIDTH} ${BAR + 30 + (rowsUsed - 1) * ROW}" role="img" aria-label="${esc(n.attrs.label || "")}">${svg}</svg>`;
  }
  var TAGS = { "ve-bars": bars, "ve-waffle": waffle, "ve-stack": stack };

  // bars.mjs
  function render(rows, title, unit) {
    const ctx = { errors: [], warnings: [], where: () => "report" };
    const children = rows.map(([name, value]) => ({
      name: "ve-bar",
      attrs: { value },
      children: [{ text: esc(name) }]
    }));
    const svg = TAGS["ve-bars"]({ attrs: { label: title, unit }, children }, ctx);
    return ctx.errors.length ? "" : svg;
  }
  return __toCommonJS(bars_exports);
})();
