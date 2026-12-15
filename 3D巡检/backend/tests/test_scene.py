from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from app import main


class SceneSelectionTests(unittest.TestCase):
    def test_static_route_does_not_expose_project_files(self) -> None:
        with self.assertRaises(main.HTTPException) as error:
            main.static_assets("backend/app/main.py")
        self.assertEqual(error.exception.status_code, 404)

    def test_scene_uses_valid_cached_manifest_before_simulation(self) -> None:
        scene_dir = ROOT / "data" / "scenes" / "test-scene"
        scene_dir.mkdir(parents=True, exist_ok=True)
        cloud = scene_dir / "cloud.ply"
        cache = scene_dir / "camera_depth_cache.npz"
        transforms = scene_dir / "pixel_transforms.json"
        manifest = scene_dir / "scene.json"
        try:
            cloud.write_text("ply\nformat ascii 1.0\nend_header\n", encoding="ascii")
            cache.write_bytes(b"test cache")
            transforms.write_text("[]", encoding="utf-8")
            manifest.write_text(
                json.dumps(
                    {
                        "title": "test",
                        "point_cloud": "data/scenes/test-scene/cloud.ply",
                        "point_count": 1,
                        "depth_cache": "data/scenes/test-scene/camera_depth_cache.npz",
                        "pixel_transforms": "pixel_transforms.json",
                        "demo": False,
                        "devices": [],
                    }
                ),
                encoding="utf-8",
            )
            result = main.scene()
            self.assertEqual(result["title"], "test")
            self.assertEqual(result["asset_base"], "/data/scenes/test-scene/")
        finally:
            cloud.unlink(missing_ok=True)
            cache.unlink(missing_ok=True)
            transforms.unlink(missing_ok=True)
            manifest.unlink(missing_ok=True)
            scene_dir.rmdir()

    def test_point_cloud_route_returns_simulated_asset(self) -> None:
        original_data_dir = main.DATA_DIR
        with tempfile.TemporaryDirectory(dir=ROOT / "data") as temp_dir:
            temp_root = Path(temp_dir)
            (temp_root / "scenes").mkdir()
            (temp_root / "demo").mkdir()
            (temp_root / "demo" / "scene_proxy.ply").write_bytes(
                (ROOT / "data" / "demo" / "scene_proxy.ply").read_bytes()
            )
            main.DATA_DIR = temp_root
            try:
                response = main.point_cloud()
                self.assertTrue(Path(response.path).is_file())
                self.assertEqual(Path(response.path).name, "scene_proxy.ply")
            finally:
                main.DATA_DIR = original_data_dir

    def test_depth_cache_route_reports_not_available_for_demo_scene(self) -> None:
        original_data_dir = main.DATA_DIR
        with tempfile.TemporaryDirectory() as temp_dir:
            (Path(temp_dir) / "scenes").mkdir()
            main.DATA_DIR = Path(temp_dir)
            try:
                with self.assertRaises(main.HTTPException) as error:
                    main.depth_cache()
                self.assertEqual(error.exception.status_code, 404)
            finally:
                main.DATA_DIR = original_data_dir


if __name__ == "__main__":
    unittest.main()
