"use strict";

(async () => {
  const startedHidden = document.visibilityState !== "visible";
  let firstHidden = startedHidden ? 0 : Infinity;
  const completed = new WeakMap();
  function imageLoaded(event) {
    if (event.target.tagName === "IMG") completed.set(event.target, Math.round(performance.now()));
  }
  // La fin du flux HTTP d'origine peut précéder l'assemblage par le filtre.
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
  const {previous, origins, page} = start;
  // Lire la chronologie sans vider ni redimensionner le tampon du site.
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
  // La sélection vient du filtre des réponses publiques. Seuls des rangs
  // reviennent au processus d'arrière-plan, jamais du HTML ou des pixels.
  if (!start.measureOnly) browser.runtime.onMessage.addListener((msg, sender) => {
    if (sender.id !== browser.runtime.id || msg.op !== "layout" || msg.page !== page) return;
    const wanted = new Set(msg.urls);
    const ranks = new Map();
    const images = document.images;
    for (let i = 0; i < Math.min(images.length, 160); i++) {
      const img = images[i];
      const url = (img.currentSrc || img.src).split("#")[0];
      if (!wanted.has(url)) continue;
      const rank = inView(img) ? (img.fetchPriority === "high" ? 3 : 2) : 0;
      ranks.set(url, Math.max(ranks.get(url) || 0, rank));
    }
    return Promise.resolve({page, hidden: document.hidden, saveData: !!navigator.connection?.saveData,
      ranks: msg.urls.map(url => ranks.get(url) ?? 1)});
  });
  const requested = new Map();
  let connections = 0;
  function begin() {
    if (!document.head) return false;
    if (firstHidden !== Infinity || navigator.connection?.saveData) return true;
    const seen = new Set(Array.from(document.querySelectorAll("link[href],img[src],script[src]"),
      e => e.href || e.currentSrc || e.src));
    const known = new Set();
    for (const href of seen) {
      try { known.add(new URL(href).origin); } catch (_) {}
    }
    for (const item of previous) {
      if (seen.has(item.url)) continue;
      const origin = new URL(item.url).origin;
      if (origin !== location.origin && !item.anonymous) continue;
      const link = document.createElement("link");
      link.rel = "preload";
      link.as = item.as;
      if (item.as === "style" || item.as === "font") link.fetchPriority = "high";
      if (item.anonymous) link.crossOrigin = "anonymous";
      link.href = item.url;
      document.head.append(link);
      requested.set(item.url, item.as);
      known.add(origin);
    }
    for (const {origin, anonymous} of origins) {
      if (known.has(origin) || !origin.startsWith("https://") || origin === location.origin) continue;
      const link = document.createElement("link");
      link.rel = "preconnect";
      if (anonymous) link.crossOrigin = "anonymous";
      link.href = origin;
      document.head.append(link);
      known.add(origin);
      connections++;
    }
    return true;
  }
  if ((previous.length || origins.length) && !begin()) {
    const observer = new MutationObserver(() => { if (begin()) observer.disconnect(); });
    observer.observe(document, {subtree: true, childList: true});
    setTimeout(() => observer.disconnect(), 2000);
  }
  const duration = (end, start) => end > start ? Math.round(end - start) : 0;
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
    const collect = !start.measureOnly && firstHidden === Infinity && !navigator.connection?.saveData;
    const timings = new Map(resources.map(item => [item.name, item]));
    const hints = new Map(requested);
    const visible = [];
    const nodes = document.querySelectorAll('link[rel~="stylesheet"],script[src],img');
    let examined = 0, visibleMs = 0;
    const lateAt = (nav?.responseStart || 0) + 80;
    function candidate(url, as, anonymous) {
      if (!collect || visible.length >= 48 || !url || url.length > 4096 || !/^https?:/.test(url)) return;
      let u;
      try { u = new URL(url); } catch (_) { return; }
      if (u.username || u.password || u.hash) return;
      if ((as === "script" || as === "font" || u.search) &&
          (u.protocol !== "https:" || u.origin === location.origin || !anonymous ||
           ElanPolicy.query(u.search, as === "image"))) return;
      const late = requested.has(url) || timings.get(url)?.startTime >= lateAt;
      visible.push({url, late, as, anonymous});
    }
    for (const node of nodes) {
      if (++examined > 320) break;
      const image = node.tagName === "IMG", script = node.tagName === "SCRIPT";
      const url = node.href || node.currentSrc || node.src;
      const as = image ? "image" : script ? "script" : "style";
      if (url) hints.set(url, as);
      if (firstHidden !== Infinity) continue;
      if (image) {
        if (!node.naturalWidth || !inView(node)) continue;
        visibleMs = Math.max(visibleMs, completed.get(node) || 0);
        if (node.loading === "lazy" || node.srcset || node.closest("picture")) continue;
      } else if (script) {
        // Une indication de chargement ne crée aucun élément script et ne
        // modifie ni l'ordre d'exécution ni les attributs de la page.
        const type = (node.type || "").trim().toLowerCase();
        if (node.async || node.noModule || node.hasAttribute("nonce") || node.referrerPolicy ||
            node.fetchPriority === "low" || !["", "text/javascript", "application/javascript"].includes(type) ||
            !nav?.domContentLoadedEventEnd || !(timings.get(url)?.startTime <= nav.domContentLoadedEventEnd)) continue;
      } else if (node.media && !matchMedia(node.media).matches) continue;
      if (node.integrity || node.crossOrigin === "use-credentials" || node.disabled) continue;
      candidate(url, as, node.crossOrigin === "anonymous");
    }
    // N'apprendre qu'une police réellement demandée par le navigateur.
    // Un preload seul ne prouve pas que la police a servi à la page.
    if (collect) for (const entry of resources) {
      if (requested.has(entry.name) || entry.initiatorType === "link" || entry.startTime > (nav?.loadEventStart || 0)) continue;
      if (ElanRender.classify(entry, hints) === "polices") candidate(entry.name, "font", true);
    }
    const rendu = ElanRender.measure(resources, nav, fcp, lcp, truncated, hints, requested);
    visible.sort((a, b) => (timings.get(b.url)?.startTime || 0) - (timings.get(a.url)?.startTime || 0));
    const bytes = resources.reduce((sum, item) => sum + (item.transferSize || 0), nav?.transferSize || 0);
    const reused = new Set(visible.filter(item => requested.has(item.url)).map(item => item.url)).size;
    await browser.runtime.sendMessage({op: "loaded", page, connections, preloads: requested.size,
      reused, visible, visibleMs, bytes, rendu, hidden: Number(firstHidden !== Infinity),
      ttfb: Math.round(nav?.responseStart || 0),
      dns: duration(nav?.domainLookupEnd, nav?.domainLookupStart),
      connect: duration(nav?.connectEnd, nav?.connectStart),
      wait: duration(nav?.responseStart, nav?.requestStart),
      unknown: resources.filter(item => !item.transferSize).length,
      load: Math.round(nav?.loadEventEnd || 0),
      paint: fcp,
      total: resources.length});
  }
  const later = () => setTimeout(() => report().catch(() => {}), 120);
  if (document.readyState === "complete") later();
  else addEventListener("load", later, {once: true});
})().catch(() => {});
