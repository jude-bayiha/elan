"""Measure completion of four visible thumbnails in a burst of 28 original GETs."""
import json
import re
import subprocess
import sys
from unittest.mock import patch

from . import dispatch
from .firefox_demo import ROOT, sample
from .mesure_dispatch import METRICS, statistics


VISIBLE = {"front": [0, 1, 2, 3], "mixed": [1, 6, 14, 25], "back": [24, 25, 26, 27]}


def page(visible, count):
    """Move the four visible boxes, preserving request order and byte sizes across arms."""
    positions = {index: slot for slot, index in enumerate(visible)}
    # The shared test page validates natural dimensions and the last row
    # of every image. Its target is now the last *decoded* visible image.
    html = dispatch.page("gallery8", count, visible[-1]).decode()
    html = html.replace('width="160" height="128"', 'width="48" height="32"')
    html = html.replace("1024 : 160", "1024 : 48").replace("512 : 128", "512 : 32")
    html = html.replace("127,80,120", "31,80,120")
    html = html.replace("if (event.target.id === \"photo\" + target)",
                        f"if ({json.dumps(visible)}.includes(+event.target.id.slice(5)))")
    html = html.replace("valid, decoded:count", """valid, decoded:count,
        visible:Array.from(document.images).filter(i => i.getBoundingClientRect().top < innerHeight)
          .map(i => +i.id.slice(5))""")

    def locate(match):
        index = int(match.group(2))
        top, left = (110, 12 + 60 * positions[index]) if index in positions else (2200 + index * 50, 12)
        return match.group(1) + f"top:{top}px;left:{left}px"

    html, n = re.subn(r'(<img id="photo(\d+)"[^>]*position:absolute;)top:\d+px;left:\d+px', locate, html)
    assert n == count and "if (event.target.id" not in html
    # Keep the HTML length constant even for two-digit indexes.
    return html.encode().ljust(6400)


def trial(case, arm, pair):
    configure = dispatch.configure
    visible = VISIBLE[case]

    def thumbnails(server, extension, png, options):
        configure(server, extension, png, options)
        server.count = 28
        server.hero = visible[-1]
        server.image = server.background = png(48, 32)
        server.fixture = page(visible, server.count)

    with patch.object(dispatch, "configure", thumbnails):
        observation = sample(f"dispatch-gallery8-{arm}", secure=True, test_zip=True)
    assert observation["visible"] == visible
    row = dict(case=case, arm=arm, pair=pair, first_four=[i for i, ms in observation["starts"][:4]])
    for key in ("protocol", "requests", "body_bytes", "decoded", "order", *METRICS):
        if observation.get(key):
            row[key] = observation[key]
    return row


def main():
    samples = []
    for pair in range(1, 7):
        for case in VISIBLE:
            arms = ("plain", "active")
            for arm in (arms if pair % 2 else reversed(arms)):
                row = trial(case, arm, pair)
                print(json.dumps(row), file=sys.stderr, flush=True)
                samples.append(row)
    assert len({row["body_bytes"] for row in samples}) == 1
    result = {
        "browser": subprocess.check_output(["firefox", "--version"], text=True).strip(),
        "extension": json.loads((ROOT / "firefox/manifest.json").read_text())["version"],
        "method": "HTTPS over loopback, HTTP/1.1 with eight connections. Equal bytes per arm. "
                  "60 ms response delays, 500000 B/s shared in 4096-byte blocks. 28 no-store 48x32 PNG files. "
                  "Four visible images per page. selected_ms measures completion of the last one to decode. "
                  "Times in milliseconds since scripted click. first_four lists GET indexes seen by the server. "
                  "Fresh profiles and alternating arm order. No hints, cache hits or supplemental byte ranges.",
        "visible_by_index": VISIBLE,
        "statistics": {case: statistics([r for r in samples if r["case"] == case]) for case in VISIBLE},
        "samples": samples,
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
