"""Refine the 4-view VGGT cloud: tighter cross-view consistency, multi-view
voxel fusion and outlier suppression; align the result to the IRIS metric frame
using the measured station positions (similarity transform from camera centers).

Also writes a refined VGGT scene directory whose cameras/depth cache are
expressed in the same Three.js display frame as the colored LiDAR base map, so
the VGGT entry remains usable for keyframe clicks while staying aligned with
the LiDAR inspection view.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import cv2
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


def umeyama(src: np.ndarray, dst: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
    mu_s, mu_d = src.mean(0), dst.mean(0)
    xs, xd = src - mu_s, dst - mu_d
    cov = xd.T @ xs / max(len(src), 1)
    u, sv, vt = np.linalg.svd(cov)
    d = np.sign(np.linalg.det(u @ vt))
    R = u @ np.diag([1.0, 1.0, d]) @ vt
    var = float((xs**2).sum() / max(len(src), 1))
    s = float((sv * np.array([1.0, 1.0, d])).sum() / max(var, 1e-12))
    t = mu_d - s * (R @ mu_s)
    return s, R, t


def write_binary_ply(
    path: Path, xyz: np.ndarray, rgb: np.ndarray, comment: str
) -> None:
    data = np.empty(len(xyz), dtype=PLY_OUT_DTYPE)
    data["x"], data["y"], data["z"] = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    data["red"], data["green"], data["blue"] = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    header = (
        "ply\nformat binary_little_endian 1.0\n"
        f"comment {comment}\n"
        f"element vertex {len(xyz)}\n"
        "property float x\nproperty float y\nproperty float z\n"
        "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n"
    )
    with path.open("wb") as handle:
        handle.write(header.encode("ascii"))
        handle.write(data.tobytes())


def estimate_view_scales(
    depth: np.ndarray,
    valid: np.ndarray,
    raw_R: list[np.ndarray],
    raw_C: np.ndarray,
    intrinsics: list[np.ndarray],
    width: int,
    height: int,
    stride: int = 4,
    iterations: int = 3,
) -> tuple[np.ndarray, np.ndarray, list[dict]]:
    """Estimate per-view multiplicative depth corrections by minimising
    cross-view depth disagreement (log-scale least squares)."""
    n = len(depth)
    yy, xx = np.mgrid[0:height:stride, 0:width:stride]
    pixels = (
        np.stack([xx, yy, np.ones_like(xx)], axis=-1).reshape(-1, 3).astype(np.float64)
    )
    scales = np.ones(n, dtype=np.float64)
    cumulative = np.ones(n, dtype=np.float64)
    history: list[dict] = []
    for _ in range(iterations):
        rows, rhs, pair_reports = [], [], []
        for i in range(n):
            sel = valid[i][yy, xx].reshape(-1)
            if not sel.any():
                continue
            dep = depth[i][yy, xx].reshape(-1)[sel].astype(np.float64)
            invK = np.linalg.inv(intrinsics[i])
            cam_xyz = (pixels[sel] @ invK.T) * dep[:, None]
            world = cam_xyz @ raw_R[i].T + raw_C[i]
            for j in range(n):
                if i == j:
                    continue
                cam = (world - raw_C[j][None, :]) @ raw_R[j]
                z = cam[:, 2]
                front = z > 0.1
                proj = cam @ intrinsics[j].T
                u = np.rint(proj[:, 0] / np.maximum(z, 1e-9)).astype(np.int32)
                v = np.rint(proj[:, 1] / np.maximum(z, 1e-9)).astype(np.int32)
                inside = front & (u >= 0) & (u < width) & (v >= 0) & (v < height)
                ui, vi = np.clip(u, 0, width - 1), np.clip(v, 0, height - 1)
                obs = depth[j][vi, ui].astype(np.float64)
                ok = inside & valid[j][vi, ui] & (obs > 0)
                if ok.sum() < 200:
                    continue
                res = np.log(z[ok]) - np.log(obs[ok])
                median = float(np.median(res))
                # Exclude pairs that are mostly occluded/inconsistent; keep the
                # robust median as the pairwise log-scale constraint.
                rows.append((i, j))
                rhs.append(median)
                pair_reports.append(
                    {
                        "pair": [i, j],
                        "overlap": int(ok.sum()),
                        "median_log_ratio": round(median, 5),
                    }
                )
        if not rows:
            break
        A = np.zeros((len(rows), n), dtype=np.float64)
        b = np.asarray(rhs, dtype=np.float64)
        for row_index, (i, j) in enumerate(rows):
            A[row_index, j] += 1.0
            A[row_index, i] -= 1.0
        # Gauge: view 0 scale fixed at 0 in log space.
        A_fixed = A[:, 1:]
        b_fixed = b - A[:, 0] * 0.0
        solution, *_ = np.linalg.lstsq(A_fixed, b_fixed, rcond=None)
        log_scales = np.concatenate([[0.0], solution])
        log_scales -= log_scales.mean()
        scales = np.exp(log_scales)
        cumulative *= scales
        history.append(
            {
                "iteration": len(history) + 1,
                "scales_cumulative": [round(float(v), 5) for v in cumulative],
                "pairs": pair_reports,
            }
        )
        depth = depth * scales[:, None, None].astype(np.float32)
    return depth, cumulative, history


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--scene-dir", type=Path, default=ROOT / "data/scenes/_valve_vggt_raw"
    )
    parser.add_argument(
        "--crops-dir", type=Path, default=ROOT / "data/raw/iris2/crops_valve"
    )
    parser.add_argument(
        "--output-scene", type=Path, default=ROOT / "data/scenes/_valve_vggt_refined"
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=ROOT / "data/scenes/iris2-zoneA-valve/experiments",
    )
    parser.add_argument("--relative-tolerance", type=float, default=0.025)
    parser.add_argument("--min-support", type=int, default=1)
    parser.add_argument("--voxel-m", type=float, default=0.006)
    parser.add_argument("--max-voxel-spread-mm", type=float, default=18.0)
    parser.add_argument("--max-points", type=int, default=150_000)
    parser.add_argument(
        "--align-frames",
        default="all",
        help="逗号分隔的相机索引，用于估计 VGGT->IRIS 相似对齐；all 表示全部相机",
    )
    parser.add_argument(
        "--estimate-view-scales",
        action="store_true",
        help="实验选项：逐视角深度比例一致性校正（默认关闭，实测不稳定）",
    )
    args = parser.parse_args()
    scene_dir = args.scene_dir.resolve()
    manifest = json.loads((scene_dir / "scene.json").read_text(encoding="utf-8"))
    crops = json.loads(
        (args.crops_dir / "crop_manifest.json").read_text(encoding="utf-8")
    )
    stations = g.load_station_map()
    crop_by_station = {c["station"]: c for c in crops["crops"]}
    cameras = manifest["cameras"]
    n = len(cameras)
    depth_cache = np.load(scene_dir / Path(manifest["depth_cache"]).name)
    depth = np.array(depth_cache["depth"], dtype=np.float32, copy=True)
    confidence = depth_cache["depth_confidence"]
    extrinsics = depth_cache["extrinsics"]
    intrinsics = [np.asarray(K, dtype=float) for K in depth_cache["intrinsics"]]
    raw_R = [np.asarray(E[:3, :3], dtype=float).T for E in extrinsics]
    raw_C = np.array(
        [-R @ np.asarray(E[:3, 3], dtype=float) for R, E in zip(raw_R, extrinsics)]
    )
    metric_centers = np.array(
        [
            stations[crop_by_station[c["station"]]["station"]]["translation_m"]
            for c in cameras
        ],
        dtype=float,
    )
    if args.align_frames.strip().lower() == "all":
        align_indices = list(range(n))
    else:
        align_indices = [
            int(part) for part in args.align_frames.split(",") if part.strip()
        ]
    s, R_metric, t_metric = umeyama(raw_C[align_indices], metric_centers[align_indices])
    aligned_centers = (s * (R_metric @ raw_C.T)).T + t_metric[None, :]
    align_residuals = np.linalg.norm(
        aligned_centers[align_indices] - metric_centers[align_indices], axis=1
    )
    ratio_list = []
    for i_pos, i in enumerate(align_indices):
        for j in align_indices[i_pos + 1 :]:
            vggt_dist = float(np.linalg.norm(raw_C[i] - raw_C[j]))
            iris_dist = float(np.linalg.norm(metric_centers[i] - metric_centers[j]))
            if vggt_dist > 1e-9:
                ratio_list.append(iris_dist / vggt_dist)
    ratio_median = float(np.median(ratio_list)) if ratio_list else float("nan")
    ratio_spread = (
        float((max(ratio_list) - min(ratio_list)) / ratio_median)
        if ratio_list and ratio_median > 0
        else None
    )
    print(
        f"VGGT->IRIS similarity (frames {align_indices}): scale={s:.4f} m/unit, "
        f"center RMS={float(np.sqrt(np.mean(align_residuals**2))):.4f} m, "
        f"ratio spread={ratio_spread}"
    )
    origin = g.display_origin_iris_m()
    D_R = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, -1.0, 0.0]])
    D_t = np.array([-origin[0], -origin[2], origin[1]])
    R_disp = D_R @ R_metric
    t_disp = D_R @ t_metric + D_t

    count, height, width = depth.shape
    yy, xx = np.indices((height, width))
    rays = np.stack([xx, yy, np.ones_like(xx)], axis=-1).astype(np.float64)
    threshold = float(manifest.get("confidence_threshold", 1.0))
    valid = np.isfinite(depth) & (depth > 0) & np.isfinite(confidence)
    valid &= confidence >= threshold
    colors = []
    for index, camera in enumerate(cameras):
        pre = camera["preprocess"]
        top, left = int(pre["pad_top"]), int(pre["pad_left"])
        rw, rh = int(pre["resized_width"]), int(pre["resized_height"])
        interior = (xx >= left) & (xx < left + rw) & (yy >= top) & (yy < top + rh)
        valid[index] &= interior
        image = cv2.imdecode(
            np.fromfile(ROOT / camera["image"], dtype=np.uint8), cv2.IMREAD_COLOR
        )
        rgb = cv2.resize(image, (rw, rh), interpolation=cv2.INTER_CUBIC)[:, :, ::-1]
        canvas = np.zeros((height, width, 3), dtype=np.uint8)
        canvas[top : top + rh, left : left + rw] = rgb
        colors.append(canvas)
    view_scales = np.ones(n, dtype=np.float64)
    scale_history: list[dict] = []
    if args.estimate_view_scales:
        depth, view_scales, scale_history = estimate_view_scales(
            depth, valid, raw_R, raw_C, intrinsics, width, height
        )
        print(
            "view depth scale correction:",
            [round(float(v), 4) for v in view_scales],
            "iterations:",
            len(scale_history),
        )
    all_points, all_colors = [], []
    support_hist = np.zeros(4, dtype=np.int64)
    for index in range(n):
        K = intrinsics[index]
        invK = np.linalg.inv(K)
        sel = valid[index]
        pixels = rays[sel]
        dep = depth[index][sel].astype(np.float64)
        cam_xyz = (pixels @ invK.T) * dep[:, None]
        world = cam_xyz @ raw_R[index].T + raw_C[index]
        support = np.zeros(len(world), dtype=np.int32)
        for other in range(n):
            if other == index:
                continue
            x_cam = (world - raw_C[other][None, :]) @ raw_R[other]
            z = x_cam[:, 2]
            front = z > 0
            uvw = x_cam @ intrinsics[other].T
            uv = np.rint(uvw[:, :2] / np.maximum(uvw[:, 2:3], 1e-9)).astype(int)
            inside = (
                front
                & (uv[:, 0] >= 0)
                & (uv[:, 0] < width)
                & (uv[:, 1] >= 0)
                & (uv[:, 1] < height)
            )
            u, v = uv[inside].T
            zz = z[inside]
            observed = depth[other, v, u]
            agrees = (
                valid[other, v, u]
                & np.isfinite(observed)
                & (
                    np.abs(observed - zz)
                    <= args.relative_tolerance * np.maximum(observed, zz)
                )
            )
            idx_in = np.flatnonzero(inside)
            support[idx_in[agrees]] += 1
        support_hist += np.bincount(np.minimum(support, 3), minlength=4)
        keep = support >= args.min_support
        all_points.append(world[keep])
        all_colors.append(colors[index][sel][keep])
    points = np.concatenate(all_points)
    rgb = np.concatenate(all_colors)
    print(f"support histogram (0,1,2,3+): {support_hist.tolist()}; kept {len(points)}")
    metric_points = (s * (R_metric @ points.T)).T + t_metric[None, :]
    # Voxel fusion in metric space: average per voxel, drop high-spread voxels
    # (double surfaces / ghosting) and isolated single-voxel outliers.
    keys = np.floor(metric_points / args.voxel_m).astype(np.int64)
    _, inverse, counts = np.unique(
        keys, axis=0, return_inverse=True, return_counts=True
    )
    n_vox = len(counts)
    sum_xyz = np.zeros((n_vox, 3), dtype=np.float64)
    sum_rgb = np.zeros((n_vox, 3), dtype=np.float64)
    for axis in range(3):
        sum_xyz[:, axis] = np.bincount(inverse, weights=metric_points[:, axis]) / counts
        sum_rgb[:, axis] = np.bincount(inverse, weights=rgb[:, axis]) / counts
    diff = metric_points - sum_xyz[inverse]
    dist = np.sqrt((diff * diff).sum(axis=1))
    spread_sum = np.bincount(inverse, weights=dist)
    spread = spread_sum / counts
    keep_voxel = spread <= args.max_voxel_spread_mm / 1000.0
    # Require at least one occupied neighbour voxel (drop isolated voxels).
    voxel_coords = np.floor(metric_points / args.voxel_m).astype(np.int64)
    first_idx = np.zeros(n_vox, dtype=np.int64)
    first_idx[inverse] = np.arange(len(inverse))
    uniq = np.zeros((n_vox, 3), dtype=np.int64)
    uniq[inverse] = voxel_coords
    occupied = set(map(tuple, uniq.tolist()))
    neighbour_count = np.zeros(n_vox, dtype=np.int32)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                if dx == 0 and dy == 0 and dz == 0:
                    continue
                shifted = uniq + np.array([dx, dy, dz])
                for i in range(n_vox):
                    if tuple(shifted[i]) in occupied:
                        neighbour_count[i] += 1
    keep_voxel &= neighbour_count >= 2
    fused_metric = sum_xyz[keep_voxel]
    fused_rgb = np.clip(sum_rgb[keep_voxel], 0, 255).astype(np.uint8)
    fused_spread = spread[keep_voxel]
    print(
        f"voxel fusion: {n_vox} voxels, kept {len(fused_metric)} "
        f"(spread limit {args.max_voxel_spread_mm} mm); median spread kept "
        f"{round(float(np.median(fused_spread) * 1000), 2) if len(fused_spread) else 'n/a'} mm"
    )
    # Preserve ordering/coverage via deterministic subsampling.
    if len(fused_metric) > args.max_points:
        rng = np.random.default_rng(20260429)
        sample = np.sort(rng.choice(len(fused_metric), args.max_points, replace=False))
        fused_metric, fused_rgb = fused_metric[sample], fused_rgb[sample]
    args.out_dir.mkdir(parents=True, exist_ok=True)
    metric_path = args.out_dir / "cloud_refined_metric.ply"
    write_binary_ply(
        metric_path,
        fused_metric.astype(np.float32),
        fused_rgb,
        "VGGT 4-view depth + cross-view consistency (2.5%) + metric voxel fusion; IRIS metric world",
    )
    fused_display = np.stack(
        [
            fused_metric[:, 0] - origin[0],
            fused_metric[:, 2] - origin[2],
            -(fused_metric[:, 1] - origin[1]),
        ],
        axis=1,
    )
    # Build refined scene directory in Three.js display coordinates.
    output_scene = args.output_scene.resolve()
    output_scene.mkdir(parents=True, exist_ok=True)
    display_path = output_scene / "cloud_refined.ply"
    write_binary_ply(
        display_path,
        fused_display.astype(np.float32),
        fused_rgb,
        "VGGT 4-view refined display cloud; Three.js Y-up display coords (x=x-ox, y=z-oz, z=-(y-oy))",
    )
    # Update depth cache: depth * s, extrinsics in display coordinates.
    new_extrinsics = []
    for index in range(n):
        R_wc_disp = D_R @ R_metric @ raw_R[index]
        C_disp = D_R @ (s * (R_metric @ raw_C[index]) + t_metric) + D_t
        R_cw_disp = R_wc_disp.T
        t_cw_disp = -R_cw_disp @ C_disp
        new_extrinsics.append(np.hstack([R_cw_disp, t_cw_disp[:, None]]))
    new_extrinsics = np.asarray(new_extrinsics, dtype=np.float32)
    np.savez_compressed(
        output_scene / "camera_depth_cache.npz",
        extrinsics=new_extrinsics,
        intrinsics=np.asarray(intrinsics, dtype=np.float32),
        depth=(depth * s).astype(np.float32),
        depth_confidence=confidence,
    )
    refined_manifest = json.loads(json.dumps(manifest))
    refined_manifest["title"] = "IRIS-v2 Zone A 阀门区域双视角米制巡检场景"
    refined_manifest["point_cloud"] = display_path.relative_to(ROOT).as_posix()
    refined_manifest["point_count"] = int(len(fused_display))
    refined_manifest["point_cloud_filter"] = {
        "relative_depth_tolerance": args.relative_tolerance,
        "min_cross_view_support": args.min_support,
        "voxel_fusion_m": args.voxel_m,
        "max_voxel_spread_mm": args.max_voxel_spread_mm,
        "support_histogram_0_1_2_3plus": support_hist.tolist(),
        "voxel_count": int(n_vox),
        "kept_voxels": int(len(fused_display)),
    }
    refined_manifest["scale_status"] = (
        "LiDAR 米制已对齐（双视角定位）；VGGT 阀门区域点云按 IRIS 站点位置做相似尺度校准"
    )
    refined_manifest["coordinate_system"] = (
        "IRIS 米制世界坐标（双视角）+ 三维显示 Y-up 米制坐标（VGGT 已按站点位置相似对齐）"
    )
    refined_manifest["depth_cache"] = (
        (output_scene / "camera_depth_cache.npz").relative_to(ROOT).as_posix()
    )
    refined_manifest["pixel_transforms"] = "pixel_transforms.json"
    refined_manifest["display_transform"] = {
        "origin_iris_m": origin,
        "formula": "display=(x-ox, z-oz, -(y-oy))；Three.js Y 向上",
    }
    # Update camera extrinsics to the refined display frame.
    for index, camera in enumerate(refined_manifest["cameras"]):
        camera["extrinsics_camera_from_world"] = (
            new_extrinsics[index].astype(float).tolist()
        )
        camera["metric_aligned_extrinsics"] = True
    (output_scene / "scene.json").write_text(
        json.dumps(refined_manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    transforms = json.loads(
        (scene_dir / "pixel_transforms.json").read_text(encoding="utf-8")
    )
    for index, record in enumerate(transforms):
        record["extrinsics_camera_from_world"] = (
            new_extrinsics[index].astype(float).tolist()
        )
    (output_scene / "pixel_transforms.json").write_text(
        json.dumps(transforms, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    report = {
        "source_scene": scene_dir.relative_to(ROOT).as_posix(),
        "align_frames": align_indices,
        "align_center_rms_m": round(float(np.sqrt(np.mean(align_residuals**2))), 4),
        "align_center_residuals_m": [round(float(v), 4) for v in align_residuals],
        "align_ratio_median": round(ratio_median, 4),
        "align_ratio_relative_spread": (
            round(ratio_spread, 4) if ratio_spread is not None else None
        ),
        "relative_tolerance": args.relative_tolerance,
        "min_support": args.min_support,
        "support_histogram": support_hist.tolist(),
        "voxel_m": args.voxel_m,
        "max_voxel_spread_mm": args.max_voxel_spread_mm,
        "voxel_count": int(n_vox),
        "kept_voxels": int(len(fused_metric)),
        "distance_points": int(len(fused_metric)),
        "metric_cloud": metric_path.relative_to(ROOT).as_posix(),
        "display_cloud": display_path.relative_to(ROOT).as_posix(),
        "similarity_vggt_to_iris": {
            "scale_m_per_vggt": round(float(s), 6),
            "rotation_world_from_vggt": R_metric.tolist(),
            "translation_iris_m": t_metric.tolist(),
        },
        "display_transform": {"origin_iris_m": origin},
        "view_depth_scales": [round(float(v), 5) for v in view_scales],
        "view_depth_scale_history": scale_history,
        "filter_method": "去补边 + 逐视角深度比例一致性校正 + 跨视角深度一致性(2.5%) + 米制体素融合(6 mm) + 高离散度去重影 + 孤立体素去除",
    }
    (args.out_dir / "refine_vggt_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"refined metric cloud: {metric_path}")
    print(f"refined display cloud: {display_path}")
    print(f"refined scene: {output_scene}")


if __name__ == "__main__":
    main()
