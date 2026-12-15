from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from app import main


class TwoViewLocalizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.original_db_path = main.DB_PATH
        cls.original_evidence_dir = main.EVIDENCE_DIR
        main.DB_PATH = Path(cls.temp_dir.name) / "two-view-test.sqlite3"
        main.EVIDENCE_DIR = Path(cls.temp_dir.name) / "evidence"
        main.EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
        main.initialize_db()
        cls.manifest = main.scene()
        if cls.manifest.get("demo"):
            raise unittest.SkipTest("需要真实米制场景缓存才能运行双视角测试")
        cameras = cls.manifest.get("cameras") or []
        cls.stations = {cam.get("station"): i for i, cam in enumerate(cameras)}
        if not all(
            station in cls.stations
            for station in ("PANO_CHOP_1018", "PANO_CHOP_1019", "PANO_CHOP_1027")
        ):
            raise unittest.SkipTest("当前场景不是 1018/1019/1027 米制验收场景")
        cls.frame_1018 = cls.stations["PANO_CHOP_1018"]
        cls.frame_1019 = cls.stations["PANO_CHOP_1019"]
        cls.frame_1027 = cls.stations["PANO_CHOP_1027"]
        sample = cls.manifest.get("two_view_sample") or {}
        cls.sample_frame_a = int(sample.get("frame_a", cls.frame_1018))
        cls.sample_frame_b = int(sample.get("frame_b", cls.frame_1019))
        cls.sample_pixel_a = list(sample.get("pixel_a", [455, 359]))
        cls.sample_pixel_b = list(sample.get("pixel_b", [250, 330]))
        # Mismatch click: a fixed pixel on the same frame pair that lands on a
        # different physical part from the sample point.
        cls.mismatch_frame_a = int(sample.get("frame_b", cls.frame_1019))
        cls.mismatch_pixel_a = list(sample.get("pixel_b", [250, 330]))
        cls.mismatch_frame_b = int(sample.get("mismatch_frame_b", cls.frame_1027))
        cls.mismatch_pixel_b = list(sample.get("mismatch_pixel_b", [425, 430]))

    @classmethod
    def tearDownClass(cls) -> None:
        main.DB_PATH = cls.original_db_path
        main.EVIDENCE_DIR = cls.original_evidence_dir
        cls.temp_dir.cleanup()

    def test_same_part_fuses_and_keeps_independent_points(self) -> None:
        pa = self.sample_pixel_a
        pb = self.sample_pixel_b
        record = main.inspect_two_view(
            main.TwoViewInspectionRequest(
                frame_a=self.sample_frame_a,
                pixel_a_x=pa[0],
                pixel_a_y=pa[1],
                frame_b=self.sample_frame_b,
                pixel_b_x=pb[0],
                pixel_b_y=pb[1],
                device_id="IRIS-DUAL-TEST-A",
                anomaly_type="阀门双视角同部位",
                device_kind="阀门",
            )
        )
        self.assertEqual(record["status"], "双视角一致")
        self.assertIsNotNone(record["x"])
        self.assertTrue(str(record["evidence_path"]).startswith("data/evidence/"))
        self.assertTrue(
            (main.EVIDENCE_DIR / Path(record["evidence_path"]).name).is_file()
        )
        details = record["details"]
        self.assertEqual(details.get("layer"), "lidar")
        two_view = details["two_view"]
        self.assertTrue(two_view["hit_a"]["ok"])
        self.assertTrue(two_view["hit_b"]["ok"])
        self.assertLess(two_view["gap_mm"], 40.0)
        self.assertIsNotNone(two_view["hit_a"].get("point_iris_m"))
        self.assertIsNotNone(two_view["hit_b"].get("point_iris_m"))
        self.assertIsNotNone(two_view["fused"]["point_iris_m"])
        self.assertLessEqual(two_view["fused"]["snap_to_surface_mm"], 20.0)
        self.assertEqual(details["clicked_pixel_a"], [float(pa[0]), float(pa[1])])
        self.assertEqual(details["clicked_pixel_b"], [float(pb[0]), float(pb[1])])
        self.assertIn("IRIS 米制", details["coordinate_system"])
        self.assertTrue(details["geometry_source"]["vggt_baseline"])
        self.assertIn("vggt_baseline", details)
        check = main.get_inspection(record["id"])
        self.assertEqual(check["id"], record["id"])
        self.assertEqual(check["status"], "双视角一致")

    def test_mismatch_is_rejected_with_candidate_points_kept(self) -> None:
        pa = self.mismatch_pixel_a
        pb = self.mismatch_pixel_b
        record = main.inspect_two_view(
            main.TwoViewInspectionRequest(
                frame_a=self.mismatch_frame_a,
                pixel_a_x=pa[0],
                pixel_a_y=pa[1],
                frame_b=self.mismatch_frame_b,
                pixel_b_x=pb[0],
                pixel_b_y=pb[1],
                device_id="IRIS-DUAL-TEST-MISMATCH",
            )
        )
        self.assertEqual(record["status"], "双视角不一致")
        self.assertIsNone(record["x"])
        self.assertIsNone(record["y"])
        self.assertIsNone(record["z"])
        two_view = record["details"]["two_view"]
        self.assertFalse(two_view["passes"])
        self.assertTrue(two_view["hit_a"]["ok"])
        self.assertTrue(two_view["hit_b"]["ok"])
        self.assertGreater(two_view["gap_mm"], 40.0)
        self.assertIsNotNone(two_view["hit_a"]["point_iris_m"])
        self.assertIsNotNone(two_view["hit_b"]["point_iris_m"])
        self.assertIsNone(two_view["fused"])
        self.assertTrue(two_view["failures"])
        self.assertTrue(
            (main.EVIDENCE_DIR / Path(record["evidence_path"]).name).is_file()
        )

    def test_single_view_miss_reports_pending(self) -> None:
        pb = self.sample_pixel_b
        record = main.inspect_two_view(
            main.TwoViewInspectionRequest(
                frame_a=self.sample_frame_b,
                pixel_a_x=900,
                pixel_a_y=20,
                frame_b=self.sample_frame_a,
                pixel_b_x=pb[0],
                pixel_b_y=pb[1],
                device_id="IRIS-DUAL-TEST-PENDING",
            )
        )
        self.assertEqual(record["status"], "待定位")
        self.assertIsNone(record["x"])
        two_view = record["details"]["two_view"]
        self.assertFalse(two_view["hit_a"]["ok"])
        self.assertIn("视角A未命中", record["details"]["reason"])
        self.assertTrue(record["details"]["clicked_pixel_a"] == [900.0, 20.0])

    def test_threshold_override_can_reject_valid_sample(self) -> None:
        pa = self.sample_pixel_a
        pb = self.sample_pixel_b
        record = main.inspect_two_view(
            main.TwoViewInspectionRequest(
                frame_a=self.sample_frame_a,
                pixel_a_x=pa[0],
                pixel_a_y=pa[1],
                frame_b=self.sample_frame_b,
                pixel_b_x=pb[0],
                pixel_b_y=pb[1],
                thresholds={"max_gap_mm": 0.01},
                device_id="IRIS-DUAL-TEST-THRESHOLD",
            )
        )
        self.assertEqual(record["status"], "双视角不一致")
        self.assertIn("落点间距", record["details"]["reason"])
        self.assertEqual(record["details"]["thresholds"]["max_gap_mm"], 0.01)

    def test_same_frame_and_out_of_range_are_rejected(self) -> None:
        pa = self.sample_pixel_a
        pb = self.sample_pixel_b
        with self.assertRaises(main.HTTPException) as same_error:
            main.inspect_two_view(
                main.TwoViewInspectionRequest(
                    frame_a=self.sample_frame_a,
                    pixel_a_x=100,
                    pixel_a_y=100,
                    frame_b=self.sample_frame_a,
                    pixel_b_x=200,
                    pixel_b_y=200,
                )
            )
        self.assertEqual(same_error.exception.status_code, 422)
        with self.assertRaises(main.HTTPException) as range_error:
            main.inspect_two_view(
                main.TwoViewInspectionRequest(
                    frame_a=self.sample_frame_a,
                    pixel_a_x=5000,
                    pixel_a_y=100,
                    frame_b=self.sample_frame_b,
                    pixel_b_x=pb[0],
                    pixel_b_y=pb[1],
                )
            )
        self.assertEqual(range_error.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
