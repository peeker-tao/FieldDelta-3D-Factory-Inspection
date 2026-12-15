from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from app import change_inspection as ci
from app import occupancy_inspection as oi

STATION = "toolbox-station-01"
BASELINE = "T0-baseline-A"
STATIC = "T1-static-A"
MOVED = "T2-moved-B"
OCCLUDED = "T3-occluded-B"
REMOVED = "T4-removed-A"
OUTSIDE = "T5-outside-C"
UNIT_MM = "T6-unit-mm"
BAD_REG = "T7-bad-registration"


class OccupancyConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "data")
        self.original_path = ci.REGISTRY_PATH
        copy = Path(self.temp.name) / "registry.json"
        shutil.copyfile(self.original_path, copy)
        ci.REGISTRY_PATH = copy

    def tearDown(self) -> None:
        ci.REGISTRY_PATH = self.original_path
        self.temp.cleanup()

    def test_default_config_is_disabled_and_zone_separate(self) -> None:
        station = ci.get_station(STATION)
        default = oi.default_occupancy_config(station)
        self.assertFalse(default["enabled"])
        self.assertIsNone(default["inspection_zone"])

    def test_admin_config_requires_reference_and_versions_thresholds(self) -> None:
        with self.assertRaises(ci.ChangeValidationError) as ctx:
            oi.update_station_config(
                STATION,
                {
                    "inspection_zone": {"min": [0.0, 0.0, 0.0], "max": [1.0, 1.0, 1.0]},
                    "registration_reference_rois": [],
                },
            )
        self.assertEqual(ctx.exception.code, "missing_registration_reference")
        zone = {"name": "测试检修区", "min": [0.0, 0.0, 0.0], "max": [1.0, 1.0, 1.0]}
        refs = [{"name": "地面参考", "min": [-1.5, 0.0, -1.2], "max": [1.5, 0.08, 1.2]}]
        updated = oi.update_station_config(
            STATION,
            {
                "inspection_zone": zone,
                "registration_reference_rois": refs,
                "capture_standpoints": [{"id": "S1", "description": "固定机位 1"}],
                "control_points": [
                    {
                        "id": "CP1",
                        "position_m": [-1.5, 0.02, -1.2],
                        "description": "地面点",
                    }
                ],
                "control_point_tolerance_m": 0.1,
                "thresholds": {"voxel_mm": 22, "tolerance_mm": 65, "min_voxels": 10},
            },
        )
        self.assertTrue(updated["enabled"])
        # Inspection zone must be excluded from the registration reference.
        self.assertTrue(
            any(
                box["min"] == zone["min"] and box["max"] == zone["max"]
                for box in updated["exclude_rois"]
            )
        )
        first_version = updated["active_thresholds"]["version_id"]
        self.assertEqual(updated["active_thresholds"]["voxel_mm"], 22.0)
        self.assertEqual(updated["active_thresholds"]["tolerance_mm"], 65.0)
        # Saving again with the same parameters keeps the version; changing creates a new one.
        same = oi.update_station_config(
            STATION,
            {"thresholds": {"voxel_mm": 22, "tolerance_mm": 65, "min_voxels": 10}},
        )
        self.assertEqual(same["active_thresholds"]["version_id"], first_version)
        changed = oi.update_station_config(
            STATION,
            {"thresholds": {"voxel_mm": 25, "tolerance_mm": 70, "min_voxels": 9}},
        )
        self.assertNotEqual(changed["active_thresholds"]["version_id"], first_version)
        history_ids = {item["version_id"] for item in changed["threshold_history"]}
        self.assertIn(first_version, history_ids)
        self.assertIn(changed["active_thresholds"]["version_id"], history_ids)

    def test_baseline_publish_requires_confirm_and_retains_versions(self) -> None:
        with self.assertRaises(ci.ChangeValidationError) as ctx:
            oi.publish_baseline(STATION, {"capture_id": STATIC, "confirm": False})
        self.assertEqual(ctx.exception.code, "baseline_confirm_required")
        first = oi.publish_baseline(
            STATION, {"capture_id": STATIC, "confirm": True, "note": "第一版空置基准"}
        )
        # Existing synthetic station already has BV-0001, so publishing appends BV-0002.
        versions = first["baseline_versions"]
        self.assertGreaterEqual(len(versions), 2)
        new_version = versions[-1]
        self.assertEqual(new_version["capture_id"], STATIC)
        self.assertTrue(new_version["confirmed_empty"])
        self.assertEqual(
            first["active_baseline_version"]["version_id"], new_version["version_id"]
        )
        # Old version retained and can be re-activated.
        old_version = versions[0]
        activated = oi.activate_baseline(STATION, old_version["version_id"])
        self.assertEqual(
            activated["active_baseline_version"]["version_id"],
            old_version["version_id"],
        )
        ids = {item["version_id"] for item in activated["baseline_versions"]}
        self.assertIn(new_version["version_id"], ids)

    def test_inspect_payload_uses_active_baseline_and_thresholds(self) -> None:
        payload = oi.build_inspect_payload(STATION, MOVED, overrides={"voxel_mm": 24})
        station = ci.get_station(STATION)
        occ = oi.occupancy_config(station)
        public = oi.station_occupancy_public(station)
        self.assertTrue(payload["occupancy_mode"])
        self.assertEqual(
            payload["baseline_capture_id"],
            public["active_baseline_version"]["capture_id"],
        )
        snapshot = payload["occupancy_snapshot"]
        self.assertEqual(
            snapshot["baseline_version"]["version_id"],
            public["active_baseline_version"]["version_id"],
        )
        self.assertEqual(snapshot["threshold_version"], occ["thresholds"]["version_id"])
        self.assertEqual(payload["voxel_mm"], 24.0)
        self.assertIsNotNone(snapshot["inspection_zone"])
        # Inspection zone must be in exclude_rois passed to the comparison.
        self.assertTrue(
            any(
                box["min"] == snapshot["inspection_zone"]["min"]
                and box["max"] == snapshot["inspection_zone"]["max"]
                for box in payload["exclude_rois"]
            )
        )
        # Same capture as baseline and cross-station captures are rejected.
        with self.assertRaises(ci.ChangeValidationError) as ctx:
            oi.build_inspect_payload(STATION, payload["baseline_capture_id"])
        self.assertEqual(ctx.exception.code, "same_capture")
        with self.assertRaises(ci.ChangeValidationError) as ctx:
            oi.build_inspect_payload(STATION, "iris2-T0-lidar")
        self.assertEqual(ctx.exception.code, "station_mismatch")


class SightlineAndCoverageTests(unittest.TestCase):
    CAMERA = {
        "id": "unit-cam",
        "position": [0.0, 0.0, 0.0],
        "look_at": [0.0, 0.0, 1.0],
        "hfov_deg": 70.0,
        "width": 640,
        "height": 480,
    }

    def _region(self, center=(0.0, 0.0, 2.0), half=0.1):
        lo = [center[i] - half for i in range(3)]
        hi = [center[i] + half for i in range(3)]
        return {
            "id": "R01",
            "kind": "added",
            "label": "候选",
            "center_m": list(center),
            "min_m": lo,
            "max_m": hi,
        }

    def test_sightline_unverified_without_depth_evidence(self) -> None:
        result = oi.classify_region_sightline(self._region(), None, [], [])
        self.assertEqual(result["status"], "unverified")
        self.assertTrue(result["pending_review"])
        self.assertIn("视线未验证", result["label"])
        self.assertIn("视线未验证", result["reasons"][0])

    def test_sightline_visible_when_surface_matches_depth(self) -> None:
        # Cloud plane at z = 2.0 covers the candidate surface.
        xs, ys = np.meshgrid(np.linspace(-0.3, 0.3, 25), np.linspace(-0.3, 0.3, 25))
        cloud = np.stack([xs.ravel(), ys.ravel(), np.full(xs.size, 2.0)], axis=1)
        maps = oi.build_depth_maps(cloud, [self.CAMERA])
        region_points = cloud[:10]
        result = oi.classify_region_sightline(self._region(), region_points, maps, [])
        self.assertEqual(result["status"], "visible")
        self.assertFalse(result["pending_review"])

    def test_sightline_foreground_occluded(self) -> None:
        # Foreground occluder at z = 1.0 lies in front of candidate at z = 2.0.
        xs, ys = np.meshgrid(np.linspace(-0.6, 0.6, 35), np.linspace(-0.6, 0.6, 35))
        foreground = np.stack([xs.ravel(), ys.ravel(), np.full(xs.size, 1.0)], axis=1)
        maps = oi.build_depth_maps(foreground, [self.CAMERA])
        region = self._region()
        result = oi.classify_region_sightline(region, None, maps, [])
        self.assertEqual(result["status"], "foreground_occluded")
        self.assertTrue(result["pending_review"])
        self.assertFalse(result["label"] != "前景遮挡")

    def test_sightline_insufficient_when_pixel_not_observed(self) -> None:
        # Cloud occupies another pixel inside the frame; candidate pixel has no depth sample.
        cloud = np.array([[0.2, 0.0, 0.5], [0.21, 0.0, 0.5], [0.19, 0.0, 0.5]])
        maps = oi.build_depth_maps(cloud, [self.CAMERA])
        result = oi.classify_region_sightline(self._region(), None, maps, [])
        self.assertEqual(result["status"], "insufficient")
        self.assertTrue(result["pending_review"])

    def test_coverage_marks_occluded_zone_unobserved_not_empty(self) -> None:
        zone = {"name": "检修区", "min": [0.0, 0.0, 0.5], "max": [0.5, 0.5, 1.0]}
        cloud = np.array([[0.1, 0.1, 1.5], [0.2, 0.2, 1.5], [0.3, 0.3, 1.5]])
        maps = oi.build_depth_maps(cloud, [self.CAMERA])
        occluded = [{"name": "遮挡区", "min": [0.0, 0.0, 0.5], "max": [0.5, 0.5, 1.0]}]
        covered = oi.analyze_zone_coverage(zone, maps, occluded, [])
        self.assertGreater(covered["unobserved_ratio"], 0.9)
        self.assertTrue(covered["unobserved_areas"])
        # No depth evidence at all: zone cannot be treated as empty.
        no_evidence = oi.analyze_zone_coverage(zone, [], [], [])
        self.assertEqual(no_evidence["observed_ratio"], 0.0)
        self.assertEqual(no_evidence["unobserved_ratio"], 1.0)
        self.assertFalse(no_evidence["has_depth_evidence"])
        self.assertTrue(no_evidence["unobserved_areas"])

    def test_control_points_check_detects_bad_scale_or_shift(self) -> None:
        cloud = np.array([[-1.5, 0.02, -1.2], [0.0, 1.8, -1.38]], dtype=np.float64)
        points = [
            {"id": "CP1", "position_m": [-1.5, 0.02, -1.2]},
            {"id": "CP2", "position_m": [0.0, 1.8, -1.38]},
        ]
        ok = oi.check_control_points(cloud, points, 0.08)
        self.assertTrue(ok["ok"])
        bad = oi.check_control_points(cloud + 0.5, points, 0.08)
        self.assertFalse(bad["ok"])
        self.assertGreater(bad["max_residual_m"], 0.1)


class OccupancyPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp = tempfile.TemporaryDirectory(dir=ROOT / "data")
        temp_root = Path(cls.temp.name)
        cls.temp_runs = temp_root / "runs"
        cls.temp_runs.mkdir(parents=True, exist_ok=True)
        cls.temp_evidence = temp_root / "evidence"
        cls.temp_evidence.mkdir(parents=True, exist_ok=True)
        cls._orig_runs = ci.RUNS_DIR
        cls._orig_evidence = ci.EVIDENCE_ROOT
        ci.RUNS_DIR = cls.temp_runs
        ci.EVIDENCE_ROOT = cls.temp_evidence

    @classmethod
    def tearDownClass(cls) -> None:
        ci.RUNS_DIR = cls._orig_runs
        ci.EVIDENCE_ROOT = cls._orig_evidence
        cls.temp.cleanup()

    def _run(
        self,
        capture_id: str,
        overrides: dict | None = None,
        snapshot_patch: dict | None = None,
    ):
        payload = oi.build_inspect_payload(STATION, capture_id, overrides=overrides)
        if snapshot_patch:
            payload["occupancy_snapshot"].update(snapshot_patch)
        return ci.analyze_pair(payload, ci.next_run_id())

    @classmethod
    def _active_versions(cls) -> tuple[str, str]:
        public = oi.station_occupancy_public(ci.get_station(STATION))
        return (
            public["active_baseline_version"]["version_id"],
            public["active_thresholds"]["version_id"],
        )

    def test_empty_static_round_reports_no_occupancy_within_observed_zone(self) -> None:
        result = self._run(STATIC)
        occ = result["occupancy"]
        self.assertEqual(occ["status"], oi.OCCUPANCY_STATUS_EMPTY)
        self.assertEqual(occ["occupancy_candidate_count"], 0)
        self.assertGreaterEqual(occ["observed_ratio"], 0.9)
        self.assertEqual(occ["unobserved_ratio"], 0.0)
        active_baseline, active_threshold = self._active_versions()
        self.assertEqual(occ["baseline_version_id"], active_baseline)
        self.assertEqual(occ["threshold_version"], active_threshold)
        self.assertTrue(occ["control_point_check"]["ok"])
        self.assertEqual(result["regions"], [])

    def test_occupied_inside_zone_is_candidate_with_visible_surface(self) -> None:
        result = self._run(MOVED)
        occ = result["occupancy"]
        self.assertEqual(occ["status"], oi.OCCUPANCY_STATUS_CANDIDATE)
        self.assertEqual(occ["occupancy_candidate_count"], 1)
        candidate = next(r for r in result["regions"] if r.get("occupancy_candidate"))
        self.assertEqual(candidate["zone_scope"], "in_zone")
        self.assertEqual(candidate["sightline"]["status"], "visible")
        self.assertFalse(candidate["pending_review"])
        self.assertFalse(occ["need_rescan"])
        # The removed position at A is outside the inspection zone and not an occupancy alert.
        removed = next(r for r in result["regions"] if r["kind"] == "removed")
        self.assertEqual(removed["zone_scope"], "outside_zone")
        self.assertFalse(removed["occupancy_candidate"])
        # Synthetic runs still carry the non-real-rescan warning text in summary.
        self.assertTrue(result["summary"]["synthetic"])

    def test_removal_round_recovers_empty_while_history_ids_remain_distinct(
        self,
    ) -> None:
        result = self._run(REMOVED)
        occ = result["occupancy"]
        self.assertEqual(occ["status"], oi.OCCUPANCY_STATUS_EMPTY)
        self.assertEqual(occ["occupancy_candidate_count"], 0)
        # Baseline version and threshold version still traceable on the run result.
        active_baseline, active_threshold = self._active_versions()
        self.assertEqual(occ["baseline_version_id"], active_baseline)
        self.assertEqual(occ["threshold_version"], active_threshold)

    def test_outside_zone_change_not_in_occupancy_alert_list(self) -> None:
        result = self._run(OUTSIDE)
        occ = result["occupancy"]
        self.assertEqual(occ["status"], oi.OCCUPANCY_STATUS_EMPTY)
        self.assertEqual(occ["occupancy_candidate_count"], 0)
        self.assertGreaterEqual(occ["outside_change_count"], 1)
        self.assertGreaterEqual(len(result["regions"]), 1)
        for region in result["regions"]:
            self.assertEqual(region["zone_scope"], "outside_zone")
            self.assertFalse(region["occupancy_candidate"])

    def test_occluded_round_reports_insufficient_observation_and_retake_areas(
        self,
    ) -> None:
        result = self._run(OCCLUDED)
        occ = result["occupancy"]
        self.assertEqual(occ["status"], oi.OCCUPANCY_STATUS_INSUFFICIENT)
        self.assertGreater(occ["unobserved_ratio"], oi.UNOBSERVED_RATIO_LIMIT)
        self.assertTrue(occ["unobserved_areas"])
        self.assertTrue(occ["need_retake"])
        self.assertFalse(occ["need_rescan"])
        # Candidates in unobserved parts cannot be confirmed as visible surfaces only.
        for region in result["regions"]:
            if region.get("occupancy_candidate"):
                self.assertTrue(region["pending_review"])
                self.assertEqual(region["recommended_review"], "需补拍")
                self.assertTrue(
                    region["sightline"]["partially_occluded"]
                    or region["sightline"]["status"] != "visible"
                )

    def test_unit_mismatch_raises_need_rescan_reason(self) -> None:
        payload = oi.build_inspect_payload(STATION, UNIT_MM)
        with self.assertRaises(ci.ChangeValidationError) as ctx:
            ci.analyze_pair(payload, ci.next_run_id())
        self.assertEqual(ctx.exception.stage, "数据单位检查")
        self.assertIn("单位", ctx.exception.message)
        self.assertIn("需重扫", ctx.exception.message)
        self.assertEqual(ctx.exception.code, "units_not_metric")

    def test_bad_registration_reports_failed_and_need_rescan(self) -> None:
        result = self._run(BAD_REG)
        occ = result["occupancy"]
        self.assertEqual(occ["status"], oi.OCCUPANCY_STATUS_REGISTRATION_FAILED)
        self.assertTrue(occ["need_rescan"])
        self.assertNotEqual(occ["registration"]["quality"], "ok")
        self.assertTrue(any("需重扫" in reason for reason in occ["reasons"]))
        # Any detected regions remain reviewable with pending/retake guidance.
        for region in result["regions"]:
            if region.get("occupancy_candidate"):
                self.assertTrue(region["pending_review"])
                self.assertEqual(region["recommended_review"], "需补拍")

    def test_control_point_failure_marks_registration_failed(self) -> None:
        far_points = [
            {"id": "CP-far", "position_m": [5.0, 5.0, 5.0], "description": "远点"}
        ]
        result = self._run(MOVED, snapshot_patch={"control_points": far_points})
        occ = result["occupancy"]
        self.assertEqual(occ["status"], oi.OCCUPANCY_STATUS_REGISTRATION_FAILED)
        self.assertTrue(occ["need_rescan"])
        self.assertFalse(occ["control_point_check"]["ok"])
        self.assertTrue(any("固定控制点" in reason for reason in occ["reasons"]))

    def test_occupancy_evidence_keeps_synthetic_watermark_and_report_fields(
        self,
    ) -> None:
        result = self._run(MOVED)
        report = json.loads((ROOT / result["report_path"]).read_text(encoding="utf-8"))
        self.assertTrue(report["occupancy_mode"])
        self.assertIsNotNone(report["occupancy"])
        self.assertEqual(report["occupancy"]["status"], oi.OCCUPANCY_STATUS_CANDIDATE)
        active_baseline, active_threshold = self._active_versions()
        self.assertEqual(report["occupancy"]["threshold_version"], active_threshold)
        self.assertEqual(report["occupancy"]["baseline_version_id"], active_baseline)
        candidate = next(
            item for item in report["candidates"] if item.get("occupancy_candidate")
        )
        self.assertEqual(candidate["sightline"]["status"], "visible")
        self.assertEqual(candidate["zone_scope"], "in_zone")
        evidence = candidate["evidence"]
        image_path = ROOT / evidence["rescan_image"]
        self.assertTrue(image_path.is_file())
        self.assertEqual(
            result["summary"]["occupancy_status"], oi.OCCUPANCY_STATUS_CANDIDATE
        )


if __name__ == "__main__":
    unittest.main()
