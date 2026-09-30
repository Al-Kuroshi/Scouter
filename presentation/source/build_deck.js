// Builds Scout_Framework.pptx (12 slides + 3 appendix) from the blueprint.
const pptxgen = require("pptxgenjs");
const path = require("path");
const fs = require("fs");
const spec = require("./diagram_spec");

const OUT = process.argv[2] || "Scout_Framework.pptx";
const IMG = (f) => path.join(__dirname, "img", f);
const b64 = (f) => "image/png;base64," + fs.readFileSync(IMG(f)).toString("base64");

const K = {
  ink: "0F172A", ink2: "1E293B", teal: "0F766E", teal2: "14B8A6", tealBg: "CCFBF1",
  amber: "B45309", amber2: "F59E0B", amberBg: "FEF3C7", indigo: "4F46E5", indigoBg: "E0E7FF",
  blue: "2563EB", blueBg: "DBEAFE", slate: "334155", muted: "475569", light: "F1F5F9",
  line: "CBD5E1", white: "FFFFFF", red: "DC2626", ice: "CBD5E1",
};
const FONT = "Arial", MONO = "Courier New";

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE";                         // 13.333 x 7.5 in
pres.title = "Scout: Teaching Software to Read and Complete Any Web Page";
pres.author = "Scout project";

let n = 0;
function base(opts = {}) {
  const s = pres.addSlide();
  n += 1;
  s.background = { color: opts.dark ? K.ink : K.white };
  if (!opts.noFooter) {
    s.addText(`Scout framework  ·  September 2026  ·  ${n}`, { x: 0.6, y: 7.05, w: 6, h: 0.3, fontFace: FONT,
      fontSize: 10, color: opts.dark ? "94A3B8" : "94A3B8", margin: 0, isTextBox: true });
  }
  return s;
}
function chip(s, text, x, y, opts = {}) {
  const w = 0.2 + text.length * 0.1;
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h: 0.32, rectRadius: 0.08,
    fill: { color: opts.fill || K.teal }, line: { color: opts.fill || K.teal } });
  s.addText(text, { x, y, w, h: 0.32, fontFace: MONO, fontSize: 12, bold: true, color: opts.color || K.white,
    align: "center", valign: "middle", margin: 0, isTextBox: true });
  return w;
}
function title(s, kicker, text, opts = {}) {
  chip(s, kicker, 0.6, 0.45, opts);
  s.addText(text, { x: 0.6, y: 0.85, w: 12.1, h: 0.95, fontFace: FONT, fontSize: 28, bold: true,
    color: opts.dark ? K.white : K.ink, margin: 0, valign: "top", isTextBox: true });
}
function card(s, x, y, w, h, fill = K.light) {
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.1, fill: { color: fill },
    line: { color: fill } });
}
function num(s, x, y, t, color = K.teal, d = 0.5) {
  s.addShape(pres.shapes.OVAL, { x, y, w: d, h: d, fill: { color }, line: { color } });
  s.addText(t, { x, y, w: d, h: d, fontFace: FONT, fontSize: 16, bold: true, color: K.white, align: "center",
    valign: "middle", margin: 0, isTextBox: true });
}
function frame(s, img, x, y, w, h) {
  s.addShape(pres.shapes.RECTANGLE, { x: x - 0.04, y: y - 0.04, w: w + 0.08, h: h + 0.08, fill: { color: K.white },
    line: { color: K.line, width: 1 }, shadow: { type: "outer", color: "000000", opacity: 0.18, blur: 6, offset: 2, angle: 90 } });
  s.addImage({ data: b64(img), x, y, w, h });
}

// ---------------------------------------------------------------- 1 Title
{
  const s = base({ dark: true, noFooter: true });
  chip(s, "scout", 0.7, 1.2, { fill: K.amber2, color: K.ink });
  s.addText("Scout: Teaching Software to Read and Complete Any Web Page", { x: 0.7, y: 1.7, w: 5.9, h: 2.6,
    fontFace: FONT, fontSize: 38, bold: true, color: K.white, margin: 0, valign: "top", isTextBox: true });
  s.addText("A framework that turns web pages into structured questions and actions for AI agents and software",
    { x: 0.7, y: 4.45, w: 5.6, h: 1.0, fontFace: FONT, fontSize: 17, color: K.ice, margin: 0, valign: "top", isTextBox: true });
  s.addText("September 2026", { x: 0.7, y: 6.6, w: 4, h: 0.35, fontFace: FONT, fontSize: 12, color: "94A3B8", margin: 0, isTextBox: true });
  frame(s, "annotated_form.png", 6.95, 1.55, 5.75, 5.75 * 473 / 980);
  s.addText("What Scout sees: every field and button, named with a stable id", { x: 6.95, y: 4.5, w: 5.75, h: 0.4,
    fontFace: FONT, fontSize: 12, italic: true, color: K.ice, margin: 0, isTextBox: true });
  s.addNotes("Scout is a framework that lets any piece of software, or any AI agent, understand a web page the way a person does, operate it, and check the result. The screenshot is a real insurance form: Scout has found every question and button and given each a stable id.");
}

// ---------------------------------------------------------------- 2 Problem
{
  const s = base();
  title(s, "q:the-problem", "Software and AI agents can't reliably use web forms built for people");
  const pts = [
    ["Built for eyes and hands", "Custom dropdowns, hidden menus, fields without labels, tables of inputs."],
    ["Every shortcut breaks", "Screen-scraping is brittle, raw HTML is noisy, screenshots alone lose structure."],
    ["Every site is different", "One-off scripts per site don't scale."],
  ];
  pts.forEach(([h, t], i) => {
    const y = 2.15 + i * 1.45;
    num(s, 0.6, y, String(i + 1), K.teal);
    s.addText(h, { x: 1.3, y: y - 0.05, w: 4.3, h: 0.45, fontFace: FONT, fontSize: 19, bold: true, color: K.ink, margin: 0, isTextBox: true });
    s.addText(t, { x: 1.3, y: y + 0.4, w: 4.3, h: 0.8, fontFace: FONT, fontSize: 14, color: K.muted, margin: 0, valign: "top", isTextBox: true });
  });
  const iw = 6.6, ih = iw * 528 / 980, ix = 6.1, iy = 2.1;
  frame(s, "messy_form.png", ix, iy, iw, ih);
  const q = [
    [0.13, 0.55, "Is this a dropdown?", -0.2, 0.5],
    [0.40, 0.17, "Which answer is selected?", 0.1, -0.55],
    [0.79, 0.55, "What does this button do?", -1.4, 0.5],
  ];
  q.forEach(([fx, fy, label, dx, dy]) => {
    const cx = ix + fx * iw, cy = iy + fy * ih;
    s.addShape(pres.shapes.OVAL, { x: cx - 0.22, y: cy - 0.22, w: 0.44, h: 0.44, fill: { color: K.amber2 }, line: { color: K.white, width: 2 } });
    s.addText("?", { x: cx - 0.22, y: cy - 0.22, w: 0.44, h: 0.44, fontFace: FONT, fontSize: 18, bold: true, color: K.ink, align: "center", valign: "middle", margin: 0, isTextBox: true });
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: cx + dx, y: cy + dy, w: 2.3, h: 0.38, rectRadius: 0.06, fill: { color: K.ink }, line: { color: K.ink } });
    s.addText(label, { x: cx + dx, y: cy + dy, w: 2.3, h: 0.38, fontFace: FONT, fontSize: 12, bold: true, color: K.white, align: "center", valign: "middle", margin: 0, isTextBox: true });
  });
  s.addText("A real workers'-comp form: a table of inputs, a search-only dropdown, toggle buttons", { x: ix, y: iy + ih + 0.12, w: iw, h: 0.35, fontFace: FONT, fontSize: 11, italic: true, color: K.muted, margin: 0, isTextBox: true });
  s.addNotes("Web forms are built for people. A program sees custom widgets, tables of inputs, fields with no labels and buttons whose effect is unknown. Scraping breaks, raw HTML is noisy, and a screenshot on its own has no structure. And every site is different.");
}

// ---------------------------------------------------------------- 3 Architecture (native shapes from the shared spec)
{
  const s = base({ noFooter: true });
  const P = (v) => v / 144;
  s.addText("One framework between any consumer and any web page", { x: P(70), y: P(18), w: P(1780), h: P(60),
    fontFace: FONT, fontSize: 28, bold: true, color: K.ink, margin: 0, isTextBox: true });
  s.addText("Any consumer → one interface → page understood (page text first, OCR as fallback) → operated like a person → verified results",
    { x: P(70), y: P(76), w: P(1780), h: P(32), fontFace: FONT, fontSize: 12, color: K.muted, margin: 0, isTextBox: true });
  for (const b of spec.bands) {
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: P(60), y: P(b.y), w: P(1810), h: P(b.h), rectRadius: 0.07,
      fill: { color: b.fill }, line: { color: b.fill } });
    const nlines = b.label.length + (b.badge ? 1.3 : 0);
    let y = b.y + b.h / 2 - (nlines * 24) / 2;
    s.addText(b.label.join("\n"), { x: P(74), y: P(y), w: P(170), h: P(b.label.length * 24 + 4), fontFace: FONT, fontSize: 10,
      bold: true, color: b.stroke, margin: 0, valign: "top", isTextBox: true });
    y += b.label.length * 24 + 6;
    if (b.badge) {
      s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: P(74), y: P(y), w: P(164), h: P(26), rectRadius: 0.09,
        fill: { color: K.white }, line: { color: K.red, width: 1.25 } });
      s.addText(b.badge, { x: P(74), y: P(y), w: P(164), h: P(26), fontFace: FONT, fontSize: 6.5, bold: true, color: K.red,
        align: "center", valign: "middle", margin: 0, isTextBox: true });
    }
  }
  for (const x of spec.boxes) {
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: P(x.x), y: P(x.y), w: P(x.w), h: P(x.h), rectRadius: 0.06,
      fill: { color: x.accent ? spec.C.amberBg : x.fill },
      line: { color: x.accent ? spec.C.amber : x.stroke, width: x.accent ? 2 : 1, dashType: x.accent ? "dash" : "solid" } });
    if (x.panel) {
      s.addText(x.title, { x: P(x.x + 20), y: P(x.y + 12), w: P(300), h: P(30), fontFace: FONT, fontSize: 10.5, bold: true,
        color: spec.C.blue, margin: 0, isTextBox: true, charSpacing: 1 });
      continue;
    }
    const runs = [{ text: x.title, options: { fontFace: x.monoTitle ? MONO : FONT, fontSize: 12, bold: true, color: K.ink, breakLine: true } }];
    (x.cap || []).forEach((c, i, arr) => runs.push({ text: c, options: { fontFace: x.mono ? MONO : FONT, fontSize: x.small ? 8 : 9,
      color: K.muted, breakLine: i < arr.length - 1 || !!x.note } }));
    if (x.note) runs.push({ text: x.note, options: { fontFace: FONT, fontSize: 8, bold: true, color: spec.C.amber } });
    s.addText(runs, { x: P(x.x + 6), y: P(x.y + 4), w: P(x.w - 12), h: P(x.h - 8), align: "center", valign: "middle",
      margin: 0, isTextBox: true, paraSpaceAfter: 0 });
  }
  for (const a of spec.arrows) {
    const up = a.y2 < a.y1, horiz = a.y1 === a.y2;
    const col = a.color || K.ink;
    const line = { color: col, width: 2, dashType: a.dashed ? "dash" : "solid" };
    if (horiz) { line.endArrowType = "triangle"; if (a.two) line.beginArrowType = "triangle"; }
    else if (up) { line.beginArrowType = "triangle"; }
    else { line.endArrowType = "triangle"; if (a.two) line.beginArrowType = "triangle"; }
    s.addShape(pres.shapes.LINE, { x: P(Math.min(a.x1, a.x2)), y: P(Math.min(a.y1, a.y2)), w: P(Math.abs(a.x2 - a.x1)),
      h: P(Math.abs(a.y2 - a.y1)), line });
  }
  // legend
  const ly = P(950);
  s.addText("Legend", { x: P(70), y: ly - 0.12, w: 0.8, h: 0.25, fontFace: FONT, fontSize: 9, bold: true, color: K.ink, margin: 0, isTextBox: true });
  let lx = P(170);
  const item = (draw, text, tw) => { draw(lx); s.addText(text, { x: lx + 0.5, y: ly - 0.12, w: tw, h: 0.25, fontFace: FONT, fontSize: 9, color: K.muted, margin: 0, isTextBox: true }); lx += 0.5 + tw + 0.3; };
  item((x) => s.addShape(pres.shapes.LINE, { x, y: ly, w: 0.4, h: 0, line: { color: K.ink, width: 2, endArrowType: "triangle" } }), "main path", 0.8);
  item((x) => s.addShape(pres.shapes.LINE, { x, y: ly, w: 0.4, h: 0, line: { color: spec.C.amber, width: 2, dashType: "dash", endArrowType: "triangle" } }), "fallback (OCR when the page gives no text)", 2.9);
  item((x) => s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y: ly - 0.09, w: 0.4, h: 0.18, rectRadius: 0.09, fill: { color: K.white }, line: { color: K.red, width: 1.25 } }), "guardrail", 0.8);
  item((x) => s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y: ly - 0.09, w: 0.4, h: 0.18, rectRadius: 0.09, fill: { color: spec.C.amberBg }, line: { color: spec.C.amber, width: 1.5, dashType: "dash" } }), "roadmap", 0.8);
  s.addNotes("Read it top to bottom. Any consumer - an AI agent, a script, other software or a person - talks to one interface: a Python API, a local server with a command-line client, or the stand-alone Page Scout. The live tools (observe, fill, click, errors) sit on an engine with two halves: Understand finds and names every element and the question each field asks; Interact fills like a person, verifies, and can probe what elements do. Underneath is the visual layer: screenshots, pixel diffs, a text view for AI, and OCR as the fallback when the page itself gives no text. Guardrails are on every layer. OCR is active in the Page Scout today; wiring it into the live tools is the next roadmap item.");
}

// ---------------------------------------------------------------- 4 What a consumer gets
{
  const s = base();
  title(s, "a:observe", "Every page becomes a list of questions and actions, with ids");
  const y = 2.3, w1 = 3.55, h1 = w1 * 528 / 980, h2 = w1 * 473 / 980;
  frame(s, "messy_form.png", 0.6, y, w1, h1);
  frame(s, "annotated_form.png", 4.75, y, w1, h2);
  for (const ax of [4.2, 8.35]) {
    s.addShape(pres.shapes.RIGHT_ARROW, { x: ax, y: y + 0.75, w: 0.45, h: 0.4, fill: { color: K.teal }, line: { color: K.teal } });
  }
  card(s, 8.9, y - 0.05, 3.85, 2.8, K.ink);
  const json = [
    '{"id": "q:class-code-row-1",',
    ' "question": "Class Code (row 1)",',
    ' "kind": "dropdown (type to',
    '          search, then pick)",',
    ' "required": false, "value": null}',
    '',
    '{"id": "q:payroll-row-1",',
    ' "question": "Payroll (row 1)",',
    ' "kind": "text", "value": null}',
    '',
    '{"id": "a:next", "label": "Next",',
    ' "kind": "button", "disabled": false}',
  ].join("\n");
  s.addText(json, { x: 9.05, y: y + 0.1, w: 3.6, h: 2.6, fontFace: MONO, fontSize: 9.5, color: "E2E8F0", margin: 0, valign: "top", isTextBox: true });
  const caps = [["What the page shows", 0.6], ["What Scout sees", 4.75], ["What your software gets", 8.9]];
  caps.forEach(([t, x]) => s.addText(t, { x, y: 5.3, w: 3.8, h: 0.4, fontFace: FONT, fontSize: 16, bold: true, color: K.ink, margin: 0, isTextBox: true }));
  s.addText("question text · kind · options · current value · required · errors", { x: 0.6, y: 5.75, w: 7.5, h: 0.35, fontFace: FONT, fontSize: 13, color: K.muted, margin: 0, isTextBox: true });
  s.addText("stable ids across calls", { x: 8.9, y: 5.75, w: 3.8, h: 0.35, fontFace: FONT, fontSize: 13, color: K.muted, margin: 0, isTextBox: true });
  s.addNotes("observe() returns what a program needs: each question's text, the kind of answer it takes (here a search-as-you-type dropdown and a text box in a table), options, the current value, whether it's required, and any error message. Every field and button gets an id that stays the same across calls, so a consumer can say 'fill q:payroll-row-1' or 'click a:next'.");
}

// ---------------------------------------------------------------- 5 Understanding
{
  const s = base();
  title(s, "a:understand", "It finds what a person would see, including what's hidden in the code");
  const cells = [
    ["Native controls & ARIA", "links, buttons, inputs, selects, roles like combobox and switch"],
    ["Event listeners", "clickable divs found by their React, Vue or DOM listeners"],
    ["Shadow DOM & frames", "components and same-origin iframes are searched too"],
    ["Scrolling panels", "inner scroll areas walked step by step and stitched"],
    ["Hover-only menus", "menus that only exist while the mouse is over them"],
    ["Table grids", "inputs named by column and row: “Payroll (row 1)”"],
  ];
  const cw = 3.85, ch = 1.6;
  cells.forEach(([h, t], i) => {
    const x = 0.6 + (i % 3) * (cw + 0.3), y = 2.2 + Math.floor(i / 3) * (ch + 0.3);
    card(s, x, y, cw, ch);
    num(s, x + 0.25, y + 0.3, String(i + 1), i === 5 ? K.amber : K.teal, 0.5);
    s.addText(h, { x: x + 0.95, y: y + 0.28, w: cw - 1.1, h: 0.5, fontFace: FONT, fontSize: 16, bold: true, color: K.ink, margin: 0, valign: "middle", isTextBox: true });
    s.addText(t, { x: x + 0.95, y: y + 0.8, w: cw - 1.15, h: 0.7, fontFace: FONT, fontSize: 12, color: K.muted, margin: 0, valign: "top", isTextBox: true });
  });
  s.addText([{ text: "18 element types", options: { bold: true, color: K.teal } }, { text: "  ·  guardrail rules checked on every element", options: { color: K.muted } }],
    { x: 0.6, y: 6.2, w: 12, h: 0.5, fontFace: FONT, fontSize: 18, margin: 0, isTextBox: true });
  s.addNotes("Discovery runs inside the page. Besides normal controls it catches elements that are only clickable because code listens to them, looks inside web components and frames, walks inner scrolling panels, records menus that only appear on hover, and names inputs in tables by their column header and row.");
}

// ---------------------------------------------------------------- 6 Fallback ladder
{
  const s = base();
  title(s, "a:fallback", "Page text first, OCR when the page doesn't say");
  const rungs = [
    ["Accessible name", "aria-label, <label>"],
    ["Visible text", "text, alt, title"],
    ["Surrounding text", "the question before a field, table column header"],
    ["Weak hints", "icon name, placeholder, name, id"],
    ["OCR on the screenshot", "when the page gives nothing usable"],
    ["Probe", "hover or click to learn what it does"],
  ];
  rungs.forEach(([h, t], i) => {
    const y = 2.0 + i * 0.72, isOcr = i === 4, isProbe = i === 5;
    const fill = isOcr ? K.amberBg : isProbe ? K.blueBg : K.light;
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: 0.6, y, w: 7.2, h: 0.6, rectRadius: 0.08, fill: { color: fill },
      line: { color: isOcr ? K.amber : fill, width: isOcr ? 1.5 : 0.5 } });
    num(s, 0.72, y + 0.08, String(i + 1), isOcr ? K.amber : isProbe ? K.blue : K.teal, 0.44);
    s.addText([{ text: h + "   ", options: { bold: true, color: K.ink } }, { text: t, options: { color: K.muted } }],
      { x: 1.35, y, w: 6.35, h: 0.6, fontFace: FONT, fontSize: 14, valign: "middle", margin: 0, isTextBox: true });
  });
  s.addText("tried in order ↓", { x: 0.6, y: 6.35, w: 3, h: 0.3, fontFace: FONT, fontSize: 11, italic: true, color: K.muted, margin: 0, isTextBox: true });
  card(s, 8.35, 2.0, 4.4, 2.35, K.amberBg);
  s.addText("OCR model", { x: 8.6, y: 2.15, w: 4, h: 0.35, fontFace: FONT, fontSize: 13, bold: true, color: K.amber, margin: 0, isTextBox: true });
  s.addText("RapidOCR · PP-OCRv5 English\nONNX Runtime, CPU only", { x: 8.6, y: 2.5, w: 4, h: 0.7, fontFace: FONT, fontSize: 14, color: K.ink, margin: 0, valign: "top", isTextBox: true });
  s.addText([{ text: "~4 s", options: { fontSize: 30, bold: true, color: K.ink } }, { text: "  to load, once", options: { fontSize: 12, color: K.muted } }],
    { x: 8.6, y: 3.25, w: 2.2, h: 0.9, margin: 0, fontFace: FONT, valign: "middle", isTextBox: true });
  s.addText([{ text: "<1 s", options: { fontSize: 30, bold: true, color: K.ink } }, { text: "  per crop", options: { fontSize: 12, color: K.muted } }],
    { x: 10.75, y: 3.25, w: 1.95, h: 0.9, margin: 0, fontFace: FONT, valign: "middle", isTextBox: true });
  card(s, 8.35, 4.6, 4.4, 1.55, K.light);
  s.addText([{ text: "Status  ", options: { bold: true, color: K.ink } },
    { text: "On in the Page Scout today. Wiring it into the live tools is next on the roadmap.", options: { color: K.muted } }],
    { x: 8.6, y: 4.7, w: 4.0, h: 1.35, fontFace: FONT, fontSize: 13, margin: 0, valign: "middle", isTextBox: true });
  s.addNotes("Scout always tries the page's own text first, because it's exact. Only when the page gives nothing usable - icon-only buttons, image links, unlabelled fields - does it read the screenshot with OCR. If it still can't tell what an element does, probing hovers and clicks it to find out. Honest status: OCR is on in the stand-alone Page Scout; wiring it into the live tools is the next roadmap item.");
}

// ---------------------------------------------------------------- 7 Acting like a person
{
  const s = base();
  title(s, "a:fill", "It fills fields the way a careful person does, then checks");
  const steps = ["Type the search text", "Wait for suggestions (look again if slow)", "Rank them against the value and context", "Click the best one", "Didn't take? Keyboard, or open the full list", "Read the value back and report"];
  const bw = 1.82, gap = 0.25;
  steps.forEach((t, i) => {
    const x = 0.6 + i * (bw + gap), y = 2.2;
    card(s, x, y, bw, 1.75, i === 4 ? K.amberBg : i === 5 ? K.tealBg : K.light);
    num(s, x + 0.15, y + 0.15, String(i + 1), i === 4 ? K.amber : K.teal, 0.42);
    s.addText(t, { x: x + 0.15, y: y + 0.65, w: bw - 0.3, h: 1.0, fontFace: FONT, fontSize: 13, bold: true, color: K.ink, margin: 0, valign: "top", isTextBox: true });
    if (i < steps.length - 1) s.addShape(pres.shapes.RIGHT_ARROW, { x: x + bw + 0.02, y: y + 0.75, w: 0.21, h: 0.25, fill: { color: K.muted }, line: { color: K.muted } });
  });
  s.addText("Filling a search-as-you-type dropdown", { x: 0.6, y: 4.05, w: 8, h: 0.35, fontFace: FONT, fontSize: 12, italic: true, color: K.muted, margin: 0, isTextBox: true });
  const big = [["70 → “51–75%”", "numbers match range options"], ["every value", "read back after answering"], ["new questions", "that appear are reported"]];
  big.forEach(([h, t], i) => {
    const x = 0.6 + i * 4.1;
    s.addText(h, { x, y: 4.75, w: 3.9, h: 0.75, fontFace: FONT, fontSize: 30, bold: true, color: K.teal, margin: 0, isTextBox: true });
    s.addText(t, { x, y: 5.5, w: 3.9, h: 0.4, fontFace: FONT, fontSize: 14, color: K.muted, margin: 0, isTextBox: true });
  });
  s.addNotes("Tricky controls are handled the way a person would: type, wait for suggestions, pick the one that fits the value and its context (for an address, the right city), fall back to the keyboard or to opening the list if a click doesn't register. Every answer is read back, and any questions the answer revealed are reported to the consumer.");
}

// ---------------------------------------------------------------- 8 Probe
{
  const s = base();
  title(s, "a:probe", "Probe mode learns each element's behaviour by trying it and undoing it");
  const iw = 5.2, ih = iw * 560 / 700;
  frame(s, "hover_menu.png", 0.6, 2.2, iw, ih);
  s.addText("Hover on “Car” reveals a 10-item menu; Scout records each item", { x: 0.6, y: 2.2 + ih + 0.1, w: iw, h: 0.35, fontFace: FONT, fontSize: 11, italic: true, color: K.muted, margin: 0, isTextBox: true });
  s.addText([{ text: "47", options: { fontSize: 54, bold: true, color: K.teal } }, { text: " of 99", options: { fontSize: 26, bold: true, color: K.ink } }],
    { x: 6.5, y: 2.1, w: 3.2, h: 1.0, fontFace: FONT, margin: 0, valign: "bottom", isTextBox: true });
  s.addText("controls appeared only after interacting (SmartChoice)", { x: 6.5, y: 3.15, w: 6.2, h: 0.4, fontFace: FONT, fontSize: 14, color: K.muted, margin: 0, isTextBox: true });
  s.addChart(pres.charts.BAR, [{ name: "Behaviours found", labels: ["navigates", "opens a list", "toggles state", "opens a new tab", "other (5 kinds)"], values: [7, 3, 3, 3, 5] }], {
    x: 6.4, y: 3.65, w: 6.35, h: 3.1, barDir: "bar", chartColors: [K.teal], showValue: true, dataLabelPosition: "outEnd",
    dataLabelColor: K.ink, dataLabelFontSize: 11, catAxisLabelColor: K.slate, catAxisLabelFontSize: 12, valAxisHidden: true,
    valGridLine: { style: "none" }, catGridLine: { style: "none" }, showLegend: false, showTitle: true, title: "Behaviours found on one page",
    titleFontSize: 13, titleColor: K.ink, catAxisOrientation: "maxMin", barGapWidthPct: 60,
  });
  s.addNotes("In probe mode Scout tries each element like a person - hover, click, type, choose - records what appeared or changed, then undoes it and checks the page (and, where it can see it, the server) is back to how it was. On SmartChoice, 47 of 99 controls only existed after interacting, and each element got a behaviour label.");
}

// ---------------------------------------------------------------- 9 Safety
{
  const s = base();
  title(s, "a:safety", "Safe by default on real websites");
  const cards = [
    ["Never clicks", "delete, pay, buy or logout"],
    ["Submit only if allowed", "final submit steps are held back by default"],
    ["Undoes what it probes", "and checks the server kept the original"],
    ["Secrets stay secret", "typed from a local file, never logged or shown"],
  ];
  cards.forEach(([h, t], i) => {
    const x = 0.6 + (i % 2) * 3.95, y = 2.05 + Math.floor(i / 2) * 2.1;
    card(s, x, y, 3.7, 1.85);
    s.addShape(pres.shapes.OVAL, { x: x + 0.25, y: y + 0.3, w: 0.5, h: 0.5, fill: { color: K.red }, line: { color: K.red } });
    s.addText("✓", { x: x + 0.25, y: y + 0.3, w: 0.5, h: 0.5, fontFace: FONT, fontSize: 18, bold: true, color: K.white, align: "center", valign: "middle", margin: 0, isTextBox: true });
    s.addText(h, { x: x + 0.95, y: y + 0.28, w: 2.6, h: 0.55, fontFace: FONT, fontSize: 16, bold: true, color: K.ink, margin: 0, valign: "middle", isTextBox: true });
    s.addText(t, { x: x + 0.95, y: y + 0.85, w: 2.6, h: 0.85, fontFace: FONT, fontSize: 13, color: K.muted, margin: 0, valign: "top", isTextBox: true });
  });
  s.addText("Skipped automatically", { x: 8.75, y: 2.05, w: 4, h: 0.4, fontFace: FONT, fontSize: 16, bold: true, color: K.ink, margin: 0, isTextBox: true });
  const skips = ["disabled controls", "file uploads", "mailto / tel links", "downloads", "destructive words", "your deny list", "clear-field buttons", "form submit buttons"];
  skips.forEach((t, i) => {
    const y = 2.6 + i * 0.48;
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: 8.75, y, w: 3.4, h: 0.38, rectRadius: 0.08, fill: { color: K.white }, line: { color: K.red, width: 1 } });
    s.addText(t, { x: 8.75, y, w: 3.4, h: 0.38, fontFace: FONT, fontSize: 12, color: K.red, bold: true, align: "center", valign: "middle", margin: 0, isTextBox: true });
  });
  s.addNotes("Scout is built to be run against real sites. It won't press anything destructive, final submit steps only run when explicitly allowed, probing undoes itself and verifies, and credentials are typed from a local file without ever appearing in logs, results or videos.");
}

// ---------------------------------------------------------------- 10 Proof
{
  const s = base();
  title(s, "a:proof", "An AI agent used only Scout's tools to reach a real quote");
  const iw = 7.1, ih = iw * 154 / 735;
  frame(s, "quote_card.png", 0.6, 2.1, iw, ih);
  s.addText("Pathpoint demo: the quote reached by an AI agent calling observe / fill / click", { x: 0.6, y: 2.1 + ih + 0.12, w: iw, h: 0.35, fontFace: FONT, fontSize: 11, italic: true, color: K.muted, margin: 0, isTextBox: true });
  card(s, 0.6, 4.4, 7.1, 1.35, K.light);
  s.addText([{ text: "Case study, not the product.  ", options: { bold: true, color: K.ink } },
    { text: "The answers came from the agent (or a script). Scout supplied the understanding and the hands.", options: { color: K.muted } }],
    { x: 0.85, y: 4.5, w: 6.6, h: 1.15, fontFace: FONT, fontSize: 14, valign: "middle", margin: 0, isTextBox: true });
  const stats = [["$11,333.26", "real quote from a multi-page application"], ["same result", "from a plain script using the same tools"], ["6 pages", "live portal completed to its final review page"], ["4 websites", "used so far"]];
  stats.forEach(([h, t], i) => {
    const y = 2.0 + i * 1.12;
    s.addText(h, { x: 8.2, y, w: 4.5, h: 0.6, fontFace: FONT, fontSize: 28, bold: true, color: i === 0 ? K.teal : K.ink, margin: 0, isTextBox: true });
    s.addText(t, { x: 8.2, y: y + 0.58, w: 4.5, h: 0.4, fontFace: FONT, fontSize: 13, color: K.muted, margin: 0, isTextBox: true });
  });
  s.addNotes("The proof: an AI agent (Claude) completed a full insurance application on the Pathpoint demo site using only these tools, and got a real quote of $11,333.26 - the same result a plain script got through the same tools. It also completed a six-page live portal (Pie) up to its final review page, which we deliberately don't submit. Four websites so far.");
}

// ---------------------------------------------------------------- 11 Speed
{
  const s = base();
  title(s, "a:speed", "Fast enough for real work");
  const stats = [["0.2–0.4", "min", "map a page", "scout-only"], ["seconds", "", "read a page", "observe()"], ["3–7", "min", "complete a multi-page application", "tools driven end to end"], ["1–9", "min", "probe every element's behaviour", "full probe"]];
  const cw = 2.85;
  stats.forEach(([v, u, t, sub], i) => {
    const x = 0.6 + i * (cw + 0.23);
    card(s, x, 2.2, cw, 3.4, i === 2 ? K.tealBg : K.light);
    s.addText([{ text: v, options: { fontSize: 40, bold: true, color: K.ink } }, { text: u ? " " + u : "", options: { fontSize: 18, bold: true, color: K.muted } }],
      { x: x + 0.25, y: 2.5, w: cw - 0.4, h: 1.1, fontFace: FONT, margin: 0, valign: "bottom", isTextBox: true });
    s.addText(t, { x: x + 0.25, y: 3.8, w: cw - 0.45, h: 0.9, fontFace: FONT, fontSize: 16, bold: true, color: K.teal, margin: 0, valign: "top", isTextBox: true });
    s.addText(sub, { x: x + 0.25, y: 4.85, w: cw - 0.45, h: 0.4, fontFace: MONO, fontSize: 12, color: K.muted, margin: 0, isTextBox: true });
  });
  s.addText("Measured on a laptop (WSL2, 16 threads). A 6-page live portal took ~3.4 min; a 7-page demo application ~6.5 min.", { x: 0.6, y: 5.95, w: 12, h: 0.4, fontFace: FONT, fontSize: 12, color: K.muted, margin: 0, isTextBox: true });
  s.addNotes("Timings from our run logs. Mapping a page takes seconds to half a minute. Each observe takes a few seconds (up to ~20 s on a very long scrolling page). Completing a whole multi-page application takes 3 to 7 minutes, and a full behaviour probe of a busy page 1 to 9 minutes.");
}

// ---------------------------------------------------------------- 12 Roadmap (dark close)
{
  const s = base({ dark: true });
  title(s, "a:roadmap", "Next: OCR in the live tools, an open interface, broader coverage", { dark: true, fill: K.amber2, color: K.ink });
  const cols = [
    ["Next", ["OCR fallback in observe", "inspect: “what does this do?”", "read-back fixes"]],
    ["Then", ["HTTP / MCP interface", "several sessions at once", "screenshots for vision models"]],
    ["Later", ["canvas & PDF forms (OCR-first)", "CAPTCHA & 2FA handed to a person", "other languages", "benchmark across site types"]],
  ];
  s.addShape(pres.shapes.LINE, { x: 0.85, y: 2.45, w: 11.6, h: 0, line: { color: "475569", width: 2 } });
  cols.forEach(([h, items], i) => {
    const x = 0.6 + i * 4.1;
    s.addShape(pres.shapes.OVAL, { x: x + 0.1, y: 2.3, w: 0.3, h: 0.3, fill: { color: i === 0 ? K.amber2 : K.teal2 }, line: { color: K.ink, width: 2 } });
    s.addText(h, { x, y: 2.75, w: 3.8, h: 0.5, fontFace: FONT, fontSize: 22, bold: true, color: i === 0 ? K.amber2 : K.teal2, margin: 0, isTextBox: true });
    s.addText(items.map((t, j) => ({ text: t, options: { bullet: true, breakLine: j < items.length - 1 } })),
      { x, y: 3.35, w: 3.8, h: 2.4, fontFace: FONT, fontSize: 15, color: "E2E8F0", margin: 0, valign: "top", paraSpaceAfter: 8, isTextBox: true });
  });
  s.addText("Any agent, any page: understood, operated, verified.", { x: 0.6, y: 6.1, w: 12, h: 0.6, fontFace: FONT, fontSize: 24, bold: true, italic: true, color: K.white, margin: 0, isTextBox: true });
  s.addNotes("First, wire the existing OCR into observe and add an inspect tool, so the live tools match the design: page text first, OCR and probing as fallbacks. Then a standard interface - HTTP or MCP - so any agent can connect, with several sessions and screenshots for vision-capable models. Later, canvas and PDF forms, a human hand-off for CAPTCHA and two-factor login, other languages, and a benchmark across different kinds of sites.");
}

// ---------------------------------------------------------------- Appendix tables
function tableSlide(kicker, ttl, header, rows, colW, notes) {
  const s = base();
  title(s, kicker, ttl);
  const hdr = header.map((t) => ({ text: t, options: { bold: true, color: K.white, fill: { color: K.ink } } }));
  const body = rows.map((r, i) => r.map((t, j) => ({ text: t, options: { color: j === 0 ? K.ink : K.slate, bold: j === 0,
    fill: { color: i % 2 ? K.white : K.light }, fontFace: j === 0 && kicker === "appendix:a2" ? MONO : FONT } })));
  s.addTable([hdr, ...body], { x: 0.6, y: 1.95, w: 12.1, colW, fontFace: FONT, fontSize: 12, border: { type: "solid", pt: 0.5, color: K.line },
    valign: "middle", rowH: 0.42, margin: [3, 8, 3, 8] });
  s.addNotes(notes);
}
tableSlide("appendix:a1", "Appendix A1: Technology", ["Component", "Technology", "Role"], [
  ["Browser control", "Playwright for Python 1.63", "pages, in-page scripts, mouse & keyboard, screenshots, network, video"],
  ["Browser", "Chromium build 1243", "headless for runs; visible for demos and recordings"],
  ["In-page analysis", "JavaScript run inside the page", "discovery, labels, questions, grids, page fingerprints"],
  ["OCR", "RapidOCR 3.9.2, PP-OCRv5 English (mobile), ONNX Runtime 1.30, CPU", "fallback labels and questions"],
  ["Images", "Pillow 12.3, NumPy 2.5, OpenCV 5.0", "crops, pixel diffs, stitching, annotation"],
  ["Language", "Python 3.12", "everything else"],
  ["AI", "none inside the framework", "model-agnostic; tested with Claude as the agent"],
], [2.2, 4.6, 5.3], "The stack is deliberately small and runs on a laptop with no admin rights. There is no model inside the framework: any agent or script can drive it.");
tableSlide("appendix:a2", "Appendix A2: Tool API at a glance", ["Call", "Arguments", "Returns / does"], [
  ["goto(url)", "URL", "{ok, url, title}"],
  ["observe()", "none", "questions (id, text, kind, options, value, required, message) + actions + screenshot"],
  ["fill(qid, value)", "question id, value; optional context, search", "ok, now, chose, suggestions, message, new questions"],
  ["click(target)", "action id, question id or label", "navigated, url, new tabs, downloads, dialogs, messages"],
  ["errors() / text()", "none", "validation messages / visible page text"],
  ["fill_secret(qid, file, key)", "question id, credentials file, key", "types a secret without logging it"],
  ["is_selected(target)", "action or question id", "whether a card or option is chosen"],
  ["screenshot(name) / close()", "name / none", "saves an image / closes the browser, returns the video"],
], [3.0, 3.6, 5.5], "Over the local server each call is one JSON line in, one JSON line out, so any language can use it. From Python, BrowserSession exposes the same calls directly.");
tableSlide("appendix:a3", "Appendix A3: Limitations and planned fixes", ["Limitation", "Planned fix"], [
  ["OCR fallback not yet in the live tools", "run OCR in observe for weak labels and fields with no question"],
  ["Unclear elements aren't probed in live mode", "an inspect(target) tool reusing the probe"],
  ["Local-only interface, one session", "HTTP / MCP server, documented schema, several sessions"],
  ["No screenshots returned to vision models", "return the annotated screenshot (or crops) with observe"],
  ["Some dropdown values can't be read back", "read the chosen chip or hidden input; confirm with OCR"],
  ["observe can take ~20 s on very long pages", "re-read only what changed after an action"],
], [5.6, 6.5], "These are the framework's known gaps, each with the fix we'd make. The first two bring the live tools fully in line with the original design.");

pres.writeFile({ fileName: OUT }).then((f) => console.log("wrote " + f));
