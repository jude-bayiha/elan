"use strict";

// Resource names are used only for classification within the document.
// Reports contain fixed keys and integers even when Firefox hides
// entries or navigation is interrupted.
const ElanRender = (() => {
  const types = {style: "css", script: "js", font: "polices", image: "images"};
  const groups = ["css", "js", "polices", "images", "donnees", "autres"];

  function classify(entry, hints) {
    const kind = entry.initiatorType;
    if (["fetch", "xmlhttprequest", "beacon"].includes(kind)) return "donnees";
    if (kind === "script") return "js";
    if (kind === "img" || kind === "image") return "images";
    if (kind === "font") return "polices";
    const known = hints.get(entry.name);
    if (known && Object.hasOwn(types, known)) return types[known];
    const mime = (entry.contentType || "").split(";")[0].trim().toLowerCase();
    const path = entry.name.split(/[?#]/, 1)[0].toLowerCase();
    if (mime.startsWith("font/") || /\.(woff2?|ttf|otf)$/.test(path)) return "polices";
    if (mime === "text/css" || path.endsWith(".css")) return "css";
    if (/\/(java|ecma)script$/.test(mime) || /\.m?js$/.test(path)) return "js";
    if (mime.startsWith("image/") || /\.(avif|webp|png|jpe?g|svg|gif|ico)$/.test(path)) return "images";
    return "autres";
  }

  // Measure the union of intervals clipped at first paint.
  // Transfer time may include queueing, connection setup and server wait.
  function union(intervals) {
    let end = 0, total = 0;
    for (const [a, b] of intervals.sort((x, y) => x[0] - y[0])) {
      total += Math.max(0, b - Math.max(a, end));
      end = Math.max(end, b);
    }
    return Math.round(total);
  }

  function measure(entries, nav, paint, lcp, truncated, hints, requests) {
    const families = {}, intervals = {};
    for (const type of groups) {
      families[type] = {nombre: 0, avant: 0, actif_ms: 0, fin_ms: 0, octets: 0, inconnues: 0, anticipes: 0};
      intervals[type] = [];
    }
    for (const entry of entries) {
      const family = classify(entry, hints);
      const row = families[family];
      row.nombre++;
      row.octets += entry.transferSize || 0;
      if (!entry.transferSize) row.inconnues++;
      const end = entry.responseEnd || entry.startTime + entry.duration;
      row.fin_ms = Math.max(row.fin_ms, Math.round(end));
      if (paint && entry.startTime < paint) {
        row.avant++;
        intervals[family].push([entry.startTime, Math.min(paint, end)]);
      }
    }
    for (const type of groups) families[type].actif_ms = union(intervals[type]);
    for (const as of requests.values()) families[types[as]].anticipes++;
    return {html_ms: nav?.responseStart ? Math.max(0, Math.round(nav.responseEnd - nav.responseStart)) : 0,
      html_octets: nav?.transferSize || 0, interactif_ms: Math.round(nav?.domInteractive || 0),
      dom_ms: Math.round(nav?.domContentLoadedEventEnd || 0), lcp_ms: Math.round(lcp),
      tronque: Number(truncated), familles: families};
  }

  function navigation(nav) {
    const elapsed = (end, start) => end > start ? Math.round(end - start) : 0;
    const dns = elapsed(nav?.domainLookupEnd, nav?.domainLookupStart);
    const connect = elapsed(nav?.connectEnd, nav?.connectStart);
    const ttfb = Math.round(nav?.responseStart || 0);
    const measured = nav?.requestStart > 0 && nav.responseStart >= nav.requestStart;
    const before = measured ? Math.round(nav.requestStart) : 0;
    const redirects = measured ? Math.min(before, elapsed(nav.redirectEnd, nav.redirectStart)) : 0;
    // TLS is a subset of connection setup. The residual can also include
    // cache, service worker, scheduling and timestamp rounding.
    const tls = measured && nav.secureConnectionStart > 0 ?
      Math.min(connect, elapsed(nav.connectEnd, nav.secureConnectionStart)) : 0;
    return {ttfb, dns, connect, wait: measured ? ttfb - before : 0, navigation: {
      mesuree: Number(measured), avant_requete_ms: before, redirections_ms: redirects,
      redirections: measured ? nav.redirectCount || 0 : 0, tls_ms: tls,
      autre_ms: Math.max(0, before - redirects - dns - connect)}};
  }
  return {measure, classify, union, navigation};
})();
