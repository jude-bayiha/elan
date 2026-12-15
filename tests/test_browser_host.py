import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from elan_dl.browser_host import MIN_SIZE, MAX_SIZE, SIZE, serve
from elan_dl.firefox import ADDON_ID


def request(op, **kw):
    data = json.dumps(dict(id=17, op=op, **kw)).encode()
    out = io.BytesIO()
    serve(io.BytesIO(SIZE.pack(len(data)) + data), out)
    raw = out.getvalue()
    assert len(raw) == SIZE.unpack(raw[:4])[0] + 4
    return json.loads(raw[4:])["value"]


class HostTest(unittest.TestCase):
    def test_native_protocol_needs_only_the_standard_library(self):
        # A browser without the standalone downloader dependencies must
        # still be able to start, log, summarize and verify a range.
        mid = MIN_SIZE // 2
        headers = {"eTAG": '"abc"', "content-RANGE": f"bytes {mid}-{MIN_SIZE-1}/{MIN_SIZE}",
                   "CONTENT-length": str(mid)}
        part = dict(status=206, length=mid, headers=headers)
        args = dict(total=MIN_SIZE, etag='"abc"')
        requests = [dict(op="ping"), dict(op="journal", event={"type": "demarrage"}),
                    dict(op="plan", **args), dict(op="verify", results=[part], **args), dict(op="bilan")]
        packets = [json.dumps(dict(item, id=i)).encode() for i, item in enumerate(requests)]
        script = Path(__file__).parents[1] / "elan"
        with tempfile.TemporaryDirectory() as root:
            output = subprocess.check_output([sys.executable, "-S", script, "--hote-navigation"],
                input=b"".join(SIZE.pack(len(p)) + p for p in packets), env={"HOME": root})
        stream = io.BytesIO(output)
        replies = [json.loads(stream.read(SIZE.unpack(stream.read(4))[0])) for _ in packets]
        self.assertEqual([r["id"] for r in replies], list(range(len(requests))))
        self.assertEqual([r["value"] for r in replies[:2]], [True, True])
        self.assertEqual(replies[2]["value"][0]["start"], mid)
        self.assertIs(replies[3]["value"], True)
        self.assertEqual(replies[4]["value"]["lignes_ignorees"], 0)
        self.assertEqual(stream.read(), b"")
        headers["ETag"] = '"duplicate"'
        self.assertFalse(request("verify", results=[part], **args))

    def test_only_known_extension(self):
        manifest = json.loads((Path(__file__).parents[1] / "firefox/manifest.json").read_text())
        self.assertEqual(manifest["browser_specific_settings"]["gecko"]["id"], ADDON_ID)
        self.assertEqual(manifest["incognito"], "not_allowed")
        self.assertTrue(request("ping"))

    def test_invalid_version(self):
        for tag in (None, 'W/"1"', "123", '"bad\nvalue"', ""):
            self.assertFalse(request("plan", total=MIN_SIZE, etag=tag))

    def test_limits(self):
        for size in (MIN_SIZE-1, MAX_SIZE+1, -1, 2.0, "123"):
            self.assertFalse(request("plan", total=size, etag='"abc"'))
        for offset in (-1, True, 0.5, MIN_SIZE // 4 + 1):
            self.assertFalse(request("plan", total=MIN_SIZE, offset=offset, etag='"abc"'))

    def test_reserved_slots(self):
        kw = dict(total=MAX_SIZE, etag='"public"', offset=65536)
        for slots in (0, 3, True, 1.0, "1", None):
            self.assertFalse(request("plan", slots=slots, **kw))
        part, = request("plan", slots=1, **kw)
        start = (MAX_SIZE + kw["offset"]) // 2
        self.assertEqual(part["start"], start)
        length = MAX_SIZE - start
        results = [dict(status=206, length=length, headers={"Content-Length": str(length),
            "ETag": kw["etag"], "Content-Range": f"bytes {start}-{MAX_SIZE-1}/{MAX_SIZE}"})]
        self.assertTrue(request("verify", slots=1, results=results, **kw))
        self.assertFalse(request("verify", slots=2, results=results, **kw))

    def test_split_and_verify(self):
        for total, offset in ((MIN_SIZE, 0), (6 * 1024**2 - 1, 0), (6 * 1024**2, 0), (MAX_SIZE-1, 0), (MAX_SIZE, 0),
                              (MIN_SIZE, MIN_SIZE // 4), (MAX_SIZE-1, 65536)):
            tag = '"abc"'
            options = {"offset": offset} if offset else {}
            parts = request("plan", total=total, etag=tag, **options)
            self.assertEqual(len(parts), 2 if total >= 6 * 1024**2 else 1)
            cursor = offset + (total - offset) // (len(parts) + 1)
            results = []
            for part in parts:
                start, stop = part["start"], part["stop"]
                self.assertEqual(start, cursor)
                self.assertEqual(part["headers"], {"Range": f"bytes={start}-{stop-1}", "If-Range": tag})
                results.append({"length": stop-start, "status": 206, "headers": {
                    "Content-Length": str(stop-start), "ETag": tag,
                    "Content-Range": f"bytes {start}-{stop-1}/{total}"}})
                cursor = stop
            self.assertEqual(cursor, total)
            def verify():
                return request("verify", total=total, etag=tag, results=results, **options)
            self.assertTrue(verify())
            if offset:
                self.assertFalse(request("verify", total=total, etag=tag, results=results))
            results[0]["headers"]["ETag"] = '"different"'
            self.assertFalse(verify())
            results[0]["headers"]["ETag"] = tag
            results[0]["status"] = 200
            self.assertFalse(verify())
            results[0]["status"] = 206
            results[0]["headers"]["Content-Range"] = "bytes 0-55/56"
            self.assertFalse(verify())

    def test_truncated_and_large_requests(self):
        for payload in (b"", SIZE.pack(10)+b"{}", SIZE.pack(20000), b"abcdefg"):
            out = io.BytesIO()
            serve(io.BytesIO(payload), out)
            self.assertEqual(out.getvalue(), b"")
