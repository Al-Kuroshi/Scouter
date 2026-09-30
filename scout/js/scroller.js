// Many single-page apps keep the window fixed and scroll an inner panel instead.
// If the window itself can't scroll, find the largest visible scrollable element,
// tag it data-scout-scroller, and return its geometry. Returns null otherwise.
() => {
  document.querySelectorAll('[data-scout-scroller]').forEach((e) => e.removeAttribute('data-scout-scroller'));
  const vw = innerWidth, vh = innerHeight;
  if (document.documentElement.scrollHeight > vh + 50) return null;   // the window scrolls: nothing to do
  let best = null, bestArea = 0;
  for (const el of document.body ? document.body.querySelectorAll('*') : []) {
    if (el.clientHeight < 100 || el.scrollHeight <= el.clientHeight + 50) continue;
    if (!/(auto|scroll|overlay)/.test(getComputedStyle(el).overflowY)) continue;
    const r = el.getBoundingClientRect();
    const w = Math.max(0, Math.min(r.right, vw) - Math.max(r.left, 0));
    const h = Math.max(0, Math.min(r.bottom, vh) - Math.max(r.top, 0));
    if (w * h < 0.3 * vw * vh || w * h <= bestArea) continue;
    best = el;
    bestArea = w * h;
  }
  if (!best) return null;
  best.setAttribute('data-scout-scroller', '1');
  const r = best.getBoundingClientRect();
  return {
    tag: best.tagName.toLowerCase(), id: best.id || null,
    top: Math.max(0, Math.round(r.top)), bottom: Math.min(vh, Math.round(r.bottom)),
    left: Math.max(0, Math.round(r.left)), right: Math.min(vw, Math.round(r.right)),
    clientHeight: best.clientHeight, scrollHeight: best.scrollHeight, scrollTop: best.scrollTop,
  };
}
