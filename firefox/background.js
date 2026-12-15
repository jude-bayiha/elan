"use strict";

// Native messaging receives boundaries, version metadata and structured
// measurements. URLs and request headers stay in Firefox.
const host = browser.runtime.connectNative("io.elan.navigation");
let serial = 0, connected = false, enabled = true;
let control = false, logging = true, saved = null;
// A fresh background process never learns or predicts the next visit.
let hints = false;
let orderGranted = false;
try { logging = localStorage.getItem("journal") !== "off"; } catch (_) {}
const answers = new Map(), pending = new Map(), tabs = new Map();
const starts = new Map();
const cooldown = new Map();
const blocked = key => (cooldown.get(key) || 0) > Date.now();
const critical = new Map();
const scheduler = new ImageScheduler({blocked, busyView() {
  // Defer only new ranges. The original stream and active ranges keep
  // progressing even during repeated transitions.
  const now = performance.now();
  for (const tab of tabs.values()) {
    if (!tab.view) continue;
    const age = now - tab.view.since;
    if (age < 900 && (age < 100 || inFlight(tab))) return tab.view;
  }
  return null;
}, documentBusy() {
  const now = performance.now();
  for (const tab of tabs.values()) if (tab.navigatingUntil > now) return true;
  for (const item of critical.values()) {
    if (item.html && !item.stats.hidden && now < item.until) return true;
  }
  return false;
}});
const waiting = [];
let starting = true;
const http = ["https://*/*", "http://*/*"];
const dependencies = {urls: http, types: ["stylesheet", "font", "script"]};
const dynamic = {urls: http, types: [...dependencies.types, "xmlhttprequest"]};
// Firefox labels candidates it chose from picture/srcset as imageset.
// Only the actual request goes through routing and eligibility checks.
const scope = {urls: http, types: ["image", "imageset"]};
const dispatch = new ImageDispatch({layout(tab, urls) {
  return browser.tabs.sendMessage(tab.id, {op: "dispatch", page: tab.page, urls}, {frameId: 0});
}});

function orderOriginals(d) {
  if (!enabled || !orderGranted || control || !connected || d.incognito || d.tabId < 0 ||
      d.frameId !== 0 || d.method !== "GET" || !d.documentUrl || d.fromCache) return;
  const tab = tabs.get(d.tabId);
  if (!tab?.dispatch || tab.stats.saveData) return;
  return dispatch.admit(tab.dispatch, d.requestId, d.url);
}
// webRequest responses for a whole burst can be batched by Firefox.
// The earlier, per-channel callback lets an individual image proceed.
// Install it only with explicit permission and never supply a proxy.
function configureDispatch() {
  dispatch.releaseAll();
  browser.webRequest.onResponseStarted.removeListener(responseStarted);
  const hook = browser.proxy?.onRequest;
  if (!hook) return;
  hook.removeListener(orderOriginals);
  if (enabled && connected && !control && orderGranted) {
    hook.addListener(orderOriginals, scope);
    // Receive only the start notification, without response headers.
    browser.webRequest.onResponseStarted.addListener(responseStarted, dynamic);
  }
}
async function syncPermission() {
  const granted = await browser.permissions.contains({permissions: ["proxy"]}).catch(() => false);
  if (orderGranted !== granted) {
    orderGranted = granted;
    configureDispatch();
  }
}
browser.permissions.onAdded.addListener(syncPermission);
browser.permissions.onRemoved.addListener(syncPermission);
syncPermission();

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
  configureDispatch();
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
  // Page rendering never waits for disk writes.
  ask({op: "journal", event}).then(ok => { saved = ok === true; });
}
const ready = ask({op: "ping"}).then(ok => {
  starting = false;
  connected = ok === true;
  configureDispatch();
  record({type: "demarrage"});
  for (const event of waiting.splice(0)) record(event);
});

function fresh(observed = false) {
  return {page: crypto.randomUUID().replaceAll("-", ""), exclusions: {}, logged: false, observed,
    strategie: control ? "temoin" : orderGranted ? (hints ? "mixte" : "priorite") :
      hints ? "anticipation" : "demande",
    decisions: ElanChoices.create(), ordonnancement: ImageDispatch.counters(),
    queued: 0, resumed: 0, renderWaits: 0, prioritized: 0, served: 0, critical: 0, hidden: false, saveData: false,
    icons: 0, examined: 0, eligible: 0, added: 0, secondary: {}, external: 0, connections: 0, reused: 0, slowdowns: 0,
    split: 0, extra: 0, bytes: 0, fallback: 0, preloads: 0, total: 0, load: 0, paint: 0};
}
function state(id) {
  if (!tabs.has(id)) tabs.set(id, {stats: fresh(), key: "", learned: [], candidates: [], dependencies: [], fonts: new Set(),
    site: "", origins: [], expires: 0});
  return tabs.get(id);
}
function forgetHints(tab) {
  clearTimeout(tab.expiry);
  tab.origins = [];
  tab.learned = [];
  tab.evidence = [];
  tab.redirects?.clear();
  tab.early = [];
  tab.fonts.clear();
  tab.candidates = [];
  if (!tab.stats.logged) {
    for (const item of tab.dependencies) ElanChoices.decide(tab.stats, item, "expiration");
  }
  tab.dependencies = [];
  tab.site = tab.key = "";
  tab.expires = 0;
}
function badge(tabId, label) {
  browser.browserAction.setBadgeText({tabId, text: label}).catch(() => {});
}
browser.browserAction.setBadgeBackgroundColor({color: "#006c66"});
function leavePage(id) {
  const tab = tabs.get(id);
  if (tab?.dispatch) dispatch.releaseAll(tab.dispatch);
  tab?.rulesReady?.(false);
  tab?.finishReport?.();
  tab?.traffic?.flush();
  if (tab && !tab.stats.logged) forgetHints(tab);
  scheduler.cancel(id, "navigation");
  for (const [request, item] of critical) if (item.tabId === id) critical.delete(request);
  clearTimeout(tab?.layoutTimer);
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

// A real top-level GET has already begun. The previous document may
// still be able to prepare anonymous connections during the HTML wait.
// No hover tracking, synthetic navigations or speculative API requests.
function prepareOrigins(tab, previous, d) {
  if (control || !tab.origins.length || !previous.logged || !previous.sharePage ||
      previous.hidden || previous.saveData || !tab.key || Date.now() >= tab.expires || d.method !== "GET") return;
  const url = new URL(d.url);
  if (url.protocol !== "https:" || url.origin !== tab.site || url.search || url.username || url.password) return;
  const origins = tab.origins.filter(item => item.safe && item.anonymous).map(item => item.origin);
  if (!origins.length) return;
  const stats = tab.stats;
  browser.tabs.sendMessage(d.tabId, {op: "prepare", page: previous.page, origins}, {frameId: 0})
    .then(result => {
      if (tab.stats !== stats || stats.claimed || !Array.isArray(result?.origins) || Date.now() >= tab.expires) return;
      tab.early = origins.filter(origin => result.origins.includes(origin));
      tab.preparedAt = result.stamp;
    }).catch(() => {});
}

browser.webRequest.onBeforeRequest.addListener(d => {
  if (!enabled || d.tabId < 0 || d.incognito) return;
  leavePage(d.tabId);
  const tab = state(d.tabId);
  tab.layoutTimer = null;
  const previous = tab.stats;
  tab.stats = fresh(true);
  tab.navigatingUntil = 0;
  tab.documentRequest = d.requestId;
  const traffic = tab.traffic = new ElanTraffic.Log(tab.stats.page, control ? "temoin" : "actif",
    record, tab.stats.strategie);
  tab.dispatch = orderGranted && !control ? {id: d.tabId, page: tab.stats.page, size: 0,
    busy: () => pendingWork(tab), working: () => !!pendingWork(tab, true),
    counts: tab.stats.ordonnancement, onBatch: counts => traffic.addBatch(counts)} : null;
  tab.redirects = new Map();
  tab.redirectOverflow = false;
  tab.early = [];
  tab.preparedAt = 0;
  if (hints) prepareOrigins(tab, previous, d);
  tab.transfers = new Map();
  tab.view = null;
  tab.sequence = 0;
  critical.set(d.requestId, {stats: tab.stats, tabId: d.tabId,
    html: true, until: performance.now() + 1800});
  tab.candidates = [];
  tab.dependencies = [];
  // Discard addresses from interrupted or unfinished pages.
  clearTimeout(tab.expiry);
  if (hints) tab.expiry = setTimeout(() => forgetHints(tab), 600000);
  starts.get(d.tabId)?.(tab);
  badge(d.tabId, control ? "T" : "");
}, {urls: http, types: ["main_frame"]});

// One browser event feeds the traffic, critical resource and SPA
// counters. Avoid serializing the same script request three times.
browser.webRequest.onBeforeRequest.addListener(d => {
  if (!enabled || d.incognito || d.tabId < 0 || d.type === "main_frame") return;
  const tab = tabs.get(d.tabId);
  if (!tab?.stats.observed) return;
  tab.traffic.add(d.type);
  if (d.frameId !== 0 || !dynamic.types.includes(d.type)) return;
  // Keep transfers that straddle the first report or a router transition.
  const data = d.type === "xmlhttprequest";
  if (tab.transfers.size < 256) tab.transfers.set(d.requestId,
    {start: d.timeStamp, data, app: data || d.type === "script", style: d.type === "stylesheet", get: d.method === "GET"});
  const {stats} = tab;
  if (data || control || stats.logged || critical.has(d.requestId)) return;
  stats.critical++;
  critical.set(d.requestId, hints ? ElanChoices.begin(d, stats, tab.redirects) : {stats, tabId: d.tabId});
}, {urls: http});

function documentPolicy(d) {
  const tab = tabs.get(d.tabId);
  if (!tab || tab.documentRequest !== d.requestId || tab.stats.logged || d.statusCode !== 200 ||
      control || d.method !== "GET" || !d.responseHeaders) return;
  const h = mapHeaders(d.responseHeaders);
  tab.stats.sharePage = d.url.startsWith("https://") && !("set-cookie" in h) && !("set-cookie2" in h) &&
    !/\b(private|no-store)\b/i.test(h["cache-control"] || "") && !/\*|\b(cookie|authorization)\b/i.test(h.vary || "");
  tab.rulesReady?.();
}

// Firefox can deliver document_start before the nonblocking network event.
// Each navigation belongs to one document, even on reload.
function startPage(id, url, msg) {
  function claim(tab) {
    if (!tab?.stats.observed || tab.stats.claimed) return null;
    tab.stats.claimed = true;
    tab.stats.hidden = msg.hidden;
    tab.stats.saveData = msg.saveData;
    if (!hints || control) return {page: tab.stats.page, measureOnly: control, previous: [], origins: [],
      early: [], changed: false, preparedAt: 0, hints: false};
    const key = url.search || url.username || url.password ? "" : url.origin + url.pathname;
    // Firefox delivers nonblocking headers and document_start on
    // different queues. Wait only when a confirmed shared file could
    // actually be sent. The browser never waits for our planning step.
    if (key && key !== tab.key && !control && tab.site === url.origin && ElanPolicy.across(tab.learned).size &&
        tab.stats.sharePage === undefined && !msg.hidden && !msg.saveData) {
      const stats = tab.stats;
      return new Promise(resolve => {
        const timer = setTimeout(finish, 500);
        function finish(valid = true) {
          clearTimeout(timer);
          tab.rulesReady = null;
          resolve(valid && tab.stats === stats && tabs.get(id) === tab ? plan(tab, key) : null);
        }
        tab.rulesReady = finish;
      });
    }
    return plan(tab, key);
  }
  function plan(tab, key) {
    const sameSite = tab.site === url.origin && Date.now() < tab.expires;
    const changed = sameSite && tab.key !== key;
    const across = changed ? ElanPolicy.across(tab.learned) : null;
    const stop = !key ? "page_parametree" : Date.now() >= tab.expires ? "expiration" :
      !sameSite ? "chemin_change" : msg.hidden ? "masquee" : msg.saveData ? "economie" :
      across?.size && !tab.stats.sharePage ? (tab.stats.sharePage === false ? "page_privee" : "politique_inconnue") : null;
    if (!control) ElanChoices.proposals(tab.stats, tab.learned, stop, across);
    // Evidence is used only at learn time, when both policies have to
    // be known. A late header must not erase the preceding observation.
    tab.evidence = !key || !sameSite || control || msg.hidden || msg.saveData ? [] :
      tab.learned.filter(item => item.shareable);
    tab.changed = changed;
    if (stop || changed) tab.fonts.clear();
    const previous = stop || control ? [] : (across ? [...across] : tab.learned).map(
      ({url, as, anonymous, module, total, target}) => ({url, as, anonymous, module, total, redirected: !!target}));
    const origins = stop || control ? [] : tab.origins.filter(item => !changed || (item.safe && tab.stats.sharePage));
    const early = sameSite && !control ? tab.early : [];
    tab.learned = [];
    tab.origins = [];
    tab.early = [];
    tab.key = key;
    tab.site = url.origin;
    return {page: tab.stats.page, measureOnly: control, previous, origins, early, changed, preparedAt: tab.preparedAt,
      hints: true};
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

// HTML, scripts, CSS and fonts pass through without content filtering.
const renderScope = {urls: http, types: ["main_frame", ...dynamic.types]};
browser.webRequest.onResponseStarted.addListener(d => {
  const item = critical.get(d.requestId);
  if (item?.html) item.firstByte = item.stats.htmlStart = d.timeStamp;
}, {urls: http, types: ["main_frame"]});

function finishCritical(d) {
  if (d.type !== "main_frame") endTransfer(d);
  const item = critical.get(d.requestId);
  if (!item) return;
  critical.delete(d.requestId);
  if (item.html && item.firstByte && !d.error && !d.redirectUrl) {
    // Navigation Timing timestamps can coincide even for streamed documents.
    // Keep a network timing fallback.
    item.stats.documentMs = Math.max(0, Math.round(d.timeStamp - item.firstByte));
  }
  if (!item.html) {
    item.stats.critical--;
    if (item.as) ElanChoices.finish(item, d, tabs.get(item.tabId));
  }
  scheduler.wake();
}
function dependencyHeaders(d) {
  ElanChoices.request(critical.get(d.requestId), d);
}
function dependencyResponse(d) {
  ElanChoices.response(critical.get(d.requestId), d, mapHeaders);
}
function configureHints() {
  // In demand mode do not even copy script, style, font or document
  // headers into the extension's process for prediction.
  const {onBeforeSendHeaders, onHeadersReceived} = browser.webRequest;
  onBeforeSendHeaders.removeListener(dependencyHeaders);
  onHeadersReceived.removeListener(dependencyResponse);
  onHeadersReceived.removeListener(documentPolicy);
  if (!enabled || control || !hints) return;
  onHeadersReceived.addListener(documentPolicy, {urls: http, types: ["main_frame"]}, ["responseHeaders"]);
  onBeforeSendHeaders.addListener(dependencyHeaders, dependencies, ["requestHeaders"]);
  onHeadersReceived.addListener(dependencyResponse, dependencies, ["responseHeaders"]);
}
browser.webRequest.onCompleted.addListener(finishCritical, renderScope);
browser.webRequest.onErrorOccurred.addListener(finishCritical, renderScope);
browser.webRequest.onBeforeRedirect.addListener(finishCritical, renderScope);

function pendingWork(tab, appBody = false) {
  // Never wait behind a long poll or steady background activity.
  if (tab.stats.logged && !tab.view && tab.navigatingUntil <= performance.now()) return null;
  const since = Date.now() - (appBody ? 850 : 400);
  let style = false;
  for (const transfer of tab.transfers.values()) {
    if (!transfer.get || transfer.start < since) continue;
    if (appBody) {
      if (transfer.app) return "application";
    } else if (transfer.style) style = true;
    else if (!transfer.responding) return "request";
  }
  return style ? "stylesheet" : null;
}
function responseStarted(d) {
  // The response is flowing. Let Firefox set up offscreen transfers
  // while the body arrives, and keep tracking completion for SPA metrics.
  const tab = tabs.get(d.tabId);
  const transfer = tab?.transfers?.get(d.requestId);
  if (!transfer?.get || transfer.style) return;
  transfer.responding = true;
  dispatch.dependencyDone(tab.dispatch);
}
function endTransfer(d) {
  const tab = tabs.get(d.tabId);
  const request = tab?.transfers?.get(d.requestId);
  if (!request) return;
  tab.transfers.delete(d.requestId);
  dispatch.dependencyDone(tab.dispatch);
  if (tab.view) scheduler.wake();
}

function inFlight(tab) {
  for (const {start, data} of tab.transfers.values()) if (start >= tab.view.epoch - (data ? 750 : 16)) return true;
  return false;
}
browser.tabs.onUpdated.addListener((id, change) => {
  const stats = tabs.get(id)?.stats;
  if (!enabled || !stats?.logged || !change.url) return;
  browser.tabs.sendMessage(id, {op: "view-location", page: stats.page}, {frameId: 0}).catch(() => {});
}, {properties: ["url"]});

function handleView(tab, msg) {
  const stats = tab.stats;
  if (!stats.logged || msg.page !== stats.page || !Number.isSafeInteger(msg.seq)) return;
  if (msg.op === "view-start" && msg.seq > tab.sequence && Number.isFinite(msg.epoch)) {
    tab.sequence = msg.seq;
    tab.view = {epoch: msg.epoch, since: performance.now(), waits: 0};
    stats.viewActive = true;
    return true;
  }
  if (!tab.view || msg.seq !== tab.sequence) return;
  if (msg.op === "view-busy") return inFlight(tab);
  if (msg.op !== "view-end") return;
  const {waits} = tab.view;
  tab.view = null;
  stats.viewActive = false;
  scheduler.wake();
  if (msg.measurement) {
    const result = {...msg.measurement, type: "vue", page: stats.page, mode: control ? "temoin" : "actif",
      strategie: stats.strategie, attentes_images: waits};
    stats.viewCount = (stats.viewCount || 0) + 1;
    stats.lastView = result;
    record(result);
  }
  return true;
}

// Read geometry only for admitted requests. Late replies from a previous
// document cannot start or change a transfer.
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
    // Recheck queued priorities as the viewport changes.
    updateLayout(id, 240);
  }, delay);
}

// Assign one primary reason per request. Record other obstacles at the
// same stage separately without inspecting private responses.
function exclude(stats, reasons) {
  if (!stats || stats.logged) return;
  skip(stats, reasons[0]);
  for (const reason of reasons.slice(1)) stats.secondary[reason] = (stats.secondary[reason] || 0) + 1;
}

function inspectImageRequest(d) {
  pending.delete(d.requestId);
  if (!enabled || control || d.tabId < 0 || d.incognito || d.frameId !== 0 || d.method !== "GET") return;
  const stats = tabs.get(d.tabId)?.stats;
  if (!stats?.observed) return;
  const u = new URL(d.url);
  // Firefox may request its own icon several times per navigation.
  if (u.pathname === "/favicon.ico") {
    if (!stats.logged) stats.icons++;
    return;
  }
  if (!stats.logged) stats.examined++;
  if (!d.documentUrl) return skip(stats, "origine_absente");
  const source = new URL(d.documentUrl);
  const external = u.origin !== source.origin;
  if (external && !stats.logged) stats.external++;
  const {reasons, refresh, extendedQuery, accept} = ElanPolicy.request(u, external, true, d.requestHeaders);
  if (external && (u.protocol !== "https:" || source.protocol !== "https:")) reasons.push("origine_http");
  if (refresh && u.protocol !== "https:") reasons.push("condition_http");
  if (reasons.length) return exclude(stats, reasons);
  pending.set(d.requestId, {url: d.url, origin: u.origin, site: source.origin, stats, external, refresh, extendedQuery, accept});
}

function finishImage(d) {
  dispatch.finish(d.requestId, !!(d.error || d.redirectUrl || d.fromCache));
  const reason = d.error ? "reseau" : d.redirectUrl ? "redirection" : d.fromCache ? "cache" : "statut";
  skip(pending.get(d.requestId)?.stats, reason);
  pending.delete(d.requestId);
}

function inspectResponse(d) {
  dispatch.headers(d.requestId, d);
  const original = pending.get(d.requestId);
  pending.delete(d.requestId);
  const tab = tabs.get(d.tabId);
  if (!enabled || control || !original || original.url !== d.url || original.stats !== tab?.stats) return;
  const stats = tab.stats;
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
  if (!/^image\/(jpeg|png|webp|avif|gif)$/.test(mime)) return skip(stats, "format");
  const total = Number(h["content-length"]);
  const external = original.external;
  const sharing = external && ElanPolicy.sharing(h);
  if (hints && d.type === "image" && !original.refresh && Number.isSafeInteger(total) &&
      total > 0 && !stats.logged && tab.candidates.length < 64) {
    tab.candidates.push({url: d.url, origin: original.origin, external, share: !sharing, explicit, total, as: "image"});
  }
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
// Measurement-only mode needs neither image headers nor a blocking hook.
function configureImages() {
  const {onBeforeSendHeaders, onHeadersReceived, onCompleted, onErrorOccurred, onBeforeRedirect} = browser.webRequest;
  const end = [onCompleted, onErrorOccurred, onBeforeRedirect];
  onBeforeSendHeaders.removeListener(inspectImageRequest);
  onHeadersReceived.removeListener(inspectResponse);
  for (const event of end) event.removeListener(finishImage);
  if (!enabled || control) return;
  onBeforeSendHeaders.addListener(inspectImageRequest, scope, ["requestHeaders"]);
  onHeadersReceived.addListener(inspectResponse, scope, ["blocking", "responseHeaders"]);
  for (const event of end) event.addListener(finishImage, scope);
}
configureImages();

// Keep displaying the original stream. Append the tail only when all ranges
// have arrived, passed validation and match the same version.
function accelerate(d, stats, total, etag, external, key, mime, added, accept) {
  const afterReport = Number(stats.logged);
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
    // Compare with initial throughput to throttle later attempts.
    // This estimate does not measure time saved.
    const slow = issue === "assemble" &&
      (total / Math.max(duration, 1) < baseline * 1.12 || read - inserted > total * 0.15);
    if (slow) {
      stats.slowdowns++;
      rest(5 * 60 * 1000);
    }
    scheduler.remove(job, slow);
    if (issue !== "assemble" && issue !== "rapide") stats.fallback++;
    if (!control) record({type: "image", page: stats.page, strategie: stats.strategie, issue,
      dependances_en_cours: job.dependencies || 0,
      attente_vue: Number(!!job.viewWait), apres_bilan: afterReport,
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
    // Firefox disallows disconnect() before onstart. On early cancellation,
    // return control as soon as the filter initializes.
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
      // For medium images, wait 160 ms and reserve a range only if the
      // projected original transfer time reaches 1.2 seconds.
      if (total < 1048576) {
        if (elapsed < 160) return;
        if (total * elapsed < cursor * 1200) return fallback("rapide");
      }
      if (job.readyAt === null) job.dependencies = stats.critical;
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
      // Count fragments already read on cancellation or fallback.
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

function learn(tab, visible, truncated) {
  const result = ElanPolicy.predict([...tab.dependencies, ...tab.candidates], visible, !!tab.key, tab.fonts,
    (item, reason) => ElanChoices.decide(tab.stats, item, reason), truncated);
  tab.fonts = result.fonts;
  tab.origins = tab.key ? result.origins : [];
  if (!tab.stats.sharePage) for (const origin of tab.origins) origin.safe = false;
  tab.learned = result.files;
  if (!tab.stats.sharePage) for (const file of tab.learned) file.shareable = false;
  ElanPolicy.confirm(tab.learned, tab.evidence || [], tab.changed);
  tab.evidence = [];
  tab.expires = Date.now() + 600000;
  clearTimeout(tab.expiry);
  tab.expiry = setTimeout(() => forgetHints(tab), 600000);
  tab.candidates = [];
  tab.dependencies = [];
  return result.stats;
}

function changeMode(op, ids) {
  for (const tab of tabs.values()) tab.finishReport?.();
  if (op === "toggle") enabled = !enabled;
  else if (op === "hints") hints = !hints;
  else control = !control;
  configureHints();
  configureDispatch();
  configureImages();
  scheduler.cancel(null, "pause");
  critical.clear();
  pending.clear();
  for (const finish of starts.values()) finish(null);
  waiting.length = 0;
  cooldown.clear();
  for (const [id, tab] of tabs) {
    if (tab.stats.logged) browser.tabs.sendMessage(id,
      {op: "view-stop", page: tab.stats.page}, {frameId: 0}).catch(() => {});
    clearTimeout(tab.layoutTimer);
    tab.rulesReady?.(false);
    tab.traffic?.reset();
    forgetHints(tab);
  }
  tabs.clear();
  for (const id of ids) badge(id, !enabled ? "off" : control ? "T" : "");
}
function snapshot(id) {
  const jobs = scheduler.forTab(id);
  return {enabled, connected, control, hints, orderGranted, ordering: !!tabs.get(id)?.dispatch,
    logging, saved, ...(tabs.get(id)?.stats || fresh()),
    traffic: tabs.get(id)?.traffic?.total,
    running: jobs.filter(j => j.slots).length, waiting: jobs.filter(j => !j.slots && j.queued).length};
}
browser.runtime.onMessage.addListener((msg, sender) => {
  if (sender.url === browser.runtime.getURL("popup.html")) {
    if (msg.op === "permission") return syncPermission().then(() => snapshot(msg.tab));
    if (msg.op === "toggle" || msg.op === "control" || msg.op === "hints") changeMode(msg.op, msg.ids);
    if (msg.op === "bilan") return ask({op: "bilan"});
    if (msg.op === "logging") {
      for (const tab of tabs.values()) tab.finishReport?.();
      logging = !logging;
      waiting.length = 0;
      for (const tab of tabs.values()) tab.traffic?.reset();
      saved = null;
      try { localStorage.setItem("journal", logging ? "on" : "off"); } catch (_) {}
      if (logging) record({type: "demarrage"});
    }
    return Promise.resolve(snapshot(msg.tab));
  }
  if (!sender.tab || sender.frameId !== 0 || sender.tab.incognito || !enabled) return;
  const url = new URL(sender.url);
  if (!["http:", "https:"].includes(url.protocol)) return;
  // A newly loaded extension also sees existing documents. Only interpret
  // navigations observed from their main request onward.
  if (msg.op === "start") {
    if (msg.navigation < performance.timeOrigin) return;
    return startPage(sender.tab.id, url, msg);
  }
  const tab = tabs.get(sender.tab.id);
  if (!tab?.stats.observed) return;
  if (msg.op === "navigating" && !control && msg.page === tab.stats.page) {
    // Hold only new supplemental ranges during the gap before the real
    // document or SPA transition arrives. A cancelled navigation expires.
    const now = performance.now();
    if (now >= tab.navigatingUntil) tab.navigatingUntil = now + 200;
    return;
  }
  if (msg.op === "dispatch-release" && msg.page === tab.stats.page && tab.dispatch) {
    dispatch.releaseAll(tab.dispatch);
    return;
  }
  if (msg.op?.startsWith("view-")) return Promise.resolve(handleView(tab, msg));
  if (msg.op === "loaded" && !tab.stats.logged && tab.stats.page === msg.page) {
    const {paint, load, total, preloads, bytes, ttfb, unknown, rendu, controle_ms, modules, modules_anticipes} = msg;
    if (!rendu.html_ms && tab.stats.documentMs) rendu.html_ms = tab.stats.documentMs;
    tab.stats.logged = true;
    tab.redirects.clear();
    Object.assign(tab.stats, {rendu, paint, load, total, preloads, bytes, ttfb, controle_ms, modules, modules_anticipes, visibleMs: msg.visibleMs,
      connections: msg.connections, reused: msg.reused});
    ElanChoices.sent(tab.stats, msg.outcomes);
    const ordonnancement = tab.traffic.order;
    const trafic = tab.traffic.initial();
    Object.assign(tab.stats, {trafic, navigation: msg.navigation, wait: msg.wait});
    const canLearn = hints && !control && !msg.hidden && !msg.saveData;
    if (hints) ElanChoices.settle(tab, critical.values(), canLearn ? msg.visible : [], finishReport);
    else finishReport();
    return Promise.resolve(true);

    function finishReport() {
      const budget = {octets_retenus: 0, hors_budget: 0, octets_hors_budget: 0, supplement_768: 0};
      if (canLearn) {
        Object.assign(budget, learn(tab, msg.visible, msg.limited));
      } else {
        for (const item of tab.dependencies) {
          ElanChoices.decide(tab.stats, item, msg.hidden ? "masquee" : "economie");
        }
        forgetHints(tab);
      }
      const anticipation = {...msg.anticipation, redirections_retenues: tab.stats.redirectsSelected || 0,
        origines_apprises: tab.origins.length, origines_tardives: tab.origins.filter(item => item.detached).length};
      tab.stats.anticipation = anticipation;
      record({type: "page", page: msg.page, mode: control ? "temoin" : "actif",
        trafic, anticipation, navigation: msg.navigation, strategie: tab.stats.strategie, ordonnancement,
        rendu, controle_ms, modules, modules_anticipes, decisions: tab.stats.decisions,
        attentes_rendu: tab.stats.renderWaits, mises_en_file: tab.stats.queued, reprises: tab.stats.resumed,
        prioritaires: tab.stats.prioritized, images_visibles_ms: msg.visibleMs,
        ttfb_ms: ttfb, fcp_ms: paint, charge_ms: load, ressources: total,
        octets_visibles: bytes, tailles_nulles: unknown, prechargements: preloads,
        icones: tab.stats.icons, images_examinees: tab.stats.examined, admissibles: tab.stats.eligible,
        nouvelles_admissions: tab.stats.added, motifs_secondaires: tab.stats.secondary,
        exclusions: tab.stats.exclusions, images_externes: tab.stats.external,
        preconnexions: msg.connections, retrouves: msg.reused, onglet_masque: msg.hidden,
        dns_ms: msg.dns, connexion_ms: msg.connect, attente_ms: msg.wait, ...budget});
    }
  }
});
