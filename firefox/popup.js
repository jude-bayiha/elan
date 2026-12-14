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

async function showReport(open) {
  el("page").setAttribute("aria-pressed", String(!open));
  el("report").setAttribute("aria-pressed", String(open));
  el("current").hidden = open;
  el("history").hidden = !open;
  if (!open) return;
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
  el("report-state").textContent = "Temps de chargement médian" +
    (report.schema >= 4 ? "" : active.pages || report.modes.temoin.pages ? " · ancien journal" : "");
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
  el("results").hidden = false;
}

async function render(op = "snapshot") {
  const [tab] = await browser.tabs.query({active: true, currentWindow: true});
  const ids = ["toggle", "control"].includes(op) ? (await browser.tabs.query({})).map(t => t.id) : [];
  const s = await browser.runtime.sendMessage({op, tab: tab.id, ids});
  el("toggle").textContent = s.enabled ? "Suspendre" : "Réactiver";
  el("toggle").disabled = false;
  el("logging").disabled = !s.connected || !s.enabled;
  el("logging").checked = s.logging;
  el("control").disabled = !s.enabled;
  el("control").checked = s.control;
  el("saved").textContent = !s.enabled ? "Pause · aucune nouvelle mesure." :
    !s.connected ? "Écriture impossible · moteur indisponible." :
    !s.logging ? "Journal désactivé." : s.saved === false ? "Échec d’écriture du journal." :
    s.saved ? "Enregistré sur ce PC · sans URL." : "En attente d’une mesure.";
  el("metrics").hidden = !s.enabled;
  el("state").textContent = !s.enabled ? "En pause · Recharge la page après réactivation." :
    !s.connected ? "Moteur local indisponible. Le chargement normal reste disponible." :
    s.control ? "Témoin · Accélération coupée" :
    s.load ? "Actif · Mesures du dernier chargement" : "Actif · En attente d’une page web";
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
el("logging").onchange = () => refresh("logging");
el("page").onclick = () => showReport(false);
el("report").onclick = () => showReport(true);
refresh();
setInterval(() => refresh(), 1000);
