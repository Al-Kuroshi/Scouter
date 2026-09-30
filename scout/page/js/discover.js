// Finds every interactable element in the current frame, including open shadow roots.
// Each kept element is tagged with data-scout-tmp="t<n>" so Python can locate it.
// Returns plain data only; classification happens in Python.
(opts) => {
  opts = opts || {};
  const MAX_NODES = opts.maxNodes || 40000;
  const ATTR = 'data-scout-tmp';
  // Scroll-panel mode: the page scrolls an inner element (tagged by scroller.js), so discovery runs
  // once per scroll position. Each pass sees only what's on screen, keeps tags from earlier passes,
  // and reports positions in "unrolled" page coordinates (as if the panel were fully expanded).
  const keepTags = !!opts.keepTags;
  const prefix = opts.prefix || '';
  const scroller = opts.scroller ? document.querySelector('[data-scout-scroller]') : null;
  const scRect = scroller ? scroller.getBoundingClientRect() : null;
  const scTop = scroller ? scroller.scrollTop : 0;
  const extra = opts.extra || 0;
  const ROLES = new Set([
    'button', 'link', 'checkbox', 'radio', 'switch', 'tab', 'menuitem', 'menuitemcheckbox',
    'menuitemradio', 'option', 'combobox', 'listbox', 'slider', 'spinbutton', 'textbox',
    'searchbox', 'treeitem',
  ]);
  const REACT_HANDLERS = [
    'onClick', 'onDoubleClick', 'onMouseDown', 'onMouseUp', 'onPointerDown', 'onPointerUp',
    'onTouchStart', 'onKeyDown', 'onChange', 'onInput',
  ];
  const PROP_HANDLERS = ['onclick', 'onmousedown', 'onmouseup', 'onpointerdown', 'onkeydown', 'onchange', 'oninput'];
  const SKIP_TAGS = new Set(['HTML', 'HEAD', 'BODY', 'SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'META', 'LINK', 'OPTION']);
  const LANDMARK_TAGS = { NAV: 'nav', HEADER: 'header', MAIN: 'main', FOOTER: 'footer', ASIDE: 'aside', FORM: 'form', DIALOG: 'dialog' };
  const LANDMARK_ROLES = new Set(['navigation', 'banner', 'main', 'contentinfo', 'complementary', 'search', 'dialog', 'alertdialog', 'form', 'menu', 'menubar', 'tablist', 'toolbar']);

  const store = window.__scoutListeners;
  const vw = window.innerWidth, vh = window.innerHeight;
  const sx = window.scrollX, sy = window.scrollY;
  const docW = Math.max(document.documentElement.scrollWidth, vw);
  const docH = Math.max(document.documentElement.scrollHeight, vh);
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();

  const parentOf = (el) => el.parentElement || (el.parentNode instanceof ShadowRoot ? el.parentNode.host : null);

  const styleCache = new Map();
  const style = (el) => {
    let cs = styleCache.get(el);
    if (!cs) { cs = getComputedStyle(el); styleCache.set(el, cs); }
    return cs;
  };

  // True when el moves with the panel's scroll: inside it, and not pinned by position: fixed on the way up.
  const insideScroller = (el) => {
    if (!scroller) return false;
    for (let e = el; e; e = parentOf(e)) {
      if (e === scroller) return true;
      if (style(e).position === 'fixed') return false;
    }
    return false;
  };
  const intersects = (r, b) => r.right > b.left && r.left < b.right && r.bottom > b.top && r.top < b.bottom;

  const isVisible = (el, r) => {
    if (r.width < 2 || r.height < 2) return false;
    if (el.checkVisibility && !el.checkVisibility({ opacityProperty: true, visibilityProperty: true })) return false;
    const cs = style(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) === 0) return false;
    if (scroller) {
      // Only what is on screen in this pass; other passes cover the rest of the panel.
      if (!intersects(r, { left: 0, top: 0, right: vw, bottom: vh })) return false;
      if (insideScroller(el) && !intersects(r, scRect)) return false;
      return true;
    }
    if (r.right + sx <= 0 || r.bottom + sy <= 0 || r.left + sx >= docW || r.top + sy >= docH) return false;
    return true;
  };

  // Position in unrolled page coordinates.
  const pagePos = (el, r) => {
    if (!scroller) return { x: r.left + sx, y: r.top + sy };
    if (insideScroller(el)) return { x: r.left + sx, y: r.top + scTop + sy };
    if (r.top >= scRect.bottom - 1) return { x: r.left + sx, y: r.top + extra + sy };   // below the panel
    return { x: r.left + sx, y: r.top + sy };                                           // above / beside it
  };

  const listenerSignals = (el) => {
    const found = new Set();
    const set = store && store.get(el);
    if (set) set.forEach((t) => found.add('listener:' + t));
    for (const p of PROP_HANDLERS) {
      try { if (typeof el[p] === 'function') found.add('listener:' + p.slice(2)); } catch (_) {}
    }
    for (const k of Object.keys(el)) {
      if (k.startsWith('__reactProps$') || k.startsWith('__reactEventHandlers$')) {
        const props = el[k] || {};
        for (const h of REACT_HANDLERS) if (typeof props[h] === 'function') found.add('react:' + h);
      } else if (k === '_vei' && el._vei) {
        for (const h of Object.keys(el._vei)) found.add('vue:' + h);
      }
    }
    return [...found];
  };

  // Name of an icon inside a control with no text: svg data-testid/aria-label/class, or an icon font.
  const iconName = (el) => {
    const svg = el.tagName === 'svg' ? el : (el.querySelector && el.querySelector('svg'));
    const pretty = (n) => norm(n.replace(/(Icon|-icon|_icon|icon-|icon_)/gi, ' ').replace(/([a-z])([A-Z])/g, '$1 $2').replace(/[-_]/g, ' '));
    if (svg) {
      for (const a of ['data-testid', 'aria-label', 'data-icon', 'data-name']) {
        const v = svg.getAttribute(a);
        if (v && /[a-z]/i.test(v)) return pretty(v);
      }
      const cls = (svg.getAttribute('class') || '').split(/\s+/).find((c) => /icon/i.test(c) && !/^(icon|svg-icon|MuiSvgIcon-root)$/i.test(c));
      if (cls) return pretty(cls);
    }
    const i = el.querySelector && el.querySelector('i[class], span[class*=icon]');
    if (i) {
      const lig = norm(i.textContent);
      if (lig && /^[a-z_]+$/.test(lig)) return pretty(lig);          // material icon ligature
      const cls = [...i.classList].find((c) => /^(fa|bi|ti|ri|mdi|icon)-/.test(c) && !/^(fa|icon)-(solid|regular|light|lg|fw)$/.test(c));
      if (cls) return pretty(cls.replace(/^(fa|bi|ti|ri|mdi|icon)-/, ''));
    }
    return null;
  };

  // A dropdown drawn as a <div role="combobox"> (MUI Select and similar) shows the chosen option as its own text
  // and keeps the value in a hidden <input> beside it. That text is its value, not its label.
  const comboLike = (el) => !('value' in el) &&
    (el.getAttribute('role') === 'combobox' || el.getAttribute('aria-haspopup') === 'listbox');
  const comboValue = (el) => {
    const inp = el.parentElement && [...el.parentElement.children].find((c) => c.tagName === 'INPUT' && c !== el);
    return inp && norm(inp.value) ? norm(inp.value).slice(0, 200) : null;
  };
  const testMarker = (el) => {                    // "guided-basics-state" -> "guided basics state"
    let a = el;
    for (let d = 0; a && d < 3; a = a.parentElement, d++) {
      for (const attr of ['data-testid', 'data-test-id', 'data-test', 'data-test-marker', 'data-qa', 'data-cy']) {
        const v = a.getAttribute && a.getAttribute(attr);
        if (v && /[a-z]/i.test(v) && v.length <= 60) return norm(v.replace(/[-_.:]+/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2'));
      }
    }
    return '';
  };

  const labelOf = (el) => {
    const tag = el.tagName;
    const combo = comboLike(el) ? comboValue(el) : null;   // the chosen option: never the label
    const aria = norm(el.getAttribute('aria-label'));
    if (aria) return [aria, 'aria-label'];
    const lb = el.getAttribute('aria-labelledby');
    if (lb) {
      const root = el.getRootNode();
      const txt = norm(lb.split(/\s+/).filter((id) => id !== el.id).map((id) => {   // MUI points it at itself
        const n = root.getElementById ? root.getElementById(id) : document.getElementById(id);
        return n ? (n.innerText || n.textContent) : '';
      }).join(' '));
      if (txt && txt !== combo) return [txt, 'aria-labelledby'];
    }
    if (el.labels && el.labels.length) {
      const txt = norm([...el.labels].map((l) => l.innerText || l.textContent).join(' '));
      if (txt) return [txt, 'label'];
    }
    if (tag === 'INPUT' && ['button', 'submit', 'reset'].includes(el.type) && norm(el.value)) return [norm(el.value), 'value'];
    if ((tag === 'IMG' || (tag === 'INPUT' && el.type === 'image')) && norm(el.alt)) return [norm(el.alt), 'alt'];
    if (tag !== 'INPUT' && tag !== 'TEXTAREA' && tag !== 'SELECT') {
      const txt = norm(el.innerText || el.textContent);
      if (txt && !(combo && txt === combo)) return [txt.slice(0, 120), 'text'];
    }
    const img = el.querySelector && el.querySelector('img[alt]');
    if (img && norm(img.alt)) return [norm(img.alt), 'img-alt'];
    const svgTitle = el.querySelector && el.querySelector('svg title');
    if (svgTitle && norm(svgTitle.textContent)) return [norm(svgTitle.textContent), 'svg-title'];
    const icon = iconName(el);
    if (icon) return [icon, 'icon'];
    for (const [attr, src] of [['placeholder', 'placeholder'], ['title', 'title']]) {
      const v = norm(el.getAttribute(attr));
      if (v) return [v.slice(0, 120), src];
    }
    const marker = testMarker(el);                  // a developer's name for it beats a generated name/id
    if (marker) return [marker.slice(0, 120), 'test-id'];
    for (const [attr, src] of [['name', 'name'], ['id', 'id']]) {
      const v = norm(el.getAttribute(attr));
      if (v && !/^[:«]r[\w]*[:»]$/.test(v)) return [v.slice(0, 120), src];   // React useId (":rg:") means nothing
    }
    return ['', 'none'];
  };

  const segPath = (el) => {
    const parts = [];
    let e = el;
    while (e && e.nodeType === 1) {
      let s = e.tagName.toLowerCase();
      if (e.id && /^[A-Za-z][\w-]{0,40}$/.test(e.id) && !/\d{4,}/.test(e.id)) {
        try {
          if (e.getRootNode().querySelectorAll('#' + CSS.escape(e.id)).length === 1) {
            parts.unshift(s + '#' + e.id);
            break;
          }
        } catch (_) {}
      }
      const p = e.parentElement;
      const siblings = p ? p.children : (e.parentNode ? e.parentNode.children : null);
      if (siblings) {
        const same = [...siblings].filter((c) => c.tagName === e.tagName);
        if (same.length > 1) s += `:nth-of-type(${same.indexOf(e) + 1})`;
      }
      parts.unshift(s);
      e = p;
    }
    return parts.join(' > ');
  };
  const cssPath = (el) => {
    const segs = [];
    let e = el;
    while (e) {
      segs.unshift(segPath(e));
      const root = e.getRootNode();
      e = root instanceof ShadowRoot ? root.host : null;
    }
    return segs.join(' >>> ');
  };

  // The question a form control answers: the text-only siblings before it, found by walking up
  // until a level has some (a sibling that itself holds controls belongs to another field).
  const CONTROL_SEL = 'input,textarea,select,button,[role=combobox],[role=checkbox],[role=radio],[role=switch]';
  const isFieldLike = (el, tag, role) => ['INPUT', 'TEXTAREA', 'SELECT'].includes(tag) || el.hasAttribute('aria-pressed') ||
    ['combobox', 'checkbox', 'radio', 'switch', 'textbox', 'searchbox', 'slider', 'spinbutton', 'listbox'].includes(role);
  const textOnly = (n) => !(n.matches && n.matches(CONTROL_SEL)) && !(n.querySelector && n.querySelector(CONTROL_SEL));
  // Short text directly above a control in the same column (a grid's column header, or a stacked label).
  let textLeaves = null;
  const columnHeader = (el) => {
    if (!textLeaves) {
      textLeaves = [];
      const w = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
      for (let n = w.nextNode(); n && textLeaves.length < 5000; n = w.nextNode()) {
        const t = norm(n.nodeValue);
        const p = n.parentElement;
        if (!p || t.length > 60 || (t.match(/[A-Za-z]/g) || []).length < 3 || !textOnly(p)) continue;
        const r = p.getBoundingClientRect();
        if (r.width < 2 || r.height < 2) continue;
        if (p.checkVisibility && !p.checkVisibility({ visibilityProperty: true, opacityProperty: true })) continue;
        if (p.closest('legend')) continue;                  // outlined inputs' hidden notch label
        textLeaves.push({ t: norm(p.innerText) || t, r });
      }
    }
    // A column header shares its line with other headers (a header row); a lone heading above is not one.
    const hasRowMates = (c) => {
      if (c.mates === undefined) {
        c.mates = textLeaves.some((d) => d !== c && Math.abs(d.r.top - c.r.top) < 6 &&
          (d.r.left > c.r.right + 12 || d.r.right < c.r.left - 12));
      }
      return c.mates;
    };
    const r = el.getBoundingClientRect();
    let best = null;
    for (const c of textLeaves) {
      const tr = c.r;
      if (tr.bottom > r.top + 2 || r.top - tr.bottom > 400) continue;
      const ov = Math.min(tr.right, r.right) - Math.max(tr.left, r.left);
      if (ov < 0.5 * Math.min(tr.width, r.width) || Math.abs(tr.left - r.left) > Math.max(40, r.width * 0.5)) continue;
      if (!best || tr.bottom > best.r.bottom) best = c;
    }
    return best && hasRowMates(best) ? best.t : null;
  };
  // The field's own <label>: on the control, on the single control inside a wrapper, or label[for=id].
  const ownLabel = (el) => {
    const ctl = ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName) ? el
      : (el.querySelectorAll ? (() => { const c = el.querySelectorAll('input:not([type=hidden]),textarea,select'); return c.length === 1 ? c[0] : null; })() : null);
    if (!ctl) return null;
    const textOf = (l) => {                       // label text without help buttons / icons inside it
      const c = l.cloneNode(true);
      c.querySelectorAll('button,svg,[role=button],input,textarea,select').forEach((x) => x.remove());
      return norm(c.textContent);
    };
    let txt = ctl.labels && ctl.labels.length ? norm([...ctl.labels].map(textOf).join(' ')) : '';
    if (!txt && ctl.id) {
      try { const l = ctl.getRootNode().querySelector(`label[for="${CSS.escape(ctl.id)}"]`); if (l) txt = textOf(l); } catch (_) {}
    }
    if (!txt) { const l = ctl.closest && ctl.closest('label'); if (l) txt = textOf(l); }
    return txt && txt.length <= 200 ? txt.replace(/\s*\*\s*$/, '') : null;
  };
  const fieldContext = (el) => {
    const col = columnHeader(el);
    const own = ownLabel(el);
    let a = el;
    for (let depth = 0; a && depth < 7; depth++) {
      const before = [];
      for (let sib = a.previousElementSibling; sib; sib = sib.previousElementSibling) {
        if (!textOnly(sib)) break;
        const t = norm(sib.innerText);
        if (t) before.unshift(t);
        if (before.length >= 3) break;
      }
      if (before.length && (before[0].match(/[A-Za-z]/g) || []).length < 3) before.length = 0;   // "$", "×", icons
      if (before.length) {
        const after = [];
        for (let sib = a.nextElementSibling; sib && after.length < 2; sib = sib.nextElementSibling) {
          if (!textOnly(sib)) break;
          const t = norm(sib.innerText);
          if (t && t.length <= 120) after.push(t);
        }
        const q = before.length > 1 && col && before.includes(col) ? col : before[0];   // grid header row
        return {
          column_header: col,
          own_label: own,
          question: q.replace(/\s*\*\s*$/, '').slice(0, 200),
          required: /\*\s*$/.test(q) || !!el.required || el.getAttribute('aria-required') === 'true',
          help: before.slice(1).join(' ').slice(0, 300) || null,
          message: after.join(' ').slice(0, 200) || null,
          invalid: el.getAttribute('aria-invalid') === 'true',
        };
      }
      a = parentOf(a);
    }
    return own ? { question: own, own_label: own, column_header: null, required: !!el.required || el.getAttribute('aria-required') === 'true',
                   help: null, message: null, invalid: el.getAttribute('aria-invalid') === 'true' } : null;
  };

  const landmarkOf = (el) => {
    let e = parentOf(el);
    while (e) {
      const role = (e.getAttribute && e.getAttribute('role')) || '';
      if (LANDMARK_ROLES.has(role)) return role;
      if (LANDMARK_TAGS[e.tagName]) return LANDMARK_TAGS[e.tagName];
      e = parentOf(e);
    }
    return null;
  };

  // 1. Walk every element, light DOM and open shadow roots, clearing stale tags.
  const all = [];
  const stack = [document.documentElement];
  while (stack.length && all.length < MAX_NODES) {
    const el = stack.pop();
    if (el.hasAttribute('data-scout-ignore')) continue;      // showcase overlay (cursor, captions)
    all.push(el);
    if (!keepTags && el.hasAttribute(ATTR)) el.removeAttribute(ATTR);
    const kids = el.children;
    for (let i = kids.length - 1; i >= 0; i--) stack.push(kids[i]);
    if (el.shadowRoot) {
      const sk = el.shadowRoot.children;
      for (let i = sk.length - 1; i >= 0; i--) stack.push(sk[i]);
    }
  }

  // 2. Score each element by the signals it shows.
  const cands = new Map();
  for (const el of all) {
    const tag = el.tagName;
    if (SKIP_TAGS.has(tag)) continue;
    const type = (el.getAttribute('type') || '').toLowerCase();
    const role = (el.getAttribute('role') || '').toLowerCase().split(/\s+/)[0];
    const signals = [];

    let labelControl = null;
    if (tag === 'LABEL' && el.control) {
      const c = el.control;
      const cr = c.getBoundingClientRect();
      if (isVisible(c, cr)) continue;           // the visible control is found on its own
      labelControl = c;
      signals.push('label-for-hidden-control');
    }
    if ((tag === 'A' && el.hasAttribute('href')) || tag === 'BUTTON' || tag === 'SELECT' ||
        tag === 'TEXTAREA' || tag === 'SUMMARY' || (tag === 'INPUT' && type !== 'hidden')) signals.push('native');
    if (ROLES.has(role)) signals.push('aria:' + role);
    // change/input listeners only mean "interactive" on form controls; elsewhere they are delegation.
    const isFormControl = tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA' || el.isContentEditable;
    signals.push(...listenerSignals(el).filter((s) => isFormControl || !/:(change|input|onChange|onInput)$/.test(s)));
    if (el.isContentEditable && !(parentOf(el) && parentOf(el).isContentEditable)) signals.push('contenteditable');
    if (el.hasAttribute('tabindex') && el.tabIndex >= 0 && !signals.includes('native')) signals.push('tabindex');
    const cs = style(el);
    if (cs.cursor === 'pointer') {
      const p = parentOf(el);
      if (!p || style(p).cursor !== 'pointer') signals.push('cursor');
    }
    if (!signals.length) continue;

    const r = el.getBoundingClientRect();
    if (!isVisible(el, r)) continue;
    const strong = signals.some((s) => !(s === 'cursor' || s === 'tabindex'));
    cands.set(el, { el, r, signals, strong, labelControl, tag, type, role, descendants: 0, strongDesc: [] });
  }

  // 3. Link each candidate to its candidate ancestors.
  const ancestorsOf = new Map();
  for (const c of cands.values()) {
    const ancs = [];
    let e = parentOf(c.el);
    while (e) {
      const a = cands.get(e);
      if (a) {
        ancs.push(a);
        a.descendants++;
        if (c.strong) a.strongDesc.push(c);
      }
      e = parentOf(e);
    }
    ancestorsOf.set(c, ancs);
  }
  const area = (r) => r.width * r.height;
  const overlap = (a, b) => {
    const w = Math.min(a.right, b.right) - Math.max(a.left, b.left);
    const h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
    return w > 0 && h > 0 ? w * h : 0;
  };
  const NATIVE_CONTROL = new Set(['A', 'BUTTON', 'SELECT', 'TEXTAREA', 'INPUT', 'SUMMARY']);

  // 4. Drop redundant nested hits.
  const dropped = new Set();
  for (const c of cands.values()) {
    const ancs = ancestorsOf.get(c);
    const nativeAncestor = ancs.find((a) => NATIVE_CONTROL.has(a.tag) || a.signals.some((s) => s.startsWith('aria:')));
    const hasOwnListener = c.signals.some((s) => s.startsWith('listener:') || s.startsWith('react:') || s.startsWith('vue:'));
    const isNativeOrAria = c.signals.includes('native') || c.signals.some((s) => s.startsWith('aria:'));
    // Inside a real control and adds nothing of its own (e.g. a pointer <span> inside a <button>).
    if (nativeAncestor && !isNativeOrAria && !hasOwnListener) { dropped.add(c); continue; }
    // Weak-only element inside a strong one (e.g. a pointer <span> inside a clickable label or card).
    if (!c.strong && ancs.some((a) => a.strong)) { dropped.add(c); continue; }
    // Weak-only wrapper whose strong child fills it (e.g. a pointer <div> around a link).
    if (!c.strong && c.strongDesc.some((d) => overlap(d.r, c.r) > 0.9 * area(c.r))) { dropped.add(c); continue; }
    // Listener-only wrapper around a real control that fills it (e.g. an input's clickable frame): same thing.
    const realControls = c.strongDesc.filter((d) => d.signals.includes('native') || d.signals.some((x) => x.startsWith('aria:')));
    if (!isNativeOrAria && realControls.some((d) => overlap(d.r, c.r) > 0.8 * area(c.r))) { dropped.add(c); continue; }
    // Wrapper that just focuses the one text field inside it (plus maybe an arrow/clear button).
    const textEntries = realControls.filter((d) => ['INPUT', 'TEXTAREA', 'SELECT'].includes(d.tag) ||
                                                   ['combobox', 'textbox', 'searchbox'].includes(d.role));
    if (!isNativeOrAria && (realControls.length === 1 || textEntries.length === 1) &&
        overlap((textEntries[0] || realControls[0]).r, c.r) > 0.25 * area(c.r)) { dropped.add(c); continue; }
    // Big listener-only container: event delegation root, not a control.
    if (!isNativeOrAria && c.descendants >= 3 && area(c.r) > 0.5 * vw * vh) { dropped.add(c); continue; }
    // Listener on a container of many controls (e.g. a table of contents): delegation, not a control.
    if (!isNativeOrAria && c.strongDesc.length >= 5) { dropped.add(c); continue; }
  }

  // 5. Emit.
  const out = [];
  let n = 0;
  for (const c of cands.values()) {
    if (dropped.has(c)) continue;
    const el = c.el;
    const tmp = el.getAttribute(ATTR) || (prefix + 't' + (n++));
    el.setAttribute(ATTR, tmp);
    const pos = pagePos(el, c.r);
    const [label, labelSource] = labelOf(el);
    const form = el.form || (el.closest ? el.closest('form') : null);
    const isSubmit = !!form && (
      (c.tag === 'BUTTON' && (c.type === '' || c.type === 'submit')) ||
      (c.tag === 'INPUT' && (c.type === 'submit' || c.type === 'image')));
    const testIdAttr = ['data-testid', 'data-test-id', 'data-test', 'data-qa', 'data-cy'].find((a) => el.hasAttribute(a));
    const valueOf = () => {
      if (comboLike(el)) return comboValue(el);
      if (!('value' in el) || c.type === 'password') return null;
      const v = el.value;
      if (v === '' && c.tag === 'INPUT') {
        // A multi-pick (MUI Autocomplete, react-select multi): the choices are chips beside an empty input
        let a = el.parentElement;
        for (let d = 0; a && d < 3; a = a.parentElement, d++) {
          if (a.getBoundingClientRect().height > 160) break;
          const chips = [...a.querySelectorAll('[class*="Chip-label"],[class*="multiValue__label"],[class*="multi-value__label"]')]
            .map((x) => norm(x.textContent)).filter(Boolean);
          if (chips.length) return chips.join(', ').slice(0, 200);
        }
      }
      return typeof v === 'string' ? v.slice(0, 200) : v;
    };
    out.push({
      tmp,
      tag: c.tag.toLowerCase(),
      type: c.type || null,
      role: c.role || null,
      signals: c.signals,
      label,
      label_source: labelSource,
      bbox: { x: Math.round(pos.x), y: Math.round(pos.y), width: Math.round(c.r.width), height: Math.round(c.r.height) },
      in_scroll_panel: insideScroller(el),
      css_path: cssPath(el),
      in_shadow_dom: el.getRootNode() instanceof ShadowRoot,
      landmark: landmarkOf(el),
      attrs: {
        id: el.id || null,
        name: el.getAttribute('name'),
        href: c.tag === 'A' ? (el.href || el.getAttribute('href')) : null,
        target: el.getAttribute('target'),
        download: el.hasAttribute('download'),
        test_id_attr: testIdAttr || null,
        test_id: testIdAttr ? el.getAttribute(testIdAttr) : null,
        aria_expanded: el.getAttribute('aria-expanded'),
        aria_haspopup: el.getAttribute('aria-haspopup'),
        aria_controls: el.getAttribute('aria-controls'),
        aria_pressed: el.getAttribute('aria-pressed'),
        aria_autocomplete: el.getAttribute('aria-autocomplete'),
        placeholder: el.getAttribute('placeholder'),
        min: el.getAttribute('min'),
        max: el.getAttribute('max'),
        step: el.getAttribute('step'),
      },
      state: {
        disabled: !!el.disabled || el.getAttribute('aria-disabled') === 'true',
        readonly: !!el.readOnly,
        required: !!el.required,
        checked: c.labelControl ? !!c.labelControl.checked
          : ('checked' in el && (c.type === 'checkbox' || c.type === 'radio') ? !!el.checked : (el.getAttribute('aria-checked') ?? null)),
        selected: el.getAttribute('aria-selected'),
        value: valueOf(),
      },
      options: c.tag === 'SELECT'
        ? [...el.options].slice(0, 25).map((o, i) => ({ index: i, value: o.value, text: norm(o.text), disabled: o.disabled, selected: o.selected }))
        : null,
      form: form ? { id: form.id || null, method: (form.getAttribute('method') || 'get').toLowerCase(), action: form.getAttribute('action'), is_submit: isSubmit } : null,
      field: isFieldLike(el, c.tag, c.role) ? fieldContext(el) : null,
      inside_field: (c.tag === 'BUTTON' || c.role === 'button') && (() => {
        // A small button drawn inside a text field's box (clear "x", show-password eye, ...).
        for (let a = parentOf(el), d = 0; a && d < 4; a = parentOf(a), d++) {
          const inp = a.querySelector && a.querySelector('input:not([type=hidden]):not([type=checkbox]):not([type=radio]),textarea');
          if (inp && inp !== el) {
            const ir = inp.getBoundingClientRect(), r = c.r;
            return r.width * r.height < 0.25 * ir.width * ir.height + 1600 && Math.abs((r.top + r.bottom) / 2 - (ir.top + ir.bottom) / 2) < ir.height;
          }
        }
        return false; })(),
      label_control: c.labelControl ? { tag: c.labelControl.tagName.toLowerCase(), type: (c.labelControl.getAttribute('type') || '').toLowerCase() } : null,
    });
  }
  out.sort((a, b) => (a.bbox.y - b.bbox.y) || (a.bbox.x - b.bbox.x));
  return { elements: out, scanned: all.length, truncated: all.length >= MAX_NODES, scroll: [sx, sy], doc: [docW, docH] };
}
