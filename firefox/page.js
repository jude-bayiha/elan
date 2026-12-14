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
  const requested = new Set();
  let connections = 0;
  function begin() {
    if (!document.head) return false;
    if (firstHidden !== Infinity || navigator.connection?.saveData) return true;
    const seen = new Set(Array.from(document.querySelectorAll("link[href],img[src]"),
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
      if (item.as === "style") link.fetchPriority = "high";
      if (item.anonymous) link.crossOrigin = "anonymous";
      link.href = item.url;
      document.head.append(link);
      requested.add(item.url);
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
    const resources = performance.getEntriesByType("resource");
    const collect = !start.measureOnly && firstHidden === Infinity && !navigator.connection?.saveData;
    const timings = new Map(resources.map(item => [item.name, item]));
    const visible = [];
    const nodes = firstHidden === Infinity ? document.querySelectorAll('link[rel~="stylesheet"],img') : [];
    let examined = 0, visibleMs = 0;
    for (const node of nodes) {
      if (++examined > 160) break;
      const image = node.tagName === "IMG";
      const url = node.href || node.currentSrc || node.src;
      if (image) {
        if (!node.naturalWidth || !inView(node)) continue;
        visibleMs = Math.max(visibleMs, completed.get(node) || 0);
        if (node.loading === "lazy" || node.srcset || node.closest("picture")) continue;
      } else if (node.media && !matchMedia(node.media).matches) continue;
      if (!collect || visible.length >= 48 || node.integrity || node.crossOrigin === "use-credentials" || node.disabled) continue;
      if (!url || url.length > 4096 || !/^https?:/.test(url)) continue;
      if (url.includes("?")) {
        const u = new URL(url);
        if (u.protocol !== "https:" || u.origin === location.origin || u.username || u.password ||
            u.hash || node.crossOrigin !== "anonymous" || ElanPolicy.query(u.search, image)) continue;
      }
      // Le parseur trouve déjà les premiers fichiers. Ne pas concurrencer leur
      // transfert, et conserver un préchargement utile qui a avancé la requête.
      const late = requested.has(url) || timings.get(url)?.startTime >= (nav?.responseStart || 0) + 80;
      visible.push({url, late, as: image ? "image" : "style", anonymous: node.crossOrigin === "anonymous"});
    }
    visible.sort((a, b) => (timings.get(b.url)?.startTime || 0) - (timings.get(a.url)?.startTime || 0));
    const bytes = resources.reduce((sum, item) => sum + (item.transferSize || 0), nav?.transferSize || 0);
    const reused = new Set(visible.filter(item => requested.has(item.url)).map(item => item.url)).size;
    await browser.runtime.sendMessage({op: "loaded", page, connections, preloads: requested.size,
      reused, visible, visibleMs, bytes, hidden: Number(firstHidden !== Infinity),
      ttfb: Math.round(nav?.responseStart || 0),
      dns: duration(nav?.domainLookupEnd, nav?.domainLookupStart),
      connect: duration(nav?.connectEnd, nav?.connectStart),
      wait: duration(nav?.responseStart, nav?.requestStart),
      unknown: resources.filter(item => !item.transferSize).length,
      load: Math.round(nav?.loadEventEnd || 0),
      paint: paint && paint.startTime < firstHidden ? Math.round(paint.startTime) : 0,
      total: resources.length});
  }
  const later = () => setTimeout(() => report().catch(() => {}), 120);
  if (document.readyState === "complete") later();
  else addEventListener("load", later, {once: true});
})().catch(() => {});
