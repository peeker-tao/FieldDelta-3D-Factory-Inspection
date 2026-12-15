"""Known-pose multi-view stereo (plane-sweep) for the valve-region crops.

Uses the measured IRIS-v2 station poses and derived crop intrinsics/extrinsics
(no VGGT poses or depths).  Improvements over a naive plane sweep:
- local contrast / exposure normalisation per view;
- cost volume aggregated spatially (box filter) per depth hypothesis;
- sub-pixel depth refinement via parabolic interpolation;
- second pass cross-view depth consistency check and voxel fusion.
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


def normalize_image(gray: np.ndarray) -> np.ndarray:
    gray = gray.astype(np.float32)
    local_mean = cv2.blur(gray, (9, 9))
    local_sq = cv2.blur(gray * gray, (9, 9))
    local_std = np.sqrt(np.maximum(local_sq - local_mean * local_mean, 0.0))
    highpass = gray - cv2.GaussianBlur(gray, (0, 0), 5.0)
    return highpass / (local_std + 8.0)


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
    parser.add_argument("--resolution", type=int, default=384)
    parser.add_argument("--depth-min", type=float, default=0.45)
    parser.add_argument("--depth-max", type=float, default=6.0)
    parser.add_argument("--depth-steps", type=int, default=130)
    parser.add_argument("--cost-threshold", type=float, default=0.58)
    parser.add_argument("--margin-threshold", type=float, default=0.06)
    parser.add_argument("--consistency-rel", type=float, default=0.04)
    parser.add_argument("--consistency-abs", type=float, default=0.03)
    parser.add_argument("--min-consistent-views", type=int, default=1)
    parser.add_argument("--max-points", type=int, default=150_000)
    parser.add_argument("--voxel-m", type=float, default=0.007)
    parser.add_argument("--max-spread-mm", type=float, default=14.0)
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
        gray = cv2.cvtColor(image_small, cv2.COLOR_BGR2GRAY)
        norm = normalize_image(gray)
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
                "norm": norm,
                "K": K,
                "width": rw,
                "height": rh,
                "R": np.asarray(metric["rotation_world_from_camera"], dtype=np.float64),
                "C": np.asarray(metric["position_iris_m"], dtype=np.float64),
            }
        )
    depths = np.linspace(args.depth_min, args.depth_max, args.depth_steps)
    per_frame = []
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
        ref_norm = ref["norm"].reshape(-1)
        volume = np.full((args.depth_steps, len(dirs)), np.inf, dtype=np.float32)
        for depth_index, depth in enumerate(depths):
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
                value, inside = sample_bilinear(other["norm"], u, v)
                use = front & inside
                diff = np.abs(value - ref_norm)
                cost[use] += diff[use]
                valid_count[use] += 1
            enough = valid_count >= 2
            slice_map = np.where(
                enough, cost / np.maximum(valid_count, 1), np.inf
            ).reshape(h, w)
            # Aggregating inf slices with boxFilter would poison pixels near the
            # invalid border, so aggregate only finite cost values.
            finite = np.isfinite(slice_map).astype(np.float32)
            safe_map = np.where(np.isfinite(slice_map), slice_map, 0.0).astype(
                np.float32
            )
            num = cv2.boxFilter(
                safe_map, -1, (5, 5), normalize=True, borderType=cv2.BORDER_CONSTANT
            )
            den = cv2.boxFilter(
                finite, -1, (5, 5), normalize=True, borderType=cv2.BORDER_CONSTANT
            )
            smoothed = np.where(den > 0.6, num / np.maximum(den, 1e-6), np.inf)
            volume[depth_index] = smoothed.reshape(-1)
        best_index = np.argmin(volume, axis=0)
        best_cost = volume[best_index, np.arange(len(dirs))]
        tmp = volume.copy()
        tmp[best_index, np.arange(len(dirs))] = np.inf
        second_cost = np.min(tmp, axis=0)
        margin = second_cost - best_cost
        lower = np.clip(best_index - 1, 0, args.depth_steps - 1)
        upper = np.clip(best_index + 1, 0, args.depth_steps - 1)
        c0 = volume[best_index, np.arange(len(dirs))]
        c_minus = volume[lower, np.arange(len(dirs))]
        c_plus = volume[upper, np.arange(len(dirs))]
        denom = c_minus - 2.0 * c0 + c_plus
        safe = np.isfinite(denom) & (np.abs(denom) > 1e-6)
        offset = np.where(
            safe, 0.5 * (c_minus - c_plus) / np.where(safe, denom, 1.0), 0.0
        )
        offset = np.clip(offset, -0.5, 0.5)
        step = float(depths[1] - depths[0])
        best_depth = depths[best_index] + offset * step
        finite_cost = best_cost[np.isfinite(best_cost)]
        finite_margin = margin[np.isfinite(margin)]
        if len(finite_cost):
            print(
                f"MVS ref {ref['station']}: cost p10/p50/p90="
                f"{np.percentile(finite_cost, [10, 50, 90]).round(3).tolist()} "
                f"margin p50/p90={np.percentile(finite_margin, [50, 90]).round(3).tolist()}"
            )
        raw_depth = np.where(np.isfinite(best_cost), best_depth, 0.0).reshape(h, w)
        raw_keep = (
            np.isfinite(best_cost)
            & (best_cost < args.cost_threshold)
            & (margin > args.margin_threshold)
            & (best_depth > 0)
        ).reshape(h, w)
        depth_mm = np.clip(raw_depth * 1000.0, 0, 65535).astype(np.uint16)
        median_depth = cv2.medianBlur(depth_mm, 5).astype(np.float32) / 1000.0
        raw_keep &= np.abs(median_depth - raw_depth) < 0.15
        raw_keep &= median_depth > 0
        per_frame.append(
            {
                "dirs": dirs,
                "raw_depth": raw_depth,
                "median_depth": median_depth,
                "first_keep": raw_keep,
            }
        )
        stats.append(
            {
                "station": ref["station"],
                "first_pass_kept": int(raw_keep.sum()),
                "first_pass_ratio": round(float(raw_keep.mean()), 4),
            }
        )
    all_points, all_colors = [], []
    for ref_index, (ref, state) in enumerate(zip(frames, per_frame)):
        w, h = ref["width"], ref["height"]
        dirs = state["dirs"]
        keep = state["first_keep"].reshape(-1).copy()
        depth = state["median_depth"].reshape(-1)
        kept_idx = np.flatnonzero(keep)
        world = (dirs[kept_idx] * depth[kept_idx, None]) @ ref["R"].T + ref["C"][
            None, :
        ]
        agree = np.zeros(len(world), dtype=np.int32)
        for other_index, (other, other_state) in enumerate(zip(frames, per_frame)):
            if other_index == ref_index:
                continue
            cam = (world - other["C"][None, :]) @ other["R"]
            z = cam[:, 2]
            front = z > 0.1
            proj = cam @ other["K"].T
            u = np.rint(proj[:, 0] / np.maximum(z, 1e-9)).astype(np.int32)
            v = np.rint(proj[:, 1] / np.maximum(z, 1e-9)).astype(np.int32)
            inside = front & (u >= 0) & (u < w) & (v >= 0) & (v < h)
            ui, vi = np.clip(u, 0, w - 1), np.clip(v, 0, h - 1)
            observed = other_state["median_depth"][vi, ui]
            valid_other = other_state["first_keep"][vi, ui]
            tol = np.maximum(args.consistency_rel * observed, args.consistency_abs)
            agrees = (
                inside & valid_other & (observed > 0) & (np.abs(observed - z) <= tol)
            )
            agree[agrees] += 1
        final = agree >= args.min_consistent_views
        final_indices = kept_idx[final]
        kept_depth = state["median_depth"].reshape(-1)[final_indices]
        points = (dirs[final_indices] * kept_depth[:, None]) @ ref["R"].T + ref["C"][
            None, :
        ]
        colors = ref["image"].reshape(-1, 3)[final_indices][:, ::-1]
        all_points.append(points)
        all_colors.append(colors)
        stats[ref_index]["final_kept"] = int(len(points))
        stats[ref_index]["cross_view_support_mean"] = (
            round(float(agree[final].mean()), 2) if final.any() else None
        )
        print(
            f"MVS ref {ref['station']}: first {len(kept_idx)} -> consistent {len(points)} "
            f"(min views {args.min_consistent_views})"
        )
    points = np.concatenate(all_points) if all_points else np.zeros((0, 3))
    rgb = np.concatenate(all_colors) if all_colors else np.zeros((0, 3), dtype=np.uint8)
    merged_points = len(points)
    if args.voxel_m > 0 and len(points):
        keys = np.floor(points / args.voxel_m).astype(np.int64)
        _, inverse, counts = np.unique(
            keys, axis=0, return_inverse=True, return_counts=True
        )
        counts = counts.astype(np.float64)
        merged = np.zeros((len(counts), 3), dtype=np.float64)
        merged_rgb = np.zeros((len(counts), 3), dtype=np.float64)
        for axis in range(3):
            merged[:, axis] = np.bincount(inverse, weights=points[:, axis]) / counts
            merged_rgb[:, axis] = np.bincount(inverse, weights=rgb[:, axis]) / counts
        diff = points - merged[inverse]
        spread = (
            np.bincount(inverse, weights=np.sqrt((diff * diff).sum(axis=1))) / counts
        )
        keep_voxel = spread <= args.max_spread_mm / 1000.0
        points, rgb = merged[keep_voxel], np.clip(
            merged_rgb[keep_voxel], 0, 255
        ).astype(np.uint8)
        merged_points = len(points)
    if len(points) > args.max_points:
        sample = np.linspace(0, len(points) - 1, args.max_points, dtype=np.int64)
        points, rgb = points[sample], rgb[sample]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    output = args.output_dir / "cloud_mvs_known_pose_metric.ply"
    with output.open("w", encoding="ascii") as handle:
        handle.write(
            "ply\nformat ascii 1.0\ncomment known IRIS-v2 metric poses + plane-sweep MVS "
            "(normalized cost volume + cross-view depth consistency; no VGGT pose/depth)\n"
            f"element vertex {len(points)}\nproperty float x\nproperty float y\nproperty float z\n"
            "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n"
        )
        np.savetxt(
            handle, np.column_stack((points, rgb)), fmt="%.6f %.6f %.6f %d %d %d"
        )
    report = {
        "source": "已知 IRIS 位姿多视图立体（局部对比度归一化平面扫描 + 5x5 代价聚合 + 亚像素深度 + 跨视角深度一致性 + 体素融合；不使用 VGGT 位姿/深度）",
        "coordinate_system": "IRIS 米制世界坐标（X/Y 水平，Z 向上，单位 m）",
        "resolution": args.resolution,
        "depth_range_m": [args.depth_min, args.depth_max],
        "depth_steps": args.depth_steps,
        "cost_threshold": args.cost_threshold,
        "margin_threshold": args.margin_threshold,
        "consistency_rel": args.consistency_rel,
        "consistency_abs_m": args.consistency_abs,
        "min_consistent_views": args.min_consistent_views,
        "voxel_m": args.voxel_m,
        "max_spread_mm": args.max_spread_mm,
        "merged_points_after_spread_filter": int(merged_points),
        "display_points": int(len(points)),
        "frames": stats,
        "path": output.relative_to(ROOT).as_posix(),
    }
    (args.output_dir / "mvs_known_pose_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"MVS cloud: {output} ({len(points)} pts; merged {merged_points})")


if __name__ == "__main__":
    main()
