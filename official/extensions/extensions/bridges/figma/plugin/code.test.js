// Run: node --test extensions/bridges/figma/plugin/code.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync, writeFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");
const { readVariables, toTokens, toDesign, zipped } = require("./code.js");

const to = (id) => ({ type: "VARIABLE_ALIAS", id });
const rgb = (r, g, b, a) => ({ r, g, b, a });
const variable = (id, collection, name, resolvedType, values, more) => ({
  id, key: "key-" + id, name, resolvedType, variableCollectionId: collection, valuesByMode: values,
  scopes: ["ALL_SCOPES"], codeSyntax: {}, description: "", remote: false, hiddenFromPublishing: false, ...more,
});

const collections = [
  { id: "C1", name: "Primitives", modes: [{ modeId: "m1", name: "Value" }], defaultModeId: "m1" },
  { id: "C2", name: "Theme", modes: [{ modeId: "d", name: "Dark" }, { modeId: "l", name: "Light" }], defaultModeId: "l" },
  { id: "C3", name: "Theme", modes: [{ modeId: "x", name: "Mode 1" }], defaultModeId: "x" },
];
const local = [
  variable("V1", "C1", "color/blue.500", "COLOR", { m1: rgb(0, 0, 1, 1) }),
  variable("V2", "C1", "space/4", "FLOAT", { m1: 16 }),
  variable("V3", "C2", "surface/link", "COLOR", { l: to("V1"), d: to("R1") }, { codeSyntax: { WEB: "--link" } }),
  variable("V4", "C2", "surface/veil", "COLOR", { l: rgb(0, 0, 0, 0.5) }),
  variable("V5", "C3", "gap", "FLOAT", { x: to("V2") }, { scopes: ["GAP"] }),
  variable("V6", "C3", "face", "STRING", { x: "Inter" }, { scopes: ["FONT_FAMILY"] }),
  variable("V7", "C3", "dim", "FLOAT", { x: 16 }, { scopes: ["OPACITY"] }),
  variable("V11", "C3", "border/56", "FLOAT", { x: 56 }, { scopes: [], hiddenFromPublishing: true }),
  variable("V12", "C3", "ink", "COLOR", { x: rgb(0, 0, 0, 1) }, { scopes: [] }),
  variable("V13", "C3", "heavy", "STRING", { x: to("V14") }, { scopes: ["FONT_STYLE"] }),
  variable("V14", "C3", "bold", "STRING", { x: "Semi Bold" }, { hiddenFromPublishing: true }),
  variable("V8", "C3", "lost", "COLOR", { x: to("gone") }),
  variable("V9", "C3", "after lost", "COLOR", { x: to("V8") }),
  variable("V10", "C3", "on", "BOOLEAN", { x: true }),
];
const library = {
  collection: { id: "L", name: "Library", modes: [{ modeId: "a", name: "Base" }], defaultModeId: "a", remote: true },
  variable: variable("R1", "L", "sky", "COLOR", { a: rgb(0.2, 0.4, 0.6, 1) }, { remote: true }),
};
const api = {
  getLocalVariableCollectionsAsync: async () => collections,
  getLocalVariablesAsync: async () => [...local],
  getVariableByIdAsync: async (id) => [...local, library.variable].find((one) => one.id === id) || null,
  getVariableCollectionByIdAsync: async (id) => (id === "L" ? library.collection : null),
};

test("variables keep their modes, types, aliases and ids", async () => {
  const made = toTokens(await readVariables(api, [{ paints: [{ type: "SOLID", boundVariables: { color: to("V12") } }] }]));
  const byPath = {};
  for (const [group, own] of Object.entries(made.tokens)) {
    if (group.startsWith("$")) continue;
    for (const [key, token] of Object.entries(own)) {
      byPath[token.$extensions.aop.path] = { token, place: `{${group}.${key}}`, more: token.$extensions.aop };
    }
  }
  assert.deepEqual(made.tokens.$extensions.aop.collections, [
    { name: "Primitives", schemes: ["Value"], default: "Value" },
    { name: "Theme", schemes: ["Light", "Dark"], default: "Light" },
    { name: "Theme 2", schemes: ["Mode 1"], default: "Mode 1" },
    { name: "Library", schemes: ["Base"], default: "Base" },
  ]);
  assert.deepEqual(byPath["surface.link"].more.schemes, {
    Light: byPath["color.blue\\.500"].place, Dark: byPath.sky.place,
  });
  assert.equal(byPath["surface.link"].more.id, "key-V3");
  assert.deepEqual(byPath["surface.link"].more.code, { WEB: "--link" });
  assert.deepEqual(byPath["surface.veil"].more.schemes, { Light: "#00000080", Dark: "#00000080" });
  assert.equal(byPath["space.4"].token.$value, "16px");
  assert.equal(byPath.gap.token.$type, "dimension");
  assert.equal(byPath.dim.token.$type, "number");
  assert.equal(byPath.dim.token.$value, 0.16);
  assert.equal(byPath["border.56"].token.$value, "56px");
  assert.equal(byPath["border.56"].more.hidden, true);
  assert.equal(byPath.ink.more.hidden, undefined);
  assert.equal(byPath.bold.token.$type, "number");
  assert.equal(byPath.bold.token.$value, 600);
  assert.equal(byPath.bold.more.hidden, undefined);
  assert.equal(byPath.face.token.$type, "font_family");
  assert.equal(byPath.on.token.$value, true);
  assert.deepEqual(made.left, ["lost", "after lost"]);
  assert.equal(made.count, 13);
  if (process.env.TOKENS_OUT) writeFileSync(process.env.TOKENS_OUT, JSON.stringify(made.tokens));
});

test("text styles keep their letters and the variables of each", async () => {
  const style = (name, cut, more) => ({
    id: "S:" + name, key: "key-" + name, name, description: "", fontSize: 32, fontName: { family: "Inter", style: cut },
    lineHeight: { unit: "AUTO" }, letterSpacing: { unit: "PERCENT", value: 0 }, textCase: "ORIGINAL", textDecoration: "NONE", ...more,
  });
  const texts = [
    style("Title/Large", "Semi Bold Italic", {
      description: "Top of a page", lineHeight: { unit: "PIXELS", value: 40 }, letterSpacing: { unit: "PERCENT", value: -2 },
      boundVariables: { fontSize: to("V2"), fontFamily: to("V6"), lineHeight: to("V7"), fontStyle: to("V14") },
    }),
    style("Label", "Italic", {
      lineHeight: { unit: "PERCENT", value: 125 }, letterSpacing: { unit: "PIXELS", value: 0.5 }, textCase: "UPPER",
      textDecoration: "UNDERLINE", boundVariables: { fontSize: to("gone") },
    }),
  ];
  const made = toTokens(await readVariables(api, [], texts));
  const place = (path) => {
    for (const [group, own] of Object.entries(made.tokens)) {
      const key = Object.keys(own).find((key) => key !== "aop" && own[key].$extensions.aop.path === path);
      if (key) return `{${group}.${key}}`;
    }
  };
  assert.equal(made.texts, 2);
  assert.deepEqual(made.tokens.text.t1.$value, {
    fontFamily: place("face"), fontSize: place("space.4"), fontWeight: place("bold"), fontStyle: "italic",
    lineHeight: "40px", letterSpacing: "-0.02em",
  });
  assert.equal(made.tokens.text.t1.$extensions.aop.path, "Title.Large");
  assert.equal(made.tokens.text.t1.$extensions.aop.note, "Top of a page");
  assert.deepEqual(made.tokens.text.t2.$value, {
    fontFamily: "Inter", fontSize: "32px", fontWeight: 400, fontStyle: "italic", lineHeight: 1.25, letterSpacing: "0.5px",
    textTransform: "uppercase", textDecoration: "underline",
  });
  if (process.env.TEXTS_OUT) writeFileSync(process.env.TEXTS_OUT, JSON.stringify(made.tokens));
});

test("a file without variables says so", () => {
  const made = toTokens({ collections: [], variables: [], left: [] });
  assert.equal(made.count, 0);
});

const at = (x, y, turn = 0) => {
  const [cos, sin] = [Math.cos(turn), Math.sin(turn)];
  return [[cos, -sin, x], [sin, cos, y]];
};
const paint = (color, more) => ({ type: "SOLID", visible: true, opacity: 1, blendMode: "NORMAL", color, ...more });
const node = (type, [x, y, width, height], more) => ({
  type, name: type, visible: true, relativeTransform: at(x, y), absoluteTransform: at(x + 100, y + 50), width, height, opacity: 1,
  blendMode: "PASS_THROUGH", fills: [], strokes: [], effects: [], resolvedVariableModes: {}, ...more,
});
const words = (characters, box, more, letters) => node("TEXT", box, {
  characters, textAutoResize: "WIDTH_AND_HEIGHT", textAlignHorizontal: "LEFT", textAlignVertical: "TOP",
  getStyledTextSegments: () => [{
    start: 0, end: characters.length, fontName: { family: "Inter", style: "Semi Bold" }, fontSize: 16, lineHeight: { unit: "PERCENT", value: 150 },
    letterSpacing: { unit: "PIXELS", value: 0 }, textCase: "ORIGINAL", textDecoration: "NONE", fills: [paint(rgb(0, 0, 0))], ...letters,
  }],
  ...more,
});
const reading = {
  ...api,
  getVariableByIdAsync: async (id) => {
    const own = await api.getVariableByIdAsync(id);
    return own && { ...own, resolveForConsumer: () => ({ value: rgb(0, 0, 1, 1) }) };
  },
  getStyleByIdAsync: async (id) => ({
    id, key: "key-" + id, name: "Body", description: "", fontName: { family: "Inter", style: "Regular" }, fontSize: 16,
    lineHeight: { unit: "AUTO" }, letterSpacing: { unit: "PIXELS", value: 0 }, textCase: "ORIGINAL", textDecoration: "NONE",
  }),
  getLocalTextStylesAsync: async () => [],
  getLocalPaintStylesAsync: async () => [],
  getImageByHash: (hash) => (hash === "pic" ? { getBytesAsync: async () => new Uint8Array([137, 80, 78, 71]) } : null),
};
const link = { boundVariables: { color: to("V3") } };
const design = (...nodes) => toDesign(reading, "Shop", [{ id: "0:1", name: "Main", nodes }]);

test("a frame keeps its flow, variables, letters and mode", async () => {
  const button = node("FRAME", [16, 16, 120, 40], {
    name: "Pay", layoutMode: "HORIZONTAL", primaryAxisAlignItems: "CENTER", counterAxisAlignItems: "CENTER", itemSpacing: 16,
    paddingLeft: 12, paddingRight: 12, paddingTop: 8, paddingBottom: 8, layoutSizingHorizontal: "HUG", layoutSizingVertical: "HUG",
    boundVariables: { itemSpacing: to("V5") }, fills: [paint(rgb(1, 0, 0), link)], cornerRadius: 8, clipsContent: true,
    children: [words("Pay", [12, 8, 30, 24], {}, { textStyleId: "S1", fills: [paint(rgb(1, 1, 1), link)] })],
  });
  const frame = node("FRAME", [0, 0, 390, 200], {
    name: "Checkout", layoutMode: "VERTICAL", itemSpacing: 0, paddingTop: 16, paddingLeft: 16, paddingRight: 16, paddingBottom: 16,
    fills: [paint(rgb(1, 1, 1))], resolvedVariableModes: { C2: "d" },
    children: [button, node("RECTANGLE", [0, 0, 9, 9], { visible: false })],
  });
  const made = await design(frame);
  const [own] = made.book.frames;
  assert.deepEqual([own.page, own.x, own.y, own.width, own.height, own.flow], ["0:1", 100, 50, 390, 200, "column"]);
  assert.deepEqual(own.schemes, { Theme: "Dark" });
  assert.equal(own.props.background, "#ffffff");
  const [pay] = own.children;
  assert.equal(own.children.length, 1);
  assert.deepEqual([pay.kind, pay.name, pay.hug, pay.snug, pay.away], ["row", "Pay", true, true, undefined]);
  assert.deepEqual(pay.box, { x: 16, y: 16, w: 120, h: 40 });
  assert.equal(pay.props.background, "var(key-V3, #0000ff)");
  assert.equal(pay.props.gap, "var(key-V5, 16px)");
  assert.equal(pay.props.padding, "8px 12px 8px 12px");
  assert.deepEqual([pay.props["border-radius"], pay.props.overflow], ["8px", "hidden"]);
  const [text] = pay.children;
  assert.deepEqual(text.box, { x: 28, y: 24, w: 30, h: 24 });
  assert.deepEqual([text.props.text, text.props.font, text.props.color], ["Pay", "var(key-S1, none)", "var(key-V3, #0000ff)"]);
  assert.deepEqual([text.props["font-weight"], text.props["line-height"]], ["600", "24px"]);
  assert.equal(made.tokens.text.t1.$extensions.aop.id, "key-S1");
  assert.deepEqual(made.book.lost, {});
});

test("a node in another mode than its frame keeps the plain colour", async () => {
  const chip = node("RECTANGLE", [0, 0, 20, 20], { fills: [paint(rgb(1, 0, 0), link)], resolvedVariableModes: { C2: "l" } });
  const frame = node("FRAME", [0, 0, 100, 100], { resolvedVariableModes: { C2: "d" }, children: [chip] });
  assert.equal((await design(frame)).book.frames[0].children[0].props.background, "#0000ff");
});

test("lines, shadows, ramps, pictures and shapes are layers of a style", async () => {
  const ramp = {
    type: "GRADIENT_LINEAR", visible: true, opacity: 0.5, blendMode: "MULTIPLY", gradientTransform: [[0, 1, 0], [-1, 0, 1]],
    gradientStops: [{ position: 0, color: rgb(1, 0, 0, 1) }, { position: 1, color: rgb(0, 0, 1, 0), ...link }],
  };
  const card = node("RECTANGLE", [10, 10, 100, 50], {
    fills: [{ type: "IMAGE", imageHash: "pic", scaleMode: "FILL", opacity: 1, blendMode: "NORMAL" }, ramp],
    strokes: [paint(rgb(0, 0, 0))], strokeWeight: 2, strokeAlign: "INSIDE", strokeCap: "NONE", strokeJoin: "MITER", dashPattern: [4],
    effects: [{ type: "DROP_SHADOW", visible: true, color: rgb(0, 0, 0, 0.25), offset: { x: 0, y: 4 }, radius: 8, spread: 1, blendMode: "NORMAL" },
      { type: "LAYER_BLUR", visible: true, radius: 6 }],
    topLeftRadius: 40, topRightRadius: 0, bottomRightRadius: 0, bottomLeftRadius: 40,
  });
  const icon = node("VECTOR", [0, 0, 24, 24], {
    fills: [paint(rgb(0, 0, 0))], fillGeometry: [{ windingRule: "EVENODD", data: "M 0 0 L 24 0 L 0 24 Z" }], relativeTransform: at(50, 60, Math.PI / 2),
  });
  const line = node("LINE", [0, 90, 80, 0], { strokes: [paint(rgb(0, 0, 0))], strokeWeight: 1, strokeCap: "ARROW_LINES", strokeAlign: "CENTER" });
  const mask = node("ELLIPSE", [150, 10, 40, 40], { isMask: true, fills: [paint(rgb(0, 0, 0))] });
  const face = node("RECTANGLE", [145, 5, 50, 50], { fills: [{ type: "IMAGE", imageHash: "gone", scaleMode: "FIT" }] });
  const made = await design(node("FRAME", [0, 0, 200, 100], { children: [card, icon, line, node("GROUP", [150, 10, 40, 40], { children: [mask, face] })] }));
  const [one, drawn, ruled, group] = made.book.frames[0].children;
  const style = JSON.parse(one.props.style);
  assert.deepEqual(style.layers.map((own) => Object.keys(own.content)[0]), ["shadow", "fill", "fill", "stroke", "blur"]);
  assert.equal(style.corners[0] + style.corners[3] <= 50, true);
  const [shade, photo, fade, edge] = style.layers;
  assert.deepEqual([shade.content.shadow.blur, shade.content.shadow.color.alpha], [8, 0.25]);
  assert.equal(photo.content.fill.image.hash, "pic.png");
  assert.deepEqual([fade.opacity, fade.blend, fade.content.fill.gradient.stops[1].color.variable], [0.5, "multiply", "var:key-V3"]);
  assert.deepEqual([fade.content.fill.gradient.start, fade.content.fill.gradient.end], [{ x: 50, y: 0 }, { x: 50, y: 50 }]);
  assert.deepEqual([edge.content.stroke.align, edge.content.stroke.dashes], ["inside", [4, 4]]);
  const ids = style.layers.flatMap((own) => [own.id, ...((own.content.fill || {}).gradient || { stops: [] }).stops.map((stop) => stop.id)]);
  assert.equal(new Set(ids).size, ids.length);
  assert.equal(Math.max(...ids), style.high_water);
  assert.deepEqual([drawn.children[0].kind, drawn.children[0].props["fill-rule"], drawn.props.transform], ["path", "evenodd", "matrix(0, 1, -1, 0, 0, 0)"]);
  assert.equal(ruled.children[0].props.d, "M0 0L80 0");
  const [clip] = group.children;
  assert.deepEqual([clip.props["border-radius"], clip.props.overflow, clip.box.x, clip.children[0].box.x], ["20px", "hidden", 150, 145]);
  assert.deepEqual(made.book.lost, { arrow: 1, picture: 1 });
  assert.deepEqual(made.files.map((own) => own.path), ["design.json", "design.tokens.json", "pictures/pic.png"]);
});

test("a plain line is a box as thick as it is", async () => {
  const line = node("LINE", [0, 90, 80, 0], { strokes: [paint(rgb(0, 0, 1))], strokeWeight: 2, strokeCap: "NONE" });
  const [rule] = (await design(node("FRAME", [0, 0, 200, 100], { children: [line] }))).book.frames[0].children;
  assert.deepEqual([rule.kind, rule.props, rule.box, rule.children], ["card", { background: "#0000ff" }, { x: 0, y: 88, w: 80, h: 2 }, undefined]);
});

test("texts of a fixed height stand in a box, and loose nodes get a frame", async () => {
  const held = words("Hi\u2028there", [0, 0, 80, 60], { textAutoResize: "TRUNCATE", textAlignVertical: "CENTER", name: "Note", opacity: 0.5 });
  const loose = words("Loose", [5, 5, 40, 20], { absoluteBoundingBox: { x: 105, y: 55, width: 40, height: 20 } });
  const section = node("SECTION", [0, 0, 300, 300], { children: [node("FRAME", [0, 0, 100, 100], { children: [held] })] });
  const [first, second] = (await design(section, loose)).book.frames;
  const [box] = first.children;
  assert.deepEqual([box.flow, box.props["justify-content"], box.props.overflow, box.children[0].box], ["column", "center", "hidden", undefined]);
  assert.deepEqual([box.children[0].props.text, box.children[0].props.color], ["Hi\nthere", "#00000080"]);
  assert.deepEqual([second.x, second.y, second.width, second.height], [105, 55, 40, 20]);
  assert.deepEqual(second.children[0].box, { x: 0, y: 0, w: 40, h: 20 });
});

test("components come with their looks, and instances say which one they are", async () => {
  const main = (id, size, more) => {
    const label = words("Pay", [8, 8, 30, 24]);
    const hint = words("New", [40, 8, 30, 24], { visible: false });
    return node("COMPONENT", [10, size === "Large" ? 60 : 10, 46, 40], {
      id, name: "Size=" + size, layoutMode: "HORIZONTAL", itemSpacing: 4, layoutSizingHorizontal: "HUG", layoutSizingVertical: "HUG",
      variantProperties: { Size: size }, fills: [paint(rgb(1, 0, 0))], children: [label, hint], ...more,
    });
  };
  const [small, large] = [main("1:1", "Small"), main("1:2", "Large")];
  const set = node("COMPONENT_SET", [0, 0, 100, 120], { id: "1:0", name: "Button", description: "Pays", defaultVariant: large, children: [small, large] });
  for (const own of set.children) own.parent = set;
  const far = node("COMPONENT", [0, 0, 24, 24], { id: "9:1", name: "Star", remote: true, parent: null, children: [] });
  const used = node("INSTANCE", [20, 20, 46, 40], {
    name: "Buy", getMainComponentAsync: async () => small,
    children: [words("Buy", [8, 8, 30, 24]), words("", [40, 8, 1, 24], { fontName: { family: "Inter", style: "Regular" }, fontSize: 16,
      lineHeight: { unit: "AUTO" }, letterSpacing: { unit: "PIXELS", value: 0 }, textCase: "ORIGINAL", textDecoration: "NONE", fills: [] })],
  });
  const star = node("INSTANCE", [80, 20, 24, 24], { getMainComponentAsync: async () => far, children: [] });
  const { book } = await design(node("FRAME", [0, 0, 200, 100], { children: [used, star] }), set, far);
  assert.deepEqual(book.components.map(({ name, about, looks }) => [name, about, looks.map((look) => [look.id, look.choices])]), [
    ["Button", "Pays", [["1:2", [["Size", "Large"]]], ["1:1", [["Size", "Small"]]]]], ["Star", "", [["9:1", []]]],
  ]);
  const { layer } = book.components[0].looks[1];
  assert.deepEqual([layer.box, layer.component, layer.away, layer.snug], [{ x: 0, y: 0, w: 46, h: 40 }, "1:1", undefined, true]);
  assert.deepEqual(layer.children.map((own) => own.props.hidden), [undefined, "true"]);
  const [shop, kit, loose] = book.frames;
  assert.deepEqual(shop.children.map((own) => [own.component, own.away]), [["1:1", true], ["9:1", true]]);
  assert.deepEqual(shop.children[0].children.map((own) => [own.props.text, own.props.hidden]), [["Buy", undefined], [" ", "true"]]);
  assert.deepEqual(kit.children.map((own) => own.component), ["1:1", "1:2"]);
  assert.deepEqual([loose.children[0].component, loose.children[0].box], ["9:1", { x: 0, y: 0, w: 24, h: 24 }]);
  assert.deepEqual(book.lost, {});
});

test("the packed file opens with the usual tools", async () => {
  const { mkdtempSync } = require("node:fs");
  const { execFileSync } = require("node:child_process");
  const { files } = await design(node("FRAME", [0, 0, 10, 10], { name: "가게 🥐", children: [] }));
  const home = mkdtempSync(require("node:os").tmpdir() + "/design-");
  writeFileSync(home + "/kit.zip", zipped(files));
  execFileSync("unzip", ["-tq", home + "/kit.zip"]);
  const read = JSON.parse(execFileSync("unzip", ["-p", home + "/kit.zip", "design.json"]));
  assert.equal(read.frames[0].name, "가게 🥐");
});

test("layers that stand by their place say which sides they keep to", async () => {
  const held = (horizontal, vertical, more) => node("FRAME", [4, 4, 10, 10], { constraints: { horizontal, vertical }, children: [], ...more });
  const plain = node("FRAME", [0, 0, 100, 40], { children: [held("MIN", "MIN"), held("MAX", "STRETCH"), held("CENTER", "SCALE")] });
  const row = node("FRAME", [0, 50, 100, 40], { layoutMode: "HORIZONTAL", children: [held("MAX", "MAX"), held("MAX", "MIN", { layoutPositioning: "ABSOLUTE" })] });
  const { frames } = (await design(node("FRAME", [0, 0, 200, 100], { children: [plain, row] }))).book;
  const [first, second] = frames[0].children.map((own) => own.children.map((one) => one.pins));
  assert.deepEqual(first, [undefined, { x: "end", y: "both" }, { x: "middle", y: "scale" }]);
  assert.deepEqual(second, [undefined, { x: "end" }]);
});

test("a drawn mask over one colour is its shape in that colour", async () => {
  const whole = (x, y) => ({ absoluteTransform: [[1, 0, x], [0, 1, y]] });
  const data = "M 0 0 L 20 0 L 0 20 Z";
  const mask = node("VECTOR", [10, 10, 20, 20], { ...whole(10, 10), isMask: true, fills: [paint(rgb(0, 0, 0))], fillGeometry: [{ windingRule: "NONZERO", data }] });
  const icon = async (cover) => {
    const made = await design(node("FRAME", [0, 0, 60, 60], { children: [mask, cover] }));
    return { lost: made.book.lost.mask, text: JSON.stringify(made.book.frames[0].children), count: made.book.frames[0].children.length };
  };
  const red = { fills: [paint(rgb(1, 0, 0))] };
  const over = await icon(node("RECTANGLE", [8, 8, 24, 24], { ...whole(8, 8), ...red }));
  assert.deepEqual([over.lost, over.count, over.text.includes('"d":')], [undefined, 1, true]);
  const part = await icon(node("RECTANGLE", [8, 8, 10, 24], { ...whole(8, 8), ...red }));
  assert.deepEqual([part.lost, part.count], [undefined, 1]);
  const [holder] = JSON.parse(part.text);
  const [shape, under] = holder.children;
  assert.deepEqual([holder.box, shape.mask, under.mask, under.children.length], [{ x: 10, y: 10, w: 20, h: 20 }, undefined, "alpha", 1]);
  assert.equal(shape.children[0].props.d, data);
});

test("a mask by its light is told as one", async () => {
  const mask = node("ELLIPSE", [0, 0, 20, 20], { isMask: true, maskType: "LUMINANCE", fills: [paint(rgb(1, 1, 1))] });
  const { frames, lost } = (await design(node("FRAME", [0, 0, 60, 60], { children: [mask, node("RECTANGLE", [0, 0, 30, 30])] }))).book;
  assert.deepEqual([frames[0].children[0].children[1].mask, lost], ["luminance", {}]);
});

test("words of one text keep the look each has", async () => {
  const look = (more) => ({ fontName: { family: "Inter", style: "Regular" }, fontSize: 14, lineHeight: { unit: "PIXELS", value: 20 },
    letterSpacing: { unit: "PIXELS", value: 0 }, textCase: "ORIGINAL", textDecoration: "NONE", fills: [paint(rgb(0, 0, 0))], ...more });
  const large = look({ fontSize: 24, textDecoration: "UNDERLINE", fills: [paint(rgb(1, 0, 0))] });
  const text = words("Orders today", [0, 0, 100, 30], { getStyledTextSegments: () => [
    { start: 0, end: 3, characters: "Ord", ...look() }, { start: 3, end: 7, characters: "ers ", ...look() }, { start: 7, end: 12, characters: "today", ...large },
  ] });
  const { frames, lost } = (await design(node("FRAME", [0, 0, 200, 100], { children: [text] }))).book;
  const { runs, "font-size": size } = frames[0].children[0].props;
  assert.deepEqual([size, lost], ["24px", {}]);
  assert.deepEqual(JSON.parse(runs), [
    { words: "Orders ", "font-size": "14px", "text-decoration": "none", color: "#000000" }, { words: "today" },
  ]);
});

test("a combined shape keeps the shapes in it", async () => {
  const square = (x, more) => node("RECTANGLE", [x, 5, 20, 20], { name: "Square", fillGeometry: [{ windingRule: "NONZERO", data: "M0 0H20V20H0Z" }], ...more });
  const cut = (children) => node("BOOLEAN_OPERATION", [10, 5, 30, 20], { booleanOperation: "SUBTRACT", children, fills: [paint(rgb(1, 0, 0))],
    fillGeometry: [{ windingRule: "NONZERO", data: "M0 0H10V20H0Z" }] });
  const read = async (own) => (await design(node("FRAME", [0, 0, 60, 60], { children: [own] }))).book.frames[0].children[0].children[0];
  const own = await read(cut([square(10), square(20)]));
  assert.deepEqual([own.kind, own.props.combine, "d" in own.props, "style" in own.props], ["group", "subtract", false, true]);
  assert.deepEqual(own.children.map((one) => [one.kind, one.name, one.props.transform]), [["path", "Square", undefined], ["path", "Square", "matrix(1, 0, 0, 1, 10, 0)"]]);
  const lined = await read(cut([square(10, { strokes: [paint(rgb(0, 0, 0))] }), square(20)]));
  assert.deepEqual([lined.kind, lined.props.d], ["path", "M0 0H10V20H0Z"]);
});

test("a padding names the variable of each side", async () => {
  const { frames } = (await design(node("FRAME", [0, 0, 60, 60], { layoutMode: "HORIZONTAL", children: [],
    paddingTop: 4, paddingRight: 8, paddingBottom: 4, paddingLeft: 8, boundVariables: { paddingRight: to("V2"), paddingLeft: to("V2") } }))).book;
  assert.match(frames[0].props.padding, /^4px var\([^)]*, 8px\) 4px var\([^)]*, 8px\)$/);
});

test("one variable that a file holds twice comes once", () => {
  const more = { key: "same" };
  const twice = [
    variable("A1", "C1", "ink", "COLOR", { m1: rgb(0, 0, 0, 1) }, more),
    variable("A2", "C1", "ink", "COLOR", { m1: rgb(0, 0, 0, 1) }, more),
    variable("A3", "C1", "ink", "COLOR", { m1: to("A2") }),
  ];
  const { tokens, count } = toTokens({ collections: [collections[0]], variables: twice, left: [] });
  const all = Object.entries(tokens).filter(([group]) => !group.startsWith("$")).flatMap(([group, own]) =>
    Object.entries(own).map(([key, token]) => [`{${group}.${key}}`, token.$extensions.aop]));
  assert.equal(count, 2);
  assert.deepEqual(all.map(([, own]) => own.path), ["ink", "ink 2"]);
  assert.equal(all[1][1].schemes.Value, all[0][0]);
});

test("hidden layers of an instance are read in Dev Mode too", () => {
  const nothing = () => {};
  const own = { skipInvisibleInstanceChildren: true, showUI: nothing, on: nothing, ui: {} };
  runInNewContext(readFileSync(require.resolve("./code.js"), "utf8"), { figma: own, __html__: "" });
  assert.equal(own.skipInvisibleInstanceChildren, false);
});
