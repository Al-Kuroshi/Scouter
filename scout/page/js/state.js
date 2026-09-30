// Fingerprint of the current frame, used to detect what an interaction changed.
// hash: tag structure + visible text + form values of rendered nodes (FNV-1a).
// modals: visible dialogs plus large fixed overlays.
() => {
  let h = 2166136261 >>> 0;
  const add = (s) => {
    for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619) >>> 0; }
  };
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE']);
  const stack = [document.body || document.documentElement];
  let n = 0;
  while (stack.length && n < 60000) {
    const el = stack.pop();
    n++;
    if (SKIP.has(el.tagName) || el.hasAttribute('data-scout-ignore')) continue;
    if (el.checkVisibility && !el.checkVisibility()) continue;
    add(el.tagName);
    if (el.checkVisibility) add(el.checkVisibility({ visibilityProperty: true, opacityProperty: true }) ? 'v' : 'h');
    for (const c of el.childNodes) {
      if (c.nodeType === 3) { const t = c.nodeValue.trim(); if (t) add(t.slice(0, 80)); }
    }
    if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT') {
      add(String(el.value ?? '') + (el.checked ? '1' : '0'));
    }
    if (el.tagName === 'DETAILS') add(el.open ? 'open' : 'closed');
    const kids = el.children;
    for (let i = kids.length - 1; i >= 0; i--) stack.push(kids[i]);
    if (el.shadowRoot) for (const k of el.shadowRoot.children) stack.push(k);
  }

  const vis = (d) => (d.checkVisibility ? d.checkVisibility({ visibilityProperty: true, opacityProperty: true }) : true);
  let modals = 0;
  document.querySelectorAll('[role=dialog],[role=alertdialog],[aria-modal=true],dialog[open]').forEach((d) => {
    const r = d.getBoundingClientRect();
    if (vis(d) && r.width > 10 && r.height > 10) modals++;
  });
  const vw = innerWidth, vh = innerHeight;
  if (document.body) {
    document.body.querySelectorAll(':scope > *, :scope > * > *').forEach((d) => {
      const cs = getComputedStyle(d);
      if (cs.position !== 'fixed') return;
      const r = d.getBoundingClientRect();
      if (vis(d) && r.width * r.height > 0.3 * vw * vh) modals++;
    });
  }
  return { url: location.href, title: document.title, hash: h.toString(16), modals, nodes: n };
}
