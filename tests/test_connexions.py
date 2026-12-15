"""The configuration experiment keeps transfer content and ordering independent."""
from collections import Counter
from itertools import pairwise
import unittest

from . import mesure_connexions as experiment


class ConfigurationTest(unittest.TestCase):
    def test_each_limit_occupies_every_position_and_follows_every_other_limit(self):
        orders = experiment.ORDERS
        self.assertTrue(all(set(column) == {8, 9, 10, 12} for column in zip(*orders)))
        self.assertEqual(Counter(pair for order in orders for pair in pairwise(order)),
                         {(i, j): 1 for i in orders[0] for j in orders[0] if i != j})
        runs = list(experiment.schedule())
        for case in experiment.CASES:
            for limit in orders[0]:
                arms = [arm for name, _, cap, arm in runs if (case, limit) == (name, cap)]
                self.assertEqual(arms, ["plain", "active", "active", "plain"] * 2)

    def test_reject_different_content_and_incomplete_blocks(self):
        rows = [dict(case=c, group=g, limit=n, arm=a, requests=21, body_bytes=50000, decoded=20,
                     protocol="h2" if c == "h2" else "http/1.1", peak_images=8, selected_start_ms=10,
                     selected_ms=40, paint_ms=30, all_ms=90, ready_ms=40+g, both_ms=40+g)
                for c, g, n, a in experiment.schedule()]
        self.assertEqual(experiment.summarize(rows)["articlefar8"]["9"]["active"]["both_ms"], 42.5)
        with self.assertRaises(AssertionError):
            experiment.summarize(rows[1:])
        rows[-1]["body_bytes"] += 1
        with self.assertRaises(AssertionError):
            experiment.summarize(rows)
