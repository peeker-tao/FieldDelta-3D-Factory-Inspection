from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from app import main

SCENE_DIR = ROOT / "data" / "scenes" / "iris2-zoneA-valve"


class VggtCandidateExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.meta = json.loads(
            (SCENE_DIR / "vggt_candidates_meta.json").read_text(encoding="utf-8")
        )
        cls.blob = (SCENE_DIR / "vggt_candidates.bin").read_bytes()

    def array(self, name: str) -> np.ndarray:
        spec = next(item for item in self.meta["arrays"] if item["name"] == name)
        dtype = np.dtype(spec["dtype"])
        count = self.meta["count"] * int(spec["components"])
        offset = int(spec["offset"])
        end = offset + int(spec["bytes"])
        return np.frombuffer(self.blob[offset:end], dtype=dtype, count=count).reshape(
            -1, int(spec["components"]) if int(spec["components"]) > 1 else 1
        )

    def test_scene_manifest_declares_tunable_candidates(self) -> None:
        manifest = json.loads((SCENE_DIR / "scene.json").read_text(encoding="utf-8"))
        info = manifest.get("vggt_candidates")
        self.assertIsInstance(info, dict)
        self.assertTrue(info.get("enabled"))
        self.assertEqual(info.get("count"), self.meta["count"])
        self.assertEqual(
            Path(info["binary"]).as_posix(),
            "data/scenes/iris2-zoneA-valve/vggt_candidates.bin",
        )
        self.assertEqual(len(info.get("presets", [])), 3)
        self.assertFalse(manifest.get("demo"))

    def test_binary_layout_matches_meta(self) -> None:
        self.assertEqual(len(self.blob), int(self.meta["byte_length"]))
        total = self.meta["count"]
        offset = 0
        for spec in self.meta["arrays"]:
            self.assertEqual(int(spec["offset"]), offset)
            size = total * int(spec["components"]) * np.dtype(spec["dtype"]).itemsize
            self.assertEqual(int(spec["bytes"]), size)
            offset += size
        self.assertEqual(offset, len(self.blob))
        self.assertEqual(total, int(self.meta["count"]))
        frames = self.array("frames").ravel()
        self.assertGreaterEqual(int(frames.min()), 0)
        self.assertLessEqual(int(frames.max()), self.meta["frames"] - 1)
        xyz = self.array("xyz")
        self.assertTrue(np.all(np.isfinite(xyz)))
        confidence = self.array("confidence").ravel()
        self.assertTrue(np.all(np.isfinite(confidence)))

    def test_preset_counts_recompute_from_attributes(self) -> None:
        errs = self.array("errs").astype(np.uint16)
        density = self.array("density").ravel().astype(np.uint16)
        sentinel = int(self.meta["error_encoding"]["sentinel_unobservable"])
        scale = float(self.meta["error_encoding"]["scale"])
        observed = errs != sentinel

        # The exporter thresholds integer codes: round(tolerance * 65534).
        def support_for(tolerance: float) -> np.ndarray:
            tol_code = int(round(tolerance * scale))
            return observed & (errs <= tol_code)

        stats = {item["id"]: item for item in self.meta["preset_stats"]}
        total = self.meta["count"]

        complete = stats["complete"]
        complete_support = support_for(0.15)
        supported = int((complete_support.sum(axis=1) >= 1).sum())
        single = int((~observed.any(axis=1)).sum())
        conflict = int((observed.any(axis=1) & ~complete_support.any(axis=1)).sum())
        self.assertEqual(total, complete["visible"])
        self.assertEqual(supported, complete["supported"])
        self.assertEqual(single, complete["single_view"])
        self.assertEqual(conflict, complete["conflict"])
        self.assertEqual(supported + single + conflict, total)

        balanced = stats["balanced"]
        bal_support = support_for(0.05).sum(axis=1) >= 1
        bal_visible = int((bal_support & (density >= 20)).sum())
        self.assertEqual(bal_visible, balanced["visible"])
        self.assertEqual(bal_visible, balanced["supported"])
        self.assertEqual(bal_visible, 218901)

        denoise = stats["denoise"]
        den_support = support_for(0.03).sum(axis=1) >= 1
        den_visible = int((den_support & (density >= 60)).sum())
        self.assertEqual(den_visible, denoise["visible"])
        self.assertEqual(den_visible, 121244)

        # Presets must be monotonically stricter: denoise subset balanced subset complete.
        self.assertLess(den_visible, bal_visible)
        self.assertLess(bal_visible, complete["visible"])
        # Every candidate is reachable in complete; none are permanently dropped
        # beyond the already-excluded padding/invalid-depth pixels recorded at export.
        self.assertEqual(complete["isolated_dropped"], 0)

    def test_padding_and_invalid_depth_never_enter_candidates(self) -> None:
        # Export used the valid-depth mask after preprocessing padding was removed;
        # candidate count must equal the recorded valid-pixel total, not 4*518*518.
        self.assertEqual(self.meta["count"], 812224)
        self.assertLess(self.meta["count"], 4 * 518 * 518)
        xyz = self.array("xyz")
        self.assertTrue(np.all(np.isfinite(xyz)))
        # Sanity-check the display-coordinate bounding box matches meta.
        lo = np.array(self.meta["bbox_display_m"]["min"], dtype=np.float32)
        hi = np.array(self.meta["bbox_display_m"]["max"], dtype=np.float32)
        self.assertTrue(np.all(xyz.min(axis=0) >= lo - 1e-2))
        self.assertTrue(np.all(xyz.max(axis=0) <= hi + 1e-2))

    def test_candidate_path_rejects_outside_files(self) -> None:
        original_data_dir = main.DATA_DIR
        try:
            with self.assertRaises(main.HTTPException) as error:
                main._candidate_path({"binary": "backend/app/main.py"}, "binary")
            self.assertEqual(error.exception.status_code, 404)
        finally:
            main.DATA_DIR = original_data_dir


if __name__ == "__main__":
    unittest.main()
