"use strict";

// Chaque requête du document reçoit une seule décision. Ne conserver aucun
// en-tête brut. Les adresses de candidats restent dans la mémoire de l'onglet.
const ElanChoices = (() => {
  const types = {stylesheet: "style", script: "script", font: "font"};
  const names = {style: "css", script: "js", font: "polices"};
  const row = () => ({examinees: 0, retenues: 0, nouvelles: 0, exclusions: {},
    proposees: 0, lancees_nouvelles: 0, non_lancees: {}});
  function create() {
    return {css: row(), js: row(), polices: row()};
  }
  function add(counts, reason) {
    counts[reason] = (counts[reason] || 0) + 1;
  }
  function begin(d, stats) {
    const as = types[d.type];
    stats.decisions[names[as]].examinees++;
    return {stats, as, tabId: d.tabId, reason: d.method === "GET" ? null : "methode"};
  }
  function request(job, d) {
    if (!job || job.stats.logged || job.reason) return;
    if (!d.documentUrl || !d.requestHeaders) {
      job.reason = d.documentUrl ? "entetes_absents" : "origine_absente";
      return;
    }
    const url = new URL(d.url), document = new URL(d.documentUrl);
    const external = url.origin !== document.origin;
    const check = ElanPolicy.request(url, external, false, d.requestHeaders);
    if (check.reasons.length) job.reason = check.reasons[0];
    else if (external && (document.protocol !== "https:" || url.protocol !== "https:")) job.reason = "origine_http";
    else job.source = {url: d.url, origin: url.origin, external, refresh: check.refresh,
      extendedQuery: check.extendedQuery, buildVersion: ElanPolicy.buildVersion(url.search),
      accept: !!check.accept};
  }
  function response(job, d, headers) {
    if (!job || job.stats.logged || job.reason) return;
    if (d.statusCode === 304) job.reason = "cache_valide";
    else if (d.fromCache) job.reason = "cache";
    else if (d.statusCode >= 300 && d.statusCode < 400) job.reason = "redirection";
    else if (d.statusCode !== 200) job.reason = "statut";
    else if (!job.source || !d.responseHeaders) job.reason = "entetes_absents";
    else if (job.source.url !== d.url) job.reason = "redirection";
    else Object.assign(job, ElanPolicy.dependency(job.as, job.source, headers(d.responseHeaders)));
    job.source = null;
  }
  function decide(stats, item, reason) {
    if (item.as === "image") return;
    const group = stats.decisions[names[item.as]];
    if (reason) add(group.exclusions, reason);
    else {
      group.retenues++;
      if (item.added) group.nouvelles++;
    }
  }
  function finish(job, d, tab) {
    if (job.stats !== tab?.stats || job.stats.logged) return;
    // Une réponse admissible n'est apprise qu'après sa fin sans erreur.
    const reason = job.reason || (d.error ? "reseau" : d.redirectUrl ? "redirection" :
      d.fromCache ? "cache" : !job.item ? "entetes_absents" :
      tab.dependencies.length >= 128 ? "limite_reponses" : null);
    if (reason) decide(job.stats, job, reason);
    else tab.dependencies.push(job.item);
  }
  // Suivre séparément le devenir des indications apprises à la visite passée.
  // À ce stade, seules la famille et la règle d'admission sont nécessaires.
  function proposals(stats, learned, reason) {
    stats.proposals = [];
    for (const item of learned) {
      if (item.as === "image") continue;
      const group = stats.decisions[names[item.as]];
      group.proposees++;
      if (reason) add(group.non_lancees, reason);
      else stats.proposals.push({as: item.as, added: item.added});
    }
  }
  function sent(stats, outcomes) {
    for (const [i, item] of (stats.proposals || []).entries()) {
      const group = stats.decisions[names[item.as]];
      const reason = outcomes[i];
      if (reason) add(group.non_lancees, reason);
      else if (item.added) group.lancees_nouvelles++;
    }
    delete stats.proposals;
  }
  return {create, begin, request, response, finish, decide, proposals, sent};
})();
