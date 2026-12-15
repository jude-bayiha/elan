"""Measure a three-document browsing session with a shared 4 Mbit/s limit."""
import json
from statistics import median
import subprocess
import sys

from .firefox_demo import ROOT, sample


def run(mode, pair):
    result = sample(mode, secure=True, test_zip=True, benchmark=True)
    log = [e for e in result["journal"] if e["type"] == "page"][-3:]
    event = log[-1]
    network = result["network_test"]
    assert len(log) == 3 and event["fcp_ms"] > 0 and not any(p["onglet_masque"] for p in log)
    expected = "temoin" if mode.endswith("-control") else "actif"
    assert all(p["mode"] == expected for p in log)
    assert network["cdn_bytes"] == [114688] * 3 and network["cdn_requests"] == [2] * 3
    assert event["anticipation"]["octets_sans_correspondance"] == 0
    row = {
        "pair": pair, "mode": "active" if event["mode"] == "actif" else "control",
        "first_load_ms": log[0]["charge_ms"], "second_load_ms": log[1]["charge_ms"],
        "ttfb_ms": event["ttfb_ms"], "fcp_ms": event["fcp_ms"], "load_ms": event["charge_ms"],
        "session_load_ms": sum(p["charge_ms"] for p in log),
        "site_bytes": network["site_bytes"][-1], "cdn_bytes": network["cdn_bytes"][-1],
        "session_body_bytes": sum(network["site_bytes"]) + sum(network["cdn_bytes"]),
        "cdn_requests": network["cdn_requests"][-1],
        "early_hints": event["anticipation"]["avant_html"],
        "matched_shared_files": event["anticipation"]["communs_retrouves"],
    }
    # Keep full samples available for diagnosis if a later run is interrupted.
    print(json.dumps(row), file=sys.stderr, flush=True)
    return row


def missed_prediction():
    result = sample("cdn-pages-miss", secure=True, test_zip=True)
    missed, following = [e for e in result["journal"] if e["type"] == "page"][-2:]
    size = result["network_test"]["cdn_bytes"][-2]
    assert size == missed["anticipation"]["octets_sans_correspondance"] == 114688
    assert missed["prechargements"] == 2 and not missed["retrouves"] and not following["prechargements"]
    return {"mode": "active", "unused_requests": missed["prechargements"],
            "unused_body_bytes": size, "next_page_preloads": following["prechargements"]}


def main():
    rows = []
    order = ("cdn-pages-control", "cdn-pages")
    for pair in range(1, 7):
        for mode in (order if pair % 2 else reversed(order)):
            rows.append(run(mode, pair))
    assert len({r["site_bytes"] for r in rows}) == 1
    assert len({r["session_body_bytes"] for r in rows}) == 1
    metrics = ("ttfb_ms", "fcp_ms", "load_ms", "session_load_ms")
    medians = {m: {k: median(r[k] for r in rows if r["mode"] == m) for k in metrics}
               for m in ("active", "control")}
    print(json.dumps({
        "extension": json.loads((ROOT / "firefox/manifest.json").read_text())["version"],
        "browser": subprocess.check_output(["firefox", "--version"], text=True).strip(),
        "fixture": "Two loopback HTTPS origins, 500000 shared body bytes/s. Each run starts with a fresh "
                   "profile and three distinct paths. Delay the HTML by 120 ms, resource discovery by "
                   "550 ms and each external response by 65 ms. Measure the third page unless indicated. "
                   "Site bytes cover HTML and the discovery script. CDN bytes cover the stylesheet and "
                   "script. Exclude headers, TLS and harness requests. Session time sums the three loads.",
        "samples": rows, "medians": medians, "separate_miss_case": missed_prediction(),
    }, indent=2))


if __name__ == "__main__":
    main()
