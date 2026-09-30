// Finds a cookie/consent "accept" or "close" button using generic text only.
// Marks it with data-scout-dismiss so Python can click it with a real mouse event.
() => {
  const ACCEPT = /^(accept( all)?( cookies)?|allow( all)?( cookies)?|agree|i agree|i accept|agree and continue|accept and continue|got it|ok|okay|understood|continue)$/i;
  const CLOSE = /^(close|dismiss|no thanks|reject all|×|✕|✖|x)$/i;
  const CONTEXT = /(cookie|consent|gdpr|privacy|cmp|onetrust|didomi|truste|banner|notice|popup|modal)/i;
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const vis = (e) => (e.checkVisibility ? e.checkVisibility({ visibilityProperty: true, opacityProperty: true }) : !!e.offsetParent);

  const inOverlay = (b) => {
    let e = b;
    for (let i = 0; e && i < 15; i++, e = e.parentElement) {
      const cs = getComputedStyle(e);
      const cls = typeof e.className === 'string' ? e.className : '';
      if (cs.position === 'fixed' || cs.position === 'sticky' ||
          CONTEXT.test((e.id || '') + ' ' + cls) ||
          e.getAttribute('role') === 'dialog' || e.getAttribute('aria-modal') === 'true') return true;
    }
    return false;
  };

  const buttons = [...document.querySelectorAll('button, a, [role=button], input[type=button], input[type=submit]')];
  for (const rx of [ACCEPT, CLOSE]) {
    for (const b of buttons) {
      const text = norm(b.innerText || b.value || b.getAttribute('aria-label'));
      if (!text || text.length > 40 || !rx.test(text)) continue;
      if (!vis(b) || !inOverlay(b)) continue;
      b.setAttribute('data-scout-dismiss', '1');
      return text;
    }
  }
  return null;
}
