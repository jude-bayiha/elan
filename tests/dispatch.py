"""Measure original requests on a shared link without any site or extension hints."""
from collections import Counter
import json
import threading
import time


CASES = ("last", "first", "single", "fast", "unplaced", "dynamic", "empty", "stall", "heavy")
ARMS = ("plain", "control", "active")
MODES = tuple(f"dispatch-{case}-{arm}" for case in CASES for arm in ARMS)
WARM = b"""<!doctype html><link rel="icon" href="data:,"><a href="/">Visit</a>
<script>
fetch("/go").then(() => setTimeout(() => {
  sessionStorage.click = performance.timeOrigin + performance.now();
  document.links[0].click();
}, 250));
</script>"""


def page(case, count, hero):
    markup = []
    for i in range(count):
        top = 64 if i == hero else 3000 + i * 150
        position = f'width="160" height="128" style="position:absolute;top:{top}px;left:8px"'
        if case == "unplaced" and i != hero:
            position = 'style="display:none"'
        markup.append(f'<img id="photo{i}" loading="eager" src="/p{i}.png?fixture=private" {position}>')
    pictures = "".join(markup)
    if case == "dynamic":
        pictures = ('<script>setTimeout(()=>{history.pushState({}, "", "/view");'
                    f'document.body.insertAdjacentHTML("beforeend",{json.dumps(pictures)})'
                    '}, 400)</script>')
    return ("""<!doctype html><meta charset="utf-8"><link rel="icon" href="data:,">
<title>Shared link</title><script>
const target = """ + str(hero) + """;
const click = +sessionStorage.click - performance.timeOrigin;
const ms = value => Math.round(value - click);
let selected = 0, count = 0, lcp = 0;
if (PerformanceObserver.supportedEntryTypes.includes("largest-contentful-paint")) {
  new PerformanceObserver(list => { for (const e of list.getEntries()) lcp = e.startTime; })
    .observe({type:"largest-contentful-paint", buffered:true});
}
document.addEventListener("load", async event => {
  if (event.target.tagName !== "IMG") return;
  await event.target.decode();
  if (event.target.id === "photo" + target) selected = performance.now();
  if (++count !== """ + str(count) + """) return;
  const all = performance.now();
  setTimeout(async () => {
    const canvas = document.createElement("canvas").getContext("2d");
    const valid = Array.from(document.images).every(i => {
      canvas.drawImage(i, 0, 127, 1, 1, 0, 0, 1, 1);
      return String(canvas.getImageData(0, 0, 1, 1).data) === "127,80,120,255";
    });
    const nav = performance.getEntriesByType("navigation")[0];
    const fcp = performance.getEntriesByName("first-contentful-paint")[0];
    const nodes = document.querySelectorAll("link[rel=preload],link[rel=modulepreload],link[rel=preconnect],link[rel=prefetch]");
    await fetch("/result", {method:"POST", body:JSON.stringify({
      valid, decoded:count, hints:nodes.length, selected_ms:selected ? ms(selected) : 0,
      paint_ms:fcp ? ms(fcp.startTime) : 0, largest_ms:lcp ? ms(lcp) : 0,
      ttfb_ms:ms(nav.responseStart), load_ms:ms(nav.loadEventEnd), all_ms:ms(all),
      navigation_ms:Math.round(nav.loadEventEnd)
    })});
  }, 350);
}, true);
</script><body><h1>Gallery</h1>""" + pictures).encode()


def configure(server, extension, png):
    _, case, arm = server.scenario.split("-")
    server.case, server.arm = case, arm
    server.count = 1 if case == "single" else 7 if case == "heavy" else 20
    server.hero = -1 if case == "empty" else 0 if case in ("single", "first") else server.count - 1
    server.image = png(160, 128)
    server.background = png(1024, 512) if case == "heavy" else server.image
    server.fixture = page(case, server.count, server.hero)
    server.lock = threading.Lock()
    server.starts = []
    if case == "fast":
        server.shaper.rate = 12500000
    if arm != "plain":
        # Model the user granting the optional permission. Only the
        # manifest in the disposable profile is changed for the active arm.
        manifest = extension / "manifest.json"
        data = json.loads(manifest.read_text())
        data["permissions"].extend(data.pop("optional_permissions"))
        manifest.write_text(json.dumps(data))
    if arm == "control":
        with (extension / "background.js").open("a") as js:
            js.write('\nchangeMode("control", []);\n')


def serve(handler):
    server, path = handler.server, handler.path
    mime = "text/html"
    if path == "/warm":
        data = WARM
    elif path == "/go":
        server.reported.wait(15)
        data = b"ok"
    elif path == "/result":
        server.result = json.loads(handler.rfile.read(int(handler.headers["Content-Length"])))
        data = b""
    elif path == "/":
        server.requests += 1
        server.start = time.monotonic()
        data = server.fixture
        time.sleep(.06)
    elif path.startswith("/p") and path.endswith(".png?fixture=private"):
        index = int(path[2:].split(".")[0])
        with server.lock:
            server.starts.append((index, round(1000 * (time.monotonic() - server.start)),
                                  "trial=dispatch" in handler.headers.get("Cookie", ""),
                                  "Range" in handler.headers))
        mime = "image/png"
        data = server.image if index == server.hero else server.background
        if server.case == "stall" and index == server.hero:
            time.sleep(1.8)
        elif server.case != "fast":
            time.sleep(.06)
    else:
        server.results.append(path)
        handler.send_error(404)
        return
    handler.send_response(200)
    if path == "/":
        handler.send_header("Set-Cookie", "trial=dispatch; Secure; HttpOnly; SameSite=Lax")
    handler.send_header("Content-Type", mime)
    handler.send_header("Cache-Control", "private, no-store")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    for offset in range(0, len(data), 4096):
        block = data[offset:offset + 4096]
        if path == "/" or mime == "image/png":
            server.shaper.wait(len(block))
            with server.lock:
                server.sent += len(block)
        handler.wfile.write(block)
    if path == "/result":
        server.done.set()


def verify(server, journal):
    if server.arm != "plain":
        deadline = time.monotonic() + 14
        while not (journal.exists() and '"type":"demarrage"' in journal.read_text()):
            assert time.monotonic() < deadline, "Missing extension startup"
            time.sleep(.04)
    server.reported.set()
    assert server.done.wait(36 if server.case == "heavy" else 16), server.starts
    result = server.result
    assert not server.results and server.requests == 1, (server.results, server.requests)
    assert not result["hints"] and result["valid"] and result["decoded"] == server.count, result
    assert server.sent == len(server.fixture) + len(server.image) + len(server.background) * (server.count - 1)
    assert Counter(s[0] for s in server.starts) == Counter(range(server.count)), server.starts
    assert all(cookie and not ranged for _, _, cookie, ranged in server.starts), server.starts
    assert bool(result["selected_ms"]) == (server.hero >= 0), result
    if server.arm == "plain":
        assert not journal.exists()
    else:
        raw = journal.read_text()
        assert not any(text in raw for text in ("127.0.0.1", "trial=dispatch", "fixture=private", "/p1.png"))
        rows = [json.loads(line) for line in raw.splitlines()]
        page = [r for r in rows if r["type"] == "page"][-1]
        assert page["mode"] == ("actif" if server.arm == "active" else "temoin")
        assert result["navigation_ms"] == page["charge_ms"]
        assert not page["prechargements"] and not page["preconnexions"] and not page["octets_retenus"]
        assert all(not g["examinees"] for g in page["decisions"].values())
        if server.arm == "active" and server.case != "dynamic":
            assert page["exclusions"] == {"cookie": server.count}, page["exclusions"]
        result["order"] = page.get("ordonnancement")
    return dict(mode=server.scenario, body_bytes=server.sent, requests=server.count + 1,
                starts=[s[:2] for s in server.starts], **result)
