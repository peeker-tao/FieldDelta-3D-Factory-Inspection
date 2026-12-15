from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from app import main


class CacheModeContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.original_db_path = main.DB_PATH
        cls.original_evidence_dir = main.EVIDENCE_DIR
        main.DB_PATH = Path(cls.temp_dir.name) / "cache-mode-test.sqlite3"
        main.EVIDENCE_DIR = Path(cls.temp_dir.name) / "evidence"
        main.EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
        main.initialize_db()
        cls.manifest = main.scene()
        if cls.manifest.get("demo"):
            raise unittest.SkipTest("需要真实米制场景缓存才能运行缓存模式测试")
        sample = cls.manifest.get("two_view_sample") or {}
        cls.sample_frames = (
            int(sample.get("frame_a", 0)),
            int(sample.get("frame_b", 1)),
        )
        cls.pixel_a = list(sample.get("pixel_a", [455, 359]))
        cls.pixel_b = list(sample.get("pixel_b", [250, 330]))

    @classmethod
    def tearDownClass(cls) -> None:
        main.DB_PATH = cls.original_db_path
        main.EVIDENCE_DIR = cls.original_evidence_dir
        cls.temp_dir.cleanup()

    def test_health_reports_active_scene_id(self) -> None:
        payload = main.health()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["scene_id"], self.manifest.get("scene_id"))
        self.assertTrue(payload["scene_id"])

    def test_unknown_api_returns_json_404(self) -> None:
        with self.assertRaises(main.HTTPException) as error:
            main.api_not_found("does-not-exist")
        self.assertEqual(error.exception.status_code, 404)
        self.assertIn("接口不存在", str(error.exception.detail))

    def test_spa_fallback_serves_index_for_frontend_routes(self) -> None:
        if not (ROOT / "frontend" / "dist" / "index.html").is_file():
            self.skipTest("frontend/dist 尚未构建")
        response = main.static_assets("inspections")
        self.assertTrue(
            str(response.path).replace("\\", "/").endswith("frontend/dist/index.html")
        )

    def test_spa_fallback_does_not_swallow_missing_data_assets(self) -> None:
        with self.assertRaises(main.HTTPException) as error:
            main.static_assets("data/scenes/not-a-file.ply")
        self.assertEqual(error.exception.status_code, 404)

    def test_two_view_idempotent_retry_reuses_record(self) -> None:
        payload = dict(
            frame_a=self.sample_frames[0],
            pixel_a_x=self.pixel_a[0],
            pixel_a_y=self.pixel_a[1],
            frame_b=self.sample_frames[1],
            pixel_b_x=self.pixel_b[0],
            pixel_b_y=self.pixel_b[1],
            device_id="IRIS-IDEMPOTENT-DUAL",
            anomaly_type="阀门双视角同部位",
            client_request_id="cache-mode-two-view-001",
        )
        first = main.inspect_two_view(main.TwoViewInspectionRequest(**payload))
        second = main.inspect_two_view(main.TwoViewInspectionRequest(**payload))
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(first["status"], "双视角一致")
        self.assertTrue(second["details"].get("idempotent_replay"))
        self.assertEqual(first["details"].get("layer"), "lidar")
        records = main.inspections()
        self.assertEqual(
            len([item for item in records if item["id"] == first["id"]]), 1
        )

    def test_keyframe_idempotent_retry_reuses_record(self) -> None:
        payload = dict(
            frame_index=self.sample_frames[0],
            pixel_x=self.pixel_a[0],
            pixel_y=self.pixel_a[1],
            device_id="IRIS-IDEMPOTENT-KEYFRAME",
            anomaly_type="阀门巡检点",
            confidence_threshold=1e9,
            client_request_id="cache-mode-keyframe-001",
        )
        first = main.inspect_keyframe(main.KeyframeInspectionRequest(**payload))
        second = main.inspect_keyframe(main.KeyframeInspectionRequest(**payload))
        self.assertEqual(first["id"], second["id"])
        self.assertTrue(second["details"].get("idempotent_replay"))
        self.assertEqual(first["details"].get("layer"), "vggt")
        self.assertEqual(
            first["details"]["geometry_source"].get("coordinate_space"), "vggt_scene"
        )
        records = main.inspections()
        self.assertEqual(
            len([item for item in records if item["id"] == first["id"]]), 1
        )


if __name__ == "__main__":
    unittest.main()
