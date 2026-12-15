"use strict";

(async () => {
  const startedHidden = document.visibilityState !== "visible";
  let firstHidden = startedHidden ? 0 : Infinity;
  const completed = new WeakMap();
  function imageLoaded(event) {
    if (event.target.tagName === "IMG") completed.set(event.target, Math.round(performance.now()));
  }
  // The original HTTP stream may finish before the filter assembles the image.
  document.addEventListener("load", imageLoaded, true);
  function visibility() {
    if (document.hidden) firstHidden = Math.min(firstHidden, performance.now());
  }
  document.addEventListener("visibilitychange", visibility);
  const start = await browser.runtime.sendMessage({op: "start", navigation: performance.timeOrigin,
    hidden: document.hidden, saveData: !!navigator.connection?.saveData}).catch(() => null);
  if (!start) {
    document.removeEventListener("load", imageLoaded, true);
    document.removeEventListener("visibilitychange", visibility);
    return;
  }
  const {previous, origins, page, early, changed} = start;
  // No destination, hover or click data. The event is advisory only.
  if (!start.measureOnly) globalThis.navigation?.addEventListener("navigate", event => {
    if (!event.isTrusted || event.defaultPrevented || event.hashChange ||
        event.downloadRequest != null || document.hidden) return;
    browser.runtime.sendMessage({op: "navigating", page}).catch(() => {});
  });
  // Read timing entries without clearing or resizing the site's buffer.
  const entries = [];
  const limit = 2048;
  let observer, lcpObserver, lcp = 0, truncated = false;
  function collectResources(items) {
    for (const entry of items) {
      if (entries.length === limit) { truncated = true; break; }
      entries.push(entry);
    }
  }
  function collectPaints(items) {
    for (const entry of items) {
      if (entry.startTime < firstHidden) lcp = Math.max(lcp, entry.startTime);
    }
  }
  function observe(type, collect) {
    if (!globalThis.PerformanceObserver?.supportedEntryTypes?.includes(type)) return null;
    try {
      const watcher = new PerformanceObserver(list => collect(list.getEntries()));
      watcher.observe({type, buffered: true});
      return watcher;
    } catch (_) { return null; }
  }
  observer = observe("resource", collectResources);
  lcpObserver = observe("largest-contentful-paint", collectPaints);
  function disconnect() {
    observer?.disconnect();
    lcpObserver?.disconnect();
    entries.length = 0;
  }
  addEventListener("pagehide", disconnect, {once: true});
  function inView(node) {
    const r = node.getBoundingClientRect();
    if (!r.width || !r.height || r.top >= innerHeight || r.bottom <= 0 ||
        r.left >= innerWidth || r.right <= 0) return false;
    return !node.checkVisibility || node.checkVisibility({visibilityProperty: true, opacityProperty: true});
  }
  const initialControl = ElanViews.initialControl(inView);
  const supportsModules = document.createElement("link").relList?.supports?.("modulepreload");
  const hasImportMap = () => !!document.querySelector('script[type="importmap" i]');
  let modulesSent = 0;
  function preconnect(origin, anonymous) {
    if (!document.head || !origin.startsWith("https://") || origin === location.origin ||
        new URL(origin).origin !== origin) return false;
    const link = document.createElement("link");
    link.rel = "preconnect";
    if (anonymous) link.crossOrigin = "anonymous";
    link.href = origin;
    document.head.append(link);
    return true;
  }
  // The public response filter selects candidates. Only ranks travel
  // back to the background process. HTML and pixels stay in the page.
  if (!start.measureOnly) browser.runtime.onMessage.addListener((msg, sender) => {
    if (sender.id !== browser.runtime.id || msg.page !== page) return;
    if (msg.op === "prepare") {
      if (!start.hints || document.hidden || firstHidden !== Infinity || navigator.connection?.saveData) return;
      const known = new Set();
      for (const node of document.querySelectorAll('link[rel~="preconnect"][href]')) {
        try { known.add(new URL(node.href).origin); } catch (_) {}
      }
      const origins = msg.origins.slice(0, 2).filter(origin => !known.has(origin) && preconnect(origin, true));
      return Promise.resolve({origins, stamp: performance.timeOrigin + performance.now()});
    }
    const dispatch = msg.op === "dispatch";
    if (!dispatch && msg.op !== "layout") return;
    if (dispatch && (document.hidden || navigator.connection?.saveData || document.images.length > 320)) {
      return Promise.resolve(null);
    }
    const wanted = new Set(msg.urls);
    const ranks = new Map();
    let thumbnails = true;
    const images = document.images;
    for (let i = 0; i < Math.min(images.length, dispatch ? 320 : 160); i++) {
      const img = images[i];
      const url = (img.currentSrc || img.src).split("#")[0];
      if (!wanted.has(url)) continue;
      let rank;
      if (dispatch) {
        if (!img.currentSrc && (img.srcset || img.closest("picture"))) continue;
        const r = img.getBoundingClientRect();
        rank = img.fetchPriority === "high" ? 2 : !r.width || !r.height ? 1 :
          r.top >= innerHeight * 1.25 ? 0 :
          r.top < innerHeight && r.bottom > 0 && r.left < innerWidth && r.right > 0 ? 2 : 1;
        if (rank === 2 && (img.fetchPriority === "high" || r.width > 64 || r.height > 64)) thumbnails = false;
      } else rank = inView(img) ? (img.fetchPriority === "high" ? 3 : 2) : 0;
      ranks.set(url, Math.max(ranks.get(url) || 0, rank));
    }
    if (dispatch && [...ranks.values()].includes(0)) {
      const controller = new AbortController();
      const release = () => {
        controller.abort();
        browser.runtime.sendMessage({op: "dispatch-release", page}).catch(() => {});
      };
      for (const event of ["scroll", "resize", "pagehide", "visibilitychange"]) {
        addEventListener(event, release, {capture: true, passive: true, signal: controller.signal});
      }
      setTimeout(() => controller.abort(), 500);
    }
    return Promise.resolve({page, hidden: document.hidden, saveData: !!navigator.connection?.saveData, thumbnails,
      ranks: msg.urls.map(url => ranks.get(url) ?? 1)});
  });
  const requested = new Map();
  const outcomes = previous.filter(item => item.as !== "image").map(() => "sans_entete");
  const connections = new Set(early);
  function begin() {
    if (!document.head) return false;
    if (firstHidden !== Infinity || navigator.connection?.saveData) {
      outcomes.fill(firstHidden !== Infinity ? "masquee" : "economie");
      return true;
    }
    // Skip cross-path preloads if the new page has already loaded.
    // A repeat visit may still need a known late stylesheet after load.
    if (changed && document.readyState === "complete") {
      outcomes.fill("page_chargee");
      return true;
    }
    const seen = new Set(Array.from(document.querySelectorAll("link[href],img[src],script[src]"),
      e => e.href || e.currentSrc || e.src));
    const known = new Set(early);
    for (const href of seen) {
      try { known.add(new URL(href).origin); } catch (_) {}
    }
    let index = 0;
    for (const item of previous) {
      const slot = item.as === "image" ? -1 : index++;
      if (seen.has(item.url)) {
        if (slot >= 0) outcomes[slot] = "deja_connue";
        continue;
      }
      const origin = new URL(item.url).origin;
      if (origin !== location.origin && !item.anonymous) continue;
      const link = document.createElement("link");
      if (item.module && (!supportsModules || hasImportMap())) {
        outcomes[slot] = "module_indisponible";
        continue;
      }
      link.rel = item.module ? "modulepreload" : "preload";
      link.as = item.as;
      if (item.as === "style" || item.as === "font") link.fetchPriority = "high";
      if (item.anonymous) link.crossOrigin = "anonymous";
      link.href = item.url;
      document.head.append(link);
      if (item.module) modulesSent++;
      requested.set(item.url, item.as);
      if (slot >= 0) outcomes[slot] = null;
      known.add(origin);
    }
    for (const {origin, anonymous} of origins) {
      if (known.has(origin) || !preconnect(origin, anonymous)) continue;
      known.add(origin);
      connections.add(origin);
    }
    return true;
  }
  if (start.hints && (previous.length || origins.length) && !begin()) {
    const observer = new MutationObserver(() => { if (begin()) observer.disconnect(); });
    observer.observe(document, {subtree: true, childList: true});
    setTimeout(() => observer.disconnect(), 2000);
  }
  async function report() {
    document.removeEventListener("load", imageLoaded, true);
    document.removeEventListener("visibilitychange", visibility);
    const nav = performance.getEntriesByType("navigation")[0];
    const paint = performance.getEntriesByName("first-contentful-paint", "paint")[0];
    const fcp = paint && paint.startTime < firstHidden ? Math.round(paint.startTime) : 0;
    if (observer) collectResources(observer.takeRecords());
    if (lcpObserver) collectPaints(lcpObserver.takeRecords());
    if (!entries.length) collectResources(performance.getEntriesByType("resource"));
    const resources = entries.slice();
    disconnect();
    removeEventListener("pagehide", disconnect);
    const saveData = !!navigator.connection?.saveData;
    const collect = start.hints && !start.measureOnly && firstHidden === Infinity && !saveData;
    const timings = new Map(), repeated = new Set();
    if (collect) for (const entry of resources) {
      if (timings.has(entry.name)) repeated.add(entry.name);
      timings.set(entry.name, entry);
    }
    const hints = new Map(requested);
    const visible = [];
    // Large galleries must not crowd styles or scripts out of the scan.
    const assets = document.querySelectorAll('link[rel~="stylesheet"],script[src]');
    const pictures = document.images;
    const direct = new Set(), moduleSources = new Set();
    for (let i = 0; i < Math.min(assets.length, 320); i++) {
      const node = assets[i];
      if (node.tagName !== "SCRIPT") continue;
      direct.add(node.src);
      if (node.type.trim().toLowerCase() === "module") moduleSources.add(node.src);
    }
    // A module may trigger its entire dependency graph. Skip the entry
    // module if any import is unaccounted for.
    const uncertain = collect && (moduleSources.size !== 1 || truncated || assets.length > 320 || hasImportMap() ||
      resources.some(e => !direct.has(e.name) && ElanRender.classify(e, hints) === "js"));
    let visibleMs = 0, images = 0, dependencies = 0, limited = truncated || assets.length > 320;
    const lateAt = (nav?.responseStart || 0) + 80;
    function candidate(url, as, anonymous, reason = null, module = false) {
      if (!collect || !url || url.length > 4096 || !/^https?:/.test(url)) return;
      const image = as === "image";
      let u;
      try { u = new URL(url); } catch (_) { return; }
      if (u.username || u.password || ElanPolicy.query(u.search, image)) return;
      if (image && (u.hash || (u.search && (u.protocol !== "https:" || u.origin === location.origin || !anonymous)))) return;
      if ((as === "script" || as === "font") && (u.protocol !== "https:" || u.origin === location.origin)) return;
      if (u.hash) { u.hash = ""; url = u.href; reason = "fragment"; }
      if (image && ++images > 48) return;
      if (!image && ++dependencies > 320) { limited = true; return; }
      const timing = timings.get(url);
      if (!image && !reason && !timing && !requested.has(url)) reason = "sans_chrono";
      const late = requested.has(url) || timing?.startTime >= lateAt;
      const encoded = !image && !truncated && !repeated.has(url) && timing?.transferSize > 0 &&
        timing.responseEnd > 0 ? timing.encodedBodySize : 0;
      visible.push({url, late, as, anonymous, reason, encoded, module});
    }
    function excluded(node, script, url) {
      if (node.integrity) return "integrite";
      if (node.crossOrigin === "use-credentials") return "identifiants";
      if (node.disabled) return "desactive";
      if (node.hasAttribute("nonce")) return "nonce";
      if (node.referrerPolicy) return "referent";
      if (node.fetchPriority === "low") return "priorite_basse";
      if (!script) return node.media && !matchMedia(node.media).matches ? "media" : null;
      const type = (node.type || "").trim().toLowerCase();
      if (node.noModule || (type === "module" && !supportsModules)) return "module";
      if (type === "module" && uncertain) return "module_imports";
      if (node.async) return "asynchrone";
      if (!["", "module", "text/javascript", "application/javascript"].includes(type)) return "type_script";
      if (!timings.has(url)) return "sans_chrono";
      if (!nav?.domContentLoadedEventEnd || timings.get(url).startTime > nav.domContentLoadedEventEnd) return "apres_dom";
      return null;
    }
    for (const nodes of [assets, pictures]) for (let i = 0; i < Math.min(nodes.length, 320); i++) {
      const node = nodes[i];
      const image = node.tagName === "IMG", script = node.tagName === "SCRIPT";
      const url = node.href || node.currentSrc || node.src;
      const as = image ? "image" : script ? "script" : "style";
      if (url) hints.set(url, as);
      if (firstHidden !== Infinity) continue;
      if (image) {
        if (!node.naturalWidth || !inView(node)) continue;
        visibleMs = Math.max(visibleMs, completed.get(node) || 0);
        if (node.loading === "lazy" || node.srcset || node.closest("picture")) continue;
        if (node.crossOrigin === "use-credentials") continue;
      }
      if (collect) candidate(url, as, node.crossOrigin === "anonymous", image ? null : excluded(node, script, url),
        script && moduleSources.has(url));
    }
    // Preloading alone cannot establish that a page used the font.
    if (collect) for (const entry of resources) {
      if (ElanRender.classify(entry, hints) !== "polices") continue;
      const reason = requested.has(entry.name) || entry.initiatorType === "link" ? "police_prechargee" :
        entry.startTime > (nav?.loadEventStart || 0) ? "police_tardive" : null;
      candidate(entry.name, "font", true, reason);
    }
    const rendu = ElanRender.measure(resources, nav, fcp, lcp, truncated, hints, requested);
    const modules = resources.filter(e => ElanViews.isModule(e, moduleSources) && ElanRender.classify(e, hints) === "js").length;
    visible.sort((a, b) => (timings.get(b.url)?.startTime || 0) - (timings.get(a.url)?.startTime || 0));
    const bytes = resources.reduce((sum, item) => sum + (item.transferSize || 0), nav?.transferSize || 0);
    const matches = new Set(visible.filter(item => !item.reason && requested.get(item.url) === item.as)
      .map(item => item.url));
    const launched = previous.filter(item => requested.has(item.url));
    const common = changed ? launched : [];
    const seenOrigins = new Set();
    if (connections.size) for (const entry of resources) {
      try {
        const origin = new URL(entry.name).origin;
        if (connections.has(origin)) seenOrigins.add(origin);
      } catch (_) {}
      if (seenOrigins.size === connections.size) break;
    }
    const sum = files => files.reduce((n, item) => n + item.total, 0);
    const anticipation = {communs: common.length, communs_retrouves: common.filter(f => matches.has(f.url)).length,
      octets_communs: sum(common), octets_sans_correspondance: sum(launched.filter(f => !matches.has(f.url))),
      rediriges: launched.filter(f => f.redirected).length,
      avant_html: start.preparedAt && start.preparedAt < performance.timeOrigin + nav?.responseStart ? early.length : 0,
      origines_retrouvees: seenOrigins.size};
    const observed = await browser.runtime.sendMessage({op: "loaded", page, connections: connections.size,
      preloads: requested.size, anticipation, reused: matches.size, ...ElanRender.navigation(nav),
      modules, modules_anticipes: modulesSent, controle_ms: firstHidden === Infinity ? initialControl() : 0,
      visible, visibleMs, bytes, rendu, outcomes, limited, saveData, hidden: Number(firstHidden !== Infinity),
      unknown: resources.filter(item => !item.transferSize).length,
      load: Math.round(nav?.loadEventEnd || 0),
      paint: fcp,
      total: resources.length});
    if (observed) ElanViews.watch(page, inView, resources);
  }
  const later = () => setTimeout(() => report().catch(() => {}), 120);
  if (document.readyState === "complete") later();
  else addEventListener("load", later, {once: true});
})().catch(() => {});
