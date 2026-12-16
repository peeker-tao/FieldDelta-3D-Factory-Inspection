from __future__ import annotations

import json
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from app import change_inspection as ci
from app import main

STATION = "toolbox-station-01"
BASE = "T0-baseline-A"
STATIC = "T1-static-A"
MOVED = "T2-moved-B"
OCCLUDED = "T3-occluded-B"


def request_payload(rescan: str, **extra):
    payload = {
        "station_id": STATION,
        "baseline_capture_id": BASE,
        "rescan_capture_id": rescan,
    }
    payload.update(extra)
    return payload


class ChangeAnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.registry = json.loads(ci.REGISTRY_PATH.read_text(encoding="utf-8"))
        cls.station = next(
            item for item in cls.registry["stations"] if item["id"] == STATION
        )
        cls.temp = tempfile.TemporaryDirectory(dir=ROOT / "data")
        temp_root = Path(cls.temp.name)
        cls.temp_evidence = temp_root / "evidence"
        cls.temp_evidence.mkdir(parents=True, exist_ok=True)
        cls._original_runs = ci.RUNS_DIR
        cls._original_evidence = ci.EVIDENCE_ROOT
        ci.RUNS_DIR = temp_root / "runs"
        ci.RUNS_DIR.mkdir(parents=True, exist_ok=True)
        ci.EVIDENCE_ROOT = cls.temp_evidence

    @classmethod
    def tearDownClass(cls) -> None:
        ci.RUNS_DIR = cls._original_runs
        ci.EVIDENCE_ROOT = cls._original_evidence
        cls.temp.cleanup()

    def test_catalog_declares_synthetic_and_real_captures(self) -> None:
        catalog = ci.catalog()
        station_ids = {item["id"] for item in catalog["stations"]}
        self.assertIn(STATION, station_ids)
        self.assertIn("iris2-zoneA-valve", station_ids)
        captures = {item["id"]: item for item in catalog["captures"]}
        for capture_id in (BASE, STATIC, MOVED, OCCLUDED):
            capture = captures[capture_id]
            self.assertTrue(capture["synthetic"])
            self.assertIn("合成移位样例", capture["source"])
            self.assertIn("非实测复扫", capture["source"])
            self.assertTrue(capture["available"])
            self.assertEqual(capture["units"], "m")
            self.assertTrue(capture["coordinate_system"])
            self.assertTrue(capture["acquired_at"])
            self.assertTrue(capture["point_cloud"].startswith("data/changes/"))
            self.assertTrue(capture["photo_refs"])
        real = captures["iris2-T0-lidar"]
        self.assertFalse(real["synthetic"])
        self.assertIn("真实", real["source"])
        self.assertEqual(
            real["point_cloud"], "data/scenes/iris2-zoneA-valve/lidar_reference.ply"
        )
        real_station = next(
            item for item in catalog["stations"] if item["id"] == "iris2-zoneA-valve"
        )
        self.assertFalse(real_station["synthetic"])

    def test_precheck_reports_missing_items_without_touching_raw_data(self) -> None:
        # Same capture for both periods.
        result = ci.precheck(request_payload(BASE))
        self.assertFalse(result["ok"])
        codes = {item["code"] for item in result["issues"]}
        self.assertIn("same_capture", codes)
        # Unknown capture keeps raw files untouched.
        raw = (
            ROOT / "data/changes/stations/toolbox-station-01/T0_baseline_toolbox_A.ply"
        )
        before = raw.stat().st_size
        missing = ci.precheck(request_payload("not-exists"))
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["issues"][0]["code"], "capture_not_found")
        self.assertTrue(raw.is_file())
        self.assertEqual(raw.stat().st_size, before)
        # Station mismatch between a synthetic baseline and a real capture.
        mismatch = ci.precheck(
            {"baseline_capture_id": BASE, "rescan_capture_id": "iris2-T0-lidar"}
        )
        self.assertFalse(mismatch["ok"])
        self.assertIn("station_mismatch", {item["code"] for item in mismatch["issues"]})
        # ROI not covering the clouds.
        uncovered = ci.precheck(
            request_payload(STATIC, common_roi=[10, 10, 10, 11, 11, 11])
        )
        self.assertFalse(uncovered["ok"])
        uncovered_codes = {item["code"] for item in uncovered["issues"]}
        self.assertTrue(
            any(code.startswith("roi_not_covered") for code in uncovered_codes),
            uncovered_codes,
        )
        # Units mismatch reported explicitly (mutates a copy of the registry entry only).
        original = ci.load_registry

        def bad_registry():
            registry = original()
            for capture in registry["captures"]:
                if capture["id"] == STATIC:
                    capture["units"] = "mm"
            return registry

        ci.load_registry = bad_registry  # type: ignore[assignment]
        try:
            units = ci.precheck(request_payload(STATIC))
        finally:
            ci.load_registry = original  # type: ignore[assignment]
        self.assertFalse(units["ok"])
        self.assertIn("units_not_metric", {item["code"] for item in units["issues"]})

    def test_static_rescan_produces_no_false_candidate(self) -> None:
        pre = ci.precheck(request_payload(STATIC))
        self.assertTrue(pre["ok"], pre)
        self.assertTrue(pre["issues"] == [])
        warnings = {item["code"] for item in pre["warnings"]}
        self.assertIn("synthetic_test_data", warnings)
        registration = pre["resolved"]["registration"]
        self.assertEqual(registration["quality"], "ok")
        self.assertLess(registration["residuals"]["p90_m"], 0.03)
        self.assertEqual(registration["mode"], "pre_registered")
        self.assertTrue(
            any("重叠部分已剔除" in note for note in registration["note"].split("；"))
        )
        result = ci.analyze_pair(request_payload(STATIC), "TEST-STATIC")
        self.assertEqual(result["summary"]["added_count"], 0)
        self.assertEqual(result["summary"]["removed_count"], 0)
        self.assertEqual(result["regions"], [])
        report = json.loads((ROOT / result["report_path"]).read_text(encoding="utf-8"))
        self.assertEqual(report["noise_filter"]["exported_voxels"], 0)
        self.assertIn(b"element vertex 0\n", (ROOT / result["changes_ply_path"]).read_bytes())
        self.assertEqual(report["added_candidates"], [])
        self.assertEqual(report["removed_candidates"], [])
        self.assertEqual(report["voxel_mm"], 20.0)
        self.assertEqual(report["tolerance_mm"], 60.0)
        self.assertEqual(report["min_voxels"], 8)
        self.assertIn("limits", report)
        self.assertTrue((ROOT / result["changes_ply_path"]).is_file())
        self.assertTrue((ROOT / result["preview_path"]).is_file())

    def test_moved_toolbox_locates_old_and_new_area(self) -> None:
        result = ci.analyze_pair(request_payload(MOVED), "TEST-MOVED")
        summary = result["summary"]
        self.assertEqual(summary["added_count"], 1)
        self.assertEqual(summary["removed_count"], 1)
        self.assertEqual(summary["pending_count"], 0)
        expected = sum(r["voxel_count"] for r in result["regions"])
        cloud, _ = ci.load_ply(ROOT / result["changes_ply_path"])
        self.assertEqual(len(cloud), expected)
        self.assertEqual(expected, summary["added_points"] + summary["removed_points"])
        truth_a = np.asarray(self.station["truth"]["toolbox_a_center_m"])
        truth_b = np.asarray(self.station["truth"]["toolbox_b_center_m"])
        added = next(item for item in result["regions"] if item["kind"] == "added")
        removed = next(item for item in result["regions"] if item["kind"] == "removed")
        self.assertLess(
            float(np.linalg.norm(np.asarray(added["center_m"]) - truth_b)), 0.15
        )
        self.assertLess(
            float(np.linalg.norm(np.asarray(removed["center_m"]) - truth_a)), 0.15
        )
        # Unique ids, bbox, params and review status are mandatory per region.
        ids = {item["id"] for item in result["regions"]}
        self.assertEqual(len(ids), 2)
        for region in result["regions"]:
            for key in (
                "id",
                "kind",
                "label",
                "center_m",
                "min_m",
                "max_m",
                "voxel_count",
                "params",
                "review_status",
            ):
                self.assertIn(key, region)
            self.assertEqual(region["review_status"], "待复核")
            self.assertFalse(region["pending_review"])
            self.assertIsNotNone(region["evidence"])
            for name in ("baseline_image", "rescan_image", "overlay_image"):
                path = ROOT / region["evidence"][name]
                self.assertTrue(path.is_file(), path)
                self.assertEqual(path.parent, ci.EVIDENCE_ROOT / "TEST-MOVED")
                self.assertGreater(path.stat().st_size, 1000)
            self.assertTrue(region["evidence"]["photos_baseline"])
            self.assertTrue(region["evidence"]["photos_rescan"])
        registration = result["registration"]
        self.assertEqual(registration["quality"], "ok")
        self.assertLess(registration["residuals"]["p90_m"], 0.03)
        self.assertEqual(
            registration["transform"]["rotation"],
            [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
        )
        self.assertEqual(registration["transform"]["translation"], [0.0, 0.0, 0.0])
        self.assertIn(
            "地面固定参考区", [item["name"] for item in registration["reference_rois"]]
        )
        self.assertIn("工具箱可能变化区域", registration["excluded_rois"][0]["name"])
        report = json.loads((ROOT / result["report_path"]).read_text(encoding="utf-8"))
        self.assertEqual(len(report["added_candidates"]), 1)
        self.assertEqual(len(report["removed_candidates"]), 1)
        self.assertEqual(report["roi_m"], result["common_roi"])
        self.assertEqual(report["added_candidates"][0]["center_m"], added["center_m"])
        self.assertEqual(len(report["added_candidates"][0]["params"]), 3)
        self.assertEqual(report["added_candidates"][0]["review_status"], "待复核")
        changes_ply = ROOT / result["changes_ply_path"]
        self.assertGreater(changes_ply.stat().st_size, 1000)
        self.assertIn(b"orange-red added candidate", changes_ply.read_bytes()[:400])

    def test_occluded_rescan_marks_blind_region_pending(self) -> None:
        result = ci.analyze_pair(request_payload(OCCLUDED), "TEST-OCCLUDED")
        self.assertEqual(result["summary"]["movement_hints"], [])
        self.assertEqual(result["summary"]["added_count"], 1)
        self.assertEqual(result["summary"]["removed_count"], 1)
        self.assertEqual(result["summary"]["pending_count"], 1)
        added = next(item for item in result["regions"] if item["kind"] == "added")
        removed = next(item for item in result["regions"] if item["kind"] == "removed")
        self.assertTrue(added["pending_review"])
        self.assertIn("遮挡", added["pending_reason"])
        self.assertIn("遮挡", added["visibility"]["status"] + added["pending_reason"])
        self.assertFalse(removed["pending_review"])
        self.assertTrue(removed["visibility"]["reasons"] == [])

    def test_ambiguous_identical_shapes_get_no_automatic_pair(self):
        from app.movement import suggest_moves
        plane = np.indices((10, 10)).reshape(2, -1).T * 0.02
        points = np.column_stack([plane, np.zeros(len(plane))])
        items = [dict(id=str(i), kind=kind, observed_extent_m=[.18,.18,0.],
                      center_m=[i,0,0], voxel_count=100,
                      visibility=dict(status="visible", baseline_visible=True, rescan_visible=True))
                 for i, kind in enumerate(["added","removed","removed"])]
        clouds = {item["id"]: points + item["center_m"] for item in items}
        self.assertEqual(len(suggest_moves(items[:2], clouds, .02)), 1)
        self.assertFalse(suggest_moves(items, clouds, .02))
        self.assertFalse(suggest_moves(items[:2], clouds, .02, enabled=False))

    def test_rescan_geometry_fingerprint(self):
        points = np.array([[1,2,3], [0,3,1], [1,2,3]], dtype=float)
        other = points[::-1].copy()
        other[1,0] = -0.0
        self.assertEqual(ci._geometry_digest(points), ci._geometry_digest(other[[1,2,0]]))
        other[0,1] += .001
        self.assertNotEqual(ci._geometry_digest(points), ci._geometry_digest(other))

    def test_components_follow_size_order_even_if_small_found_first(self):
        csc, _ = ci._compare_module()
        points = np.array([[.01,.01,.01],[.11,.01,.01],[.21,.01,.01],
                           [1.01,.01,.01],[1.11,.01,.01]], dtype=np.float32)
        accepted, report = csc.regions(points, .1, 2)
        self.assertEqual([o["voxel_count"] for o in report], [3, 2])
        self.assertTrue(np.allclose(accepted[:3].mean(axis=0),report[0]["center_m"]))

    def test_visibility_marks_single_view_evidence_as_pending(self) -> None:
        region = {
            "id": "REG-1",
            "kind": "removed",
            "label": "消失候选",
            "center_m": [0.0, 0.2, 0.0],
            "min_m": [-0.2, 0.0, -0.2],
            "max_m": [0.2, 0.4, 0.2],
        }
        baseline = {"camera_poses": [], "synthetic": True, "id": "b"}
        away = {
            "id": "rescan",
            "camera_poses": [
                {
                    "position": [5.0, 5.0, 5.0],
                    "look_at": [5.0, 5.0, 0.0],
                    "hfov_deg": 40.0,
                }
            ],
        }
        registration = {
            "quality": "ok",
            "residuals": {"p90_m": 0.001},
            "quality_threshold_p90_m": 0.05,
        }
        visible = ci.check_region_visibility(
            region, baseline, away, [], enabled=True, registration=registration
        )
        self.assertTrue(visible["pending_review"])
        self.assertEqual(visible["rescan_visible"], False)
        self.assertTrue(
            any("复扫期相机视野未覆盖" in reason for reason in visible["reasons"])
        )
        # Without camera poses and with a manual ROI the candidate is confirmable.
        manual = ci.check_region_visibility(
            region,
            baseline,
            {"id": "rescan", "camera_poses": []},
            [],
            enabled=True,
            registration=registration,
        )
        self.assertFalse(manual["pending_review"])
        self.assertIsNone(manual["rescan_visible"])
        # Registration quality insufficient forces every region pending.
        risky = dict(registration, quality="review_required")
        poor = ci.check_region_visibility(
            region,
            baseline,
            {"id": "rescan", "camera_poses": []},
            [],
            enabled=True,
            registration=risky,
        )
        self.assertTrue(poor["pending_review"])
        self.assertTrue(any("配准质量不足" in reason for reason in poor["reasons"]))

    def test_rigid_refinement_recovers_shift_and_excludes_change_area(self) -> None:
        base_points, _ = ci.load_ply(
            ROOT / "data/changes/stations/toolbox-station-01/T0_baseline_toolbox_A.ply"
        )
        rescan_points, _ = ci.load_ply(
            ROOT
            / "data/changes/stations/toolbox-station-01/T2_change_rescan_toolbox_B.ply"
        )
        shift = np.array([0.06, -0.02, 0.03])
        shifted = rescan_points + shift
        reference = self.station["registration_reference_rois"]
        exclude = self.station["exclude_rois"]
        _, before = ci.compute_registration(
            base_points,
            shifted,
            reference,
            exclude,
            mode="pre_registered",
            max_p90_m=0.03,
        )
        self.assertEqual(before["quality"], "review_required")
        matrix, after = ci.compute_registration(
            base_points, shifted, reference, exclude, mode="refine", max_p90_m=0.03
        )
        self.assertEqual(after["quality"], "ok")
        self.assertLess(after["residuals"]["p90_m"], 0.03)
        self.assertGreater(before["residuals"]["p90_m"], after["residuals"]["p90_m"])
        estimated = np.asarray(after["transform"]["translation"])
        # Transform maps rescan -> baseline, so it should cancel the injected shift.
        self.assertTrue(np.allclose(estimated, -shift, atol=0.015), estimated)
        # Points inside the excluded toolbox area are removed from the reference mask.
        mask = ci._mask_boxes(
            np.asarray([[0.0, 0.1, 0.2], [1.2, 0.5, -1.0]]), reference, exclude=exclude
        )
        self.assertFalse(mask[0])
        self.assertTrue(mask[1])

    def test_comparison_classification_labels(self) -> None:
        registry = ci.load_registry()
        captures = {item["id"]: item for item in registry["captures"]}
        stations = {item["id"]: item for item in registry["stations"]}
        synthetic = ci.comparison_classification(
            captures["T0-baseline-A"],
            captures["T2-moved-B"],
            stations["toolbox-station-01"],
        )
        self.assertEqual(synthetic["kind"], ci.COMPARISON_SYNTHETIC)
        self.assertEqual(synthetic["label"], "合成移位样例")
        self.assertFalse(synthetic["independent_rescan"])
        self.assertTrue(synthetic["is_synthetic"])
        same_period = ci.comparison_classification(
            captures["iris2-T0-lidar"],
            captures["iris2-T0-vggt4"],
            stations["iris2-zoneA-valve"],
        )
        self.assertEqual(same_period["kind"], ci.COMPARISON_SAME_PERIOD)
        self.assertEqual(same_period["label"], "同一期几何对照")
        self.assertFalse(same_period["is_field_two_period"])
        baseline_real = {
            "id": "real-T0",
            "station_id": STATION,
            "synthetic": False,
            "acquired_at": "2026-12-15T08:00:00+08:00",
            "acquisition_id": "field-T0",
            "point_cloud": "data/changes/stations/toolbox-station-01/T0_baseline_toolbox_A.ply",
            "independent_rescan": False,
        }
        rescan_real = {
            "id": "real-T2",
            "station_id": STATION,
            "synthetic": False,
            "acquired_at": "2026-12-15T09:00:00+08:00",
            "acquisition_id": "field-T2",
            "point_cloud": "data/changes/stations/toolbox-station-01/T2_change_rescan_toolbox_B.ply",
            "independent_rescan": True,
        }
        field = ci.comparison_classification(
            baseline_real, rescan_real, {"id": STATION, "synthetic": False}
        )
        self.assertEqual(field["kind"], ci.COMPARISON_FIELD)
        self.assertEqual(field["label"], "现场双期比对")
        self.assertTrue(field["independent_rescan"])
        # Same file / same acquisition is downgraded to same-period geometry.
        not_independent = ci.comparison_classification(
            baseline_real,
            dict(rescan_real, point_cloud=baseline_real["point_cloud"]),
            {"id": STATION, "synthetic": False},
        )
        self.assertEqual(not_independent["kind"], ci.COMPARISON_SAME_PERIOD)
        public = ci._capture_public(
            captures["T2-moved-B"], stations["toolbox-station-01"]
        )
        self.assertEqual(public["independent_rescan_label"], "否 · 合成移位样例")
        self.assertTrue(public["device_type"])
        self.assertEqual(public["independent_rescan"], False)
        independent_public = ci._capture_public(rescan_real, {"id": STATION})
        self.assertEqual(
            independent_public["independent_rescan_label"], "是 · 独立复扫"
        )
        self.assertEqual(independent_public["independent_rescan"], True)

    def test_real_station_pending_requirements(self) -> None:
        catalog = ci.catalog()
        stations = {item["id"]: item for item in catalog["stations"]}
        iris = stations["iris2-zoneA-valve"]
        self.assertTrue(iris["real_rescan_pending"])
        self.assertEqual(iris["status_label"], ci.PENDING_REAL_RESCAN_LABEL)
        pending = stations["real-station-01"]
        self.assertFalse(pending["synthetic"])
        self.assertTrue(pending["real_rescan_pending"])
        self.assertEqual(pending["status_label"], "待补采真实复扫")
        self.assertTrue(pending["data_dir"].endswith("real-station-01"))
        self.assertGreaterEqual(len(pending["required_files"]), 4)
        self.assertEqual(
            [item["period"] for item in pending["planned_captures"]], ["T0", "T1", "T2"]
        )
        station_dir = ROOT / pending["data_dir"]
        self.assertTrue((station_dir / "README.md").is_file())
        self.assertTrue((station_dir / "manifest.template.json").is_file())
        for period_dir in ("T0_baseline", "T1_static_rescan", "T2_change_rescan"):
            self.assertTrue((station_dir / period_dir / "photos").is_dir())

    def test_precheck_marks_same_period_and_synthetic_pairs(self) -> None:
        original_load = ci.load_ply

        def small_cloud(_path):
            grid = np.array(
                [
                    [x, y, z]
                    for x in np.linspace(-1.2, 1.0, 11)
                    for y in np.linspace(0.6, 2.0, 11)
                    for z in np.linspace(1.5, 3.1, 11)
                ],
                dtype=np.float64,
            )
            return grid, np.tile(
                np.array([[120, 130, 140]], dtype=np.uint8), (len(grid), 1)
            )

        ci.load_ply = small_cloud  # type: ignore[assignment]
        try:
            result = ci.precheck(
                {
                    "station_id": "iris2-zoneA-valve",
                    "baseline_capture_id": "iris2-T0-lidar",
                    "rescan_capture_id": "iris2-T0-vggt4",
                }
            )
        finally:
            ci.load_ply = original_load  # type: ignore[assignment]
        self.assertTrue(result["ok"], result)
        self.assertEqual(
            result["resolved"]["comparison"]["kind"], ci.COMPARISON_SAME_PERIOD
        )
        self.assertEqual(result["resolved"]["comparison"]["label"], "同一期几何对照")
        codes = {item["code"] for item in result["warnings"]}
        self.assertIn("same_period_geometry", codes)
        self.assertIn("pending_real_rescan", codes)
        synthetic = ci.precheck(request_payload(STATIC))
        self.assertTrue(synthetic["ok"])
        self.assertEqual(synthetic["resolved"]["comparison"]["label"], "合成移位样例")
        self.assertIn(
            "synthetic_test_data", {item["code"] for item in synthetic["warnings"]}
        )

    def test_independent_rescan_rejects_duplicate_source(self) -> None:
        registry_backup = ci.REGISTRY_PATH.read_text(encoding="utf-8")
        temp_dir = tempfile.TemporaryDirectory(dir=ROOT / "data")
        old_registry_path = ci.REGISTRY_PATH
        old_changes_dir = ci.CHANGES_DIR
        old_stations = ci.STATIONS_DIR
        old_uploads = ci.UPLOADS_DIR
        old_photos = ci.PHOTOS_DIR
        try:
            temp_root = Path(temp_dir.name)
            ci.CHANGES_DIR = temp_root
            ci.REGISTRY_PATH = temp_root / "registry.json"
            ci.STATIONS_DIR = temp_root / "stations"
            ci.UPLOADS_DIR = temp_root / "uploads"
            ci.PHOTOS_DIR = temp_root / "photos"
            ci.REGISTRY_PATH.write_text(registry_backup, encoding="utf-8")
            baseline_entry = {
                "id": "real-independent-test",
                "station_id": STATION,
                "period": "T2",
                "label": "真实独立复扫测试",
                "acquired_at": "2026-12-20T09:00:00+08:00",
                "source": "现场真实复扫",
                "device_type": "LiDAR",
                "independent_rescan": True,
                "acquisition_id": "field-T2-test",
                "point_cloud": "data/changes/stations/toolbox-station-01/T0_baseline_toolbox_A.ply",
                "units": "m",
                "coordinate_system": "工位米制坐标",
                "photos": ["data/changes/photos/T2_change_rescan_toolbox_B.png"],
            }
            with self.assertRaises(ci.ChangeValidationError) as duplicate:
                ci.register_capture(baseline_entry)
            self.assertIn(
                "duplicate_rescan_source",
                {item["code"] for item in duplicate.exception.issues},
            )
            fresh_cloud = temp_root / "fresh_rescan.ply"
            fresh_cloud.write_bytes(
                (
                    ROOT
                    / "data/changes/stations/toolbox-station-01/T2_change_rescan_toolbox_B.ply"
                ).read_bytes()
            )
            with self.assertRaises(ci.ChangeValidationError) as renamed:
                ci.register_capture(dict(baseline_entry, point_cloud=fresh_cloud.resolve().relative_to(ROOT).as_posix()))
            self.assertEqual(renamed.exception.code, "duplicate_rescan_source")
            same_batch = dict(
                baseline_entry,
                id="real-independent-test-batch",
                point_cloud=fresh_cloud.resolve().relative_to(ROOT).as_posix(),
                acquired_at="2026-12-20T08:10:00+08:00",
                acquisition_id="synthetic-T0",
            )
            with self.assertRaises(ci.ChangeValidationError) as batch_error:
                ci.register_capture(same_batch)
            self.assertIn(
                "not_independent_rescan",
                {item["code"] for item in batch_error.exception.issues},
            )
        finally:
            ci.REGISTRY_PATH = old_registry_path
            ci.CHANGES_DIR = old_changes_dir
            ci.STATIONS_DIR = old_stations
            ci.UPLOADS_DIR = old_uploads
            ci.PHOTOS_DIR = old_photos
            temp_dir.cleanup()

    def test_real_station_manifest_validation(self) -> None:
        import importlib.util

        script_path = ROOT / "scripts" / "prepare_real_change_station.py"
        spec = importlib.util.spec_from_file_location(
            "prepare_real_change_station_test", script_path
        )
        module = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(module)
        base = ROOT / "data/changes/stations/toolbox-station-01"
        photos = ROOT / "data/changes/photos"
        manifest = {
            "station": {
                "id": "real-station-01",
                "name": "真实工位 01",
                "source": "现场真实采集",
                "coordinate_system": "工位米制坐标",
                "units": "m",
                "common_roi": [-1.7, 0.0, -1.3, 1.65, 1.9, 1.2],
                "registration_reference_rois": [
                    {
                        "name": "地面固定参考区",
                        "min": [-1.7, 0.0, -1.3],
                        "max": [1.65, 0.08, 1.2],
                    }
                ],
                "exclude_rois": [
                    {
                        "name": "变化区",
                        "min": [-0.95, 0.0, -0.05],
                        "max": [0.8, 0.48, 0.65],
                    }
                ],
            },
            "captures": [
                {
                    "id": "real-T0",
                    "period": "T0",
                    "label": "T0 基准期",
                    "acquired_at": "2026-12-20T08:00:00+08:00",
                    "source": "现场真实采集 T0",
                    "device_type": "LiDAR",
                    "independent_rescan": False,
                    "acquisition_id": "field-T0",
                    "point_cloud": "data/changes/stations/toolbox-station-01/T0_baseline_toolbox_A.ply",
                    "photos": ["data/changes/photos/T0_baseline_toolbox_A.png"],
                    "coordinate_system": "工位米制坐标",
                    "units": "m",
                },
                {
                    "id": "real-T1",
                    "period": "T1",
                    "label": "T1 静止复扫",
                    "acquired_at": "2026-12-20T08:20:00+08:00",
                    "source": "现场真实采集 T1",
                    "device_type": "LiDAR",
                    "independent_rescan": True,
                    "acquisition_id": "field-T1",
                    "point_cloud": "data/changes/stations/toolbox-station-01/T1_static_rescan_toolbox_A.ply",
                    "photos": ["data/changes/photos/T1_static_rescan_toolbox_A.png"],
                    "coordinate_system": "工位米制坐标",
                    "units": "m",
                },
                {
                    "id": "real-T2",
                    "period": "T2",
                    "label": "T2 变化复扫",
                    "acquired_at": "2026-12-20T08:40:00+08:00",
                    "source": "现场真实采集 T2",
                    "device_type": "LiDAR",
                    "independent_rescan": True,
                    "acquisition_id": "field-T2",
                    "point_cloud": "data/changes/stations/toolbox-station-01/T2_change_rescan_toolbox_B.ply",
                    "photos": ["data/changes/photos/T2_change_rescan_toolbox_B.png"],
                    "coordinate_system": "工位米制坐标",
                    "units": "m",
                    "measurement": {"note": "可选独立现场测量"},
                },
            ],
        }
        validated, issues = module.validate_manifest(manifest)
        self.assertEqual(issues, [])
        self.assertEqual(validated["station"]["id"], "real-station-01")
        self.assertEqual(
            [item["period"] for item in validated["captures"]], ["T0", "T1", "T2"]
        )
        self.assertTrue(validated["captures"][1]["independent_rescan"])
        # Reusing the baseline point cloud or photos for a "rescan" must be rejected.
        duplicated = json.loads(json.dumps(manifest))
        duplicated["captures"][1]["point_cloud"] = duplicated["captures"][0][
            "point_cloud"
        ]
        duplicated["captures"][1]["photos"] = duplicated["captures"][0]["photos"]
        _, bad_issues = module.validate_manifest(duplicated)
        joined = " ".join(item["message"] for item in bad_issues)
        self.assertIn("完全相同", joined)
        self.assertIn("点云文件", joined)
        # Missing a period is rejected.
        missing = json.loads(json.dumps(manifest))
        missing["captures"] = missing["captures"][:2]
        _, missing_issues = module.validate_manifest(missing)
        self.assertTrue(any("缺少 T2" in item["message"] for item in missing_issues))
        # End-to-end import into a temporary registry (raw files stay untouched).
        registry_backup = ci.REGISTRY_PATH.read_text(encoding="utf-8")
        temp_dir = tempfile.TemporaryDirectory(dir=ROOT / "data")
        old_paths = (
            ci.REGISTRY_PATH,
            ci.CHANGES_DIR,
            ci.STATIONS_DIR,
            ci.UPLOADS_DIR,
            ci.PHOTOS_DIR,
        )
        try:
            temp_root = Path(temp_dir.name)
            ci.CHANGES_DIR = temp_root
            ci.REGISTRY_PATH = temp_root / "registry.json"
            ci.STATIONS_DIR = temp_root / "stations"
            ci.UPLOADS_DIR = temp_root / "uploads"
            ci.PHOTOS_DIR = temp_root / "photos"
            ci.REGISTRY_PATH.write_text(registry_backup, encoding="utf-8")
            manifest_path = temp_root / "manifest.json"
            manifest_path.write_text(
                json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
            )
            imported = module.import_manifest(manifest_path)
            self.assertTrue(imported["ok"])
            self.assertEqual(imported["captures"], ["real-T0", "real-T1", "real-T2"])
            persisted = json.loads(ci.REGISTRY_PATH.read_text(encoding="utf-8"))
            station_row = next(
                item
                for item in persisted["stations"]
                if item["id"] == "real-station-01"
            )
            self.assertEqual(station_row["default_baseline_id"], "real-T0")
            self.assertEqual(station_row["default_rescan_id"], "real-T1")
            capture_rows = {item["id"]: item for item in persisted["captures"]}
            self.assertFalse(capture_rows["real-T0"]["independent_rescan"])
            self.assertTrue(capture_rows["real-T1"]["independent_rescan"])
            self.assertTrue(capture_rows["real-T2"]["independent_rescan"])
            self.assertEqual(capture_rows["real-T2"]["device_type"], "LiDAR")
        finally:
            (
                ci.REGISTRY_PATH,
                ci.CHANGES_DIR,
                ci.STATIONS_DIR,
                ci.UPLOADS_DIR,
                ci.PHOTOS_DIR,
            ) = old_paths
            temp_dir.cleanup()

    def test_register_capture_and_basic_metadata_validation(self) -> None:
        registry_backup = ci.REGISTRY_PATH.read_text(encoding="utf-8")
        temp_dir = tempfile.TemporaryDirectory(dir=ROOT / "data")
        old_registry_path = ci.REGISTRY_PATH
        old_changes_dir = ci.CHANGES_DIR
        try:
            temp_root = Path(temp_dir.name)
            ci.CHANGES_DIR = temp_root
            ci.REGISTRY_PATH = temp_root / "registry.json"
            ci.STATIONS_DIR = temp_root / "stations"
            ci.UPLOADS_DIR = temp_root / "uploads"
            ci.PHOTOS_DIR = temp_root / "photos"
            ci.ensure_dirs()
            ci.REGISTRY_PATH.write_text(registry_backup, encoding="utf-8")
            entry = {
                "id": "imported-T2",
                "station_id": STATION,
                "period": "T2",
                "label": "导入的复扫期 PLY",
                "point_cloud": "data/changes/stations/toolbox-station-01/T2_change_rescan_toolbox_B.ply",
                "units": "m",
                "source": "单元测试导入",
                "synthetic": True,
            }
            capture = ci.register_capture(entry)
            self.assertEqual(capture["id"], "imported-T2")
            self.assertEqual(capture["units"], "m")
            self.assertGreater(capture["point_count"], 1000)
            self.assertTrue(capture["available"])
            saved = ci.load_registry()
            self.assertTrue(
                any(item["id"] == "imported-T2" for item in saved["captures"])
            )
            with self.assertRaises(ci.ChangeValidationError) as error:
                ci.register_capture(dict(entry, id="bad-units", units="mm"))
            self.assertIn(
                "units_not_metric", {item["code"] for item in error.exception.issues}
            )
            with self.assertRaises(ci.ChangeValidationError):
                ci.register_capture(
                    dict(entry, id="missing-station", station_id="unknown-station")
                )
        finally:
            ci.REGISTRY_PATH = old_registry_path
            ci.CHANGES_DIR = old_changes_dir
            temp_dir.cleanup()


class ChangeRunApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original_db = main.DB_PATH
        self.original_runs = ci.RUNS_DIR
        self.original_evidence = ci.EVIDENCE_ROOT
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "data")
        temp_root = Path(self.temp.name)
        main.DB_PATH = temp_root / "change.sqlite3"
        main.initialize_db()
        ci.RUNS_DIR = temp_root / "runs"
        ci.RUNS_DIR.mkdir(parents=True, exist_ok=True)
        ci.EVIDENCE_ROOT = temp_root / "evidence"
        ci.EVIDENCE_ROOT.mkdir(parents=True, exist_ok=True)
        self._counter = 0

    def tearDown(self) -> None:
        main.DB_PATH = self.original_db
        ci.RUNS_DIR = self.original_runs
        ci.EVIDENCE_ROOT = self.original_evidence
        self.temp.cleanup()

    def wait_run(self, run_id: str, timeout: float = 30.0) -> dict:
        deadline = time.time() + timeout
        detail = main.changes_run_detail(run_id)
        while detail["status"] in ("queued", "running") and time.time() < deadline:
            time.sleep(0.1)
            detail = main.changes_run_detail(run_id)
        return detail

    def test_run_lifecycle_idempotency_review_and_pairs(self) -> None:
        request = main.ChangeRunRequest(
            station_id=STATION,
            baseline_capture_id=BASE,
            rescan_capture_id=MOVED,
            client_request_id="test-change-1",
        )
        started = main.changes_start_run(request)
        self.assertEqual(started["baseline_capture_id"], BASE)
        detail = self.wait_run(started["id"])
        self.assertEqual(detail["status"], "completed", detail.get("error"))
        self.assertEqual(detail["progress"]["percent"], 100)
        self.assertEqual(len(detail["regions"]), 2)
        hints = detail["summary"]["movement_hints"]
        self.assertEqual(len(hints), 1)
        self.assertAlmostEqual(hints[0]["displacement_m"], 1.0548, delta=.02)
        self.assertFalse(detail["pairs"])
        self.assertEqual(main.changes_run_report(detail["id"])["movement_hints"], hints)
        self.assertEqual(len(detail["record_ids"]), 2)
        self.assertTrue(detail["changes_ply_url"])
        self.assertTrue(detail["report_path"])
        added = next(item for item in detail["regions"] if item["kind"] == "added")
        removed = next(item for item in detail["regions"] if item["kind"] == "removed")
        self.assertEqual(added["review_status"], "待复核")
        self.assertEqual(added["pending_review"], False)

        with sqlite3.connect(main.DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            run_rows = conn.execute("SELECT * FROM change_runs").fetchall()
            region_rows = conn.execute(
                "SELECT * FROM change_regions ORDER BY id"
            ).fetchall()
            inspection_rows = conn.execute("SELECT * FROM inspections").fetchall()
        conn.close()
        self.assertEqual(len(run_rows), 1)
        self.assertEqual(len(region_rows), 2)
        self.assertEqual(len(inspection_rows), 2)
        kinds = set()
        for row in inspection_rows:
            record = main.row_to_record(row)
            self.assertEqual(record["details"]["layer"], "change")
            self.assertEqual(record["details"]["run_id"], detail["id"])
            kinds.add(record["details"]["change"]["region_kind"])
        self.assertEqual(kinds, {"added", "removed"})

        # Re-submit identical data/params with a different client key -> same run, no duplicates.
        replay = main.changes_start_run(
            main.ChangeRunRequest(
                station_id=STATION,
                baseline_capture_id=BASE,
                rescan_capture_id=MOVED,
                client_request_id="test-change-other-key",
            )
        )
        self.assertEqual(replay["id"], detail["id"])
        self.assertTrue(replay.get("idempotent_replay"))
        with sqlite3.connect(main.DB_PATH) as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM change_runs").fetchone()[0], 1
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM inspections").fetchone()[0], 2
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM change_regions").fetchone()[0], 2
            )
        conn.close()

        # Review status persists to change_regions, inspections and report json.
        reviewed = main.changes_region_review(
            detail["id"],
            added["id"],
            main.ChangeRegionReviewRequest(review_status="确认变化"),
        )
        updated_added = next(
            item for item in reviewed["regions"] if item["id"] == added["id"]
        )
        self.assertEqual(updated_added["review_status"], "确认变化")
        self.assertIsNotNone(updated_added["reviewed_at"])
        report = json.loads(
            (ROOT / reviewed["report_path"]).read_text(encoding="utf-8")
        )
        report_region = next(
            item for item in report["candidates"] if item["id"] == added["id"]
        )
        self.assertEqual(report_region["review_status"], "确认变化")
        record_detail = main.get_inspection(added["record_id"])
        self.assertEqual(record_detail["review_status"], "已完成")
        self.assertEqual(record_detail["details"]["review_status"], "确认变化")
        false_positive = main.changes_region_review(
            detail["id"],
            removed["id"],
            main.ChangeRegionReviewRequest(review_status="判为误报"),
        )
        self.assertEqual(
            next(
                item
                for item in false_positive["regions"]
                if item["id"] == removed["id"]
            )["review_status"],
            "判为误报",
        )

        # Confirm the added/removed pair belongs to one move.
        paired = main.changes_move_pair(
            detail["id"],
            main.ChangeMovePairRequest(
                added_region_id=added["id"], removed_region_id=removed["id"]
            ),
        )
        self.assertEqual(len(paired["pairs"]), 1)
        pair = paired["pairs"][0]
        self.assertAlmostEqual(pair["displacement_m"], 1.05, delta=0.08)
        self.assertEqual(len(pair["delta_m"]), 3)
        paired_added = next(
            item for item in paired["regions"] if item["id"] == added["id"]
        )
        self.assertEqual(paired_added["pair"]["paired_region_id"], removed["id"])
        report = json.loads((ROOT / paired["report_path"]).read_text(encoding="utf-8"))
        self.assertEqual(report["pairs"][0]["added_region_id"], added["id"])
        # Validating that an added region cannot be paired with another added region.
        with self.assertRaises(main.HTTPException) as error:
            main.changes_move_pair(
                detail["id"],
                main.ChangeMovePairRequest(
                    added_region_id=added["id"], removed_region_id=added["id"]
                ),
            )
        self.assertEqual(error.exception.status_code, 404)

    def test_occluded_run_creates_pending_region(self) -> None:
        detail = self.wait_run(
            main.changes_start_run(
                main.ChangeRunRequest(
                    station_id=STATION,
                    baseline_capture_id=BASE,
                    rescan_capture_id=OCCLUDED,
                    client_request_id="test-change-occluded",
                )
            )["id"]
        )
        self.assertEqual(detail["status"], "completed", detail.get("error"))
        self.assertEqual(detail["summary"]["pending_count"], 1)
        added = next(item for item in detail["regions"] if item["kind"] == "added")
        self.assertTrue(added["pending_review"])
        self.assertIn("遮挡", added["pending_reason"])
        record = main.get_inspection(added["record_id"])
        self.assertEqual(record["details"]["change"]["pending_review"], True)
        self.assertIn("遮挡", record["details"]["change"]["pending_reason"])

    def test_failed_run_reports_stage_and_reuses_history_row(self) -> None:
        bad_payload = main.ChangeRunRequest(
            station_id=STATION,
            baseline_capture_id=BASE,
            rescan_capture_id=STATIC,
            common_roi=[10.0, 10.0, 10.0, 11.0, 11.0, 11.0],
            client_request_id="test-change-bad-roi",
        )
        pre = main.changes_precheck(bad_payload)
        self.assertFalse(pre["ok"])
        self.assertTrue(
            any(item["code"].startswith("roi_not_covered") for item in pre["issues"])
        )
        started = main.changes_start_run(bad_payload)
        detail = self.wait_run(started["id"])
        self.assertEqual(detail["status"], "failed")
        self.assertEqual(detail["error"]["stage"], "共同范围覆盖检查")
        self.assertTrue(
            any(
                item["code"].startswith("roi_not_covered")
                for item in detail["error"]["issues"]
            )
        )
        self.assertEqual(detail["regions"], [])
        with sqlite3.connect(main.DB_PATH) as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM inspections").fetchone()[0], 0
            )
        conn.close()
        # Retrying the same failed data/params reuses the same history row.
        retry = main.changes_start_run(bad_payload)
        self.assertEqual(retry["id"], detail["id"])
        retry_detail = self.wait_run(retry["id"])
        self.assertEqual(retry_detail["status"], "failed")
        with sqlite3.connect(main.DB_PATH) as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM change_runs").fetchone()[0], 1
            )
        conn.close()

    def test_validation_error_returns_structured_422_detail(self) -> None:
        with self.assertRaises(main.HTTPException) as error:
            main.changes_start_run(
                main.ChangeRunRequest(
                    station_id=STATION,
                    baseline_capture_id=BASE,
                    rescan_capture_id="missing-capture",
                )
            )
        self.assertEqual(error.exception.status_code, 422)
        detail = error.exception.detail
        self.assertEqual(detail["stage"], "采集清单")
        self.assertEqual(detail["issues"][0]["code"], "capture_not_found")

    def test_save_formal_thresholds_from_static_run(self) -> None:
        detail = self.wait_run(
            main.changes_start_run(
                main.ChangeRunRequest(
                    station_id=STATION,
                    baseline_capture_id=BASE,
                    rescan_capture_id=STATIC,
                    client_request_id="test-thresholds-static",
                )
            )["id"]
        )
        self.assertEqual(detail["status"], "completed", detail.get("error"))
        registry_backup = ci.REGISTRY_PATH.read_text(encoding="utf-8")
        temp_registry = Path(self.temp.name) / "registry.json"
        temp_registry.write_text(registry_backup, encoding="utf-8")
        old_registry_path = ci.REGISTRY_PATH
        old_changes_dir = ci.CHANGES_DIR
        old_stations = ci.STATIONS_DIR
        old_uploads = ci.UPLOADS_DIR
        old_photos = ci.PHOTOS_DIR
        ci.CHANGES_DIR = Path(self.temp.name)
        ci.REGISTRY_PATH = temp_registry
        ci.STATIONS_DIR = Path(self.temp.name) / "stations"
        ci.UPLOADS_DIR = Path(self.temp.name) / "uploads"
        ci.PHOTOS_DIR = Path(self.temp.name) / "photos"
        try:
            saved = main.changes_save_thresholds(
                STATION, main.ChangeThresholdSaveRequest(source_run_id=detail["id"])
            )
            self.assertEqual(saved["source_run_id"], detail["id"])
            station_public = saved["station"]
            self.assertEqual(station_public["formal_params"]["voxel_mm"], 20.0)
            self.assertEqual(station_public["formal_params"]["tolerance_mm"], 60.0)
            self.assertEqual(station_public["formal_params"]["min_voxels"], 8)
            calibration = saved["calibration"]
            self.assertEqual(calibration["source_run_id"], detail["id"])
            self.assertEqual(calibration["rescan_capture_id"], STATIC)
            self.assertEqual(calibration["static_false_alarm_regions"], 0)
            self.assertLess(calibration["registration_residuals"]["p90_m"], 0.03)
            self.assertTrue(calibration["reference_rois"])
            self.assertTrue(calibration["exclude_rois"])
            persisted = json.loads(temp_registry.read_text(encoding="utf-8"))
            station_row = next(
                item for item in persisted["stations"] if item["id"] == STATION
            )
            self.assertEqual(station_row["formal_params"]["min_voxels"], 8)
            self.assertIn("threshold_calibration", station_row)
            with self.assertRaises(main.HTTPException) as missing:
                main.changes_save_thresholds(
                    STATION, main.ChangeThresholdSaveRequest(source_run_id="not-exists")
                )
            self.assertEqual(missing.exception.status_code, 404)
        finally:
            ci.REGISTRY_PATH = old_registry_path
            ci.CHANGES_DIR = old_changes_dir
            ci.STATIONS_DIR = old_stations
            ci.UPLOADS_DIR = old_uploads
            ci.PHOTOS_DIR = old_photos

    def test_upload_route_rejects_non_ply(self) -> None:
        import asyncio

        class DummyUpload:
            filename = "cloud.txt"

            async def read(self, _size: int) -> bytes:
                return b""

        with self.assertRaises(main.HTTPException) as error:
            asyncio.run(main.changes_upload_capture(DummyUpload(), station_id=STATION, label="x"))  # type: ignore[arg-type]
        self.assertEqual(error.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
