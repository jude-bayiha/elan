"""Real cross-path prediction and redirection tests on two HTTPS origins."""
from collections import Counter
import json
import time

ON_DEMAND = ("cdn-pages-demand", "cdn-pages-demand-repeat")
PATHS = (*ON_DEMAND, "cdn-pages", "cdn-pages-control", "cdn-pages-query", "cdn-pages-private",
         "cdn-pages-miss", "cdn-pages-change", "cdn-pages-repeat", "cdn-pages-delayed", "cdn-pages-unknown",
         "cdn-pages-vary", "cdn-pages-fast", "cdn-pages-settle", "cdn-pages-timeout")
REDIRECTS = ("cdn-alias", "cdn-alias-private", "cdn-alias-chain", "cdn-alias-token",
             "cdn-alias-cookie", "cdn-alias-final")
MODES = (*PATHS, *REDIRECTS, "cdn-detached")
JS = b'order.push("app");'.ljust(96 * 1024)
STYLE = b'h1{color:rgb(0,100,90)}'.ljust(16 * 1024)


def visits(mode):
    return 4 if mode == "cdn-pages-miss" else 3 if mode in PATHS else 2


def setup(server, cdn):
    cdn.visits = server.results
    cdn.assets = [[] for _ in range(visits(server.scenario))]
    cdn.documents = server.documents = [[] for _ in cdn.assets]
    cdn.shaper = server.shaper


def html(mode, visit):
    after = ""
    if visit + 1 < visits(mode):
        path = "/"
        if mode in PATHS and mode != "cdn-pages-demand-repeat" and not (mode == "cdn-pages-repeat" and not visit):
            path = f"/section-{visit + 2}"
        if mode == "cdn-pages-query" and visit == 1:
            path += "?q=secret-test"
        after = f'location.replace("{path}");'
    miss = mode in ("cdn-pages-miss", "cdn-pages-fast") and visit == 2
    css = mode in PATHS and not miss
    order = "begin,end" if miss else "begin,end,app" if mode == "cdn-detached" else "begin,app,end"
    # These nodes fill the old single DOM budget without any requests.
    gallery = "<img hidden>" * 350 if mode in PATHS else ""
    return f"""<!doctype html><meta charset="utf-8"><title>Fixture</title><body>
{gallery}<script>const order=["begin"];</script>
<script src="/discover.js"></script><h1>Ready</h1>
<script>
order.push("end");
onload=()=>setTimeout(async()=>{{
  const nav=performance.getEntriesByType("navigation")[0];
  const color=getComputedStyle(document.querySelector("h1")).color;
  const paint=performance.getEntriesByName("first-contentful-paint","paint")[0];
  await fetch("/result",{{method:"POST",body:JSON.stringify({{
    valid:order.join()==="{order}" && ((color==="rgb(0, 100, 90)")==={json.dumps(css)}),
    load:Math.round(nav.loadEventEnd), paint:Math.round(paint?.startTime||0),
    ttfb:Math.round(nav.responseStart),
    preloads:[...document.querySelectorAll('link[rel="preload"]')].map(n=>n.as).sort()
  }})}});
  {after}
}},{850 if mode == "cdn-pages-fast" and visit == 2 else 380});
</script>""".encode()


def discover(mode, visit, cdn):
    if mode in ("cdn-pages-miss", "cdn-pages-fast") and visit == 2:
        return b""
    if mode == "cdn-detached":
        return (f'const node=document.createElement("script");node.crossOrigin="anonymous";'
                f'node.src="{cdn}app.abc01234.js";node.onload=()=>node.remove();document.head.append(node);').encode()
    sheet = f'<link rel="stylesheet" crossorigin="anonymous" href="{cdn}theme.css">' if mode in PATHS else ""
    script = "alias" if mode in REDIRECTS else "app"
    markup = sheet + f'<script crossorigin="anonymous" src="{cdn}{script}.abc01234.js"></script>'
    return f"document.write({json.dumps(markup)});".encode()


def serve(handler):
    server = handler.server
    mode, path = server.scenario, handler.path.split("?")[0]
    cdn = hasattr(server, "site")
    visit = len(server.visits if cdn else server.results)
    status = 200
    extra = {}
    cache = "private, no-store"
    if cdn:
        if path not in ("/theme.css", "/app.abc01234.js", "/alias.abc01234.js", "/via.abc01234.js"):
            return handler.send_error(404)
        assert not any(handler.headers.get(name) for name in ("Range", "Authorization", "Cookie"))
        extra["Access-Control-Allow-Origin"] = "*"
        cache = "public, max-age=0"
        if path in ("/alias.abc01234.js", "/via.abc01234.js"):
            status = 302
            extra["Location"] = "/app.abc01234.js"
            if mode == "cdn-alias-private":
                cache = "private, no-store"
            if mode == "cdn-alias-chain" and path.startswith("/alias"):
                extra["Location"] = "/via.abc01234.js"
            if mode == "cdn-alias-token":
                extra["Location"] += "?token=secret-test"
            if mode == "cdn-alias-cookie":
                extra["Set-Cookie"] = "secret-test=1; Secure; SameSite=None"
            data, mime = b"", "text/plain"
        elif path == "/theme.css":
            data, mime = STYLE, "text/css"
            extra["Vary"] = "Origin, Accept, Accept-Encoding"
            if mode == "cdn-pages-change" and visit:
                data += b" "
        else:
            data, mime = JS, "text/javascript"
            if mode == "cdn-alias-final":
                cache = "private"
        server.assets[visit].append((path, len(data)))
        time.sleep(.065)
    elif path == "/" or path.startswith("/section-"):
        # Give the previous document time to send the preconnect hint.
        time.sleep(.12)
        if not (mode == "cdn-pages-private" and visit == 2):
            cache = "public, max-age=0"
        if mode == "cdn-pages-vary" and visit == 2:
            extra["Vary"] = "*"
        data, mime = html(mode, visit), "text/html"
    elif path == "/discover.js":
        if mode != "cdn-pages-fast" or visit != 2:
            time.sleep(.55)
        data, mime = discover(mode, visit, server.cdn_url), "text/javascript"
    else:
        return handler.send_error(404)
    if not cdn:
        server.documents[visit].append((path, len(data)))
    handler.send_response(status)
    for k, v in extra.items():
        handler.send_header(k, v)
    handler.send_header("Cache-Control", cache)
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Content-Type", mime)
    handler.end_headers()
    for start in range(0, len(data), 8192):
        part = data[start:start + 8192]
        server.shaper.wait(len(part))
        handler.wfile.write(part)


def verify(mode, results, pages, cdn, *, benchmark=False):
    n = visits(mode)
    assert len(results) == n and len(pages) == n + 1 and all(r["valid"] for r in results), results
    records = pages[-n:]
    for i, (result, page, assets) in enumerate(zip(results, records, cdn.assets)):
        expected = []
        if mode in ("cdn-pages", "cdn-pages-miss", "cdn-pages-delayed", "cdn-pages-settle") and i == 2:
            expected = ["script", "style"]
        if mode == "cdn-pages-repeat" and i == 1:
            expected = ["script", "style"]
        if (mode == "cdn-pages-change" and i == 2) or (mode == "cdn-alias" and i == 1):
            expected = ["script"]
        # The integration test below requires both predictions. For the
        # timing series, retain even valid loads with missing predictions.
        if benchmark and mode == "cdn-pages" and i == 2:
            assert not (Counter(result["preloads"]) - Counter(expected))
            expected = result["preloads"]
        assert result["preloads"] == expected and page["prechargements"] == len(expected), (
            mode, i, result, records[i-1]["decisions"], page["decisions"])
        hints = page["anticipation"]
        common = len(expected) if i == 2 and mode in PATHS else 0
        missed = mode == "cdn-pages-miss" and i == 2
        assert hints["communs"] == common and hints["communs_retrouves"] == (0 if missed else common), hints
        assert hints["octets_sans_correspondance"] == ((len(JS)+len(STYLE)) if missed else 0), hints
        assert page["navigation"]["mesuree"] and page["trafic"]["js"] >= 1, page["navigation"]
        # Server counts catch duplicate downloads even if Resource Timing hides them.
        counts = Counter(name for name, _ in assets)
        fast = mode == "cdn-pages-fast" and i == 2
        if fast:
            assert not counts, cdn.assets
        else:
            assert counts["/app.abc01234.js"] == 1 and max(counts.values()) == 1, cdn.assets
        if mode in PATHS:
            assert counts["/theme.css"] == page["trafic"]["css"] == int(not fast), (counts, page["trafic"])
            guard = {"cdn-pages-private": "page_privee", "cdn-pages-unknown": "politique_inconnue",
                     "cdn-pages-vary": "page_privee", "cdn-pages-fast": "page_chargee",
                     "cdn-pages-query": "page_parametree"}.get(mode)
            if i == 2 and guard:
                assert all(page["decisions"][k]["non_lancees"] == {guard: 1} for k in ("js", "css")), page["decisions"]
            if i == 1 and mode == "cdn-pages-delayed":
                for family in ("js", "css"):
                    assert page["decisions"][family]["non_lancees"] == {"page_non_confirmee": 1}, page["decisions"]
            if mode == "cdn-pages-timeout":
                for family in ("js", "css"):
                    row = page["decisions"][family]
                    assert row["exclusions"].get("en_cours") == 1 and not row["retenues"], row
            if mode == "cdn-pages-control" or mode in ON_DEMAND:
                assert not any(hints.values()) and not page["preconnexions"], hints
            if mode in ON_DEMAND:
                assert page["strategie"] == "demande" and not page["octets_retenus"]
                assert not any(g["examinees"] or g["proposees"] for g in page["decisions"].values())
        if mode in REDIRECTS:
            js = page["decisions"]["js"]
            assert js["exclusions"].get("redirection_http") == (2 if mode == "cdn-alias-chain" else 1), js
            assert hints["redirections_retenues"] == int(mode == "cdn-alias"), (js, hints)
            assert hints["rediriges"] == int(mode == "cdn-alias" and i == 1), hints
        if mode == "cdn-detached":
            assert hints["origines_tardives"] == 1 and page["preconnexions"] == i, (hints, page["decisions"])
            assert hints["origines_retrouvees"] == i, hints
    assert all(len(batch) == 2 for batch in cdn.documents), cdn.documents
    return {"site_bytes": [sum(n for _, n in batch) for batch in cdn.documents],
            "cdn_bytes": [sum(n for _, n in batch) for batch in cdn.assets],
            "cdn_requests": [len(batch) for batch in cdn.assets]}
