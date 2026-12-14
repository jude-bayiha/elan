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

  // Le fragment d'une ancre de lecture ne constitue pas une vue. Accepter
  // les chemins des routeurs qui utilisent #/ ou #!/ en plus du chemin normal.
  function locationKey(loc) {
    return loc.pathname + loc.search + (/^#!?\//.test(loc.hash) ? loc.hash : "");
  }

  function summary(entries, sources, start, end, first, control, last, truncated, issue) {
    const duration = Math.min(8000, Math.max(0, Math.round(end - start)));
    const elapsed = stamp => stamp ? Math.min(duration, Math.max(1, Math.round(stamp - start))) : 0;
    const result = {issue, duree_ms: duration, premier_ms: elapsed(first), controle_ms: elapsed(control),
      stable_ms: issue === "stable" ? elapsed(last) : 0, tronque: Number(truncated),
      ressources: 0, js: 0, modules: 0, css: 0, donnees: 0, octets_visibles: 0};
    const hints = new Map(), busy = {js: [], donnees: []};
    for (const e of entries) {
      if (e.startTime < start || e.responseEnd > end) continue;
      const family = ElanRender.classify(e, hints);
      result.ressources++;
      result.octets_visibles += e.transferSize || 0;
      if (family === "js" && isModule(e, sources)) result.modules++;
      if (family === "css") result.css++;
      if (family !== "js" && family !== "donnees") continue;
      result[family]++;
      busy[family].push([e.startTime - start, (e.responseEnd || e.startTime + e.duration) - start]);
    }
    for (const key of ["js", "donnees"]) {
      result["actif_" + key + "_ms"] = Math.min(duration, ElanRender.union(busy[key]));
    }
    return result;
  }

  // Les chemins sont comparés uniquement dans la page. Aucune interception
  // de history, fetch, du contenu des champs ou des événements de saisie.
  function watch(page, visible) {
    let key = locationKey(location), current = null, serial = 0;
    const controller = new AbortController(), options = {signal: controller.signal};
    const send = (op, view, data) => browser.runtime.sendMessage({op, page, seq: view.seq, ...data}).catch(() => null);

    function finish(view, issue) {
      if (view !== current) return;
      const end = performance.now();
      current = null;
      clearTimeout(view.timeout);
      clearTimeout(view.timer);
      cancelAnimationFrame(view.frame);
      view.mutations.disconnect();
      if (view.observer) {
        collect(view, view.observer.takeRecords());
        view.observer.disconnect();
      } else collect(view, performance.getEntriesByType("resource"));
      const sources = new Set();
      for (const n of document.querySelectorAll('script[type="module" i][src]')) {
        sources.add(n.src);
        if (sources.size >= 128) break;
      }
      const measurement = view.first || view.entries.length ? summary(view.entries, sources, view.start, end,
        view.first, view.control, view.last, view.truncated, issue) : null;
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
        if (entry.startTime < view.start) continue;
        if (view.entries.length >= 512) { view.truncated = true; break; }
        view.entries.push(entry);
        const family = ElanRender.classify(entry, view.hints);
        if (["js", "css", "donnees", "polices"].includes(family)) {
          view.last = Math.max(view.last, entry.responseEnd || performance.now());
        }
      }
      if (current === view && view.first && performance.now() - view.last < 200) schedule(view);
    }

    function mutations(view, changes) {
      // Les frameworks peuvent insérer un fragment dont le premier nœud est
      // invisible. Borner aussi le travail pour les lots de nœuds ignorés.
      let inspected = 0;
      batch: for (const change of changes) {
        const added = change.addedNodes;
        for (let i = 0; i < (added.length || 1); i++) {
          if (++inspected > 128 || view.targets.size >= 32) { view.truncated = true; break batch; }
          const node = added[i] || change.target;
          if (node.nodeType === Node.COMMENT_NODE) continue;
          const el = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
          if (!el || el === document.body || el === document.documentElement || view.targets.has(el) ||
              el.closest("head,script,style,noscript,template")) continue;
          view.targets.add(el);
        }
      }
      if (view.frame || !view.targets.size) return;
      view.frame = requestAnimationFrame(() => {
        view.frame = 0;
        if (view !== current || document.hidden) return;
        for (const el of view.targets) {
          if (!el.isConnected || !visible(el)) continue;
          view.last = performance.now();
          if (!view.first) view.first = view.last;
          if (!view.control && hasControl(el, visible)) view.control = view.last;
          if (view.control) break;
        }
        view.targets.clear();
        schedule(view);
      });
    }

    function changed() {
      const next = locationKey(location);
      if (next === key) return;
      key = next;
      if (current) finish(current, "remplacee");
      if (document.hidden) return;
      const view = current = {seq: ++serial, start: performance.now(), first: 0, control: 0, last: 0,
        targets: new Set(), entries: [], hints: new Map(), frame: 0, truncated: false};
      send("view-start", view, {epoch: performance.timeOrigin + view.start});
      view.mutations = new MutationObserver(changes => mutations(view, changes));
      view.mutations.observe(document, {childList: true, subtree: true, characterData: true,
        attributes: true, attributeFilter: ["disabled", "hidden", "aria-disabled", "aria-busy", "inert"]});
      if (globalThis.PerformanceObserver?.supportedEntryTypes?.includes("resource")) {
        view.observer = new PerformanceObserver(list => collect(view, list.getEntries()));
        view.observer.observe({type: "resource"});
      }
      view.timeout = setTimeout(() => finish(view, "expiration"), 8000);
    }
    // Le signal natif arrive dès la modification de l'historique. L'onglet
    // fournit aussi un signal de repli si cette API n'est pas exposée.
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
