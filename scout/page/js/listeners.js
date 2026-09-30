// Injected before any page script runs (context.add_init_script).
// Records which interaction-type event listeners are attached to each element,
// so discovery can find clickable <div>s that have no semantic markup.
(() => {
  if (window.__scoutListeners) return;
  const TYPES = new Set([
    'click', 'dblclick', 'mousedown', 'mouseup', 'pointerdown', 'pointerup',
    'touchstart', 'touchend', 'keydown', 'keyup', 'change', 'input',
  ]);
  const store = new WeakMap();
  const original = EventTarget.prototype.addEventListener;
  EventTarget.prototype.addEventListener = function (type, listener, options) {
    try {
      if (TYPES.has(type) && this instanceof Element) {
        let set = store.get(this);
        if (!set) { set = new Set(); store.set(this, set); }
        set.add(type);
      }
    } catch (_) { /* never break the page */ }
    return original.call(this, type, listener, options);
  };
  Object.defineProperty(window, '__scoutListeners', { value: store, enumerable: false });
})();
