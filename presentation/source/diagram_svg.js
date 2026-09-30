// Writes the architecture diagram as a standalone SVG (and an HTML wrapper for PNG rendering).
const fs = require("fs");
const { C, bands, boxes, arrows, badges, legend } = require("./diagram_spec");

const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const F = "Arial, 'Liberation Sans', Helvetica, sans-serif";
const M = "'Courier New', 'Liberation Mono', monospace";
let s = [];
s.push(`<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">`);
s.push(`<defs>
  <marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="4.5" markerHeight="4.5" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#${C.ink}"/></marker>
  <marker id="aha" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="4.5" markerHeight="4.5" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#${C.amber}"/></marker>
</defs>`);
s.push(`<rect width="1920" height="1080" fill="#FFFFFF"/>`);
s.push(`<text x="70" y="62" font-family="${F}" font-size="46" font-weight="700" fill="#${C.ink}">Scout — web page understanding framework</text>`);
s.push(`<text x="70" y="98" font-family="${F}" font-size="22" fill="#${C.muted}">Any consumer → one interface → page understood (page text first, OCR as fallback) → operated like a person → verified results</text>`);
for (const b of bands) {
  s.push(`<rect x="60" y="${b.y}" width="1810" height="${b.h}" rx="10" fill="#${b.fill}" stroke="none"/>`);
  const n = b.label.length + (b.badge ? 1.3 : 0);
  let y = b.y + b.h / 2 - (n * 24) / 2 + 20;
  for (const l of b.label) { s.push(`<text x="78" y="${y}" font-family="${F}" font-size="20" font-weight="700" fill="#${b.stroke}">${esc(l)}</text>`); y += 24; }
  if (b.badge) {
    s.push(`<rect x="74" y="${y - 12}" width="164" height="26" rx="13" fill="#FFFFFF" stroke="#${C.red}" stroke-width="2"/>`);
    s.push(`<text x="156" y="${y + 6}" text-anchor="middle" font-family="${F}" font-size="13" font-weight="700" fill="#${C.red}">${esc(b.badge)}</text>`);
  }
}
for (const x of boxes) {
  s.push(`<rect x="${x.x}" y="${x.y}" width="${x.w}" height="${x.h}" rx="${x.panel ? 10 : 8}" fill="#${x.accent ? C.amberBg : x.fill}" stroke="#${x.accent ? C.amber : x.stroke}" stroke-width="${x.accent ? 3 : 1.5}" ${x.accent ? 'stroke-dasharray="10 6"' : ""}/>`);
  if (x.panel) {
    s.push(`<text x="${x.x + 20}" y="${x.y + 34}" font-family="${F}" font-size="21" font-weight="700" fill="#${C.blue}" letter-spacing="1">${esc(x.title)}</text>`);
    continue;
  }
  const cx = x.x + x.w / 2;
  const lines = (x.cap || []).concat(x.note ? [x.note] : []);
  const top = x.y + x.h / 2 - (lines.length * 22) / 2 - 2;
  s.push(`<text x="${cx}" y="${top}" text-anchor="middle" font-family="${x.monoTitle ? M : F}" font-size="${x.monoTitle ? 23 : 24}" font-weight="700" fill="#${C.ink}">${esc(x.title)}</text>`);
  lines.forEach((l, i) => {
    const isNote = x.note && i === lines.length - 1;
    s.push(`<text x="${cx}" y="${top + 28 + i * 23}" text-anchor="middle" font-family="${x.mono ? M : F}" font-size="${x.small || isNote ? 16 : 18}" ${isNote ? 'font-weight="700"' : ""} fill="#${isNote ? C.amber : C.muted}">${esc(l)}</text>`);
  });
}
for (const a of arrows) {
  const col = a.color || C.ink;
  s.push(`<line x1="${a.x1}" y1="${a.y1}" x2="${a.x2}" y2="${a.y2}" stroke="#${col}" stroke-width="3" ${a.dashed ? 'stroke-dasharray="7 5"' : ""} marker-end="url(#${a.color ? "aha" : "ah"})" ${a.two ? `marker-start="url(#${a.color ? "aha" : "ah"})"` : ""}/>`);
}
for (const g of badges) {
  s.push(`<rect x="${g.x}" y="${g.y}" width="${g.w}" height="30" rx="15" fill="${g.tag ? "#" + C.amber : "#FFFFFF"}" stroke="#${g.color}" stroke-width="2"/>`);
  s.push(`<text x="${g.x + g.w / 2}" y="${g.y + 21}" text-anchor="middle" font-family="${F}" font-size="16" font-weight="700" fill="${g.tag ? "#FFFFFF" : "#" + g.color}">${esc(g.text)}</text>`);
}
// legend
let lx = 70; const ly = 950;
s.push(`<text x="${lx}" y="${ly + 6}" font-family="${F}" font-size="18" font-weight="700" fill="#${C.ink}">Legend</text>`);
lx += 100;
for (const it of legend) {
  if (it.kind === "line") s.push(`<line x1="${lx}" y1="${ly}" x2="${lx + 60}" y2="${ly}" stroke="#${C.ink}" stroke-width="3" marker-end="url(#ah)"/>`);
  if (it.kind === "dash") s.push(`<line x1="${lx}" y1="${ly}" x2="${lx + 60}" y2="${ly}" stroke="#${C.amber}" stroke-width="3" stroke-dasharray="7 5" marker-end="url(#aha)"/>`);
  if (it.kind === "badge") s.push(`<rect x="${lx}" y="${ly - 13}" width="60" height="26" rx="13" fill="#FFFFFF" stroke="#${C.red}" stroke-width="2"/>`);
  if (it.kind === "tag") s.push(`<rect x="${lx}" y="${ly - 13}" width="60" height="26" rx="8" fill="#${C.amberBg}" stroke="#${C.amber}" stroke-width="2.5" stroke-dasharray="7 4"/>`);
  s.push(`<text x="${lx + 72}" y="${ly + 6}" font-family="${F}" font-size="18" fill="#${C.muted}">${esc(it.text)}</text>`);
  lx += 72 + it.text.length * 9.5 + 50;
}
s.push(`<text x="1850" y="1040" text-anchor="end" font-family="${F}" font-size="16" fill="#94A3B8">Scout framework · September 2026</text>`);
s.push(`</svg>`);
const svg = s.join("\n");
fs.writeFileSync(process.argv[2] || "scout_architecture.svg", svg);
const fontDir = process.env.FONT_DIR || "";
const face = (fam, file, w) => `@font-face{font-family:${fam};font-weight:${w};src:url(file://${fontDir}/${file})}`;
const faces = fontDir ? [face("Arial", "LiberationSans-Regular.ttf", 400), face("Arial", "LiberationSans-Bold.ttf", 700),
  face("'Courier New'", "LiberationMono-Regular.ttf", 400), face("'Courier New'", "LiberationMono-Bold.ttf", 700)].join("\n") : "";
fs.writeFileSync((process.argv[2] || "scout_architecture.svg").replace(/\.svg$/, ".html"),
  `<!doctype html><html><head><style>${faces}</style></head><body style="margin:0">${svg}</body></html>`);
console.log("svg written");
