"""Isolate click latency from work that a test site does before the click."""
import json
import time

CASES = ("html-miss", "html-early-direct", "html-early", "html-no-store", "html-cookie", "html-omit",
         "html-disabled")
PRIMARY = ("html-direct", "html-hint", "html-js-direct", "html-js-hint", "html-js-both")
MODES = (*PRIMARY, *CASES)


def landing(mode):
    # A site-owned hint, never injected by the extension into personal URLs.
    hint = not mode.endswith("-direct")
    target = "/other" if mode == "html-miss" else "/article"
    return f"""<!doctype html><meta charset=utf-8><link rel=icon href="data:,">
    <h1>Contents</h1><a rel="next" href="{target}">Read the article</a>
    <script>
    onload=()=>{{
      setTimeout(()=>{{
        if(!{json.dumps(hint)})return;
        if({json.dumps(mode == "html-omit")}){{
          fetch("/article",{{credentials:"omit",redirect:"error",referrerPolicy:"no-referrer"}})
            .then(r=>r.arrayBuffer());
          return;
        }}
        const hint=href=>{{
          const link=document.createElement("link");
          if({json.dumps(mode == "html-cookie")})link.crossOrigin="anonymous";
          link.referrerPolicy="no-referrer";
          link.rel="prefetch";
          link.href=href;
          document.head.append(link);
        }};
        hint("/article");
        if({json.dumps(mode == "html-js-both")})hint("/app.js");
      }},250);
      setTimeout(()=>{{
        sessionStorage.start=performance.timeOrigin;
        sessionStorage.click=performance.timeOrigin+performance.now();
        document.querySelector("a").click();
      }},{500 if mode.startswith('html-early') else 2400});
    }};
    </script>""".encode().ljust(1536)


ARTICLE = ("""<!doctype html><meta charset=utf-8><link rel=icon href="data:,">
<style>body { margin:40px; color:#134; font:18px/1.5 sans-serif }</style>
<h1>Local article</h1><button>Read</button><article>""" +
           "<p>Clouds move over the highlands while a train rolls into the station.</p>" * 288 +
           """</article><script>
let responded=0;
const start=Number(sessionStorage.start);
const click=Number(sessionStorage.click);
const target=document.querySelector("button");
target.onclick=()=>{responded=performance.now();target.textContent="Done"};
onload=()=>{
  target.click();
  setTimeout(()=>{
    const nav=performance.getEntriesByType("navigation")[0];
    const fcp=performance.getEntriesByName("first-contentful-paint","paint")[0]?.startTime;
    const absolute=performance.timeOrigin+fcp;
    const round=Math.round;
    const result={
      valid:!!fcp && !!responded && start<click && click<=absolute && target.textContent==="Done" &&
            document.querySelectorAll("article p").length===288 && target.getBoundingClientRect().width>0,
      ttfb_ms:round(nav.responseStart), fcp_ms:round(fcp), click_paint_ms:round(absolute-click),
      click_button_ms:round(performance.timeOrigin+responded-click),
      session_paint_ms:round(absolute-start), before_click_ms:round(click-start),
      transfer_size:nav.transferSize, load_ms:round(nav.loadEventEnd), path:location.pathname,
      script:window.loadedScript===true
    };
    fetch("/result",{method:"POST",body:JSON.stringify(result)});
  },450);
};
</script>""").encode()
SCRIPT = b"window.loadedScript=true;".ljust(96 * 1024)


def article(mode):
    body = ARTICLE
    if mode.startswith("html-js-"):
        body = body.replace(b"<style>", b'<script src="/app.js"></script><style>')
    return body.ljust(24 * 1024)


def serve(handler):
    server, path = handler.server, handler.path
    transfer = None
    policy = "private, no-store"
    if path == "/warm":
        body = (b'<!doctype html><link rel=icon href="data:,">'
                b'<script>fetch("/go").then(()=>location.replace("/"))</script>')
    elif path == "/go":
        server.reported.wait(15)
        body = b"ok"
    elif path == "/result":
        server.result = json.loads(handler.rfile.read(int(handler.headers["Content-Length"])))
        body = b"ok"
    elif path == "/":
        body = landing(server.scenario)
    elif path in ("/article", "/other", "/app.js"):
        transfer = dict(path=path, method=handler.command, cookie="Cookie" in handler.headers, sent=0,
                        purpose=handler.headers.get("Sec-Purpose") or handler.headers.get("X-Moz"))
        server.results.append(transfer)
        policy = "no-store" if server.scenario == "html-no-store" else "public, max-age=120"
        time.sleep(.2 if path == "/app.js" else 1.2)
        body = SCRIPT if path == "/app.js" else article(server.scenario)
    else:
        handler.send_error(404)
        return
    handler.send_response(200)
    if path == "/" and server.scenario in ("html-cookie", "html-omit"):
        handler.send_header("Set-Cookie", "test=lab-only; Secure; HttpOnly; SameSite=Lax")
    handler.send_header("Content-Type", "text/javascript" if path == "/app.js" else "text/html")
    handler.send_header("Cache-Control", policy)
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    for pos in range(0, len(body), 4096):
        part = body[pos:pos + 4096]
        server.shaper.wait(len(part))
        handler.wfile.write(part)
        if transfer is not None:
            transfer["sent"] += len(part)
    if path == "/result":
        server.done.set()


def verify(server, journal):
    deadline = time.monotonic() + 16
    while time.monotonic() < deadline:
        if journal.exists() and '"type":"demarrage"' in journal.read_text():
            server.reported.set()
            break
        time.sleep(.05)
    assert server.done.wait(12), server.results
    raw = journal.read_text()
    assert not any(token in raw for token in ("lab-only", "/article", "127.0.0.1"))
    events = [json.loads(line) for line in raw.splitlines()]
    pages = [e for e in events if e["type"] == "page"]
    result = server.result
    assert result["valid"], result
    mode = server.scenario
    assert len(pages) == 2 and pages[-1]["charge_ms"] == result["load_ms"], (result, len(pages))
    assert result["path"] == ("/other" if mode == "html-miss" else "/article")
    assert result["script"] == mode.startswith("html-js-")
    assert pages[-1]["fcp_ms"] == result["fcp_ms"] > 0
    assert all(not p["onglet_masque"] for p in pages)
    assert len(article(mode)) == 24576 and len(landing(mode)) == 1536
    assert all(not e["prechargements"] for e in pages)
    assert all(e["method"] == "GET" for e in server.results)
    assert any(e["path"] == result["path"] and e["sent"] == 24576 for e in server.results)
    scripts = [e["sent"] for e in server.results if e["path"] == "/app.js"]
    assert (len(SCRIPT) in scripts) if result["script"] else not scripts
    if mode.endswith("-direct"):
        assert len(server.results) == 1 + result["script"]
    if mode not in ("html-cookie", "html-omit"):
        assert not any(e["cookie"] for e in server.results)
    if mode == "html-omit":
        assert not server.results[0]["cookie"]
    if mode == "html-disabled":
        assert len(server.results) == 1 and not server.results[0]["purpose"]
    return {"mode": server.scenario, "valid": True, "result": result,
            "requests": server.results, "journal": events}
