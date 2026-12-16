from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from app import main


class EmbeddedDemoListingTests(unittest.TestCase):
    def test_embedded_listing_reports_expected_names(self) -> None:
        payload = main.motion_embedded()
        self.assertEqual(set(payload["available"]), set(main.EMBEDDED_MOTION_DEMOS))
        self.assertEqual(set(payload["items"]), set(main.EMBEDDED_MOTION_DEMOS))
        for name, item in payload["items"].items():
            self.assertEqual(item["url"], f"/data/motion/{name}/index.html")
            self.assertIsInstance(item["available"], bool)
            if item["available"]:
                self.assertIsNotNone(item["size_mb"])
                self.assertGreater(item["size_mb"], 0)


if __name__ == "__main__":
    unittest.main()
