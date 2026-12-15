"""Attach IRIS-v2 metric cameras, metric LiDAR reference and localization cache.

Run after scripts/reconstruct_vggt.py has produced the scene.  This script:
1. Derives each keyframe's metric pinhole camera from the crop manifest and the
   IRIS-v2 ZF station poses (scripts/iris2_geometry.py), writing ``metric_camera``
   into ``scene.json`` and ``pixel_transforms.json``.
2. Builds ``lidar_reference_metric.ply`` in Three.js display coordinates
   (display = (x-ox, z-oz, -(y-oy)), meters) for the metric 3D view.
3. Builds ``localization_lidar.npy`` (deterministic decimated sample, IRIS world
   meters) used by the backend two-view ray/plane intersection.
4. Copies the LiDAR projection QA overlays into the scene's verification folder.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import iris2_geometry as g

PLY_OUT_DTYPE = np.dtype(
    [
        ("x", "<f4"),
        ("y", "<f4"),
        ("z", "<f4"),
        ("red", "u1"),
        ("green", "u1"),
        ("blue", "u1"),
    ]
)


def find_crop(camera: dict, crops: list[dict]) -> dict:
    station = camera.get("station")
    for crop in crops:
        if station and crop.get("station") == station:
            return crop
    direction = camera.get("crop_direction") or {}
    for crop in crops:
        cd = crop.get("crop_direction") or {}
        if (
            abs(float(cd.get("yaw_deg", 0)) - float(direction.get("yaw_deg", 0))) < 0.5
            and abs(
                float(cd.get("pitch_deg", 0)) - float(direction.get("pitch_deg", 0))
            )
            < 0.5
        ):
            return crop
    raise ValueError(f"无法为相机匹配裁切清单：{camera.get('station')}")


def sample_lidar(
    ply_path: Path, count: int, seed: int
) -> tuple[np.ndarray, np.ndarray, int]:
    memmap, offset = g.load_lidar_memmap(ply_path)
    total = len(memmap)
    if count >= total:
        indices = np.arange(total, dtype=np.int64)
    else:
        rng = np.random.default_rng(seed)
        indices = np.sort(rng.choice(total, size=count, replace=False))
    # Read in chunks to avoid a large structured intermediate copy.
    xyz = np.empty((len(indices), 3), dtype=np.float32)
    rgb = np.empty((len(indices), 3), dtype=np.uint8)
    chunk = 500_000
    for start in range(0, len(indices), chunk):
        end = min(start + chunk, len(indices))
        sample = memmap[indices[start:end]]
        xyz[start:end, 0] = sample["x"] / 1000.0
        xyz[start:end, 1] = sample["y"] / 1000.0
        xyz[start:end, 2] = sample["z"] / 1000.0
        rgb[start:end, 0] = sample["red"]
        rgb[start:end, 1] = sample["green"]
        rgb[start:end, 2] = sample["blue"]
    del memmap
    return xyz, rgb, total


def write_display_ply(
    output_path: Path, xyz: np.ndarray, rgb: np.ndarray, origin: list[float]
) -> dict:
    ox, oy, oz = origin
    display = np.empty((len(xyz), 3), dtype=np.float32)
    display[:, 0] = xyz[:, 0] - ox
    display[:, 1] = xyz[:, 2] - oz
    display[:, 2] = -(xyz[:, 1] - oy)
    data = np.empty(len(xyz), dtype=PLY_OUT_DTYPE)
    data["x"], data["y"], data["z"] = display[:, 0], display[:, 1], display[:, 2]
    data["red"], data["green"], data["blue"] = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    header = (
        "ply\n"
        "format binary_little_endian 1.0\n"
        "comment source=IRIS-v2 Zone A LiDAR (meters -> Three.js Y-up display)\n"
        f"comment display_origin_iris_m={ox},{oy},{oz}\n"
        "comment display_transform=x=x-ox, y=z-oz, z=-(y-oy)\n"
        f"element vertex {len(xyz)}\n"
        "property float x\nproperty float y\nproperty float z\n"
        "property uchar red\nproperty uchar green\nproperty uchar blue\n"
        "end_header\n"
    )
    with output_path.open("wb") as handle:
        handle.write(header.encode("ascii"))
        handle.write(data.tobytes())
    return {
        "bbox_min_display_m": [round(float(v), 4) for v in display.min(axis=0)],
        "bbox_max_display_m": [round(float(v), 4) for v in display.max(axis=0)],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene-dir", type=Path, required=True)
    parser.add_argument("--crops-dir", type=Path, default=ROOT / "data/raw/iris2/crops")
    parser.add_argument("--lidar", type=Path, default=g.default_lidar_path())
    parser.add_argument("--localization-points", type=int, default=5_000_000)
    parser.add_argument("--reference-points", type=int, default=1_200_000)
    parser.add_argument("--seed", type=int, default=20260429)
    args = parser.parse_args()

    scene_dir = args.scene_dir.resolve()
    manifest_path = scene_dir / "scene.json"
    transforms_path = scene_dir / "pixel_transforms.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    transforms = json.loads(transforms_path.read_text(encoding="utf-8"))
    crop_manifest = json.loads(
        (args.crops_dir / "crop_manifest.json").read_text(encoding="utf-8")
    )
    stations = g.load_station_map()
    crops = crop_manifest["crops"]

    keyframes_dir = scene_dir / "keyframes"
    keyframes_dir.mkdir(parents=True, exist_ok=True)
    metric_by_station = {}
    for index, camera in enumerate(manifest.get("cameras", [])):
        crop = find_crop(camera, crops)
        station = stations[crop["station"]]
        metric_camera = g.build_metric_camera(crop, station)
        camera["metric_camera"] = metric_camera
        camera["source_dataset"] = crop_manifest.get("source_dataset", "IRIS-v2")
        source_crop = args.crops_dir / crop["file"]
        camera["source_crop_file"] = source_crop.relative_to(ROOT).as_posix()
        # Copy the keyframe into the scene directory so evidence can always be
        # shown even if raw crop paths move later.
        target_name = f"frame_{index:03d}{source_crop.suffix.lower() or '.jpg'}"
        target = keyframes_dir / target_name
        if source_crop.resolve() != target.resolve():
            shutil.copy2(source_crop, target)
        scene_image_ref = target.relative_to(ROOT).as_posix()
        camera["image"] = scene_image_ref
        metric_by_station[crop["station"]] = metric_camera
        for record in transforms:
            if record.get("station") == crop["station"]:
                record["image"] = scene_image_ref
                record["metric_camera"] = metric_camera
                record["source_crop_file"] = camera["source_crop_file"]
        print(
            f"metric_camera: frame {index} {camera.get('station')} -> {metric_camera['position_iris_m']}"
        )

    # Verification overlays (projection QA images created by verify_lidar_projection.py)
    verify_dst = scene_dir / "verification"
    verify_dst.mkdir(parents=True, exist_ok=True)
    verify_src = (
        verify_dst
        if (verify_dst / "projection_overlay_manifest.json").is_file()
        else ROOT / "data/scenes/iris2-zoneA-vggt/verification"
    )
    overlay_manifest = None
    overlay_manifest_path = verify_src / "projection_overlay_manifest.json"
    if overlay_manifest_path.is_file():
        overlay_manifest = json.loads(overlay_manifest_path.read_text(encoding="utf-8"))
        for frame in overlay_manifest.get("frames", []):
            overlay = ROOT / str(frame.get("overlay_image", ""))
            if overlay.is_file():
                target = verify_dst / overlay.name
                if overlay.resolve() != target.resolve():
                    shutil.copy2(overlay, target)
                frame["overlay_image"] = target.relative_to(ROOT).as_posix()
        for entry in overlay_manifest.get("frames", []):
            station = entry.get("station")
            if station in metric_by_station:
                entry["metric_camera"] = metric_by_station[station]
        (verify_dst / "projection_overlay_manifest.json").write_text(
            json.dumps(overlay_manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    origin = g.display_origin_iris_m()
    # Build localization cache (IRIS metric world xyz, float32) and metric display PLY.
    loc_xyz, _, total = sample_lidar(args.lidar, args.localization_points, args.seed)
    loc_path = scene_dir / "localization_lidar.npy"
    np.save(loc_path, loc_xyz.astype(np.float32, copy=False))
    print(
        f"localization cache: {loc_path.name} {loc_path.stat().st_size / 1e6:.1f} MB ({len(loc_xyz)} pts)"
    )

    ref_xyz, ref_rgb, _ = sample_lidar(args.lidar, args.reference_points, args.seed)
    ref_path = scene_dir / "lidar_reference.ply"
    bbox = write_display_ply(ref_path, ref_xyz, ref_rgb, origin)
    print(f"metric LiDAR reference: {ref_path.name} {len(ref_xyz)} pts")

    manifest["coordinate_system"] = "IRIS 米制世界坐标（双视角定位）+ Y-up 展示坐标"
    manifest["metric_coordinate_system"] = (
        "IRIS 米制世界坐标（X/Y 水平，Z 向上，单位 m）"
    )
    manifest["scale_status"] = (
        "LiDAR 米制已对齐（双视角定位）；VGGT 重建尺度未校准（仅作对照）"
    )
    manifest["display_transform"] = {
        "origin_iris_m": origin,
        "formula": "display=(x-ox, z-oz, -(y-oy))；Three.js Y 向上",
    }
    manifest["localization_lidar"] = {
        "path": loc_path.relative_to(ROOT).as_posix(),
        "coordinate_system": "IRIS 米制世界坐标（X/Y 水平，Z 向上，单位 m）",
        "units": "m",
        "point_count": int(len(loc_xyz)),
        "source_ply": args.lidar.relative_to(ROOT).as_posix(),
        "source_point_count": int(total),
        "sampling": f"固定随机种子 {args.seed} 均匀抽样 {len(loc_xyz):,} 点（float32，米）",
        "bbox_min_iris_m": [round(float(v), 4) for v in loc_xyz.min(axis=0)],
        "bbox_max_iris_m": [round(float(v), 4) for v in loc_xyz.max(axis=0)],
    }
    old_ref = scene_dir / "lidar_reference_metric.ply"
    if old_ref.is_file():
        old_ref.unlink()
    manifest["reference_lidar"] = {
        "label": "LiDAR 米制参考（IRIS-v2 Zone A）",
        "path": ref_path.relative_to(ROOT).as_posix(),
        "source": args.lidar.name,
        "original_point_count": int(total),
        "point_count": int(len(ref_xyz)),
        "sampling": f"固定随机种子 {args.seed} 均匀抽样 {len(ref_xyz):,} 点，转换到 Three.js Y-up 展示坐标（米）",
        "coordinate_system": "IRIS 米制世界坐标 → Three.js 展示坐标（x=x-ox, y=z-oz, z=-(y-oy)，单位 m）",
        "units": "m",
        "aligned": True,
        "scale_calibrated": True,
        **bbox,
        "note": "LiDAR 与双视角相机在 IRIS 米制世界坐标下对齐；VGGT 点云仍保留未校准场景坐标，仅作对照。",
    }
    if overlay_manifest is not None:
        manifest["projection_verification"] = {
            "coordinate_system": overlay_manifest.get("coordinate_system"),
            "frames": overlay_manifest.get("frames", []),
            "note": "点击定位前用于确认透视内参、全景朝向与 LiDAR 投影一致性的核验图。",
        }

    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    transforms_path.write_text(
        json.dumps(transforms, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"场景清单已更新：{manifest_path}")


if __name__ == "__main__":
    main()
