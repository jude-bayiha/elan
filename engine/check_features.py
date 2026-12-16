"""Additional fixtures for decisions the six-fetch saturation test cannot exercise."""
from collections import Counter
import hashlib
import json
import struct
import zlib
from pathlib import Path
import tempfile
import time

from check_firefox import Handler, find_firefox, prepare, visit


class Fixture(Handler):
    def send(self, data, mime, status=200, **headers):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(data)


class Gallery(Fixture):
    def do_GET(self):
        self.server.requests.append(self.path)
        if self.path == "/":
            self.send(b"""<!doctype html><body><script>
              const images=[];
              for(let i=0;i<7;i++){
                const img=new Image(300,150);
                img.style.cssText='position:absolute;left:0;top:'+(i===6?0:3000+i*300)+'px';
                document.body.append(img);
                img.src='/'+i+'.svg';
                images.push(img);
              }
              Promise.all(images.map(x=>x.decode())).then(()=>fetch('/done',{method:'POST',
                body:JSON.stringify({intact:images.every(img=>img.naturalWidth===17)})}));
              </script>""", "text/html")
        elif self.path.endswith(".svg"):
            if self.path != "/6.svg":
                time.sleep(.3)
            self.send(b'<svg xmlns="http://www.w3.org/2000/svg" width="17" height="9"/>', "image/svg+xml")
        else:
            self.send(b"", "text/plain", 404)


def check_gallery(binary):
    with visit(binary, "engine", Gallery) as (server, profile):
        order = [p for p in server.requests if p.endswith(".svg")]
        stats = json.loads((profile / "elan-engine.json").read_text())
        dispatch = stats["dispatch"]
        print("Gallery", order, dispatch)
        if (stats["errors"] or dispatch["resumeErrors"] or not server.result["intact"]
                or dispatch["visible"] != 1 or dispatch["deferred"] != 6
                or Counter(order) != Counter(f"/{i}.svg" for i in range(7)) or order[0] != "/6.svg"):
            raise RuntimeError("Missing or misordered gallery requests")


def make_image():
    def chunk(tag, payload):
        return (struct.pack(">I", len(payload)) + tag + payload
                + struct.pack(">I", zlib.crc32(tag + payload)))

    width, height = 704, 576
    rows = [bytes((y % 256, 75, 132, 255)) * width for y in range(height)]
    header = struct.pack(">2I5B", width, height, 8, 6, 0, 0, 0)
    pixels = zlib.compress(b"".join(b"\0" + row for row in rows), 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels)
            + chunk(b"IEND", b""), hashlib.sha256(b"".join(rows)).hexdigest())


PNG, HASH = make_image()


class Picture(Fixture):
    stale = False
    cookie = False

    def do_GET(self):
        if self.path == "/":
            self.send(b"""<!doctype html><body><script>
              (async()=>{
                const image = new Image();
                image.src='/picture.png';
                document.body.append(image);
                try {
                  await image.decode();
                  const canvas=document.createElement('canvas');
                  canvas.width=image.naturalWidth;canvas.height=image.naturalHeight;
                  const ctx=canvas.getContext('2d');
                  ctx.drawImage(image,0,0);
                  const pixels=ctx.getImageData(0,0,canvas.width,canvas.height).data;
                  const hash=await crypto.subtle.digest('SHA-256',pixels);
                  return Array.from(new Uint8Array(hash),x=>x.toString(16).padStart(2,"0")).join("");
                } catch(e) {return e.name}
              })().then(hash=>fetch('/done',{method:'POST',body:JSON.stringify({hash})}));
              </script>""", "text/html", **({"Set_Cookie": "fixture=true"} if self.cookie else {}))
            return
        if self.path != "/picture.png":
            self.send(b"", "text/plain", 404)
            return
        request = self.headers.get("Range")
        self.server.requests.append((request, self.headers.get("If-Range"), bool(self.headers.get("Cookie"))))
        start, stop = 0, len(PNG) - 1
        if request:
            start, stop = map(int, request[6:].split("-"))
        self.send_response(206 if request else 200)
        self.send_header("Cache-Control", "public, max-age=3600")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("ETag", '"new"' if request and self.stale else '"old"')
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(stop - start + 1))
        if request:
            self.send_header("Content-Range", f"bytes {start}-{stop}/{len(PNG)}")
        self.end_headers()
        try:
            for pos in range(start, stop + 1, 32768):
                time.sleep(.022 if not request else .012)
                self.wfile.write(PNG[pos:min(pos + 32768, stop + 1)])
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True


class Replaced(Picture):
    stale = True


class Session(Picture):
    cookie = True


def check_ranges(binary, handler):
    with visit(binary, "engine", handler) as (server, profile):
        stats = json.loads((profile / "elan-engine.json").read_text())
        report = stats["range"]
        print(handler.__name__, report, "intact:", server.result["hash"] == HASH, "errors:", stats["errors"])
        expected = int(handler is Picture)
        if (server.result["hash"] != HASH or report["assembled"] != expected or stats["errors"]
                or bool(report["inserted"]) != bool(expected) or len(server.requests) != 2 - handler.cookie
                or server.requests[0] != (None, None, handler.cookie)
                or (not handler.cookie and server.requests[1][1:] != ('"old"', False))
                or report["fallback"] != int(handler.stale)):
            raise RuntimeError(f"Invalid range response: {server.requests}, {server.result}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as cache:
        binary = prepare(find_firefox(), Path(cache)) / "firefox"
        for fixture in [Picture, Replaced, Session]:
            check_ranges(binary, fixture)
        check_gallery(binary)
