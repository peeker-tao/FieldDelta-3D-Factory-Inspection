from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from app import gear_monitor, main


class GearMonitorAnalysisTests(unittest.TestCase):
    """Behavioral tests on the programmatically generated synthetic bench samples.

    The samples are NOT real bench video; they exist to lock the software
    contract (events, unmeasurable windows, stop confirmation, reference
    alignment) before real recordings are substituted.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.videos = {video["id"]: video for video in gear_monitor.list_videos()}

    def analysis(self, video_id: str, reference: dict | None = None) -> dict:
        video = self.videos[video_id]
        path = (ROOT / video["file"]).resolve()
        self.assertTrue(path.is_file(), f"样例视频不存在：{path}")
        return gear_monitor.analyze_video(
            path,
            video["config"],
            reference=reference,
            synthetic_truth=video.get("synthetic_truth"),
        )

    def test_samples_are_declared_synthetic(self) -> None:
        for video_id in (
            "gear_normal_dip_recover",
            "gear_short_occlusion",
            "gear_visible_stop",
        ):
            self.assertIn(video_id, self.videos)
            video = self.videos[video_id]
            self.assertTrue(video.get("synthetic"))
            self.assertIn("合成", video.get("source", ""))
            self.assertTrue((ROOT / video["file"]).resolve().is_file())

    def test_normal_dip_recover_low_speed_event_and_recovery(self) -> None:
        result = self.analysis("gear_normal_dip_recover")
        types = [event["type"] for event in result["events"]]
        self.assertEqual(types, ["转速偏低"])
        event = result["events"][0]
        # Commanded dip is 4.0s -> 10.0s; alert must be after detection delay,
        # not instant on the first low sample.
        self.assertGreaterEqual(event["onset_time_s"], 4.0)
        self.assertLessEqual(event["onset_time_s"], 5.5)
        self.assertGreater(event["alert_time_s"], event["onset_time_s"])
        self.assertLessEqual(event["alert_time_s"], 7.0)
        self.assertTrue(event["recovered"])
        self.assertIsNotNone(event["end_time_s"])
        self.assertGreater(event["end_time_s"], 10.0)
        self.assertLess(event["measured_rpm_median"], 20.0)
        self.assertGreater(event["measured_rpm_median"], 8.0)

        statuses = {sample["status"] for sample in result["timeline"]}
        self.assertIn("转速偏低", statuses)
        self.assertIn("正常", statuses)
        # Unmeasurable is allowed only sparsely on the clean sample; a clean
        # sample must not spend meaningful time in "无法测量".
        timeline = result["timeline"]
        unavailable = sum(1 for sample in timeline if sample["status"] == "无法测量")
        self.assertLess(unavailable / max(len(timeline), 1), 0.12)

        self.assertFalse(result["accuracy"]["independent_reference_supplied"])
        self.assertIsNone(result["accuracy"]["reference_rpm_error"])

        selfcheck = result["synthetic_self_check"]
        self.assertIsNotNone(selfcheck)
        self.assertEqual(selfcheck["false_alarm_count"], 0)
        self.assertEqual(selfcheck["missed_alarm_count"], 0)
        matched = selfcheck["matched_windows"][0]
        self.assertLess(matched["detection_delay_s"], 2.0)
        self.assertLess(matched["recovery_delay_s"], 2.0)

    def test_short_occlusion_reports_unmeasurable_without_false_stop(self) -> None:
        result = self.analysis("gear_short_occlusion")
        self.assertEqual(result["events"], [])
        timeline = result["timeline"]
        statuses = [sample["status"] for sample in timeline]
        self.assertIn("无法测量", statuses)
        self.assertNotIn("停止", statuses)
        self.assertNotIn("确认中", statuses)

        # 4.0-6.2s marker occlusion must produce a long unmeasurable window.
        occluded = [
            sample
            for sample in timeline
            if 4.0 <= sample["t"] <= 6.2 and sample["status"] == "无法测量"
        ]
        self.assertGreaterEqual(len(occluded) / max(int(round(2.2 * 15)), 1), 0.6)
        self.assertGreaterEqual(result["summary"]["longest_unavailable_s"], 2.0)

        # 9.0-10.0s blur should also be flagged as unmeasurable, not stopped.
        blurred = [
            sample
            for sample in timeline
            if 9.0 <= sample["t"] <= 10.0 and sample["status"] == "无法测量"
        ]
        self.assertGreaterEqual(len(blurred), 6)

        # Normal segments must remain measured near 30 rpm.
        normal = [
            sample
            for sample in timeline
            if sample["status"] == "正常" and sample["rpm"] is not None
        ]
        self.assertGreater(len(normal), 80)
        self.assertAlmostEqual(
            np.median([sample["rpm"] for sample in normal]), 30.0, delta=3.0
        )

    def test_visible_stop_requires_visible_standstill(self) -> None:
        result = self.analysis("gear_visible_stop")
        self.assertEqual([event["type"] for event in result["events"]], ["停止"])
        event = result["events"][0]
        self.assertGreaterEqual(event["onset_time_s"], 5.0)
        self.assertLessEqual(event["alert_time_s"], 9.0)
        self.assertFalse(event["recovered"])
        self.assertIsNone(event["end_time_s"])

        # The first "停止" state cannot appear while the commanded speed is 30 rpm.
        stop_times = [
            sample["t"] for sample in result["timeline"] if sample["status"] == "停止"
        ]
        self.assertTrue(stop_times)
        self.assertGreater(min(stop_times), 5.0)
        stop_directions = {
            sample["direction"]
            for sample in result["timeline"]
            if sample["status"] == "停止"
        }
        self.assertEqual(stop_directions, {"静止"})
        # Since the marker stays visible, the stop must not be reported as unmeasurable.
        unavailable = [
            sample for sample in result["timeline"] if sample["status"] == "无法测量"
        ]
        self.assertLess(len(unavailable), 20)

    def test_reference_time_alignment_recovers_known_offset(self) -> None:
        video = self.videos["gear_normal_dip_recover"]
        points = video["synthetic_truth"]["control_points"]
        # Reference clock runs 0.40s late relative to video: at reference time
        # t_ref the encoder reports the commanded rpm at t_ref - 0.40.
        shift = 0.40
        ref_t = np.arange(-0.6, 16.2, 0.05)
        ref_rpm = [
            gear_monitor._command_rpm_at(float(t - shift), points) for t in ref_t
        ]
        reference = {
            "timestamps_s": [round(float(t), 3) for t in ref_t],
            "rpm": [round(float(v), 3) for v in ref_rpm],
            "label": "单元测试：平移 0.40s 的指令曲线（非独立传感器）",
        }
        result = self.analysis("gear_normal_dip_recover", reference=reference)
        self.assertTrue(result["accuracy"]["independent_reference_supplied"])
        ref = result["reference"]
        self.assertIsNotNone(ref)
        self.assertIsNotNone(ref["offset_s"])
        self.assertAlmostEqual(ref["offset_s"], shift, delta=0.15)
        self.assertIsNotNone(result["accuracy"]["reference_rpm_error"])
        metrics = result["accuracy"]["reference_rpm_error"]
        self.assertLess(metrics["mae_rpm"], 4.0)
        self.assertIn("非独立传感器", ref["source_label"])

    def test_parse_reference_csv(self) -> None:
        parsed = gear_monitor.parse_reference_csv(
            "time_s,rpm\n0,30\n0.5,30\n1.0,14\n1.5,14\n", label="encoder.csv"
        )
        self.assertEqual(parsed["timestamps_s"], [0.0, 0.5, 1.0, 1.5])
        self.assertEqual(parsed["rpm"], [30.0, 30.0, 14.0, 14.0])
        self.assertEqual(parsed["label"], "encoder.csv")
        with self.assertRaises(ValueError):
            gear_monitor.parse_reference_csv("time_s,rpm\n0,30\n")


class GearRunPersistenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original_db = main.DB_PATH
        self.temp_dir = tempfile.TemporaryDirectory(dir=ROOT / "data")
        main.DB_PATH = Path(self.temp_dir.name) / "test_gear.sqlite3"
        main.initialize_db()

    def tearDown(self) -> None:
        main.DB_PATH = self.original_db
        self.temp_dir.cleanup()

    def test_create_run_is_idempotent_and_links_inspection_record(self) -> None:
        request = main.GearRunRequest(
            video_id="gear_normal_dip_recover",
            device_id="GEAR-BENCH-01",
            client_request_id="unit-test-key-0001",
        )
        first = main.gear_create_run(request)
        second = main.gear_create_run(request)
        self.assertEqual(first["id"], second["id"])
        self.assertTrue(second.get("idempotent_replay"))
        self.assertEqual(len(first["events"]), 1)

        with sqlite3.connect(main.DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            runs = conn.execute("SELECT * FROM gear_runs").fetchall()
            records = conn.execute("SELECT * FROM inspections").fetchall()
        conn.close()
        self.assertEqual(len(runs), 1)
        self.assertEqual(len(records), 1)
        record = records[0]
        details = json.loads(record["details"])
        self.assertEqual(details["layer"], "gear")
        self.assertEqual(details["scene_id"], "gear-bench-01")
        gear = details["gear"]
        self.assertEqual(gear["run_id"], first["id"])
        self.assertEqual(gear["alert_type"], "转速偏低")
        self.assertEqual(record["device_id"], "GEAR-BENCH-01")
        self.assertEqual(record["status"], "转速偏低")
        self.assertIsNotNone(record["x"])
        self.assertTrue(gear["evidence"]["frames"])
        for frame in gear["evidence"]["frames"]:
            self.assertFalse(frame["path"].startswith("/"))
            self.assertTrue((ROOT / frame["path"]).resolve().is_file(), frame["path"])
        self.assertIn("video_synthetic", gear)
        self.assertTrue(gear["video_synthetic"])

        # Detail round trip keeps the same record ids.
        detail = main.gear_run_detail(first["id"])
        self.assertEqual(detail["event_record_ids"], [record["id"]])
        self.assertEqual(detail["events"][0]["record_id"], record["id"])

    def test_short_occlusion_run_creates_no_false_event_record(self) -> None:
        request = main.GearRunRequest(
            video_id="gear_short_occlusion",
            device_id="GEAR-BENCH-01",
            client_request_id="unit-test-key-0002",
        )
        run = main.gear_create_run(request)
        self.assertEqual(run["events"], [])
        with sqlite3.connect(main.DB_PATH) as conn:
            count = conn.execute("SELECT COUNT(*) FROM inspections").fetchone()[0]
        conn.close()
        self.assertEqual(count, 0)
        self.assertGreater(run["summary"]["unavailable_time_s"], 4.0)
        self.assertEqual(run["summary"]["event_count"], 0)
        self.assertGreater(run["summary"]["longest_unavailable_s"], 2.0)


if __name__ == "__main__":
    unittest.main()
