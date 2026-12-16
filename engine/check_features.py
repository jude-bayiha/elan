"""Additional fixtures for decisions the six-fetch saturation test cannot exercise."""
from collections import Counter
import json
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


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as cache:
        check_gallery(prepare(find_firefox(), Path(cache)) / "firefox")
