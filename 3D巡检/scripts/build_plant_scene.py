"""Build the Zone A plant-room scene from multi-view VGGT depth maps.

Inputs are batched VGGT-1B runs over perspective crops of the four IRIS-v2
stations (PANO_CHOP_1018/1019/1027/1028) rendered towards several targets in the
plant room.  For every view this script

1. takes the camera pose from the calibrated IRIS panorama/crop geometry
   (``iris2_geometry.build_metric_camera``) instead of the VGGT pose head,
2. calibrates one scalar depth scale per view against the IRIS LiDAR reference
   (the only fitted parameter; no point-cloud registration / ICP),
3. unprojects the VGGT depth map to metric coordinates with the VGGT intrinsics
   of that view (kept in the depth cache so a pixel click stays consistent),
4. fuses all views in the Three.js display frame with voxel averaging, spread /
   neighbour checks, optional cross-view support and an optional LiDAR
   proximity filter,
5. writes a ready-to-serve scene directory (``cloud.ply``, merged metric depth
   cache, cameras, manifest).

It also records the VGGT pose-head similarity check (camera centres + crop
orientation) per batch for provenance, without using that pose downstream.
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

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
PLY_TYPES = {
    "char": "i1",
    "uchar": "u1",
    "short": "<i2",
    "ushort": "<u2",
    "int": "<i4",
    "uint": "<u4",
    "float": "<f4",
    "float32": "<f4",
    "double": "<f8",
    "float64": "<f8",
}
D_R = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, -1.0, 0.0]], dtype=np.float64)
ORIGIN = g.display_origin_iris_m()
D_T = np.array([-ORIGIN[0], -ORIGIN[2], ORIGIN[1]], dtype=np.float64)
LOCALIZATION_LIDAR_PATH = "data/scenes/iris2-zoneA-valve/localization_lidar.npy"


# --------------------------------------------------------------------------- IO


def read_ply_xyz_rgb(path: Path) -> tuple[np.ndarray, np.ndarray]:
    props: list[tuple[str, str]] = []
    count = 0
    offset = 0
    with path.open("rb") as handle:
        while True:
            raw = handle.readline()
            if not raw:
                raise ValueError(f"PLY 缺少 end_header：{path}")
            line = raw.decode("ascii", "ignore").strip()
            if line.startswith("element vertex"):
                count = int(line.split()[-1])
            elif line.startswith("property"):
                parts = line.split()
                if len(parts) == 3 and parts[1] != "list":
                    props.append((parts[2], parts[1]))
            elif line == "end_header":
                offset = handle.tell()
                break
    fields = []
    for name, ptype in props:
        if ptype not in PLY_TYPES:
            raise ValueError(f"不支持的 PLY 属性类型：{ptype}")
        fields.append((name, PLY_TYPES[ptype]))
    data = np.memmap(
        path, dtype=np.dtype(fields), mode="r", offset=offset, shape=(count,)
    )
    names = set(data.dtype.names or ())
    for required in ("x", "y", "z", "red", "green", "blue"):
        if required not in names:
            raise ValueError(f"PLY 缺少属性 {required}：{path}")
    xyz = np.stack(
        [
            np.asarray(data["x"], np.float64),
            np.asarray(data["y"], np.float64),
            np.asarray(data["z"], np.float64),
        ],
        axis=1,
    )
    rgb = np.stack(
        [
            np.asarray(data["red"], np.uint8),
            np.asarray(data["green"], np.uint8),
            np.asarray(data["blue"], np.uint8),
        ],
        axis=1,
    )
    return xyz, rgb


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


def display_to_iris(points: np.ndarray) -> np.ndarray:
    """Inverse of display=(x-ox, z-oz, -(y-oy))."""
    iris = np.empty_like(points)
    iris[:, 0] = points[:, 0] + ORIGIN[0]
    iris[:, 1] = ORIGIN[1] - points[:, 2]
    iris[:, 2] = points[:, 1] + ORIGIN[2]
    return iris


def iris_to_display(points: np.ndarray) -> np.ndarray:
    return points @ D_R.T + D_T


# -------------------------------------------------------------------- geometry


def rotation_angle(R: np.ndarray) -> float:
    value = (float(np.trace(R)) - 1.0) / 2.0
    return math.degrees(math.acos(max(-1.0, min(1.0, value))))


def similarity_from_poses(
    R_vggt: list[np.ndarray],
    C_vggt: np.ndarray,
    R_metric: list[np.ndarray],
    S_metric: np.ndarray,
) -> dict[str, Any]:
    """Similarity check of the VGGT pose head (centres + orientations)."""
    n = len(R_vggt)
    cov = np.zeros((3, 3), dtype=np.float64)
    for a, b in zip(R_vggt, R_metric):
        cov += a @ b.T
    u, _, vt = np.linalg.svd(cov)
    d = float(np.sign(np.linalg.det(vt.T @ u.T)))
    R_g = vt.T @ np.diag([1.0, 1.0, d]) @ u.T
    angle_errors = [rotation_angle(b.T @ (R_g @ a)) for a, b in zip(R_vggt, R_metric)]
    distances_v, distances_m = [], []
    for i in range(n):
        for j in range(i + 1, n):
            dv = float(np.linalg.norm(C_vggt[i] - C_vggt[j]))
            dm = float(np.linalg.norm(S_metric[i] - S_metric[j]))
            if dv > 1e-9:
                distances_v.append(dv)
                distances_m.append(dm)
    dv = np.asarray(distances_v, dtype=np.float64)
    dm = np.asarray(distances_m, dtype=np.float64)
    scale = float((dm * dv).sum() / max((dv * dv).sum(), 1e-12))
    aligned = (scale * (R_g @ C_vggt.T)).T + (
        S_metric.mean(axis=0) - scale * (R_g @ C_vggt.mean(axis=0))
    )
    center_residuals = np.linalg.norm(aligned - S_metric, axis=1)
    ratios = dm / np.maximum(dv, 1e-12)
    median_ratio = float(np.median(ratios)) if len(ratios) else float("nan")
    return {
        "pose_head_similarity_scale_m_per_unit": round(scale, 4),
        "pose_head_center_rms_m": round(
            float(np.sqrt(np.mean(center_residuals**2))), 4
        ),
        "pose_head_angle_mean_error_deg": round(float(np.mean(angle_errors)), 3),
        "pose_head_ratio_relative_spread": (
            round(float((ratios.max() - ratios.min()) / median_ratio), 4)
            if median_ratio > 0
            else None
        ),
    }


# --------------------------------------------------------------- voxel helpers


class VoxelIndex:
    """Sorted voxel-code index for cheap 3x3x3 neighbourhood membership queries."""

    def __init__(self, cloud: np.ndarray, cell: float):
        coords = np.floor(cloud / cell).astype(np.int64)
        self.mins = coords.min(axis=0)
        self.cell = float(cell)
        sh = coords - self.mins + 2
        self.base = sh.max(axis=0) + 3
        codes = (sh[:, 0] * self.base[1] + sh[:, 1]) * self.base[2] + sh[:, 2]
        self.uniq = np.unique(codes)

    def present(self, points: np.ndarray) -> np.ndarray:
        result = np.zeros(len(points), dtype=bool)
        if len(points) == 0 or len(self.uniq) == 0:
            return result
        base = self.base
        qc = np.floor(points / self.cell).astype(np.int64) - self.mins + 2
        inside = (qc >= 1).all(axis=1) & (qc <= base - 2).all(axis=1)
        if not inside.any():
            return result
        qs = qc[inside]
        qcodes = (qs[:, 0] * base[1] + qs[:, 1]) * base[2] + qs[:, 2]
        hit = np.zeros(len(qcodes), dtype=bool)
        uniq = self.uniq
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    target = qcodes + (dx * base[1] + dy) * base[2] + dz
                    pos = np.searchsorted(uniq, target)
                    clip = np.clip(pos, 0, len(uniq) - 1)
                    hit |= (pos < len(uniq)) & (uniq[clip] == target)
        result[inside] = hit
        return result


_INDEX_CACHE: dict[tuple[int, float], VoxelIndex] = {}


def present_within(points: np.ndarray, cloud: np.ndarray, cell: float) -> np.ndarray:
    """Boolean mask: does ``cloud`` contain a point in the 3x3x3 voxel
    neighbourhood (cell size ``cell``) around each query point."""
    if len(points) == 0 or len(cloud) == 0:
        return np.zeros(len(points), dtype=bool)
    key = (id(cloud), round(float(cell), 4))
    index = _INDEX_CACHE.get(key)
    if index is None:
        index = VoxelIndex(cloud, cell)
        _INDEX_CACHE[key] = index
    return index.present(points)


def lidar_distance_stats(points: np.ndarray, lidar: np.ndarray) -> dict[str, Any]:
    radii = (0.03, 0.05, 0.10, 0.20, 0.40, 0.80)
    out: dict[str, Any] = {"radii_m": list(radii)}
    cumulative = np.zeros(len(points), dtype=bool)
    for radius in radii:
        near = present_within(points, lidar, radius)
        cumulative |= near
        out[f"within_{int(round(radius * 100))}cm"] = (
            round(float(near.mean()), 4) if len(points) else 0.0
        )
    out["beyond_max_radius"] = (
        round(float((~cumulative).mean()), 4) if len(points) else 0.0
    )
    return out


# ------------------------------------------------------------------ per view


def load_batch(scene_dir: Path, stations: dict[str, dict[str, Any]]) -> dict[str, Any]:
    scene_dir = scene_dir.resolve()
    manifest = json.loads((scene_dir / "scene.json").read_text(encoding="utf-8"))
    cameras = manifest["cameras"]
    cache = np.load(scene_dir / "camera_depth_cache.npz", allow_pickle=False)
    depth = np.asarray(cache["depth"], dtype=np.float32)
    confidence = np.asarray(cache["depth_confidence"], dtype=np.float32)
    extrinsics = np.asarray(cache["extrinsics"], dtype=np.float64)
    intrinsics = [np.asarray(K, dtype=np.float64) for K in cache["intrinsics"]]
    raw_R = [np.asarray(E[:3, :3], dtype=np.float64).T for E in extrinsics]
    raw_C = np.array(
        [-R @ np.asarray(E[:3, 3], dtype=np.float64) for R, E in zip(raw_R, extrinsics)]
    )
    views: list[dict[str, Any]] = []
    metric_rotations, metric_centers = [], []
    for index, camera in enumerate(cameras):
        pre = camera["preprocess"]
        crop = {
            "crop_direction": camera["crop_direction"],
            "output_size": [int(pre["original_width"]), int(pre["original_height"])],
            "station": camera["station"],
        }
        metric_camera = g.build_metric_camera(crop, stations[camera["station"]])
        R_metric = np.asarray(
            metric_camera["rotation_world_from_camera"], dtype=np.float64
        )
        S_metric = np.asarray(metric_camera["position_iris_m"], dtype=np.float64)
        metric_rotations.append(R_metric)
        metric_centers.append(S_metric)
        views.append(
            {
                "batch": scene_dir.name,
                "index": index,
                "camera": camera,
                "preprocess": pre,
                "K": intrinsics[index],
                "depth": depth[index],
                "confidence": confidence[index],
                "metric_camera": metric_camera,
                "R": R_metric,
                "S": S_metric,
            }
        )
    pose_check = similarity_from_poses(
        raw_R, raw_C, metric_rotations, np.asarray(metric_centers, dtype=np.float64)
    )
    pose_check.update(
        {
            "batch": scene_dir.name,
            "scene_dir": scene_dir.relative_to(ROOT).as_posix(),
            "views": len(cameras),
            "confidence_threshold": float(manifest.get("confidence_threshold", 1.0)),
        }
    )
    return {"scene_dir": scene_dir, "views": views, "pose_check": pose_check}


def valid_pixels(view: dict[str, Any], confidence_threshold: float) -> np.ndarray:
    pre = view["preprocess"]
    height, width = view["depth"].shape
    top, left = int(pre["pad_top"]), int(pre["pad_left"])
    rw, rh = int(pre["resized_width"]), int(pre["resized_height"])
    mask = np.zeros((height, width), dtype=bool)
    y0, y1 = max(0, top), min(height, top + rh)
    x0, x1 = max(0, left), min(width, left + rw)
    mask[y0:y1, x0:x1] = True
    depth = view["depth"]
    confidence = view["confidence"]
    mask &= np.isfinite(depth) & (depth > 0)
    mask &= np.isfinite(confidence) & (confidence >= confidence_threshold)
    return mask


def unproject_view(
    view: dict[str, Any], ys: np.ndarray, xs: np.ndarray, scale: float
) -> np.ndarray:
    dep = view["depth"][ys, xs].astype(np.float64) * scale
    pixels = np.stack(
        [
            xs.astype(np.float64),
            ys.astype(np.float64),
            np.ones(len(xs), dtype=np.float64),
        ],
        axis=1,
    )
    cam_xyz = (pixels @ np.linalg.inv(view["K"]).T) * dep[:, None]
    return view["S"][None, :] + cam_xyz @ view["R"].T


def calibrate_view_scale(
    view: dict[str, Any],
    ys: np.ndarray,
    xs: np.ndarray,
    lidar_iris: np.ndarray,
    sample: int = 22_000,
    rng: np.random.Generator | None = None,
) -> dict[str, Any]:
    """Fit the scalar depth scale of one view against the LiDAR reference."""
    if len(xs) > sample:
        rng = rng or np.random.default_rng(7)
        pick = rng.choice(len(xs), sample, replace=False)
        ys_s, xs_s = ys[pick], xs[pick]
    else:
        ys_s, xs_s = ys, xs
    dep = view["depth"][ys_s, xs_s].astype(np.float64)
    pixels = np.stack(
        [
            xs_s.astype(np.float64),
            ys_s.astype(np.float64),
            np.ones(len(xs_s), dtype=np.float64),
        ],
        axis=1,
    )
    cam_xyz = (pixels @ np.linalg.inv(view["K"]).T) * dep[:, None]
    rotated = cam_xyz @ view["R"].T

    def score(scale: float) -> tuple[float, dict[str, float]]:
        pts = view["S"][None, :] + rotated * scale
        n3 = float(present_within(pts, lidar_iris, 0.03).mean())
        n5 = float(present_within(pts, lidar_iris, 0.05).mean())
        n10 = float(present_within(pts, lidar_iris, 0.10).mean())
        n20 = float(present_within(pts, lidar_iris, 0.20).mean())
        return n3 + 0.7 * n5 + 0.4 * n10 + 0.2 * n20, {
            "within_3cm": round(n3, 4),
            "within_5cm": round(n5, 4),
            "within_10cm": round(n10, 4),
            "within_20cm": round(n20, 4),
        }

    coarse = np.geomspace(1.0, 16.0, 31)
    best_scale, best_score = 1.0, -1.0
    for candidate in coarse:
        value, _ = score(float(candidate))
        if value > best_score:
            best_score, best_scale = value, float(candidate)
    step = best_scale * 0.08
    fine = np.linspace(best_scale - step, best_scale + step, 9)
    for candidate in fine:
        value, _ = score(float(candidate))
        if value > best_score:
            best_score, best_scale = value, float(candidate)
    _, stats = score(best_scale)
    return {
        "scale_m_per_vggt": round(best_scale, 5),
        "score": round(best_score, 4),
        **stats,
    }


def load_view_colors(view: dict[str, Any]) -> np.ndarray:
    pre = view["preprocess"]
    height, width = view["depth"].shape
    top, left = int(pre["pad_top"]), int(pre["pad_left"])
    rw, rh = int(pre["resized_width"]), int(pre["resized_height"])
    image_path = ROOT / str(view["camera"]["image"])
    image = cv2.imdecode(np.fromfile(image_path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise SystemExit(f"无法读取关键帧图像：{image_path}")
    rgb = cv2.resize(image, (rw, rh), interpolation=cv2.INTER_CUBIC)[:, :, ::-1]
    canvas = np.zeros((height, width, 3), dtype=np.uint8)
    canvas[top : top + rh, left : left + rw] = rgb
    return canvas


# ------------------------------------------------------------------------ main


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="融合多批次 VGGT 深度为 Zone A 厂房场景"
    )
    parser.add_argument(
        "--batches",
        type=Path,
        nargs="+",
        default=None,
        help="批次场景目录（每次 VGGT 推理一个）；默认 data/scenes/_plant_t* 与 _valve_vggt_raw",
    )
    parser.add_argument(
        "--output-scene",
        type=Path,
        default=ROOT / "data/scenes/iris2-zoneA-plant",
        help="输出场景目录（写入 cloud.ply / camera_depth_cache.npz / scene.json）",
    )
    parser.add_argument(
        "--lidar",
        type=Path,
        default=ROOT / "data/scenes/iris2-zoneA-valve/lidar_reference.ply",
        help="LiDAR 参考点云（展示坐标），用于逐视角尺度标定与几何质检",
    )
    parser.add_argument("--confidence-threshold", type=float, default=1.0)
    parser.add_argument(
        "--min-view-quality",
        type=float,
        default=0.35,
        help="逐视角 LiDAR 一致率（within_10cm）低于该值的视角不参与融合",
    )
    parser.add_argument("--voxel-m", type=float, default=0.01)
    parser.add_argument("--max-voxel-spread-mm", type=float, default=15.0)
    parser.add_argument("--min-voxel-count", type=int, default=2)
    parser.add_argument("--min-voxel-neighbours", type=int, default=2)
    parser.add_argument("--min-voxel-views", type=int, default=1)
    parser.add_argument(
        "--max-lidar-distance",
        type=float,
        default=0.15,
        help="丢弃距 LiDAR 参考超过该距离（米）的点（0 表示不过滤）",
    )
    parser.add_argument("--max-points", type=int, default=700_000)
    parser.add_argument(
        "--scene-camera-batches",
        nargs="*",
        default=None,
        help="写入场景清单/深度缓存的关键帧批次名及顺序（默认全部通过质检的批次）",
    )
    parser.add_argument(
        "--camera-position",
        nargs=3,
        type=float,
        default=None,
        help="场景默认相机位置（显示坐标 m）；默认取 PANO_CHOP_1018 站点位置朝向阀门",
    )
    parser.add_argument(
        "--camera-target",
        nargs=3,
        type=float,
        default=None,
        help="场景默认相机目标（显示坐标 m）；默认取阀门目标点",
    )
    parser.add_argument("--camera-max-distance", type=float, default=4.0)
    parser.add_argument("--camera-min-distance", type=float, default=0.35)
    parser.add_argument(
        "--two-view-target",
        nargs=3,
        type=float,
        default=[22.6695, 9.8683, 151.8018],
        help="双视角样本目标点（IRIS 米制）；从阀门批次帧投影得到样本像素",
    )
    parser.add_argument("--title", default="IRIS-v2 Zone A 厂房多视角 VGGT 重建场景")
    parser.add_argument("--report", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    stations = g.load_station_map()
    if args.batches:
        batch_dirs = [Path(item).resolve() for item in args.batches]
    else:
        batch_dirs = sorted((ROOT / "data/scenes").glob("_plant_t*"))
        valve_raw = ROOT / "data/scenes/_valve_vggt_raw"
        if valve_raw.is_dir():
            batch_dirs.append(valve_raw)
    batch_dirs = [item for item in batch_dirs if item.is_dir()]
    if not batch_dirs:
        raise SystemExit(
            "没有找到批次场景目录，请先运行 scripts/reconstruct_vggt.py 生成批次"
        )

    lidar_path = Path(args.lidar)
    if not lidar_path.is_file():
        raise SystemExit(f"LiDAR 参考点云不存在：{lidar_path}")
    lidar_display, _ = read_ply_xyz_rgb(lidar_path)
    lidar_iris = display_to_iris(lidar_display)
    print(f"LiDAR 参考点云：{len(lidar_iris):,} 点（{lidar_path.name}）")
    if not (ROOT / LOCALIZATION_LIDAR_PATH).is_file():
        print(f"警告：双视角定位缓存缺失 {LOCALIZATION_LIDAR_PATH}，双视角功能将不可用")

    batches = [load_batch(scene_dir, stations) for scene_dir in batch_dirs]
    pose_checks = [item["pose_check"] for item in batches]
    for check in pose_checks:
        print(
            f"[pose-head check] {check['batch']}: center RMS={check['pose_head_center_rms_m']} m, "
            f"orientation={check['pose_head_angle_mean_error_deg']}°, "
            f"scale={check['pose_head_similarity_scale_m_per_unit']} m/unit"
        )

    rng = np.random.default_rng(20260429)
    view_reports: list[dict[str, Any]] = []
    point_parts: list[np.ndarray] = []
    rgb_parts: list[np.ndarray] = []
    view_parts: list[np.ndarray] = []
    kept_views: list[dict[str, Any]] = []
    view_counter = 0
    for batch in batches:
        for view in batch["views"]:
            mask = valid_pixels(view, args.confidence_threshold)
            ys, xs = np.nonzero(mask)
            if len(xs) < 500:
                continue
            calibration = calibrate_view_scale(view, ys, xs, lidar_iris, rng=rng)
            entry = {
                "batch": view["batch"],
                "frame": view["index"],
                "station": view["camera"].get("station"),
                "hfov_deg": (view["camera"].get("crop_direction") or {}).get(
                    "hfov_deg"
                ),
                "valid_pixels": int(len(xs)),
                **calibration,
            }
            view_reports.append(entry)
            print(
                f"  {view['batch']}#{view['index']} {entry['station']} s={calibration['scale_m_per_vggt']:.3f} "
                f"near3/5/10/20cm={calibration['within_3cm']:.2f}/{calibration['within_5cm']:.2f}/"
                f"{calibration['within_10cm']:.2f}/{calibration['within_20cm']:.2f}"
            )
            if calibration["within_10cm"] < args.min_view_quality:
                entry["skipped"] = "low_lidar_agreement"
                continue
            points_iris = unproject_view(view, ys, xs, calibration["scale_m_per_vggt"])
            colors = load_view_colors(view)
            point_parts.append(iris_to_display(points_iris).astype(np.float32))
            rgb_parts.append(colors[ys, xs])
            view_parts.append(np.full(len(xs), view_counter, dtype=np.int32))
            view_counter += 1
            entry["fused_view_id"] = view_counter - 1
            kept_views.append(
                {
                    "batch": view["batch"],
                    "frame": view["index"],
                    "camera": view["camera"],
                    "preprocess": view["preprocess"],
                    "K": view["K"],
                    "depth_m": (view["depth"] * calibration["scale_m_per_vggt"]).astype(
                        np.float32
                    ),
                    "confidence": view["confidence"],
                    "R": view["R"],
                    "S": view["S"],
                    "metric_camera": view["metric_camera"],
                    "scale_m_per_vggt": calibration["scale_m_per_vggt"],
                }
            )

    if not point_parts:
        raise SystemExit("没有通过质检的视角，未生成场景")
    points = np.concatenate(point_parts, axis=0)
    rgb = np.concatenate(rgb_parts, axis=0)
    views = np.concatenate(view_parts, axis=0)
    print(
        f"已标定视角 {view_counter} / {len(view_reports)}，原始候选点 {len(points):,}"
    )
    pre_lidar_sample = points
    if len(pre_lidar_sample) > 250_000:
        pick = np.sort(rng.choice(len(pre_lidar_sample), 250_000, replace=False))
        pre_lidar_sample = pre_lidar_sample[pick]
    pre_fusion_stats = lidar_distance_stats(pre_lidar_sample, lidar_display)
    print(
        "原始点云到 LiDAR 距离分布：", json.dumps(pre_fusion_stats, ensure_ascii=False)
    )

    # Voxel fusion in display coordinates.
    coords = np.floor(points / args.voxel_m).astype(np.int64)
    mins = coords.min(axis=0)
    sh = coords - mins + 1
    base = sh.max(axis=0) + 2
    code = (sh[:, 0] * base[1] + sh[:, 1]) * base[2] + sh[:, 2]
    uniq, inverse, counts = np.unique(code, return_inverse=True, return_counts=True)
    n_vox = len(uniq)
    sum_xyz = np.zeros((n_vox, 3), dtype=np.float64)
    sum_rgb = np.zeros((n_vox, 3), dtype=np.float64)
    for axis in range(3):
        sum_xyz[:, axis] = (
            np.bincount(inverse, weights=points[:, axis], minlength=n_vox) / counts
        )
        sum_rgb[:, axis] = (
            np.bincount(inverse, weights=rgb[:, axis], minlength=n_vox) / counts
        )
    diff = points - sum_xyz[inverse]
    dist = np.sqrt((diff * diff).sum(axis=1))
    spread = np.zeros(n_vox, dtype=np.float64)
    np.maximum.at(spread, inverse, dist)
    pair_codes = np.unique(inverse.astype(np.int64) * max(view_counter, 1) + views)
    view_count = np.bincount(pair_codes // max(view_counter, 1), minlength=n_vox)
    neighbour = np.zeros(n_vox, dtype=np.int32)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                if dx == 0 and dy == 0 and dz == 0:
                    continue
                target = uniq + (dx * base[1] + dy) * base[2] + dz
                pos = np.searchsorted(uniq, target)
                clip = np.clip(pos, 0, n_vox - 1)
                neighbour += ((pos < n_vox) & (uniq[clip] == target)).astype(np.int32)
    keep = (
        (counts >= args.min_voxel_count)
        & (spread <= args.max_voxel_spread_mm / 1000.0)
        & (neighbour >= args.min_voxel_neighbours)
        & (view_count >= args.min_voxel_views)
    )
    fused = sum_xyz[keep]
    fused_rgb = np.clip(sum_rgb[keep], 0, 255).astype(np.uint8)
    fused_spread = spread[keep]
    print(
        f"体素融合：{n_vox:,} 体素，保留 {len(fused):,}（count≥{args.min_voxel_count}，"
        f"spread≤{args.max_voxel_spread_mm} mm，邻域≥{args.min_voxel_neighbours}，视角≥{args.min_voxel_views}）"
    )
    if len(fused_spread):
        print(f"  中位离散度 {float(np.median(fused_spread) * 1000):.2f} mm")

    if args.max_lidar_distance and args.max_lidar_distance > 0 and len(fused):
        near = present_within(fused, lidar_display, args.max_lidar_distance)
        print(
            f"按 LiDAR 距离 ≤{args.max_lidar_distance} m 剔除离群点："
            f"保留 {int(near.sum()):,} / {len(fused):,}"
        )
        fused = fused[near]
        fused_rgb = fused_rgb[near]
        fused_spread = fused_spread[near]

    if len(fused) > args.max_points:
        pick = np.sort(rng.choice(len(fused), args.max_points, replace=False))
        fused = fused[pick]
        fused_rgb = fused_rgb[pick]
        fused_spread = fused_spread[pick]
        print(f"降采样到 {len(fused):,} 点")

    fused_sample = fused
    if len(fused_sample) > 250_000:
        pick = np.sort(rng.choice(len(fused_sample), 250_000, replace=False))
        fused_sample = fused_sample[pick]
    post_fusion_stats = lidar_distance_stats(fused_sample, lidar_display)
    print(
        "融合点云到 LiDAR 距离分布：", json.dumps(post_fusion_stats, ensure_ascii=False)
    )
    bbox_min = fused.min(axis=0).round(4).tolist() if len(fused) else None
    bbox_max = fused.max(axis=0).round(4).tolist() if len(fused) else None
    print(f"输出点云：{len(fused):,} 点，bbox {bbox_min} → {bbox_max}")

    report: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "pose_head_checks": pose_checks,
        "views": view_reports,
        "kept_views": view_counter,
        "raw_candidate_points": int(len(points)),
        "voxel_count": int(n_vox),
        "fused_points": int(len(fused)),
        "fused_bbox_display_m": {"min": bbox_min, "max": bbox_max},
        "fused_spread_median_mm": (
            round(float(np.median(fused_spread) * 1000), 3)
            if len(fused_spread)
            else None
        ),
        "lidar_distance": {
            "before_filter": pre_fusion_stats,
            "after_filter": post_fusion_stats,
        },
        "params": {
            "confidence_threshold": args.confidence_threshold,
            "min_view_quality": args.min_view_quality,
            "voxel_m": args.voxel_m,
            "max_voxel_spread_mm": args.max_voxel_spread_mm,
            "min_voxel_count": args.min_voxel_count,
            "min_voxel_neighbours": args.min_voxel_neighbours,
            "min_voxel_views": args.min_voxel_views,
            "max_lidar_distance": args.max_lidar_distance,
            "max_points": args.max_points,
        },
    }

    if not args.dry_run:
        output_scene = args.output_scene.resolve()
        output_scene.mkdir(parents=True, exist_ok=True)
        cloud_path = output_scene / "cloud.ply"
        write_binary_ply(
            cloud_path,
            fused.astype(np.float32),
            fused_rgb,
            "Zone A plant room: multi-view VGGT depth + IRIS station poses + per-view depth scale calibrated to LiDAR; display coords",
        )
        # Scene cameras: selection of the fused views (order follows the request).
        wanted_batches = list(args.scene_camera_batches or [])
        if wanted_batches:
            scene_views = []
            for name in wanted_batches:
                scene_views.extend(item for item in kept_views if item["batch"] == name)
        else:
            scene_views = list(kept_views)
        if not scene_views:
            scene_views = list(kept_views)
        extrinsics_list, intrinsics_list, depth_list, conf_list = [], [], [], []
        camera_records = []
        keyframe_dir = output_scene / "keyframes"
        keyframe_dir.mkdir(parents=True, exist_ok=True)
        for index, item in enumerate(scene_views):
            R_wc_disp = D_R @ item["R"]
            C_disp = D_R @ item["S"] + D_T
            R_cw = R_wc_disp.T
            extrinsics = np.hstack([R_cw, (-R_cw @ C_disp)[:, None]])
            extrinsics_list.append(extrinsics)
            intrinsics_list.append(item["K"])
            depth_list.append(item["depth_m"])
            conf_list.append(item["confidence"])
            camera = item["camera"]
            source_image = ROOT / str(camera["image"])
            keyframe_path = keyframe_dir / f"frame_{index:03d}.jpg"
            shutil.copy2(source_image, keyframe_path)
            camera_records.append(
                {
                    "image": keyframe_path.relative_to(ROOT).as_posix(),
                    "source_crop_file": str(camera["image"]),
                    "station": camera.get("station"),
                    "original_panorama": camera.get("original_panorama"),
                    "crop_direction": camera.get("crop_direction"),
                    "crop_rect_panorama": camera.get("crop_rect_panorama"),
                    "source_dataset": camera.get("source_dataset", "IRIS-v2 Zone A"),
                    "preprocess": item["preprocess"],
                    "intrinsics": camera["intrinsics"],
                    "extrinsics_camera_from_world": extrinsics.astype(float).tolist(),
                    "metric_aligned_extrinsics": True,
                    "depth_cache_index": index,
                    "metric_camera": item["metric_camera"],
                    "view_batch": item["batch"],
                    "depth_scale_m_per_vggt": item["scale_m_per_vggt"],
                }
            )
        np.savez_compressed(
            output_scene / "camera_depth_cache.npz",
            extrinsics=np.asarray(extrinsics_list, dtype=np.float32),
            intrinsics=np.asarray(intrinsics_list, dtype=np.float32),
            depth=np.asarray(depth_list, dtype=np.float32),
            depth_confidence=np.asarray(conf_list, dtype=np.float32),
        )
        (output_scene / "pixel_transforms.json").write_text(
            json.dumps(camera_records, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        # Default interior camera preset (station 1018 looking at the valve area).
        station_1018 = g.iris_to_display(stations["PANO_CHOP_1018"]["translation_m"])
        valve_display = g.iris_to_display(args.two_view_target)
        # Default: an interior view offset ~3.7 m to the south-west of the valve
        # area (keeps the red column plus surrounding pipes / tanks in frame).
        default_preset_position = [
            valve_display[0] - 2.657,
            valve_display[1] + 0.369,
            valve_display[2] - 2.546,
        ]
        preset_position = [
            round(float(v), 4)
            for v in (args.camera_position or default_preset_position)
        ]
        preset_target = [
            round(float(v), 4) for v in (args.camera_target or valve_display)
        ]
        camera_preset = {
            "position": preset_position,
            "target": preset_target,
            "min_distance": float(args.camera_min_distance),
            "max_distance": float(args.camera_max_distance),
            "radius_m": 4.2,
            "note": "室内巡检视角（阀门区域西南侧，距阀门约 3.7 m）朝向阀门区域；限制环绕距离避免相机离开重建范围。",
        }
        # Two-view sample: project the valve target into two valve-batch frames.
        two_view_sample: dict[str, Any] | None = None
        valve_pair = [
            (index, item)
            for index, item in enumerate(scene_views)
            if item["batch"] == "_valve_vggt_raw"
        ]
        if len(valve_pair) >= 2:
            px = []
            for index, item in valve_pair[:2]:
                mc = item["metric_camera"]
                R_wc = np.asarray(mc["rotation_world_from_camera"], dtype=np.float64)
                S = np.asarray(mc["position_iris_m"], dtype=np.float64)
                K = np.asarray(mc["intrinsics"], dtype=np.float64)
                cam = R_wc.T @ (np.asarray(args.two_view_target, dtype=np.float64) - S)
                if cam[2] <= 1e-6:
                    px = []
                    break
                uvw = K @ cam
                px.append(
                    [
                        int(round(float(uvw[0] / uvw[2]))),
                        int(round(float(uvw[1] / uvw[2]))),
                    ]
                )
            if len(px) == 2:
                two_view_sample = {
                    "label": "阀门/红色立柱区域（站点 PANO_CHOP_1018 + PANO_CHOP_1019）",
                    "frame_a": valve_pair[0][0],
                    "frame_b": valve_pair[1][0],
                    "station_a": valve_pair[0][1]["camera"].get("station"),
                    "station_b": valve_pair[1][1]["camera"].get("station"),
                    "pixel_a": px[0],
                    "pixel_b": px[1],
                    "target_iris_m": [float(v) for v in args.two_view_target],
                    "source": "按 IRIS 站姿与裁切内参将阀门目标点投影到两幅相邻站裁切图的整数像素，供缓存/开发模式复现同一人工点击。",
                }
                if len(valve_pair) >= 3:
                    two_view_sample["mismatch_frame_a"] = valve_pair[1][0]
                    two_view_sample["mismatch_pixel_a"] = list(px[1])
                    two_view_sample["mismatch_frame_b"] = valve_pair[2][0]
                    two_view_sample["mismatch_pixel_b"] = [300, 300]
        manifest = {
            "title": args.title,
            "source": (
                "IRIS-v2 Zone A 四个相邻站点（PANO_CHOP_1018/1019/1027/1028）的全景多目标透视裁切，"
                "官方 VGGT-1B（CPU）分批推理；相机位姿取 IRIS 站点+裁切几何，深度按 LiDAR 参考逐视角标定尺度后体素融合"
            ),
            "scene_type": "vggt-inference",
            "model": "facebook/VGGT-1B",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "inference": {
                "device": "cpu",
                "batches": [item["pose_check"]["batch"] for item in batches],
                "views": len(view_reports),
                "fused_views": view_counter,
                "scene_cameras": len(camera_records),
            },
            "scale_status": (
                "VGGT 深度尺度按 IRIS 站点位姿与 LiDAR 参考逐视角标定后融合；"
                "无独立控制点，属站位置信/参考一致性校准，非绝对测量精度标定"
            ),
            "coordinate_system": "与 LiDAR 巡检底图一致的 Three.js 显示坐标（Y 向上，单位 m）",
            "display_transform": {
                "origin_iris_m": ORIGIN,
                "formula": "display=(x-ox, z-oz, -(y-oy))；Three.js Y 向上",
            },
            "camera_preset": camera_preset,
            "two_view_sample": two_view_sample,
            "point_cloud": cloud_path.relative_to(ROOT).as_posix(),
            "point_count": int(len(fused)),
            "demo": False,
            "confidence_threshold": args.confidence_threshold,
            "cameras": camera_records,
            "pixel_transforms": "pixel_transforms.json",
            "depth_cache": (output_scene / "camera_depth_cache.npz")
            .relative_to(ROOT)
            .as_posix(),
            "alignment": {
                "camera_pose_source": "IRIS 站姿 + 全景裁切几何（iris2_geometry.build_metric_camera），未使用 VGGT 位姿头",
                "depth_scale_calibration": "逐视角在 518×518 模型像素网格上用 VGGT 深度反投影，搜索使 LiDAR 参考一致率最高的标量尺度",
                "pose_head_checks": pose_checks,
            },
            "scale_calibration": {
                "per_view_scales": {
                    f"{r['batch']}#{r['frame']}": r["scale_m_per_vggt"]
                    for r in view_reports
                }
            },
            "point_cloud_filter": {
                "confidence_threshold": args.confidence_threshold,
                "min_view_quality_within10cm": args.min_view_quality,
                "voxel_fusion_m": args.voxel_m,
                "max_voxel_spread_mm": args.max_voxel_spread_mm,
                "min_voxel_count": args.min_voxel_count,
                "min_voxel_neighbours": args.min_voxel_neighbours,
                "max_lidar_distance_m": args.max_lidar_distance,
                "voxel_count": int(n_vox),
                "kept_voxels": int(len(fused)),
            },
            "point_cloud_provenance": {
                "id": "vggt-multiview-plant-fused",
                "label": "VGGT-1B 多视角深度融合厂房点云（IRIS 站姿 + LiDAR 尺度标定）",
                "source": "IRIS-v2 站点 PANO_CHOP_1018/1019/1027/1028 全景的多个目标透视裁切（全部批次合并）",
                "filter_method": (
                    f"补边像素剔除 + 深度置信度 ≥{args.confidence_threshold} + 逐视角 LiDAR 尺度标定"
                    f"（within_10cm 一致率 ≥{args.min_view_quality}） + {args.voxel_m * 1000:.0f} mm 体素融合"
                    f"（离散度 ≤{args.max_voxel_spread_mm:.0f} mm，邻域 ≥{args.min_voxel_neighbours}）"
                    + (
                        f" + LiDAR 距离 ≤{args.max_lidar_distance} m 离群剔除"
                        if args.max_lidar_distance and args.max_lidar_distance > 0
                        else ""
                    )
                ),
                "pose_source": "相机位姿来自 IRIS 实测站点位置与标定的全景-裁切几何；未使用 VGGT 位姿头估计",
                "scale_status": "逐视角深度尺度按 LiDAR 参考标定（非绝对精度标定）",
            },
            "reference_lidar": {
                "label": "LiDAR 米制参考（IRIS-v2 Zone A）",
                "path": lidar_path.resolve().relative_to(ROOT.resolve()).as_posix(),
                "source": "zoneA_lidar_density_10pct_full.ply",
                "original_point_count": 20018306,
                "point_count": int(len(lidar_display)),
                "sampling": "固定随机种子 20260429 均匀抽样 1,200,000 点，转换到 Three.js Y-up 展示坐标（米）",
                "coordinate_system": "IRIS 米制世界坐标 → Three.js 展示坐标（x=x-ox, y=z-oz, z=-(y-oy)，单位 m）",
                "units": "m",
                "aligned": True,
                "scale_calibrated": True,
                "bbox_min_display_m": [
                    round(float(v), 4) for v in lidar_display.min(axis=0)
                ],
                "bbox_max_display_m": [
                    round(float(v), 4) for v in lidar_display.max(axis=0)
                ],
                "note": "LiDAR 与双视角相机在 IRIS 米制世界坐标下对齐；VGGT 多视角点云用同一坐标系并通过逐视角 LiDAR 尺度标定对齐，用于重建对照入口，默认巡检仍使用彩色 LiDAR 实扫。",
            },
            "localization_lidar": {
                "path": LOCALIZATION_LIDAR_PATH,
                "coordinate_system": "IRIS 米制世界坐标（X/Y 水平，Z 向上，单位 m）",
                "units": "m",
                "point_count": 5000000,
                "source_ply": "data/raw/iris2/zoneA_lidar_density_10pct_full.ply",
                "source_point_count": 20018306,
                "sampling": "固定随机种子 20260429 均匀抽样 5,000,000 点（float32，米）；与阀门场景共用同一份 IRIS-v2 Zone A 实扫缓存",
                "note": "双视角独立射线求交使用的米制 LiDAR 定位缓存（复用 iris2-zoneA-valve/localization_lidar.npy）。",
            },
            "warning": "VGGT 深度尺度由 LiDAR 参考逐视角标定并做一致性筛选；点云仅作重建演示/对照，不报告绝对测量精度。",
            "devices": [],
        }
        (output_scene / "scene.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        report_path = args.report or (output_scene / "plant_build_report.json")
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"已写入场景：{output_scene}")
        print(f"报告：{report_path}")
    else:
        print(
            json.dumps(
                {k: v for k, v in report.items() if k not in ("views",)},
                ensure_ascii=False,
            )[:1500]
        )


if __name__ == "__main__":
    main()
