from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from app import main as app_main
from app.main import (
    GaugeRequest,
    ThermalRequest,
    detect_needle,
    initialize_db,
    inspect_gauge,
    inspect_thermal,
)
from scripts import generate_demo


class InspectionPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.original_db_path = app_main.DB_PATH
        cls.original_evidence_dir = app_main.EVIDENCE_DIR
        app_main.DB_PATH = Path(cls.temp_dir.name) / "test.sqlite3"
        app_main.EVIDENCE_DIR = Path(cls.temp_dir.name) / "evidence"
        app_main.EVIDENCE_DIR.mkdir()
        generate_demo.gauge_image(90, "gauge_normal.jpg")
        generate_demo.gauge_image(166, "gauge_out_of_range.jpg")
        generate_demo.thermal_image("thermal_hotspot.jpg")
        initialize_db()

    @classmethod
    def tearDownClass(cls) -> None:
        (ROOT / "data" / "demo" / "test_temperature.npy").unlink(missing_ok=True)
        (ROOT / "data" / "demo" / "test_temperature.jpg").unlink(missing_ok=True)
        (ROOT / "data" / "demo" / "test_temperature_normal.npy").unlink(missing_ok=True)
        (ROOT / "data" / "demo" / "test_temperature_normal.jpg").unlink(missing_ok=True)
        (ROOT / "data" / "demo" / "test_temperature_hot.npy").unlink(missing_ok=True)
        (ROOT / "data" / "demo" / "test_temperature_hot.jpg").unlink(missing_ok=True)
        app_main.DB_PATH = cls.original_db_path
        app_main.EVIDENCE_DIR = cls.original_evidence_dir
        cls.temp_dir.cleanup()

    def test_normal_gauge_within_configured_range(self) -> None:
        from app.main import read_image

        image = read_image("data/demo/gauge_normal.jpg")
        angle, _, status = detect_needle(image, [0, 0, 480, 480], [240, 240])
        self.assertEqual(status, "识别成功")
        self.assertIsNotNone(angle)
        self.assertTrue(35 <= angle <= 145, f"expected normal angle, got {angle}")

    def test_out_of_range_gauge_produces_alert(self) -> None:
        record = inspect_gauge(
            GaugeRequest(
                image_path="data/demo/gauge_out_of_range.jpg",
                device_id="G-201",
                roi=[0, 0, 480, 480],
                center=[240, 240],
                normal_angle_range=[35, 145],
                demo_mode=True,
            )
        )
        self.assertEqual(record["status"], "越界")
        self.assertEqual(record["device_id"], "G-201")
        self.assertIsNone(record["x"])
        self.assertTrue(record["evidence_path"].startswith("data/evidence/"))

    def test_pseudocolor_thermal_stays_unlocalized_and_without_temperature(
        self,
    ) -> None:
        record = inspect_thermal(
            ThermalRequest(
                image_path="data/demo/thermal_hotspot.jpg",
                device_id="P-101",
                demo_mode=True,
            )
        )
        self.assertEqual(record["status"], "疑似热点")
        self.assertIsNone(record["temperature"])
        self.assertIsNone(record["delta"])
        self.assertIsNone(record["x"])
        self.assertEqual(record["source"], "模拟样例")

    def test_demo_thermal_uses_simulated_temperature_matrix(self) -> None:
        record = app_main.run_demo_thermal()
        self.assertEqual(record["status"], "热点")
        self.assertGreaterEqual(record["delta"], 5.0)
        self.assertIsNotNone(record["temperature"])
        self.assertIsNotNone(record["reference_temperature"])
        self.assertIsNotNone(record["delta"])
        self.assertEqual(record["source"], "模拟样例")

    def test_temperature_matrix_reports_hotspot_delta(self) -> None:
        temperature = np.full((100, 100), 25.0, dtype=np.float32)
        temperature[40:60, 40:60] = 45.0
        matrix_path = ROOT / "data" / "demo" / "test_temperature_hot.npy"
        np.save(matrix_path, temperature)
        image_path = ROOT / "data" / "demo" / "test_temperature_hot.jpg"
        cv2.imwrite(str(image_path), np.zeros((100, 100, 3), dtype=np.uint8))
        record = inspect_thermal(
            ThermalRequest(
                image_path="data/demo/test_temperature_hot.jpg",
                temperature_matrix_path="data/demo/test_temperature_hot.npy",
                device_id="P-101",
                roi=[30, 30, 40, 40],
                demo_mode=True,
            )
        )
        self.assertEqual(record["status"], "热点")
        self.assertAlmostEqual(record["temperature"], 45.0)
        self.assertAlmostEqual(record["reference_temperature"], 25.0)
        self.assertAlmostEqual(record["delta"], 20.0)

    def test_normal_gauge_record_is_not_an_alert(self) -> None:
        app_main.reset_demo_records()
        before = {item["id"] for item in app_main.alerts()}
        record = inspect_gauge(
            GaugeRequest(
                image_path="data/demo/gauge_normal.jpg",
                device_id="G-201",
                roi=[0, 0, 480, 480],
                center=[240, 240],
                normal_angle_range=[35, 145],
                demo_mode=True,
            )
        )
        self.assertEqual(record["status"], "正常")
        self.assertEqual(record["anomaly_type"], "仪表状态")
        after = app_main.alerts()
        self.assertEqual({item["id"] for item in after}, before)

    def test_normal_thermal_matrix_does_not_create_alert(self) -> None:
        app_main.reset_demo_records()
        before = {item["id"] for item in app_main.alerts()}
        temperature = np.full((100, 100), 25.0, dtype=np.float32)
        matrix_path = ROOT / "data" / "demo" / "test_temperature_normal.npy"
        image_path = ROOT / "data" / "demo" / "test_temperature_normal.jpg"
        np.save(matrix_path, temperature)
        cv2.imwrite(str(image_path), np.zeros((100, 100, 3), dtype=np.uint8))
        record = inspect_thermal(
            ThermalRequest(
                image_path="data/demo/test_temperature_normal.jpg",
                temperature_matrix_path="data/demo/test_temperature_normal.npy",
                device_id="P-101",
                demo_mode=True,
            )
        )
        self.assertEqual(record["status"], "正常")
        self.assertEqual({item["id"] for item in app_main.alerts()}, before)

    def test_demo_records_can_be_reset_without_removing_uploaded_records(self) -> None:
        demo_record = inspect_gauge(
            GaugeRequest(
                image_path="data/demo/gauge_out_of_range.jpg",
                device_id="G-201",
                roi=[0, 0, 480, 480],
                center=[240, 240],
                demo_mode=True,
            )
        )
        uploaded_record = inspect_gauge(
            GaugeRequest(
                image_path="data/demo/gauge_out_of_range.jpg",
                device_id="G-201",
                roi=[0, 0, 480, 480],
                center=[240, 240],
                demo_mode=False,
            )
        )
        result = app_main.reset_demo_records()
        records = app_main.inspections()
        self.assertGreaterEqual(result["deleted"], 1)
        self.assertNotIn(demo_record["id"], {item["id"] for item in records})
        self.assertIn(uploaded_record["id"], {item["id"] for item in records})

    def test_paired_rgb_and_thermal_records_are_linked_to_same_device(self) -> None:
        result = app_main.inspect_paired(
            app_main.PairedInspectionRequest(
                rgb_image_path="data/demo/gauge_out_of_range.jpg",
                thermal_image_path="data/demo/thermal_hotspot.jpg",
                temperature_matrix_path="data/demo/thermal_temperature.npy",
                device_id="G-201",
                gauge_roi=[0, 0, 480, 480],
                gauge_center=[240, 240],
                demo_mode=True,
            )
        )
        self.assertEqual(result["rgb"]["device_id"], "G-201")
        self.assertEqual(result["thermal"]["device_id"], "G-201")
        self.assertEqual(
            result["rgb"]["details"]["paired_record_id"], result["thermal"]["id"]
        )
        self.assertEqual(
            result["thermal"]["details"]["paired_record_id"], result["rgb"]["id"]
        )

    def test_paired_thermal_preserves_source_image_and_detection_overlay(self) -> None:
        result = app_main.inspect_paired(
            app_main.PairedInspectionRequest(
                rgb_image_path="data/demo/gauge_out_of_range.jpg",
                thermal_image_path="data/demo/thermal_hotspot.jpg",
                temperature_matrix_path="data/demo/thermal_temperature.npy",
                device_id="G-201",
                gauge_roi=[0, 0, 480, 480],
                gauge_center=[240, 240],
                demo_mode=True,
            )
        )
        thermal = result["thermal"]
        self.assertNotEqual(
            thermal["evidence_path"], thermal["details"]["original_path"]
        )
        self.assertTrue(
            thermal["details"]["original_path"].startswith("data/evidence/")
        )
        self.assertTrue(
            thermal["details"]["source_original_path"].startswith("data/demo/")
        )


if __name__ == "__main__":
    unittest.main()
