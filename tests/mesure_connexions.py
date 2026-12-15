"""Compare HTTP connection limits independently of request ordering."""
import hashlib
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
import threading
from unittest.mock import patch

from elan_dl.profil_principal import PREF
from . import dispatch, mesure_dispatch as series


CASES = ("full8", "gallery8", "articlefar8", "h2")
# Each limit comes first once, occupies each position once and precedes
# each other limit exactly once. Reverse the pair in alternate blocks.
ORDERS = ((8, 9, 12, 10), (9, 10, 8, 12), (10, 12, 9, 8), (12, 8, 10, 9))


def schedule():
    for case in CASES:
        for group, order in enumerate(ORDERS, 1):
            for limit in order:
                for arm in (("plain", "active") if group % 2 else ("active", "plain")):
                    yield case, group, limit, arm


def measure(case, group, limit, arm):
    original_configure, original_serve = dispatch.configure, dispatch.serve
    lock = threading.Lock()
    current = peak = 0

    def configure(server, extension, png, options):
        original_configure(server, extension, png, options)
        # This options dict belongs to a fresh, disposable Firefox profile.
        options[PREF] = limit

    def serve(handler):
        nonlocal current, peak
        if not handler.path.startswith("/p"):
            return original_serve(handler)
        with lock:
            current += 1
            peak = max(peak, current)
        try:
            return original_serve(handler)
        finally:
            with lock:
                current -= 1

    with patch.object(dispatch, "configure", configure), patch.object(dispatch, "serve", serve):
        row = series.measure(case, group, arm)
    assert 1 <= peak <= row["decoded"] and current == 0
    return dict(**row, limit=limit, peak_images=peak)


def summarize(rows):
    assert [(r["case"], r["group"], r["limit"], r["arm"]) for r in rows] == list(schedule())
    stats = {}
    for case in CASES:
        samples = [r for r in rows if r["case"] == case]
        assert len({(r["protocol"], r["body_bytes"], r["requests"], r["decoded"]) for r in samples}) == 1
        stats[case] = {}
        for limit in sorted(ORDERS[0]):
            per_limit = {}
            for arm in ("plain", "active"):
                selected = [r for r in samples if r["limit"] == limit and r["arm"] == arm]
                assert len(selected) == len(ORDERS)
                keys = ("peak_images", "selected_start_ms", "selected_ms", "paint_ms", "all_ms")
                if case in dispatch.ARTICLES:
                    keys += ("ready_ms", "both_ms")
                per_limit[arm] = {k: median(r[k] for r in selected) for k in keys}
            stats[case][str(limit)] = per_limit
    return stats


def main():
    import h2
    version = json.loads((series.ROOT / "firefox/manifest.json").read_text())["version"]
    browser = subprocess.check_output(["firefox", "--version"], text=True).strip()
    fingerprint = series.fingerprint(browser, h2.__version__)
    source = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    rows = []
    for settings in schedule():
        row = measure(*settings)
        rows.append(row)
        print(json.dumps(row), file=sys.stderr, flush=True)
    assert fingerprint == series.fingerprint(browser, h2.__version__)
    assert source == hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    print(json.dumps({
        "extension": version, "browser": browser, "h2": h2.__version__, "python": sys.version.split()[0],
        "source_fingerprint": fingerprint, "runner_sha256": source, "preference": PREF,
        "method": "Loopback HTTPS. Four fresh profiles per arm and limit. Same files, browser and shared 500000 "
                  "B/s body clock within each case. No hints. Plain Firefox vs on-demand priority. "
                  "Limit overrides the value in the original case name. Peak images counts simultaneous image "
                  "handlers on the server, including multiplexed streams. Summary statistics are medians. "
                  "selected_start_ms is relative to receipt of the document request. Other timings start at "
                  "the scripted click. both_ms includes image decode and a working button.",
        "statistics": summarize(rows), "samples": rows,
    }, indent=2))


if __name__ == "__main__":
    main()
