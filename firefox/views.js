"use strict";

const ElanViews = (() => {
  const controls = "button,a[href],input:not([type=hidden]),select,textarea,[role=button],[role=link]";
  function hasControl(root, visible) {
    const active = el => !el.matches(":disabled") && !el.closest(
      '[inert],[hidden],[aria-hidden=true],[aria-disabled=true],[aria-busy=true]') && visible(el);
    const parent = root.closest?.(controls);
    if (parent && active(parent)) return true;
    const found = root.querySelectorAll(controls);
    for (let i = 0; i < Math.min(found.length, 40); i++) if (active(found[i])) return true;
    return false;
  }

  // Indice visuel uniquement. Ne jamais lire les valeurs ni provoquer de clic.
  function initialControl(visible) {
    let time = 0, frame = 0, done = false;
    function check() {
      if (!done && !time && !document.hidden && hasControl(document, visible)) {
        time = Math.max(1, Math.round(performance.now()));
      }
    }
    function schedule() {
      if (!done && !frame && !time) frame = requestAnimationFrame(() => { frame = 0; check(); });
    }
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", schedule, {once: true});
    else schedule();
    addEventListener("load", schedule, {once: true});
    return () => {
      cancelAnimationFrame(frame);
      check();
      done = true;
      return time;
    };
  }

  function isModule(entry, sources) {
    return sources.has(entry.name) || /\.mjs(?:[?#]|$)/i.test(entry.name);
  }
  return {initialControl, isModule};
})();
