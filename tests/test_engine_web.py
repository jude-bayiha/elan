"""Offline tests of the public-page benchmark. Do not start a browser in CI."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).parents[1] / "engine/check_web.py"


def pair(number, stock, engine):
    shared = {"round": number, "page": "wikipedia", "match": True, "status": 200,
              "visible": True, "viewport": [1200, 600], "images": 2, "images_ok": 2,
              "load_ms": 1500}
    return [{**shared, "mode": "stock", "fcp_ms": stock},
            {**shared, "mode": "engine", "fcp_ms": engine, "engine": {"mode": "engine"}}]


class WebBenchmarkTest(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, SCRIPT, *args], text=True, capture_output=True,
                              timeout=8)

    def analyze(self, *batches):
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for index, batch in enumerate(batches):
                path = Path(folder) / f"{index}.jsonl"
                path.write_text("".join(json.dumps(row) + "\n" for row in batch))
                paths.append(path)
            return self.run_cli("--summarize", *paths)

    def test_pair_before_calculating_deltas_and_optional_metrics(self):
        a, b, c = pair(1, 300, 180), pair(2, 200, 210), pair(3, 100, 90)
        a[0]["lcp_ms"] = 410
        b[0]["lcp_ms"], b[1]["lcp_ms"] = 300, 400
        report = json.loads(self.analyze(a, b[::-1] + c).stdout)["pages"]["wikipedia"]
        self.assertEqual(report["pairs"], 3)
        self.assertEqual(report["fcp_ms"], {"stock": 200, "engine": 180, "paired_delta": -10,
                                           "faster": 2, "n": 3})
        self.assertEqual(report["lcp_ms"]["n"], 1)
        self.assertEqual(report["lcp_ms"]["stock"], 300)
        self.assertNotIn("image_end_ms", report)

    def test_invalid_visits_exclude_both_arms(self):
        rows = pair(0, 10, 20)[:1]
        for i, change in enumerate([{"visible": False}, {"match": False}, {"status": 403},
                                    {"viewport": [850, 600]}, {"engine": {}}, {"images_ok": 1},
                                    {"failure": "navigation-timeout"}, {"load_ms": None},
                                    {"fcp_ms": None}, {"setup": {"timeout_s": 60}}], start=1):
            trial = pair(i, 10, 20)
            trial[1].update(change)
            rows.extend(trial)
        summary = json.loads(self.analyze(rows).stdout)
        self.assertEqual(summary["pages"], {})
        self.assertEqual(len(summary["excluded"]), 11)

    def test_heading_is_measured_only_if_observed_in_both_browsers(self):
        first, second = pair(1, 200, 100), pair(2, 200, 100)
        for row in first + second:
            row.update(page="github", setup={"track_heading": True}, heading_dom_ms=600)
        first[0]["heading_view_ms"], first[1]["heading_view_ms"] = 900, 1100
        second[0]["heading_view_ms"], second[1]["heading_view_ms"] = 750, None
        report = json.loads(self.analyze(first + second).stdout)["pages"]["github"]
        self.assertEqual(report["fcp_ms"]["faster"], 2)
        self.assertEqual(report["heading_view_ms"]["n"], 1)
        self.assertEqual(report["heading_view_ms"]["paired_delta"], 200)
        for row in second:
            row["setup"] = {}
        self.assertIn("separately", self.analyze(first + second).stderr)

    def test_no_implicit_network_and_no_duplicate_visits(self):
        self.assertEqual(self.run_cli().returncode, 2)
        trial = pair(1, 100, 120)
        self.assertIn("Duplicate", self.analyze(trial, trial).stderr)
