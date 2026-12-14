"""Tests autonomes sur un serveur éphémère, limité à la boucle locale."""
import hashlib
import os
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from requests.structures import CaseInsensitiveDict

from elan_dl.engine import (INITIAL, MAX_BLOCK, MAX_STREAMS, Cancelled, DownloadError,
                            Planner, _validator, download, filename)

ROOT = Path(__file__).resolve().parents[1]
DATA = (bytes(range(256)) * (INITIAL // 256)) * 14 + b"fin"
HASH = hashlib.sha256(DATA).hexdigest()
NEW = bytes(reversed(DATA))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def handle(self):
        try:
            super().handle()
        except ConnectionResetError:
            # Le client rejette immédiatement les plages incohérentes.
            pass

    def do_GET(self):
        requested = self.headers.get("Range")
        with self.server.lock:
            self.server.calls.append((self.path, requested, self.headers.get("If-Range")))
        mode = self.path[1:]
        content = DATA
        etag = '"abc"'
        if mode == "redirect":
            self.send_response(302)
            self.send_header("Location", "/parallel")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if mode == "small":
            content = DATA[:999]
        if mode == "empty":
            content = b""
        if mode in ("quota", "error"):
            self.send_error(429 if mode == "quota" else 404)
            return
        if requested and mode != "ignore":
            if mode == "empty":
                self.send_error(416)
                return
            start, last = map(int, requested[6:].split("-"))
            last = min(last, len(content) - 1)
            if mode == "changed" and start:
                etag, content = '"def"', NEW
            if mode == "no-range-later" and start:
                self.send_response(200)
            else:
                self.send_response(206)
                reported = start + 1 if mode == "wrong" and start else start
                self.send_header("Content-Range", f"bytes {reported}-{last}/{len(content)}")
                content = content[start:last+1]
        else:
            start = 0
            if mode == "changed":
                content = NEW
            self.send_response(200)
        if mode != "no-validator":
            self.send_header("ETag", etag)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        try:
            drop = (mode == "retry" and start == INITIAL) or (mode == "first-cut" and requested)
            if drop and not self.server.dropped:
                self.server.dropped = True
                self.wfile.write(content[:32768])
                self.close_connection = True
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            if mode == "parallel" and start:
                with self.server.lock:
                    self.server.active += 1
                    self.server.peak = max(self.server.active, self.server.peak)
                time.sleep(0.06 if start == INITIAL else 0.015)
                with self.server.lock:
                    self.server.active -= 1
            if mode == "limited":
                # Cette limite artificielle est indépendante pour chaque flux.
                for offset in range(0, len(content), 32 * 1024):
                    chunk = content[offset:offset + 32 * 1024]
                    time.sleep(len(chunk) / (1024 * 1024))
                    self.wfile.write(chunk)
                return
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError):
            pass


def server_for_test():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.lock = threading.Lock()
    server.calls = []
    server.dropped = False
    server.active = server.peak = 0
    return server


class TestDownload(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = server_for_test()
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}/"
        cls.env = patch.dict(os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
        cls.env.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.env.stop()

    def setUp(self):
        self.server.calls = []
        self.server.active = self.server.peak = 0
        self.server.dropped = False
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "fichier"

    def get(self, name, **kwargs):
        return download(self.base + name, self.path, **kwargs)

    def assert_clean(self):
        self.assertFalse(self.path.exists())
        self.assertFalse(list(self.path.parent.iterdir()))

    def test_parallel(self):
        result = self.get("parallel", limit=2)
        self.assertEqual(self.path.read_bytes(), DATA)
        self.assertEqual(result.sha256, HASH)
        self.assertEqual(result.size, len(DATA))
        self.assertEqual(self.server.peak, 2)
        self.assertEqual(result.peak, 2)
        self.assertFalse(result.fallback)
        self.assertTrue(all(tag == '"abc"' for _, _, tag in self.server.calls[1:]))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_one_connection(self):
        result = self.get("parallel", limit=1)
        self.assertEqual(self.server.calls, [("/parallel", None, None)])
        self.assertEqual(result.sha256, HASH)

    def test_limits_checked_before_request(self):
        for value in (0, MAX_STREAMS + 1, 2.5, True):
            with self.subTest(value=value), self.assertRaises(DownloadError):
                self.get("parallel", limit=value)
        self.assertFalse(self.server.calls)
        self.assert_clean()

    def test_experimental_fallback(self):
        result = self.get("changed", limit=16)
        self.assertTrue(result.fallback)
        self.assertEqual(result.peak, 2)
        self.assertEqual(self.path.read_bytes(), NEW)

    def test_server_ignoring_range_sends_once(self):
        result = self.get("ignore")
        self.assertEqual(len(self.server.calls), 1)
        self.assertTrue(result.fallback)
        self.assertEqual(result.sha256, HASH)

    def test_redirect(self):
        result = self.get("redirect", limit=2)
        self.assertEqual(result.sha256, HASH)
        self.assertEqual(self.server.calls[1][0], "/parallel")

    def test_validator_required(self):
        result = self.get("no-validator")
        self.assertEqual(result.peak, 1)
        self.assertTrue(result.fallback)
        self.assertEqual(result.sha256, HASH)

    def test_explicit_digest(self):
        result = self.get("no-validator", sha256=HASH.upper())
        self.assertGreater(result.peak, 1)
        self.assertEqual(result.sha256, HASH)

    def test_version_changed(self):
        result = self.get("changed")
        self.assertTrue(result.fallback)
        self.assertEqual(self.path.read_bytes(), NEW)

    def test_invalid_range_restarts(self):
        for mode in ("wrong", "no-range-later"):
            with self.subTest(mode=mode):
                result = self.get(mode)
                self.assertTrue(result.fallback)
                self.assertEqual(self.path.read_bytes(), DATA)
                self.path.unlink()

    def test_retry(self):
        result = self.get("retry")
        self.assertTrue(self.server.dropped)
        self.assertEqual(result.sha256, HASH)
        self.assertEqual(result.size, len(DATA))
        self.assertFalse(result.fallback)

    def test_rejected_hash(self):
        with self.assertRaises(DownloadError):
            self.get("parallel", sha256="0" * 64)
        self.assert_clean()

    def test_incomplete_first_segment(self):
        result = self.get("first-cut")
        self.assertTrue(result.fallback)
        self.assertEqual(result.sha256, HASH)
        self.assertEqual(len(self.server.calls), 2)

    def test_no_clobber(self):
        self.path.write_bytes("déjà présent".encode())
        with self.assertRaises(DownloadError):
            self.get("parallel")
        self.assertFalse(self.server.calls)
        self.assertEqual(self.path.read_text(), "déjà présent")

    def test_no_clobber_race(self):
        def create_file(progress):
            if progress.active == 0:
                self.path.write_text("Autre fichier")
        with self.assertRaises(FileExistsError):
            self.get("small", progress=create_file)
        self.assertEqual(self.path.read_text(), "Autre fichier")

    def test_cancel(self):
        cancel = threading.Event()
        def progress(p):
            if p.phase == "Téléchargement parallèle":
                cancel.set()
        with self.assertRaises(Cancelled):
            self.get("parallel", cancel=cancel, progress=progress)
        self.assert_clean()

    def test_empty_and_small(self):
        self.assertEqual(self.get("empty").size, 0)
        self.path.unlink()
        self.assertEqual(self.get("small").size, 999)
        self.assertEqual(self.path.read_bytes(), DATA[:999])

    def test_failure_cleanup(self):
        for name in ("error", "quota"):
            with self.assertRaises(DownloadError):
                self.get(name)
            self.assert_clean()

    def test_cli_benchmark(self):
        result = subprocess.run([ROOT / "elan", "--comparer", "-j", "16", self.base + "parallel"],
                                cwd=self.path.parent, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(HASH, result.stdout)
        self.assertIn("Facteur mesuré", result.stdout)
        self.assertIn("au plus 16 connexions", result.stdout)
        self.assert_clean()

    def test_gui(self):
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            self.skipTest("Aucune session graphique")
        try:
            from elan_dl.gui import Adw, Gio, GLib, Window
        except (ImportError, ValueError):
            self.skipTest("GTK ou libadwaita indisponible")
        app = Adw.Application(application_id="io.elan.Test", flags=Gio.ApplicationFlags.NON_UNIQUE)
        app.register()
        window = Window(app, self.base + "parallel", 3)
        self.addCleanup(window.close)
        self.assertEqual(window.limit.get_value(), 3)
        window.limit.set_value(16)
        self.assertEqual(window.limit.get_value(), 16)
        window.directory = self.path.parent
        window.main_button.emit("clicked")
        context = GLib.MainContext.default()
        deadline = time.monotonic() + 5
        while window.cancel is not None and time.monotonic() < deadline:
            context.iteration(False)
            time.sleep(0.005)
        self.assertIsNotNone(window.result, window.status.get_text())
        self.assertEqual(window.result.sha256, HASH)
        self.assertEqual(window.result.path.read_bytes(), DATA)
        self.assertEqual(window.bar.get_fraction(), 1)
        self.assertTrue(window.copy_button.get_visible())
        self.assertTrue(window.settings.get_sensitive())


class TestControls(unittest.TestCase):
    def test_fast_probe_reaches_selected_ceiling(self):
        for ceiling in (9, 12, 16):
            plan = Planner(ceiling, 2 * INITIAL)
            for count in (2, 4, 8, ceiling):
                self.assertEqual(plan.target, count)
                self.assertTrue(plan.probing)
                now = plan.since + 1
                for _ in range(count):
                    plan.finished(2 * INITIAL, now)
            self.assertEqual(plan.target, ceiling)
            self.assertFalse(plan.probing)

    def test_probe_stops_on_shared_capacity(self):
        plan = Planner(16, 2 * INITIAL)
        now = plan.since + 2
        plan.finished(2 * INITIAL, now)
        self.assertEqual(plan.target, 2)
        plan.finished(2 * INITIAL, now)
        self.assertFalse(plan.probing)
        for _ in range(8):
            self.assertEqual(plan.target, 1)
            self.assertEqual(plan.block, MAX_BLOCK)
            now += 32
            plan.finished(MAX_BLOCK, now)

    def test_probe_keeps_useful_concurrency(self):
        plan = Planner(16, 2 * INITIAL)
        for count, duration in ((2, 1), (4, 2)):
            self.assertEqual(plan.target, count)
            now = plan.since + duration
            for _ in range(count):
                plan.finished(2 * INITIAL, now)
        self.assertEqual(plan.target, 2)
        self.assertEqual(plan.limit, 2)
        self.assertFalse(plan.probing)

    def test_concurrency_policy(self):
        p = Planner(4, 100000)
        now = p.since
        for _ in range(4):
            p.finished(100000, now + 2)
        self.assertEqual(p.target, 4)
        for _ in range(8):
            p.finished(100000, now + 6)
        self.assertEqual(p.target, 2)
        self.assertLessEqual(p.block, 8 * 1024 * 1024)

    def test_filenames(self):
        self.assertEqual(filename("https://example.org/path/archive.zip?token=1"), "archive.zip")
        self.assertNotIn("/", filename("https://example.org/..%2Ftest"))
        self.assertEqual(filename("https://example.org/"), "telechargement")
        for url in ("file:///local", "ftp://host/path", "https://a:b@host/path", "https:/f"):
            with self.assertRaises(DownloadError):
                filename(url)

    def test_validators(self):
        headers = CaseInsensitiveDict({"Last-Modified": "Thu, 01 Jan 2026 00:00:00 GMT",
                                       "Date": "Thu, 01 Jan 2026 00:00:59 GMT"})
        self.assertIsNone(_validator(headers))
        headers["Date"] = "Thu, 01 Jan 2026 00:01:00 GMT"
        self.assertEqual(_validator(headers)[0], "Last-Modified")
        headers["ETag"] = 'W/"123"'
        self.assertIsNone(_validator(headers))
