"""Mesurer le débit utile d’Élan, localement ou sur une archive publique."""
import argparse
import hashlib
import json
import os
import random
import statistics
import sys
import tempfile
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from elan_dl.engine import download

MIO = 1024 ** 2
RATE = 3 * MIO
SQLITE = "https://www.sqlite.org/2025/sqlite-amalgamation-3500400.zip"


class Pacer:
    """Réserver un créneau par bloc, avec une horloge commune ou par socket."""

    def __init__(self, rate=RATE):
        self.rate = rate
        self.lock = threading.Lock()
        self.deadline = 0

    def wait(self, size):
        with self.lock:
            self.deadline = end = max(time.monotonic(), self.deadline) + size / self.rate
        time.sleep(max(0, end - time.monotonic()))


class Source(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def setup(self):
        super().setup()
        self.private = Pacer()

    def log_message(self, *args):
        pass

    def do_GET(self):
        data = self.server.data
        size = len(data)
        start, stop = 0, size
        if "Range" in self.headers:
            start, last = map(int, self.headers["Range"].removeprefix("bytes=").split("-"))
            stop = min(last + 1, size)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{stop - 1}/{size}")
        else:
            self.send_response(200)
        self.send_header("ETag", '"elan-labo"')
        self.send_header("Content-Length", str(stop - start))
        self.end_headers()
        pacer = self.server.shared if self.path == "/partage" else self.private
        for offset in range(start, stop, 32768):
            chunk = data[offset:min(offset + 32768, stop)]
            pacer.wait(len(chunk))
            self.wfile.write(chunk)


class LocalServer(ThreadingHTTPServer):
    request_queue_size = 32


def measure(url, limits, digest=None):
    results = []
    with tempfile.TemporaryDirectory(prefix="elan-mesure-") as folder:
        path = Path(folder) / "contenu"
        for limit in limits:
            result = download(url, path, limit=limit)
            path.unlink()
            if digest is None:
                digest = result.sha256
            if digest != result.sha256 or result.size == 0:
                raise ValueError("Contenu vide ou différent, mesure invalide.")
            print(f"Plafond {limit:2d}   Pic {result.peak:2d}   {result.seconds:.3f} s"
                  f"   {result.mbps:.3f} Mbit/s   {result.fallback}", file=sys.stderr)
            results.append(dict(plafond=limit, pic=result.peak, secondes=result.seconds,
                                mbits_s=result.mbps, repli=result.fallback))
    rates = {n: statistics.mean(r["mbits_s"] for r in results if r["plafond"] == n)
             for n in sorted(set(limits))}
    return dict(octets=result.size, sha256=digest, mesures=results, moyennes_mbits_s=rates,
                facteurs={n: rate / rates[1] for n, rate in rates.items()})


def local():
    cases = {}
    with LocalServer(("127.0.0.1", 0), Source) as server, patch.dict(
            os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1"):
        server.data = memoryview(random.Random(42).randbytes(48 * MIO))
        digest = hashlib.sha256(server.data).hexdigest()
        server.shared = Pacer()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for case in ("par_connexion", "partage"):
                print(f"Simulation locale — {case}", file=sys.stderr)
                url = f"http://127.0.0.1:{server.server_port}/{case}"
                cases[case] = measure(url, (1, 4, 16), digest)
        finally:
            server.shutdown()
            thread.join()
    return dict(limite_octets_s=RATE, simulations=cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--internet", action="store_true",
                        help="remplacer le test local par quatre transferts SQLite (environ 11 Mio)")
    args = parser.parse_args()
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    if args.internet:
        report = dict(source=SQLITE, internet=measure(SQLITE, (1, 16, 16, 1)))
    else:
        report = local()
    print(json.dumps(dict(debut=stamp, **report), ensure_ascii=False, indent=2))
