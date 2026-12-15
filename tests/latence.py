"""Measure early loading at 4 Mbit/s without internet access."""
import json
from statistics import median
import subprocess
import sys

from .firefox_demo import ROOT, png, sample


def main():
    rows = []
    for pair in range(4):
        order = ("cdn-control", "cdn-late")
        for mode in (reversed(order) if pair % 2 else order):
            result = sample(mode, secure=True, test_zip=True)
            first, second = result["visits"]
            page = next(e for e in reversed(result["journal"]) if e["type"] == "page")
            assert result["image_bytes"] == len(png(256, 384)) * 2
            assert first["preloads"] == 0 and second["preloads"] == int(mode == "cdn-late")
            assert page["type"] == "page" and page["charge_ms"] == second["load"]
            row = {"serie": pair + 1, "mode": page["mode"], "premiere_visite_ms": first["load"],
                   "seconde_visite_ms": second["load"], "fcp_seconde_ms": second["paint"],
                   "prechargements": page["prechargements"], "retrouves": page["retrouves"],
                   "images_demandees": result["image_requests"], "octets_images": result["image_bytes"]}
            rows.append(row)
            print(f"{pair+1} · {mode} · {second['load']} ms", file=sys.stderr, flush=True)
    times = {mode: median(row["seconde_visite_ms"] for row in rows if row["mode"] == mode)
             for mode in ("temoin", "actif")}
    print(json.dumps({
        "navigateur": subprocess.check_output(["firefox", "--version"], text=True).strip(),
        "module": json.loads((ROOT / "firefox/manifest.json").read_text())["version"],
        "protocole": "Two local HTTPS origins and one fresh profile per pair of visits. The script "
                     "that discovers the image waits 520 ms on each visit. Image throughput is capped "
                     "at 500,000 bytes/s. Each visit verifies decoding.",
        "mesures": rows, "mediane_seconde_ms": times,
        "reduction_pct": round(100 * (1 - times["actif"] / times["temoin"]), 1),
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
