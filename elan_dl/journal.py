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
TRAFFIC_KEYS = frozenset(TRAFFIC)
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
STRATEGIES = {"demande": "À la demande", "priorite": "Priorité sans préchargement",
              "anticipation": "Préchargement", "mixte": "Préchargement et priorité", "temoin": "Témoin"}
ORDER = ("rafales", "examinees", "prioritaires", "differees", "avec_dependance", "avec_application",
         "expirees", "replis")
ORDER_KEYS = {*ORDER, "attente_max_ms"}
ORDER_INITIAL = ORDER_KEYS - {"avec_application"}  # 0.11.0 used a single kind of visible priority.
PAGE_V9 = PAGE_V8 | {"strategie", "ordonnancement"}
ACTIVITY_V9 = ACTIVITY | {"strategie", "ordonnancement"}
IMAGE_V9 = IMAGE_V8 | {"strategie"}
VIEW_V9 = VIEW_V8 | {"strategie"}
VIEW_ENDS = ("stable", "remplacee", "masquee", "quitte", "expiration")
DEPENDENCIES = ("js", "css", "polices")
DEPENDENCY_KEYS = frozenset(DEPENDENCIES)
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
    if event.keys() in (PAGE_V9, ACTIVITY_V9, IMAGE_V9, VIEW_V9):
        return 9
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
    resources = unknown = preloads = 0
    size = data["html_octets"]
    for row in families.values():
        if not _counters(row, FAMILY):
            return False
        if (row["avant"] > row["nombre"] or row["inconnues"] > row["nombre"]
                or row["actif_ms"] > event["fcp_ms"] or (not event["fcp_ms"] and row["avant"])):
            return False
        resources += row["nombre"]
        unknown += row["inconnues"]
        preloads += row["anticipes"]
        size += row["octets"]
    return (resources == event["ressources"] and unknown == event["tailles_nulles"]
            and preloads == event["prechargements"] and size == event["octets_visibles"])


def _decisions(event):
    if "decisions" not in event:
        return True
    data = event["decisions"]
    if type(data) is not dict or data.keys() != DEPENDENCY_KEYS:
        return False
    proposed = retained = 0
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
        proposed += row["proposees"]
        retained += row["retenues"]
    return proposed <= 3 and retained <= 3


def _counters(data, fields):
    return type(data) is dict and data.keys() == fields and all(map(count, data.values()))


def _dispatch(event):
    strategy = event.get("strategie")
    if (not isinstance(strategy, str) or strategy not in STRATEGIES
            or (strategy == "temoin") != (event.get("mode") == "temoin")):
        return False
    if "ordonnancement" not in event:
        return True
    order = event["ordonnancement"]
    if not (_counters(order, ORDER_KEYS) or _counters(order, ORDER_INITIAL)):
        return False
    if strategy not in ("priorite", "mixte"):
        return not any(order.values())
    count, batches, held = order["examinees"], order["rafales"], order["differees"]
    return (3 * batches <= count <= 64 * batches
            and order["prioritaires"] + held + order["replis"] <= count
            and order["expirees"] <= held and order["avec_dependance"] + order.get("avec_application", 0) <= held
            and bool(order["prioritaires"]) == (held > order["avec_dependance"])
            and (held > 0 or not order["attente_max_ms"]))


def _diagnostics(event):
    if "trafic" not in event:
        return True
    nav, hints = event["navigation"], event["anticipation"]
    if not (_counters(event["trafic"], TRAFFIC_KEYS) and _counters(nav, NAVIGATION)
            and _counters(hints, PREDICTION)):
        return False
    if event.get("strategie") in ("demande", "priorite") and (
            event["prechargements"] or event["preconnexions"] or event["octets_retenus"]
            or any(hints.values()) or any(g["examinees"] for g in event["decisions"].values())):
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
    if "strategie" in event and not _dispatch(event):
        return False
    if event.keys() in (ACTIVITY, ACTIVITY_V9) and event["type"] == "activite":
        return (event["mode"] in MODES and event["phase"] in ("suite", "interrompue")
                and _counters(event["trafic"], TRAFFIC_KEYS)
                and (any(event["trafic"].values()) or bool(event.get("ordonnancement", {}).get("rafales"))))
    if event.keys() in (VIEW, VIEW_V8, VIEW_V9) and event["type"] == "vue":
        return _view(event)
    if event.get("type") == "page" and event.keys() in (
            PAGE, PAGE_V2, PAGE_V3, PAGE_V4, PAGE_V5, PAGE_V6, PAGE_V7, PAGE_V8, PAGE_V9):
        skips = event["exclusions"]
        return (event["mode"] in MODES and type(skips) is dict and skips.keys() <= SKIPS.keys()
                and all(count(v) for v in skips.values())
                and all(count(event[k]) for k in event.keys() - {"type", "page", "mode", "exclusions",
                                                                "motifs_secondaires", "rendu", "decisions",
                                                                "trafic", "navigation", "anticipation",
                                                                "strategie", "ordonnancement"})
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
    if event.get("type") == "image" and event.keys() in (
            IMAGE, IMAGE_V2, IMAGE_V3, IMAGE_V4, IMAGE_V5, IMAGE_V6, IMAGE_V7, IMAGE_V8, IMAGE_V9):
        return (isinstance(event["issue"], str) and event["issue"] in OUTCOMES
                and all(count(event[k]) for k in event.keys() - {"type", "page", "issue", "strategie"})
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


def _snapshot():
    # Release the lock before computing statistics.
    data = []
    with locked() as folder:
        for name in (PREVIOUS, CURRENT):
            if not _size(folder, name):
                data.append(b"")
                continue
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
            with os.fdopen(fd, "rb") as stream:
                _check(os.fstat(fd))
                data.append(stream.read(MAX_BYTES))
    return data


def _lines():
    return (line for part in _snapshot() for line in part.splitlines())


def _middle(ordered):
    n = len(ordered)
    return (ordered[(n - 1) // 2] + ordered[n // 2]) / 2


def _periods(times):
    # These lists belong to the accumulator. Keep their sorted prefix
    # across reports so a few appended samples require only a short merge.
    times.sort()
    n = len(times)
    # Use the same order for the median and the nearest-rank percentile.
    middle = round(_middle(times)) if n else None
    return {"n": n, "mediane_ms": middle, "p90_ms": times[math.ceil(n * .9) - 1] if n else None}


class _Metrics:
    """Sum known fields and retain only the numbers needed for exact quantiles."""

    def __init__(self, totals=(), timings=(), including_zero=()):
        self.totals = dict.fromkeys(totals, 0)
        self.timings = {key: [] for key in (*timings, *including_zero)}
        self.including_zero = including_zero

    def add(self, row):
        for key in self.totals:
            self.totals[key] += row.get(key, 0)
        for key, values in self.timings.items():
            value = row.get(key)
            if value or (value == 0 and key in self.including_zero):
                values.append(value)

    def report(self):
        return {**self.totals, **{key: _periods(values) for key, values in self.timings.items()}}


def _labelled(counts, labels):
    return {labels[k]: n for k, n in counts.most_common()}


class _Mode:
    def __init__(self, paint_bounds):
        self.bounds = [] if paint_bounds else None
        stages = ("ttfb_ms", "fcp_ms", "charge_ms")
        self.pages = self.foreground = self.over_budget = self.redirects = self.waits = 0
        self.page = _Metrics(("modules", "modules_anticipes", "mises_en_file", "reprises", "prioritaires",
                              *sorted(COVERAGE), "prechargements", *sorted(BUDGET), "images_externes",
                              "preconnexions", "retrouves", "onglet_masque", "tailles_nulles", "ressources",
                              "octets_visibles"), (*stages, "controle_ms", "images_visibles_ms"),
                             ("dns_ms", "connexion_ms", "attente_ms"))
        self.visible = _Metrics(timings=stages)
        self.nav = _Metrics(including_zero=(*NAV_TIMES, "attente_ms"))
        self.hints = _Metrics(sorted(PREDICTION))
        self.order = _Metrics(ORDER, ("attente_max_ms",))
        self.strategies = {}
        self.traffic = {key: _Metrics(TRAFFIC) for key in ("initial", "suite", "interrompue")}
        self.render = _Metrics(("tronque", "html_octets"), STAGES)
        self.families = {k: _Metrics(("nombre", "avant", "inconnues", "octets", "anticipes"),
                                    ("fin_ms",), ("actif_ms",)) for k in FAMILIES}
        self.choices = {k: _Metrics(DECISION_COUNTS) for k in DEPENDENCIES}
        self.skipped = {k: Counter() for k in DEPENDENCIES}
        self.not_sent = {k: Counter() for k in DEPENDENCIES}
        self.documents = set()
        self.issues = Counter()
        self.views = _Metrics((*sorted(VIEW_EXTRA - {"chevauchement_ms"}), "js", "modules", "css",
                               "donnees", "octets_visibles", "attentes_images", "tronque", "ressources"))
        self.stable = _Metrics(timings=("premier_ms", "controle_ms", "stable_ms", "stable_complet_ms",
                                        "chevauchement_ms"), including_zero=("actif_js_ms", "actif_donnees_ms"))

    def add_page(self, p):
        self.pages += 1
        self.page.add(p)
        if "strategie" in p:
            self.order.add(p["ordonnancement"])
            strategy = p["strategie"]
            if strategy not in self.strategies:
                self.strategies[strategy] = _Metrics(("pages", "visibles", "avec_decalage"),
                                                     ("ttfb_ms", "fcp_ms", "lcp_ms", "images_visibles_ms", "charge_ms"))
            row = {"pages": 1, "visibles": int(not p["onglet_masque"]),
                   "avec_decalage": int(not p["onglet_masque"] and bool(p["ordonnancement"]["differees"]))}
            if row["visibles"]:
                row.update(p, lcp_ms=p["rendu"]["lcp_ms"])
            self.strategies[strategy].add(row)
        # Pair timings before aggregating. The two histograms can describe
        # different pages, especially when a tab was hidden before paint.
        if (self.bounds is not None and p.get("onglet_masque") == 0
                and 0 < p["ttfb_ms"] <= p["fcp_ms"]):
            self.bounds.append(p["fcp_ms"] / p["ttfb_ms"])
        self.over_budget += bool(p.get("hors_budget"))
        if "rendu" in p:
            self.render.add(p["rendu"])
            self.waits += p["attentes_rendu"]
            for k, row in p["rendu"]["familles"].items():
                # Without a paint or a transfer, zero is not an observation.
                active = row["actif_ms"] if p["fcp_ms"] and row["nombre"] else None
                self.families[k].add(dict(row, actif_ms=active))
        for k, row in p.get("decisions", {}).items():
            self.choices[k].add(row)
            self.skipped[k].update(row["exclusions"])
            self.not_sent[k].update(row["non_lancees"])
        if "navigation" in p:
            self.traffic["initial"].add(p["trafic"])
            self.hints.add(p["anticipation"])
            if not p["onglet_masque"]:
                self.foreground += 1
                self.visible.add(p)
            if p["navigation"]["mesuree"]:
                self.redirects += p["navigation"]["redirections"]
                self.nav.add(dict(p["navigation"], attente_ms=p["attente_ms"]))

    def add_view(self, row):
        self.issues[row["issue"]] += 1
        self.documents.add(row["page"])
        self.views.add(row)
        if row["issue"] == "stable":
            self.stable.add(dict(row, stable_complet_ms=None if row["tronque"] else row["stable_ms"],
                                 actif_js_ms=row["actif_js_ms"] if row["js"] else None,
                                 actif_donnees_ms=row["actif_donnees_ms"] if row["donnees"] else None))

    def report(self, schema):
        result = {"pages": self.pages, "pages_hors_budget": self.over_budget, **self.page.report(),
                  "rendu": None, "decisions": None, "vues": None, "diagnostic": None}
        if self.bounds:
            result["plafond_affichage"] = dict(n=len(self.bounds), mediane=_middle(sorted(self.bounds)),
                                               dix_fois=sum(x >= 10 for x in self.bounds))
        if schema >= 5:
            result["rendu"] = {**self.render.report(), "attentes_rendu": self.waits,
                               "familles": {k: group.report() for k, group in self.families.items()}}
        if schema >= 6:
            result["decisions"] = {
                k: {**group.report(), "lancees": self.families[k].totals["anticipes"],
                    "exclusions": _labelled(self.skipped[k], DEPENDENCY_SKIPS),
                    "non_lancees": _labelled(self.not_sent[k], NOT_SENT)}
                for k, group in self.choices.items()}
        if schema >= 7:
            result["vues"] = {"nombre": sum(self.issues.values()), "issues": dict(self.issues),
                              "documents": len(self.documents), **self.views.report(), **self.stable.report()}
        if schema >= 8:
            result["diagnostic"] = {**{k: group.report() for k, group in self.traffic.items()},
                                    "navigation": self.nav.report(), "redirections": self.redirects,
                                    "anticipation": self.hints.report(),
                                    "premier_plan": {"pages": self.foreground, **self.visible.report()}}
        if schema >= 9:
            result["diagnostic"]["ordonnancement"] = self.order.report()
            result["diagnostic"]["strategies"] = {k: v.report() for k, v in self.strategies.items()}
        return result


class _Totals:
    def __init__(self, *, paint_bounds=False):
        self.paint_bounds = paint_bounds
        self.invalid = self.count = 0
        self.reset(1)

    def reset(self, schema):
        self.schema, self.older = schema, self.count
        self.modes = {key: _Mode(self.paint_bounds) for key in MODES}
        self.skips, self.secondary, self.outcomes = Counter(), Counter(), Counter()
        self.images = _Metrics(("requetes", "octets_lus", "octets_inseres"))
        self.external = self.added = self.late = self.stopped = 0

    def consume(self, lines):
        for line in lines:
            try:
                event = json.loads(line)
            except (ValueError, RecursionError):
                event = None
            if not isinstance(event, dict) or not isinstance(event.pop("utc", None), str):
                self.invalid += 1
                continue
            schema = event.pop("schema", None)
            if type(schema) is not int or not valid(event) or schema != version(event):
                self.invalid += 1
                continue
            if event["type"] == "demarrage":
                continue
            if schema > self.schema:
                self.reset(schema)
            self.count += 1
            if schema < self.schema:
                self.older += 1
            elif event["type"] == "page":
                self.modes[event["mode"]].add_page(event)
                self.skips.update(event["exclusions"])
                self.secondary.update(event.get("motifs_secondaires", {}))
            elif event["type"] == "vue":
                self.modes[event["mode"]].add_view(event)
            elif event["type"] == "activite":
                mode = self.modes[event["mode"]]
                mode.traffic[event["phase"]].add(event["trafic"])
                if "ordonnancement" in event:
                    mode.order.add(event["ordonnancement"])
            elif event["type"] == "image":
                self.images.add(event)
                self.outcomes[event["issue"]] += 1
                self.late += event.get("apres_bilan", 0)
                self.external += int(event.get("externe", 0) and event["issue"] == "assemble")
                self.added += int(event.get("nouvelle_admission", 0) and event["issue"] == "assemble")
                self.stopped += event.get("temporisation", 0)

    def report(self):
        images = self.images.report()
        return {"schema": self.schema, "anciens": self.older, "lignes_ignorees": self.invalid,
                "modes": {key: mode.report(self.schema) for key, mode in self.modes.items()},
                "images": sum(self.outcomes.values()) - self.outcomes["rapide"],
                "assemblages": self.outcomes["assemble"], "externes_assemblees": self.external,
                "temporisations": self.stopped, "rapides": self.outcomes["rapide"],
                "nouveaux_assemblages": self.added, "images_apres_bilan": self.late,
                "motifs_secondaires": _labelled(self.secondary, SKIPS), **images,
                "octets_inutilises": images["octets_lus"] - images["octets_inseres"],
                "replis": {OUTCOMES[k]: n for k, n in self.outcomes.most_common() if k not in ("assemble", "rapide")},
                "exclusions": _labelled(self.skips, SKIPS)}


def summary(*, paint_bounds=False):
    totals = _Totals(paint_bounds=paint_bounds)
    totals.consume(_lines())
    return totals.report()


class SummaryReader:
    """One sequential native connection. Never store file contents or a sidecar."""

    def __init__(self):
        self.totals = None
        self.size = 0
        self.signature = None

    def read(self):
        from hashlib import sha256

        # Other profiles can append, rotate or clear either file. Check both
        # files and permissions on every request, including equal-size edits.
        previous, current = _snapshot()
        prior = sha256(previous).digest()
        prefix = sha256(memoryview(current)[:self.size])
        reuse = (self.signature == (prior, prefix.digest()) and self.size <= len(current))
        # Any failure during ingestion forces a complete rebuild next time.
        self.signature = None
        if not reuse:
            self.totals = _Totals()
            self.totals.consume(previous.splitlines())
        self.totals.consume((current[self.size:] if reuse else current).splitlines())
        prefix.update(memoryview(current)[self.size:])
        self.size = len(current)
        # A partial or CR-terminated last line can change on a later append.
        if not current or current.endswith(b"\n"):
            self.signature = prior, prefix.digest()
        return self.totals.report()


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
    if "ordonnancement" in data:
        for strategy, row in data["strategies"].items():
            print(f"  {STRATEGIES[strategy]} · {row['visibles']} pages visibles sur {row['pages']} · "
                  f"dont {row['avec_decalage']} avec décalage au chargement")
            for k, label in (("ttfb_ms", "Premier octet"), ("fcp_ms", "Premier affichage"),
                             ("images_visibles_ms", "Images visibles"), ("lcp_ms", "Grand contenu visible"),
                             ("charge_ms", "Page chargée")):
                metric = row[k]
                if metric["n"]:
                    print(f"    {label} · médiane {metric['mediane_ms']} ms · "
                          f"p90 {metric['p90_ms']} ms · n={metric['n']}")
        q = data["ordonnancement"]
        if q["rafales"]:
            print(f"  Priorité avant envoi · {q['rafales']} rafales · {q['examinees']} requêtes examinées · "
                  f"{q['prioritaires']} prioritaires · {q['differees']} décalées")
            print(f"    Dont {q['avec_application']} pour une image et l’application · "
                  f"{q['avec_dependance']} pour une dépendance seule")
            print(f"    {q['expirees']} libérées au délai limite · {q['replis']} sans classement")
            delay = q["attente_max_ms"]
            if delay["n"]:
                print(f"    Décalage maximal par relevé · médiane {delay['mediane_ms']} ms · "
                      f"p90 {delay['p90_ms']} ms · n={delay['n']}")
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
        if bound := group.get("plafond_affichage"):
            factor = f"{bound['mediane']:.2f}".replace(".", ",")
            print(f"  Premier affichage à délai du premier octet constant · plafond théorique médian ×{factor}")
            print(f"    Plafond ≥ ×10 sur {bound['dix_fois']}/{bound['n']} pages visibles avec les deux mesures")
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
