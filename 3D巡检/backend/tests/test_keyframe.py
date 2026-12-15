from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from app import main


class KeyframeInspectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.original_db_path = main.DB_PATH
        main.DB_PATH = Path(cls.temp_dir.name) / "keyframe-test.sqlite3"
        main.initialize_db()
        cls.manifest = main.scene()
        if cls.manifest.get("demo"):
            raise unittest.SkipTest("需要真实 VGGT 场景缓存才能运行关键帧测试")
        cache_ref = Path(str(cls.manifest["depth_cache"]))
        with np.load(ROOT / cache_ref, allow_pickle=False) as cache:
            cls.depth = np.asarray(cache["depth"][0])
            cls.confidence = np.asarray(cache["depth_confidence"][0])
        transforms_path = (
            ROOT / str(cls.manifest["scene_dir"]) / "pixel_transforms.json"
        )
        cls.transforms = json.loads(transforms_path.read_text(encoding="utf-8"))
        cls.preprocess = cls.transforms[0]["preprocess"]
        height, width = cls.depth.shape[:2]
        yy, xx = np.mgrid[0:height, 0:width]
        valid = (
            np.isfinite(cls.depth)
            & (cls.depth > 0)
            & np.isfinite(cls.confidence)
            & (cls.confidence >= 1.0)
        )
        center_distance = (xx - width / 2) ** 2 + (yy - height / 2) ** 2
        valid &= center_distance < (min(height, width) * 0.35) ** 2
        if not valid.any():
            raise unittest.SkipTest("深度缓存中没有适合测试的有效像素")
        candidates = np.argwhere(valid)
        # Pick the valid pixel nearest the image center.
        best = candidates[
            np.argmin(
                (candidates[:, 0] - height / 2) ** 2
                + (candidates[:, 1] - width / 2) ** 2
            )
        ]
        cls.depth_y, cls.depth_x = int(best[0]), int(best[1])

    @classmethod
    def tearDownClass(cls) -> None:
        main.DB_PATH = cls.original_db_path
        cls.temp_dir.cleanup()

    def _original_pixel(self) -> tuple[int, int]:
        scale_x = float(self.preprocess.get("scale_x", 1.0))
        scale_y = float(self.preprocess.get("scale_y", 1.0))
        pad_left = int(self.preprocess.get("pad_left", 0))
        pad_top = int(self.preprocess.get("pad_top", 0))
        x = int(round((self.depth_x - pad_left) / scale_x))
        y = int(round((self.depth_y - pad_top) / scale_y))
        return x, y

    def test_keyframe_click_creates_localized_3d_record(self) -> None:
        pixel_x, pixel_y = self._original_pixel()
        record = main.inspect_keyframe(
            main.KeyframeInspectionRequest(
                frame_index=0,
                pixel_x=pixel_x,
                pixel_y=pixel_y,
                device_id="IRIS-A-阀门-TEST",
                anomaly_type="阀门巡检点",
                device_kind="阀门",
                confidence_threshold=1.0,
            )
        )
        self.assertEqual(record["status"], "已定位")
        self.assertIsNotNone(record["x"])
        self.assertIsNotNone(record["y"])
        self.assertIsNotNone(record["z"])
        details = record["details"]
        self.assertEqual(details["frame_index"], 0)
        self.assertEqual(details["clicked_pixel_image"], [pixel_x, pixel_y])
        self.assertEqual(details["clicked_pixel_depth"], [self.depth_x, self.depth_y])
        self.assertEqual(details["localization_status"], "已定位")
        self.assertTrue(str(record["evidence_path"]).startswith("data/scenes/"))
        fetched = main.get_inspection(record["id"])
        self.assertEqual(fetched["id"], record["id"])

    def test_keyframe_click_keeps_2d_position_when_depth_invalid(self) -> None:
        pixel_x, pixel_y = self._original_pixel()
        record = main.inspect_keyframe(
            main.KeyframeInspectionRequest(
                frame_index=0,
                pixel_x=pixel_x,
                pixel_y=pixel_y,
                device_id="IRIS-A-阀门-PENDING",
                anomaly_type="阀门巡检点",
                device_kind="阀门",
                confidence_threshold=1e9,
            )
        )
        self.assertEqual(record["status"], "待定位")
        self.assertIsNone(record["x"])
        self.assertIsNone(record["y"])
        self.assertIsNone(record["z"])
        details = record["details"]
        self.assertEqual(details["clicked_pixel_image"], [pixel_x, pixel_y])
        self.assertIn("待定位", details["localization"])
        self.assertEqual(details["localization_status"], "待定位")
        self.assertTrue((ROOT / record["evidence_path"]).is_file())
        self.assertEqual(record["source"], self.manifest.get("source"))

    def test_keyframe_click_rejects_pixel_outside_image(self) -> None:
        width = int(self.preprocess["original_width"])
        height = int(self.preprocess["original_height"])
        with self.assertRaises(main.HTTPException) as error:
            main.inspect_keyframe(
                main.KeyframeInspectionRequest(
                    frame_index=0,
                    pixel_x=width + 10,
                    pixel_y=max(0, height - 1),
                )
            )
        self.assertEqual(error.exception.status_code, 422)

    def test_reference_lidar_route_available(self) -> None:
        reference = self.manifest.get("reference_lidar")
        if not reference:
            self.skipTest("当前真实场景没有配置 LiDAR 参考")
        response = main.reference_lidar()
        self.assertTrue(Path(response.path).is_file())
        self.assertEqual(Path(response.path).name, "lidar_reference.ply")


if __name__ == "__main__":
    unittest.main()
