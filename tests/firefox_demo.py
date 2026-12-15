"""Browser tests in disposable profiles. The test site stays on 127.0.0.1."""
import argparse
import binascii
from contextlib import contextmanager, nullcontext
import hashlib
import io
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import count
import json
import os
from pathlib import Path
import socket
import struct
import ssl
import subprocess
import tempfile
import threading
import time
import zlib

from elan_dl import firefox, profil_principal
from .debit import Pacer
from . import dispatch, document, navigation, rendu, traffic

ROOT = Path(__file__).resolve().parents[1]


def chunk(kind, raw):
    return (struct.pack(">I", len(raw)) + kind + raw +
            struct.pack(">I", binascii.crc32(kind + raw)))


def png(width=720, height=640):
    rows = bytearray()
    for y in range(height):
        rows.extend(b"\0" + bytes([y % 256, 80, 120]) * width)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(rows, 0)) + chunk(b"IEND", b""))


DATA = png()
LATE = ("cdn-late", "cdn-late-query", "cdn-control", "cdn-connect", "cdn-budget")
REVALIDATE = ("cdn-refresh", "cdn-unchanged")
PRIORITY = ("priority-html", "priority-script", "priority-view")
REPEAT = ("repeat", "cdn-shared", "gallery-tabs", *LATE, *REVALIDATE, *rendu.MODES)
PAGE = ("""<!DOCTYPE html><html lang="fr"><meta charset="utf-8"><title>Mesure Élan</title>"""
        + "".join(f'<link rel="stylesheet" href="/style{i}.css">' for i in range(12)) +
        """<body><h1>Mesure locale</h1><img src="/image.png" width="720" height="640">
<script>
onload=()=>setTimeout(async()=>{
 const image=document.images[0];
 const canvas=document.createElement('canvas');
 const ctx=canvas.getContext('2d');
 let valid=false;
 try {
   await image.decode();
   ctx.drawImage(image,0,image.naturalHeight-1,1,1,0,0,1,1);
   valid=String(ctx.getImageData(0,0,1,1).data)==="127,80,120,255";
 } catch {}
 const nav=performance.getEntriesByType('navigation')[0];
 const paint=performance.getEntriesByName('first-contentful-paint')[0];
 await fetch('/result',{method:'POST',body:JSON.stringify({
   load: Math.round(nav.loadEventEnd), paint: Math.round(paint?.startTime||0), valid,
   preloads:document.querySelectorAll("link[rel=preload]").length,
   resources:performance.getEntriesByType('resource').length
 })});
},300);
</script></body></html>""").encode()


def gallery_page(count, visible):
    """Place above-the-fold images after the other images in the markup."""
    html = """<!doctype html><meta charset="utf-8"><title>Galerie</title>
<script>
const loaded = {};
document.addEventListener('load', e => {
  if (e.target.tagName === 'IMG') loaded[e.target.id] = Math.round(performance.now());
}, true);
</script><body>"""
    for i in range(1, count + 1):
        top = 10 if i in visible else 2400 + 100 * i
        left = (i-1) % 4 * 110
        html += (f'<img id="{i}" src="/gallery-{i}.png" loading="eager" width="100" height="80" '
                 f'style="position:absolute;top:{top}px;left:{left}px">')
    return (html + """<script>
onload=()=>setTimeout(async()=>{
 const ctx=document.createElement("canvas").getContext("2d");
 const images=Array.from(document.images);
 const visible=images.filter(i=>i.getBoundingClientRect().top < innerHeight && i.getBoundingClientRect().left < innerWidth);
 let valid=false;
 try {
   await Promise.all(images.map(i=>i.decode()));
   valid=images.every(i=>{
     ctx.drawImage(i,0,i.naturalHeight-1,1,1,0,0,1,1);
     return String(ctx.getImageData(0,0,1,1).data)==="127,80,120,255";
   });
 } catch {}
 await fetch('/result',{method:'POST',body:JSON.stringify({
   load:Math.round(performance.getEntriesByType('navigation')[0].loadEventEnd),
   visible:visible.map(i=>+i.id), visible_ms:Math.max(...visible.map(i=>loaded[i.id])),
   valid, decoded:images.length
 })});
},300);
</script>""").encode()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def handle(self):
        try:
            if self.server.scenario in dispatch.H2_MODES:
                from . import http2_fixture
                return http2_fixture.handle(self.connection, self.server)
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        if self.server.scenario in dispatch.MODES:
            return dispatch.serve(self)
        if self.server.scenario in document.MODES:
            return document.serve(self)
        if self.server.scenario == "traffic":
            return traffic.serve(self)
        value = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/result":
            self.server.results.append(value)
        elif self.path == "/stats":
            self.server.stats.append(value)
        elif self.path == "/bilan":
            self.server.report = value
            self.server.reported.set()
        self.send_response(204)
        self.end_headers()
        mode = self.server.scenario
        expected = navigation.visits(mode) if mode in navigation.MODES else 2 if mode in REPEAT else 1
        if self.path == "/result" and len(self.server.results) == expected:
            self.server.done.set()

    def do_GET(self):
        scenario = self.server.scenario
        if scenario in dispatch.MODES:
            return dispatch.serve(self)
        if scenario in document.MODES:
            return document.serve(self)
        if scenario == "traffic":
            return traffic.serve(self)
        if scenario in navigation.MODES and self.path not in ("/warm", "/already-open"):
            return navigation.serve(self)
        if scenario in rendu.MODES and self.path not in ("/warm", "/already-open"):
            return rendu.serve(self)
        if self.path.startswith("/gallery-") and scenario.startswith("gallery"):
            index = int(self.path[9:-4])
            with self.server.tracking:
                item = [index, bool(self.headers.get("Range")), time.monotonic(), None]
                self.server.timeline.append(item)
            try:
                return self.respond(index)
            finally:
                item[3] = time.monotonic()
        return self.respond()

    def respond(self, index=None):
        scenario = self.server.scenario
        tag = self.server.image_tag
        caching = "public, max-age=60"
        content_range = None
        archive = scenario == "archive" and self.path == "/"
        is_image = index is not None or self.path.split("?")[0] in ("/image.png", "/second.png")
        if self.path == "/other" and scenario == "gallery-tabs":
            data = gallery_page(1, [1]).replace(b"/gallery-1.png", b"/gallery-2.png")
            mime, caching = "text/html", "no-store"
        elif self.path == "/already-open":
            data, mime, caching = b"<!doctype html><title>Avant le module</title>", "text/html", "no-store"
        elif scenario == "controls" and self.path == "/":
            data, mime, caching = self.server.fixture, "text/html", "no-store"
        elif self.path == "/warm":
            data = b'<!doctype html><title>Initialisation</title><script>setTimeout(()=>location.replace("/"),950)</script>'
            mime, caching = "text/html", "no-store"
        elif self.path == "/late.js":
            # The browser discovers the image only after the script runs.
            time.sleep(0.52)
            data = ("document.write(" + json.dumps(self.server.img_tag) + ");").encode()
            mime, caching = "text/javascript", "no-store"
        elif self.path == "/priority.js":
            data, mime, caching = b"document.body.dataset.ready = 'ok'", "text/javascript", "no-store"
        elif self.path == "/" and not archive:
            data, mime, caching = PAGE, "text/html", "no-store"
            if scenario in PRIORITY:
                data = PAGE[:PAGE.index(b"<link")] + PAGE[PAGE.index(b"<body>"):]
                if scenario == "priority-script":
                    data = data.replace(b"<body>", b'<body><script defer src="/priority.js"></script>')
                if scenario == "priority-view":
                    data = data.replace(b' src="/image.png"', b"").replace(b"const image=document.images[0];", b"""
 history.pushState(null, "", "/interne");
 const title = document.querySelector("h1");
 title.textContent = "En cours";
 fetch("/priority.js").then(r=>r.text()).then(()=>{title.textContent="Suite";});
 const image=document.images[0];
 image.src="/image.png";""")
                data += b" " * 4096
            if scenario.startswith("gallery"):
                data = gallery_page(self.server.count, self.server.visible)
            if scenario == "versioned":
                data = data.replace(b'/image.png"', b'/image.png?v=20261214"')
            if scenario == "responsive":
                data = data.replace(b'src="/image.png"', b'src="/unused.png" srcset="/image.png 1x"')
            if scenario == "cookies-signed":
                data = data.replace(b'/image.png"', b'/image.png?token=secret-test"')
            if scenario.startswith("cdn-"):
                suffix = {"cdn-signed": "?token=secret-test", "cdn-size": "?w=720&h=640",
                          "cdn-transform": "?w=720&fit=cover&auto=format,compress",
                          "cdn-unknown": "?w=720&customer=secret",
                          "cdn-late-query": "?fit=cover&v=20261214",
                          "cdn-implicit": "?fmt=png"}.get(scenario, "")
                file = "second.png" if scenario == "cdn-shared" and self.server.results else "image.png"
                src = self.server.cdn_url + file + suffix
                self.server.img_tag = f'<img crossorigin="anonymous" src="{src}" width="720" height="640">'
                if scenario in LATE:
                    data = data[:data.index(b"<link")] + b'<body><script src="/late.js"></script>' + data[data.index(b"<script>"):]
                else:
                    data = data.replace(b'<img src="/image.png" width="720" height="640">',
                                        self.server.img_tag.encode())
                if scenario in REPEAT and not self.server.results:
                    data = data.replace(b"},300);", b"location.reload();},300);")
            if scenario == "repeat":
                # The parser has already discovered the immediate links.
                # This stylesheet is normally requested later.
                i = data.index(b"<link")
                j = data.index(b"<body>")
                data = data[:i] + b"""<head><script>
setTimeout(() => { const l = document.createElement('link'); l.rel='stylesheet';
  l.href='/late.css'; document.head.appendChild(l); }, 220);
</script></head>""" + data[j:]
                if not self.server.results:
                    data = data.replace(b"},300);", b"location.reload();},300);")
        elif self.path.endswith(".css"):
            time.sleep(0.1)
            data, mime = b"body {color: #20292a}", "text/css"
        elif is_image or archive:
            self.server.requests += 1
            if scenario in PRIORITY:
                if self.headers.get("Range"):
                    self.server.early_range = not self.server.released.is_set()
                else:
                    self.server.image_started.set()
            data, mime = (self.server.archive, "application/zip") if archive else (self.server.image, "image/png")
            tag = self.server.archive_tag if archive else self.server.image_tag
            if scenario in ("private", "cdn-private"):
                caching = "private, no-store"
            if scenario in LATE:
                caching = "public, max-age=0"
            if scenario in REVALIDATE and not self.headers.get("Range"):
                caching = "public, max-age=0"
                if self.server.requests == 1:
                    data, tag = png(256, 384), '"original-test"'
                else:
                    self.server.revalidated = self.headers.get("If-None-Match") == '"original-test"'
                    if scenario == "cdn-unchanged":
                        self.send_response(304)
                        self.send_header("Cache-Control", caching)
                        self.send_header("ETag", '"original-test"')
                        self.send_header("Access-Control-Allow-Origin", "*")
                        self.end_headers()
                        return
            if scenario == "cdn-implicit":
                caching = "max-age=60"
            if not self.headers.get("Range"):
                self.server.original_accept = self.headers.get("Accept")
            if self.headers.get("Range"):
                if scenario == "cdn-vary":
                    assert self.headers["Accept"] == self.server.original_accept
                if scenario == "cdn-change-policy":
                    caching = "private, no-store"
                assert not any(self.headers.get(h) for h in ("Cookie", "Authorization", "Referer", "If-None-Match",
                                                             "If-Modified-Since"))
                self.server.ranges.append(self.headers["Range"])
                start, end = map(int, self.headers["Range"][6:].split("-"))
                if scenario != "ignore":
                    content_range = f"bytes {start}-{end}/{len(data)}"
                    data = data[start:end+1]
                    if scenario == "changed":
                        tag = '"version2"'
                        data = b"X" * len(data)
                    if scenario == "wrong":
                        content_range = f"bytes 0-{len(data)-1}/{len(DATA)}"
        else:
            self.send_error(404)
            return
        self.send_response(206 if content_range else 200)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", caching)
        self.send_header("Content-Length", str(len(data)))
        if self.path == "/" and scenario in ("cookies", "cookies-signed"):
            self.send_header("Set-Cookie", "test=present; Path=/; SameSite=Lax")
        if archive:
            self.send_header("Content-Disposition", 'attachment; filename="elan-test.zip"')
        if is_image or archive:
            if scenario.startswith("cdn-"):
                limited = scenario in ("cdn-connect", "cdn-denied", "cdn-multiple") or (scenario == "cdn-veto" and content_range)
                self.send_header("Access-Control-Allow-Origin", self.server.site if limited else "*")
            if scenario == "cdn-vary":
                self.send_header("Vary", "Accept, Accept-Encoding")
            if scenario == "cdn-multiple":
                self.send_header("ETag", "W/" + tag)
            else:
                self.send_header("ETag", tag)
                self.send_header("Accept-Ranges", "bytes")
        if content_range:
            self.send_header("Content-Range", content_range)
        self.end_headers()
        if (scenario, self.path) in (("priority-html", "/"), ("priority-script", "/priority.js"),
                                     ("priority-view", "/priority.js")):
            # The image must progress while the document or script is in flight.
            if scenario == "priority-html":
                self.wfile.write(data[:-1])
                data = data[-1:]
            assert self.server.image_started.wait(4)
            time.sleep(.32)
            self.server.released.set()
        if not is_image and not archive:
            self.wfile.write(data)
            return
        for offset in range(0, len(data), 16 * 1024):
            block = data[offset:offset+16 * 1024]
            if scenario == "gallery-queue":
                time.sleep(len(block) / ((900 if index < 3 else 224) * 1024))
            elif scenario.startswith("gallery") or scenario in ("shared", "shared-control", "cdn-shared", *LATE):
                # The image and all ranges share the same 4 Mbit/s budget.
                self.server.shaper.wait(len(block))
            elif scenario in PRIORITY:
                time.sleep(len(block) / 500000)
            elif scenario == "medium":
                time.sleep(len(block) / (256 * 1024))
            elif scenario not in ("direct-fast", "fast"):
                time.sleep(len(block) / ((2048 if archive or scenario == "large" else 768) * 1024))
            self.wfile.write(block)
            self.server.sent += len(block)


@contextmanager
def server_for(scenario):
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.scenario = scenario
        server.done = threading.Event()
        server.reported = threading.Event()
        server.results, server.ranges, server.stats = [], [], []
        if scenario in PRIORITY:
            server.image_started = threading.Event()
            server.released = threading.Event()
            server.early_range = False
        server.sent = server.requests = 0
        server.shaper = Pacer(rate=500000)
        server.image = png(1920, 1152) if scenario == "large" else DATA
        if scenario.startswith("gallery"):
            server.count, server.visible = (4, [1, 2, 3, 4]) if scenario == "gallery-queue" else (20, [5, 6])
            if scenario == "gallery-tabs":
                server.count, server.visible = 1, [1]
            server.tracking, server.timeline = threading.Lock(), []
            if scenario == "gallery-small":
                server.image = png(256, 128)
        if scenario in ("medium", "medium-fast"):
            server.image = png(400, 640)
        if scenario in (*LATE, "cdn-multiple"):
            server.image = png(256, 640 if scenario == "cdn-budget" else 384)
        server.image_tag = '"' + hashlib.sha256(server.image).hexdigest() + '"'
        if scenario == "archive":
            raw = io.BytesIO()
            with zipfile.ZipFile(raw, "w") as f:
                f.writestr("example.png", DATA)
                f.writestr("filler.bin", bytes(range(256)) * 20480)
            server.archive = raw.getvalue()
            server.archive_tag = '"' + hashlib.sha256(server.archive).hexdigest() + '"'
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def tls(server, d, profile):
    # Keep test material in a disposable directory outside the system store.
    cert, key = d / "localhost.pem", d / "localhost.key"
    ca, ca_key, csr, config = [d / name for name in ("ca.pem", "ca.key", "tls.csr", "tls.cnf")]
    def openssl(*args):
        subprocess.run(["openssl", *args], check=True, stderr=subprocess.DEVNULL)
    openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-keyout", ca_key, "-out", ca, "-subj", "/CN=Elan Temporary Test CA",
            "-addext", "basicConstraints=critical,CA:TRUE")
    openssl("req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", key,
            "-out", csr, "-subj", "/CN=127.0.0.1")
    config.write_text("basicConstraints=CA:FALSE\nsubjectAltName=IP:127.0.0.1,DNS:dispatch.test\n"
                      "extendedKeyUsage=serverAuth\n")
    openssl("x509", "-req", "-in", csr, "-CA", ca, "-CAkey", ca_key, "-CAcreateserial",
            "-out", cert, "-days", "1", "-extfile", config)
    db = "sql:" + str(profile)
    subprocess.run(["certutil", "-N", "-d", db, "--empty-password"], check=True)
    subprocess.run(["certutil", "-A", "-d", db, "-n", "Test local", "-t", "C,,", "-i", ca], check=True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    if server.scenario in dispatch.H2_MODES:
        import h2  # Optional benchmark dependency. Fail before launching Firefox.
        context.set_alpn_protocols(["h2"])
    context.load_cert_chain(cert, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)


def launch_zip(d, extension, env, options, output, initial_url="about:blank", *, install=True, on_ready=None):
    """Load the ZIP via Marionette in the disposable profile without launcher settings."""
    if d != Path(env["HOME"]) or d == Path.home() or extension != d / ".local/share" / firefox.APP_ID / "firefox":
        raise RuntimeError("Le test du ZIP exige un environnement jetable.")
    archive = d / "Elan-Firefox.zip"
    archive.write_bytes(profil_principal.extension_zip(extension))
    profile = d / "test"
    options = {**options, "marionette.port": 0}
    (profile / "user.js").write_text("".join(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n"
                                            for k, v in options.items()))
    proc = subprocess.Popen(["firefox", "--new-instance", "--headless", "--profile", str(profile),
                             "--marionette", initial_url], env=env, stdout=output, stderr=output)
    try:
        port = profile / "MarionetteActivePort"
        for _ in range(150):
            if port.is_file() and port.stat().st_size:
                break
            time.sleep(0.08)
        with socket.create_connection(("127.0.0.1", int(port.read_text())), timeout=25) as sock, \
                sock.makefile("rb") as stream:
            hello = firefox._read_packet(stream)
            assert hello["applicationType"] == "gecko"
            serial = count()

            def command(op, **args):
                i = next(serial)
                packet = json.dumps([0, i, op, args]).encode()
                sock.sendall(str(len(packet)).encode() + b":" + packet)
                reply = firefox._read_packet(stream)
                assert reply[:3] == [1, i, None], reply
                return reply[3]

            command("WebDriver:NewSession")
            if install:
                addon = command("Addon:Install", path=str(archive), temporary=True)
                assert addon["value"] == firefox.ADDON_ID, addon
            if on_ready is not None:
                # Keep the same connection. A second session can race the
                # first session's shutdown immediately after installation.
                on_ready(lambda method, **args: command("WebDriver:" + method, **args))
        return proc
    except BaseException:
        proc.terminate()
        proc.wait(timeout=10)
        raise


def sample(mode, debug=False, secure=False, test_zip=False, *, benchmark=False):
    other = server_for(mode) if mode.startswith("cdn-") else nullcontext()
    with tempfile.TemporaryDirectory() as tmp, server_for(mode) as server, other as cdn:
        d = Path(tmp)
        scheme = "https" if secure else "http"
        url = f"{scheme}://127.0.0.1:{server.server_port}/"
        env = {**os.environ, "HOME": tmp, "XDG_CONFIG_HOME": str(d/".config"),
               "XDG_CACHE_HOME": str(d/".cache"), "XDG_DATA_HOME": str(d/".local/share"),
               "XDG_STATE_HOME": str(d/".local/state")}
        journal = Path(env["XDG_STATE_HOME"]) / firefox.APP_ID / "navigation.jsonl"
        profile = d / "test"
        profile.mkdir()
        if secure:
            tls(server, d, profile)
        source = cdn or server
        if cdn:
            assert secure, "Les essais CDN nécessitent --https"
            cdn.socket = server.socket.context.wrap_socket(cdn.socket, server_side=True)
            cdn.site = url.rstrip("/")
            server.cdn_url = f"https://127.0.0.1:{cdn.server_port}/"
            server.ranges = cdn.ranges
            if mode in navigation.MODES:
                navigation.setup(server, cdn)
            if mode in rendu.MODES:
                cdn.font = rendu.font_data()
                cdn.app = server.app = rendu.app_data(mode)
                cdn.route_requests = server.route_requests = []
                cdn.assets = [[], []]
                cdn.visits = server.results
                cdn.shaper = server.shaper
        output = None if debug else subprocess.DEVNULL
        options = {"browser.shell.checkDefaultBrowser": False, "browser.startup.page": 0,
                   "browser.startup.homepage_override.mstone": "ignore", "browser.aboutwelcome.enabled": False,
                   "network.dns.disablePrefetch": True, "devtools.console.stdout.content": True,
                   "network.trr.mode": 5, "network.proxy.type": 1, "network.proxy.http": "127.0.0.1",
                   "network.proxy.http_port": 9, "network.proxy.ssl": "127.0.0.1",
                   "network.proxy.ssl_port": 9, "network.proxy.no_proxies_on": "127.0.0.1"}
        if mode == "html-disabled":
            options["network.prefetch-next"] = False
        if mode == "archive":
            (d / "Downloads").mkdir()
            options.update({"browser.download.useDownloadDir": True, "browser.download.folderList": 2,
                            "browser.download.dir": str(d / "Downloads"),
                            "browser.helperApps.neverAsk.saveToDisk": "application/zip"})
        if mode == "controls":
            from .controles import page
            server.fixture = page(ROOT)
        if mode in ("direct", "direct-fast", "controls"):
            (profile / "user.js").write_text("".join(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n"
                                                    for k, v in options.items()))
            p = subprocess.Popen(["firefox", "--new-instance", "--headless", "--profile", str(profile), url+"warm"],
                                 env=env, stdout=output, stderr=output)
        else:
            subprocess.run([ROOT / "installer.py"], env=env, stdout=subprocess.DEVNULL, check=True)
            if mode == "no-host":
                (d / ".mozilla/native-messaging-hosts" / (firefox.HOST_ID + ".json")).unlink()
            if mode == "blocked":
                journal.parent.parent.mkdir(parents=True, exist_ok=True)
                journal.parent.touch()
            extension = Path(env["XDG_DATA_HOME"]) / firefox.APP_ID / "firefox"
            if mode == "traffic" or mode in document.MODES or mode in dispatch.MODES:
                if not secure or not test_zip:
                    raise ValueError("Le test du trafic nécessite --https --zip.")
                if mode in dispatch.MODES:
                    fixture = dispatch
                    dispatch.configure(server, extension, png, options)
                else:
                    server.image = png(3, 3)
                    fixture = traffic if mode == "traffic" else document
                routed = mode.startswith("dispatch-route-")
                with dispatch.route(server, options) if routed else nullcontext(url) as address:
                    p = launch_zip(d, extension, env, options, output, address + "warm",
                                   install=not mode.endswith("-plain"))
                    try:
                        return fixture.verify(server, journal)
                    finally:
                        server.reported.set()
                        p.terminate()
                        p.wait(timeout=10)
            if mode in ("cdn-pages-delayed", "cdn-pages-unknown", "cdn-pages-fast"):
                # Deliver only the document's policy after the completion
                # event, or withhold it entirely on the third document.
                background = extension / "background.js"
                source_text = background.read_text()
                hook = "onHeadersReceived.addListener(documentPolicy,"
                assert source_text.count(hook) == 1
                override = ("onHeadersReceived.addListener(d => d.url.includes('/section-') ? "
                            "setTimeout(() => documentPolicy(d), 250) : documentPolicy(d),")
                if mode == "cdn-pages-unknown":
                    override = "onHeadersReceived.addListener(d => !d.url.endsWith('/section-3') && documentPolicy(d),"
                background.write_text(source_text.replace(hook, override))
            if mode in ("cdn-pages-settle", "cdn-pages-timeout"):
                # Hold completion events until after the page's own report
                # without delaying the actual network or altering its data.
                background = extension / "background.js"
                src = background.read_text()
                hook = "browser.webRequest.onCompleted.addListener(finishCritical, renderScope);"
                report = "ElanChoices.settle(tab, critical.values(), canLearn ? msg.visible : [], finishReport);"
                assert src.count(hook) == src.count(report) == 1
                src = src.replace(hook, """
const held = [];
browser.webRequest.onCompleted.addListener(d => {
  if (d.url.endsWith("/app.abc01234.js") || d.url.endsWith("/theme.css")) held.push(d);
  else finishCritical(d);
}, renderScope);
""")
                delay = 60 if mode == "cdn-pages-settle" else 270
                background.write_text(src.replace(report, "{ " + report +
                    f" for (const d of held.splice(0)) setTimeout(() => finishCritical(d), {delay}); }}"))
            if mode == "cdn-render-blind":
                # Simulate a hidden size in this profile's test copy.
                script = extension / "page.js"
                original = script.read_text()
                assert original.count("timing.encodedBodySize") == 1
                script.write_text(original.replace("timing.encodedBodySize", "0"))
            if mode == "startup":
                # The first page finishes loading before the native response arrives.
                manifest = d / ".mozilla/native-messaging-hosts" / (firefox.HOST_ID + ".json")
                helper = Path(json.loads(manifest.read_text())["path"])
                assert helper.is_relative_to(d)
                helper.write_text(helper.read_text().replace("exec /usr/bin/", "sleep 1.8\nexec /usr/bin/"))
                # Force late delivery of the network event in this copy.
                background = extension / "background.js"
                script = background.read_text().replace(
                    "onBeforeRequest.addListener(d => {", "onBeforeRequest.addListener(d => setTimeout(() => {", 1
                ).replace('}, {urls: http, types: ["main_frame"]});', '}, 180), {urls: http, types: ["main_frame"]});', 1)
                assert script.count('}, 180), {urls: http, types: ["main_frame"]});') == 1
                background.write_text(script)
            if mode == "cdn-render-app":
                with (extension / "popup.js").open("a") as instrument:
                    instrument.write("""
const waitView = setInterval(async () => {
  if (!snapshot?.lastView) return;
  clearInterval(waitView);
  await showTab("routes");
  let height = document.body.getBoundingClientRect().height;
  const fields = ["route-state","route-js","route-fetch","start-modules","route-stable"].map(id => el(id).textContent);
  const pageOK = !el("route-results").hidden && !el("start-results").hidden &&
    el("route-js").textContent === "1 · 1" && el("route-fetch").textContent === "0 · 1" &&
    el("start-modules").textContent === "1 · 1" && el("route-stable").textContent !== "—" &&
    el("route-before").textContent !== "—";
  el("route-scope").value = "actif";
  el("route-scope").dispatchEvent(new Event("change"));
  height = Math.max(height, document.body.getBoundingClientRect().height);
  const activeOK = !el("route-results").hidden && el("route-js").textContent === "2 · 2" &&
    el("route-state").textContent.includes("2 vues stables sur 2");
  el("route-scope").value = "temoin";
  el("route-scope").dispatchEvent(new Event("change"));
  const controlOK = el("route-results").hidden && el("start-results").hidden;
  fetch(""" + json.dumps(url + "bilan") + """, {method:"POST",body:JSON.stringify({height,fields,pageOK,activeOK,controlOK})});
}, 35);
""")
            if mode == "report":
                with (extension / "popup.js").open("a") as instrument:
                    instrument.write("""
el("report").click();
const waitReport = setInterval(async () => {
  if (el("results").hidden || el("render-results").hidden) return;
  clearInterval(waitReport);
  const pick = el("history-strategy");
  function historyMode(value) {
    pick.value = value;
    pick.dispatchEvent(new Event("change"));
    return document.body.getBoundingClientRect().height;
  }
  let height = historyMode("anticipation");
  const rows = el("foreground-rows");
  const comparison = !el("foreground").hidden && el("all-transfers").hidden &&
    rows.rows.length === 5 && rows.rows[4].cells[1].textContent.includes("(") &&
    rows.rows[4].cells[2].textContent === "—";
  height = Math.max(height, historyMode("priorite"));
  const empty = rows.rows[4].cells[1].textContent === "—" && el("order-pages").textContent.startsWith("Aucune");
  height = Math.max(height, historyMode("all"));
  const historyOK = comparison && empty && el("foreground").hidden && !el("all-transfers").hidden;
  el("render").click();
  const renderHeight = document.body.getBoundingClientRect().height;
  const table = el("families");
  const renderOK = !el("render-view").hidden && el("history").hidden && el("current").hidden &&
    table.rows.length === 6 && table.rows[0].cells[1].textContent === "12" &&
    table.rows[3].cells[1].textContent !== "0" && el("dom-time").textContent !== "— / —" &&
    table.getBoundingClientRect().width <= document.querySelector("main").clientWidth;
  await showTab("network");
  const networkHeight = document.body.getBoundingClientRect().height;
  const currentNetwork = !el("network-results").hidden && el("network-rows").rows.length === 8 &&
    el("network-rows").rows[1].cells[1].textContent === "12" && el("before-request").textContent !== "—" &&
    el("response-wait").textContent !== "—" && el("network-misses").textContent === "0 o";
  el("network-scope").value = "actif";
  el("network-scope").dispatchEvent(new Event("change"));
  const activeNetwork = el("network-rows").rows[1].cells[3].textContent === "12" &&
    el("network-common").textContent === "0 / 0" && el("response-wait").textContent !== "—";
  el("network-scope").value = "temoin";
  el("network-scope").dispatchEvent(new Event("change"));
  const networkOK = currentNetwork && activeNetwork && el("network-results").hidden;
  el("choice-family").value = "css";
  await showTab("choices");
  const choiceHeight = document.body.getBoundingClientRect().height;
  // Discovery time for the twelve stylesheets depends on browser load.
  function decisionsVisible() {
    const rejected = [...el("excluded").querySelectorAll("dd")].reduce((total, e) => total + Number(e.textContent), 0);
    return !el("choice-results").hidden && el("examined").textContent === "12" &&
      rejected >= 9 && rejected + Number(el("selected").textContent) === 12 &&
      [...el("excluded").querySelectorAll("dt")].every(e => ["déjà découverte tôt", "trois fichiers déjà retenus"].includes(e.textContent));
  }
  const currentOK = !el("choice-view").hidden && el("render-view").hidden && decisionsVisible();
  el("choice-scope").value = "all";
  el("choice-scope").dispatchEvent(new Event("change"));
  const journalOK = decisionsVisible() && el("choice-state").textContent.includes("pages en mode actif");
  el("choice-family").value = "polices";
  el("choice-family").dispatchEvent(new Event("change"));
  const choicesOK = currentOK && journalOK && el("examined").textContent === "0" &&
    el("excluded").children.length === 0 && document.querySelector("nav").scrollWidth <= document.querySelector("nav").clientWidth;
  el("page").click();
  fetch(""" + json.dumps(url + "bilan") + """, {method: "POST", body: JSON.stringify({
    active: el("active-time").textContent, control: el("control-time").textContent,
    attempts: el("attempts").textContent, unused: el("unused").textContent,
    coverage: el("coverage").textContent, budget: el("budget").textContent, height, renderHeight,
    historyOK, renderOK, choicesOK, choiceHeight, networkOK, networkHeight, back: !el("current").hidden && el("render-view").hidden &&
      el("history").hidden && el("choice-view").hidden
  })});
}, 50);
""")
            button = {"paused": "toggle", "control": "control", "shared-control": "control", "cdn-control": "control",
                      "gallery-control": "control", "cdn-render-control": "control",
                      "cdn-render-build-control": "control", "nolog": "logging"}.get(mode)
            if mode in (*rendu.APPS, *navigation.MODES) and mode.endswith("-control"):
                button = "control"
            if button:
                # Use the extension's own panel and button. The click stays in the
                # disposable profile and opens only the test site.
                with (extension / "popup.js").open("a") as instrument:
                    instrument.write("""
const action = """ + json.dumps(button) + """;
const probe = setInterval(() => {
 if (el(action).disabled) return;
 clearInterval(probe);
 el(action).click();
 const changed = setInterval(() => {
    if (action === "toggle" && el(action).textContent !== "Réactiver") return;
    if (action === "control" && !el(action).checked) return;
    if (action === "logging" && el(action).checked) return;
    clearInterval(changed);
    browser.tabs.create({url:""" + json.dumps(url+"warm") + """});
 },50);
},50);
""")
            with (extension / "background.js").open("a") as f:
                # Only experiments explicitly exercising the old hint policy
                # opt into learning in their disposable copy.
                if mode in ("report", *REPEAT, *navigation.MODES) and mode not in navigation.ON_DEMAND:
                    f.write('\nchangeMode("hints", []);\n')
                f.write("""
const target = """ + json.dumps(url) + """;
// Some Firefox versions add the cache condition after this event.
// In that case the previous version could not exclude the image on this basis.
let conditionVisible = false;
if (""" + json.dumps(mode) + """ === "cdn-refresh") {
  browser.webRequest.onBeforeSendHeaders.addListener(d => {
    if (d.url.endsWith("/image.png")) {
      conditionVisible = d.requestHeaders.some(h => /^(if-none-match|if-modified-since)$/i.test(h.name));
    }
  }, {urls:["https://127.0.0.1/*"],types:["image"]}, ["requestHeaders"]);
}
if (""" + json.dumps(mode) + """ === "early-pause") {
  const add = scheduler.add.bind(scheduler);
  scheduler.add = job => {
    add(job);
    queueMicrotask(() => changeMode("toggle", [job.tabId]));
  };
}
if (""" + json.dumps(mode) + """ === "mid-pause") {
  const add = scheduler.add.bind(scheduler);
  scheduler.add = job => {
    add(job);
    const start = job.start;
    job.start = () => { start(); setTimeout(() => changeMode("toggle", [job.tabId]), 220); };
  };
}
""" + ("Promise.resolve()" if mode == "startup" else "ready") + """.then(() => {
  if (""" + json.dumps(button) + """) {
    browser.tabs.create({url:browser.runtime.getURL("popup.html")});
  } else {
    browser.tabs.create({url:target+"warm"});
  }
});
let viewsSeen = 0;
browser.runtime.onMessage.addListener((msg, sender) => {
  if (""" + json.dumps(mode) + """ === "cdn-render-app" && msg.op === "view-end" &&
      msg.measurement?.issue === "stable" && ++viewsSeen === 2) {
    browser.tabs.create({url:browser.runtime.getURL("popup.html"), active:false});
  }
  if (msg.op === "start" && sender.url === target && """ + json.dumps(mode) + """ === "gallery-tabs") {
    browser.tabs.create({url:target+"other",active:false});
  }
  if (msg.op === 'loaded' && (sender.url.split('?')[0] === target || sender.url.startsWith(target+'section-'))) {
    fetch(target+'stats', {method:'POST', body:JSON.stringify({...snapshot(sender.tab.id),conditionVisible})});
    if (""" + json.dumps(mode) + """ === "report") {
      browser.tabs.create({url:browser.runtime.getURL("popup.html"), active:false});
    }
  }
});
""")
            if test_zip:
                initial = url + "already-open" if mode == "startup" else "about:blank"
                p = launch_zip(d, extension, env, options, output, initial)
            else:
                p = firefox.launch(profile, extension, headless=True, env=env, extra_prefs=options, output=output)
        try:
            if mode == "archive":
                file = d / "Downloads/elan-test.zip"
                for _ in range(150):
                    if file.is_file() and file.stat().st_size == len(server.archive):
                        break
                    time.sleep(0.1)
                return {"mode": mode, "valid": file.is_file() and file.read_bytes() == server.archive,
                        "ranges": sorted(server.ranges), "sent": server.sent, "size": len(server.archive)}
            if not server.done.wait(100 if mode == "controls" or mode.startswith("gallery") else 22):
                raise RuntimeError(f"Pas de mesure pour {mode} — {server.ranges} {server.stats}")
            if mode == "controls":
                return {"mode": mode, **server.results[0]}
            if mode == "cdn-render-app":
                assert server.reported.wait(6), "Panneau Vues indisponible"
                summary = server.report
                assert summary["height"] <= 600 and summary["pageOK"] and summary["activeOK"] and summary["controlOK"], summary
            if mode == "report":
                assert server.reported.wait(6), "Bilan local indisponible"
                summary = server.report
                assert summary["active"] != "—" and summary["control"] == "—", summary
                assert summary["attempts"] == "1 / 1" and summary["unused"] != "—", summary
                assert "768 Kio" in summary["budget"], summary
                assert summary["coverage"] == "1 / 1", summary
                assert summary["historyOK"], summary
                assert summary["renderOK"] and summary["choicesOK"] and summary["networkOK"] and summary["back"], summary
                assert max(summary[k] for k in ("height", "renderHeight", "choiceHeight", "networkHeight")) <= 600, summary
            # Native writes are asynchronous and independent of the page probe.
            if mode not in ("direct", "direct-fast", "no-host", "blocked", "paused", "nolog", "early-pause", "mid-pause"):
                for _ in range(80):
                    if (len(server.stats) >= len(server.results) and journal.exists()
                            and f'"page":"{server.stats[-1]["page"]}","mode"' in journal.read_text()):
                        break
                    time.sleep(0.05)
            raw = journal.read_text() if journal.exists() else ""
            assert all(marker not in raw for marker in ("127.0.0.1", "image.png", "test=present", "secret-test", "original-test",
                                                        server.image_tag.strip('"'), "theme.css", "probe.ttf", "app.js", "0a4c17bf",
                                                        "customer", "fit=cover", "v=20261214", "http://", "https://",
                                                        "/interne", "details.mjs", "/suite", "abc01234",
                                                        "/section-", "discover.js", "/inflight", "/prepared"))
            events = [json.loads(line) for line in raw.splitlines()]
            if mode in ("direct", "direct-fast", "no-host", "blocked"):
                assert not events, events
            elif mode in ("paused", "nolog"):
                assert [e["type"] for e in events] == ["demarrage"], events
            elif mode in ("early-pause", "mid-pause"):
                assert not server.stats[-1]["enabled"] and server.results[-1]["valid"], server.stats
                assert len(server.ranges) == int(mode == "mid-pause"), server.ranges
                assert not any(e["type"] == "image" for e in events), events
            else:
                pages = [e for e in events if e["type"] == "page"]
                if mode == "gallery-tabs":
                    focus, other = sorted(pages[-2:], key=lambda e: e["onglet_masque"])
                    assert not focus["onglet_masque"] and other["onglet_masque"], events
                    assert focus["prioritaires"] == 1 and not other["prioritaires"], events
                    assert other["mises_en_file"] == 1 and other["images_visibles_ms"] == 0, events
                    assert [i for i, part, *_ in server.timeline if part] == [1], server.timeline
                    assert len(server.results) == 2 and all(r["valid"] for r in server.results)
                    return {"mode": mode, "valid": True, "journal": events}
                assert pages and pages[-1]["charge_ms"] == server.results[-1]["load"], (server.stats, server.results, events)
                page = pages[-1]
                assert page["mode"] == ("temoin" if button == "control" else "actif"), page
                assert page["schema"] == 9, page
                for key, counts in page["decisions"].items():
                    assert counts["examinees"] == counts["retenues"] + sum(counts["exclusions"].values()), counts
                    sent = page["rendu"]["familles"][key]["anticipes"]
                    assert counts["proposees"] == sent + sum(counts["non_lancees"].values()), counts
                assert sum(g["nombre"] for g in page["rendu"]["familles"].values()) == page["ressources"], page
                if mode in navigation.MODES:
                    check = navigation.verify(mode, server.results, pages, cdn, benchmark=benchmark)
                    return {"mode": mode, **server.results[-1], "visits": server.results,
                            "journal": events, "network_test": check}
                if mode in rendu.MODES:
                    check = rendu.verify(mode, server.results, pages, cdn, [e for e in events if e["type"] == "vue"])
                    return {"mode": mode, **server.results[-1], "visits": server.results,
                            "journal": events, "render_test": check}
                if mode == "priority-view":
                    views = [e for e in events if e["type"] == "vue"]
                    images = [e for e in events if e["type"] == "image"]
                    assert server.released.is_set() and not server.early_range
                    assert len(images) == 1 and images[0]["attente_vue"] == 1 and images[0]["issue"] == "assemble", images
                    assert len(views) == 1 and views[0]["donnees"] == views[0]["attentes_images"] == 1, views
                    assert views[0]["issue"] == "stable" and views[0]["stable_ms"] >= 300, views
                    assert not page["images_examinees"] and not page["rendu"]["familles"]["donnees"]["nombre"]
                    assert len(server.ranges) == 1
                    return {"mode": mode, **server.results[-1], "journal": events, "ranges": server.ranges}
                if mode in PRIORITY:
                    assert page["attentes_rendu"] == page["reprises"] == 1, page
                    assert server.released.is_set() and not server.early_range
                    if mode == "priority-html":
                        assert page["rendu"]["html_ms"] >= 300, page["rendu"]
                    else:
                        assert page["rendu"]["familles"]["js"]["nombre"] == 1, page
                if mode == "startup":
                    assert len(pages) == 2 and pages[0]["page"] != page["page"], events
                    assert events[0]["type"] == "demarrage" and events[1] == pages[0], events
                assert page["page"] == server.stats[-1]["page"] and page["ttfb_ms"] > 0, page
                images = [e for e in events if e["type"] == "image" and e["page"] == page["page"]]
                expected = {**dict.fromkeys(PRIORITY, "assemble"), "parallel": "assemble", "report": "assemble", "large": "assemble",
                            "cdn-parallel": "assemble", "cdn-size": "assemble", "cdn-veto": "partage",
                            "cdn-transform": "assemble", "cdn-vary": "assemble", "versioned": "assemble", "cdn-refresh": "assemble",
                            "medium": "assemble", "medium-fast": "rapide", "cdn-change-policy": "representation",
                            "wrong": "plage", "ignore": "statut", "changed": "version", "responsive": "assemble"}
                if mode in expected:
                    assert len(images) == 1 and images[0]["issue"] == expected[mode], events
                    image = images[0]
                    if mode in PRIORITY:
                        assert image["attente_rendu"] == 1 and image["file_ms"] > 0, image
                    added = int(mode in ("cdn-transform", "cdn-vary", "versioned", "medium", "medium-fast")
                                or (mode == "cdn-refresh" and server.stats[-1]["conditionVisible"]))
                    assert page["admissibles"] == page["images_examinees"] == 1, page
                    assert image["nouvelle_admission"] == page["nouvelles_admissions"] == added, events
                    if image["issue"] == "assemble":
                        assert image["octets_lus"] >= image["octets_inseres"] > 0, image
                        assert image["octets_initiaux"] + image["octets_inseres"] == len(server.image), image
                if mode in ("private", "cookies", "control", "shared-control"):
                    assert not images, images
                if mode == "shared":
                    assert len(images) == 1 and images[0]["requetes"] == 1, events
                if mode in ("private", "cookies", "cookies-signed"):
                    assert page["exclusions"] == {"prive" if mode == "private" else "cookie": 1}, page
                    assert page["motifs_secondaires"] == ({"url_sensible": 1} if mode == "cookies-signed" else {}), page
                if mode == "medium-fast":
                    assert not server.ranges and not images[0]["requetes"], events
                if mode == "repeat":
                    assert page["prechargements"] > 0 and pages[-2]["page"] != page["page"], pages
                if mode.startswith("gallery"):
                    visit = server.results[-1]
                    assert visit["valid"] and visit["decoded"] == server.count, visit
                    assert visit["visible"] == server.visible and visit["visible_ms"] > 0, visit
                    assert abs(page["images_visibles_ms"] - visit["visible_ms"]) < 100, (page, visit)
                    original = sorted(i for i, partial, *_ in server.timeline if not partial)
                    assert original == list(range(1, server.count + 1)), original
                    selected = [i for i, partial, *_ in server.timeline if partial]
                    if mode == "gallery-small":
                        assert page["images_examinees"] == server.count and page["admissibles"] == 0, events
                        assert page["exclusions"] == {"trop_petite": server.count}, events
                    if mode in ("gallery-control", "gallery-small"):
                        assert not selected and not images, events
                    elif mode == "gallery-queue":
                        assert page["reprises"] >= 1 and len(selected) > 2, (selected, events)
                    else:
                        assert selected and set(selected) <= set(server.visible), (selected, events)
                        assert page["prioritaires"] and page["mises_en_file"], page
                    peak = max(sum(a <= t and (b is None or b > t) for _, _, a, b in server.timeline)
                               for _, _, t, _ in server.timeline)
                    return {"mode": mode, **visit, "peak": peak, "selected": selected,
                            "image_bytes": server.sent, "expected": server.count * len(server.image),
                            "journal": events, "ranges": server.ranges}
                if cdn:
                    assert all(r["valid"] for r in server.results)
                    if mode in REVALIDATE:
                        assert cdn.revalidated and pages[-2]["exclusions"] == {"trop_petite": 1}, events
                        if mode == "cdn-unchanged":
                            assert page["exclusions"] in ({"cache": 1}, {"cache_valide": 1}), page
                    if mode in expected:
                        assert images[0]["externe"] == 1 and len(cdn.ranges) == 1, events
                    elif mode == "cdn-shared":
                        assert len(cdn.ranges) == 1 and page["exclusions"].get("attente"), events
                    else:
                        assert not cdn.ranges and not images, events
                    if mode in LATE:
                        assert cdn.requests == 2, (cdn.requests, events)
                        assert page["preconnexions"] == int(mode in ("cdn-connect", "cdn-budget")), events
                        assert page["retrouves"] == page["prechargements"] == int(mode in ("cdn-late", "cdn-late-query")), events
                        first = pages[-2]
                        assert first["octets_retenus"] == (len(cdn.image) if mode in ("cdn-late", "cdn-late-query") else 0), first
                        assert first["hors_budget"] == first["supplement_768"] == int(mode == "cdn-budget"), first
                        assert first["octets_hors_budget"] == (len(cdn.image) if mode == "cdn-budget" else 0), first
                    if mode == "cdn-multiple":
                        assert page["images_examinees"] == 1 and page["admissibles"] == 0, page
                        assert page["exclusions"] == {"partage_limite": 1}, page
                        assert page["motifs_secondaires"] == {"trop_petite": 1, "plages_absentes": 1, "etag_faible": 1}, page
                    reason = {"cdn-private": "prive", "cdn-denied": "partage_limite", "cdn-signed": "url_sensible",
                              "cdn-unknown": "parametre_inconnu", "cdn-implicit": "public_absent"}.get(mode)
                    if reason:
                        assert page["exclusions"].get(reason), events
            return {"mode": mode, **server.results[-1], "visits": server.results,
                    "ranges": server.ranges, "journal": events,
                    "stats": server.stats, "image_bytes": source.sent, "image_requests": source.requests}
        finally:
            p.terminate()
            p.wait(timeout=10)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--https", action="store_true")
    parser.add_argument("--zip", action="store_true", help="tester le ZIP sans le lanceur du profil dédié")
    parser.add_argument("modes", nargs="*", default=[
        "direct", "parallel", "changed", "wrong", "cookies", "private", "ignore",
        "no-host", "repeat", "paused", "direct-fast", "fast", "archive", "large",
        "control", "nolog", "blocked", "report"])
    args = parser.parse_args()
    for mode in args.modes:
        result = sample(mode, args.debug, args.https, args.zip)
        print(json.dumps(result), flush=True)
        assert result["valid"], result
        if mode in ("traffic", "controls", *document.MODES, *dispatch.MODES) or mode.startswith(("cdn-", "gallery")):
            continue
        if mode == "archive":
            assert not result["ranges"], result
        elif mode == "large":
            assert len(result["ranges"]) == 2 and result["stats"][0]["split"] == 1, result
        elif mode == "repeat":
            assert result["preloads"] > 0, result
        elif mode in ("fast", "shared", "startup", "early-pause", "mid-pause", "priority-view"):
            continue
        elif mode in ("direct", "direct-fast", "private", "cookies", "cookies-signed", "medium-fast", "no-host", "paused", "control", "shared-control"):
            assert not result["ranges"], result
        else:
            assert len(result["ranges"]) == 1, result
            assert result["stats"][0]["split"] == int(mode in (
                *PRIORITY, "parallel", "nolog", "blocked", "report", "medium", "versioned", "responsive")), result
            if mode == "parallel":
                stats = result["stats"][0]
                assert stats["connected"] and stats["load"] > 0 and stats["total"] > 0, result


if __name__ == "__main__":
    main()
