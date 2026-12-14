"""Lanceur du profil Firefox dédié à Élan, sans modifier le profil courant."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time

ADDON_ID = "navigation@elan.local"
APP_ID = "io.elan.Download"
HOST_ID = "io.elan.navigation"
BASE = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / APP_ID
PROFILE = BASE / "firefox-profil"
PREFS = {
    "browser.shell.checkDefaultBrowser": False,
    "browser.startup.page": 0,
    "browser.aboutwelcome.enabled": False,
    "browser.startup.homepage_override.mstone": "ignore",
    "browser.tabs.warnOnClose": True,
    "browser.sessionstore.resume_from_crash": False,
    "browser.newtabpage.enabled": False,
    "browser.startup.homepage": "about:blank",
    "network.http.max-persistent-connections-per-server": 8,
    "devtools.debugger.remote-enabled": True,
    "devtools.chrome.enabled": True,
    "devtools.debugger.force-local": True,
    "devtools.debugger.prompt-connection": False,
}


def _read_packet(stream):
    digits = bytearray()
    while (char := stream.read(1)) != b":":
        if not char.isdigit() or len(digits) >= 8:
            raise ValueError("Réponse de démarrage Firefox incorrecte.")
        digits += char
    size = int(digits)
    if not 1 <= size <= 4_000_000:
        raise ValueError("Réponse de démarrage Firefox trop longue.")
    return json.loads(stream.read(size))


def _install_temporary(sock, extension):
    # Le protocole DevTools de Mozilla charge uniquement notre extension locale.
    with sock.makefile("rb") as stream:
        def call(actor, method, **fields):
            packet = json.dumps({"to": actor, "type": method, **fields}).encode()
            sock.sendall(str(len(packet)).encode() + b":" + packet)
            for _ in range(50):
                reply = _read_packet(stream)
                if reply.get("from") == actor and "type" not in reply:
                    if "error" in reply:
                        raise RuntimeError(reply.get("message", reply["error"]))
                    return reply
            raise RuntimeError("Firefox n’a pas confirmé la requête.")

        hello = _read_packet(stream)
        if hello.get("from") != "root":
            raise RuntimeError("Firefox n’a pas reconnu le lanceur.")
        addons = call("root", "getRoot").get("addonsActor")
        if not addons:
            raise RuntimeError("Cette version de Firefox ne peut pas charger le module.")
        reply = call(addons, "installTemporaryAddon", addonPath=str(extension.resolve()))
        if reply.get("addon", {}).get("id") != ADDON_ID:
            raise RuntimeError("Identifiant de l’extension inattendu.")


def launch(profile, extension, *, headless=False, env=None, extra_prefs=None, output=None):
    """Lancer et initialiser une nouvelle instance dans son propre répertoire."""
    firefox = shutil.which("firefox")
    if not firefox:
        raise RuntimeError("Firefox pour Linux est introuvable.")
    profile.mkdir(exist_ok=True, parents=True, mode=0o700)
    prefs = {**PREFS, **(extra_prefs or {})}
    lines = [f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in prefs.items()]
    (profile / "user.js").write_text("".join(lines))
    # Aucun port TCP. Le dossier privé et la socket disparaissent dès la connexion.
    with tempfile.TemporaryDirectory(prefix="elan-fx-", dir="/tmp") as temp:
        address = Path(temp) / "start.sock"
        argv = [firefox, "--new-instance", "--profile", str(profile.resolve())]
        if headless:
            argv.append("--headless")
        welcome = "about:blank" if headless else (extension / "welcome.html").resolve().as_uri()
        argv += ["--start-debugger-server", str(address), welcome]
        process = subprocess.Popen(argv, env=env, stdout=output, stderr=output)
        try:
            deadline = time.monotonic() + 25
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(15)
                while process.poll() is None:
                    try:
                        sock.connect(str(address))
                        break
                    except (FileNotFoundError, ConnectionRefusedError):
                        if time.monotonic() >= deadline:
                            raise RuntimeError("Firefox n’a pas initialisé le profil isolé.")
                        time.sleep(0.08)
                else:
                    raise RuntimeError("Firefox s’est fermé durant le démarrage.")
                address.unlink(missing_ok=True)
                _install_temporary(sock, extension)
            return process
        except BaseException:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
            raise
        finally:
            # Les préférences de lancement ne servent que pour cette instance.
            (profile / "user.js").write_text(
                'user_pref("devtools.debugger.remote-enabled", false);\n'
                'user_pref("devtools.chrome.enabled", false);\n'
                'user_pref("devtools.debugger.prompt-connection", true);\n')


def run():
    if not (BASE / "firefox/manifest.json").is_file():
        raise RuntimeError("Installe le lanceur avec ./installer.py avant de démarrer Firefox.")
    BASE.mkdir(exist_ok=True, parents=True)
    with (BASE / ".firefox.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Firefox avec Élan est déjà ouvert. Utilise sa fenêtre.") from None
        process = launch(PROFILE, BASE / "firefox")
        print("Élan activé dans le profil Firefox dédié.", flush=True)
        return process.wait()
