from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from app import motion_demo as md

SAMPLE_ZIP = ROOT / "samples" / "motion-sample-data.zip"
RESTORE_SCRIPT = ROOT / "scripts" / "restore_motion_sample.py"


def _load_restore_module():
    spec = importlib.util.spec_from_file_location(
        "restore_motion_sample", RESTORE_SCRIPT
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class SampleDataTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.restore = _load_restore_module()
        self.temp = tempfile.TemporaryDirectory()
        self.tmp_root = Path(self.temp.name)
        self.motion_dir = self.tmp_root / "data" / "motion"
        self.orig = (md.ROOT, md.MOTION_DIR, md.CASES_DIR, md.REGISTRY_PATH)

    def tearDown(self) -> None:
        md.ROOT, md.MOTION_DIR, md.CASES_DIR, md.REGISTRY_PATH = self.orig
        self.temp.cleanup()

    def _point_motion_demo_at_temp(self) -> None:
        md.ROOT = self.tmp_root
        md.MOTION_DIR = self.motion_dir
        md.CASES_DIR = self.motion_dir / "cases"
        md.REGISTRY_PATH = self.motion_dir / "registry.json"

    def test_sample_archive_exists_with_viewer_assets(self) -> None:
        self.assertTrue(SAMPLE_ZIP.is_file(), f"缺少示例数据包：{SAMPLE_ZIP}")
        with zipfile.ZipFile(SAMPLE_ZIP) as archive:
            names = set(archive.namelist())
        for required in (
            "registry.json",
            "README.txt",
            "cases/gear-clock-30674/case.json",
            "cases/gear-clock-30674/video.mp4",
            "cases/gear-clock-30674/cloud_scene.ply",
            "cases/gear-clock-30674/cloud_gear.ply",
            "cases/object-factoryline-21797/case.json",
            "cases/object-factoryline-21797/video.mp4",
            "cases/object-factoryline-21797/cloud_scene.ply",
            "cases/object-factoryline-21797/dynamic.bin",
            "cases/object-factoryline-21797/dynamic_rgb.bin",
        ):
            self.assertIn(required, names, f"示例数据包缺少 {required}")
        self.assertLess(
            SAMPLE_ZIP.stat().st_size,
            30 * 1024 * 1024,
            "示例数据包体积过大，请勿把完整 VGGT 缓存/每关键帧点云打进仓库",
        )

    def test_restore_merges_registry_and_cases_are_viewable(self) -> None:
        self.motion_dir.mkdir(parents=True)
        (self.motion_dir / "registry.json").write_text(
            json.dumps(
                {
                    "schema": 1,
                    "note": "local",
                    "scale_status": "相对尺度（VGGT 未标定）",
                    "cases": [
                        {
                            "id": "local-case",
                            "kind": "object_movement",
                            "title": "本地用例",
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        summary = self.restore.restore_sample_data(SAMPLE_ZIP, self.motion_dir)
        self.assertEqual(
            sorted(summary["cases"]), ["gear-clock-30674", "object-factoryline-21797"]
        )
        self.assertEqual(summary["registry_cases"], 3)
        registry = json.loads(
            (self.motion_dir / "registry.json").read_text(encoding="utf-8")
        )
        ids = [c["id"] for c in registry["cases"]]
        self.assertEqual(ids[0], "local-case", "本地已有用例应保留")
        self.assertIn("gear-clock-30674", ids)
        self.assertIn("object-factoryline-21797", ids)

        self._point_motion_demo_at_temp()
        for case_id, cloud_key, extra in (
            ("gear-clock-30674", "gear_cloud", None),
            ("object-factoryline-21797", None, "dynamic"),
        ):
            detail = md.public_case_detail(case_id)
            rec = detail["reconstruction"]
            self.assertTrue(rec["scene_cloud"]["available"], f"{case_id} 缺少场景点云")
            scene_file = self.motion_dir / "cases" / case_id / "cloud_scene.ply"
            self.assertTrue(scene_file.is_file())
            if cloud_key:
                self.assertTrue(rec[cloud_key]["available"])
                self.assertTrue(
                    (self.motion_dir / "cases" / case_id / "cloud_gear.ply").is_file()
                )
            if extra:
                dynamic = rec["dynamic"]
                self.assertTrue(dynamic["available"])
                self.assertTrue(dynamic["samples"])
                self.assertTrue(
                    (self.motion_dir / "cases" / case_id / "dynamic.bin").is_file()
                )
                self.assertTrue(
                    (self.motion_dir / "cases" / case_id / "dynamic_rgb.bin").is_file()
                )
            case = md.load_case(case_id)
            self.assertTrue(md.case_video_path(case).is_file())
            self.assertIn("evaluation", detail)

    def test_restore_is_idempotent_unless_forced(self) -> None:
        self.motion_dir.mkdir(parents=True)
        first = self.restore.restore_sample_data(SAMPLE_ZIP, self.motion_dir)
        self.assertGreater(first["written"], 0)
        second = self.restore.restore_sample_data(SAMPLE_ZIP, self.motion_dir)
        self.assertEqual(second["written"], 0)
        self.assertEqual(second["skipped"], first["written"])
        forced = self.restore.restore_sample_data(
            SAMPLE_ZIP, self.motion_dir, force=True
        )
        self.assertEqual(forced["written"], first["written"])
        self.assertEqual(forced["skipped"], 0)

    def test_restore_rejects_path_traversal(self) -> None:
        self.motion_dir.mkdir(parents=True)
        bad_zip = self.tmp_root / "bad.zip"
        with zipfile.ZipFile(bad_zip, "w") as archive:
            archive.writestr("cases/../evil.txt", "x")
            archive.writestr("registry.json", json.dumps({"cases": []}))
        with self.assertRaises(self.restore.SampleDataError):
            self.restore.restore_sample_data(bad_zip, self.motion_dir)


if __name__ == "__main__":
    unittest.main()
