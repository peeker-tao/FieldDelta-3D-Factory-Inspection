"""Project Zone A LiDAR into IRIS-v2 perspective keyframes for alignment QA.

Outputs side-by-side images: original crop, LiDAR RGB projection, and 50% blend
with LiDAR depth-edge overlay.  This is the required pre-click overlay check to
confirm camera rotation, projection direction, image scale and metric units.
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


def load_lidar_sample(max_points: int = 4_000_000):
    mem, offset = g.load_lidar_memmap()
    total = len(mem)
    if total <= max_points:
        idx = np.arange(total, dtype=np.int64)
    else:
        rng = np.random.default_rng(20260429)
        idx = np.sort(rng.choice(total, size=max_points, replace=False))
    sample = mem[idx]
    xyz = (
        np.stack([sample["x"], sample["y"], sample["z"]], axis=1).astype(np.float64)
        / 1000.0
    )
    rgb = np.stack([sample["red"], sample["green"], sample["blue"]], axis=1).astype(
        np.uint8
    )
    return xyz, rgb


def project_to_crop(
    xyz: np.ndarray,
    rgb: np.ndarray,
    metric_camera: dict,
    width: int,
    height: int,
) -> tuple[np.ndarray, np.ndarray]:
    K = np.asarray(metric_camera["intrinsics"], dtype=float)
    R = np.asarray(metric_camera["rotation_world_from_camera"], dtype=float)
    position = np.asarray(metric_camera["position_iris_m"], dtype=float)
    rel = xyz - position[None, :]
    cam_x = rel @ R[:, 0]
    cam_y = rel @ R[:, 1]
    cam_z = rel @ R[:, 2]
    valid = (cam_z > 0.25) & (cam_z < 25.0)
    fx, fy, cx, cy = K[0, 0], K[1, 1], K[0, 2], K[1, 2]
    u = fx * cam_x / np.maximum(cam_z, 1e-9) + cx
    v = fy * cam_y / np.maximum(cam_z, 1e-9) + cy
    inside = valid & (u >= 0) & (u < width) & (v >= 0) & (v < height)
    u, v, z, c = u[inside], v[inside], cam_z[inside], rgb[inside]
    order = np.argsort(-z)  # far to near; nearest wins
    u, v, z, c = u[order], v[order], z[order], c[order]
    ui, vi = u.astype(np.int32), v.astype(np.int32)
    lin = vi * width + ui
    depth = np.zeros(width * height, dtype=np.float32)
    color = np.zeros((width * height, 3), dtype=np.uint8)
    filled = np.zeros(width * height, dtype=bool)
    depth[lin] = z
    color[lin] = c[:, ::-1]  # RGB -> BGR for OpenCV
    filled[lin] = True
    return (
        depth.reshape(height, width),
        color.reshape(height, width, 3),
        filled.reshape(height, width),
    )


def make_overlay(
    crop: np.ndarray, depth: np.ndarray, lidar_bgr: np.ndarray, filled: np.ndarray
) -> np.ndarray:
    # Fill small holes in the rendered LiDAR image for a cleaner blend.
    lidar_filled = lidar_bgr.copy()
    if not filled.all():
        lidar_filled = cv2.inpaint(
            lidar_bgr, (~filled).astype(np.uint8) * 255, 3, cv2.INPAINT_TELEA
        )
    depth_clean = np.where(filled, depth, 0.0).astype(np.float32)
    depth_inpaint = cv2.inpaint(
        depth_clean, (~filled).astype(np.uint8) * 255, 3, cv2.INPAINT_TELEA
    )
    gx = cv2.Sobel(depth_inpaint, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(depth_inpaint, cv2.CV_32F, 0, 1, ksize=3)
    grad = np.sqrt(gx * gx + gy * gy)
    # Scale gradient threshold relative to typical local depth magnitude.
    threshold = max(
        0.12, float(np.percentile(grad[filled], 93)) if filled.any() else 0.12
    )
    edges = (grad > threshold).astype(np.uint8) * 255
    edges = cv2.dilate(edges, np.ones((2, 2), np.uint8))
    blend = cv2.addWeighted(crop, 0.55, lidar_filled, 0.45, 0)
    blend[edges > 0] = (0, 230, 255)  # yellow depth discontinuities
    return blend


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--crop-dir", type=Path, default=ROOT / "data/raw/iris2/crops")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "data/scenes/iris2-zoneA-metric/verification",
    )
    parser.add_argument("--max-points", type=int, default=4_000_000)
    args = parser.parse_args()
    manifest = json.loads(
        (args.crop_dir / "crop_manifest.json").read_text(encoding="utf-8")
    )
    stations = g.load_station_map()
    xyz, rgb = load_lidar_sample(args.max_points)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    summary = []
    for index, crop in enumerate(manifest["crops"]):
        station_name = crop["station"]
        station = stations[station_name]
        metric_camera = g.build_metric_camera(crop, station)
        image_path = args.crop_dir / crop["file"]
        crop_image = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
        height, width = crop_image.shape[:2]
        depth, lidar_bgr, filled = project_to_crop(
            xyz, rgb, metric_camera, width, height
        )
        overlay = make_overlay(crop_image, depth, lidar_bgr, filled)
        original_panel = cv2.resize(crop_image, (640, 480))
        lidar_panel = cv2.resize(lidar_bgr, (640, 480))
        overlay_panel = cv2.resize(overlay, (640, 480))
        cv2.putText(
            original_panel,
            f"Original {station_name}",
            (8, 24),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            (0, 255, 255),
            2,
        )
        cv2.putText(
            lidar_panel,
            "LiDAR RGB projection",
            (8, 24),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            (0, 255, 255),
            2,
        )
        cv2.putText(
            overlay_panel,
            "50% blend + LiDAR depth edges",
            (8, 24),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            (0, 255, 255),
            2,
        )
        panel = np.hstack([original_panel, lidar_panel, overlay_panel])
        output_path = args.output_dir / f"overlay_{index:02d}_{station_name}.jpg"
        cv2.imwrite(str(output_path), panel, [cv2.IMWRITE_JPEG_QUALITY, 92])
        coverage = float(filled.mean())
        summary.append(
            {
                "frame_index": index,
                "station": station_name,
                "crop_file": crop["file"],
                "original_panorama": crop["original_panorama"],
                "overlay_image": output_path.relative_to(ROOT).as_posix(),
                "lidar_projected_coverage": round(coverage, 4),
                "metric_camera": metric_camera,
            }
        )
        print(
            f"overlay {index}: {station_name} coverage={coverage:.3f} -> {output_path}"
        )
    (args.output_dir / "projection_overlay_manifest.json").write_text(
        json.dumps(
            {
                "coordinate_system": "IRIS 米制世界坐标（X/Y 水平，Z 向上，单位 m）",
                "projection": "metric pinhole camera -> crop original pixels; nearest-depth z-buffer; LiDAR RGB + depth edges",
                "frames": summary,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
