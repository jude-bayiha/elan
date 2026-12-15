"use strict";

const ElanViews = (() => {
  const controls = "button,a[href],input:not([type=hidden]),select,textarea,[role]:is([role=button],[role=link])";
  function hasControl(root, visible) {
    const active = el => !el.matches(":disabled") && !el.closest(
      '[inert],[hidden],[aria-hidden=true],[aria-disabled=true],[aria-busy=true]') && visible(el);
    const parent = root.closest?.(controls);
    if (parent && active(parent)) return true;
    // Avoid allocating a list for the entire subtree when the first
    // control is visible. Keep the original 40-control limit on fallback.
    const first = root.querySelector(controls);
    if (!first) return false;
    if (active(first)) return true;
    // Walk dense groups (a hidden menu, for example) until we reach
    // the original cap. Hand sparse subtrees back to the selector engine.
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT);
    walker.currentNode = first;
    const limit = 40;
    let checked = 1, gap = 0;
    while (gap < 12) {
      const next = walker.nextNode();
      if (!next) return false;
      if (!next.matches(controls)) {
        gap++;
        continue;
      }
      if (active(next)) return true;
      if (++checked === limit) return false;
      gap = 0;
    }
    const found = root.querySelectorAll(controls);
    for (let i = checked; i < Math.min(found.length, limit); i++) if (active(found[i])) return true;
    return false;
  }

  // Visual signal only. Never read values or trigger clicks.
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

  // Ignore ordinary fragment anchors. Accept router paths beginning
  // with #/ or #!/ alongside normal paths.
  function locationKey(loc) {
    return loc.pathname + loc.search + (/^#!?\//.test(loc.hash) ? loc.hash : "");
  }

  const lookback = 750;
  function summary(entries, sources, start, end, first, control, last, networkCut, issue, domCut = false) {
    const duration = Math.min(8000, Math.max(0, Math.round(end - start)));
    const elapsed = stamp => stamp ? Math.min(duration, Math.max(1, Math.round(stamp - start))) : 0;
    const result = {issue, duree_ms: duration, premier_ms: elapsed(first), controle_ms: elapsed(control),
      stable_ms: issue === "stable" ? elapsed(last) : 0, tronque: Number(networkCut || domCut),
      tronque_dom: Number(domCut), tronque_reseau: Number(networkCut), donnees_chevauchees: 0,
      ressources: 0, js: 0, modules: 0, css: 0, donnees: 0, octets_visibles: 0};
    const hints = new Map(), busy = {js: [], donnees: []}, overlaps = [];
    for (const e of entries) {
      if (e.responseEnd > end) continue;
      const family = ElanRender.classify(e, hints);
      if (e.startTime < start) {
        // Overlap is evidence of concurrency, not of causation. Keep
        // starts and bytes tied to the original measurement window.
        if (family === "donnees" && e.startTime >= start - lookback && e.responseEnd > start) {
          result.donnees_chevauchees++;
          overlaps.push([0, e.responseEnd - start]);
        }
        continue;
      }
      result.ressources++;
      result.octets_visibles += e.transferSize || 0;
      if (family === "js" && isModule(e, sources)) result.modules++;
      if (family === "css") result.css++;
      if (family !== "js" && family !== "donnees") continue;
      result[family]++;
      busy[family].push([e.startTime - start, (e.responseEnd || e.startTime + e.duration) - start]);
    }
    result.chevauchement_ms = Math.min(duration, ElanRender.union(overlaps));
    for (const key of ["js", "donnees"]) {
      result["actif_" + key + "_ms"] = Math.min(duration, ElanRender.union(busy[key]));
    }
    return result;
  }

  // Compare paths only within the page. Leave history, fetch, field
  // contents and input events untouched.
  function watch(page, visible, initial = []) {
    let key = locationKey(location), current = null, serial = 0;
    // A fetch can finish before its asynchronous webRequest notification
    // reaches the background script. Use the document's own time base.
    let recent = [], observer;
    const controller = new AbortController(), options = {signal: controller.signal};
    const send = (op, view, data) => browser.runtime.sendMessage({op, page, seq: view.seq, ...data}).catch(() => null);

    function finish(view, issue) {
      if (view !== current) return;
      const end = performance.now();
      current = null;
      clearTimeout(view.timeout);
      clearTimeout(view.timer);
      cancelAnimationFrame(view.frame);
      if (view.mutations.takeRecords().length || view.targets.size) view.domCut = true;
      view.mutations.disconnect();
      if (observer) receive(observer.takeRecords(), view);
      else collect(view, performance.getEntriesByType("resource"));
      const sources = new Set();
      for (const n of document.querySelectorAll('script[type="module" i][src]')) {
        sources.add(n.src);
        if (sources.size >= 128) break;
      }
      const measurement = view.first || view.entries.length ? summary(view.entries, sources, view.start, end,
        view.first, view.control, view.last, view.networkCut, issue, view.domCut) : null;
      if (measurement) measurement.donnees_recentes = view.recent;
      send("view-end", view, {measurement});
    }

    function schedule(view, delay = 200) {
      clearTimeout(view.timer);
      if (current !== view || !view.first) return;
      view.timer = setTimeout(async () => {
        if (current !== view) return;
        const busy = await send("view-busy", view);
        if (current !== view) return;
        if (busy == null) { finish(view, "quitte"); return; }
        if (busy || view.frame || performance.now() - view.last < 200) schedule(view, 100);
        else finish(view, "stable");
      }, delay);
    }

    function collect(view, entries) {
      for (const entry of entries) {
        if (entry.startTime < view.start - lookback) continue;
        const family = ElanRender.classify(entry, view.hints);
        if (entry.startTime < view.start && (family !== "donnees" || entry.responseEnd <= view.start)) continue;
        if (view.entries.length >= 512) { view.networkCut = true; break; }
        view.entries.push(entry);
        if (["js", "css", "donnees", "polices"].includes(family)) {
          view.last = Math.max(view.last, entry.responseEnd || performance.now());
        }
      }
      if (current === view && view.first && performance.now() - view.last < 200) schedule(view);
    }

    function receive(entries, view = current) {
      for (const entry of entries) {
        if (entry.initiatorType !== "fetch" && entry.initiatorType !== "xmlhttprequest") continue;
        if (!entry.responseEnd) continue;
        if (recent.length === 128) recent.shift();
        recent.push(entry.responseEnd);
      }
      if (view && entries.length) collect(view, entries);
    }

    function mutations(view, changes) {
      // Frameworks may insert fragments whose first node is invisible.
      // Bound the work even for batches of ignored nodes.
      let inspected = 0;
      batch: for (const change of changes) {
        const added = change.addedNodes;
        for (let i = 0; i < (added.length || 1); i++) {
          if (++inspected > 2048) { view.domCut = true; break batch; }
          const node = added[i] || change.target;
          if (node.nodeType === Node.COMMENT_NODE) continue;
          const el = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
          // Attribute removal is observed below. Do not make a visible
          // sibling wait behind hundreds of explicitly hidden nodes.
          if (!el || el === document.body || el === document.documentElement || view.targets.has(el) ||
              el.closest("[hidden],head,script,style,noscript,template")) continue;
          if (view.targets.size >= 512) { view.domCut = true; break batch; }
          view.targets.add(el);
        }
      }
      drain(view);
    }

    function drain(view) {
      if (view.frame || !view.targets.size) return;
      view.frame = requestAnimationFrame(() => {
        view.frame = 0;
        if (view !== current || document.hidden) return;
        const stamp = performance.now();
        let checked = 0;
        for (const el of view.targets) {
          if (++checked > 32 || (checked > 1 && performance.now() - stamp >= 3)) break;
          view.targets.delete(el);
          if (!el.isConnected || !visible(el)) continue;
          view.last = Math.max(view.last, stamp);
          if (!view.first) view.first = view.last;
          if (!view.control && hasControl(el, visible)) view.control = view.last;
          // The remaining mutations belong to the same or an earlier
          // frame. Neither visual question requires further layout reads.
          if (view.control) { view.targets.clear(); break; }
        }
        drain(view);
        if (!view.frame && view.first) schedule(view, Math.max(0, 200 - (performance.now() - view.last)));
      });
    }

    function changed() {
      const next = locationKey(location);
      if (next === key) return;
      key = next;
      if (current) finish(current, "remplacee");
      if (document.hidden) return;
      const start = performance.now();
      if (observer) receive(observer.takeRecords());
      else {
        recent = [];
        receive(performance.getEntriesByType("resource"));
      }
      const count = recent.filter(end => end >= start - 500 && end <= start).length;
      recent = [];
      const view = current = {seq: ++serial, start, recent: count, first: 0, control: 0, last: 0,
        targets: new Set(), entries: [], hints: new Map(), frame: 0, domCut: false, networkCut: false};
      send("view-start", view, {epoch: performance.timeOrigin + view.start});
      view.mutations = new MutationObserver(changes => mutations(view, changes));
      view.mutations.observe(document, {childList: true, subtree: true, characterData: true,
        attributes: true, attributeFilter: ["disabled", "hidden", "aria-disabled", "aria-busy", "inert"]});
      view.timeout = setTimeout(() => finish(view, "expiration"), 8000);
    }
    if (globalThis.PerformanceObserver?.supportedEntryTypes?.includes("resource")) {
      receive(initial);
      observer = new PerformanceObserver(list => receive(list.getEntries()));
      observer.observe({type: "resource"});
    }
    // Native notification arrives when history changes. Tab updates
    // provide a fallback where the API is unavailable.
    globalThis.navigation?.addEventListener("currententrychange", changed, options);
    addEventListener("popstate", changed, options);
    addEventListener("hashchange", changed, options);
    document.addEventListener("visibilitychange", () => {
      if (document.hidden && current) finish(current, "masquee");
    }, options);
    function stop() {
      controller.abort();
      browser.runtime.onMessage.removeListener(onMessage);
      if (current) finish(current, "quitte");
      observer?.disconnect();
      recent = [];
    }
    function onMessage(msg, sender) {
      if (sender.id !== browser.runtime.id || msg.page !== page) return;
      if (msg.op === "view-location") changed();
      if (msg.op === "view-stop") stop();
    }
    addEventListener("pagehide", stop, options);
    browser.runtime.onMessage.addListener(onMessage);
  }
  return {initialControl, isModule, watch, summary, locationKey};
})();
