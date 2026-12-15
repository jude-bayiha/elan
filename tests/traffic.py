"""Compare the uninstrumented extension with a private HTTPS gallery."""
from collections import Counter
import json
import time


GALLERY = ("""<!doctype html><meta charset="utf-8"><title>Private gallery</title>
<link rel="icon" href="data:,"><link rel="stylesheet" href="/one.css">
<script src="/redirect.js"></script><iframe src="/frame"></iframe>"""
           + "".join(f'<img src="/photo{i}.png">' for i in range(20)) + """
<script>
fetch("/init");
onload=()=>setTimeout(()=>{
  for (let i=0; i<8; i++) fetch("/later/"+i);
  fetch("/action", {method:"POST", body:"fixture"});
  navigator.sendBeacon("/signal", "fixture");
  for (let i=20; i<22; i++) {
    const node=new Image();
    node.src="/photo"+i+".png";
    document.body.append(node);
  }
  const script=document.createElement("script");
  script.src="/late.js";
  document.head.append(script);
  const style=document.createElement("link");
  style.rel="stylesheet";
  style.href="/late.css";
  document.head.append(style);
},650);
</script>""").encode()


def serve(handler):
    server, path = handler.server, handler.path
    status, mime = 200, "text/html"
    if path == "/warm":
        # A fixed startup delay can expire before Firefox installs the ZIP.
        data = (b'<!doctype html><link rel="icon" href="data:,">'
                b'<script>fetch("/go").then(()=>location.replace("/"))</script>')
    elif path == "/go":
        server.reported.wait(15)
        data = b"ok"
    else:
        if handler.command == "POST":
            handler.rfile.read(int(handler.headers.get("Content-Length", 0)))
        cookie = "trial=secret-test" in handler.headers.get("Cookie", "")
        server.results.append((handler.command, path, cookie, "Range" in handler.headers))
        if path == "/":
            data = GALLERY
        elif path == "/frame":
            data = b'<script src="/frame.js"></script><link rel="stylesheet" href="/frame.css">'
        elif path == "/redirect.js":
            status, data = 302, b""
        elif path.endswith(".png"):
            mime, data = "image/png", server.image
        elif path.endswith(".css"):
            mime, data = "text/css", b"body{color:darkgreen}"
        elif path.endswith(".js"):
            mime, data = "text/javascript", b"void 0;"
        else:
            mime, data = "application/json", b"{}"
    handler.send_response(status)
    if path == "/":
        handler.send_header("Set-Cookie", "trial=secret-test; Secure; SameSite=Lax")
    if status == 302:
        handler.send_header("Location", "/main.js")
    handler.send_header("Content-Type", mime)
    handler.send_header("Cache-Control", "private, no-store")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def verify(server, journal):
    deadline = time.monotonic() + 16
    while time.monotonic() < deadline:
        if journal.exists():
            raw = journal.read_text()
            if raw.endswith("\n"):
                rows = [json.loads(line) for line in raw.splitlines()]
                if any(e["type"] == "demarrage" for e in rows):
                    server.reported.set()
                pages = [e for e in rows if e["type"] == "page"]
                after = Counter()
                for e in rows:
                    if pages and e.get("phase") == "suite" and e["page"] == pages[-1]["page"]:
                        after.update(e["trafic"])
                if sum(after.values()) >= 14:
                    break
        time.sleep(.05)
    else:
        raise AssertionError(f"Missing late request counts after {len(server.results)} server requests")
    page = pages[-1]
    assert Counter(page["trafic"]) == Counter(js=3, css=2, images=20, cadres=1, donnees=1), page["trafic"]
    assert after == Counter(js=1, css=1, images=2, donnees=10), after
    assert not any(text in raw for text in ("127.0.0.1", "secret-test", "/action", "photo17.png", "frame.js"))
    assert page["exclusions"] == {"cookie": 20} and not page["prechargements"] and not page["preconnexions"]
    assert not any(e["type"] == "image" for e in rows)
    requests = server.results
    expected = {"/", "/one.css", "/redirect.js", "/main.js", "/init", "/frame", "/frame.js",
                "/frame.css", "/action", "/signal", "/late.css", "/late.js"}
    expected.update(f"/photo{i}.png" for i in range(22))
    expected.update(f"/later/{i}" for i in range(8))
    assert Counter(path for _, path, _, _ in requests) == Counter(expected), requests
    assert len(requests) == 1 + sum(page["trafic"].values()) + sum(after.values())
    assert all(cookie and not partial for _, path, cookie, partial in requests if path != "/"), requests
    assert sorted(path for method, path, _, _ in requests if method == "POST") == ["/action", "/signal"]
    return {"mode": "traffic", "valid": True, "server_requests": len(requests), "journal": rows}
