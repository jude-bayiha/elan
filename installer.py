#!/usr/bin/env python3
"""Lanceur XDG d’Élan pour la session courante, sans droits administrateur."""
import argparse
import os
import json
import shlex
import shutil
from elan_dl.firefox import ADDON_ID, HOST_ID
from elan_dl import profil_principal
from pathlib import Path
import tempfile
import zipfile

APP_ID = "io.elan.Download"
SOURCE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
APP = DATA / APP_ID / "elan.pyz"
MENU = DATA / "applications" / f"{APP_ID}.desktop"
MARKER = "X-Elan-Prototype=1"
FX_MENU = MENU.with_name("io.elan.Firefox.desktop")
EXTENSION = APP.parent / "firefox"
HOST = Path.home() / ".mozilla/native-messaging-hosts" / (HOST_ID + ".json")
HELPER = APP.parent / "navigation"
EXT_FILES = (*profil_principal.FILES, "welcome.html")



def launcher():
    target = str(APP.absolute())
    if any(c in target for c in '\r\n"\\$`%'):
        raise ValueError("Chemin XDG incompatible avec le lanceur.")
    return f"""[Desktop Entry]
Type=Application
Name=Élan
GenericName=Gestionnaire de téléchargements
Comment=Télécharger un fichier par plusieurs connexions simultanées
Exec=/usr/bin/python3 "{target}" --fenetre
Icon=folder-download
Terminal=false
Categories=Network;FileTransfer;
Keywords=Élan;elan;transfert;téléchargement;download;
{MARKER}
"""


def firefox_launcher():
    return f"""[Desktop Entry]
Type=Application
Name=Firefox avec Élan
GenericName=Navigateur avec profil dédié
Comment=Tester le chargement parallèle dans une fenêtre Firefox isolée
Exec=/usr/bin/python3 "{APP.absolute()}" --firefox
Icon={EXTENSION / 'icon.svg'}
Terminal=false
Categories=Network;WebBrowser;
Keywords=Firefox;Élan;elan;navigation;
{MARKER}
"""


def put(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        stage = Path(tmp) / path.name
        stage.write_text(data)
        stage.chmod(mode)
        stage.replace(path)


def install_firefox():
    for name in EXT_FILES:
        put(EXTENSION / name, (SOURCE / "firefox" / name).read_text())
    put(EXTENSION / ".elan", MARKER)
    put(HELPER, f"#!/bin/sh\n# {MARKER}\nexec /usr/bin/python3 {shlex.quote(str(APP))} --hote-navigation\n", 0o755)
    put(HOST, json.dumps({
        "name": HOST_ID, "description": "Élan pour Firefox",
        "type": "stdio", "path": str(HELPER), "allowed_extensions": [ADDON_ID]
    }, indent=2) + "\n", 0o600)
    put(FX_MENU, firefox_launcher())


def remove_firefox():
    profil_principal.remove()
    for item in (FX_MENU, HOST, HELPER):
        item.unlink(missing_ok=True)
    if (EXTENSION / ".elan").is_file():
        for name in (*EXT_FILES, ".elan"):
            (EXTENSION / name).unlink(missing_ok=True)
        if not any(EXTENSION.iterdir()):
            EXTENSION.rmdir()
    print("Intégration Firefox retirée. Les données du profil dédié sont conservées.")


def check_paths():
    if not DATA.is_absolute() or MENU.is_symlink() or APP.is_symlink():
        raise ValueError("Chemin du lanceur non pris en charge.")
    if MENU.exists() and MARKER not in MENU.read_text().splitlines():
        raise ValueError("Un autre lanceur occupe ce nom.")
    for item in (FX_MENU, HELPER, HOST, EXTENSION, APP.parent):
        if item.is_symlink():
            raise ValueError(f"Lien symbolique non pris en charge — {item}")
    for item in (FX_MENU, HELPER):
        if item.exists() and MARKER not in item.read_text():
            raise ValueError(f"Un autre programme occupe ce chemin — {item}")
    if HOST.exists() and json.loads(HOST.read_text()).get("path") != str(HELPER):
        raise ValueError("Un autre programme utilise le même nom de messagerie.")
    if EXTENSION.exists() and not ((EXTENSION / ".elan").is_file() and
                                   (EXTENSION / ".elan").read_text() == MARKER):
        raise ValueError("Le dossier de l’extension est déjà occupé.")
    if APP.exists():
        with zipfile.ZipFile(APP) as package:
            if package.comment != MARKER.encode():
                raise ValueError("Un autre programme occupe ce chemin.")


def install_binary():
    """Mettre à jour uniquement le moteur et sa fenêtre, sans toucher à Firefox."""
    APP.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=APP.parent) as tmp:
        binary = Path(tmp) / APP.name
        binary.write_bytes(b"#!/usr/bin/python3\n")
        with zipfile.ZipFile(binary, "a", compression=zipfile.ZIP_DEFLATED) as package:
            package.comment = MARKER.encode()
            package.write(SOURCE / "elan", "__main__.py")
            for module in (SOURCE / "elan_dl").glob("*.py"):
                package.write(module, module.relative_to(SOURCE))
        binary.chmod(0o755)
        binary.replace(APP)


def install():
    desktop = launcher()
    install_binary()
    MENU.parent.mkdir(parents=True, exist_ok=True)
    put(MENU, desktop)
    if shutil.which("firefox"):
        install_firefox()
        print("Le lanceur Firefox avec Élan est installé.")
    print("Élan est disponible dans le menu des applications.")


def remove():
    remove_firefox()
    MENU.unlink(missing_ok=True)
    APP.unlink(missing_ok=True)
    if APP.parent.is_dir() and not any(APP.parent.iterdir()):
        APP.parent.rmdir()
    print("Le lanceur et la copie locale d’Élan ont été retirés.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--profil-principal", action="store_true", help="préparer le profil Firefox habituel")
    actions.add_argument("--actualiser-module", action="store_true", help="actualiser le ZIP déjà préparé")
    actions.add_argument("--retirer-profil-principal", action="store_true", help="annuler cette préparation")
    actions.add_argument("--retirer-firefox", action="store_true", help="retirer seulement la partie Firefox")
    actions.add_argument("--retirer", action="store_true", help="supprimer uniquement le prototype installé")
    try:
        check_paths()
        args = parser.parse_args()
        if args.profil_principal:
            profil_principal.install(SOURCE / "firefox")
        elif args.actualiser_module:
            profil_principal.refresh(SOURCE / "firefox")
        elif args.retirer_profil_principal:
            profil_principal.remove()
        elif args.retirer_firefox:
            remove_firefox()
        elif args.retirer:
            remove()
        else:
            install()
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        raise SystemExit(str(error))
