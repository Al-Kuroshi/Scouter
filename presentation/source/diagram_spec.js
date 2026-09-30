// One layout for the Scout architecture diagram, drawn two ways: native PowerPoint shapes and SVG.
// Canvas 1920 x 1080 px = 13.333 x 7.5 in (144 px per inch); 1 pt = 2 px.
const C = {
  ink: "0F172A", slate: "334155", slateBg: "F1F5F9",
  indigo: "4F46E5", indigoBg: "E0E7FF",
  teal: "0F766E", tealBg: "CCFBF1",
  blue: "2563EB", blueBg: "DBEAFE",
  amber: "B45309", amberBg: "FEF3C7",
  grey: "64748B", greyBg: "F8FAFC",
  red: "DC2626", white: "FFFFFF", muted: "475569",
};

const X0 = 250, XW = 1610;                        // content column
const bands = [
  { key: "consumers", label: ["CONSUMERS"], y: 118, h: 96, stroke: C.slate, fill: C.slateBg },
  { key: "interface", label: ["INTERFACE"], y: 230, h: 96, stroke: C.indigo, fill: C.indigoBg, badge: "secrets never logged" },
  { key: "tools", label: ["LIVE TOOLS"], y: 342, h: 96, stroke: C.teal, fill: C.tealBg, badge: "submit only if allowed" },
  { key: "engine", label: ["ENGINE"], y: 454, h: 212, stroke: C.blue, fill: C.blueBg, badge: "no delete · pay · logout" },
  { key: "visual", label: ["VISUAL", "LAYER"], y: 682, h: 110, stroke: C.amber, fill: C.amberBg },
  { key: "browser", label: ["BROWSER", "& WEB"], y: 808, h: 96, stroke: C.grey, fill: C.greyBg },
];
const B = Object.fromEntries(bands.map((b) => [b.key, b]));

function row(band, items, gap = 30) {
  const w = (XW - gap * (items.length - 1)) / items.length;
  return items.map((it, i) => ({ x: X0 + i * (w + gap), y: band.y + 10, w, h: band.h - 20,
    stroke: band.stroke, fill: C.white, ...it }));
}

const boxes = [
  ...row(B.consumers, [
    { title: "AI agent", cap: ["any model: Claude, others"] },
    { title: "Script / automation", cap: ["e.g. a form-filling recipe"] },
    { title: "Other software", cap: ["via JSON calls"] },
    { title: "Person", cap: ["reads the page report"] },
  ]),
  ...row(B.interface, [
    { title: "Python API", cap: ["BrowserSession"], mono: true },
    { title: "Local server + CLI", cap: ["one JSON line per call"] },
    { title: "Page Scout", cap: ["scout.py <url>  →  full page map"] },
  ]),
  ...row(B.tools, [
    { title: "observe", cap: ["questions · actions · screenshot"], monoTitle: true },
    { title: "fill", cap: ["answer like a person, verify"], monoTitle: true },
    { title: "click", cap: ["safe click, report changes"], monoTitle: true },
    { title: "errors · text", cap: ["check what the page says"], monoTitle: true },
    { title: "More tools", cap: ["fill_secret · is_selected"] },
  ], 24),
  // engine: two panels, three boxes each
  { x: X0, y: B.engine.y + 10, w: 790, h: B.engine.h - 20, stroke: C.blue, fill: "EFF6FF", panel: true, title: "UNDERSTAND" },
  { x: X0 + 820, y: B.engine.y + 10, w: 790, h: B.engine.h - 20, stroke: C.blue, fill: "EFF6FF", panel: true, title: "INTERACT" },
  ...[["Discover", ["DOM · shadow DOM", "frames · event listeners"]],
      ["Label & question", ["labels · nearby text", "table column headers"]],
      ["Classify", ["18 element types", "guardrail skip rules"]]].map(([t, cap], i) => (
    { x: X0 + 20 + i * 256, y: B.engine.y + 62, w: 238, h: 128, stroke: C.blue, fill: C.white, title: t, cap, small: true })),
  ...[["Fill", ["typing · dropdown search", "ranges · keyboard fallback"]],
      ["Verify", ["read value back", "messages · new questions"]],
      ["Probe", ["hover · click · undo", "→ learned behaviour"]]].map(([t, cap], i) => (
    { x: X0 + 840 + i * 256, y: B.engine.y + 62, w: 238, h: 128, stroke: C.blue, fill: C.white, title: t, cap, small: true })),
  ...row(B.visual, [
    { title: "Screenshots", cap: ["full page, stitched, id-annotated"] },
    { title: "OCR fallback", cap: ["RapidOCR PP-OCRv5 (CPU)"], note: "live tools: next (roadmap)", accent: true },
    { title: "Pixel diffs", cap: ["did anything change?"] },
    { title: "page.md", cap: ["compact text view for AI"], monoTitle: true },
  ]),
  { x: X0, y: B.browser.y + 10, w: 380, h: B.browser.h - 20, stroke: C.grey, fill: C.white,
    title: "Headless or visible", cap: ["video recording for demos"] },
  { x: X0 + 410, y: B.browser.y + 10, w: 790, h: B.browser.h - 20, stroke: C.grey, fill: C.white,
    title: "Chromium via Playwright", cap: ["scripts in page · mouse · keyboard · network events"] },
  { x: X0 + 1300, y: B.browser.y + 10, w: 310, h: B.browser.h - 20, stroke: C.grey, fill: C.white,
    title: "Any website", cap: ["sites · web apps · portals"] },
];

// arrows: [x1, y1, x2, y2, {two, dashed, label, labelX, labelY}]
const mid = 1055;
const arrows = [
  { x1: mid, y1: 204, x2: mid, y2: 240, two: true },
  { x1: mid, y1: 316, x2: mid, y2: 352, two: true },
  { x1: 444, y1: 428, x2: 444, y2: 464, two: true },
  { x1: 1265, y1: 428, x2: 1265, y2: 464, two: true },
  { x1: 444, y1: 656, x2: 444, y2: 692 },                               // understand -> screenshots
  { x1: 848, y1: 692, x2: 848, y2: 656, dashed: true, color: C.amber },   // OCR -> understand (fallback)
  { x1: 1265, y1: 656, x2: 1265, y2: 692 },                              // interact -> pixel diffs
  { x1: 1450, y1: 856, x2: 1550, y2: 856, two: true },                   // chromium <-> website
];

// guardrail badges and status tags
const badges = [];

const legend = [
  { kind: "line", text: "main path" },
  { kind: "dash", text: "fallback (OCR when the page gives no text)" },
  { kind: "badge", text: "guardrail" },
  { kind: "tag", text: "roadmap" },
];

module.exports = { C, bands, boxes, arrows, badges, legend, X0, XW };
