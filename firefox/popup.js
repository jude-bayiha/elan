"use strict";
const el = id => document.getElementById(id);
el("version").textContent = browser.runtime.getManifest().version;
const time = ms => ms ? (ms < 1000 ? ms + " ms" : (ms / 1000).toFixed(2).replace(".", ",") + " s") : "—";
const volume = n => n < 1024 ? n + " o" : n < 1048576 ? Math.round(n / 1024) + " Kio" :
  (n / 1048576).toFixed(2).replace(".", ",") + " Mio";
const topReason = entries => {
  const [reason, count] = Object.entries(entries)[0] || [];
  return reason ? reason + " (" + count + ")" : "—";
};

const familyNames = {css: "CSS", js: "JavaScript", polices: "Polices", images: "Images",
  donnees: "Données", autres: "Autres"};
let lastRender = null;
function showRender(s) {
  const r = s.rendu;
  el("render-results").hidden = !r;
  el("render-state").textContent = !s.enabled ? "Élan est en pause." :
    !r ? "En attente du chargement de la page." :
    (s.control ? "Témoin" : "Actif") + (r.tronque ? " · Relevé partiel" : " · Requêtes de cette page");
  if (!r) { lastRender = null; return; }
  if (s.page === lastRender) return;
  el("render-paint").textContent = time(s.paint);
  el("lcp").textContent = time(r.lcp_ms);
  el("html-time").textContent = (r.html_octets ? volume(r.html_octets) + " · " : "") + time(r.html_ms);
  el("dom-time").textContent = time(r.interactif_ms) + " / " + time(r.dom_ms);
  el("deferrals").textContent = s.control ? "—" : s.renderWaits;
  const rows = [];
  for (const [name, label] of Object.entries(familyNames)) {
    const g = r.familles[name];
    const row = document.createElement("tr");
    const title = document.createElement("th");
    title.scope = "row";
    title.textContent = label;
    row.append(title);
    row.title = volume(g.octets) + " visibles · " + g.inconnues + " tailles nulles ou masquées";
    for (const value of [g.nombre, s.paint ? g.avant : "—",
      s.paint ? (g.actif_ms ? time(g.actif_ms) : "0 ms") : "—", s.control ? "—" : g.anticipes]) {
      row.insertCell().textContent = value;
    }
    rows.push(row);
  }
  el("families").replaceChildren(...rows);
  lastRender = s.page;
}

const views = {page: "current", render: "render-view", network: "network-view", routes: "route-view",
  choices: "choice-view", report: "history"};
let snapshot = null, historyReport = null, permissionPending = false;
function showNetwork() {
  if (el("network-view").hidden) return;
  const scope = el("network-scope").value, current = scope === "current";
  const mode = historyReport?.modes?.[scope];
  const data = current ? snapshot : mode?.diagnostic;
  const ready = current ? data?.enabled && data.observed && data.traffic : data && (mode.pages ||
    Object.values(data.suite).some(Boolean));
  el("network-results").hidden = !ready;
  el("network-state").textContent = current ?
    (!data?.enabled ? "En pause" : !ready ? "En attente" : data.logged ? "Temps mesurés" : "En cours") :
    (!mode ? "Indisponible" : !ready ? "Aucune mesure" :
      "Médianes · " + mode.pages + (mode.pages === 1 ? " page" : " pages"));
  if (!ready) return;
  const initial = current ? data.trafic || data.traffic : data.initial;
  const duration = n => n === 0 ? "0 ms" : time(n);
  const measured = current ? data.navigation?.mesuree : data.navigation.avant_requete_ms.n;
  el("before-request").textContent = !measured ? "—" : duration(current ?
    data.navigation.avant_requete_ms : data.navigation.avant_requete_ms.mediane_ms);
  el("response-wait").textContent = !measured ? "—" : duration(current ? data.wait : data.navigation.attente_ms.mediane_ms);
  const labels = {...familyNames, medias: "Médias", cadres: "Cadres"};
  const rows = [];
  for (const [key, n] of Object.entries(initial)) {
    const more = current ? data.traffic[key] - n : data.suite[key];
    const row = document.createElement("tr");
    const label = document.createElement("th");
    label.scope = "row";
    label.textContent = labels[key];
    row.append(label);
    for (const value of [n, more, n + more]) row.insertCell().textContent = value;
    rows.push(row);
  }
  el("network-rows").replaceChildren(...rows);
  const h = data.anticipation;
  const active = current ? !data.control && h : scope === "actif";
  el("network-connect").textContent = active ? h.avant_html + " · " + h.origines_retrouvees : "—";
  el("network-common").textContent = active ? h.communs_retrouves + " / " + h.communs : "—";
  el("network-misses").textContent = active ? volume(h.octets_sans_correspondance) : "—";
}
function reasons(id, entries, labels) {
  const rows = [];
  for (const [key, count] of Object.entries(entries).sort((a, b) => b[1] - a[1])) {
    const row = document.createElement("div");
    const term = document.createElement("dt"), value = document.createElement("dd");
    term.textContent = labels?.[key] || key.replaceAll("_", " ");
    value.textContent = count;
    row.append(term, value);
    rows.push(row);
  }
  el(id).replaceChildren(...rows);
}

function showChoices() {
  if (el("choice-view").hidden) return;
  const key = el("choice-family").value;
  const all = el("choice-scope").value === "all";
  const active = historyReport?.modes?.actif;
  const measured = snapshot?.logged && snapshot.enabled && !snapshot.control && snapshot.hints;
  const row = all ? active?.decisions?.[key] : measured && snapshot.decisions?.[key];
  el("choice-results").hidden = !row;
  el("choice-state").textContent = all ?
    (!active ? "Journal indisponible." : !row ? "En attente de nouvelles mesures." :
      active.pages + (active.pages === 1 ? " page en mode actif" : " pages en mode actif")) :
    (!snapshot?.enabled ? "Élan est en pause." : snapshot.control ? "Mode témoin · Aucun préchargement." :
      !snapshot.hints ? "À la demande · Aucun préchargement par Élan. Recharge la page après un changement de mode." :
      !row ? "En attente du chargement de cette page." : "Décisions du dernier chargement");
  if (!row) return;
  const launched = all ? row.lancees : snapshot.rendu.familles[key].anticipes;
  el("examined").textContent = row.examinees;
  el("selected").textContent = row.retenues;
  el("new-selected").textContent = row.nouvelles;
  el("launched").textContent = launched + " / " + row.proposees;
  el("new-launched").textContent = row.lancees_nouvelles;
  const labels = all ? null : historyReport?.libelles;
  reasons("excluded", row.exclusions, labels?.exclusions);
  reasons("not-sent", row.non_lancees, labels?.non_lancees);
  document.querySelector(".reasons").scrollTop = 0;
}

function showRoutes() {
  if (el("route-view").hidden) return;
  const scope = el("route-scope").value;
  const current = scope === "current";
  const start = current ? snapshot : historyReport?.modes?.[scope];
  const route = current ? start?.lastView : start?.vues;
  const active = current && start?.viewActive;
  const hasStart = current ? start?.logged : start?.pages && route;
  const hasView = current ? route : route?.nombre;
  const metric = value => time(current ? value : value?.mediane_ms);
  el("start-results").hidden = !hasStart;
  el("route-results").hidden = !hasView;
  if (hasStart) {
    el("start-control").textContent = metric(start.controle_ms);
    el("start-modules").textContent = start.modules + " · " + start.modules_anticipes;
  }
  const status = {stable: "Stabilisée", remplacee: "Remplacée", masquee: "Onglet masqué",
    quitte: "Document quitté", expiration: "Mesure interrompue après 8 s"};
  el("route-state").textContent = current ?
    (!start?.enabled ? "Élan est en pause." : active ?
      (route ? "Vue précédente · Nouvelle mesure en cours…" : "Changement de vue en cours…") :
      !start.logged ? "En attente du chargement de la page." :
      !route ? "Aucun changement de vue observé dans cet onglet." :
      "Vue " + start.viewCount + " · " + status[route.issue] + (route.tronque ? " · Relevé partiel" : "")) :
    (!start ? "Journal indisponible." : !hasView ? "Aucune vue enregistrée dans ce mode." :
      "Durées médianes · " + route.stable_ms.n + " vues stables sur " + route.nombre +
      (route.tronque ? " · Relevés partiels" : ""));
  if (!hasView) return;
  if (route.tronque) el("route-state").title = "Relevés partiels · DOM " + (route.tronque_dom ?? "—") +
    " · réseau " + (route.tronque_reseau ?? "—");
  else el("route-state").removeAttribute("title");
  el("route-paint").textContent = metric(route.premier_ms);
  el("route-stable").textContent = metric(route.stable_ms);
  el("route-control").textContent = metric(route.controle_ms);
  el("route-js").textContent = route.js + " · " + route.modules;
  el("route-fetch").textContent = route.css + " · " + route.donnees;
  el("route-before").textContent = route.donnees_recentes == null || (!current && historyReport?.schema < 8) ?
    "—" : route.donnees_recentes + " · " + route.donnees_chevauchees;
  el("route-network").textContent = metric(route.actif_js_ms) + " / " + metric(route.actif_donnees_ms);
  el("route-bytes").textContent = volume(route.octets_visibles);
  el("route-waits").textContent = route.attentes_images;
}

function historyComparison(report) {
  const select = el("history-strategy");
  const available = report.schema >= 9;
  el("history-filter").hidden = !available;
  const ordered = !!snapshot?.orderGranted;
  const mode = snapshot?.hints ? (ordered ? "mixte" : "anticipation") : (ordered ? "priorite" : "demande");
  select.value = available ? mode : "all";
  select.onchange = () => {
    const all = select.value === "all";
    el("foreground").hidden = all;
    el("all-transfers").hidden = !all;
    if (all) {
      el("report-state").textContent = "Chargement médian · tous les onglets" +
        (!available && report.schema ? " · ancien journal" : "");
      return;
    }
    const active = report.modes.actif.diagnostic.strategies[select.value];
    const control = report.modes.temoin.diagnostic.strategies.temoin;
    el("report-state").textContent = "Médianes · pages restées au premier plan";
    const body = el("foreground-rows");
    body.replaceChildren();
    for (const [key, label] of [["ttfb_ms", "Premier octet"], ["fcp_ms", "Premier affichage"],
         ["images_visibles_ms", "Images visibles"], ["lcp_ms", "LCP provisoire"], ["charge_ms", "Page chargée"]]) {
      const row = body.insertRow();
      const title = document.createElement("th");
      title.scope = "row";
      title.textContent = label;
      row.append(title);
      for (const group of [active, control]) {
        const metric = group?.[key];
        row.insertCell().textContent = metric?.n ? time(metric.mediane_ms) + " (" + metric.n + ")" : "—";
      }
    }
    el("order-pages").textContent = !active?.pages ? "Aucune page enregistrée dans ce mode." :
      !active.visibles ? "Aucun relevé au premier plan dans ce mode." :
      ["priorite", "mixte"].includes(select.value) ?
        "Pages visibles avec décalage au chargement · " + active.avec_decalage + " sur " + active.visibles :
        "Pages visibles · " + active.visibles + " sur " + active.pages;
  };
  select.onchange();
}

async function showTab(name) {
  for (const [id, view] of Object.entries(views)) {
    el(id).setAttribute("aria-pressed", String(name === id));
    el(view).hidden = name !== id;
  }
  if (name === "choices" || name === "routes" || name === "network") {
    const update = name === "choices" ? showChoices : name === "network" ? showNetwork : showRoutes;
    update();
    historyReport = await browser.runtime.sendMessage({op: "bilan"}).catch(() => null);
    update();
    return;
  }
  if (name !== "report") return;
  el("results").hidden = true;
  el("report-state").textContent = "Lecture du journal…";
  const report = await browser.runtime.sendMessage({op: "bilan"}).catch(() => null);
  if (!report) {
    el("report-state").textContent = "Journal indisponible. Vérifie le moteur local.";
    return;
  }
  const active = report.modes.actif;
  const current = report.schema >= 2;
  el("coverage").textContent = report.schema >= 4 ? active.admissibles + " / " + active.images_examinees : "—";
  el("coverage").title = report.schema >= 4 ? active.nouvelles_admissions +
    " admissibles grâce aux nouvelles règles. Assemblages correspondants dans le journal · " +
    report.nouveaux_assemblages : "";
  el("resumed").textContent = report.schema >= 3 ? active.reprises + " / " + active.mises_en_file : "—";
  el("visible-history").textContent = report.schema >= 3 ?
    time(active.images_visibles_ms.mediane_ms) + " / " + time(report.modes.temoin.images_visibles_ms.mediane_ms) : "—";
  el("hints").textContent = current ? active.preconnexions : "—";
  el("matches").textContent = current ? active.retrouves + " / " + active.prechargements : "—";
  el("budget").textContent = current ? active.hors_budget + " · " + active.supplement_768 + " si 768 Kio" : "—";
  el("pauses").textContent = current ? report.temporisations : "—";
  for (const [name, key] of [["active", "actif"], ["control", "temoin"]]) {
    const metric = report.modes[key].charge_ms;
    el(name + "-sample").textContent = (name === "active" ? "Actif" : "Témoin") + " · " + metric.n +
      (metric.n > 1 ? " pages" : " page");
    el(name + "-time").textContent = time(metric.mediane_ms);
  }
  el("attempts").textContent = report.assemblages + " / " + report.images;
  el("read").textContent = volume(report.octets_lus);
  el("unused").textContent = volume(report.octets_inutilises);
  el("reason").textContent = topReason(report.replis);
  el("skip").textContent = topReason(report.exclusions);
  historyComparison(report);
  el("results").hidden = false;
}

async function render(op = "snapshot") {
  const [tab] = await browser.tabs.query({active: true, currentWindow: true});
  const ids = ["toggle", "control", "hints"].includes(op) ? (await browser.tabs.query({})).map(t => t.id) : [];
  const s = await browser.runtime.sendMessage({op, tab: tab.id, ids});
  const changed = snapshot?.page !== s.page || snapshot?.logged !== s.logged;
  snapshot = s;
  if (el("network-scope").value === "current") showNetwork();
  if (el("route-scope").value === "current") showRoutes();
  if (changed && el("choice-scope").value === "current") showChoices();
  showRender(s);
  el("toggle").textContent = s.enabled ? "Suspendre" : "Réactiver";
  el("toggle").disabled = false;
  el("logging").disabled = !s.connected || !s.enabled;
  el("logging").checked = s.logging;
  el("control").disabled = !s.enabled;
  el("control").checked = s.control;
  el("opt-in").checked = s.hints;
  el("opt-in").disabled = !s.enabled || s.control;
  if (!permissionPending) {
    el("order").checked = s.orderGranted;
    el("order").disabled = !s.enabled || s.control || (!s.connected && !s.orderGranted);
  }
  el("saved").textContent = !s.enabled ? "Pause · aucune nouvelle mesure." :
    !s.connected ? "Écriture impossible · moteur indisponible." :
    !s.logging ? "Journal désactivé." : s.saved === false ? "Échec d’écriture du journal." :
    s.saved ? "Enregistré sur ce PC · sans URL." : "En attente d’une mesure.";
  el("metrics").hidden = !s.enabled;
  el("state").textContent = !s.enabled ? "En pause · Recharge la page après réactivation." :
    !s.connected ? "Moteur local indisponible. Le chargement normal reste disponible." :
    s.control ? "Témoin · Accélération coupée" :
    s.orderGranted && !s.ordering ? "Priorité activée · Recharge la page" :
    (s.hints ? "Préchargement" : s.orderGranted ? "À la demande · Priorité active" : "À la demande") +
      (s.load ? " · Dernier chargement" : " · En attente");
  const showOrder = !s.control && s.orderGranted && s.ordering;
  el("preconnect-row").hidden = el("preload-row").hidden = !s.hints || showOrder;
  el("order-row").hidden = el("delay-row").hidden = !showOrder;
  const counters = s.ordonnancement;
  el("order-counts").textContent = showOrder ? counters.prioritaires + " / " + counters.differees : "—";
  el("order-counts").title = showOrder ? counters.avec_application + " décalées pour une image visible et " +
    "l’application, " + counters.avec_dependance + " pour une dépendance seule." : "";
  el("order-delay").textContent = showOrder && counters.differees ? time(counters.attente_max_ms) : "—";
  el("paint").textContent = time(s.paint);
  el("load").textContent = time(s.load);
  el("ttfb").textContent = time(s.ttfb);
  el("visible-time").textContent = time(s.visibleMs);
  el("queue").textContent = !s.control && s.observed ? s.running + " / " + s.waiting : "—";
  el("priority").textContent = !s.control && s.observed ? s.prioritized : "—";
  el("bytes").textContent = s.bytes ? volume(s.bytes) : "—";
  el("total").textContent = s.load ? s.total : "—";
  for (const key of ["external", "connections", "extra"]) {
    el(key).textContent = !s.control && (s.load || s[key]) ? String(s[key]) : "—";
  }
  el("preloads").textContent = !s.control && s.load ? s.reused + " / " + s.preloads : "—";
  el("split").textContent = !s.control && (s.load || s.split || s.fallback) ? s.split + " / " + s.fallback : "—";
}
function refresh(op) {
  render(op).catch(() => { el("state").textContent = "Rouvre ce panneau après le démarrage de Firefox."; });
}
el("toggle").onclick = () => refresh("toggle");
el("control").onchange = () => refresh("control");
el("opt-in").onchange = () => refresh("hints");
el("order").onclick = async event => {
  const grant = event.target.checked, notice = el("order-message");
  permissionPending = event.target.disabled = true;
  notice.hidden = true;
  try {
    // permissions.request must stay in the user's change handler.
    const permission = {permissions: ["proxy"]};
    const ok = await (grant ? browser.permissions.request(permission) : browser.permissions.remove(permission));
    if (!ok) throw new Error();
  } catch (_) {
    notice.textContent = grant ? "Permission non accordée." : "Permission toujours accordée.";
    notice.hidden = false;
  } finally {
    permissionPending = false;
    refresh("permission");
  }
};
el("logging").onchange = () => refresh("logging");
for (const id of Object.keys(views)) el(id).onclick = () => showTab(id);
el("choice-family").onchange = el("choice-scope").onchange = showChoices;
el("route-scope").onchange = showRoutes;
el("network-scope").onchange = showNetwork;
refresh();
setInterval(() => refresh(), 1000);
