"""Firefox diagnostics. Only approved counts and codes leave the browser."""
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import math
import os
from pathlib import Path
import re
import stat

from . import APP_ID

CURRENT = "navigation.jsonl"
PREVIOUS = "navigation.1.jsonl"
MAX_BYTES = 2 * 1024 * 1024
MODES = ("actif", "temoin")
REQUEST_SKIPS = {
    "origine_absente": "origine inconnue", "origine_http": "origine externe sans HTTPS",
    "identifiants_url": "identifiants dans le lien", "autorisation": "authentification",
    "autorisation_proxy": "authentification proxy", "cookie": "cookie envoyé",
    "entete_session": "en-tête de session", "chemin_sensible": "chemin sensible",
    "plage_existante": "plage déjà demandée", "condition": "précondition HTTP",
    "condition_http": "revalidation sans HTTPS", "url_longue": "lien trop long",
    "url_sensible": "paramètre sensible", "parametres_nombreux": "paramètres trop longs ou nombreux",
    "parametre_inconnu": "paramètre inconnu", "parametre_complexe": "paramètre encodé ou complexe",
    "parametre_repete": "paramètre répété", "valeur_invalide": "réglage non admis",
    "parametre_http": "paramètre sans HTTPS",
}
SKIPS = {
    **REQUEST_SKIPS,
    "cookie_reponse": "cookie reçu", "piece_jointe": "pièce jointe", "prive": "cache privé",
    "no_store": "stockage interdit", "no_cache": "revalidation obligatoire",
    "cache_non_public": "cache public non établi", "public_absent": "mention public absente",
    "cache_valide": "cache revalidé", "variation": "variation non prise en charge",
    "accept_incompatible": "format demandé non reproductible",
    "partage_absent": "partage externe absent", "partage_limite": "partage externe limité",
    "partage_identifiants": "partage avec identifiants", "politique_origine": "accès limité par origine",
    "taille_inconnue": "taille inconnue ou nulle", "trop_petite": "moins de 512 Kio",
    "trop_grande": "plus de 16 Mio", "plages_absentes": "plages non annoncées",
    "compression": "flux compressé", "plage_inattendue": "plage inattendue",
    "etag_absent": "ETag absent", "etag_faible": "ETag faible", "etag_invalide": "ETag invalide",
    "hors_origine": "origine non admissible", "requete": "requête exclue", "cache": "cache",
    "partage": "partage externe non autorisé",
    "statut": "réponse différente de 200", "confidentiel": "cache privé ou interdit",
    "format": "format incompatible", "taille": "taille hors limites ou inconnue",
    "plages": "plages HTTP indisponibles", "version": "version non vérifiable",
    "occupe": "deux transferts déjà en cours", "attente": "temporisation en cours",
    "file_pleine": "file de priorité pleine", "file_avancee": "flux avancé en attente",
    "file_expiree": "attente maximale atteinte", "economie": "économie de données",
    "delai": "sonde trop longue",
    "moteur": "moteur indisponible", "filtre": "filtre indisponible",
    "reseau": "requête interrompue", "redirection": "redirection",
}
OUTCOMES = {
    "representation": "contenu ou cache modifié",
    "rapide": "flux déjà rapide", "partage": "partage externe non confirmé",
    "assemble": "assemblage réussi", "original": "flux initial déjà avancé",
    "moteur": "moteur indisponible", "plan": "segmentation refusée",
    "statut": "plage refusée", "version": "version différente",
    "plage": "bornes ou taille incohérentes", "verification": "vérification refusée",
    "reseau": "transfert interrompu", "filtre": "erreur de filtre", "delai": "délai dépassé",
}
PAGE = {"type", "page", "mode", "ttfb_ms", "fcp_ms", "charge_ms", "ressources",
        "octets_visibles", "tailles_nulles", "prechargements", "exclusions"}
IMAGE = {"type", "page", "issue", "duree_ms", "octets_attendus", "octets_initiaux",
         "requetes", "octets_lus", "octets_inseres"}
BUDGET = {"octets_retenus", "hors_budget", "octets_hors_budget", "supplement_768"}
PAGE_V2 = PAGE | BUDGET | {"preconnexions", "retrouves", "images_externes", "onglet_masque",
                           "dns_ms", "connexion_ms", "attente_ms"}
IMAGE_V2 = IMAGE | {"externe", "temporisation", "sonde_octets"}
PAGE_V3 = PAGE_V2 | {"mises_en_file", "reprises", "prioritaires", "images_visibles_ms"}
IMAGE_V3 = IMAGE_V2 | {"file_ms", "prioritaire"}
COVERAGE = {"icones", "images_examinees", "admissibles", "nouvelles_admissions"}
PAGE_V4 = PAGE_V3 | COVERAGE | {"motifs_secondaires"}
IMAGE_V4 = IMAGE_V3 | {"nouvelle_admission"}


FAMILIES = {"css": "Styles CSS", "js": "JavaScript", "polices": "Polices",
            "images": "Images", "donnees": "Données", "autres": "Autres"}
STAGES = {"html_ms": "Transfert HTML", "interactif_ms": "Fin de lecture du HTML",
          "dom_ms": "Fin de DOMContentLoaded", "lcp_ms": "Grand contenu visible au relevé (LCP)"}
RENDER = set(STAGES) | {"html_octets", "tronque", "familles"}
FAMILY = {"nombre", "avant", "actif_ms", "fin_ms", "octets", "inconnues", "anticipes"}
PAGE_V5 = PAGE_V4 | {"rendu", "attentes_rendu"}
IMAGE_V5 = IMAGE_V4 | {"attente_rendu"}
PAGE_V6 = PAGE_V5 | {"decisions"}
IMAGE_V6 = IMAGE_V5 | {"dependances_en_cours"}
PAGE_V7 = PAGE_V6 | {"controle_ms", "modules", "modules_anticipes"}
IMAGE_V7 = IMAGE_V6 | {"attente_vue"}
VIEW_COUNTS = {"premier_ms", "controle_ms", "stable_ms", "duree_ms", "ressources", "js", "modules",
               "css", "donnees", "octets_visibles", "actif_js_ms", "actif_donnees_ms",
               "attentes_images", "tronque"}
VIEW = {"type", "page", "mode", "issue"} | VIEW_COUNTS
TRAFFIC = ("js", "css", "polices", "images", "donnees", "medias", "cadres", "autres")
NAV_TIMES = ("avant_requete_ms", "redirections_ms", "tls_ms", "autre_ms")
NAVIGATION = {"mesuree", "redirections", *NAV_TIMES}
PREDICTION = {"communs", "communs_retrouves", "octets_communs", "octets_sans_correspondance",
              "rediriges", "redirections_retenues", "origines_apprises", "origines_tardives",
              "origines_retrouvees", "avant_html"}
PAGE_V8 = PAGE_V7 | {"trafic", "navigation", "anticipation"}
IMAGE_V8 = IMAGE_V7 | {"apres_bilan"}
VIEW_EXTRA = {"tronque_dom", "tronque_reseau", "donnees_chevauchees", "chevauchement_ms", "donnees_recentes"}
VIEW_V8 = VIEW | VIEW_EXTRA
ACTIVITY = {"type", "page", "mode", "phase", "trafic"}
VIEW_ENDS = ("stable", "remplacee", "masquee", "quitte", "expiration")
DEPENDENCIES = ("js", "css", "polices")
DECISION_COUNTS = ("examinees", "retenues", "nouvelles", "proposees", "lancees_nouvelles")
DECISION_KEYS = set(DECISION_COUNTS) | {"exclusions", "non_lancees"}
NOT_SENT = {
    "masquee": "onglet masqué", "economie": "économie de données", "page_parametree": "page avec paramètres",
    "chemin_change": "autre page", "expiration": "prédiction expirée",
    "deja_connue": "déjà découverte par Firefox", "sans_entete": "en-tête de page indisponible",
    "module_indisponible": "préchargement de module indisponible",
    "budget_commun": "budget interpages dépassé",
    "page_non_confirmee": "aucune seconde page de confirmation",
    "page_privee": "politique du document incompatible",
    "politique_inconnue": "politique du document indisponible",
    "page_chargee": "page déjà chargée",
}
DEPENDENCY_SKIPS = {
    **REQUEST_SKIPS,
    **{key: SKIPS[key] for key in (
        "cookie_reponse", "piece_jointe", "prive", "no_store", "no_cache", "cache_non_public",
        "public_absent", "cache_valide", "variation", "accept_incompatible", "partage_absent",
        "partage_limite", "partage_identifiants", "politique_origine", "taille_inconnue",
        "plage_inattendue", "cache", "statut", "format", "reseau", "redirection", "economie")},
    "expiration": "observation expirée", "methode": "méthode autre que GET", "entetes_absents": "en-têtes indisponibles",
    "en_cours": "en cours au relevé", "revalidation": "requête conditionnelle",
    "meme_origine": "même origine que le document", "limite_reponses": "limite de réponses atteinte",
    "masquee": "onglet masqué", "page_parametree": "page avec paramètres",
    "sans_element": "élément correspondant absent", "limite_dom": "limite d’analyse de la page",
    "doublon": "plusieurs demandes du même fichier", "fragment": "lien avec fragment",
    "identifiants": "élément avec identifiants", "integrite": "empreinte d’intégrité",
    "nonce": "nonce de sécurité", "referent": "politique de référent spécifique",
    "asynchrone": "script asynchrone", "module": "module non pris en charge ou nomodule",
    "module_imports": "dépendances du module incertaines", "module_version": "module sans version reconnue",
    "type_script": "type de script incompatible", "priorite_basse": "faible priorité",
    "apres_dom": "script découvert après DOMContentLoaded", "media": "média CSS inactif",
    "desactive": "élément désactivé", "anonyme_absent": "mode anonyme absent",
    "sans_chrono": "chronologie indisponible", "precoce": "déjà découverte tôt",
    "police_prechargee": "police déjà préchargée", "police_tardive": "police demandée après le chargement",
    "confirmation_police": "seconde demande de police attendue", "quota_famille": "plafond de la famille",
    "quota_fichiers": "trois fichiers déjà retenus", "budget": "budget de 384 Kio épuisé",
    "redirection_http": "redirection HTTP",
    "redirection_interne": "redirection sans réponse HTTP 3xx",
    "redirection_cache": "redirection en cache",
    "redirection_refusee": "chaîne de redirection non admissible",
    "url_modifiee": "adresse de réponse différente",
    "statut_3xx": "statut 3xx sans redirection confirmée",
}


def version(event):
    if event.keys() in (PAGE_V8, IMAGE_V8, VIEW_V8, ACTIVITY):
        return 8
    if event.keys() in (PAGE_V7, IMAGE_V7, VIEW):
        return 7
    if event.keys() in (PAGE_V6, IMAGE_V6):
        return 6
    if event.keys() in (PAGE_V5, IMAGE_V5):
        return 5
    if event.keys() in (PAGE_V4, IMAGE_V4):
        return 4
    if event.keys() in (PAGE_V3, IMAGE_V3):
        return 3
    return 2 if event.keys() in (PAGE_V2, IMAGE_V2) else 1


def path():
    root = Path(os.environ.get("XDG_STATE_HOME") or "")
    if not root.is_absolute():
        root = Path.home() / ".local/state"
    return root / APP_ID / CURRENT


def count(n, maximum=2**53 - 1):
    return type(n) is int and 0 <= n <= maximum


def _coverage(event):
    if "images_examinees" not in event:
        return True
    n = event["images_examinees"]
    secondary = event["motifs_secondaires"]
    excluded = sum(event["exclusions"].values())
    return (event["nouvelles_admissions"] <= event["admissibles"] <= n
            and event["images_externes"] <= n and excluded <= n
            and (event["mode"] == "actif" or (n == 0 and event["icones"] == 0))
            and type(secondary) is dict and secondary.keys() <= SKIPS.keys()
            and all(count(v, excluded) for v in secondary.values()))


def _render(event):
    if "rendu" not in event:
        return True
    data = event["rendu"]
    if (type(data) is not dict or data.keys() != RENDER
            or not all(count(data[k]) for k in RENDER - {"familles"})
            or data["tronque"] > 1 or event["attentes_rendu"] > event["mises_en_file"]):
        return False
    families = data["familles"]
    if type(families) is not dict or families.keys() != FAMILIES.keys():
        return False
    for row in families.values():
        if type(row) is not dict or row.keys() != FAMILY or not all(count(v) for v in row.values()):
            return False
        if (row["avant"] > row["nombre"] or row["inconnues"] > row["nombre"]
                or row["actif_ms"] > event["fcp_ms"] or (not event["fcp_ms"] and row["avant"])):
            return False
    def total(k):
        return sum(row[k] for row in families.values())
    return (total("nombre") == event["ressources"] and total("inconnues") == event["tailles_nulles"]
            and total("anticipes") == event["prechargements"]
            and total("octets") + data["html_octets"] == event["octets_visibles"])


def _decisions(event):
    if "decisions" not in event:
        return True
    data = event["decisions"]
    if type(data) is not dict or data.keys() != set(DEPENDENCIES):
        return False
    for key, row in data.items():
        if (type(row) is not dict or row.keys() != DECISION_KEYS
                or not all(count(row[k]) for k in DECISION_COUNTS)):
            return False
        for field, allowed in (("exclusions", DEPENDENCY_SKIPS), ("non_lancees", NOT_SENT)):
            reasons = row[field]
            if (type(reasons) is not dict or not reasons.keys() <= allowed.keys()
                    or not all(count(n) and n > 0 for n in reasons.values())):
                return False
        launched = event["rendu"]["familles"][key]["anticipes"]
        limit = 3 if key == "css" else 1
        if (row["examinees"] != row["retenues"] + sum(row["exclusions"].values())
                or row["proposees"] != launched + sum(row["non_lancees"].values())
                or not row["nouvelles"] <= row["retenues"] <= limit
                or row["lancees_nouvelles"] > launched or row["proposees"] > limit
                or (event["mode"] == "temoin" and (row["examinees"] or row["proposees"]))
                or (event["onglet_masque"] and row["retenues"])):
            return False
    return (sum(row["proposees"] for row in data.values()) <= 3
            and sum(row["retenues"] for row in data.values()) <= 3)


def _counters(data, fields):
    return type(data) is dict and data.keys() == set(fields) and all(count(n) for n in data.values())


def _diagnostics(event):
    if "trafic" not in event:
        return True
    nav, hints = event["navigation"], event["anticipation"]
    if not (_counters(event["trafic"], TRAFFIC) and _counters(nav, NAVIGATION)
            and _counters(hints, PREDICTION)):
        return False
    return (nav["mesuree"] <= 1 and (nav["mesuree"] or not any(nav.values()))
            and nav["avant_requete_ms"] <= event["ttfb_ms"]
            and nav["redirections_ms"] + nav["autre_ms"] <= nav["avant_requete_ms"]
            and nav["tls_ms"] <= event["connexion_ms"]
            and hints["communs_retrouves"] <= min(hints["communs"], event["retrouves"])
            and hints["communs"] <= min(2, event["prechargements"])
            and bool(hints["communs"]) == bool(hints["octets_communs"])
            and hints["octets_communs"] <= 128 * 1024
            and hints["octets_sans_correspondance"] <= 384 * 1024
            and hints["rediriges"] <= event["prechargements"]
            and hints["redirections_retenues"] <= sum(g["retenues"] for g in event["decisions"].values())
            and hints["origines_tardives"] <= hints["origines_apprises"] <= 2
            and max(hints["origines_retrouvees"], hints["avant_html"]) <= event["preconnexions"]
            and (event["mode"] == "actif" or not (any(hints.values()) or event["preconnexions"]
                                                 or event["prechargements"])))


def _view(event):
    if (event["mode"] not in MODES or event["issue"] not in VIEW_ENDS
            or not all(count(event[k]) for k in VIEW_COUNTS)):
        return False
    duration, stable = event["duree_ms"], event["stable_ms"]
    if "tronque_dom" in event:
        if (not all(count(event[k]) for k in VIEW_EXTRA)
                or max(event["tronque_dom"], event["tronque_reseau"]) != event["tronque"]
                or event["donnees_recentes"] > 128 or event["donnees_chevauchees"] > 512
                or event["chevauchement_ms"] > duration
                or (event["chevauchement_ms"] and not event["donnees_chevauchees"])):
            return False
    return (duration <= 8000 and event["tronque"] <= 1 and event["ressources"] <= 512
            and event["modules"] <= event["js"]
            and event["js"] + event["donnees"] + event["css"] <= event["ressources"]
            and (not event["actif_js_ms"] or event["js"] > 0)
            and (not event["actif_donnees_ms"] or event["donnees"] > 0)
            and max(event["actif_js_ms"], event["actif_donnees_ms"]) <= duration
            and (event["mode"] == "actif" or event["attentes_images"] == 0)
            and bool(stable) == (event["issue"] == "stable")
            and (not stable or 0 < event["premier_ms"] <= stable <= duration)
            and event["premier_ms"] <= duration
            and (not event["controle_ms"] or 0 < event["premier_ms"] <= event["controle_ms"] <= (stable or duration)))


def valid(event):
    """Reject free text, headers and page data."""
    if type(event) is not dict:
        return False
    if event == {"type": "demarrage"}:
        return True
    if not isinstance(event.get("page"), str) or not re.fullmatch(r"[0-9a-f]{32}", event["page"]):
        return False
    if event.keys() == ACTIVITY and event["type"] == "activite":
        return (event["mode"] in MODES and event["phase"] in ("suite", "interrompue")
                and _counters(event["trafic"], TRAFFIC) and sum(event["trafic"].values()) > 0)
    if event.keys() in (VIEW, VIEW_V8) and event["type"] == "vue":
        return _view(event)
    if event.keys() in (PAGE, PAGE_V2, PAGE_V3, PAGE_V4, PAGE_V5, PAGE_V6, PAGE_V7, PAGE_V8) and event["type"] == "page":
        skips = event["exclusions"]
        return (event["mode"] in MODES and type(skips) is dict and skips.keys() <= SKIPS.keys()
                and all(count(v) for v in skips.values())
                and all(count(event[k]) for k in event.keys() - {"type", "page", "mode", "exclusions",
                                                                "motifs_secondaires", "rendu", "decisions",
                                                                "trafic", "navigation", "anticipation"})
                and _coverage(event) and _render(event) and _decisions(event) and _diagnostics(event)
                and ("modules" not in event or (
                    event["modules"] <= event["rendu"]["familles"]["js"]["nombre"]
                    and event["modules_anticipes"] <= event["rendu"]["familles"]["js"]["anticipes"]
                    and not (event["onglet_masque"] and event["controle_ms"])))
                and event.get("preconnexions", 0) <= 2 and event.get("retrouves", 0) <= event["prechargements"]
                and event.get("onglet_masque", 0) <= 1
                and event.get("reprises", 0) <= event.get("mises_en_file", 0)
                and event.get("octets_retenus", 0) <= 384 * 1024
                and event.get("hors_budget", 0) <= (176 if "decisions" in event else 48)
                and event.get("supplement_768", 0) <= min(3, event.get("hors_budget", 0))
                and bool(event.get("hors_budget")) == bool(event.get("octets_hors_budget"))
                and event["tailles_nulles"] <= event["ressources"] and event["prechargements"] <= 3)
    if event.keys() in (IMAGE, IMAGE_V2, IMAGE_V3, IMAGE_V4, IMAGE_V5, IMAGE_V6, IMAGE_V7, IMAGE_V8) and event["type"] == "image":
        return (isinstance(event["issue"], str) and event["issue"] in OUTCOMES
                and all(count(event[k]) for k in event.keys() - {"type", "page", "issue"})
                and event.get("externe", 0) <= 1 and event.get("temporisation", 0) <= 1
                and event.get("prioritaire", 0) <= 1 and event.get("file_ms", 0) <= 2500
                and event.get("nouvelle_admission", 0) <= 1 and event.get("attente_rendu", 0) <= 1
                and event.get("attente_vue", 0) <= event.get("attente_rendu", 0)
                and event.get("apres_bilan", 0) <= 1
                and event.get("sonde_octets", 0) <= event["octets_attendus"] // 4
                and 1 <= event["octets_attendus"] <= 16 * 1024**2 and event["requetes"] <= 2
                and event["octets_inseres"] <= event["octets_lus"]
                and (event["issue"] in ("assemble", "filtre") or event["octets_inseres"] == 0))
    return False


@contextmanager
def locked():
    folder = path().parent
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError("Le répertoire du journal doit être privé.")
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield fd
    finally:
        os.close(fd)


def _check(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_nlink != 1 or info.st_mode & 0o077):
        raise PermissionError("Fichier de journal non reconnu.")


def _size(folder, name):
    try:
        info = os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return 0
    _check(info)
    return info.st_size


def record(event):
    if not valid(event):
        return False
    stamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    schema = version(event)
    line = json.dumps({"schema": schema, "utc": stamp, **event}, separators=(",", ":")).encode() + b"\n"
    with locked() as folder:
        if _size(folder, CURRENT) + len(line) > MAX_BYTES:
            _size(folder, PREVIOUS)
            os.replace(CURRENT, PREVIOUS, src_dir_fd=folder, dst_dir_fd=folder)
        fd = os.open(CURRENT, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                     0o600, dir_fd=folder)
        try:
            _check(os.fstat(fd))
            return os.write(fd, line) == len(line)
        finally:
            os.close(fd)


def clear():
    with locked() as folder:
        for name in (PREVIOUS, CURRENT):
            _size(folder, name)
            try:
                os.unlink(name, dir_fd=folder)
            except FileNotFoundError:
                pass


def _lines():
    # Release the lock before computing statistics.
    data = []
    with locked() as folder:
        for name in (PREVIOUS, CURRENT):
            if not _size(folder, name):
                continue
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
            with os.fdopen(fd, "rb") as stream:
                _check(os.fstat(fd))
                data.extend(stream.read(MAX_BYTES).splitlines())
    return data


def _periods(samples, include_zero=False):
    times = sorted(v for v in samples if v > 0 or include_zero)
    n = len(times)
    # Use the same order for the median and the nearest-rank percentile.
    middle = round((times[(n - 1) // 2] + times[n // 2]) / 2) if n else None
    return {"n": n, "mediane_ms": middle, "p90_ms": times[math.ceil(n * .9) - 1] if n else None}


def _render_summary(rows):
    timings = {k: _periods(p["rendu"][k] for p in rows) for k in STAGES}
    groups = {}
    for key in FAMILIES:
        items = [p["rendu"]["familles"][key] for p in rows]
        totals = {k: sum(item[k] for item in items)
                  for k in ("nombre", "avant", "inconnues", "octets", "anticipes")}
        # Distinguish missing first paint from a zero duration.
        values = [item["actif_ms"] for p, item in zip(rows, items) if p["fcp_ms"] and item["nombre"]]
        groups[key] = {**totals, "actif_ms": _periods(values, include_zero=True),
                       "fin_ms": _periods(i["fin_ms"] for i in items)}
    return {**timings, "familles": groups, "tronque": sum(p["rendu"]["tronque"] for p in rows),
            "html_octets": sum(p["rendu"]["html_octets"] for p in rows),
            "attentes_rendu": sum(p["attentes_rendu"] for p in rows)}


def _decision_summary(rows):
    result = {}
    for name in DEPENDENCIES:
        items = [p["decisions"][name] for p in rows]
        totals = {k: sum(item[k] for item in items) for k in DECISION_COUNTS}
        totals["lancees"] = sum(p["rendu"]["familles"][name]["anticipes"] for p in rows)
        for field, labels in (("exclusions", DEPENDENCY_SKIPS), ("non_lancees", NOT_SENT)):
            reasons = Counter()
            for item in items:
                reasons.update(item[field])
            totals[field] = {labels[k]: n for k, n in reasons.most_common()}
        result[name] = totals
    return result


def _view_summary(rows):
    finished = [r for r in rows if r["issue"] == "stable"]
    complete = [r for r in finished if not r["tronque"]]
    return {"nombre": len(rows), "issues": dict(Counter(r["issue"] for r in rows)),
            "documents": len({v["page"] for v in rows}),
            "stable_complet_ms": _periods(r["stable_ms"] for r in complete),
            "chevauchement_ms": _periods(r["chevauchement_ms"] for r in finished if r.get("donnees_chevauchees")),
            **{k: sum(v.get(k, 0) for v in rows) for k in sorted(VIEW_EXTRA - {"chevauchement_ms"})},
            **{k: _periods(r[k] for r in finished) for k in ("premier_ms", "controle_ms", "stable_ms")},
            **{k: sum(r[k] for r in rows) for k in ("js", "modules", "css", "donnees", "octets_visibles",
                                                     "attentes_images", "tronque", "ressources")},
            **{k: _periods((r[k] for r in finished if r[family]), include_zero=True)
               for k, family in (("actif_js_ms", "js"), ("actif_donnees_ms", "donnees"))}}


def _diagnostic_summary(rows, activity):
    def traffic(items):
        return {k: sum(r["trafic"][k] for r in items) for k in TRAFFIC}

    nav = [r["navigation"] for r in rows if r["navigation"]["mesuree"]]
    foreground = [r for r in rows if not r["onglet_masque"]]
    return {"initial": traffic(rows),
            **{phase: traffic([r for r in activity if r["phase"] == phase]) for phase in ("suite", "interrompue")},
            "navigation": {**{k: _periods((r[k] for r in nav), include_zero=True) for k in NAV_TIMES},
                           "attente_ms": _periods((p["attente_ms"] for p in rows if p["navigation"]["mesuree"]),
                                                   include_zero=True)},
            "redirections": sum(r["redirections"] for r in nav),
            "anticipation": {k: sum(p["anticipation"][k] for p in rows) for k in sorted(PREDICTION)},
            "premier_plan": {"pages": len(foreground),
                             **{k: _periods(p[k] for p in foreground) for k in ("ttfb_ms", "fcp_ms", "charge_ms")}}}


def summary():
    batches = {i: [] for i in range(1, 9)}
    invalid = 0
    for line in _lines():
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            event = None
        if not isinstance(event, dict) or not isinstance(event.pop("utc", None), str):
            invalid += 1
            continue
        schema = event.pop("schema", None)
        if type(schema) is not int or not valid(event) or schema != version(event):
            invalid += 1
            continue
        if event["type"] != "demarrage":
            batches[schema].append(event)
    # Keep measurements from previous schema versions separate.
    schema = max((key for key, rows in batches.items() if rows), default=1)
    pages = {mode: [] for mode in MODES}
    views = {mode: [] for mode in MODES}
    activity = {mode: [] for mode in MODES}
    skips, secondary, outcomes = Counter(), Counter(), Counter()
    read = inserted = requests = external = stopped = added = late = 0
    for event in batches[schema]:
        if event["type"] == "page":
            pages[event["mode"]].append(event)
            skips.update(event["exclusions"])
            secondary.update(event.get("motifs_secondaires", {}))
        elif event["type"] == "vue":
            views[event["mode"]].append(event)
        elif event["type"] == "activite":
            activity[event["mode"]].append(event)
        elif event["type"] == "image":
            late += event.get("apres_bilan", 0)
            outcomes[event["issue"]] += 1
            read += event["octets_lus"]
            inserted += event["octets_inseres"]
            requests += event["requetes"]
            external += int(event.get("externe", 0) and event["issue"] == "assemble")
            added += int(event.get("nouvelle_admission", 0) and event["issue"] == "assemble")
            stopped += event.get("temporisation", 0)
    modes = {mode: {"pages": len(rows),
                    "diagnostic": _diagnostic_summary(rows, activity[mode]) if schema >= 8 else None,
                    "vues": _view_summary(views[mode]) if schema >= 7 else None,
                    "controle_ms": _periods(p.get("controle_ms", 0) for p in rows),
                    "modules": sum(p.get("modules", 0) for p in rows),
                    "modules_anticipes": sum(p.get("modules_anticipes", 0) for p in rows),
                    "decisions": _decision_summary(rows) if schema >= 6 else None,
                    "rendu": _render_summary(rows) if schema >= 5 else None,
                    "images_visibles_ms": _periods(p.get("images_visibles_ms", 0) for p in rows),
                    **{k: sum(p.get(k, 0) for p in rows) for k in ("mises_en_file", "reprises", "prioritaires", *sorted(COVERAGE))},
                    **{k: _periods(p[k] for p in rows) for k in ("ttfb_ms", "fcp_ms", "charge_ms")},
                    "prechargements": sum(p["prechargements"] for p in rows),
                    "pages_hors_budget": sum(bool(p.get("hors_budget")) for p in rows),
                    **{k: sum(p.get(k, 0) for p in rows) for k in sorted(BUDGET)},
                    **{k: sum(p.get(k, 0) for p in rows) for k in
                       ("images_externes", "preconnexions", "retrouves", "onglet_masque", "tailles_nulles", "ressources")},
                    **{k: _periods((p[k] for p in rows if k in p), include_zero=True)
                       for k in ("dns_ms", "connexion_ms", "attente_ms")},
                    "octets_visibles": sum(p["octets_visibles"] for p in rows)}
             for mode, rows in pages.items()}
    return {"schema": schema, "anciens": sum(len(rows) for key, rows in batches.items() if key < schema),
            "modes": modes, "images": sum(outcomes.values()) - outcomes["rapide"],
            "assemblages": outcomes["assemble"], "externes_assemblees": external,
            "temporisations": stopped, "rapides": outcomes["rapide"],
            "nouveaux_assemblages": added, "images_apres_bilan": late,
            "motifs_secondaires": {SKIPS[k]: n for k, n in secondary.most_common()},
            "requetes": requests, "octets_lus": read, "octets_inseres": inserted,
            "octets_inutilises": read - inserted, "lignes_ignorees": invalid,
            "replis": {OUTCOMES[k]: n for k, n in outcomes.most_common() if k not in ("assemble", "rapide")},
            "exclusions": {SKIPS[k]: n for k, n in skips.most_common()}}


def _display_diagnostics(data, views):
    visible = data["premier_plan"]
    print(f"  Premier plan · {visible['pages']} chargements restés visibles")
    for k, label in (("ttfb_ms", "Premier octet"), ("fcp_ms", "Premier affichage"), ("charge_ms", "Fin")):
        metric = visible[k]
        if metric["n"]:
            print(f"    {label} · médiane {metric['mediane_ms']} ms · p90 {metric['p90_ms']} ms")
    for k, label in (("initial", "Avant le bilan"), ("suite", "Après le bilan"), ("interrompue", "Sans bilan")):
        counts = data[k]
        if sum(counts.values()):
            print(f"  {label} · {sum(counts.values())} départs HTTP(S) · " +
                  " · ".join(f"{n} {name}" for name, n in counts.items() if n))
    if data["navigation"]["avant_requete_ms"]["n"]:
        print(f"  Avant la requête du document · {data['redirections']} redirections visibles au total")
        for k, name in zip(NAV_TIMES, ("Délai total", "Redirections", "TLS dans la connexion", "Autres délais")):
            metric = data["navigation"][k]
            print(f"    {name} · médiane {metric['mediane_ms']} ms · p90 {metric['p90_ms']} ms")
    a = data["anticipation"]
    print(f"  Fichiers communs · {a['communs_retrouves']} retrouvés sur {a['communs']} lancés · "
          f"{a['octets_communs']} octets prévus")
    print(f"  Redirections publiques · {a['redirections_retenues']} retenues · {a['rediriges']} anticipées")
    print(f"  Préconnexions · {a['origines_apprises']} origines retenues dont {a['origines_tardives']} "
          f"sans élément · {a['avant_html']} avant le HTML · {a['origines_retrouvees']} origines revues")
    print(f"  Préchargements sans correspondance · {a['octets_sans_correspondance']} octets estimés")
    if views["nombre"]:
        print(f"  Vues sur {views['documents']} documents · {views['tronque_dom']} relevés DOM partiels · "
              f"{views['tronque_reseau']} relevés réseau partiels")
        print(f"  Appels de données avant transition · {views['donnees_recentes']} déjà terminés · "
              f"{views['donnees_chevauchees']} terminés pendant la vue")
        full = views["stable_complet_ms"]
        if full["n"]:
            print(f"  Vues stables complètes · médiane {full['mediane_ms']} ms sur {full['n']} vues")


def display(report):
    print(f"Journal Firefox d’Élan — {path()}")
    if report["anciens"]:
        print(f"Anciennes mesures conservées hors bilan · {report['anciens']}")
    for mode, label in (("actif", "Élan actif"), ("temoin", "Mode témoin")):
        group = report["modes"][mode]
        print(f"\n{label} · {group['pages']} page(s)")
        for key, name in (("ttfb_ms", "Premier octet"), ("fcp_ms", "Premier affichage"),
                          ("images_visibles_ms", "Chargement des images visibles"),
                          ("charge_ms", "Page chargée"), ("dns_ms", "DNS"), ("connexion_ms", "Connexion"),
                          ("attente_ms", "De la requête au premier octet")):
            metric = group[key]
            if metric["n"]:
                print(f"  {name} · médiane {metric['mediane_ms']} ms · "
                      f"p90 {metric['p90_ms']} ms · {metric['n']} mesures")
        print(f"  {group['prechargements']} préchargements · {group['octets_visibles']} octets visibles")
        if group.get("diagnostic") and (group["pages"] or group["vues"]["nombre"] or
                any(sum(group["diagnostic"][k].values()) for k in ("suite", "interrompue"))):
            _display_diagnostics(group["diagnostic"], group["vues"])
        if group["vues"] is not None:
            views = group["vues"]
            print(f"  Au démarrage · {group['modules']} modules repérés · {group['modules_anticipes']} anticipés")
            print(f"  Vues internes · {views['stable_ms']['n']} stabilisées sur {views['nombre']} · "
                  f"{views['js']} scripts dont {views['modules']} modules · {views['donnees']} appels de données · "
                  f"{views['attentes_images']} découpages différés")
            for name, metric in (("Contrôle visible au démarrage", group["controle_ms"]),
                                 ("Premier changement visible", views["premier_ms"]),
                                 ("Contrôle visible dans la vue", views["controle_ms"]),
                                 ("Stabilisation estimée", views["stable_ms"]),
                                 ("Activité JavaScript réseau", views["actif_js_ms"]),
                                 ("Activité des appels de données", views["actif_donnees_ms"])):
                if metric["n"]:
                    print(f"    {name} · médiane {metric['mediane_ms']} ms · "
                          f"p90 {metric['p90_ms']} ms · {metric['n']} mesures")
        if report["schema"] >= 5 and group["pages"]:
            render = group["rendu"]
            for key, name in STAGES.items():
                metric = render[key]
                if metric["n"]:
                    print(f"  {name} · médiane {metric['mediane_ms']} ms · "
                          f"p90 {metric['p90_ms']} ms · {metric['n']} mesures")
            print(f"  HTML · {render['html_octets']} octets visibles · "
                  f"{render['attentes_rendu']} aides aux images différées pour le rendu")
            print("  Transferts avant le premier affichage · durées médianes non cumulables")
            for key, name in FAMILIES.items():
                item = render["familles"][key]
                if not item["nombre"] and not item["anticipes"]:
                    continue
                metric = item["actif_ms"]
                ms = str(metric["mediane_ms"]) + " ms" if metric["n"] else "—"
                print(f"    {name} · {item['nombre']} ressources · {item['avant']} commencées avant affichage "
                      f"· {ms} sur {metric['n']} pages · {item['octets']} octets visibles "
                      f"· {item['inconnues']} tailles nulles · {item['anticipes']} préchargements")
            if render["tronque"]:
                print(f"  Relevés de ressources incomplets · {render['tronque']}")
        if group["decisions"] and mode == "actif" and group["pages"]:
            print("  Choix des préchargements · en mode actif")
            for key, item in group["decisions"].items():
                print(f"    {FAMILIES[key]} · {item['retenues']} retenues sur {item['examinees']} requêtes "
                      f"pour une prochaine visite · {item['nouvelles']} grâce aux nouvelles règles")
                for label, n in item["exclusions"].items():
                    print(f"      {n:>4}  {label}")
                print(f"    Préchargements demandés · {item['lancees']} sur {item['proposees']} prévus "
                      f"· {item['lancees_nouvelles']} grâce aux nouvelles règles")
                for label, n in item["non_lancees"].items():
                    print(f"      {n:>4}  {label}")
        if report["schema"] >= 4 and mode == "actif":
            print(f"  {group['admissibles']} admissibles sur {group['images_examinees']} requêtes d’images "
                  f"· {group['nouvelles_admissions']} admises par les nouvelles règles")
            print(f"  {group['icones']} requêtes favicon.ico comptées séparément")
        if report["schema"] >= 3 and mode == "actif":
            print(f"  {group['prioritaires']} images prioritaires · {group['mises_en_file']} mises en file "
                  f"· {group['reprises']} reprises")
        if report["schema"] >= 2:
            print(f"  {group['preconnexions']} préconnexions demandées · "
                  f"{group['retrouves']} fichiers préchargés retrouvés sur la page")
            print(f"  {group['images_externes']} requêtes d’images externes observées · "
                  f"{group['tailles_nulles']} tailles nulles sur {group['ressources']} ressources")
            if mode == "actif":
                print(f"  Budget de 384 Kio · {group['hors_budget']} fichiers écartés "
                      f"({group['octets_hors_budget']} octets) sur {group['pages_hors_budget']} pages")
                print(f"  Simulation à 768 Kio · {group['supplement_768']} fichiers supplémentaires possibles")
    print(f"\nImages assemblées · {report['assemblages']} sur {report['images']} tentatives")
    if report["schema"] >= 8:
        print(f"  Relevés d’images commencés après le bilan · {report['images_apres_bilan']}")
    if report["schema"] >= 4:
        print(f"Assemblages rendus possibles par les nouvelles règles · {report['nouveaux_assemblages']}")
    if report["schema"] >= 2:
        print(f"Dont {report['externes_assemblees']} externes · {report['temporisations']} mises en attente "
              f"· {report['rapides']} flux déjà rapides")
    print(f"Plages · {report['requetes']} requêtes · {report['octets_lus']} octets lus · "
          f"{report['octets_inutilises']} non utilisés")
    for key, title in (("replis", "Retours au flux initial"), ("exclusions", "Images écartées"),
                       ("motifs_secondaires", "Autres obstacles sur les mêmes requêtes écartées")):
        if report[key]:
            print(title)
            for reason, number in report[key].items():
                print(f"  {number:>5}  {reason}")
    if report["lignes_ignorees"]:
        print(f"Lignes illisibles ignorées · {report['lignes_ignorees']}")
    print("Compare des pages similaires. Le volume visible ne mesure pas toute la consommation réseau.")
