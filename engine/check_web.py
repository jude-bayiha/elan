"""Opt-in cold Firefox measurements on fixed public pages, without login or interaction."""
import argparse
from collections import defaultdict
import configparser
import itertools
import json
import os
from pathlib import Path
import signal
import socket
from statistics import median
import subprocess
import tempfile
import time

from check_firefox import profile_settings
from runtime import find_firefox, prepare


PAGES = {
    "github": ("https://github.com/jude-bayiha/elan/blob/main/docs/benchmarks.md#measured-results-in-0111",
               "article", "Measured results in 0.11.1"),
    "wikipedia": ("https://fr.wikipedia.org/wiki/Yaound%C3%A9", "h1", "Yaoundé"),
    "python": ("https://www.python.org/", "main, #content", "Python"),
}
CONNECTION_LIMIT = 6

# Return only timings, counts and validation flags. No page content, request
# addresses, headers or tokens leave the disposable profile.
TIMINGS = """
const [expected, selector, marker, track, finish] = arguments;
if (track && location.href === "about:blank") {
  finish(null);
  return;
}
const ms = n => n > 0 ? Math.round(n) : null;
const section = {};
let timer;
if (track) {
  // The requested heading can arrive well after the first paint of the site shell.
  section.observer_start_ms = Math.round(performance.now());
  section.heading_dom_ms = section.heading_view_ms = null;
  section.first_below_ms = section.last_below_ms = null;
  function sample() {
    const heading = [...document.querySelectorAll("article h3")]
      .find(h => h.textContent.includes(marker));
    if (!heading || document.hidden) return;
    section.heading_dom_ms ??= Math.round(performance.now());
    const range = document.createRange();
    range.selectNodeContents(heading);
    const r = range.getBoundingClientRect();
    if (!(r.width && r.height) ||
        !heading.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) return;
    if (r.top >= innerHeight) {
      section.last_below_ms = Math.round(performance.now());
      section.first_below_ms ??= section.last_below_ms;
      return;
    }
    const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
    if (hit && heading.contains(hit)) {
      section.heading_view_ms = Math.round(performance.now());
      clearInterval(timer);
    }
  }
  timer = setInterval(sample, 150);
  sample();
}
let lcp = 0, observer;
if (PerformanceObserver.supportedEntryTypes.includes('largest-contentful-paint')) {
  observer = new PerformanceObserver(list => {
    for (const e of list.getEntries()) lcp = Math.max(lcp, e.startTime);
  });
  observer.observe({type:"largest-contentful-paint", buffered:true});
}
function collect() {
  clearInterval(timer);
  observer?.disconnect();
  const nav = performance.getEntriesByType("navigation")[0];
  const url = new URL(expected), target = document.querySelector(selector);
  const found = !!target && target.innerText.includes(marker);
  const content = performance.getEntriesByName("first-contentful-paint", "paint")[0];
  const resources = performance.getEntriesByType("resource");
  // Group completed transfers by initiator, without retaining their names.
  // A late response is a lead for investigation, not proof that it blocked load.
  const initiators = {};
  for (const entry of resources) {
    if (!(entry.responseEnd > 0 && entry.responseEnd <= nav.loadEventEnd)) continue;
    const kind = ["script", "link", "img", "css", "fetch", "xmlhttprequest", "iframe"]
      .includes(entry.initiatorType) ? entry.initiatorType : "other";
    const group = initiators[kind] ??= {count: 0, last_end_ms: 0, longest_ms: 0};
    group.count++;
    group.last_end_ms = Math.max(group.last_end_ms, Math.round(entry.responseEnd));
    group.longest_ms = Math.max(group.longest_ms, Math.round(entry.duration));
  }
  let largest = null, area = 0;
  const images = [...document.images].filter(img => {
    const r = img.getBoundingClientRect();
    const w = Math.min(r.right, innerWidth) - Math.max(r.left, 0);
    const h = Math.min(r.bottom, innerHeight) - Math.max(r.top, 0);
    if (w <= 0 || h <= 0) return false;
    if (w * h > area) {
      largest = img;
      area = w * h;
    }
    return true;
  });
  // Use only an unambiguous, completed transfer. Do not request the image again.
  const entries = largest?.complete && largest.naturalWidth ?
    resources.filter(e => e.name === largest.currentSrc) : [];
  finish({
    ...section,
    match: found && location.origin===url.origin &&
           decodeURI(location.pathname)===decodeURI(url.pathname),
    visible: !document.hidden,
    viewport: [innerWidth,innerHeight], status: nav.responseStatus || null,
    protocol: nav.nextHopProtocol, ttfb_ms: ms(nav.responseStart),
    html_done_ms: ms(nav.responseEnd), dom_ms: ms(nav.domContentLoadedEventEnd),
    fcp_ms: ms(content?.startTime), lcp_ms: ms(lcp), load_ms: ms(nav.loadEventEnd),
    image_end_ms: entries.length === 1 ? ms(entries[0].responseEnd) : null,
    resources: resources.length, initiators, images: images.length,
    images_ok: images.filter(img=>img.complete && img.naturalWidth > 0).length
  });
}
const afterLoad = () => setTimeout(collect, 1500);
if (track && document.readyState !== "complete") {
  addEventListener("load", afterLoad, {once: true});
} else {
  afterLoad();
}
"""


def packet(stream):
    size = bytearray()
    while (byte := stream.read(1)) != b":":
        if not byte.isdigit() or len(size) > 7:
            raise ValueError("Invalid Marionette packet")
        size.extend(byte)
    if not 0 < int(size) <= 4_000_000:
        raise ValueError("Invalid Marionette length")
    return json.loads(stream.read(int(size)))


def measure(profile, process, page, timeout, track=False):
    port = profile / "MarionetteActivePort"
    for _ in range(300):
        if port.is_file() and port.stat().st_size:
            break
        if process.poll() is not None:
            raise RuntimeError("browser-exited")
        time.sleep(.08)
    with socket.create_connection(("127.0.0.1", int(port.read_text())), timeout=timeout + 12) as sock, \
            sock.makefile("rb") as stream:
        if packet(stream).get("applicationType") != "gecko":
            raise RuntimeError("unexpected-browser")
        ids = itertools.count()

        def command(op, **params):
            i = next(ids)
            payload = json.dumps([0, i, "WebDriver:" + op, params]).encode()
            sock.sendall(str(len(payload)).encode() + b":" + payload)
            reply = packet(stream)
            if reply[:3] != [1, i, None]:
                if reply[2] and reply[2].get("error") == "timeout":
                    raise TimeoutError
                raise RuntimeError(op)
            return reply[3]

        capabilities = {"pageLoadStrategy": "none"} if track else {}
        session = command("NewSession", **capabilities)
        if track and session["capabilities"]["pageLoadStrategy"] != "none":
            raise RuntimeError("navigation-strategy")
        command("SetTimeouts", pageLoad=timeout * 1000)
        deadline = time.monotonic() + timeout
        arguments = [*PAGES[page], track]
        try:
            command("Navigate", url=PAGES[page][0])
            if track:
                # Wait for the requested document to replace the initial blank page.
                while (left := deadline - time.monotonic()) > 0:
                    command("SetTimeouts", script=round(left * 1000) + 1500)
                    value = command("ExecuteAsyncScript", script=TIMINGS, args=arguments)["value"]
                    if value is not None:
                        return value
                    time.sleep(.1)
                raise TimeoutError
        except TimeoutError:
            # A navigation timeout can leave useful partial paint metrics.
            # Never treat a stopped navigation as a completed page load.
            try:
                partial = command("ExecuteAsyncScript", script=TIMINGS, args=[*PAGES[page], False])["value"]
            except (OSError, ValueError, RuntimeError):
                partial = {}
            return {**partial, "load_ms": None, "failure": "navigation-timeout"}
        return command("ExecuteAsyncScript", script=TIMINGS, args=arguments)["value"]


def visit(binary, page, mode, timeout, track=False):
    with tempfile.TemporaryDirectory(prefix="elan-live-") as tmp:
        home = Path(tmp)
        profile = profile_settings(home, {
            "network.http.max-persistent-connections-per-server": CONNECTION_LIMIT, "marionette.port": 0,
            "browser.aboutwelcome.enabled": False, "browser.startup.homepage_override.mstone": "ignore",
        })
        env = {**os.environ, "HOME": tmp, "XDG_CONFIG_HOME": tmp, "XDG_CACHE_HOME": tmp,
               "XDG_DATA_HOME": tmp, "ELAN_ENGINE_MODE": mode, "ELAN_ENGINE_NO_STATS": "0",
               "MOZ_HEADLESS_WIDTH": "1366", "MOZ_HEADLESS_HEIGHT": "768"}
        process = subprocess.Popen([str(binary), "--headless", "--no-remote", "--profile",
                                    str(profile), "--marionette", "about:blank"],
                                   env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            row = measure(profile, process, page, timeout, track)
            if mode != "stock":
                stats = json.loads((profile / "elan-engine.json").read_text())
                if stats["mode"] != mode or not stats["types"]["document"]["seen"]:
                    raise RuntimeError("engine-mode")
                row["engine"] = stats
            return row
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)


def valid(row):
    return bool(not row.get("failure") and row.get("match") and row.get("visible")
                and row.get("load_ms") and row.get("fcp_ms") and row.get("viewport")
                and "images" in row and row.get("images_ok") == row["images"]
                and row.get("status") in (None, 200))


def summarize(rows):
    """Compare only successful matched visits with the same viewport."""
    pairs = defaultdict(dict)
    for row in rows:
        arm = row["mode"]
        pair = pairs[(row["page"], row["round"])]
        if arm in pair:
            raise ValueError("Duplicate page, round and mode")
        pair[arm] = row
    pages = defaultdict(list)
    tracking = {}
    rejected = []
    for (page, number), pair in pairs.items():
        if (set(pair) != {"stock", "engine"} or not all(map(valid, pair.values()))
                or pair["engine"].get("engine", {}).get("mode") != "engine"
                or pair["stock"].get("setup") != pair["engine"].get("setup")
                or pair["stock"]["viewport"] != pair["engine"]["viewport"]):
            rejected.append([page, number])
            continue
        tracked = pair["stock"].get("setup", {}).get("track_heading", False)
        if tracking.setdefault(page, tracked) != tracked:
            raise ValueError("Summarize heading probes separately from passive visits")
        pages[page].append(pair)
    result = {}
    for page, matches in pages.items():
        summary = {"pairs": len(matches)}
        for field in ("ttfb_ms", "fcp_ms", "lcp_ms", "image_end_ms", "heading_dom_ms",
                      "heading_view_ms", "load_ms"):
            points = [(r["stock"].get(field), r["engine"].get(field)) for r in matches]
            points = [(a, b) for a, b in points if a and b]
            if points:
                summary[field] = {"stock": median(a for a, _ in points),
                                  "engine": median(b for _, b in points),
                                  "paired_delta": median(b - a for a, b in points),
                                  "faster": sum(b < a for a, b in points), "n": len(points)}
        result[page] = summary
    return {"pages": result, "excluded": rejected}


def terminate(signum, frame):
    # Allow the profile and browser context managers to finish cleanup on SIGTERM.
    raise SystemExit(128 + signum)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--internet", action="store_true", help="Allow visits to public pages")
    choice.add_argument("--summarize", type=Path, nargs="+", help="Analyze JSONL reports offline")
    parser.add_argument("--pages", choices=PAGES, nargs="+", default=list(PAGES))
    parser.add_argument("--track-heading", action="store_true",
                        help="Sample the benchmark heading during navigation (use --pages github)")
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--first-round", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=150, help="Page load limit in seconds (default 150)")
    parser.add_argument("--firefox-dir", type=Path, help="Directory of an unpacked Linux Firefox build")
    parser.add_argument("--report", type=Path, help="New local JSONL file for --internet")
    args = parser.parse_args()
    if args.summarize:
        data = (json.loads(line) for path in args.summarize for line in path.read_text().splitlines())
        try:
            print(json.dumps(summarize(data), indent=2))
        except (KeyError, ValueError) as error:
            parser.error(f"Invalid report. {error}")
        return
    if not args.report or min(args.rounds, args.first_round, args.timeout) <= 0:
        parser.error("Use --report and positive round and timeout values")
    if len(args.pages) != len(set(args.pages)):
        parser.error("Specify each page once. Use --rounds for repeated visits.")
    if args.track_heading and args.pages != ["github"]:
        parser.error("--track-heading requires --pages github")
    signal.signal(signal.SIGTERM, terminate)
    source = find_firefox(args.firefox_dir)
    config = configparser.ConfigParser(interpolation=None, strict=False)
    config.read(source / "application.ini")
    setup = {"firefox": config["App"]["Version"], "build": config["App"]["BuildID"],
             "timeout_s": args.timeout, "connection_limit": CONNECTION_LIMIT,
             "track_heading": args.track_heading}
    with tempfile.TemporaryDirectory(prefix="elan-bench-") as cache, args.report.open("x") as report:
        test = prepare(source, Path(cache))
        for i in range(args.first_round, args.first_round + args.rounds):
            for n, page in enumerate(args.pages):
                modes = ("stock", "engine") if (i + n) % 2 else ("engine", "stock")
                for mode in modes:
                    print(f"Round {i} {page} {mode}", flush=True)
                    row = {"round": i, "page": page, "mode": mode, "setup": setup}
                    try:
                        row.update(visit((source if mode == "stock" else test) / "firefox",
                                         page, mode, args.timeout, args.track_heading))
                    except (SystemExit, KeyboardInterrupt):
                        row["failure"] = "interrupted"
                        raise
                    except (TimeoutError, OSError, ValueError, RuntimeError) as error:
                        row["failure"] = str(error) if type(error) is RuntimeError else type(error).__name__
                    finally:
                        report.write(json.dumps(row) + "\n")
                        report.flush()
                    print({k: v for k, v in row.items() if k not in ("engine", "initiators")},
                          flush=True)
                    if row.get("status") in (403, 429) or row.get("failure") in (
                            "SetTimeouts", "NewSession", "ExecuteAsyncScript", "browser-exited"):
                        raise SystemExit("Stopped on browser or site error")


if __name__ == "__main__":
    main()
