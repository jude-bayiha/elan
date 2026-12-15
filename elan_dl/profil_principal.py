"""Optional setup for the usual Firefox profile without launching the browser."""
import configparser
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile

from .firefox import BASE, HOST_ID, ADDON_ID

PREF = "network.http.max-persistent-connections-per-server"
USER_JS = ('// Élan — profil habituel, HTTP/1.1 uniquement.\n'
           f'user_pref("{PREF}", 8);\n').encode()
PAGE = "about:debugging#/runtime/this-firefox"
FILES = ("manifest.json", "policy.js", "decisions.js", "traffic.js", "rendu.js", "views.js", "scheduler.js",
         "dispatch.js", "background.js", "page.js", "popup.html", "popup.js",
         "style.css", "icon.svg")
MENU = BASE.parent / "applications/io.elan.Activer.desktop"
STATE = BASE / "profil-principal.json"


def default_profile(roots):
    """An installation's Default takes precedence over the generic ProfileN Default."""
    choices = set()
    for root in roots:
        ini = configparser.ConfigParser(interpolation=None)
        if not ini.read(root / "profiles.ini", encoding="utf-8"):
            continue
        if not ini.getboolean("General", "StartWithLastProfile", fallback=True):
            raise ValueError("Le gestionnaire de profils est actif. Aucun profil modifié.")
        registered = {root / ini[s]["Path"] for s in ini if s.startswith("Profile") and "Path" in ini[s]}
        for section in ini:
            if section.startswith("Install") and ini[section].get("Default"):
                p = root / ini[section]["Default"]
                if p not in registered or p.is_symlink() or not (p / "prefs.js").is_file():
                    raise ValueError("Profil Firefox par défaut non reconnu.")
                choices.add(p.resolve())
    if len(choices) != 1:
        raise ValueError("Impossible de déterminer un seul profil Firefox par défaut.")
    return choices.pop()


def extension_zip(folder):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name in FILES:
            z.write(folder / name, name)
    return out.getvalue()


def new_file(path, content, permissions=0o600):
    # Publish the final filename only after writing the entire file.
    # A concurrent file or symlink causes link to fail without overwriting it.
    with tempfile.NamedTemporaryFile(dir=path.parent) as stream:
        os.fchmod(stream.fileno(), permissions)
        stream.write(content)
        stream.flush()
        os.link(stream.name, path)


def _replace(path, content):
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        stage = Path(tmp) / path.name
        stage.write_bytes(content)
        stage.chmod(0o600)
        stage.replace(path)


def refresh(folder):
    """Update our unmodified ZIP and its digest without opening the Firefox profile."""
    if STATE.is_symlink() or not STATE.is_file():
        raise ValueError("Aucune préparation reconnue pour le profil habituel.")
    state = json.loads(STATE.read_text())
    archive = Path(state["archive"])
    if (not archive.is_absolute() or archive.name != "Elan-Firefox.zip"
            or archive.is_symlink() or not archive.is_file()):
        raise ValueError("Archive du profil habituel introuvable ou non reconnue.")
    before = archive.read_bytes()
    if hashlib.sha256(before).hexdigest() != state["files"].get(archive.name):
        raise ValueError("Le ZIP a été modifié depuis sa création. Il est conservé.")
    after = extension_zip(folder)
    if after != before:
        state["files"][archive.name] = hashlib.sha256(after).hexdigest()
        _replace(archive, after)
        try:
            _replace(STATE, json.dumps(state, indent=2).encode())
        except OSError:
            _replace(archive, before)
            raise
    print(f"Module prêt. Dans {PAGE}, charge temporairement {archive}")


def menu():
    return f"""[Desktop Entry]
Type=Application
Name=Activer Élan dans Firefox
Comment=Charger temporairement Elan-Firefox.zip depuis le dossier Téléchargements
Exec=firefox --new-tab "{PAGE}"
Icon={BASE / 'firefox/icon.svg'}
Terminal=false
Categories=Network;WebBrowser;
Keywords=Firefox;Élan;elan;navigation;
X-Elan-Prototype=1
""".encode()


def pref_already_set(profile):
    with (profile / "prefs.js").open("rb") as stream:
        return any(line.startswith(f'user_pref("{PREF}",'.encode()) for line in stream)


def prepare(profile, folder, downloads):
    archive = downloads / "Elan-Firefox.zip"
    prefs = profile / "user.js"
    if any(os.path.lexists(p) for p in (STATE, MENU, archive)):
        raise ValueError("Préparation existante ou chemin occupé. Aucun fichier remplacé.")
    # Create only missing files. The private record is sufficient for rollback.
    files = {archive: extension_zip(folder), MENU: menu()}
    if not os.path.lexists(prefs) and not pref_already_set(profile):
        files[prefs] = USER_JS
    state = {"profile": str(profile), "archive": str(archive),
             "files": {path.name: hashlib.sha256(data).hexdigest() for path, data in files.items()}}
    created = []
    try:
        new_file(STATE, json.dumps(state, indent=2).encode())
        created.append(STATE)
        for path, data in files.items():
            new_file(path, data, 0o644 if path == MENU else 0o600)
            created.append(path)
    except Exception:
        for path in reversed(created):
            path.unlink(missing_ok=True)
        raise
    if prefs in files:
        print("Le plafond HTTP/1.1 passera à huit au prochain démarrage de ce profil.")
    else:
        print("Réglages personnels conservés.")
    print(f"Dans Firefox, ouvre {PAGE} puis charge temporairement {archive}")


def install(source):
    result = subprocess.check_output(["xdg-settings", "get", "default-web-browser"], text=True).strip()
    if result not in ("org.mozilla.firefox.desktop", "firefox.desktop"):
        raise ValueError("Firefox natif n’est pas le navigateur par défaut.")
    host = Path.home() / ".mozilla/native-messaging-hosts" / (HOST_ID + ".json")
    if not (BASE / "elan.pyz").is_file() or not os.access(BASE / "navigation", os.X_OK) or not (
            host.is_file() and json.loads(host.read_text()).get("allowed_extensions") == [ADDON_ID]):
        raise ValueError("Installe d’abord le moteur local avec ./installer.py.")
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    profile = default_profile((config / "mozilla/firefox", Path.home() / ".mozilla/firefox"))
    downloads = Path(subprocess.check_output(["xdg-user-dir", "DOWNLOAD"], text=True).strip())
    if not downloads.is_absolute() or not downloads.is_dir():
        raise ValueError("Dossier de téléchargement introuvable.")
    prepare(profile, source, downloads)


def remove():
    if not STATE.exists():
        return
    state = json.loads(STATE.read_text())
    profile, archive = Path(state["profile"]), Path(state["archive"])
    if archive.name != "Elan-Firefox.zip" or not profile.is_absolute() or not archive.is_absolute():
        raise ValueError("Journal du profil principal invalide.")
    for path in (profile / "user.js", MENU, archive):
        digest = state["files"].get(path.name)
        if not digest or not os.path.lexists(path):
            continue
        if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            print(f"Fichier modifié depuis la préparation, conservé — {path}")
            continue
        path.unlink()
    STATE.unlink()
    print("Préparation retirée. Supprime également le module temporaire dans Firefox s’il est chargé.")
    if "user.js" in state["files"] and (profile / "prefs.js").exists() and pref_already_set(profile):
        print(f"Firefox a mémorisé le réglage. Dans about:config, réinitialise {PREF} s’il vaut encore 8.")
