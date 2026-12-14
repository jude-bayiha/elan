"use strict";

// La messagerie native reçoit les bornes, les métadonnées de version et des
// mesures structurées. Les URL et les en-têtes de requête restent dans Firefox.
const host = browser.runtime.connectNative("io.elan.navigation");
let serial = 0, connected = false, enabled = true;
let control = false, logging = true, saved = null;
try { logging = localStorage.getItem("journal") !== "off"; } catch (_) {}
const answers = new Map(), pending = new Map(), tabs = new Map();
const starts = new Map();
const cooldown = new Map();
const blocked = key => (cooldown.get(key) || 0) > Date.now();
const critical = new Map();
const scheduler = new ImageScheduler({blocked, documentBusy() {
  const now = performance.now();
  for (const item of critical.values()) {
    if (item.html && !item.stats.hidden && now < item.until) return true;
  }
  return false;
}});
const waiting = [];
const preloadBudget = 384 * 1024;
let starting = true;
const http = ["https://*/*", "http://*/*"];
const dependencies = {urls: http, types: ["stylesheet", "font", "script"]};
const scope = {urls: http, types: ["image", ...dependencies.types]};

function ask(message) {
  return new Promise(resolve => {
    const id = ++serial;
    const timer = setTimeout(() => finish(null), message.op === "ping" ? 4000 : 1000);
    function finish(value) {
      clearTimeout(timer);
      answers.delete(id);
      resolve(value);
    }
    answers.set(id, finish);
    try { host.postMessage({...message, id}); } catch (_) { finish(null); }
  });
}
host.onMessage.addListener(({id, value}) => answers.get(id)?.(value));
host.onDisconnect.addListener(() => {
  connected = false;
  for (const finish of [...answers.values()]) finish(null);
  scheduler.cancel(null, "moteur");
});
function record(event) {
  if (!enabled || !logging) return;
  if (starting) {
    if (waiting.length < 64) waiting.push(event);
    return;
  }
  if (!connected) return;
  // L'affichage d'une page n'attend jamais l'écriture sur disque.
  ask({op: "journal", event}).then(ok => { saved = ok === true; });
}
const ready = ask({op: "ping"}).then(ok => {
  starting = false;
  connected = ok === true;
  record({type: "demarrage"});
  for (const event of waiting.splice(0)) record(event);
});

function fresh(observed = false) {
  return {page: crypto.randomUUID().replaceAll("-", ""), exclusions: {}, logged: false, observed,
    queued: 0, resumed: 0, renderWaits: 0, prioritized: 0, served: 0, critical: 0, hidden: false, saveData: false,
    icons: 0, examined: 0, eligible: 0, added: 0, secondary: {}, external: 0, connections: 0, reused: 0, slowdowns: 0,
    split: 0, extra: 0, bytes: 0, fallback: 0, preloads: 0, total: 0, load: 0, paint: 0};
}
function state(id) {
  if (!tabs.has(id)) tabs.set(id, {stats: fresh(), key: "", learned: [], candidates: [], fonts: new Set(),
    site: "", origins: [], expires: 0});
  return tabs.get(id);
}
function forgetHints(tab) {
  clearTimeout(tab.expiry);
  tab.origins = [];
  tab.learned = [];
  tab.fonts.clear();
  tab.candidates = [];
  tab.site = tab.key = "";
  tab.expires = 0;
}
function badge(tabId, label) {
  browser.browserAction.setBadgeText({tabId, text: label}).catch(() => {});
}
browser.browserAction.setBadgeBackgroundColor({color: "#006c66"});
function leavePage(id) {
  scheduler.cancel(id, "navigation");
  for (const [request, item] of critical) if (item.tabId === id) critical.delete(request);
  clearTimeout(tabs.get(id)?.layoutTimer);
}
browser.tabs.onRemoved.addListener(id => {
  leavePage(id);
  starts.get(id)?.(null);
  if (tabs.has(id)) forgetHints(tabs.get(id));
  tabs.delete(id);
});

function mapHeaders(list) {
  const out = Object.create(null);
  for (const {name, value} of list || []) {
    const key = name.toLowerCase();
    out[key] = key in out ? out[key] + ", " + value : value || "";
  }
  return out;
}

browser.webRequest.onBeforeRequest.addListener(d => {
  if (!enabled || d.tabId < 0 || d.incognito) return;
  leavePage(d.tabId);
  const tab = state(d.tabId);
  tab.layoutTimer = null;
  tab.stats = fresh(true);
  critical.set(d.requestId, {stats: tab.stats, tabId: d.tabId,
    html: true, until: performance.now() + 1800});
  tab.candidates = [];
  // Ne pas retenir les adresses d'une page interrompue ou jamais terminée.
  clearTimeout(tab.expiry);
  tab.expiry = setTimeout(() => forgetHints(tab), 600000);
  starts.get(d.tabId)?.(tab);
  badge(d.tabId, control ? "T" : "");
}, {urls: http, types: ["main_frame"]});

// Firefox peut remettre document_start avant l'événement réseau non bloquant.
// Une navigation ne peut servir qu'à un document, même lors d'un rechargement.
function startPage(id, url, msg) {
  function claim(tab) {
    if (!tab?.stats.observed || tab.stats.claimed) return null;
    tab.stats.claimed = true;
    tab.stats.hidden = msg.hidden;
    tab.stats.saveData = msg.saveData;
    const key = url.search ? "" : url.origin + url.pathname;
    const sameSite = tab.site === url.origin && Date.now() < tab.expires;
    if (!sameSite || !key || tab.key !== key) {
      tab.learned = [];
      tab.fonts.clear();
    }
    if (!sameSite) tab.origins = [];
    tab.key = key;
    tab.site = url.origin;
    const predict = !control && !msg.hidden && !msg.saveData;
    return {page: tab.stats.page, measureOnly: control, previous: predict ? tab.learned : [],
      origins: predict ? tab.origins : []};
  }
  const current = claim(tabs.get(id));
  if (current) return Promise.resolve(current);
  starts.get(id)?.(null);
  return new Promise(resolve => {
    const timer = setTimeout(() => finish(null), 500);
    function finish(tab) {
      clearTimeout(timer);
      starts.delete(id);
      resolve(claim(tab));
    }
    starts.set(id, finish);
  });
}

function skip(stats, reason) {
  if (stats && !stats.logged) stats.exclusions[reason] = (stats.exclusions[reason] || 0) + 1;
}

// Le HTML, les scripts, le CSS et les polices continuent sans filtre de contenu.
const renderScope = {urls: http, types: ["main_frame", ...dependencies.types]};
browser.webRequest.onResponseStarted.addListener(d => {
  const item = critical.get(d.requestId);
  if (item?.html) item.firstByte = d.timeStamp;
}, {urls: http, types: ["main_frame"]});

function finishCritical(d) {
  const item = critical.get(d.requestId);
  if (!item) return;
  critical.delete(d.requestId);
  if (item.html && item.firstByte && !d.error && !d.redirectUrl) {
    // Les bornes de Navigation Timing peuvent coïncider même pour un
    // document diffusé par morceaux. Garder une mesure réseau de secours.
    item.stats.documentMs = Math.max(0, Math.round(d.timeStamp - item.firstByte));
  }
  if (!item.html) item.stats.critical--;
  scheduler.wake();
}
browser.webRequest.onBeforeRequest.addListener(d => {
  const stats = tabs.get(d.tabId)?.stats;
  if (!enabled || control || d.incognito || d.frameId !== 0 || !stats?.observed || stats.logged ||
      critical.has(d.requestId)) return;
  stats.critical++;
  critical.set(d.requestId, {stats, tabId: d.tabId});
}, dependencies);
browser.webRequest.onCompleted.addListener(finishCritical, renderScope);
browser.webRequest.onErrorOccurred.addListener(finishCritical, renderScope);
browser.webRequest.onBeforeRedirect.addListener(finishCritical, renderScope);

// Lire la géométrie uniquement pour les requêtes déjà admises. Une réponse
// tardive d'un ancien document ne peut ni lancer ni modifier un transfert.
function updateLayout(id, delay = 28) {
  const tab = tabs.get(id);
  if (!tab || (tab.layoutTimer != null && !tab.refreshing)) return;
  clearTimeout(tab.layoutTimer);
  tab.refreshing = delay > 28;
  const stats = tab.stats;
  tab.layoutTimer = setTimeout(() => {
    tab.layoutTimer = null;
    const jobs = scheduler.forTab(id).filter(j => !j.slots);
    if (!jobs.length || tab.stats !== stats) return;
    const urls = jobs.map(j => j.url);
    browser.tabs.sendMessage(id, {op: "layout", page: stats.page, urls}, {frameId: 0})
      .then(result => {
        if (!result || tab.stats !== stats || result.page !== stats.page) return;
        stats.hidden = result.hidden;
        stats.saveData = result.saveData;
        jobs.forEach((j, i) => { if (!j.slots) j.rank = result.ranks[i]; });
        scheduler.wake();
      }).catch(() => {});
    // Réévaluer les priorités pendant la file, y compris après défilement.
    updateLayout(id, 240);
  }, delay);
}

// Un seul motif principal par requête. Conserver séparément les autres
// obstacles détectés à la même étape, sans analyser les réponses privées.
function exclude(stats, reasons) {
  if (!stats || stats.logged) return;
  skip(stats, reasons[0]);
  for (const reason of reasons.slice(1)) stats.secondary[reason] = (stats.secondary[reason] || 0) + 1;
}

browser.webRequest.onBeforeSendHeaders.addListener(d => {
  pending.delete(d.requestId);
  if (!enabled || control || d.tabId < 0 || d.incognito || d.frameId !== 0 || d.method !== "GET") return;
  const stats = tabs.get(d.tabId)?.stats;
  if (!stats?.observed) return;
  const image = d.type === "image" ? stats : null;
  const u = new URL(d.url);
  // Firefox peut demander sa propre icône plusieurs fois par navigation.
  if (image && u.pathname === "/favicon.ico") {
    if (!stats.logged) stats.icons++;
    return;
  }
  if (image && !stats.logged) stats.examined++;
  if (!d.documentUrl) return skip(image, "origine_absente");
  const source = new URL(d.documentUrl);
  const external = u.origin !== source.origin;
  if (external && image && !stats.logged) stats.external++;
  const {reasons, refresh, extendedQuery, accept} = ElanPolicy.request(u, external, !!image, d.requestHeaders);
  if (external && (u.protocol !== "https:" || source.protocol !== "https:")) reasons.push("origine_http");
  if (refresh && u.protocol !== "https:") reasons.push("condition_http");
  if (reasons.length) return exclude(image, reasons);
  pending.set(d.requestId, {url: d.url, site: source.origin, stats, external, refresh, extendedQuery, accept});
}, scope, ["requestHeaders"]);

function forget(d, reason) {
  if (d.type === "image") skip(pending.get(d.requestId)?.stats, reason);
  pending.delete(d.requestId);
}
browser.webRequest.onCompleted.addListener(d => forget(d, d.fromCache ? "cache" : "statut"), scope);
browser.webRequest.onErrorOccurred.addListener(d => forget(d, "reseau"), scope);
browser.webRequest.onBeforeRedirect.addListener(d => forget(d, "redirection"), scope);

function inspectResponse(d) {
  const original = pending.get(d.requestId);
  pending.delete(d.requestId);
  const tab = tabs.get(d.tabId);
  if (!enabled || control || !original || original.url !== d.url || original.stats !== tab?.stats) return;
  const stats = d.type === "image" ? tab.stats : null;
  if (d.fromCache) return skip(stats, "cache");
  if (d.statusCode === 304) return skip(stats, "cache_valide");
  if (d.statusCode >= 300 && d.statusCode < 400) return skip(stats, "redirection");
  if (d.statusCode !== 200) return skip(stats, "statut");
  const h = mapHeaders(d.responseHeaders);
  const policy = ElanPolicy.cache(h);
  if (policy) return skip(stats, policy);
  const varies = ElanPolicy.varies(h);
  const explicit = ElanPolicy.explicit(h);
  const expanded = original.extendedQuery || original.refresh || varies;
  if (expanded && !explicit) return skip(stats, "public_absent");
  if (varies && !original.accept) return skip(stats, "accept_incompatible");
  const mime = (h["content-type"] || "").split(";")[0].trim().toLowerCase();
  const image = d.type === "image" && /^image\/(jpeg|png|webp|avif|gif)$/.test(mime);
  const css = d.type === "stylesheet" && mime === "text/css";
  const script = d.type === "script" && /^(text|application)\/(java|ecma)script$/.test(mime);
  const font = d.type === "font" && /^font\/(woff2?|ttf|otf)$/.test(mime);
  const total = Number(h["content-length"]);
  const external = original.external;
  if ((script || font) && (!external || !explicit || original.refresh ||
      ElanPolicy.sharing(h) || total > preloadBudget || h["content-range"])) return;
  const sharing = external && ElanPolicy.sharing(h);
  const share = !sharing;
  if (!original.refresh && (css || image || font || script) && Number.isSafeInteger(total) && total > 0 && !tab.stats.logged && tab.candidates.length < 64) {
    // Sans partage explicite, seule l'origine d'une ressource publique déjà
    // affichée pourra être préconnectée. Aucune seconde requête HTTP.
    tab.candidates.push({url: d.url, external, share, explicit, total, as: css ? "style" : font ? "font" : script ? "script" : "image"});
  }
  if (!image) return skip(stats, "format");
  const reasons = ElanPolicy.segmentation(total, h);
  if (sharing) reasons.unshift(sharing);
  const medium = total < 1048576;
  if (medium && total >= 524288 && !explicit) reasons.push("public_absent");
  if (reasons.length) return exclude(stats, reasons);
  const added = expanded || medium;
  if (!stats.logged) {
    stats.eligible++;
    if (added) stats.added++;
  }
  if (!connected) return skip(stats, "moteur");
  if (stats.saveData) return skip(stats, "economie");
  if (!scheduler.available(d.tabId)) return skip(stats, "file_pleine");
  const key = original.site + " " + new URL(d.url).origin;
  if (blocked(key)) return skip(stats, "attente");
  accelerate(d, stats, total, h.etag, external, key, mime, added, varies ? original.accept : "");
}
browser.webRequest.onHeadersReceived.addListener(inspectResponse, dependencies, ["responseHeaders"]);
browser.webRequest.onHeadersReceived.addListener(d => inspectResponse(d), {urls: http, types: ["image"]},
  ["blocking", "responseHeaders"]);

// Le flux original continue de s’afficher. On ne complète sa fin que si toutes les
// plages sont déjà arrivées, vérifiées et de la même version. Sinon Firefox poursuit.
function accelerate(d, stats, total, etag, external, key, mime, added, accept) {
  let filter;
  try { filter = browser.webRequest.filterResponseData(d.requestId); }
  catch (_) { return skip(stats, "filtre"); }
  const abort = new AbortController();
  const started = performance.now();
  let requests = 0, read = 0, inserted = 0, offset = 0, baseline = 0;
  let cursor = 0, tail = null, ended = false;
  let timer = setTimeout(() => fallback("delai"), 30000);
  const job = {tabId: d.tabId, url: d.url, stats, total, key, since: started, position: 0,
    cancel: fallback,
    start() {
      offset = cursor;
      baseline = cursor / Math.max(1, performance.now() - started);
      clearTimeout(timer);
      timer = setTimeout(() => fallback("delai"), 30000);
      requestTail().catch(() => fallback("reseau"));
    }};
  scheduler.add(job);
  updateLayout(d.tabId);

  function rest(ms) {
    if (cooldown.size >= 80) cooldown.delete(cooldown.keys().next().value);
    cooldown.set(key, Date.now() + ms);
  }
  function end(issue) {
    ended = true;
    clearTimeout(timer);
    abort.abort();
    const cancelled = issue === "navigation" || issue === "pause";
    if (cancelled || (!job.slots && issue !== "rapide")) {
      scheduler.remove(job);
      if (!cancelled) skip(stats, issue === "original" ? "file_avancee" : issue);
      return;
    }
    const duration = performance.now() - started;
    // Comparer au débit du début de cette réponse. C'est un indice pour
    // modérer les prochains essais, jamais une mesure du temps gagné.
    const slow = issue === "assemble" &&
      (total / Math.max(duration, 1) < baseline * 1.12 || read - inserted > total * 0.15);
    if (slow) {
      stats.slowdowns++;
      rest(5 * 60 * 1000);
    }
    scheduler.remove(job, slow);
    if (issue !== "assemble" && issue !== "rapide") stats.fallback++;
    if (!control) record({type: "image", page: stats.page, issue,
      attente_rendu: Number(!!job.renderWait), nouvelle_admission: Number(added), file_ms: job.wait || 0, prioritaire: Number(!!job.priority),
      externe: Number(external), temporisation: Number(slow), sonde_octets: offset,
      duree_ms: Math.round(duration), requetes: requests,
      octets_attendus: total, octets_initiaux: cursor - inserted,
      octets_lus: read, octets_inseres: inserted});
  }
  function fallback(issue) {
    if (ended) return;
    end(issue);
    if (job.slots && enabled && !control && !["navigation", "pause"].includes(issue)) rest(120000);
    // Firefox ne permet pas disconnect() avant onstart. En cas d'annulation
    // précoce, lui rendre la main dès que le filtre est initialisé.
    function release() {
      try { filter.disconnect(); } catch (_) { /* Déjà terminé. */ }
    }
    if (filter.status === "uninitialized") filter.onstart = release;
    else release();
  }
  function splice() {
    if (ended || !tail || cursor < tail[0].start) return;
    if (cursor >= total) return fallback("original");
    try {
      for (const part of tail) {
        if (cursor < part.stop) {
          filter.write(part.data.slice(cursor - part.start));
          inserted += part.stop - cursor;
          cursor = part.stop;
        }
      }
      filter.close();
      stats.split++;
      if (tabs.get(d.tabId)?.stats === stats) badge(d.tabId, String(stats.split));
      end("assemble");
    } catch (_) {
      fallback("filtre");
    }
  }
  filter.ondata = event => {
    if (ended) return;
    try { filter.write(event.data); }
    catch (_) { return fallback("filtre"); }
    cursor += event.data.byteLength;
    job.position = cursor;
    if (!offset) {
      const elapsed = performance.now() - started;
      if (cursor > total / 4) return fallback(job.queued ? "file_avancee" : "rapide");
      if (elapsed < 96 || cursor < 32768) return;
      // Pour une taille intermédiaire, attendre 160 ms et ne réserver de
      // plage que si la durée projetée du flux initial atteint 1,2 seconde.
      if (total < 1048576) {
        if (elapsed < 160) return;
        if (total * elapsed < cursor * 1200) return fallback("rapide");
      }
      scheduler.ready(job);
      return;
    }
    if (cursor >= total * 0.9 && !tail) fallback("original");
    else splice();
  };
  filter.onstop = () => {
    if (!ended) {
      end("original");
      filter.close();
    }
  };
  filter.onerror = () => fallback("filtre");
  async function requestTail() {
    const slots = job.slots;
    const plan = await ask({op: "plan", total, etag, offset, slots});
    if (!Array.isArray(plan) || !plan.length || plan.length > slots || ended || !enabled || control) return fallback("plan");
    if (cursor >= plan[0].start) return fallback("original");
    const chunks = await Promise.all(plan.map(async part => {
      stats.extra++;
      requests++;
      const response = await fetch(d.url, {
        headers: accept ? {...part.headers, Accept: accept} : part.headers, credentials: "omit", redirect: "error", cache: "no-store",
        referrerPolicy: "no-referrer", signal: abort.signal
      });
      const size = part.stop - part.start;
      if (response.status !== 206) return fallback("statut");
      const headers = Object.fromEntries(response.headers);
      if (external && ElanPolicy.sharing(headers)) return fallback("partage");
      if (ElanPolicy.cache(headers, true) || (ElanPolicy.varies(headers) && !accept) ||
          (headers["content-type"] || "").split(";")[0].trim().toLowerCase() !== mime) {
        return fallback("representation");
      }
      if (response.headers.get("etag") !== etag) return fallback("version");
      if (Number(response.headers.get("content-length")) !== size ||
          ![null, "identity"].includes(response.headers.get("content-encoding")) ||
          response.headers.get("content-range") !== `bytes ${part.start}-${part.stop - 1}/${total}`) {
        return fallback("plage");
      }
      // Compter aussi les fragments déjà lus lors d'une annulation ou d'un repli.
      const data = new ArrayBuffer(size), bytes = new Uint8Array(data);
      const reader = response.body.getReader();
      let offset = 0;
      while (true) {
        const {done, value} = await reader.read();
        if (ended) return;
        if (done) break;
        read += value.byteLength;
        if (offset + value.byteLength > size) return fallback("plage");
        bytes.set(value, offset);
        offset += value.byteLength;
      }
      if (offset !== size) return fallback("plage");
      return {...part, data, meta: {status: response.status, length: data.byteLength, headers: {
        "ETag": response.headers.get("etag"), "Content-Length": response.headers.get("content-length"),
        "Content-Range": response.headers.get("content-range")
      }}};
    }));
    if (ended) return;
    const ok = await ask({op: "verify", total, etag, offset, slots, results: chunks.map(p => p.meta)});
    if (!ok || !enabled || control || ended) return fallback("verification");
    tail = chunks;
    splice();
  }
}

function learn(tab, visible) {
  const appeared = new Map(visible.map(node => [node.url, node]));
  const origins = new Map();
  const files = new Map();
  const oversized = [];
  let budget = preloadBudget;
  // Donner la priorité aux ressources découvertes tardivement par le navigateur.
  const byURL = new Map(tab.candidates.map(item => [item.url, item]));
  const rank = {style: 0, font: 1, script: 2, image: 3};
  const selected = new Set(), fonts = new Set();
  const ordered = [...appeared.values()].sort((a, b) => rank[a.as] - rank[b.as]);
  for (const node of ordered) {
    const item = byURL.get(node.url);
    if (!item || node.as !== item.as) continue;
    const origin = new URL(item.url).origin;
    if (item.external && origins.size < 2 && !origins.has(origin)) {
      origins.set(origin, {origin, anonymous: node.anonymous});
    }
    if (!tab.key || !node.late || files.size === 3 || !item.share ||
        (item.external && !node.anonymous) ||
        (item.url.includes("?") && !(item.external && node.anonymous && item.explicit))) continue;
    // Firefox sait réutiliser une police en mémoire sans requête HTTP.
    // Une seconde visite doit confirmer qu'elle a vraiment été redemandée.
    if (item.as === "font") {
      if (fonts.size < 4) fonts.add(item.url);
      if (!tab.fonts.has(item.url)) continue;
    }
    if (["script", "font"].includes(item.as) && selected.has(item.as)) continue;
    if (item.total > budget) {
      oversized.push(item.total);
      continue;
    }
    files.set(item.url, {url: item.url, as: item.as, anonymous: node.anonymous});
    selected.add(item.as);
    budget -= item.total;
  }
  tab.fonts = fonts;
  tab.origins = [...origins.values()];
  tab.learned = [...files.values()];
  tab.expires = Date.now() + 600000;
  clearTimeout(tab.expiry);
  tab.expiry = setTimeout(() => forgetHints(tab), 600000);
  tab.candidates = [];
  // Simuler le double du budget sans envoyer de requête supplémentaire. Les
  // fichiers réellement prioritaires et le plafond de trois restent inchangés.
  let remaining = budget + preloadBudget, additional = 0;
  for (const size of oversized) {
    if (additional + files.size >= 3) break;
    if (size <= remaining) {
      remaining -= size;
      additional++;
    }
  }
  return {octets_retenus: preloadBudget - budget, hors_budget: oversized.length,
    octets_hors_budget: oversized.reduce((acc, size) => Math.min(Number.MAX_SAFE_INTEGER, acc + size), 0),
    supplement_768: additional};
}

function changeMode(op, ids) {
  if (op === "toggle") enabled = !enabled;
  else control = !control;
  scheduler.cancel(null, "pause");
  critical.clear();
  pending.clear();
  for (const finish of starts.values()) finish(null);
  waiting.length = 0;
  cooldown.clear();
  for (const tab of tabs.values()) {
    clearTimeout(tab.layoutTimer);
    forgetHints(tab);
  }
  tabs.clear();
  for (const id of ids) badge(id, !enabled ? "off" : control ? "T" : "");
}
function snapshot(id) {
  const jobs = scheduler.forTab(id);
  return {enabled, connected, control, logging, saved, ...(tabs.get(id)?.stats || fresh()),
    running: jobs.filter(j => j.slots).length, waiting: jobs.filter(j => !j.slots && j.queued).length};
}
browser.runtime.onMessage.addListener((msg, sender) => {
  if (sender.url === browser.runtime.getURL("popup.html")) {
    if (msg.op === "toggle" || msg.op === "control") changeMode(msg.op, msg.ids);
    if (msg.op === "bilan") return ask({op: "bilan"});
    if (msg.op === "logging") {
      logging = !logging;
      waiting.length = 0;
      saved = null;
      try { localStorage.setItem("journal", logging ? "on" : "off"); } catch (_) {}
      if (logging) record({type: "demarrage"});
    }
    return Promise.resolve(snapshot(msg.tab));
  }
  if (!sender.tab || sender.frameId !== 0 || sender.tab.incognito || !enabled) return;
  const url = new URL(sender.url);
  if (!["http:", "https:"].includes(url.protocol)) return;
  // Une extension chargée à chaud reçoit aussi les anciens documents. Seules
  // les navigations vues depuis leur requête principale sont interprétables.
  if (msg.op === "start") {
    if (msg.navigation < performance.timeOrigin) return;
    return startPage(sender.tab.id, url, msg);
  }
  const tab = tabs.get(sender.tab.id);
  if (!tab?.stats.observed) return;
  if (msg.op === "loaded" && !tab.stats.logged && tab.stats.page === msg.page) {
    const {paint, load, total, preloads, bytes, ttfb, unknown, rendu} = msg;
    if (!rendu.html_ms && tab.stats.documentMs) rendu.html_ms = tab.stats.documentMs;
    tab.stats.logged = true;
    Object.assign(tab.stats, {rendu, paint, load, total, preloads, bytes, ttfb, visibleMs: msg.visibleMs,
      connections: msg.connections, reused: msg.reused});
    const budget = {octets_retenus: 0, hors_budget: 0, octets_hors_budget: 0, supplement_768: 0};
    if (!control && !msg.hidden) Object.assign(budget, learn(tab, msg.visible));
    else forgetHints(tab);
    record({type: "page", page: msg.page, mode: control ? "temoin" : "actif",
      rendu, attentes_rendu: tab.stats.renderWaits, mises_en_file: tab.stats.queued, reprises: tab.stats.resumed,
      prioritaires: tab.stats.prioritized, images_visibles_ms: msg.visibleMs,
      ttfb_ms: ttfb, fcp_ms: paint, charge_ms: load, ressources: total,
      octets_visibles: bytes, tailles_nulles: unknown, prechargements: preloads,
      icones: tab.stats.icons, images_examinees: tab.stats.examined, admissibles: tab.stats.eligible,
      nouvelles_admissions: tab.stats.added, motifs_secondaires: tab.stats.secondary,
      exclusions: tab.stats.exclusions, images_externes: tab.stats.external,
      preconnexions: msg.connections, retrouves: msg.reused, onglet_masque: msg.hidden,
      dns_ms: msg.dns, connexion_ms: msg.connect, attente_ms: msg.wait, ...budget});
    return Promise.resolve(true);
  }
});
