"""Unit tests for `qe_ir.qe` (T05-04)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qe_ir.qe import compose


class ComposeTest(unittest.TestCase):
    def test_endpoints_and_midpoint(self) -> None:
        orig = {"red": 0.5, "sofa": 0.5}
        exp = {"sofa": 0.25, "couch": 0.75}

        self.assertEqual(compose(orig, exp, 1.0), orig)
        self.assertEqual(compose(orig, exp, 0.0), {"couch": 0.75, "sofa": 0.25})

        mid = compose(orig, exp, 0.5)
        self.assertAlmostEqual(mid["red"], 0.25)
        self.assertAlmostEqual(mid["sofa"], 0.375)
        self.assertAlmostEqual(mid["couch"], 0.375)
        self.assertAlmostEqual(sum(mid.values()), 1.0)

    def test_empty_boundaries(self) -> None:
        orig = {"red": 1.0}
        self.assertEqual(compose(orig, {}, 0.5), orig)
        self.assertEqual(compose({}, orig, 0.5), orig)
        self.assertEqual(compose({}, {}, 0.5), {})

    def test_rejects_invalid_lambda_and_negative_weights(self) -> None:
        with self.assertRaises(ValueError):
            compose({"a": 1.0}, {"b": 1.0}, -0.1)
        with self.assertRaises(ValueError):
            compose({"a": 1.0}, {"b": 1.0}, 1.1)
        with self.assertRaises(ValueError):
            compose({"a": -0.2}, {"b": 1.0}, 0.5)
        with self.assertRaises(ValueError):
            compose({"a": 1.0}, {"b": float("nan")}, 0.5)


if __name__ == "__main__":
    unittest.main()
