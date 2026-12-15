"""Analyze common visibility of the valve-region crops (4 adjacent IRIS-v2 stations).

For each perspective crop derived from an equirectangular ZF panorama we build the
metric camera (scripts/iris2_geometry.py), project the Zone A LiDAR into the crop
with a nearest-depth z-buffer, and compute:
- per-view LiDAR projected pixel coverage;
- the 3D region visible in all views (no foreground occlusion in any view);
- pixel bounding boxes of the common region in every view;
- an input montage for visual QA.

The result is stored in the crop manifest and in a separate JSON report.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import iris2_geometry as g


def load_lidar_sample(max_points: int) -> np.ndarray:
    mem, _ = g.load_lidar_memmap()
    total = len(mem)
    if total <= max_points:
        indices = np.arange(total, dtype=np.int64)
    else:
        rng = np.random.default_rng(20260429)
        indices = np.sort(rng.choice(total, size=max_points, replace=False))
    xyz = np.empty((len(indices), 3), dtype=np.float64)
    chunk = 400_000
    for start in range(0, len(indices), chunk):
        end = min(start + chunk, len(indices))
        sample = mem[indices[start:end]]
        xyz[start:end, 0] = sample["x"] / 1000.0
        xyz[start:end, 1] = sample["y"] / 1000.0
        xyz[start:end, 2] = sample["z"] / 1000.0
    del mem
    return xyz


def project(
    xyz: np.ndarray, metric: dict, width: int, height: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    K = np.asarray(metric["intrinsics"], dtype=float)
    R = np.asarray(metric["rotation_world_from_camera"], dtype=float)
    position = np.asarray(metric["position_iris_m"], dtype=float)
    rel = xyz - position[None, :]
    cam_x = rel @ R[:, 0]
    cam_y = rel @ R[:, 1]
    cam_z = rel @ R[:, 2]
    valid = (cam_z > 0.25) & (cam_z < 25.0)
    fx, fy, cx, cy = K[0, 0], K[1, 1], K[0, 2], K[1, 2]
    u = fx * cam_x / np.maximum(cam_z, 1e-9) + cx
    v = fy * cam_y / np.maximum(cam_z, 1e-9) + cy
    ui = np.rint(u).astype(np.int64)
    vi = np.rint(v).astype(np.int64)
    inside = valid & (ui >= 0) & (ui < width) & (vi >= 0) & (vi < height)
    depth = np.full(width * height, np.inf, dtype=np.float32)
    lin = vi[inside] * width + ui[inside]
    # nearest depth per pixel (use minimum via ufunc.at on reversed order)
    order = np.argsort(-cam_z[inside])
    depth[lin[order]] = cam_z[inside][order].astype(np.float32)
    return ui, vi, cam_z, inside, depth.reshape(height, width)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--crops-dir", type=Path, default=ROOT / "data/raw/iris2/crops_valve"
    )
    parser.add_argument("--max-points", type=int, default=2_000_000)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT
        / "data/scenes/iris2-zoneA-valve/verification/common_visibility.json",
    )
    parser.add_argument(
        "--montage",
        type=Path,
        default=ROOT
        / "data/scenes/iris2-zoneA-valve/verification/valve_views_montage.jpg",
    )
    args = parser.parse_args()
    manifest_path = args.crops_dir / "crop_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    stations = g.load_station_map()
    xyz = load_lidar_sample(args.max_points)
    print(f"LiDAR sample: {len(xyz):,} points")

    cams = []
    for crop in manifest["crops"]:
        station = stations[crop["station"]]
        metric = g.build_metric_camera(crop, station)
        width, height = int(crop["output_size"][0]), int(crop["output_size"][1])
        image = cv2.imread(str(args.crops_dir / crop["file"]), cv2.IMREAD_COLOR)
        ui, vi, cam_z, inside, depth = project(xyz, metric, width, height)
        coverage = float(np.isfinite(depth).mean())
        cams.append(
            {
                "crop": crop,
                "station": station,
                "metric": metric,
                "width": width,
                "height": height,
                "image": image,
                "ui": ui,
                "vi": vi,
                "cam_z": cam_z,
                "inside": inside,
                "depth": depth,
                "coverage": coverage,
            }
        )

    # A point is visible in a view if it projects inside the crop and no nearer
    # LiDAR point occupies the same pixel (>= 3 cm closer).
    visible_masks = []
    for cam in cams:
        ui, vi, cam_z, inside = cam["ui"], cam["vi"], cam["cam_z"], cam["inside"]
        z_at = np.full(len(xyz), np.inf, dtype=np.float32)
        z_at[inside] = cam["depth"][vi[inside], ui[inside]]
        visible = inside & (cam_z <= z_at.astype(np.float64) + 0.03)
        visible_masks.append(visible)
    common = np.ones(len(xyz), dtype=bool)
    for mask in visible_masks:
        common &= mask
    common_xyz = xyz[common]
    if len(common_xyz):
        bbox_min = common_xyz.min(axis=0).tolist()
        bbox_max = common_xyz.max(axis=0).tolist()
    else:
        bbox_min = bbox_max = None
    print(
        f"common visible points: {len(common_xyz):,} "
        f"({len(common_xyz) / len(xyz) * 100:.2f}% of LiDAR sample)"
    )

    frames = []
    panels = []
    for index, cam in enumerate(cams):
        crop = cam["crop"]
        station = stations[crop["station"]]
        width, height = cam["width"], cam["height"]
        # Common region pixel bbox in this view
        if len(common_xyz):
            ui, vi, cam_z, inside, _ = project(common_xyz, cam["metric"], width, height)
            pixel_bbox = (
                [
                    int(ui.min()),
                    int(vi.min()),
                    int(ui.max()),
                    int(vi.max()),
                ]
                if inside.any()
                else None
            )
            common_pixels = int(inside.sum())
        else:
            pixel_bbox = None
            common_pixels = 0
        # Visual QA overlay: crop + LiDAR projected edges of common region.
        preview = cam["image"].copy()
        if pixel_bbox is not None:
            cv2.rectangle(
                preview,
                (pixel_bbox[0], pixel_bbox[1]),
                (pixel_bbox[2], pixel_bbox[3]),
                (0, 230, 255),
                2,
            )
        cv2.putText(
            preview,
            f"{crop['station']} cov={cam['coverage']:.2f}",
            (12, 34),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.85,
            (0, 255, 255),
            2,
            cv2.LINE_AA,
        )
        panel = cv2.resize(preview, (512, 384))
        panels.append(panel)
        frames.append(
            {
                "station": crop["station"],
                "file": crop["file"],
                "position_iris_m": [
                    round(float(v), 4) for v in station["translation_m"]
                ],
                "crop_direction": crop["crop_direction"],
                "lidar_pixel_coverage": round(cam["coverage"], 4),
                "common_region_pixels": common_pixels,
                "common_region_pixel_bbox": pixel_bbox,
                "metric_camera": cam["metric"],
            }
        )
    if panels:
        while len(panels) % 2:
            panels.append(np.zeros_like(panels[0]))
        rows = [np.hstack(panels[i : i + 2]) for i in range(0, len(panels), 2)]
        montage = np.vstack(rows)
        args.montage.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(args.montage), montage, [cv2.IMWRITE_JPEG_QUALITY, 92])

    result = {
        "coordinate_system": "IRIS 米制世界坐标（X/Y 水平，Z 向上，单位 m）",
        "lidar_sample_points": int(len(xyz)),
        "method": "逐视角最近深度 z-buffer 可见性；共同可见 = 在所有视角成像范围内且未被更近 LiDAR 点遮挡（容差 30 mm）",
        "common_visible_point_count": int(len(common_xyz)),
        "common_visible_bbox_iris_m": {
            "min": [round(v, 4) for v in bbox_min] if bbox_min else None,
            "max": [round(v, 4) for v in bbox_max] if bbox_max else None,
        },
        "frames": frames,
        "montage": (
            args.montage.relative_to(ROOT).as_posix() if args.montage.exists() else None
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    # keep provenance in crop manifest
    manifest["visibility_analysis"] = {
        "report": args.output.relative_to(ROOT).as_posix(),
        "common_visible_point_count": result["common_visible_point_count"],
        "common_visible_bbox_iris_m": result["common_visible_bbox_iris_m"],
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for frame in frames:
        print(
            f"{frame['station']}: coverage={frame['lidar_pixel_coverage']} "
            f"common_px={frame['common_region_pixels']} bbox={frame['common_region_pixel_bbox']}"
        )
    print(f"report: {args.output}")
    print(f"montage: {args.montage}")


if __name__ == "__main__":
    main()
