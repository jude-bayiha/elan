"""Compare site-owned next-page hints in disposable HTTPS Firefox sessions."""
import json
from math import ceil
from statistics import median
import subprocess
import sys

from .document import CASES, PRIMARY
from .firefox_demo import ROOT, sample


def measure(mode, group):
    run = sample(mode, secure=True, test_zip=True)
    requests = run["requests"]
    row = dict(group=group, mode=mode, **run["result"],
               target_body_bytes=sum(r["sent"] for r in requests), requests=requests)
    print(json.dumps(row), file=sys.stderr, flush=True)
    return row


def orders():
    # Each mode occupies every position twice, once in each direction.
    for i in range(len(PRIMARY)):
        order = PRIMARY[i:] + PRIMARY[:i]
        yield order
        yield order[::-1]


def statistics(rows):
    def summary(key):
        values = sorted(r[key] for r in rows)
        return {"median": median(values), "p90": values[ceil(.90 * len(values)) - 1]}

    keys = ("click_paint_ms", "click_button_ms", "session_paint_ms", "before_click_ms",
            "target_body_bytes", "ttfb_ms")
    return dict(runs=len(rows), zero_transfer_navigations=sum(r["transfer_size"] == 0 for r in rows),
                **{k: summary(k) for k in keys})


def main():
    rows = [measure(mode, group) for group, order in enumerate(orders(), 1) for mode in order]
    report = {
        "extension": json.loads((ROOT / "firefox/manifest.json").read_text())["version"],
        "browser": subprocess.check_output(["firefox", "--version"], text=True).strip(),
        "fixture": "Disposable HTTPS loopback profiles. The test site supplies hints. The same unmodified "
                   "extension runs in every arm. Cap shared response bodies at 500000 bytes/s. Delay 24 KiB "
                   "HTML by 1200 ms and the optional 96 KiB script by 200 ms. Hint 250 ms after landing load. "
                   "Click at 2400 ms (500 ms for early cases). Sum server body writes to the article, "
                   "other article and target script only, excluding headers, TLS and harness traffic. "
                   "The session starts at landing navigation. Scripted button click at article load.",
        "statistics": {m: statistics([r for r in rows if r["mode"] == m]) for m in PRIMARY},
        "samples": rows,
        "separate_cases": [measure(mode, None) for mode in CASES],
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
