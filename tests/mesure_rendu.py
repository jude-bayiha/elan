"""Comparer trois paires de visites sur les mêmes deux origines HTTPS locales."""
import argparse
import json
from statistics import median
import subprocess
import sys

from .firefox_demo import ROOT, sample


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--versions", action="store_true", help="Tester le CSS et le JS versionnés admis en 0.8")
    choice.add_argument("--application", choices=("app", "react", "svelte"), help="Tester le module et le bouton de la vue")
    args = parser.parse_args()
    base = "cdn-render-build" if args.versions else "cdn-render"
    metrics = ["premier_affichage_ms", "charge_ms", "dom_ms"]
    if args.application:
        base += "-" + args.application
        metrics.extend(["premier_bouton_ms", "bouton_ms", "transition_ms", "stabilisation_ms"])
    order = (base + "-control", base)
    rows = []
    for pair in range(3):
        for mode in (reversed(order) if pair % 2 else order):
            result = sample(mode, secure=True, test_zip=True)
            first, second = result["visits"]
            event = next(e for e in reversed(result["journal"]) if e["type"] == "page")
            assert second["valid"] and event["type"] == "page" and second["paint"] > 0
            row = {"serie": pair + 1, "mode": event["mode"], "visite_initiale_ms": first["load"],
                   "premier_affichage_ms": second["paint"], "charge_ms": second["load"],
                   "dom_ms": event["rendu"]["dom_ms"], **result["render_test"]}
            if args.versions:
                row["lancees_nouvelles"] = sum(g["lancees_nouvelles"] for g in event["decisions"].values())
                assert row["lancees_nouvelles"] == (2 if event["mode"] == "actif" else 0)
            if args.application:
                view = next(e for e in reversed(result["journal"]) if e["type"] == "vue")
                row.update(premier_bouton_ms=first["ready"], bouton_ms=second["ready"],
                           transition_ms=second["route"], stabilisation_ms=view["stable_ms"])
            rows.append(row)
            print(pair + 1, row["mode"], row["premier_affichage_ms"], row["charge_ms"], file=sys.stderr, flush=True)
    medians = {mode: {key: median(r[key] for r in rows if r["mode"] == mode)
                      for key in metrics} for mode in ("actif", "temoin")}
    print(json.dumps({
        "module": json.loads((ROOT / "firefox/manifest.json").read_text())["version"],
        "scenario": base,
        "navigateur": subprocess.check_output(["firefox", "--version"], text=True).strip(),
        "protocole": "Deux origines HTTPS locales, profil neuf par double visite. Débit de corps partagé de "
                     "500 000 octets/s. La découverte des dépendances est retardée de 550 ms. Les mesures "
                     "portent sur la seconde visite sauf visite_initiale_ms et premier_bouton_ms. "
                     "Les volumes et fichiers ne comptent que les corps transférés par l’origine externe "
                     "(CSS, JS, police si téléchargée), hors en-têtes et TLS." +
                     (" Clic de test à la fin du montage ou de l’hydratation, puis navigation interne "
                      "avec import et appel de données retardés de 80 et 340 ms. Vérification du résultat "
                      "toutes les 20 ms." if args.application else ""),
        "mesures": rows, "medianes": medians,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
