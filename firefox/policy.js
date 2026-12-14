"use strict";

// Seuls des nombres et des codes fixes peuvent alimenter les mesures.
// Les adresses nécessaires à la prédiction restent dans Firefox.
const ElanPolicy = (() => {
  const dimension = /^(w|h|width|height|quality|q|dpr)$/;
  const sensitive = /^(token|access_token|auth|authorization|key|api_key|apikey|secret|signature|sig|hmac|expires|policy|key-pair-id|x-amz-.+|x-goog-.+|session|sessionid|jsessionid|jwt)$/i;
  const version = /^\d{1,10}(?:\.\d{1,5}){0,3}$/;

  // Une version de déploiement courte, seule dans la chaîne de paramètres.
  function buildVersion(search) {
    const match = /^\?(v|ver|version)=([a-fA-F0-9.]+)$/.exec(search);
    if (!match) return false;
    const value = match[2];
    return (match[1] === "version" && version.test(value)) ||
      (/^[a-f0-9]{8,12}$/i.test(value) && /[a-f]/i.test(value) && /\d/.test(value));
  }

  // Un seul identifiant de déploiement, en suffixe du nom ou en paramètre.
  // N'apprendre aucun module sans version, même si son URL est publique.
  function moduleVersion(url) {
    const index = url.indexOf("?");
    return index >= 0 ? buildVersion(url.slice(index)) : /[.-][A-Fa-f0-9]{8,32}\.m?js$/.test(url);
  }

  function query(search, image) {
    if (!search) return null;
    if (!image && buildVersion(search)) return null;
    const pairs = search.slice(1).split("&");
    if (pairs.some(pair => sensitive.test(pair.split("=", 1)[0]))) return "url_sensible";
    if (pairs.length > 8 || search.length > 192) return "parametres_nombreux";
    const seen = new Set();
    for (const pair of pairs) {
      const m = /^([a-z]+)=([a-z0-9.,]+)$/.exec(pair);
      if (!m) return "parametre_complexe";
      const [, name, value] = m;
      if (seen.has(name)) return "parametre_repete";
      seen.add(name);
      let valid;
      if (name === "v" || name === "ver") valid = version.test(value);
      else if (!image) return "parametre_inconnu";
      else if (dimension.test(name)) valid = /^\d{1,5}(?:\.\d{1,2})?$/.test(value);
      else if (/^(size|sz)$/.test(name)) valid = /^\d{1,4}$/.test(value);
      else if (/^(fm|format|fmt)$/.test(name)) valid = /^(auto|avif|webp|jpe?g|png|gif)$/.test(value);
      else if (name === "fit") valid = /^(crop|clip|fill|contain|cover|inside|outside|max|scale)$/.test(value);
      else if (name === "auto") valid = /^(format|compress|format,compress|compress,format)$/.test(value);
      else return "parametre_inconnu";
      if (!valid) return "valeur_invalide";
    }
    return null;
  }

  function request(u, external, image, headers) {
    const names = new Set(headers.map(h => h.name.toLowerCase()));
    const reasons = [];
    if (u.username || u.password) reasons.push("identifiants_url");
    if (names.has("authorization")) reasons.push("autorisation");
    if (names.has("proxy-authorization")) reasons.push("autorisation_proxy");
    if (names.has("cookie") || names.has("cookie2")) reasons.push("cookie");
    if ([...names].some(n => /^(?:x-)?(?:api-?key|auth(?:orization)?|access-token|auth-token|session(?:-id)?|csrf-token|xsrf-token)$/.test(n)
        && n !== "authorization")) reasons.push("entete_session");
    if (names.has("range")) reasons.push("plage_existante");
    const refresh = names.has("if-none-match") || names.has("if-modified-since");
    if ([...names].some(n => n.startsWith("if-") && !["if-none-match", "if-modified-since"].includes(n))) {
      reasons.push("condition");
    }
    let extendedQuery = false;
    if (u.href.length > 4096) reasons.push("url_longue");
    else {
      if (u.pathname.split(/[;/~]/).some(p => p.includes("=") && sensitive.test(p.split("=", 1)[0]))) {
        reasons.push("chemin_sensible");
      }
      if (u.search) {
        const code = query(u.search, image);
        if (code) reasons.push(code);
        else if (u.protocol !== "https:") reasons.push("parametre_http");
        else {
          const pairs = u.search.slice(1).split("&");
          extendedQuery = !external || !image || pairs.length > 5 ||
            pairs.some(p => !dimension.test(p.split("=", 1)[0]));
        }
      }
    }
    if (reasons.length) return {reasons, refresh};
    // Ne retenir que le type de contenu accepté, jamais d'en-tête de session.
    const accept = headers.find(h => h.name.toLowerCase() === "accept")?.value || "";
    const safe = accept.length <= 512 && accept.split(",").every(v =>
      /^(?:image\/(?:avif|jxl|webp|apng|png|gif|jpeg|svg\+xml|\*)|\*\/\*)(?:\s*;\s*q=(?:0(?:\.\d{1,3})?|1(?:\.0{1,3})?))?$/i.test(v.trim()));
    return {reasons, refresh, extendedQuery, accept: safe ? accept : ""};
  }

  function cache(h, partial = false) {
    if ("set-cookie" in h || "set-cookie2" in h) return "cookie_reponse";
    if (/^attachment\b/i.test(h["content-disposition"] || "")) return "piece_jointe";
    const cc = h["cache-control"] || "";
    if (/\bprivate\b/i.test(cc)) return "prive";
    if (/\bno-store\b/i.test(cc)) return "no_store";
    if (/\bno-cache\b/i.test(cc)) return "no_cache";
    if ((!partial || cc) && !cc.split(",").some(d => /^(?:public|max-age\s*=\s*[1-9]\d*)$/i.test(d.trim()))) {
      return "cache_non_public";
    }
    const vary = (h.vary || "").toLowerCase().split(",").map(s => s.trim()).filter(Boolean);
    if (vary.some(s => !["accept", "accept-encoding"].includes(s))) return "variation";
    return null;
  }

  function explicit(h) {
    return (h["cache-control"] || "").split(",").some(d => /^public$/i.test(d.trim()));
  }

  function varies(h) {
    return (h.vary || "").split(",").some(s => s.trim().toLowerCase() === "accept");
  }

  function sharing(h) {
    if (h["access-control-allow-credentials"]) return "partage_identifiants";
    if (h["cross-origin-resource-policy"] && h["cross-origin-resource-policy"] !== "cross-origin") return "politique_origine";
    if (!h["access-control-allow-origin"]) return "partage_absent";
    if (h["access-control-allow-origin"] !== "*") return "partage_limite";
    return null;
  }

  // Traiter uniquement les réponses complètes du document principal.
  // Une origine peut être préconnectée sans être autorisée à précharger un fichier.
  function dependency(as, source, h) {
    const reason = cache(h);
    if (reason) return {reason};
    if (source.refresh) return {reason: "revalidation"};
    if ("content-range" in h) return {reason: "plage_inattendue"};
    const other = source.external, isPublic = explicit(h);
    if (!other && (as !== "style" || source.extendedQuery)) return {reason: "meme_origine"};
    if ((as !== "style" || source.extendedQuery || varies(h)) && !isPublic) return {reason: "public_absent"};
    if (varies(h) && !source.accept) return {reason: "accept_incompatible"};
    const blocked = other ? sharing(h) : null;
    if (blocked && (blocked !== "partage_absent" || as === "font")) return {reason: blocked};
    const mime = (h["content-type"] || "").split(";")[0].trim().toLowerCase();
    const legacyFont = as === "font" && (
      (mime === "application/font-woff" && /\.woff(\?|$)/i.test(source.url)) ||
      (mime === "application/x-font-ttf" && /\.ttf(\?|$)/i.test(source.url)));
    if ((as === "script" && !/^(text|application)\/(java|ecma)script$/.test(mime)) ||
        (as === "font" && !legacyFont && !/^font\/(woff2?|ttf|otf)$/.test(mime)) ||
        (as === "style" && mime !== "text/css")) return {reason: "format"};
    const total = Number(h["content-length"]);
    // Sans longueur annoncée, l'unique mesure de la réponse par Firefox
    // pourra servir de borne pour le budget, uniquement sur un CDN public.
    const measured = !("content-length" in h) && other && isPublic && !blocked;
    if (!measured && (!Number.isSafeInteger(total) || total <= 0)) return {reason: "taille_inconnue"};
    return {item: {url: source.url, origin: source.origin, as, total: measured ? 0 : total,
      external: other, share: !blocked, explicit: isPublic, measured,
      added: !!(legacyFont || measured || source.buildVersion)}};
  }

  // Même sans partage inter-origines, connaître les autres obstacles évite
  // de surestimer ce qu'apporterait un changement de ce seul critère.
  function segmentation(total, h) {
    const reasons = [];
    if (!Number.isSafeInteger(total) || total <= 0) reasons.push("taille_inconnue");
    else if (total < 512 * 1024) reasons.push("trop_petite");
    else if (total > 16 * 1048576) reasons.push("trop_grande");
    if (!/^bytes$/i.test(h["accept-ranges"] || "")) reasons.push("plages_absentes");
    if (h["content-encoding"] && h["content-encoding"] !== "identity") reasons.push("compression");
    if ("content-range" in h) reasons.push("plage_inattendue");
    if (!h.etag) reasons.push("etag_absent");
    else if (/^W\//i.test(h.etag)) reasons.push("etag_faible");
    else if (h.etag.length > 256 || !/^"[\x21\x23-\x7e]+"$/.test(h.etag)) reasons.push("etag_invalide");
    return reasons;
  }

  const preloadBudget = 384 * 1024;
  function predict(candidates, visible, hasPageKey, previousFonts, decide = () => {}, truncated = false) {
    const appeared = new Map();
    for (const node of visible) {
      const first = appeared.get(node.url);
      if (!first) appeared.set(node.url, node);
      else if (node.as !== "image") appeared.set(node.url, {...node, reason: "doublon"});
    }
    const origins = new Map();
    const files = new Map();
    const oversized = [];
    let budget = preloadBudget;
    // Donner la priorité aux ressources découvertes tardivement par le navigateur.
    const byURL = new Map(), duplicates = new Set();
    for (const item of candidates) {
      if (byURL.has(item.url)) duplicates.add(item.url);
      byURL.set(item.url, item);
    }
    for (const item of candidates) {
      const node = appeared.get(item.url);
      if (duplicates.has(item.url)) decide(item, "doublon");
      else if (!node || node.as !== item.as) decide(item, truncated ? "limite_dom" : "sans_element");
    }
    const rank = {style: 0, font: 1, script: 2, image: 3};
    const selected = new Set(), fonts = new Set();
    const limited = as => (as === "font" || as === "script") && selected.has(as);
    const ordered = [...appeared.values()].sort((a, b) => rank[a.as] - rank[b.as]);
    for (const node of ordered) {
      const item = byURL.get(node.url);
      if (!item || node.as !== item.as || duplicates.has(item.url)) continue;
      if (node.reason) { decide(item, node.reason); continue; }
      const origin = item.origin;
      if (item.external && origins.size < 2 && !origins.has(origin)) {
        origins.set(origin, {origin, anonymous: node.anonymous});
      }
      if (!item.share) { decide(item, "partage_absent"); continue; }
      if (item.external && !node.anonymous) { decide(item, "anonyme_absent"); continue; }
      if (node.module && (item.as !== "script" || !item.external || !item.explicit || !moduleVersion(item.url))) {
        decide(item, "module_version"); continue;
      }
      if (item.url.includes("?") && !(item.external && node.anonymous && item.explicit)) {
        decide(item, "public_absent"); continue;
      }
      if (!hasPageKey) { decide(item, "page_parametree"); continue; }
      if (!node.late) { decide(item, "precoce"); continue; }
      const total = item.measured ? node.encoded : item.total;
      if (!Number.isSafeInteger(total) || total <= 0) { decide(item, "taille_inconnue"); continue; }
      // Firefox sait réutiliser une police en mémoire sans requête HTTP.
      // Une seconde visite doit confirmer qu'elle a vraiment été redemandée.
      if (item.as === "font") {
        if (fonts.size < 4) fonts.add(item.url);
        if (!previousFonts.has(item.url)) { decide(item, "confirmation_police"); continue; }
      }
      if (limited(item.as)) { decide(item, "quota_famille"); continue; }
      if (files.size === 3) { decide(item, "quota_fichiers"); continue; }
      if (total > budget) {
        oversized.push({total, as: item.as});
        decide(item, "budget");
        continue;
      }
      files.set(item.url, {url: item.url, as: item.as, anonymous: node.anonymous,
        added: !!item.added || !!node.module, module: !!node.module});
      decide(item, null);
      selected.add(item.as);
      budget -= total;
    }
    // Simuler le double du budget sans envoyer de requête supplémentaire. Les
    // fichiers réellement prioritaires et le plafond de trois restent inchangés.
    let remaining = budget + preloadBudget, additional = 0;
    for (const {total, as} of oversized) {
      if (additional + files.size >= 3) break;
      if (total <= remaining && !limited(as)) {
        selected.add(as);
        remaining -= total;
        additional++;
      }
    }
    const stats = {octets_retenus: preloadBudget - budget, hors_budget: oversized.length,
      octets_hors_budget: oversized.reduce((acc, item) => Math.min(Number.MAX_SAFE_INTEGER, acc + item.total), 0),
      supplement_768: additional};
    return {stats, fonts, origins: [...origins.values()], files: [...files.values()]};
  }

  return {query, buildVersion, moduleVersion, request, cache, explicit, varies, sharing, dependency, segmentation, predict};
})();
