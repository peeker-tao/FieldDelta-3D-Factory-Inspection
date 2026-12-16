from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from app import motion_demo as md


def _gear_case() -> dict:
    samples = [
        {
            "t": round(0.25 * i, 3),
            "rpm": -0.45,
            "rpm_smooth": -0.45,
            "angle_deg": -0.45 * 6 * i,
            "quality": 0.9,
            "motion_px": 3.0,
        }
        for i in range(1, 13)
    ]
    # i=1..2 : slow rotation (转速偏低 for tight deviation)
    for i in range(1, 3):
        samples[i - 1]["rpm_smooth"] = -0.2
        samples[i - 1]["rpm"] = -0.2
    # i=4..7 : rpm near zero (stop, lasts 1.0 s+)
    for i in range(4, 8):
        samples[i - 1]["rpm_smooth"] = -0.01
        samples[i - 1]["rpm"] = -0.01
    # i=9..12 : reversed direction (positive rpm) -> 反转
    for i in range(9, 13):
        samples[i - 1]["rpm_smooth"] = 0.5
        samples[i - 1]["rpm"] = 0.5
    return {
        "id": "gear-test",
        "kind": "gear_rotation",
        "title": "测试齿轮",
        "subtitle": "test",
        "defaults": {
            "target_rpm": -0.45,
            "deviation_ratio": 0.25,
            "stop_rpm_eps": 0.05,
            "deviation_duration_s": 0.5,
            "stop_duration_s": 0.5,
        },
        "analysis": {
            "samples": samples,
            "summary": {
                "rpm_median": -0.45,
                "direction": "逆时针（画面）",
                "total_rotation_deg": -30.0,
            },
        },
        "reconstruction": {
            "cloud_url": "/data/motion/cases/gear-test/cloud.ply",
            "cloud_keyframes": [
                {
                    "index": 0,
                    "t_s": 0.0,
                    "url": "/data/motion/cases/gear-test/cloud_kf00.ply",
                    "points": 100,
                },
                {
                    "index": 1,
                    "t_s": 2.0,
                    "url": "/data/motion/cases/gear-test/cloud_kf01.ply",
                    "points": 110,
                },
            ],
            "default_cloud_keyframe": 0,
            "input_signature": "abc123",
            "gear_cloud": {
                "available": True,
                "url": "/data/motion/cases/gear-test/cloud_gear.ply",
                "points": 45000,
                "reference_t_s": 1.0,
            },
            "scene_cloud": {
                "available": True,
                "url": "/data/motion/cases/gear-test/cloud_scene.ply",
                "points": 120000,
                "keyframes": 2,
            },
            "dynamic": {
                "mode": "gear_rotation",
                "available": True,
                "points": 45000,
                "reference_t_s": 1.0,
            },
        },
        "video": {
            "path": "data/motion/cases/gear-test/video.mp4",
            "url": "/data/motion/cases/gear-test/video.mp4",
        },
        "declarations": ["真实公开视频素材"],
        "evidence": [],
    }


def _object_case() -> dict:
    def obj(tid: int, cx: float, cy: float, area: int = 900, z: float = 1.0) -> dict:
        return {
            "track_id": tid,
            "bbox_px": [cx - 20, cy - 20, cx + 20, cy + 20],
            "centroid_px": [cx, cy],
            "area_px": area,
            "in_zone": 100 <= cx <= 500,
            "centroid_3d": [cx / 640 - 0.5, cy / 360 - 0.5, z],
        }

    samples = [
        {"t": 0.0, "motion_px": 0.5, "objects": []},
        {"t": 0.2, "motion_px": 4.0, "objects": [obj(1, 300, 180)]},
        {"t": 0.4, "motion_px": 5.0, "objects": [obj(1, 320, 182)]},
        {"t": 0.6, "motion_px": 5.0, "objects": []},
        {"t": 0.8, "motion_px": 6.0, "objects": [obj(1, 350, 185)]},
        {"t": 1.0, "motion_px": 1.0, "objects": [obj(2, 620, 60, area=100)]},
    ]
    return {
        "id": "object-test",
        "kind": "object_movement",
        "title": "测试物体",
        "subtitle": "test",
        "defaults": {
            "min_area_px": 200,
            "zone_mode": "centroid_in_zone",
            "event_label": "移动目标进入监测区",
        },
        "zone": {"name": "监测区", "rect_px": [100, 60, 500, 300]},
        "analysis": {
            "samples": samples,
            "summary": {"peak_motion_px": 6.0, "track_count": 2},
        },
        "reconstruction": {
            "cloud_url": "/data/motion/cases/object-test/cloud.ply",
            "scene_cloud": {
                "available": True,
                "url": "/data/motion/cases/object-test/cloud_scene.ply",
                "points": 80000,
                "keyframes": 2,
            },
            "dynamic": {
                "available": True,
                "mode": "object_movement",
                "buffer_url": "/data/motion/cases/object-test/dynamic.bin",
                "colors_url": "/data/motion/cases/object-test/dynamic_rgb.bin",
                "color_format": "rgb24",
                "total_points": 2400,
                "max_points_per_sample": 2600,
                "samples": [
                    {"t": 0.2, "offset": 0, "count": 900},
                    {"t": 0.4, "offset": 900, "count": 700},
                ],
            },
            "metric_calibration": {
                "available": True,
                "meters_per_unit": 0.5,
                "distance_m": 0.25,
            },
        },
        "video": {
            "path": "data/motion/cases/object-test/video.mp4",
            "url": "/data/motion/cases/object-test/video.mp4",
        },
        "declarations": ["真实公开视频素材"],
        "evidence": [],
    }


class MotionDemoTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        tmp = Path(self.temp.name)
        self.orig = (md.ROOT, md.MOTION_DIR, md.CASES_DIR, md.REGISTRY_PATH)
        md.ROOT = tmp
        md.MOTION_DIR = tmp / "data" / "motion"
        md.CASES_DIR = md.MOTION_DIR / "cases"
        md.REGISTRY_PATH = md.MOTION_DIR / "registry.json"
        md.CASES_DIR.mkdir(parents=True, exist_ok=True)
        gear = _gear_case()
        obj = _object_case()
        for case in (gear, obj):
            case_dir = md.CASES_DIR / case["id"]
            case_dir.mkdir(parents=True, exist_ok=True)
            (case_dir / "case.json").write_text(
                json.dumps(case, ensure_ascii=False), encoding="utf-8"
            )
        (md.CASES_DIR / "gear-test" / "video.mp4").write_bytes(b"fake-mp4")
        md.REGISTRY_PATH.write_text(
            json.dumps(
                {
                    "schema": 1,
                    "note": "test",
                    "scale_status": "相对尺度（VGGT 未标定）",
                    "cases": [
                        {
                            "id": "gear-test",
                            "kind": "gear_rotation",
                            "title": "测试齿轮",
                        },
                        {
                            "id": "object-test",
                            "kind": "object_movement",
                            "title": "测试物体",
                        },
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        md.ROOT, md.MOTION_DIR, md.CASES_DIR, md.REGISTRY_PATH = self.orig
        self.temp.cleanup()

    def test_list_cases_reads_registry(self) -> None:
        payload = md.case_public_list()
        self.assertTrue(payload["available"])
        self.assertEqual(payload["count"], 2)
        self.assertEqual(
            [c["id"] for c in payload["cases"]], ["gear-test", "object-test"]
        )

    def test_unknown_case_raises_404(self) -> None:
        with self.assertRaises(md.MotionDemoError) as ctx:
            md.public_case_detail("missing-case")
        self.assertEqual(ctx.exception.status, 404)

    def test_invalid_case_id_rejected(self) -> None:
        with self.assertRaises(md.MotionDemoError) as ctx:
            md.load_case("../registry")
        self.assertIn(ctx.exception.code, {"invalid_case_id", "case_not_found"})
        with self.assertRaises(md.MotionDemoError) as ctx2:
            md.load_case("bad id/../x")
        self.assertEqual(ctx2.exception.status, 400)

    def test_gear_evaluation_detects_stop_and_reverse(self) -> None:
        result = md.evaluate_by_id("gear-test")
        types = [e["type"] for e in result["events"]]
        self.assertIn("停止（可见静止）", types)
        self.assertIn("反转", types)
        self.assertNotIn("正常", types)
        self.assertIn("检出运动异常", result["summary"]["overall_status"])
        stop = next(e for e in result["events"] if e["type"] == "停止（可见静止）")
        self.assertGreaterEqual(stop["duration_s"], 0.5)
        # States line up with samples
        self.assertEqual(len(result["states"]), 12)

    def test_gear_params_change_evaluation(self) -> None:
        strict = md.evaluate_by_id(
            "gear-test",
            {"params": {"deviation_ratio": 0.01, "deviation_duration_s": 0.2}},
        )
        self.assertIn("转速偏低", [e["type"] for e in strict["events"]])
        loose = md.evaluate_by_id(
            "gear-test", {"params": {"deviation_ratio": 5.0, "stop_rpm_eps": 0.0}}
        )
        self.assertNotIn("转速偏低", [e["type"] for e in loose["events"]])
        self.assertNotIn("转速偏高", [e["type"] for e in loose["events"]])

    def test_gear_low_quality_not_reported_as_stop(self) -> None:
        case = md.load_case("gear-test")
        for s in case["analysis"]["samples"]:
            s["quality"] = 0.1
        result = md.evaluate(case)
        types = [e["type"] for e in result["events"]]
        self.assertIn("无法测量", types)
        self.assertNotIn("停止（可见静止）", types)
        self.assertEqual(result["summary"]["overall_status"], "部分时段无法测量")

    def test_object_evaluation_merges_gap_and_filters_small(self) -> None:
        result = md.evaluate_by_id("object-test")
        self.assertEqual(result["summary"]["event_count"], 1)
        ev = result["events"][0]
        self.assertEqual(ev["track_id"], 1)
        self.assertAlmostEqual(ev["start_s"], 0.2)
        self.assertAlmostEqual(ev["end_s"], 0.8)
        self.assertIsNotNone(ev["displacement_vggt_units"])
        self.assertGreaterEqual(len(ev["frames"]), 2)
        self.assertEqual(result["summary"]["max_objects_in_scope"], 1)

    def test_object_params_can_disable_zone_and_raise_min_area(self) -> None:
        wide = md.evaluate_by_id(
            "object-test",
            {"params": {"zone_enabled": False, "min_duration_s": 0, "min_area_px": 0}},
        )
        self.assertEqual(
            wide["summary"]["event_count"], 2
        )  # T2 (620,60) now counts too
        filtered = md.evaluate_by_id("object-test", {"params": {"min_area_px": 5000}})
        self.assertEqual(filtered["summary"]["event_count"], 0)
        self.assertEqual(filtered["summary"]["overall_status"], "未发现移动目标")

    def test_public_case_detail_includes_declarations_and_evaluation(self) -> None:
        detail = md.public_case_detail("gear-test")
        self.assertEqual(detail["kind"], "gear_rotation")
        self.assertTrue(detail["declarations"])
        self.assertIn("evaluation", detail)
        self.assertIn("相对尺度", detail["declarations_note"])
        self.assertEqual(
            detail["case_json_url"], "/data/motion/cases/gear-test/case.json"
        )

    def test_public_detail_exposes_per_keyframe_clouds(self) -> None:
        detail = md.public_case_detail("gear-test")
        rec = detail["reconstruction"]
        self.assertEqual(len(rec["cloud_keyframes"]), 2)
        self.assertEqual(
            rec["cloud_keyframes"][1]["url"],
            "/data/motion/cases/gear-test/cloud_kf01.ply",
        )
        self.assertEqual(rec["default_cloud_keyframe"], 0)
        self.assertEqual(rec["input_signature"], "abc123")

    def test_min_duration_applies_to_multi_sample_tracks(self):
        self.assertFalse(md.case_report("object-test", {"min_duration_s": 60})["events"])

    def test_insufficient_depth_does_not_claim_zero_motion(self):
        case = md.load_case("object-test")
        for s in case["analysis"]["samples"][1:]:
            for obj in s["objects"]:
                obj["centroid_3d"] = None
        events = md.evaluate_object(case, {"min_duration_s": 0})["events"]
        self.assertTrue(events)
        self.assertTrue(all(e["displacement_vggt_units"] is None for e in events))

    def test_mask_only_depth_cannot_establish_displacement(self):
        case = md.load_case("object-test")
        for sample in case["analysis"]["samples"]:
            for obj in sample["objects"]:
                obj["usable_for_displacement"] = False
        events = md.evaluate_object(case, {})["events"]
        self.assertTrue(events)
        for event in events:
            self.assertGreater(event["depth_frames"], 0)
            self.assertEqual(event["displacement_frames"], 0)
            self.assertIsNone(event["displacement_m"])
            self.assertIsNone(event["displacement_interval_s"])

    def test_report_and_metric_displacement(self) -> None:
        detail = md.public_case_detail("object-test")
        self.assertTrue(detail["reconstruction"]["metric_calibration"]["available"])
        events = detail["evaluation"]["events"]
        self.assertTrue(events)
        for ev in events:
            self.assertIsNotNone(ev.get("displacement_m"))
            if ev.get("displacement_vggt_units") is not None:
                self.assertAlmostEqual(
                    ev["displacement_m"],
                    round(ev["displacement_vggt_units"] * 0.5, 4),
                    places=3,
                )
        report = md.case_report("object-test")
        self.assertEqual(report["report_type"], "motion_inspection")
        self.assertEqual(report["case_id"], "object-test")
        self.assertTrue(report["events"])
        self.assertTrue(report["scale"]["metric_calibration"]["available"])
        self.assertNotIn("samples", report["reconstruction"]["dynamic"])

    def test_public_detail_exposes_scene_and_dynamic_clouds(self) -> None:
        gear = md.public_case_detail("gear-test")["reconstruction"]
        self.assertEqual(
            gear["scene_cloud"]["url"],
            "/data/motion/cases/gear-test/cloud_scene.ply",
        )
        self.assertEqual(
            gear["gear_cloud"]["url"],
            "/data/motion/cases/gear-test/cloud_gear.ply",
        )
        self.assertEqual(gear["dynamic"]["mode"], "gear_rotation")
        self.assertTrue(gear["dynamic"]["available"])
        obj = md.public_case_detail("object-test")["reconstruction"]
        self.assertEqual(
            obj["scene_cloud"]["url"],
            "/data/motion/cases/object-test/cloud_scene.ply",
        )
        self.assertEqual(
            obj["dynamic"]["buffer_url"],
            "/data/motion/cases/object-test/dynamic.bin",
        )
        self.assertEqual(len(obj["dynamic"]["samples"]), 2)
        self.assertEqual(obj["dynamic"]["total_points"], 2400)
        self.assertEqual(
            obj["dynamic"]["colors_url"],
            "/data/motion/cases/object-test/dynamic_rgb.bin",
        )
        self.assertGreaterEqual(obj["dynamic"]["max_points_per_sample"], 2000)

    def test_case_video_path_resolves_inside_motion_dir(self) -> None:
        case = md.load_case("gear-test")
        path = md.case_video_path(case)
        self.assertTrue(path.is_file())
        bad = {"video": {"path": "data/other/x.mp4"}}
        with self.assertRaises(md.MotionDemoError) as ctx:
            md.case_video_path(bad)
        self.assertEqual(ctx.exception.status, 404)

    def test_registry_missing_returns_empty_list(self) -> None:
        md.REGISTRY_PATH = md.MOTION_DIR / "missing.json"
        payload = md.case_public_list()
        self.assertFalse(payload["available"])
        self.assertEqual(payload["cases"], [])


if __name__ == "__main__":
    unittest.main()
