"use strict";

// Make one decision per document request. Discard raw headers.
// Candidate addresses stay in tab memory.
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
  function begin(d, stats, redirects) {
    const as = types[d.type];
    stats.decisions[names[as]].examinees++;
    const previous = redirects?.get(d.requestId);
    redirects?.delete(d.requestId);
    const invalid = previous !== undefined && (!previous || previous.target !== d.url || previous.as !== as);
    return {stats, as, previous, tabId: d.tabId, started: d.timeStamp,
      reason: d.method !== "GET" ? "methode" : invalid ? "redirection_refusee" : null};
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
      static: ElanPolicy.staticFile(url, job.as), accept: !!check.accept};
  }
  const redirects = new Set([301, 302, 303, 307, 308]);
  function response(job, d, headers) {
    if (!job || job.stats.logged || job.reason) return;
    if (d.statusCode === 304) job.reason = "cache_valide";
    else if (d.fromCache) job.reason = "cache";
    else if (d.statusCode >= 300 && d.statusCode < 400) {
      job.reason = "statut_3xx";
      const s = job.source;
      if (!job.previous && redirects.has(d.statusCode) && s?.external && s.static &&
          !s.refresh && s.url === d.url && d.responseHeaders) {
        const h = headers(d.responseHeaders);
        if (ElanPolicy.explicit(h) && !ElanPolicy.cache(h, false, true) && !ElanPolicy.sharing(h) &&
            !("content-range" in h) && (!ElanPolicy.varies(h) || s.accept)) job.alias = s;
      }
    }
    else if (d.statusCode !== 200) job.reason = "statut";
    else if (!job.source || !d.responseHeaders) job.reason = "entetes_absents";
    else if (job.source.url !== d.url) job.reason = "url_modifiee";
    else {
      Object.assign(job, ElanPolicy.dependency(job.as, job.source, headers(d.responseHeaders)));
      if (job.item) {
        job.item.static = job.source.static;
        job.item.detached = job.started >= job.stats.htmlStart + 80;
        if (job.previous) {
          if (!job.item.share || !job.item.explicit || !job.item.static || !job.item.external) {
            job.reason = "redirection_refusee";
          } else {
            // Only preload the original DOM URL. Firefox follows the redirect.
            job.item.target = d.url;
            job.item.url = job.previous.url;
            job.item.added = true;
          }
        }
      }
    }
    job.source = null;
  }
  function decide(stats, item, reason) {
    if (item.as === "image") return;
    const group = stats.decisions[names[item.as]];
    if (reason) add(group.exclusions, reason);
    else {
      group.retenues++;
      if (item.target) stats.redirectsSelected = (stats.redirectsSelected || 0) + 1;
      if (item.added) group.nouvelles++;
    }
  }
  function finish(job, d, tab) {
    if (job.stats !== tab?.stats || (job.stats.logged && !tab.settling?.has(job))) return;
    complete(job, d, tab);
    if (tab.settling?.delete(job) && !tab.settling.size) tab.finishReport();
  }
  function complete(job, d, tab) {
    if (d.redirectUrl) {
      const http = redirects.has(d.statusCode);
      const reason = d.fromCache ? "redirection_cache" : http ? "redirection_http" : "redirection_interne";
      // Track at most one public hop inside a single CDN. A negative
      // marker prevents subsequent hops from becoming new candidates.
      let alias = null;
      if (!d.fromCache && http && job.alias && !d.error) {
        try {
          const target = new URL(d.redirectUrl);
          if (target.origin === job.alias.origin && target.href !== job.alias.url &&
              ElanPolicy.staticFile(target, job.as)) {
            alias = {url: job.alias.url, target: target.href, as: job.as};
          }
        } catch (_) {}
      }
      if (tab.redirects && tab.redirects.size < 64) tab.redirects.set(d.requestId, alias);
      else if (tab.redirects) tab.redirectOverflow = true;
      decide(job.stats, job, reason);
      return;
    }
    // Learn an eligible response only after successful completion.
    const reason = job.reason || (d.error ? "reseau" : tab.redirectOverflow ? "limite_reponses" :
      d.fromCache ? "cache" : !job.item ? "entetes_absents" :
      tab.dependencies.length >= 128 ? "limite_reponses" : null);
    if (reason) decide(job.stats, job, reason);
    else tab.dependencies.push(job.item);
  }
  // Resource Timing can show a completed file before Firefox delivers
  // onCompleted. Keep the report open only for matching eligible files.
  // The document and the next view are free to progress in the meantime.
  function settle(tab, requests, visible, done) {
    if (!tab.stats.critical) return done();
    const wanted = new Set(visible.filter(n => n.late && !n.reason && n.as !== "image").map(n => n.url));
    const jobs = new Set();
    for (const job of requests) {
      if (job.html || job.stats !== tab.stats) continue;
      if (!job.reason && job.item && wanted.has(job.item.url) && jobs.size < 128) jobs.add(job);
      else decide(tab.stats, job, job.reason || "en_cours");
    }
    if (!jobs.size) return done();
    tab.settling = jobs;
    tab.finishReport = () => {
      clearTimeout(timer);
      for (const job of jobs) decide(tab.stats, job, "en_cours");
      tab.settling = tab.finishReport = null;
      done();
    };
    const timer = setTimeout(tab.finishReport, 180);
  }
  // Track the outcome of hints learned on the previous visit separately.
  // Only the family and admission rule are needed here.
  function proposals(stats, learned, reason, across = null) {
    stats.proposals = [];
    for (const item of learned) {
      if (item.as === "image") continue;
      const group = stats.decisions[names[item.as]];
      group.proposees++;
      if (reason) add(group.non_lancees, reason);
      else if (across && !across.has(item)) add(group.non_lancees, item.common ? "budget_commun" :
        item.shareable ? "page_non_confirmee" : "chemin_change");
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
  return {create, begin, request, response, finish, settle, decide, proposals, sent};
})();
