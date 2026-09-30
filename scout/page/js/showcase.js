// Showcase overlay for recordings: a visible mouse cursor (Playwright videos have none) and a caption bar.
// Both carry data-scout-ignore so discovery, change detection and fingerprints skip them.
(() => {
  if (window.top !== window || window.__scoutShowcase) return;
  window.__scoutShowcase = true;
  const setup = () => {
    if (!document.body || document.getElementById('__scout_cursor')) return;
    const c = document.createElement('div');
    c.id = '__scout_cursor';
    c.setAttribute('data-scout-ignore', '1');
    c.style.cssText = 'position:fixed;left:-50px;top:-50px;width:18px;height:18px;margin:-9px 0 0 -9px;border-radius:50%;' +
      'background:rgba(255,40,90,.6);border:2px solid #fff;box-shadow:0 0 8px rgba(0,0,0,.55);z-index:2147483647;' +
      'pointer-events:none;transition:transform .1s ease-out';
    const hud = document.createElement('div');
    hud.id = '__scout_hud';
    hud.setAttribute('data-scout-ignore', '1');
    hud.style.cssText = 'position:fixed;left:14px;bottom:14px;max-width:72%;padding:9px 14px;border-radius:9px;' +
      'background:rgba(15,23,42,.9);color:#fff;font:600 15px/1.35 system-ui,sans-serif;z-index:2147483647;' +
      'pointer-events:none;box-shadow:0 3px 14px rgba(0,0,0,.35);white-space:pre-wrap';
    let saved = '';
    try { saved = sessionStorage.getItem('__scout_hud') || ''; } catch (e) {}
    hud.textContent = saved;
    hud.style.display = saved ? 'block' : 'none';
    document.body.append(c, hud);
  };
  window.__scoutHud = (text) => {
    try { sessionStorage.setItem('__scout_hud', text); } catch (e) {}
    setup();
    const h = document.getElementById('__scout_hud');
    if (h) { h.textContent = text; h.style.display = text ? 'block' : 'none'; }
  };
  const cursor = () => document.getElementById('__scout_cursor');
  document.addEventListener('mousemove', (e) => {
    setup();
    const c = cursor();
    if (c) { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; }
  }, true);
  document.addEventListener('mousedown', () => { const c = cursor(); if (c) c.style.transform = 'scale(1.8)'; }, true);
  document.addEventListener('mouseup', () => { const c = cursor(); if (c) c.style.transform = 'scale(1)'; }, true);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', setup);
  else setup();
})();
