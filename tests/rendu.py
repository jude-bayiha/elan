"""Rendering fixture on two local HTTPS origins sharing bandwidth."""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

BUILDS = ("cdn-render-build", "cdn-render-build-control")
CHUNKED = ("cdn-render-chunked", "cdn-render-cors", "cdn-render-blind")
APPS = tuple("cdn-render-" + name + suffix for name in ("react", "svelte", "app") for suffix in ("", "-control"))
APPS += ("cdn-render-graph", "cdn-render-rapid", "cdn-render-burst")
MODES = ("cdn-render", "cdn-render-control", "cdn-render-private", "cdn-render-guard",
         "cdn-render-connect", "cdn-render-query", "cdn-render-referrer", *BUILDS, *CHUNKED, *APPS)
APP = b'order.push("app");' + b' ' * 96000


def app_data(mode):
    if mode not in APPS:
        return APP
    mode = mode.removesuffix("-control")
    if mode in ("cdn-render-app", "cdn-render-graph", "cdn-render-rapid", "cdn-render-burst"):
        extra = b'import "./library.mjs";' if mode == "cdn-render-graph" else b""
        return extra + b'''const button=document.createElement("button");
        button.textContent="Accueil";
        button.onclick=async()=>{button.textContent=await window.nextView()};
        document.getElementById("app").append(button);
        queueMicrotask(window.probeReady);
        order.push("app");''' + b" " * 96000
    if not os.environ.get("ELAN_FRAMEWORKS"):
        raise RuntimeError("Build the test apps and set ELAN_FRAMEWORKS as described in docs/benchmarks.md.")
    return (Path(os.environ["ELAN_FRAMEWORKS"]) / (mode.split("-")[-1] + ".js")).read_bytes()


def application(mode):
    if mode not in APPS:
        return ""
    # React must retain the original HTML button. Svelte creates it on mount.
    markup = "<button>Accueil</button>" if mode.startswith("cdn-render-react") else ""
    rapid = mode == "cdn-render-rapid"
    burst = mode == "cdn-render-burst"
    return f'<div id="app">{markup}</div><p id="status"></p>' + """
<script>
const original = document.querySelector("#app button");
// Test-only probe. Only the handler installed by the framework can
// acknowledge the click without triggering navigation.
let probing = false;
window.probeReady = () => {
  probing = true;
  document.querySelector("#app button").click();
  probing = false;
};
window.nextView = async () => {
  if (probing) {
    window.readyAt = Math.round(performance.now());
    return "Accueil";
  }
  window.routeAt = performance.now();
  """ + ("""
  history.pushState(null, "", "#titre");
  history.pushState(null, "", "#/ancienne");
  const hidden = document.createElement("div"), visible = document.createElement("p");
  hidden.hidden = true;
  visible.textContent = "Vue à remplacer";
  document.body.append(hidden, visible);
  await new Promise(resolve => setTimeout(resolve, 95));
  history.replaceState(null, "", "#!/interne?filtre=secret-test");
  """ if rapid else """
  await (await fetch("/prepared")).text();
  window.pending = fetch("/inflight").then(r => r.text());
  await new Promise(resolve => setTimeout(resolve, 95));
  history.pushState(null, "", "/interne?filtre=secret-test");
  const fragment = document.createDocumentFragment();
  for (let i=0; i<350; i++) {
    const node = document.createElement("span");
    node.hidden = true;
    fragment.append(node);
  }
  const notice = document.createElement("p");
  notice.textContent = "Chargement";
  fragment.append(notice);
  document.body.append(fragment);
  """ if burst else """history.pushState(null, "", "/interne?filtre=secret-test");""") + """
  if (!window.pending) document.getElementById("status").textContent = "Chargement";
  const {prefix} = await import("/details.mjs");
  return prefix + await (await fetch("/suite")).text();
};
window.testRoute = async () => {
  const button = document.querySelector("#app button");
  if (!button || (original && button !== original) || button.textContent !== "Accueil") return false;
  button.click();
  for (let i = 0; i < 100 && button.textContent === "Accueil"; i++)
    await new Promise(resolve => setTimeout(resolve, 20));
  const ok = button.textContent === "Vue 2" && (!window.pending || await window.pending === "ready") && """ + (
        'location.hash.startsWith("#!/interne")' if rapid else 'location.pathname === "/interne"') + """;
  window.routeDelay = Math.round(performance.now() - window.routeAt);
  await new Promise(resolve => setTimeout(resolve, 420));
  history.replaceState(null, "", "/");
  return ok;
};
</script>"""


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
        order = "début,attente,fin,app" if mode in APPS else "début,attente,app,fin"
        reload = "" if server.results else "location.reload();"
        if not server.results and mode == "cdn-render-query":
            reload = 'location.replace("/?edition=secret-test");'
        return f"""<!doctype html><html><meta charset="utf-8"><title>Élan</title>
<script>
const order=["début"];
const ready=fetch("/data").then(r=>r.text());
</script><body>{application(mode)}<script src="/wait.js"></script>
<h1 id="titre">AAA</h1><script>
order.push("fin");
onload=async()=>{{
  const loaded=await document.fonts.load("28px Probe","A");
  const ok=loaded.length===1 && await ready==="ok" && order.join() === "{order}" &&
    getComputedStyle(document.getElementById("titre")).color==="rgb(0, 100, 90)";
  setTimeout(async()=>{{
    const nav=performance.getEntriesByType("navigation")[0];
    const paint=performance.getEntriesByName("first-contentful-paint","paint")[0];
    function measured(path) {{
      const found=performance.getEntriesByType("resource").filter(e=>new URL(e.name).pathname===path);
      const entry=found[0];
      return found.length===1 && entry.transferSize && entry.responseEnd ? entry.encodedBodySize : 0;
    }}
    const routeOK=!window.testRoute || await window.testRoute();
    await fetch("/result",{{method:"POST",body:JSON.stringify({{
      valid:ok && routeOK, load:Math.round(nav.loadEventEnd), paint:Math.round(paint?.startTime||0),
      ready:window.readyAt, route:window.routeDelay,
      sizes:{{css:measured("/theme.css"),js:measured("/app.js")}},
      preloads:[...document.querySelectorAll("link[rel=preload],link[rel=modulepreload]")].map(
        n=>n.rel==="modulepreload"?"module":n.as).sort()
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
        css = "theme.css?version=3.8.1" if mode in BUILDS else "theme.css"
        js = "app.js?v=0a4c17bf" if mode in BUILDS else "app.js"
        if mode in APPS:
            js += "?v=" + hashlib.sha256(server.app).hexdigest()[:10]
        cross = "" if mode == "cdn-render-connect" else ' crossorigin="anonymous"'
        module = ' type="module"' if mode in APPS else ""
        policy = ' referrerpolicy="no-referrer"' if mode == "cdn-render-referrer" else ""
        markup = (f'<link rel="stylesheet"{cross}{policy} href="{origin}{css}">'
                  f'<script{module}{cross} src="{origin}{js}"{integrity}></script>')
        return ('order.push("attente");document.write(' + json.dumps(markup) + ');').encode(), "text/javascript"
    if path == "/data":
        return b"ok", "text/plain"
    if path == "/app.js":
        return server.app, "text/javascript"
    if mode == "cdn-render-graph" and path == "/library.mjs":
        return b"export const library = 1;", "application/javascript"
    if mode == "cdn-render-burst" and path in ("/prepared", "/inflight"):
        server.route_requests.append(path)
        if path == "/inflight":
            time.sleep(.36)
        return b"ready", "text/plain"
    if mode in APPS and path in ("/details.mjs", "/suite"):
        server.route_requests.append(path)
        time.sleep(.34 if path == "/suite" else .08)
        return (b'export const prefix="Vue ";', "text/javascript") if path == "/details.mjs" else (b"2", "text/plain")
    if path == "/theme.css":
        suffix = "?token=secret-test" if guard else ""
        return (b"@font-face{font-family:Probe;src:url('/probe.ttf" + suffix.encode() +
                b"')}h1{font:28px Probe;color:rgb(0,100,90)}" + b" " * 16000), "text/css"
    if path == "/probe.ttf":
        return server.font, "application/x-font-ttf" if mode in BUILDS else "font/ttf"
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
        if server.scenario == "cdn-render-referrer" and mime == "text/css":
            assert not handler.headers.get("Referer")
        server.assets[len(server.visits)].append((mime, len(data)))
        time.sleep(.065)
    handler.send_response(200)
    asset = external and mime in ("text/javascript", "text/css")
    chunked = asset and server.scenario in CHUNKED
    if external and not (asset and server.scenario == "cdn-render-connect"):
        handler.send_header("Access-Control-Allow-Origin", "*")
    if chunked and server.scenario == "cdn-render-chunked":
        handler.send_header("Timing-Allow-Origin", "*")
    handler.send_header("Cache-Control", "public, max-age=0" if external and server.scenario != "cdn-render-private"
                        else "private, no-store")
    handler.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") else ""))
    if chunked:
        handler.send_header("Transfer-Encoding", "chunked")
    else:
        handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    for index in range(0, len(data), 8192):
        block = data[index:index + 8192]
        server.shaper.wait(len(block))
        if chunked:
            handler.wfile.write(f"{len(block):x}\r\n".encode() + block + b"\r\n")
        else:
            handler.wfile.write(block)
    if chunked:
        handler.wfile.write(b"0\r\n\r\n")


def verify(mode, visits, pages, cdn, views):
    assert len(visits) == 2 and all(v["valid"] for v in visits), visits
    groups = pages[-1]["rendu"]["familles"]
    first, second = (page["decisions"] for page in pages[-2:])
    expected = ["script", "style"] if mode == "cdn-render" else []
    if mode in APPS:
        assert all(v["ready"] > 0 and v["route"] >= 400 for v in visits), visits
        control = mode.endswith("-control")
        graph = mode == "cdn-render-graph"
        expected = [] if control else ["style"] if graph else ["module", "style"]
        before = ["/prepared", "/inflight"] if mode == "cdn-render-burst" else []
        assert cdn.route_requests == (before + ["/details.mjs", "/suite"]) * 2, cdn.route_requests
        assert first["js"]["retenues"] == int("module" in expected), first
        assert pages[-1]["modules_anticipes"] == int("module" in expected)
        assert all(p["modules"] == 1 + graph and p["controle_ms"] > 0 for p in pages[-2:]), pages[-1]["modules"]
        if graph:
            assert first["js"]["exclusions"].get("module_imports") == 1, first
            assert all(sum(m == "application/javascript" for m, _ in assets) == 1 for assets in cdn.assets)
        if mode == "cdn-render-rapid":
            assert [v["issue"] for v in views] == ["remplacee", "stable"] * 2, views
            assert all(not v["stable_ms"] for v in views[::2])
            views = views[1::2]
        assert len(views) == 2, views
        for view, page in zip(views, pages[-2:]):
            assert view["schema"] == 8 and view["page"] == page["page"] and view["mode"] == page["mode"]
            assert view["issue"] == "stable" and 0 < view["premier_ms"] <= view["controle_ms"] <= view["stable_ms"]
            assert view["stable_ms"] >= 400 and view["actif_donnees_ms"] >= 300, view
            assert view["js"] == view["modules"] == view["donnees"] == 1, view
            if mode == "cdn-render-burst":
                assert not (view["tronque"] or view["tronque_dom"] or view["tronque_reseau"]), view
                assert view["donnees_recentes"] >= 1 and view["donnees_chevauchees"] == 1, view
                assert view["chevauchement_ms"] >= 100 and view["premier_ms"] < view["controle_ms"], view
        # Only the warm-up and two complete loads create documents.
        assert len(pages) == 3 and all(row["rendu"]["familles"]["donnees"]["nombre"] == 1
                                       for row in pages[-2:]), (len(pages), groups)
    else:
        assert not views, views
    if mode == "cdn-render-guard":
        expected = ["style"]
    if mode == "cdn-render-referrer":
        expected = ["script"]
        assert first["css"]["exclusions"] == {"referent": 1}, first
    if mode == "cdn-render-build" or mode in CHUNKED:
        expected, budget = [], 0
        for key, kind, mime in (("css", "style", "text/css"), ("js", "script", "text/javascript")):
            size = dict(cdn.assets[0])[mime]
            # The site and extension may see different sizes.
            # The server provides the reference size even without Timing-Allow-Origin.
            if mode == "cdn-render-blind":
                assert first[key]["exclusions"].get("taille_inconnue") == 1, first
                continue
            if mode in CHUNKED and visits[0]["sizes"][key]:
                assert visits[0]["sizes"][key] == size, visits
            expected.append(kind)
            budget += size
            assert first[key]["retenues"] == first[key]["nouvelles"] == 1, first
            assert second[key]["lancees_nouvelles"] == 1, second
        expected.sort()
        assert pages[-2]["octets_retenus"] == budget, (first, cdn.assets)
        assert first["polices"]["exclusions"] == {"confirmation_police": 1}, first
    if mode == "cdn-render-query":
        for key in ("css", "js"):
            assert second[key]["non_lancees"] == {"page_parametree": 1}, second
            assert second[key]["exclusions"].get("page_parametree") == 1, second
    if mode == "cdn-render-connect":
        assert pages[-1]["preconnexions"] == 1, second
        assert first["js"]["exclusions"].get("partage_absent") == 1, first
    if mode == "cdn-render-guard":
        assert first["js"]["exclusions"].get("integrite") == 1, first
        assert first["polices"]["exclusions"] == {"url_sensible": 1}, first
    if mode == "cdn-render-private":
        assert all(row["exclusions"] == {"prive": row["examinees"]} for row in first.values()), first
    if mode.endswith("-control"):
        assert not any(g["examinees"] or g["proposees"] for d in (first, second) for g in d.values())
    assert visits[0]["preloads"] == [] and visits[1]["preloads"] == expected, (visits, groups, cdn.assets)
    for index, assets in enumerate(cdn.assets):
        for mime in ("text/css", "text/javascript"):
            assert sum(m == mime for m, _ in assets) == 1, cdn.assets
        fonts = sum(m in ("font/ttf", "application/x-font-ttf") for m, _ in assets)
        assert fonts == 1 or (index == 1 and fonts == 0), cdn.assets
    assert pages[-1]["prechargements"] == len(expected)
    assert pages[-2]["rendu"]["familles"]["polices"]["nombre"] >= 1
    for key, kind in (("css", "style"), ("polices", "font"), ("js", "module" if mode in APPS else "script")):
        assert groups[key]["anticipes"] == int(kind in expected), groups
    assert groups["donnees"]["nombre"] and groups["js"]["nombre"] == 2 + (mode == "cdn-render-graph")
    assert groups["css"]["nombre"] == 1
    assert pages[-1]["rendu"]["dom_ms"] and pages[-1]["rendu"]["interactif_ms"] and pages[-1]["rendu"]["html_octets"]
    return {"octets_seconde_visite": sum(size for _, size in cdn.assets[1]),
            "fichiers_seconde_visite": len(cdn.assets[1]), "anticipations": expected}
