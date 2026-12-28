// Reads the open file: its variables and text styles as a design token file, its frames as a packed design with them.

const LENGTHS = new Set([
  "WIDTH_HEIGHT", "GAP", "CORNER_RADIUS", "STROKE_FLOAT", "EFFECT_FLOAT", "FONT_SIZE",
  "LINE_HEIGHT", "LETTER_SPACING", "PARAGRAPH_SPACING", "PARAGRAPH_INDENT",
]);
const PERCENTS = new Set(["OPACITY", "COLOR_OPACITY"]);
const PLAIN = /weight|ratio|z-?index|duration/i;
const PERCENT = /opacity|alpha/i;
const WEIGHTS = {
  thin: 100, hairline: 100, extralight: 200, ultralight: 200, light: 300, normal: 400, regular: 400, book: 400,
  medium: 500, semibold: 600, demibold: 600, bold: 700, extrabold: 800, ultrabold: 800, black: 900, heavy: 900,
};
const weightOf = (value) => WEIGHTS[value.toLowerCase().replace(/[ -]/g, "")];

const isAlias = (value) => value !== null && typeof value === "object" && value.type === "VARIABLE_ALIAS";

function hex(color) {
  const part = (value) => Math.round(Math.min(1, Math.max(0, value)) * 255).toString(16).padStart(2, "0");
  const alpha = color.a === undefined || color.a >= 1 ? "" : part(color.a);
  return "#" + part(color.r) + part(color.g) + part(color.b) + alpha;
}

const escaped = (segment) => segment.replace(/\\/g, "\\\\").replace(/\./g, "\\.");
const pathOf = (variable) => variable.name.split("/").map((part) => escaped(part.trim())).join(".");

const bound = (style) => Object.entries(style.boundVariables || {}).filter(([, value]) => isAlias(value));

// The local variables, and those of libraries that they, the text styles or the layers (`used`) stand on.
async function readVariables(api, styles = [], texts = [], used = []) {
  const collections = new Map();
  const variables = new Map();
  const left = [];
  for (const collection of await api.getLocalVariableCollectionsAsync()) {
    collections.set(collection.id, collection);
  }
  const queue = await api.getLocalVariablesAsync();
  for (const id of [...texts.flatMap(bound).map(([, value]) => value.id), ...used]) {
    const found = await api.getVariableByIdAsync(id);
    if (found !== null) queue.push(found);
  }
  for (let at = 0; at < queue.length; at += 1) {
    const variable = queue[at];
    if (variables.has(variable.id)) continue;
    const home = variable.variableCollectionId;
    if (!collections.has(home)) {
      const found = await api.getVariableCollectionByIdAsync(home);
      if (found === null) {
        left.push(variable.name);
        continue;
      }
      collections.set(home, found);
    }
    variables.set(variable.id, variable);
    for (const value of Object.values(variable.valuesByMode)) {
      if (!isAlias(value) || variables.has(value.id)) continue;
      const next = await api.getVariableByIdAsync(value.id);
      if (next !== null) queue.push(next);
    }
  }
  for (const collection of collections.values()) {
    if (collection.isExtension) left.push(collection.name + " (extended)");
  }
  const styled = new Set();
  for (const paint of styles.flatMap((style) => style.paints)) {
    if (paint.boundVariables && paint.boundVariables.color) styled.add(paint.boundVariables.color.id);
  }
  return { collections: [...collections.values()], variables: [...variables.values()], left, styled, texts };
}

// Variables that name each other have one kind, told by where they are offered, else by their names.
function typesOf(variables) {
  const root = new Map(variables.map((variable) => [variable.id, variable.id]));
  const find = (id) => {
    while (root.get(id) !== id) id = root.get(id);
    return id;
  };
  for (const variable of variables) {
    for (const value of Object.values(variable.valuesByMode)) {
      if (isAlias(value) && root.has(value.id)) root.set(find(variable.id), find(value.id));
    }
  }
  const groups = new Map();
  for (const variable of variables) {
    const id = find(variable.id);
    if (!groups.has(id)) groups.set(id, { scopes: [], names: [], literals: [] });
    const group = groups.get(id);
    group.scopes.push(...(variable.scopes || []));
    group.names.push(variable.name);
    group.literals.push(...Object.values(variable.valuesByMode).filter((value) => !isAlias(value)));
  }
  const float = ({ scopes, names }) => {
    if (scopes.includes("FONT_WEIGHT")) return "number";
    if (scopes.some((scope) => PERCENTS.has(scope))) return "percent";
    if (scopes.some((scope) => LENGTHS.has(scope))) return "dimension";
    if (names.some((name) => PERCENT.test(name))) return "percent";
    return names.some((name) => PLAIN.test(name)) ? "number" : "dimension";
  };
  return (variable) => {
    const group = groups.get(find(variable.id));
    switch (variable.resolvedType) {
      case "COLOR": return "color";
      case "BOOLEAN": return "boolean";
      case "STRING":
        if (group.scopes.includes("FONT_FAMILY")) return "font_family";
        return group.scopes.includes("FONT_STYLE") && group.literals.every(weightOf) ? "weight" : "string";
      default: return float(group);
    }
  };
}

function literal(type, value) {
  if (type === "color") return hex(value);
  if (type === "dimension") return Math.round(value * 1e4) / 1e4 + "px";
  if (type === "weight") return weightOf(value);
  if (type === "percent") return Math.round(value * 100) / 1e4;
  if (type === "number") return Math.round(value * 1e4) / 1e4;
  if (type === "boolean") return value;
  const reference = value.startsWith("{") && value.endsWith("}");
  return reference || (type === "font_family" && value.trim() === "") ? null : value;
}

// Names of the same text get a number, for they are told apart by name in the file.
function unique(names) {
  const used = new Set();
  return names.map((name) => {
    const base = name.trim() || "Untitled";
    let own = base;
    for (let n = 2; used.has(own); n += 1) own = base + " " + n;
    used.add(own);
    return own;
  });
}

const FITS = {
  fontFamily: ["font_family", "string"], fontSize: ["dimension"], fontWeight: ["number", "weight"],
  lineHeight: ["dimension"], letterSpacing: ["dimension"],
};
const CASES = { UPPER: "uppercase", LOWER: "lowercase", TITLE: "capitalize" };
const LINES = { UNDERLINE: "underline", STRIKETHROUGH: "line-through" };
const round = (value) => Math.round(value * 1e4) / 1e4;

// The letters of a text style, with what a bound variable says in place of the value it gives.
function lettersOf(style, reference) {
  const { family = "Inter", style: cut = "Regular" } = style.fontName || {};
  const { lineHeight: line, letterSpacing: space } = style;
  const slanted = /italic|oblique/i;
  const own = {
    fontFamily: family,
    fontSize: round(style.fontSize) + "px",
    fontWeight: weightOf(cut.replace(slanted, "").trim() || "regular") || 400,
  };
  if (slanted.test(cut)) own.fontStyle = "italic";
  if (line.unit === "PIXELS") own.lineHeight = round(line.value) + "px";
  if (line.unit === "PERCENT") own.lineHeight = round(line.value / 100);
  if (space.value !== 0) own.letterSpacing = space.unit === "PERCENT" ? round(space.value / 100) + "em" : round(space.value) + "px";
  if (CASES[style.textCase]) own.textTransform = CASES[style.textCase];
  if (LINES[style.textDecoration]) own.textDecoration = LINES[style.textDecoration];
  for (const [field, { id }] of bound(style)) {
    const part = field === "fontStyle" ? "fontWeight" : field;
    const found = FITS[part] && reference(id, FITS[part]);
    if (found) own[part] = found;
  }
  return own;
}

// The first of each key, and which one stands for each of the others: a file can hold several releases of one library variable.
function onceEach(all) {
  const first = new Map();
  const twins = new Map();
  for (const one of all) {
    const key = one.key || one.id;
    if (first.has(key)) twins.set(one.id, first.get(key).id);
    else first.set(key, one);
  }
  return { all: [...first.values()], one: (id) => twins.get(id) || id };
}

function toTokens({ collections, variables: every, left, styled = new Set(), texts: styles = [] }) {
  const lost = [...left];
  const { all: variables, one } = onceEach(every);
  const { all: texts } = onceEach(styles);
  const taken = new Set();
  // Two may bear one name in a collection, such as a style of the file and one of a library.
  const nameOf = (book, own) => {
    const path = pathOf(own);
    let name = path;
    for (let at = 2; taken.has(book + "\n" + name); at += 1) name = path + " " + at;
    taken.add(book + "\n" + name);
    return name;
  };
  const typeOf = typesOf(every);
  const names = unique([...collections.map((collection) => collection.name), "Text styles"]);
  const places = new Map();
  const books = new Map();
  collections.forEach((collection, at) => {
    const first = collection.modes.filter((mode) => mode.modeId === collection.defaultModeId);
    const modes = [...first, ...collection.modes.filter((mode) => mode.modeId !== collection.defaultModeId)];
    const schemes = unique(modes.map((mode) => mode.name));
    books.set(collection.id, { name: names[at], modes, schemes, key: "c" + (at + 1) });
  });
  variables.forEach((variable, at) => {
    places.set(variable.id, books.get(variable.variableCollectionId).key + ".v" + (at + 1));
  });
  const cellsOf = (variable) => {
    const { modes, schemes } = books.get(variable.variableCollectionId);
    const type = typeOf(variable);
    const cells = {};
    for (let at = 0; at < modes.length; at += 1) {
      const said = variable.valuesByMode[modes[at].modeId];
      const value = said === undefined ? variable.valuesByMode[modes[0].modeId] : said;
      if (value === undefined) return null;
      const cell = isAlias(value) ? places.has(one(value.id)) && { to: one(value.id) } : literal(type, value);
      if (cell === false || cell === null) return null;
      cells[schemes[at]] = cell;
    }
    return cells;
  };
  const kept = new Map();
  for (const variable of variables) {
    const cells = cellsOf(variable);
    if (cells === null) lost.push(variable.name);
    else kept.set(variable.id, { variable, cells });
  }
  // What names a variable that was left out goes with it.
  for (let again = true; again;) {
    again = false;
    for (const [id, { variable, cells }] of kept) {
      if (Object.values(cells).some((cell) => cell.to !== undefined && !kept.has(cell.to))) {
        kept.delete(id);
        lost.push(variable.name);
        again = true;
      }
    }
  }
  const tokens = {};
  const used = collections.filter((own) => [...kept.values()].some((one) => one.variable.variableCollectionId === own.id));
  tokens.$extensions = { aop: { collections: used.map((collection) => {
    const { name, schemes } = books.get(collection.id);
    return { name, schemes, default: schemes[0] };
  }) } };
  for (const { variable, cells } of kept.values()) {
    const { name, schemes } = books.get(variable.variableCollectionId);
    const [group, key] = places.get(variable.id).split(".");
    const aliased = Object.values(cells).some((cell) => cell.to !== undefined);
    const own = {};
    for (const scheme of schemes) {
      const cell = cells[scheme];
      own[scheme] = cell.to === undefined ? cell : "{" + places.get(cell.to) + "}";
    }
    const more = {
      id: variable.key || variable.id, collection: name, path: nameOf(name, variable),
      tier: aliased ? "semantic" : "primitive", schemes: own,
    };
    if (variable.description) more.note = variable.description;
    if (variable.scopes && variable.scopes.length > 0) more.places = variable.scopes;
    if (variable.codeSyntax && Object.keys(variable.codeSyntax).length > 0) more.code = variable.codeSyntax;
    if (variable.scopes && variable.scopes.length === 0 && !styled.has(variable.id)) more.hidden = true;
    if (variable.remote) more.library = true;
    tokens[group] = tokens[group] || {};
    const type = typeOf(variable);
    tokens[group][key] = { $type: type === "percent" || type === "weight" ? "number" : type, $value: own[schemes[0]], $extensions: { aop: more } };
  }
  if (texts.length > 0) {
    const name = names[collections.length];
    const reference = (id, types) =>
      kept.has(one(id)) && types.includes(typeOf(kept.get(one(id)).variable)) ? "{" + places.get(one(id)) + "}" : null;
    tokens.$extensions.aop.collections.push({ name, schemes: ["Default"], default: "Default" });
    tokens.text = {};
    texts.forEach((style, at) => {
      const value = lettersOf(style, reference);
      const more = { id: style.key || style.id, collection: name, path: nameOf(name, style), tier: "semantic", schemes: { Default: value } };
      if (style.description) more.note = style.description;
      tokens.text["t" + (at + 1)] = { $type: "typography", $value: value, $extensions: { aop: more } };
    });
  }
  const modes = new Map(collections.map((collection) => {
    const { name, modes: all, schemes } = books.get(collection.id);
    return [collection.id, { name, first: all[0].modeId, schemes: new Map(all.map((mode, at) => [mode.modeId, schemes[at]])) }];
  }));
  return { tokens, count: kept.size, collections: used.length, texts: texts.length, left: lost, modes };
}

// Layers

const MOST = 240 * 1024 * 1024;
const BLENDS = new Set([
  "DARKEN", "MULTIPLY", "COLOR_BURN", "LIGHTEN", "SCREEN", "COLOR_DODGE", "OVERLAY", "SOFT_LIGHT", "HARD_LIGHT",
  "DIFFERENCE", "EXCLUSION", "HUE", "SATURATION", "COLOR", "LUMINOSITY",
]);
const RAMPS = { GRADIENT_LINEAR: "linear", GRADIENT_RADIAL: "radial", GRADIENT_ANGULAR: "angular", GRADIENT_DIAMOND: "diamond" };
const DRAWN = new Set(["VECTOR", "STAR", "POLYGON", "LINE", "ELLIPSE", "BOOLEAN_OPERATION"]);
const HOLDERS = new Set(["FRAME", "COMPONENT", "COMPONENT_SET", "INSTANCE", "SECTION"]);
const SPREAD = { MIN: "flex-start", CENTER: "center", MAX: "flex-end", SPACE_BETWEEN: "space-between", BASELINE: "baseline" };

const px = (value) => Math.round(value * 100) / 100 + "px";
const keyOf = (own) => own.key || own.id;
const linear = (value) => {
  const own = Math.min(1, Math.max(0, value));
  return Math.round((own <= 0.04045 ? own / 12.92 : Math.pow((own + 0.055) / 1.055, 2.4)) * 1e6) / 1e6;
};
const seen = (all) => (Array.isArray(all) ? all.filter((one) => one.visible !== false) : []);

const whereOf = ({ absoluteTransform: [[, , x], [, , y]], width, height }) => ({ x, y, r: x + width, b: y + height });

// A drawn mask with one colour over all of it, which is how most icons are made, is the shape of the mask in that colour.
function cutOut(mask, under) {
  if (!DRAWN.has(mask.type) || mask.type === "LINE" || mask.maskType === "LUMINANCE" || !isPlain(mask)) return null;
  const seenIn = (own) => own.filter((one) => one.visible !== false);
  let [cover, ...more] = seenIn(under);
  while (cover && !more.length && isPlain(cover) && (cover.type === "GROUP" || HOLDERS.has(cover.type) && !seen(cover.fills).length)) {
    if (seen(cover.strokes).length || seen(cover.effects).length || !upright(cover)) return null;
    [cover, ...more] = seenIn(cover.children);
  }
  if (!cover || more.length || !(cover.type === "RECTANGLE" || HOLDERS.has(cover.type) && !seenIn(cover.children).length)) return null;
  const fills = seen(cover.fills);
  if (!isPlain(cover) || !upright(cover) || fills.length !== 1 || fills[0].type !== "SOLID" || !isPlain({ blendMode: fills[0].blendMode })) return null;
  if (seen(cover.strokes).length || seen(cover.effects).length) return null;
  const [shape, colour] = [whereOf(mask), whereOf(cover)];
  if (!upright(mask) || colour.x > shape.x + 0.5 || colour.y > shape.y + 0.5 || colour.r < shape.r - 0.5 || colour.b < shape.b - 0.5) return null;
  // What shows is where the mask has paint: its inside, its line, or both.
  const drawn = [...(seen(mask.fills).length ? mask.fillGeometry || [] : []), ...(seen(mask.strokes).length ? mask.strokeGeometry || [] : [])];
  if (!drawn.length) return null;
  return {
    type: "VECTOR", name: mask.name, visible: true, width: mask.width, height: mask.height, relativeTransform: mask.relativeTransform,
    constraints: mask.constraints, layoutPositioning: mask.layoutPositioning, fills, strokes: [], effects: [], fillGeometry: drawn,
    real: cover, resolvedVariableModes: cover.resolvedVariableModes,
  };
}

// What the letters of a text are where nothing says so.
const USUAL = {
  "font-family": undefined, "font-size": undefined, "font-weight": undefined, "line-height": undefined, "font-style": "normal",
  "letter-spacing": "0px", "text-transform": "none", "text-decoration": "none", color: undefined,
};
const MOST_RUNS = 256;

class Reader {
  constructor(api) {
    this.api = api;
    this.known = new Map();
    this.styles = new Map();
    this.pictures = new Map();
    this.weight = 0;
    this.lost = {};
    this.modes = new Map();
    this.kinds = new Map();
    this.part = 0;
  }

  lose(name) {
    this.lost[name] = (this.lost[name] || 0) + 1;
  }

  // The variable a value is bound to, while the node has the modes of its frame.
  async variable(node, alias) {
    if (!isAlias(alias === undefined ? null : alias)) return null;
    if (!this.known.has(alias.id)) this.known.set(alias.id, await this.api.getVariableByIdAsync(alias.id));
    const found = this.known.get(alias.id);
    if (found === null) return null;
    for (const [home, mode] of Object.entries(node.resolvedVariableModes || {})) {
      if (!this.modes.has(home)) this.modes.set(home, mode);
      else if (this.modes.get(home) !== mode) return null;
    }
    return found;
  }

  async bound(node, field, value) {
    const found = await this.variable(node, (node.boundVariables || {})[field]);
    return found === null ? value : `var(${keyOf(found)}, ${value})`;
  }

  // The colour a paint, stop or shadow has now, and the variable it is bound to.
  async ink(node, own) {
    const alias = (own.boundVariables || {}).color;
    const found = await this.variable(node, alias);
    let color = own.color;
    if (isAlias(alias === undefined ? null : alias) && this.known.get(alias.id)) {
      try {
        color = this.known.get(alias.id).resolveForConsumer(node.real || node).value;
      } catch (error) {
        color = own.color;
      }
    }
    return { color, found };
  }

  async tint(node, own) {
    const { color, found } = await this.ink(node, own);
    const out = { red: linear(color.r), green: linear(color.g), blue: linear(color.b), alpha: color.a === undefined ? 1 : color.a };
    if (found !== null) out.variable = "var:" + keyOf(found);
    return out;
  }

  async picture(hash) {
    if (this.pictures.has(hash)) return this.pictures.get(hash).name;
    const image = hash ? this.api.getImageByHash(hash) : null;
    if (!image) return null;
    const bytes = await image.getBytesAsync();
    const kind = { 137: "png", 255: "jpg", 71: "gif", 82: "webp" }[bytes[0]];
    if (!kind) return null;
    this.weight += bytes.length;
    if (this.weight > MOST) throw new Error("too_large");
    this.pictures.set(hash, { name: `${hash}.${kind}`, bytes });
    return this.pictures.get(hash).name;
  }

  async ramp(node, paint, next) {
    const [[a, c, e], [b, d, f]] = paint.gradientTransform;
    const whole = a * d - b * c;
    const stops = [...paint.gradientStops].sort((one, other) => one.position - other.position);
    const rows = [];
    for (const stop of stops) {
      rows.push({ id: next(), position: Math.min(1, Math.max(0, stop.position)), color: await this.tint(node, stop) });
    }
    if (Math.abs(whole) < 1e-9 || rows.length < 2) return { solid: rows[rows.length - 1].color };
    if (rows[0].position > 0) rows.unshift({ id: next(), position: 0, color: rows[0].color });
    if (rows[rows.length - 1].position < 1) rows.push({ id: next(), position: 1, color: rows[rows.length - 1].color });
    const at = (u, v) => ({
      x: round(((u - e) * d - (v - f) * c) / whole * node.width), y: round(((v - f) * a - (u - e) * b) / whole * node.height),
    });
    const kind = RAMPS[paint.type];
    const ends = kind === "linear" ? [at(0, 0.5), at(1, 0.5), at(0, 1)] : [at(0.5, 0.5), at(1, 0.5), at(0.5, 1)];
    const area = (ends[1].x - ends[0].x) * (ends[2].y - ends[0].y) - (ends[1].y - ends[0].y) * (ends[2].x - ends[0].x);
    if (area === 0) return { solid: rows[rows.length - 1].color };
    return { gradient: { kind, space: "srgb", start: ends[0], end: ends[1], across: ends[2], stops: rows } };
  }

  async paint(node, paint, next) {
    if (paint.type === "SOLID") return { solid: await this.tint(node, paint) };
    if (RAMPS[paint.type]) return this.ramp(node, paint, next);
    if (paint.type !== "IMAGE") {
      this.lose(paint.type === "VIDEO" ? "video" : "fill");
      return null;
    }
    const name = await this.picture(paint.imageHash);
    if (name === null || paint.rotation || Object.values(paint.filters || {}).some((value) => value !== 0)) this.lose("picture");
    if (name === null) return null;
    let crop = { origin: { x: 0, y: 0 }, width: 1, height: 1 };
    let fit = { FILL: "cover", FIT: "contain" }[paint.scaleMode] || "cover";
    if (paint.scaleMode === "TILE") fit = { tile: paint.scalingFactor || 1 };
    if (paint.scaleMode === "CROP" && paint.imageTransform) {
      const [[a, c, e], [b, d, f]] = paint.imageTransform;
      const inside = Math.abs(b) + Math.abs(c) < 1e-4 && e > -1e-4 && f > -1e-4 && a > 0 && d > 0 && e + a < 1.0001 && f + d < 1.0001;
      if (inside) {
        const [x, y] = [Math.max(0, e), Math.max(0, f)];
        crop = { origin: { x, y }, width: Math.min(a, 1 - x), height: Math.min(d, 1 - y) };
        fit = "stretch";
      } else {
        this.lose("crop");
      }
    }
    return { image: { scope_id: "", hash: name, crop, fit } };
  }

  blend(own) {
    if (BLENDS.has(own.blendMode)) return own.blendMode.toLowerCase();
    if (own.blendMode && !["NORMAL", "PASS_THROUGH"].includes(own.blendMode)) this.lose("blend");
    return "normal";
  }

  // The look of a node: plain words where they say it all, else a style of layers from the back to the front.
  async look(node) {
    const [fills, strokes, effects] = [seen(node.fills), seen(node.strokes), seen(node.effects)];
    let corners = ["topLeftRadius", "topRightRadius", "bottomRightRadius", "bottomLeftRadius"].map((name) => node[name] || 0);
    if (corners.every((one) => one === 0) && typeof node.cornerRadius === "number" && !DRAWN.has(node.type)) corners = Array(4).fill(node.cornerRadius);
    if (isCircle(node)) corners = Array(4).fill(node.width / 2);
    const [w, h] = [node.width, node.height];
    const tight = Math.min(1, ...[[0, 1, w], [1, 2, h], [2, 3, w], [3, 0, h]].map(([a, b, side]) => side / (corners[a] + corners[b] || 1e-9)));
    corners = corners.map((one) => Math.floor(one * tight * 1000) / 1000);
    const rounds = ["topLeftRadius", "topRightRadius", "bottomRightRadius", "bottomLeftRadius"].map((name) => (node.boundVariables || {})[name]);
    const even = isAlias(rounds[0] || null) && rounds.every((one) => isAlias(one || null) && one.id === rounds[0].id);
    const curve = even && tight === 1 ? await this.variable(node, rounds[0]) : null;
    const opacity = node.opacity === undefined ? 1 : node.opacity;
    const blend = this.blend(node);
    const path = DRAWN.has(node.type) && !isCircle(node);
    const simple = fills.length < 2 && fills.every((one) => one.type === "SOLID" && this.blend(one) === "normal" && (one.opacity === undefined || one.opacity === 1));
    if (simple && !strokes.length && !effects.length && blend === "normal" && !path) {
      const out = {};
      if (fills.length) {
        const { color, found } = await this.ink(node, fills[0]);
        out.background = found === null ? hex(color) : `var(${keyOf(found)}, ${hex(color)})`;
      }
      if (corners.some((one) => one > 0)) {
        const plain = corners.every((one) => one === corners[0]) ? px(corners[0]) : corners.map(px).join(" ");
        out["border-radius"] = curve === null ? plain : `var(${keyOf(curve)}, ${plain})`;
      }
      if (opacity < 1) out.opacity = await this.bound(node, "opacity", String(round(opacity)));
      return out;
    }
    let last = 0;
    const next = () => (last += 1);
    const layers = [];
    const put = (content, own) => layers.push({
      id: next(), enabled: true, opacity: own.opacity === undefined ? 1 : own.opacity, blend: this.blend(own), content,
    });
    const shades = async (type) => {
      for (const one of effects.filter((effect) => effect.type === type)) {
        put({ shadow: {
          inner: type === "INNER_SHADOW", offset: { x: one.offset.x, y: one.offset.y }, blur: one.radius, spread: one.spread || 0,
          color: await this.tint(node, one),
        } }, { blendMode: one.blendMode });
      }
    };
    await shades("DROP_SHADOW");
    for (const one of fills) {
      const paint = await this.paint(node, one, next);
      if (paint) put({ fill: paint }, one);
    }
    await shades("INNER_SHADOW");
    const sides = ["strokeTopWeight", "strokeRightWeight", "strokeBottomWeight", "strokeLeftWeight"].map((name) => node[name]);
    const uneven = sides.every((one) => typeof one === "number") && sides.some((one) => one !== sides[0]);
    const width = uneven ? Math.max(...sides) : typeof node.strokeWeight === "number" ? node.strokeWeight : sides[0] || 0;
    if (strokes.length && width > 0) {
      const dashes = (node.dashPattern || []).slice(0, 8);
      const cap = { NONE: "butt", ROUND: "round", SQUARE: "square" }[node.strokeCap];
      if (!cap && typeof node.strokeCap === "string") this.lose("arrow");
      for (const one of strokes) {
        const paint = await this.paint(node, one, next);
        if (!paint) continue;
        put({ stroke: {
          shape: { width, cap: cap || "butt", join: { BEVEL: "bevel", ROUND: "round" }[node.strokeJoin] || { miter: Math.max(1, node.strokeMiterLimit || 4) } },
          align: { INSIDE: "inside", OUTSIDE: "outside" }[node.strokeAlign] || "center",
          dashes: dashes.some((dash) => dash > 0) ? (dashes.length % 2 ? [...dashes, ...dashes] : dashes) : [],
          sides: uneven ? sides : [], paint,
        } }, one);
      }
    }
    for (const one of effects) {
      if (one.type === "LAYER_BLUR" || one.type === "BACKGROUND_BLUR") {
        put({ blur: { behind: one.type === "BACKGROUND_BLUR", radius: one.radius / 2 } }, {});
      } else if (!one.type.endsWith("_SHADOW")) {
        this.lose("effect");
      }
    }
    const style = { version: 1, high_water: last, corners: path ? [0, 0, 0, 0] : corners, opacity, blend, layers, masks: [] };
    if (curve !== null && !path) style.round = "var:" + keyOf(curve);
    return { style: JSON.stringify(style) };
  }

  // The words of a segment as they look, with the variables and the text style they have.
  async wording(node, own, alone) {
    const letters = lettersOf(own, () => null);
    const size = own.fontSize;
    let line = letters.lineHeight;
    if (typeof line === "number") line = px(line * size);
    if (line === undefined) {
      const grows = alone && ["WIDTH_AND_HEIGHT", "HEIGHT"].includes(node.textAutoResize);
      line = px(grows ? node.height / Math.max(1, Math.round(node.height / (size * 1.21))) : size * 1.21);
    }
    const props = { "font-family": letters.fontFamily, "font-size": letters.fontSize, "font-weight": String(letters.fontWeight), "line-height": line };
    if (letters.fontStyle) props["font-style"] = letters.fontStyle;
    if (letters.letterSpacing) props["letter-spacing"] = letters.letterSpacing;
    if (letters.textTransform) props["text-transform"] = letters.textTransform;
    if (letters.textDecoration) props["text-decoration"] = letters.textDecoration;
    if (typeof own.textStyleId === "string" && own.textStyleId) {
      if (!this.styles.has(own.textStyleId)) this.styles.set(own.textStyleId, await this.api.getStyleByIdAsync(own.textStyleId));
      const style = this.styles.get(own.textStyleId);
      if (style) props.font = `var(${keyOf(style)}, none)`;
    }
    const paints = seen(own.fills);
    const paint = paints[paints.length - 1];
    props.color = "#00000000";
    if (paint && (paint.type === "SOLID" || RAMPS[paint.type])) {
      if (paint.type !== "SOLID" || paints.length > 1) this.lose("fill");
      const { color, found } = await this.ink(node, paint.type === "SOLID" ? paint : paint.gradientStops[0]);
      const share = (paint.opacity === undefined ? 1 : paint.opacity) * (node.opacity === undefined ? 1 : node.opacity);
      const said = hex({ r: color.r, g: color.g, b: color.b, a: (color.a === undefined ? 1 : color.a) * share });
      props.color = found === null || share < 1 ? said : `var(${keyOf(found)}, ${said})`;
    } else if (paint) {
      this.lose("fill");
    }
    return props;
  }

  async text(node, box) {
    const empty = !node.characters;
    if (empty && !this.part) return null;
    const parts = empty ? [node] : node.getStyledTextSegments([
      "fontName", "fontSize", "lineHeight", "letterSpacing", "textCase", "textDecoration", "fills", "textStyleId", "listOptions",
    ]);
    const most = parts.reduce((best, one) => (one.end - one.start > best.end - best.start ? one : best));
    if (parts.some((one) => one.listOptions && one.listOptions.type !== "NONE")) this.lose("list");
    const alone = parts.length === 1;
    const plain = (words) => words.replace(/[\u2028\u2029]/g, "\n");
    const props = Object.assign({ text: plain(node.characters) || " " }, await this.wording(node, most, alone));
    const runs = [];
    for (const one of alone ? [] : parts) {
      const own = one === most ? props : await this.wording(node, one, false);
      const run = { words: plain(node.characters.slice(one.start, one.end)) };
      // Beside a text style the words without one say all they have.
      const bare = props.font !== undefined && own.font === undefined;
      for (const name of ["font", ...Object.keys(USUAL)]) {
        const value = own[name] === undefined ? USUAL[name] : own[name];
        const same = value === (props[name] === undefined ? USUAL[name] : props[name]);
        if (value !== undefined && (!same || bare && name !== "color")) run[name] = value;
      }
      const last = runs[runs.length - 1];
      const look = ({ words, ...rest }) => JSON.stringify(rest);
      if (last && look(last) === look(run)) last.words += run.words;
      else runs.push(run);
    }
    if (runs.length > MOST_RUNS) this.lose("letters");
    else if (runs.length > 1) props.runs = JSON.stringify(runs);
    if (empty) props.hidden = "true";
    const align = { CENTER: "center", RIGHT: "right", JUSTIFIED: "justify" }[node.textAlignHorizontal];
    if (align) props["text-align"] = align;
    if (seen(node.strokes).length) this.lose("stroke");
    if (seen(node.effects).length) this.lose("effect");
    const one = { kind: "text", props, box, wide: node.textAutoResize !== "WIDTH_AND_HEIGHT" };
    if (["WIDTH_AND_HEIGHT", "HEIGHT"].includes(node.textAutoResize)) return one;
    delete one.box;
    const down = SPREAD[{ CENTER: "CENTER", BOTTOM: "MAX" }[node.textAlignVertical] || "MIN"];
    const room = { display: "flex", "flex-direction": "column", "justify-content": down, "align-items": "stretch" };
    if (node.textAutoResize === "TRUNCATE") room.overflow = "hidden";
    return { kind: "card", flow: "column", props: room, box, children: [one] };
  }

  outline(node) {
    if (node.type === "LINE") return { d: `M0 0L${round(node.width)} 0` };
    const lined = seen(node.strokes).length > 0;
    const closed = node.fillGeometry || [];
    const all = node.type === "VECTOR" && (lined || !closed.length) ? node.vectorPaths || [] : closed;
    const out = { d: all.map((one) => one.data).join(" ") };
    if (all.some((one) => one.windingRule === "EVENODD")) out["fill-rule"] = "evenodd";
    return out.d ? out : null;
  }

  // A combined shape with the shapes in it, or null when one of them is more than an outline.
  combined(node) {
    const combine = (node.booleanOperation || "").toLowerCase();
    if (!["union", "subtract", "intersect", "exclude"].includes(combine)) return null;
    const children = [];
    for (const one of node.children || []) {
      if (seen(one.strokes).length) return null;
      let own = null;
      if (one.type === "BOOLEAN_OPERATION") {
        own = this.combined(one);
      } else if (DRAWN.has(one.type) && one.type !== "LINE" || one.type === "RECTANGLE") {
        const all = one.fillGeometry || [];
        const rules = new Set(all.map((part) => part.windingRule));
        const d = all.map((part) => part.data).join(" ");
        if (d && rules.size === 1) own = { kind: "path", props: rules.has("EVENODD") ? { d, "fill-rule": "evenodd" } : { d } };
      }
      if (own === null) return null;
      own.name = nameOf(one);
      if (one.visible === false) own.props.hidden = "true";
      const to = within(one.relativeTransform, node.relativeTransform);
      if (to.some((value, at) => Math.abs(value - [1, 0, 0, 1, 0, 0][at]) > 1e-5)) own.props.transform = `matrix(${to.join(", ")})`;
      children.push(own);
    }
    return children.length > 1 ? { kind: "group", props: { combine }, children } : null;
  }

  async flow(node) {
    const row = node.layoutMode === "HORIZONTAL";
    if (!row && node.layoutMode !== "VERTICAL" || node.layoutWrap === "WRAP" || node.itemSpacing < 0) return {};
    const props = {
      display: "flex", "flex-direction": row ? "row" : "column",
      "justify-content": SPREAD[node.primaryAxisAlignItems] || "flex-start", "align-items": SPREAD[node.counterAxisAlignItems] || "flex-start",
    };
    if (node.itemSpacing > 0 && node.primaryAxisAlignItems !== "SPACE_BETWEEN") props.gap = await this.bound(node, "itemSpacing", px(node.itemSpacing));
    const names = ["paddingTop", "paddingRight", "paddingBottom", "paddingLeft"];
    const sides = names.map((name) => node[name] || 0);
    if (sides.some((side) => side > 0)) {
      const own = names.map((name) => (node.boundVariables || {})[name]);
      const even = isAlias(own[0] || null) && own.every((one) => isAlias(one || null) && one.id === own[0].id);
      const each = [];
      for (const [at, name] of names.entries()) each.push(await this.bound(node, name, px(sides[at])));
      props.padding = even ? each[0] : each.join(" ");
    }
    return { flow: props["flex-direction"], props };
  }

  // The layers in a node; `base` is where the frame around them stands, for a group is no place of its own.
  async inside(node, base, flow) {
    const out = [];
    // In a component what is hidden stays, for an instance may show it.
    const all = node.children.filter((one) => this.part || one.visible !== false);
    const masks = (one) => one.isMask && one.visible !== false;
    for (let at = 0; at < all.length; at += 1) {
      if (!masks(all[at])) {
        const made = await this.layer(all[at], base, flow, node);
        if (made) out.push(made);
        continue;
      }
      const mask = all[at];
      let end = at + 1;
      while (end < all.length && !masks(all[end])) end += 1;
      const plain = (isCircle(mask) || HOLDERS.has(mask.type) || mask.type === "RECTANGLE") && upright(mask) && mask.maskType !== "LUMINANCE";
      const cut = plain ? null : cutOut(mask, all.slice(at + 1, end));
      if (cut !== null) {
        const made = await this.layer(cut, base, flow, node);
        if (made) out.push(made);
        at = end - 1;
        continue;
      }
      const held = [];
      for (const one of all.slice(at + 1, end)) {
        const made = await this.layer(one, base, undefined, node);
        if (made) held.push(made);
      }
      if (plain) {
        const { "border-radius": corners } = await this.look({ type: mask.type, width: mask.width, height: mask.height, cornerRadius: mask.cornerRadius,
          topLeftRadius: mask.topLeftRadius, topRightRadius: mask.topRightRadius, bottomRightRadius: mask.bottomRightRadius,
          bottomLeftRadius: mask.bottomLeftRadius, arcData: mask.arcData });
        const props = { overflow: "hidden" };
        if (corners) props["border-radius"] = corners;
        out.push({ kind: "card", name: nameOf(mask), props, box: boxOf(mask, base), away: true, children: held });
      } else {
        const shape = held.length ? await this.layer(mask, base, undefined, node) : null;
        const box = boxOf(mask, base);
        const way = mask.maskType === "LUMINANCE" ? "luminance" : "alpha";
        const under = { kind: "card", name: nameOf(node), props: {}, box, away: true, mask: way, children: held };
        if (shape !== null) out.push({ kind: "card", name: nameOf(mask), props: {}, box, away: true, children: [shape, under] });
        else out.push(...held);
      }
      at = end - 1;
    }
    return out;
  }

  // A component or an instance of one says which look it is.
  async layer(node, base, flow, up) {
    const part = this.part;
    try {
      return await this.known_layer(node, base, flow, up);
    } catch (error) {
      if (error.message === "too_large") throw error;
      this.part = part;
      this.lose("unread");
      return null;
    }
  }

  async known_layer(node, base, flow, up) {
    const main = node.type === "COMPONENT" ? node : node.type === "INSTANCE" ? await node.getMainComponentAsync() : null;
    if (main === null) return this.plain(node, base, flow, up);
    this.meet(main);
    this.part += 1;
    const one = await this.plain(node, base, flow, up);
    this.part -= 1;
    if (one !== null) one.component = main.id;
    return one;
  }

  meet(main) {
    const set = setOf(main);
    const key = set ? set.id : main.id;
    if (!this.kinds.has(key)) this.kinds.set(key, { name: nameOf(set || main), about: (set && set.description) || main.description || "", looks: new Map() });
    const { looks } = this.kinds.get(key);
    if (looks.has(main.id)) return;
    const all = set && !main.remote ? set.children.filter((one) => one.type === "COMPONENT") : [main];
    for (const one of set && !main.remote ? [set.defaultVariant || main, ...all] : all) if (!looks.has(one.id)) looks.set(one.id, one);
  }

  // Every component that was met with all its looks; reading one may meet more. What they lose is told where they stand.
  async components(told = async () => {}) {
    const lost = this.lost;
    this.lost = {};
    const read = new Map();
    for (let more = true; more;) {
      more = false;
      for (const { looks } of this.kinds.values()) {
        for (const node of looks.values()) {
          if (read.has(node.id)) continue;
          if (read.size % 20 === 0) await told(read.size, [...this.kinds.values()].reduce((sum, one) => sum + one.looks.size, 0));
          more = true;
          this.modes = new Map(Object.entries(node.resolvedVariableModes || {}));
          const [x, y] = [node.relativeTransform[0][2], node.relativeTransform[1][2]];
          const layer = await this.layer(node, { x: -x, y: -y }, "row");
          read.set(node.id, { id: node.id, choices: setOf(node) ? choicesOf(node) : [], layer });
        }
      }
    }
    this.lost = lost;
    const all = [...this.kinds.values()].map(({ name, about, looks }) => ({ name, about, looks: [...looks.keys()].map((id) => read.get(id)).filter((one) => one.layer) }));
    return all.filter((one) => one.looks.length);
  }

  async plain(node, base, flow, up) {
    const box = boxOf(node, base);
    let one = null;
    if (node.type === "TEXT") {
      one = await this.text(node, box);
    } else if (isRule(node)) {
      const { color, found } = await this.ink(node, seen(node.strokes)[0]);
      const background = found === null ? hex(color) : `var(${keyOf(found)}, ${hex(color)})`;
      one = { kind: "card", props: { background }, box: { x: box.x, y: round(box.y - node.strokeWeight), w: box.w, h: node.strokeWeight } };
    } else if (DRAWN.has(node.type) && !isCircle(node)) {
      const whole = node.type === "BOOLEAN_OPERATION" ? this.combined(node) : null;
      const outline = whole || this.outline(node);
      const drawn = whole || outline && { kind: "path", props: outline };
      // A path is drawn from the corner of what holds it.
      if (drawn) {
        Object.assign(drawn.props, await this.look(node));
        one = { kind: "card", props: {}, box, children: [drawn] };
      }
    } else if (node.type === "GROUP") {
      one = { kind: "card", props: await this.look(node), box, children: await this.inside(node, base) };
    } else if (HOLDERS.has(node.type)) {
      const own = await this.flow(node);
      one = { kind: own.flow || "card", props: Object.assign(own.props || {}, await this.look(node)), box };
      if (own.flow) one.flow = own.flow;
      if (node.clipsContent) one.props.overflow = "hidden";
      one.children = await this.inside(node, box, own.flow);
    } else if (node.type === "RECTANGLE" || isCircle(node)) {
      const picture = seen(node.fills).some((paint) => paint.type === "IMAGE");
      one = { kind: picture ? "image" : "card", props: await this.look(node), box };
    } else if (node.type !== "SLICE") {
      this.lose(node.type.toLowerCase());
    }
    if (one === null) return null;
    if (node.visible === false) one.props.hidden = "true";
    if (!(node.type === "TEXT" && node.name === node.characters)) one.name = nameOf(node);
    if (!upright(node) && node.type !== "GROUP") {
      const [[a, c], [b, d]] = node.relativeTransform;
      one.props.transform = `matrix(${[a, b, c, d].map((value) => Math.round(value * 1e5) / 1e5).join(", ")}, 0, 0)`;
      one.away = true;
    }
    if (!flow || node.layoutPositioning === "ABSOLUTE") one.away = true;
    const pins = one.away && upright(node) && up && HOLDERS.has(up.type) ? pinsOf(node) : null;
    if (pins) one.pins = pins;
    const row = flow === "row";
    if (node.layoutGrow > 0) one.grow = node.layoutGrow;
    if (!row && (node.layoutSizingHorizontal === "FILL" || node.layoutAlign === "STRETCH")) one.whole = true;
    if (node.layoutSizingVertical === "HUG") one.hug = true;
    if (node.layoutSizingHorizontal === "HUG") one.snug = true;
    return one;
  }

  // One frame of the canvas; what stands loose on a page gets a frame of its own size.
  async frame(node, page) {
    this.modes = new Map(Object.entries(node.resolvedVariableModes || {}));
    const holds = HOLDERS.has(node.type) && !["COMPONENT", "INSTANCE"].includes(node.type);
    const at = !holds && node.absoluteBoundingBox || { x: node.absoluteTransform[0][2], y: node.absoluteTransform[1][2], width: node.width, height: node.height };
    const out = {
      name: nameOf(node) || node.type.toLowerCase(), page, x: Math.round(at.x), y: Math.round(at.y),
      width: Math.max(1, Math.round(at.width)), height: Math.max(1, Math.round(at.height)), props: {},
    };
    if (holds) {
      if (!upright(node)) this.lose("turned");
      const own = await this.flow(node);
      if (own.flow) out.flow = own.flow;
      out.props = Object.assign(own.props || {}, await this.look(node));
      out.children = await this.inside(node, { x: 0, y: 0 }, own.flow);
    } else {
      const [e, f] = [node.relativeTransform[0][2], node.relativeTransform[1][2]];
      const made = await this.layer(node, { x: node.absoluteTransform[0][2] - at.x - e, y: node.absoluteTransform[1][2] - at.y - f }, undefined);
      if (made === null) return null;
      out.children = [made];
    }
    return { frame: out, modes: this.modes };
  }
}

// The set a component is a variant of; that of one from a library may be out of reach.
function setOf(main) {
  try {
    return main.parent && main.parent.type === "COMPONENT_SET" ? main.parent : null;
  } catch {
    return null;
  }
}

// What a layer that stands by its place keeps to when what holds it gets larger; the left and the top go without saying.
const PINS = { MAX: "end", STRETCH: "both", CENTER: "middle", SCALE: "scale" };
function pinsOf(node) {
  const { horizontal, vertical } = node.constraints || {};
  const pins = {};
  if (PINS[horizontal]) pins.x = PINS[horizontal];
  if (PINS[vertical]) pins.y = PINS[vertical];
  return Object.keys(pins).length ? pins : null;
}

const nameOf = (node) => (node.name || "").replace(/\s+/g, " ").trim().slice(0, 60);
// The way from one node to another that stands beside or around it in the same frame.
function within([[a, c, e], [b, d, f]], [[p, r, t], [q, s, u]]) {
  const whole = p * s - q * r || 1;
  const turn = (x, y) => [(s * x - r * y) / whole, (p * y - q * x) / whole];
  return [...turn(a, b), ...turn(c, d), ...turn(e - t, f - u)].map((value) => Math.round(value * 1e5) / 1e5 + 0);
}
const upright = ({ relativeTransform: [[a, c], [b, d]] }) => Math.abs(a - 1) + Math.abs(b) + Math.abs(c) + Math.abs(d - 1) < 1e-3;
// A plain line is a box as thick as it is, which gets longer with what holds it. It stands on its place, not around it.
const isPlain = (own) => (own.opacity === undefined || own.opacity === 1) && [undefined, "NORMAL", "PASS_THROUGH"].includes(own.blendMode);
const isRule = (node) => node.type === "LINE" && upright(node) && isPlain(node) && node.strokeWeight > 0 && node.strokeCap === "NONE"
  && !(node.dashPattern || []).length && !seen(node.effects).length
  && seen(node.strokes).length === 1 && seen(node.strokes).every((one) => one.type === "SOLID" && isPlain(one));

const boxOf = (node, base) => ({
  x: round(base.x + node.relativeTransform[0][2]), y: round(base.y + node.relativeTransform[1][2]),
  w: round(Math.max(node.width, 1)), h: round(Math.max(node.height, 1)),
});
function isCircle(node) {
  if (node.type !== "ELLIPSE" || Math.abs(node.width - node.height) > 0.01) return false;
  const arc = node.arcData;
  return !arc || arc.innerRadius === 0 && Math.abs(arc.endingAngle - arc.startingAngle) > 6.283;
}

// Sections stand aside, for what is in them are frames of the page.
const framesOf = (nodes) => nodes.filter((node) => node.visible !== false && node.type !== "SLICE")
  .flatMap((node) => (node.type === "SECTION" ? framesOf(node.children) : [node]));

const textBytes = (text) => {
  const out = new Uint8Array(text.length * 3);
  let at = 0;
  for (const letter of text) {
    const code = letter.codePointAt(0);
    if (code < 0x80) {
      out[at++] = code;
      continue;
    }
    const more = code < 0x800 ? 1 : code < 0x10000 ? 2 : 3;
    out[at++] = [0, 0xc0, 0xe0, 0xf0][more] | (code >> (6 * more));
    for (let n = more - 1; n >= 0; n -= 1) out[at++] = 0x80 | ((code >> (6 * n)) & 63);
  }
  return out.slice(0, at);
};

// A ZIP that keeps its files as they are.
function zipped(files) {
  const table = Array.from({ length: 256 }, (_, n) => {
    let own = n;
    for (let bit = 0; bit < 8; bit += 1) own = own & 1 ? (own >>> 1) ^ 0xedb88320 : own >>> 1;
    return own >>> 0;
  });
  const parts = [];
  const index = [];
  let at = 0;
  const push = (home, bytes) => home.push(bytes);
  const record = (sign, fields) => {
    const out = [sign & 255, (sign >> 8) & 255, (sign >> 16) & 255, (sign >> 24) & 255];
    for (const [size, value] of fields) for (let n = 0; n < size; n += 1) out.push(Math.floor(value / Math.pow(256, n)) & 255);
    return new Uint8Array(out);
  };
  for (const { path, bytes } of files) {
    let sum = 0xffffffff;
    for (let n = 0; n < bytes.length; n += 1) sum = table[(sum ^ bytes[n]) & 255] ^ (sum >>> 8);
    const name = textBytes(path);
    const told = [[2, 20], [2, 0], [2, 0], [2, 0], [2, 33], [4, (sum ^ 0xffffffff) >>> 0], [4, bytes.length], [4, bytes.length], [2, name.length], [2, 0]];
    const head = record(0x04034b50, told);
    push(index, record(0x02014b50, [[2, 20], ...told, [2, 0], [2, 0], [2, 0], [4, 0], [4, at]]));
    push(index, name);
    for (const own of [head, name, bytes]) push(parts, own);
    at += head.length + name.length + bytes.length;
  }
  const size = index.reduce((sum, own) => sum + own.length, 0);
  const all = [...parts, ...index, record(0x06054b50, [[2, 0], [2, 0], [2, files.length], [2, files.length], [4, size], [4, at], [2, 0]])];
  const out = new Uint8Array(all.reduce((sum, own) => sum + own.length, 0));
  let to = 0;
  for (const own of all) {
    out.set(own, to);
    to += own.length;
  }
  return out;
}

// `pages` are `{ id, name, nodes }`; the frames, their pictures and all variables as one packed design.
async function toDesign(api, name, pages, told = async () => {}) {
  const reader = new Reader(api);
  const made = [];
  const all = pages.flatMap((page) => framesOf(page.nodes).map((node) => ({ node, page: page.id })));
  for (const [at, { node, page }] of all.entries()) {
    await told(at + 1, all.length);
    const own = await reader.frame(node, page);
    if (own !== null) made.push(own);
  }
  const components = await reader.components((at, of) => told(at, of, true));
  const texts = await api.getLocalTextStylesAsync();
  for (const style of reader.styles.values()) {
    if (style && !texts.some((own) => own.id === style.id)) texts.push(style);
  }
  const used = [...reader.known].filter(([, found]) => found !== null).map(([id]) => id);
  const { tokens, modes, count } = toTokens(await readVariables(api.variables || api, await api.getLocalPaintStylesAsync(), texts, used));
  const frames = made.map((own) => {
    const schemes = {};
    for (const [home, mode] of own.modes) {
      const coll = modes.get(home);
      if (coll && coll.first !== mode && coll.schemes.has(mode)) schemes[coll.name] = coll.schemes.get(mode);
    }
    return Object.assign(own.frame, { schemes });
  });
  const book = {
    format: "aop-design", version: 1, name, pages: pages.map((page) => ({ id: page.id, name: page.name })), lost: reader.lost, frames,
  };
  if (components.length) book.components = components;
  const files = [{ path: "design.json", bytes: textBytes(JSON.stringify(book)) }];
  if (count + texts.length > 0) files.push({ path: "design.tokens.json", bytes: textBytes(JSON.stringify(tokens)) });
  for (const own of reader.pictures.values()) files.push({ path: "pictures/" + own.name, bytes: own.bytes });
  const left = Object.values(reader.lost).reduce((sum, one) => sum + one, 0);
  return { book, tokens, files, frames: frames.length, pictures: reader.pictures.size, components: components.length, count, lost: left };
}

// The tool refuses variantProperties when the set of the component has errors in it; its name says the same.
function choicesOf(node) {
  try {
    return Object.entries(node.variantProperties || {});
  } catch {
    return node.name.split(",").map((one) => one.split("=").map((part) => part.trim())).filter((one) => one.length === 2);
  }
}

const TOP = (node) => (node.parent && !["PAGE", "SECTION"].includes(node.parent.type) ? TOP(node.parent) : node);

async function pagesOf(scope) {
  const page = (own, nodes) => ({ id: own.id, name: own.name, nodes });
  if (scope === "selection") return [page(figma.currentPage, [...new Set(figma.currentPage.selection.map(TOP))])];
  if (scope === "page") return [page(figma.currentPage, figma.currentPage.children)];
  const all = figma.root.children.filter((own) => !own.isPageDivider);
  for (const own of all) await own.loadAsync();
  return all.map((own) => page(own, own.children)).filter((own) => framesOf(own.nodes).length > 0);
}

async function run() {
  // Dev Mode leaves the hidden layers of an instance out, and then it no longer fits its component.
  figma.skipInvisibleInstanceChildren = false;
  figma.showUI(__html__, { width: 320, height: 380, themeColors: true });
  const tell = (message) => figma.ui.postMessage(message);
  const picked = () => tell({ type: "picked", count: figma.currentPage.selection.length });
  figma.on("selectionchange", picked);
  figma.on("currentpagechange", picked);
  figma.ui.onmessage = async (message) => {
    if (message.type === "ready") return picked();
    try {
      if (message.type === "variables") {
        const texts = await figma.getLocalTextStylesAsync();
        const made = toTokens(await readVariables(figma.variables, await figma.getLocalPaintStylesAsync(), texts));
        const { count, collections, left } = made;
        const text = JSON.stringify(made.tokens, null, 1) + "\n";
        return tell({ type: "variables", name: figma.root.name, text, count, collections, texts: made.texts, left });
      }
      const step = async (at, of, part) => {
        tell({ type: "step", at, of, part });
        await new Promise((done) => setTimeout(done, 0));
      };
      const api = {
        variables: figma.variables,
        getVariableByIdAsync: (id) => figma.variables.getVariableByIdAsync(id),
        getImageByHash: (hash) => figma.getImageByHash(hash),
        getStyleByIdAsync: (id) => figma.getStyleByIdAsync(id),
        getLocalTextStylesAsync: () => figma.getLocalTextStylesAsync(),
        getLocalPaintStylesAsync: () => figma.getLocalPaintStylesAsync(),
      };
      const { files, frames, pictures, components, count, lost } = await toDesign(api, figma.root.name, await pagesOf(message.type), step);
      tell({ type: "design", name: figma.root.name, bytes: frames > 0 ? zipped(files) : null, frames, pictures, components, count, lost });
    } catch (error) {
      tell({ type: "failed", reason: error.message === "too_large" ? "too_large" : String(error) });
    }
  };
}

if (typeof figma !== "undefined") run();
if (typeof module !== "undefined") module.exports = { readVariables, toTokens, toDesign, zipped };
