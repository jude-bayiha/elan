"""Command-line interface for Élan."""
from __future__ import annotations

import sys


def size(count):
    for unit in ("o", "Kio", "Mio", "Gio", "Tio"):
        if count < 1024 or unit == "Tio":
            return f"{count:.1f} {unit}".replace(".", ",")
        count /= 1024


def number(value):
    return f"{value:.2f}".replace(".", ",")


def update(p):
    if not sys.stderr.isatty():
        return
    portion = size(p.done)
    if p.total:
        portion = f"{100 * p.done / p.total:5.1f} %  {portion} / {size(p.total)}"
    line = f"{p.phase}   {portion}   {number(max(0, p.rate) * 8e-6)} Mbit/s   {p.active} flux"
    print(f"\r\033[K{line}", file=sys.stderr, end="", flush=True)


def fetch(url, path, limit, digest):
    from .engine import download

    try:
        result = download(url, path, limit=limit, sha256=digest, progress=update)
    finally:
        if sys.stderr.isatty():
            print("\r\033[K", file=sys.stderr, end="", flush=True)
    print(f"{size(result.size)} en {number(result.seconds)} s   "
          f"{number(result.mbps)} Mbit/s   Pic de {result.peak} flux", flush=True)
    if result.fallback:
        print(f"Flux unique — {result.fallback}", flush=True)
    return result


def compare(args):
    from pathlib import Path
    from tempfile import TemporaryDirectory

    with TemporaryDirectory(prefix="elan-") as directory:
        path = Path(directory) / "mesure"
        print("Mesure avec une connexion", flush=True)
        base = fetch(args.url, path, 1, args.sha256)
        path.unlink()
        print(f"Mesure adaptative avec au plus {args.flux} connexions", flush=True)
        adaptive = fetch(args.url, path, args.flux, args.sha256)
        if base.sha256 != adaptive.sha256:
            raise DownloadError("Les contenus diffèrent. Comparaison invalide.")
        print(f"Contenus identiques   SHA-256 {base.sha256}")
        if base.size:
            delta = (adaptive.mbps / base.mbps - 1) * 100
            print(f"Variation du débit sur cet essai   {delta:+.1f} %".replace(".", ","))
            print(f"Facteur mesuré   ×{number(adaptive.mbps / base.mbps)}")
        if adaptive.peak == 1:
            print("Aucune plage parallèle n’a pu être utilisée.")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["--hote-navigation"]:
        from .browser_host import serve
        serve()
        return 0
    import argparse
    import os
    from pathlib import Path
    from .ranges import MAX_STREAMS, STANDARD_MAX

    parser = argparse.ArgumentParser(
        prog="elan", description="Élan télécharge un fichier HTTP(S) en parallèle. "
        "Sans URL, la fenêtre de téléchargement s’ouvre.")
    parser.add_argument("url", nargs="?", help="lien direct HTTP ou HTTPS")
    parser.add_argument("-o", "--sortie", type=Path, help="chemin du nouveau fichier")
    parser.add_argument("-j", "--flux", type=int, choices=range(1, MAX_STREAMS + 1),
                        default=4, metavar=f"1…{MAX_STREAMS}",
                        help="plafond de connexions, 4 par défaut, 1 pour un flux unique, "
                             f"{STANDARD_MAX + 1} à {MAX_STREAMS} en mode expérimental")
    parser.add_argument("--sha256", metavar="EMPREINTE", help="empreinte attendue du fichier")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--firefox", action="store_true", help="lancer Firefox avec Élan dans un profil dédié")
    modes.add_argument("--stats", action="store_true", help="résumer le journal local de Firefox")
    modes.add_argument("--effacer-journal", action="store_true", help="supprimer les deux fichiers de mesures Firefox")
    modes.add_argument("--comparer", action="store_true",
                       help="télécharger deux fois, comparer puis supprimer les deux copies")
    modes.add_argument("--fenetre", action="store_true", help="ouvrir la fenêtre avec le lien fourni")
    args = parser.parse_args(argv)
    if args.stats or args.effacer_journal:
        if args.sortie or args.sha256 or args.url:
            parser.error("Les commandes du journal s’utilisent sans URL, sortie ou empreinte.")
        from . import journal
        try:
            if args.stats:
                journal.display(journal.summary(paint_bounds=True))
            else:
                journal.clear()
                print("Journal de navigation effacé.")
        except OSError as error:
            print(f"Journal local indisponible — {error}", file=sys.stderr)
            return 1
        return 0
    if args.firefox:
        if args.sortie or args.sha256 or args.url:
            parser.error("Le mode Firefox s’ouvre sans lien de téléchargement.")
        from .firefox import run
        try:
            return run()
        except (OSError, RuntimeError, ValueError) as err:
            print(f"Firefox avec Élan — {err}", file=sys.stderr)
            if not sys.stderr.isatty() and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
                import shutil
                import subprocess
                if shutil.which("zenity"):
                    subprocess.run(["zenity", "--info", "--no-markup", "--title=Firefox avec Élan", "--text", str(err)])
            return 1
    if args.comparer and (not args.url or args.sortie or args.flux == 1):
        parser.error("--comparer exige une URL, au moins 2 flux et aucune option de sortie.")
    if args.fenetre or not args.url:
        if args.sortie or args.sha256:
            parser.error("Les options de sortie et d’empreinte exigent une URL en mode terminal.")
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            parser.print_help()
            return 1
        try:
            from .gui import launch
        except (ImportError, ValueError):
            print("La fenêtre nécessite PyGObject et GTK 4. Utilise ./elan URL dans le terminal.",
                  file=sys.stderr)
            return 1
        return launch(args.url or "", args.flux)
    from .engine import Cancelled, DownloadError, filename
    try:
        if args.comparer:
            compare(args)
        else:
            path = args.sortie or Path(filename(args.url))
            if path.is_dir():
                path = path / filename(args.url)
            result = fetch(args.url, path, args.flux, args.sha256)
            print(f"SHA-256   {result.sha256}\nEnregistré dans {path.absolute()}")
    except (KeyboardInterrupt, Cancelled):
        print("Transfert annulé.", file=sys.stderr)
        return 130
    except (DownloadError, OSError, ValueError) as err:
        print(f"Échec du téléchargement — {err}", file=sys.stderr)
        return 1
    return 0
