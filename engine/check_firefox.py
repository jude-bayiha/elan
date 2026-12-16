"""Exercise real Necko channels on loopback in disposable Firefox profiles."""
import argparse
from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

from runtime import find_firefox, prepare


PAGE = b"""<!doctype html><meta charset=utf-8><title>Network queue</title>
<link rel=stylesheet href="/style.css"><script src="/blocking.js"></script>
<body><h1>Test</h1><script>
window.onload=async () => {
 const pending = await Promise.all(Array.from({length:6},(_,i)=>fetch("/bulk"+i)));
 const started=performance.now();
 const img=new Image();
 img.fetchPriority="high";
 img.src="/important.svg";
 document.body.append(img);
 await img.decode();
 const ready=Math.round(performance.now()-started);
 const bodies=await Promise.all(pending.map(r=>r.text()));
 await fetch("/done",{method:"POST",body:JSON.stringify({
   ready, intact:bodies.every(s=>s==="a".repeat(128)),
   css:getComputedStyle(document.body).marginLeft, js:window.scriptOK,
   width:img.naturalWidth
 })});
};
</script>"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.path != "/done":
            self.send_error(404)
            return
        self.server.result = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(204)
        self.end_headers()
        self.server.done.set()

    def do_GET(self):
        self.server.requests.append((self.path, time.monotonic()))
        if self.path.startswith("/bulk"):
            content, body = "text/plain", b"a" * 128
        else:
            content, body = {
                "/": ("text/html", PAGE),
                "/blocking.js": ("text/javascript", b"window.scriptOK=true;"),
                "/style.css": ("text/css", b"body{margin-left:13px}"),
                "/important.svg": ("image/svg+xml",
                                   b'<svg xmlns="http://www.w3.org/2000/svg" width="17" height="9"/>'),
            }.get(self.path, ("text/plain", b""))
        self.send_response(200)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", content)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.path.startswith("/bulk"):
            self.wfile.write(body[:64])
            self.wfile.flush()
            time.sleep(1.2)
            self.server.releases.append(time.monotonic())
            body = body[64:]
        self.wfile.write(body)


@contextmanager
def site(handler=Handler):
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        server.requests = []
        server.releases = []
        server.done = threading.Event()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def profile_settings(home, options):
    profile = home / "profile"
    profile.mkdir()
    settings = {"browser.shell.checkDefaultBrowser": False, "browser.startup.page": 0,
                "browser.newtabpage.enabled": False, "browser.startup.homepage": "about:blank",
                "datareporting.policy.dataSubmissionEnabled": False, **options}
    (profile / "user.js").write_text("".join(
        f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in settings.items()))
    return profile


@contextmanager
def visit(binary, mode, handler=Handler):
    with tempfile.TemporaryDirectory() as tmp, site(handler) as server:
        home = Path(tmp)
        profile = profile_settings(home, {"network.http.max-persistent-connections-per-server": 6})
        env = {**os.environ, "HOME": tmp, "XDG_CONFIG_HOME": tmp, "XDG_CACHE_HOME": tmp,
               "XDG_DATA_HOME": tmp, "ELAN_ENGINE_MODE": mode,
               "ELAN_ENGINE_NO_STATS": "0"}
        url = f"http://127.0.0.1:{server.server_port}/"
        with (home / "browser.log").open("w") as output:
            proc = subprocess.Popen([str(binary), "--headless", "--no-remote", "--profile",
                                     str(profile), url], env=env, stdout=output, stderr=output)
            try:
                if not server.done.wait(20):
                    raise RuntimeError("Missing Firefox response")
                time.sleep(1.2)
            finally:
                proc.terminate()
                proc.wait(timeout=15)
        yield server, profile


def sample(binary, mode):
    with visit(binary, mode) as (server, profile):
        result = server.result
        if (not result["intact"] or not result["js"] or result["css"] != "13px"
                or result["width"] != 17):
            raise RuntimeError(f"Page content changed: {result}")
        counts = Counter(p for p, _ in server.requests)
        if any(counts[path] != 1 for path in ["/", "/style.css", "/blocking.js", "/important.svg",
                                              *(f"/bulk{i}" for i in range(6))]):
            raise RuntimeError(f"Unexpected requests: {counts}")
        early = dict(server.requests)["/important.svg"] < min(server.releases)
        print(f'{mode}: image decoded in {result["ready"]} ms, arrived before a slot freed: {early}')
        if mode != "stock":
            raw = (profile / "elan-engine.json").read_text()
            if "127.0.0.1" in raw or "important.svg" in raw:
                raise RuntimeError("Identifying data in report")
            stats = json.loads(raw)
            types = stats["types"]
            changes = {k: v["changed"] for k, v in types.items() if v["changed"]}
            print(f'{mode}: changed={changes} urgent images={types["image"]["urgent"]}')
            if (stats["mode"] != mode or stats["errors"] or stats["skips"]["method"] < 1
                    or any(not types[k]["seen"] for k in ("document", "style", "script", "image", "data"))
                    or (mode == "control" and changes)
                    or (mode == "engine" and any(k not in changes for k in ("style", "script", "image")))):
                raise RuntimeError(f"Unexpected channel counters: {stats}")
        return early


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--firefox-dir", type=Path)
    args = parser.parse_args()
    source = find_firefox(args.firefox_dir)
    with tempfile.TemporaryDirectory() as cache:
        test = prepare(source, Path(cache))
        stock = sample(source / "firefox", "stock")
        engine = sample(test / "firefox", "engine")
        control = sample(test / "firefox", "control")
        if stock or control or not engine:
            raise RuntimeError("Could not establish the expected dispatch order on this Firefox build")


if __name__ == "__main__":
    main()
