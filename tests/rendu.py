"""Scénario de rendu sur deux origines HTTPS locales à bande passante partagée."""
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import time

MODES = ("cdn-render", "cdn-render-control", "cdn-render-private", "cdn-render-guard")
APP = b'order.push("app");' + b' ' * 96000


def font_data():
    fonts = subprocess.check_output(["fc-list", ":charset=41", "-f", "%{file}\\n"], text=True)
    files = [Path(f) for f in set(fonts.splitlines()) if f.startswith("/usr/share/fonts/") and f.endswith(".ttf")]
    candidates = sorted(files, key=lambda p: (p.stat().st_size, p.name))
    if not candidates or candidates[0].stat().st_size > 260000:
        raise RuntimeError("Cet essai requiert une police TTF système de moins de 260 ko, par exemple Caladea.")
    return candidates[0].read_bytes()


def body(handler):
    server = handler.server
    mode = server.scenario
    guard = mode == "cdn-render-guard"
    path = handler.path.split("?")[0]
    if path == "/":
        reload = "" if server.results else "location.reload();"
        return f"""<!doctype html><html><meta charset="utf-8"><title>Élan</title>
<script>
const order=["début"];
const ready=fetch("/data").then(r=>r.text());
</script><body><script src="/wait.js"></script>
<h1 id="titre">AAA</h1><script>
order.push("fin");
onload=async()=>{{
  const loaded=await document.fonts.load("28px Probe","A");
  const ok=loaded.length===1 && await ready==="ok" && order.join() === "début,attente,app,fin" &&
    getComputedStyle(document.getElementById("titre")).color==="rgb(0, 100, 90)";
  setTimeout(async()=>{{
    const nav=performance.getEntriesByType("navigation")[0];
    const paint=performance.getEntriesByName("first-contentful-paint","paint")[0];
    await fetch("/result",{{method:"POST",body:JSON.stringify({{
      valid:ok, load:Math.round(nav.loadEventEnd), paint:Math.round(paint?.startTime||0),
      preloads:[...document.querySelectorAll("link[rel=preload]")].map(n=>n.as).sort()
    }})}});
    {reload}
  }},350);
}};
</script></body></html>""".encode(), "text/html"
    if path == "/wait.js":
        time.sleep(0.55)
        origin = server.cdn_url
        sri = base64.b64encode(hashlib.sha256(APP).digest()).decode()
        integrity = f' integrity="sha256-{sri}"' if guard else ""
        markup = (f'<link rel="stylesheet" crossorigin="anonymous" href="{origin}theme.css">'
                  f'<script crossorigin="anonymous" src="{origin}app.js"{integrity}></script>')
        return ('order.push("attente");document.write(' + json.dumps(markup) + ');').encode(), "text/javascript"
    if path == "/data":
        return b"ok", "text/plain"
    if path == "/app.js":
        return APP, "text/javascript"
    if path == "/theme.css":
        suffix = "?token=secret-test" if guard else ""
        return (b"@font-face{font-family:Probe;src:url('/probe.ttf" + suffix.encode() +
                b"')}h1{font:28px Probe;color:rgb(0,100,90)}" + b" " * 16000), "text/css"
    if path == "/probe.ttf":
        return server.font, "font/ttf"
    return None


def serve(handler):
    result = body(handler)
    if result is None:
        handler.send_error(404)
        return
    server = handler.server
    data, mime = result
    external = hasattr(server, "site")
    if external:
        assert not any(handler.headers.get(name) for name in ("Range", "Authorization", "Cookie"))
        server.assets[len(server.visits)].append((mime, len(data)))
        time.sleep(.065)
    handler.send_response(200)
    if external:
        handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Cache-Control", "public, max-age=0" if external and server.scenario != "cdn-render-private"
                        else "private, no-store")
    handler.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") else ""))
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    for index in range(0, len(data), 8192):
        block = data[index:index + 8192]
        server.shaper.wait(len(block))
        handler.wfile.write(block)


def verify(mode, visits, pages, cdn):
    assert len(visits) == 2 and all(v["valid"] for v in visits), visits
    groups = pages[-1]["rendu"]["familles"]
    expected = {"cdn-render": ["script", "style"], "cdn-render-guard": ["style"]}.get(mode, [])
    assert visits[0]["preloads"] == [] and visits[1]["preloads"] == expected, (visits, groups, cdn.assets)
    for index, assets in enumerate(cdn.assets):
        for mime in ("text/css", "text/javascript"):
            assert sum(m == mime for m, _ in assets) == 1, cdn.assets
        fonts = sum(m == "font/ttf" for m, _ in assets)
        assert fonts == 1 or (index == 1 and fonts == 0), cdn.assets
    assert pages[-1]["prechargements"] == len(expected)
    assert pages[-2]["rendu"]["familles"]["polices"]["nombre"] >= 1
    for key, kind in (("css", "style"), ("polices", "font"), ("js", "script")):
        assert groups[key]["anticipes"] == int(kind in expected), groups
    assert groups["donnees"]["nombre"] and groups["js"]["nombre"] == 2 and groups["css"]["nombre"] == 1
    assert pages[-1]["rendu"]["dom_ms"] and pages[-1]["rendu"]["interactif_ms"] and pages[-1]["rendu"]["html_octets"]
    return {"octets_seconde_visite": sum(size for _, size in cdn.assets[1]),
            "fichiers_seconde_visite": len(cdn.assets[1]), "anticipations": expected}
