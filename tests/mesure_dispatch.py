"""Balanced Firefox runs on a shared 4 Mbit/s link with no speculative fetches."""
import argparse
import hashlib
import itertools
import json
from math import ceil
from pathlib import Path
from statistics import median
import subprocess
import sys

from elan_dl.profil_principal import FILES
from . import dispatch
from .firefox_demo import ROOT, sample

# First compare exactly the same seven images with two connection limits.
PRIMARY = ("open8", "heavy", "full8", "gallery8", "last", "h2", "script", "data", "style", "dynamic",
           "first", "single", "fast", "stall", *dispatch.THUMBNAILS, *dispatch.CACHE, *dispatch.ARTICLES)
THREE_ARMS = ("gallery8", "last", "h2", "script", "data", "style", "dynamic", *dispatch.CACHE, *dispatch.ARTICLES)
CHECKS = ("last-default", "empty-active", "unplaced-active", "route-active", "route-control",
          "responsive8-active", "responsive8-control")
METRICS = ("ttfb_ms", "paint_ms", "selected_ms", "largest_ms", "ready_ms", "both_ms", "all_ms", "load_ms")


def schedule():
    for case in PRIMARY:
        orders = (itertools.permutations(("plain", "active", "control")) if case in THREE_ARMS else
                  (("plain", "active"), ("active", "plain")) * 3)
        for group, order in enumerate(orders, 1):
            for arm in order:
                yield case, group, arm
    for check in CHECKS:
        case, arm = check.split("-")
        yield case, 0, arm


def measure(case, group, arm):
    result = sample(f"dispatch-{case}-{arm}", secure=True, test_zip=True)
    assert result["valid"] and not result["hints"]
    starts = result.pop("starts")
    row = dict(case=case, group=group, arm=arm, body_bytes=result["body_bytes"], requests=result["requests"],
               protocol=result["protocol"], first=starts[0][0], first_ms=starts[0][1], decoded=result["decoded"])
    if case in dispatch.THUMBNAILS:
        row["visible"] = result["visible"]
        row["first_four"] = [index for index, ms in starts[:4]]
        row["visible_starts_ms"] = [dict(starts)[i] for i in row["visible"]]
    elif case in dispatch.ASSETS or case in dispatch.ARTICLES:
        row.update(asset_sent_ms=result["asset_sent_ms"], first_image_ms=result["first_image_ms"])
        if case in dispatch.ARTICLES:
            row.update(response_delay_ms=result["response_delay_ms"], asset_ends_ms=result["asset_ends_ms"],
                       selected_start_ms=dict(starts)[result["decoded"] - 1])
    elif case in dispatch.CACHE:
        row["revalidated"] = result["revalidated"]
        if row["revalidated"]:
            row["selected_start_ms"] = dict(starts)[result["decoded"] - 1]
    elif result["selected_ms"]:
        hero = 0 if case in ("single", "first") else result["decoded"] - 1
        row["selected_start_ms"] = dict(starts)[hero]
    row.update({metric: result[metric] for metric in METRICS if result.get(metric)})
    if arm == "active":
        row["order"] = result["order"]
    return row


def statistics(rows):
    assert len({(r["requests"], r["body_bytes"], r["decoded"], r["protocol"]) for r in rows}) == 1
    summary = {}
    for arm in ("plain", "active", "control"):
        samples = [r for r in rows if r["arm"] == arm]
        if not samples:
            continue
        result = {"runs": len(samples)}
        for metric in METRICS:
            values = sorted(r[metric] for r in samples if metric in r)
            if values:
                result[metric] = dict(n=len(values), median=median(values), p90=values[ceil(.9 * len(values)) - 1])
        if arm == "active":
            result["scheduled"] = sum(bool(s["order"]["differees"]) for s in samples)
        summary[arm] = result
    return summary


def fingerprint(browser, h2_version):
    digest = hashlib.sha256(json.dumps([browser, h2_version, sys.version.split()[0]]).encode())
    sources = [ROOT / "firefox" / name for name in FILES]
    sources += [ROOT / "elan", ROOT / "installer.py", *sorted((ROOT / "elan_dl").glob("*.py"))]
    sources += [ROOT / "tests" / name for name in ("firefox_demo.py", "dispatch.py", "http2_fixture.py",
                                                   "mesure_dispatch.py", "debit.py")]
    for path in sources:
        digest.update(path.relative_to(ROOT).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--work-dir", type=Path, help="reuse completed samples from an identical local build")
    args = parser.parse_args()
    import h2  # Optional dependency only for the full benchmark.
    version = json.loads((ROOT / "firefox/manifest.json").read_text())["version"]
    browser = subprocess.check_output(["firefox", "--version"], text=True).strip()
    digest = fingerprint(browser, h2.__version__)
    cache = args.work_dir / digest if args.work_dir else None
    if cache:
        cache.mkdir(parents=True, exist_ok=True)
    rows = []
    for case, group, arm in schedule():
        path = cache / f"{case}-{group}-{arm}.json" if cache else None
        if path and path.is_file():
            row = json.loads(path.read_text())
            assert (row["case"], row["group"], row["arm"]) == (case, group, arm)
        else:
            row = measure(case, group, arm)
            if path:
                staging = path.with_suffix(".part")
                staging.write_text(json.dumps(row))
                staging.replace(path)
        print(json.dumps(row), file=sys.stderr, flush=True)
        rows.append(row)
    assert [(row["case"], row["group"], row["arm"]) for row in rows] == list(schedule())
    assert digest == fingerprint(browser, h2.__version__), "Source files changed during the benchmark"

    def selected(name):
        return [row for row in rows if row["case"] == name and row["group"]]

    assert {row["body_bytes"] for row in selected("open8")} == {row["body_bytes"] for row in selected("heavy")}
    assert len({row["body_bytes"] for row in rows if row["case"] in dispatch.THUMBNAILS}) == 1
    assert len({row["body_bytes"] for row in rows if row["case"] in dispatch.CACHE}) == 1
    assert len({row["body_bytes"] for row in rows if row["case"] in dispatch.ARTICLES}) == 1
    report = {
        "extension": version, "browser": browser, "h2": h2.__version__, "python": sys.version.split()[0],
        "source_fingerprint": digest,
        "method": "Loopback HTTPS. Fresh disposable profiles. All arms use the same browser preferences in each case. "
                  "Group 0 contains functional checks. Other groups use all permutations of three arms or alternate "
                  "two arms. Times in milliseconds from a scripted link activation. No site or extension hints. "
                  "One shared 500000 B/s body clock, 4096-byte blocks, 60 ms response delays. fast uses 12500000 B/s "
                  "and no image delay. stall delays the visible response for 1800 ms. No byte ranges. "
                  "Only cached8 (fresh) and revalidate8 (304) reuse a photo displayed on the preceding page. "
                  "Request and body counts cover only the new page. "
                  "Body bytes include the document, images and any app asset. Excludes headers, TLS and test plumbing. "
                  "first is a zero-based image index, or negative for an app file. first_ms and selected_start_ms "
                  "use server time from receipt of the document request, as do asset_sent_ms and first_image_ms. "
                  "Articles use a stylesheet, a deferred script and JSON (asset_ends_ms in that order). The far "
                  "variants use 400 ms response delays. both_ms ends when the visible photo has decoded and the "
                  "button has responded to a synthetic click. "
                  "Thumbnail cases use 28 images. selected_ms "
                  "is the last of four visible decodes. All validation and pixel checks passed.",
        "arms": {"plain": "No extension", "active": "Priority permission granted in the disposable manifest",
                 "control": "Same permission, measurement only", "default": "Unmodified ZIP, no grant"},
        "statistics": {case: statistics(selected(case)) for case in PRIMARY},
        "samples": rows,
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
