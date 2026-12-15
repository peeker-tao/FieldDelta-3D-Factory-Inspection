"""Known-pose multi-view stereo (plane-sweep) for the valve-region crops.

Uses the measured IRIS-v2 station poses and derived crop intrinsics/extrinsics
(no VGGT poses or depths).  For each reference view we sweep metric camera
depth planes, sample the other views with known metric cameras, select the
photometrically most consistent depth, and back-project to an IRIS metric point
cloud.  This is a separate reconstruction source recorded for comparison.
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


def sample_bilinear(
    gray: np.ndarray, u: np.ndarray, v: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    h, w = gray.shape
    inside = (u >= 0) & (u <= w - 1) & (v >= 0) & (v <= h - 1)
    u0 = np.floor(np.clip(u, 0, w - 1)).astype(np.int32)
    v0 = np.floor(np.clip(v, 0, h - 1)).astype(np.int32)
    u1 = np.minimum(u0 + 1, w - 1)
    v1 = np.minimum(v0 + 1, h - 1)
    wu = np.clip(u - u0, 0, 1).astype(np.float32)
    wv = np.clip(v - v0, 0, 1).astype(np.float32)
    top = gray[v0, u0] * (1 - wu) + gray[v0, u1] * wu
    bottom = gray[v1, u0] * (1 - wu) + gray[v1, u1] * wu
    value = top * (1 - wv) + bottom * wv
    return value.astype(np.float32), inside


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--crops-dir", type=Path, default=ROOT / "data/raw/iris2/crops_valve"
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "data/scenes/iris2-zoneA-valve/experiments",
    )
    parser.add_argument("--resolution", type=int, default=448)
    parser.add_argument("--depth-min", type=float, default=0.35)
    parser.add_argument("--depth-max", type=float, default=6.5)
    parser.add_argument("--depth-steps", type=int, default=120)
    parser.add_argument("--max-points", type=int, default=150_000)
    parser.add_argument("--voxel-m", type=float, default=0.006)
    args = parser.parse_args()
    manifest = json.loads(
        (args.crops_dir / "crop_manifest.json").read_text(encoding="utf-8")
    )
    stations = g.load_station_map()
    frames = []
    for crop in manifest["crops"]:
        metric = g.build_metric_camera(crop, stations[crop["station"]])
        image = cv2.imread(str(args.crops_dir / crop["file"]), cv2.IMREAD_COLOR)
        h, w = image.shape[:2]
        scale = args.resolution / float(w)
        rw, rh = int(round(w * scale)), int(round(h * scale))
        image_small = cv2.resize(image, (rw, rh), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(image_small, cv2.COLOR_BGR2GRAY).astype(np.float32)
        gray = cv2.GaussianBlur(gray, (3, 3), 0)
        K = np.asarray(metric["intrinsics"], dtype=np.float64).copy()
        K[0, 0] *= scale
        K[1, 1] *= scale
        K[0, 2] *= scale
        K[1, 2] *= scale
        frames.append(
            {
                "station": crop["station"],
                "metric": metric,
                "image": image_small,
                "gray": gray,
                "K": K,
                "width": rw,
                "height": rh,
                "R": np.asarray(metric["rotation_world_from_camera"], dtype=np.float64),
                "C": np.asarray(metric["position_iris_m"], dtype=np.float64),
            }
        )
    depths = np.linspace(args.depth_min, args.depth_max, args.depth_steps)
    all_points = []
    all_colors = []
    stats = []
    for ref_index, ref in enumerate(frames):
        w, h = ref["width"], ref["height"]
        yy, xx = np.mgrid[0:h, 0:w]
        dirs = np.stack(
            [
                (xx - ref["K"][0, 2]) / ref["K"][0, 0],
                (yy - ref["K"][1, 2]) / ref["K"][1, 1],
                np.ones_like(xx, dtype=np.float64),
            ],
            axis=-1,
        ).reshape(-1, 3)
        ref_gray = ref["gray"].reshape(-1)
        best_cost = np.full(len(dirs), np.inf, dtype=np.float32)
        second_cost = np.full(len(dirs), np.inf, dtype=np.float32)
        best_depth = np.zeros(len(dirs), dtype=np.float32)
        for depth in depths:
            world = (dirs * depth) @ ref["R"].T + ref["C"][None, :]
            cost = np.zeros(len(dirs), dtype=np.float32)
            valid_count = np.zeros(len(dirs), dtype=np.int32)
            for other_index, other in enumerate(frames):
                if other_index == ref_index:
                    continue
                cam = (world - other["C"][None, :]) @ other["R"]
                z = cam[:, 2]
                front = z > 0.1
                proj = cam @ other["K"].T
                u = proj[:, 0] / np.maximum(z, 1e-9)
                v = proj[:, 1] / np.maximum(z, 1e-9)
                value, inside = sample_bilinear(other["gray"], u, v)
                use = front & inside
                diff = np.abs(value - ref_gray)
                cost[use] += diff[use]
                valid_count[use] += 1
            enough = valid_count >= 2
            avg = np.where(enough, cost / np.maximum(valid_count, 1), np.inf)
            better = avg < best_cost
            second_cost = np.where(better, best_cost, np.minimum(second_cost, avg))
            best_cost = np.where(better, avg, best_cost)
            best_depth = np.where(better, depth, best_depth)
        margin = second_cost - best_cost
        keep = (
            np.isfinite(best_cost)
            & (best_cost < 18.0)
            & (margin > 1.5)
            & (best_depth > 0)
        )
        depth_map = best_depth.reshape(h, w)
        # Smooth depth and drop strong discontinuities / isolated pixels.
        depth_mm = np.clip(depth_map * 1000.0, 0, 65535).astype(np.uint16)
        depth_filtered = cv2.medianBlur(depth_mm, 5).astype(np.float32) / 1000.0
        keep_map = keep.reshape(h, w)
        keep_map &= np.abs(depth_filtered - depth_map) < 0.12
        grad_x = cv2.Sobel(depth_filtered, cv2.CV_32F, 1, 0, ksize=3)
        grad_y = cv2.Sobel(depth_filtered, cv2.CV_32F, 0, 1, ksize=3)
        keep_map &= np.sqrt(grad_x**2 + grad_y**2) < 0.6
        keep_flat = keep_map.reshape(-1)
        points = (dirs[keep_flat] * best_depth[keep_flat, None]) @ ref["R"].T + ref[
            "C"
        ][None, :]
        colors = ref["image"].reshape(-1, 3)[keep_flat][:, ::-1]
        all_points.append(points)
        all_colors.append(colors)
        stats.append(
            {
                "station": ref["station"],
                "kept_pixels": int(keep_flat.sum()),
                "kept_ratio": round(float(keep_flat.mean()), 4),
                "mean_best_cost": (
                    round(float(best_cost[keep_flat].mean()), 3)
                    if keep_flat.any()
                    else None
                ),
            }
        )
        print(
            f"MVS ref {ref['station']}: kept {int(keep_flat.sum())} / {len(keep_flat)} "
            f"({keep_flat.mean() * 100:.1f}%) mean cost={stats[-1]['mean_best_cost']}"
        )
    points = np.concatenate(all_points)
    rgb = np.concatenate(all_colors)
    # Voxel down-sampling (average per voxel) to merge duplicate surfaces.
    if args.voxel_m > 0 and len(points):
        keys = np.floor(points / args.voxel_m).astype(np.int64)
        _, inverse = np.unique(keys, axis=0, return_inverse=True)
        counts = np.bincount(inverse).astype(np.float64)
        merged = np.zeros((len(counts), 3), dtype=np.float64)
        for axis in range(3):
            merged[:, axis] = np.bincount(inverse, weights=points[:, axis]) / counts
        merged_rgb = np.zeros((len(counts), 3), dtype=np.float64)
        for axis in range(3):
            merged_rgb[:, axis] = np.bincount(inverse, weights=rgb[:, axis]) / counts
        points = merged
        rgb = np.clip(merged_rgb, 0, 255).astype(np.uint8)
    total_merged = len(points)
    if total_merged > args.max_points:
        sample = np.linspace(0, total_merged - 1, args.max_points, dtype=np.int64)
        points, rgb = points[sample], rgb[sample]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    output = args.output_dir / "cloud_mvs_known_pose_metric.ply"
    with output.open("w", encoding="ascii") as handle:
        handle.write(
            "ply\nformat ascii 1.0\ncomment known IRIS-v2 metric poses + plane-sweep MVS (no VGGT pose/depth)\n"
            f"element vertex {len(points)}\nproperty float x\nproperty float y\nproperty float z\n"
            "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n"
        )
        np.savetxt(
            handle, np.column_stack((points, rgb)), fmt="%.6f %.6f %.6f %d %d %d"
        )
    report = {
        "source": "已知 IRIS 位姿多视图立体（平面扫描 + 光度一致性，不使用 VGGT 位姿/深度）",
        "coordinate_system": "IRIS 米制世界坐标（X/Y 水平，Z 向上，单位 m）",
        "resolution": args.resolution,
        "depth_range_m": [args.depth_min, args.depth_max],
        "depth_steps": args.depth_steps,
        "photometric_cost_threshold": 18.0,
        "uniqueness_margin": 1.5,
        "voxel_m": args.voxel_m,
        "merged_points": int(total_merged),
        "display_points": int(len(points)),
        "frames": stats,
        "path": output.relative_to(ROOT).as_posix(),
    }
    (args.output_dir / "mvs_known_pose_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"MVS cloud: {output} ({len(points)} pts; merged {total_merged})")


if __name__ == "__main__":
    main()
