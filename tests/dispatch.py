"""Measure original requests on a shared link without any site or extension hints."""
from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time


ASSETS = {
    "script": ("/app.js", "text/javascript", b"window.appReady()" + b" " * 32768),
    "style": ("/app.css", "text/css", b"body{--ready:yes}" + b" " * 32768),
    "data": ("/app.json", "application/json", b'{"ready":true}' + b" " * 32768),
}
# A normal page needs a stylesheet, a script and a data response. Check
# the actual control is visible and enabled before the synthetic click.
ARTICLE_FILES = (
    ASSETS["style"],
    ("/article.js", "text/javascript", b"""
    (async () => {
      const info = await fetch("/app.json").then(r => r.json());
      if (!info.ready || getComputedStyle(document.body).getPropertyValue("--ready") !== "yes") return;
      const button = document.querySelector("button");
      button.addEventListener("click", appReady, {once:true});
      button.disabled = false;
      const box = button.getBoundingClientRect();
      if (document.elementFromPoint(box.x + box.width/2, box.y + box.height/2) === button) button.click();
    })();
    """.ljust(32768)),
    ASSETS["data"],
)
ARTICLES = {"article8": .06, "articlefar8": .4, "articleh2": .06, "articlefarh2": .4}
MULTIPLEX = ("h2", "articleh2", "articlefarh2")
HEAVY = ("heavy", "open8", "full8")
THUMBNAILS = {"front8": [0, 1, 2, 3], "mixed8": [1, 6, 14, 25], "back8": [24, 25, 26, 27]}
CACHE = ("cached8", "revalidate8")
EIGHT = ("open8", "full8", "gallery8", "responsive8", *THUMBNAILS, *CACHE, "article8", "articlefar8")
CASES = ("last", "first", "single", "fast", "unplaced", "dynamic", "empty", "stall", "route", "h2", "gallery8",
         "responsive8", *HEAVY, *ASSETS, *THUMBNAILS, *CACHE, *ARTICLES)
ARMS = ("plain", "control", "active", "default")
MODES = tuple(f"dispatch-{case}-{arm}" for case in CASES for arm in ARMS)
H2_MODES = frozenset(f"dispatch-{case}-{arm}" for case in MULTIPLEX for arm in ARMS)
WARM = b"""<!doctype html><link rel="icon" href="data:,"><a href="/">Visit</a>
<script>
fetch("/go").then(() => setTimeout(() => {
  sessionStorage.click = performance.timeOrigin + performance.now();
  document.links[0].click();
}, 250));
</script>"""


@contextmanager
def route(server, options):
    """A fixed local endpoint accepts CONNECT only for the fixture's own reserved name.

    It has no upstream socket. The HTTPS handler itself runs on the accepted
    connection. Direct routing would leave the .test name unreachable.
    """
    host = f"dispatch.test:{server.server_port}"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_CONNECT(self):
            if self.path != host:
                self.send_error(403)
                return
            self.send_response(200, "Connection Established")
            self.end_headers()
            with server.socket.context.wrap_socket(self.connection, server_side=True) as channel:
                channel.via_fixture = True
                server.RequestHandlerClass(channel, self.client_address, server)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as probe:
        options["network.proxy.ssl_port"] = probe.server_port
        thread = threading.Thread(target=probe.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"https://{host}/"
        finally:
            probe.shutdown()
            thread.join()


def page(case, count, hero):
    article = case in ARTICLES
    visible = THUMBNAILS.get(case, [hero] if hero >= 0 else [])
    width, height = (48, 32) if case in THUMBNAILS else (160, 128)
    markup = []
    for i in range(count):
        top, left = (180 if article else 64, 8 + 60 * visible.index(i)) if i in visible else (3000 + i * 150, 8)
        position = f'width="{width}" height="{height}" style="position:absolute;top:{top}px;left:{left}px"'
        if case == "unplaced" and i != hero:
            position = 'style="display:none"'
        url = f"/p{i}.png?fixture=private"
        if case == "responsive8":
            # The fallback and the mismatched media branch must never reach the server.
            tag = f'<img id="photo{i}" loading="eager" src="/unused.png" {position}'
            if i % 2:
                markup.append(tag + f' srcset="{url} 1x">')
            else:
                markup.append('<picture><source media="(max-width: 1px)" srcset="/unused.png">'
                              f'<source srcset="{url}">{tag}></picture>')
        else:
            markup.append(f'<img id="photo{i}" loading="eager" src="{url}" {position}>')
    pictures = "".join(markup)
    if case in ASSETS:
        pictures += {
            "script": '<script src="/app.js"></script>',
            "style": ('<link rel="stylesheet" href="/app.css"><script>'
                      'if(getComputedStyle(document.body).getPropertyValue("--ready")==="yes")appReady()</script>'),
            "data": '<script>fetch("/app.json").then(r=>r.json()).then(r=>{if(r.ready)appReady()})</script>',
        }[case]
    if case == "dynamic":
        pictures = ('<script>setTimeout(()=>{history.pushState({}, "", "/view");'
                    f'document.body.insertAdjacentHTML("beforeend",{json.dumps(pictures)})'
                    '}, 400)</script>')
    head = '<link rel="stylesheet" href="/app.css"><script defer src="/article.js"></script>' if article else ""
    control = '<button disabled>Start</button>' if case in ASSETS or article else ""
    return ("""<!doctype html><meta charset="utf-8"><link rel="icon" href="data:,">
<title>Shared link</title><script>
const targets = """ + json.dumps(visible) + """;
const [width, height] = """ + json.dumps([width, height]) + """;
const click = +sessionStorage.click - performance.timeOrigin;
const ms = value => Math.round(value - click);
let selected = 0, count = 0, lcp = 0, ready = 0;
function appReady() {
  const button = document.querySelector("button");
  button.disabled = false;
  ready = performance.now();
}
if (PerformanceObserver.supportedEntryTypes.includes("largest-contentful-paint")) {
  new PerformanceObserver(list => { for (const e of list.getEntries()) lcp = e.startTime; })
    .observe({type:"largest-contentful-paint", buffered:true});
}
document.addEventListener("load", async event => {
  if (event.target.tagName !== "IMG") return;
  await event.target.decode();
  if (targets.includes(+event.target.id.slice(5))) selected = performance.now();
  if (++count !== """ + str(count) + """) return;
  const all = performance.now();
  setTimeout(async () => {
    const canvas = document.createElement("canvas").getContext("2d");
    const valid = Array.from(document.images).every(i => {
      const large = (count === 7 || count === 9) && !targets.includes(+i.id.slice(5));
      if(i.naturalWidth !== (large ? 1024 : width) || i.naturalHeight !== (large ? 512 : height)) return false;
      canvas.drawImage(i, 0, i.naturalHeight-1, 1, 1, 0, 0, 1, 1);
      const red = (i.naturalHeight - 1) % 256;
      return String(canvas.getImageData(0, 0, 1, 1).data) === red + ",80,120,255";
    });
    const visible = Array.from(document.images).filter(i => {
      const r = i.getBoundingClientRect();
      return r.width && r.height && r.top < innerHeight && r.left < innerWidth;
    }).map(i => +i.id.slice(5));
    const nav = performance.getEntriesByType("navigation")[0];
    const fcp = performance.getEntriesByName("first-contentful-paint")[0];
    const nodes = document.querySelectorAll("link[rel=preload],link[rel=modulepreload],link[rel=preconnect],link[rel=prefetch]");
    await fetch("/result", {method:"POST", body:JSON.stringify({
      valid, visible, decoded:count, hints:nodes.length, protocol:nav.nextHopProtocol, selected_ms:selected ? ms(selected) : 0,
      ready_ms:ready ? ms(ready) : 0,
      paint_ms:fcp ? ms(fcp.startTime) : 0, largest_ms:lcp ? ms(lcp) : 0,
      ttfb_ms:ms(nav.responseStart), load_ms:ms(nav.loadEventEnd), all_ms:ms(all),
      navigation_ms:Math.round(nav.loadEventEnd)
    })});
  }, 350);
}, true);
</script>""" + head + '<body><h1>Gallery</h1>' + control + pictures).encode()


def configure(server, extension, png, options):
    _, case, arm = server.scenario.split("-")
    server.case, server.arm = case, arm
    files = ARTICLE_FILES if case in ARTICLES else (ASSETS[case],) if case in ASSETS else ()
    server.assets = {path: (-index, mime, data) for index, (path, mime, data) in enumerate(files, 1)}
    server.ends = {}
    server.delay = ARTICLES.get(case, .06)
    if case in EIGHT:
        options["network.http.max-persistent-connections-per-server"] = 8
    server.count = {"single": 1, "heavy": 7, "open8": 7, "full8": 9}.get(case, 28 if case in THUMBNAILS else 20)
    server.hero = -1 if case in ("empty", *ASSETS) else 0 if case in ("single", "first") else server.count - 1
    server.image = png(48, 32) if case in THUMBNAILS else png(160, 128)
    server.background = png(1024, 512) if case in HEAVY else server.image
    server.fixture = page(case, server.count, server.hero)
    if case in THUMBNAILS:
        # Keep the HTML length constant even for two-digit image indexes.
        server.fixture = server.fixture.ljust(7000)
    server.lock = threading.Lock()
    server.starts = []
    server.prior = []
    if case == "fast":
        server.shaper.rate = 12500000
    if arm in ("active", "control"):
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
    for name in ("Purpose", "Sec-Purpose", "X-Moz"):
        assert "prefetch" not in handler.headers.get(name, "").lower()
    if server.case == "route":
        assert getattr(handler.connection, "via_fixture", False)
    mime = "text/html"
    cache = server.case in CACHE
    repeat = cache and path == f"/p{server.hero}.png?fixture=private"
    status = 200
    if path == "/warm":
        data = WARM
        if cache:
            # The first page displays the same photo. Wait for its decode
            # before following the link. No hidden or speculative request.
            image = f'<img src="/p{server.hero}.png?fixture=private">'.encode()
            data = data.replace(b"<script>", image + b"<script>").replace(
                b'fetch("/go")', b'Promise.all([fetch("/go"),document.images[0].decode()])')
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
        time.sleep(server.delay)
    elif (path.startswith("/p") and path.endswith(".png?fixture=private")) or path in server.assets:
        index = server.assets[path][0] if path in server.assets else int(path[2:].split(".")[0])
        with server.lock:
            if not server.requests:
                assert repeat
                server.prior.append(index)
                assert "Range" not in handler.headers and "If-None-Match" not in handler.headers
                assert "trial=dispatch" in handler.headers.get("Cookie", "")
            else:
                server.starts.append((index, round(1000 * (time.monotonic() - server.start)),
                                      "trial=dispatch" in handler.headers.get("Cookie", ""),
                                      "Range" in handler.headers))
        if index < 0:
            _, mime, data = server.assets[path]
        else:
            mime = "image/png"
            data = server.image if index == server.hero else server.background
            if repeat and server.requests:
                assert server.case == "revalidate8" and handler.headers.get("If-None-Match") == '"photo"'
                status, data = 304, b""
        if server.case == "stall" and index == server.hero:
            time.sleep(1.8)
        elif server.case != "fast":
            time.sleep(server.delay)
    else:
        server.results.append(path)
        handler.send_error(404)
        return
    handler.send_response(status)
    if path == "/" or (cache and path == "/warm"):
        handler.send_header("Set-Cookie", "trial=dispatch; Secure; HttpOnly; SameSite=Lax")
    handler.send_header("Content-Type", mime)
    if repeat:
        handler.send_header("ETag", '"photo"')
        handler.send_header("Cache-Control", "private, " + ("max-age=3600" if server.case == "cached8" else "no-cache"))
    else:
        handler.send_header("Cache-Control", "private, no-store")
    if status != 304:
        handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    for offset in range(0, len(data), 4096):
        block = data[offset:offset + 4096]
        if path not in ("/warm", "/go", "/result"):
            server.shaper.wait(len(block))
            with server.lock:
                server.sent += len(block)
        handler.wfile.write(block)
    if path in server.assets:
        server.ends[index] = round(1000 * (time.monotonic() - server.start))
    if path == "/result":
        server.done.set()


def verify(server, journal):
    if server.arm != "plain":
        deadline = time.monotonic() + 14
        while not (journal.exists() and '"type":"demarrage"' in journal.read_text()):
            assert time.monotonic() < deadline, "Missing extension startup"
            time.sleep(.04)
    server.reported.set()
    assert server.done.wait(45 if server.case in HEAVY else 16), server.starts
    result = server.result
    assert result["protocol"] == ("h2" if server.case in MULTIPLEX else "http/1.1"), result
    assert not server.results and server.requests == 1, (server.results, server.requests)
    assert not result["hints"] and result["valid"] and result["decoded"] == server.count, result
    assets = len(server.assets)
    expected = len(server.fixture) + len(server.image) + len(server.background) * (server.count - 1)
    assert server.sent == expected + sum(len(body) for _, _, body in server.assets.values())
    cached = server.case == "cached8"
    assert server.prior == ([server.hero] if server.case in CACHE else []), server.prior
    assert Counter(s[0] for s in server.starts) == Counter(range(-assets, server.count - cached)), server.starts
    body_bytes = server.sent
    if server.prior:
        result["previous_image_requests"] = len(server.prior)
        result["revalidated"] = not cached
        # Exclude the previous page from the reported network size.
        body_bytes -= len(server.image)
    assert bool(result["ready_ms"]) == bool(assets)
    if assets:
        assert len(server.ends) == assets
        result["asset_sent_ms"] = max(server.ends.values())
        result["first_image_ms"] = min(ms for i, ms, *_ in server.starts if i >= 0)
        if server.case in ARTICLES:
            result["response_delay_ms"] = round(1000 * server.delay)
            result["both_ms"] = max(result["selected_ms"], result["ready_ms"])
            result["asset_ends_ms"] = [server.ends[-i] for i in range(1, assets+1)]
    assert all(cookie and not ranged for _, _, cookie, ranged in server.starts), server.starts
    assert bool(result["selected_ms"]) == (server.hero >= 0), result
    assert result["visible"] == THUMBNAILS.get(server.case, [server.hero] if server.hero >= 0 else [])
    if server.arm == "plain":
        assert not journal.exists()
    else:
        raw = journal.read_text()
        assert not any(text in raw for text in ("127.0.0.1", "dispatch.test", "trial=dispatch", "fixture=private", "/p1.png"))
        rows = [json.loads(line) for line in raw.splitlines()]
        page = [r for r in rows if r["type"] == "page"][-1]
        assert page["mode"] == ("temoin" if server.arm == "control" else "actif")
        assert page["schema"] == 9
        assert page["strategie"] == {"active": "priorite", "default": "demande", "control": "temoin"}[server.arm]
        assert result["navigation_ms"] == page["charge_ms"]
        assert not page["prechargements"] and not page["preconnexions"] and not page["octets_retenus"]
        assert all(not g["examinees"] for g in page["decisions"].values())
        if server.arm == "active" and server.case != "dynamic":
            assert page["exclusions"] == {"cookie": server.count - cached}, page["exclusions"]
        order = page["ordonnancement"]
        if server.case == "responsive8":
            assert page["trafic"]["images"] == server.count
            if server.arm == "active":
                assert order["examinees"] > 0, order
        if server.case == "dynamic":
            assert not any(order.values()), order
            late = [r for r in rows if r["type"] == "activite" and r["page"] == page["page"]]
            assert sum(r["trafic"]["images"] for r in late) == server.count, late
            for entry in late:
                for k, n in entry["ordonnancement"].items():
                    order[k] = max(n, order[k]) if k == "attente_max_ms" else order[k] + n
        if server.arm in ("default", "control"):
            assert not any(order.values()), order
        if server.case in ("empty", "unplaced", "single", "cached8"):
            assert not order["differees"], order
        if order["prioritaires"] and order["differees"] == server.count - 1:
            assert next(i for i, *_ in server.starts if i >= 0) == server.hero, server.starts
        result["order"] = order
    return dict(mode=server.scenario, body_bytes=body_bytes, requests=len(server.starts) + 1,
                starts=[s[:2] for s in server.starts], **result)
