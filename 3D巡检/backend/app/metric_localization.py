"""Metric two-view same-part localization against IRIS-v2 Zone A LiDAR.

Coordinate convention (authoritative):
- IRIS world metric: right-handed, X/Y horizontal, Z up, meters.
- Each perspective keyframe derives from an equirectangular ZF panorama crop
  rendered by scripts/prepare_iris2_crops.py. Its camera uses standard CV
  pinhole axes (x right, y down, z forward) in IRIS world metric:
  world_xyz = R_world_from_camera @ camera_xyz + position_iris_m.
- LiDAR points are stored in IRIS world metric meters in the scene asset.
- Frontend display transform (Y-up local meters) is stored in scene.json; the
  backend always returns IRIS world metric coordinates plus display coords via
  the manifest transform.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

_WEIGHTED_FIELDS = (
    "unit_support",
    "unit_rms",
    "unit_incidence",
    "unit_click_center",
)

DEFAULT_THRESHOLDS: dict[str, Any] = {
    # Acceptance / consistency thresholds (tuned and documented in README/report)
    "max_gap_mm": 40.0,
    "max_cross_reproj_px": 12.0,
    "max_normal_angle_deg": 30.0,
    "min_quality": 0.25,
    "max_plane_rms_mm": 20.0,
    "max_point_to_other_plane_mm": 25.0,
    "max_fused_reproj_px": 10.0,
    "max_fused_snap_mm": 20.0,
    # Ray / local surface search parameters
    "search_radius_px": 10.0,
    "core_radius_px": 4.0,
    "layer_gap_m": 0.12,
    "fit_radius_m": 0.10,
    "min_cluster_points": 5,
    "min_plane_inliers": 10,
    "min_ray_plane_cos": 0.15,
    "max_depth_offset_mm": 120.0,
    "max_hit_center_offset_m": 0.25,
    "min_second_extent_m": 0.004,
}

THRESHOLD_RATIONALE: dict[str, str] = {
    "max_gap_mm": "用于区分现场可辨认的相邻紧固件/部件间距；同部位两视角独立落点差须明显小于该间距。按实测同部位落点差中位数（约 2.7 mm，最大约 5 mm）与最近错配样本间距（约 434 mm）之间取 40 mm，既能容纳点云采样与点击误差，又能拒绝相邻/前后景错配。",
    "max_cross_reproj_px": "两视角候选点互相重投影到对方点击像素的像素误差；1024×768 裁切图、HFOV=75° 时每像素约等于 0.075° 方向分辨，12 px 约对应 0.9°，保留点击与局部平面拟合容差。",
    "max_normal_angle_deg": "同一局部平面的法向夹角上限；允许曲面分片拟合/点击偏离造成的小角度差异，同时拒绝前景管道与背景墙面等不同朝向表面的错配。",
    "min_quality": "单视角命中质量下限，综合支撑点数、局部平面残差、射线与平面夹角、点击偏离射线中心。",
    "max_plane_rms_mm": "局部平面拟合残差上限（20 mm），超过则视为曲面/边缘/遮挡导致拟合不可靠。",
    "max_point_to_other_plane_mm": "候选点 A 到视角 B 局部平面的距离（及反向）上限，用于确认两视角命中同一局部表面。",
    "max_fused_reproj_px": "融合点重新投影到两张关键帧后与各自点击像素的误差上限。",
    "max_fused_snap_mm": "融合点从加权中点到联合局部平面的回贴距离上限，确保最终标记落在设备表面而非设备内部或空中。",
    "search_radius_px": "射线附近取点的像素半径；结合局部点云密度与点击容差设置。",
    "core_radius_px": "确定最近可见深度层的核心半径，降低轮廓边缘前景/背景混叠。",
    "layer_gap_m": "沿射线深度聚类时判定不同深度层的间隔（米）。",
    "fit_radius_m": "局部平面拟合邻域半径（米，约 10 cm），对应法兰/管壁等局部表面尺度。",
}


def merge_thresholds(overrides: dict[str, Any] | None) -> dict[str, Any]:
    merged = dict(DEFAULT_THRESHOLDS)
    if overrides:
        for key, value in overrides.items():
            if key in merged and isinstance(value, (int, float)):
                if math.isfinite(float(value)) and float(value) >= 0:
                    merged[key] = float(value)
    return merged


@dataclass
class HitResult:
    ok: bool
    reason: str
    frame_index: int
    pixel: tuple[float, float]
    hit: dict[str, Any]
    point: np.ndarray | None = None
    normal: np.ndarray | None = None
    plane_center: np.ndarray | None = None
    ray_origin: np.ndarray | None = None
    ray_direction: np.ndarray | None = None
    inlier_points: np.ndarray | None = None
    quality: float = 0.0

    def public(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "reason": self.reason,
            "frame_index": self.frame_index,
            "pixel_original": [round(self.pixel[0], 2), round(self.pixel[1], 2)],
            **{k: v for k, v in self.hit.items()},
        }


def _vec(values: Any) -> list[float]:
    return [round(float(v), 6) for v in np.asarray(values).reshape(-1)]


def _mat(values: Any) -> list[list[float]]:
    return [[round(float(v), 8) for v in row] for row in np.asarray(values)]


def validate_metric_camera(camera: dict[str, Any]) -> dict[str, Any]:
    metric = camera.get("metric_camera")
    if not isinstance(metric, dict):
        raise ValueError("关键帧缺少 metric_camera 标定字段")
    try:
        intrinsics = np.asarray(metric["intrinsics"], dtype=float)
        rotation = np.asarray(metric["rotation_world_from_camera"], dtype=float)
        position = np.asarray(metric["position_iris_m"], dtype=float)
        width = int(metric["width"])
        height = int(metric["height"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"metric_camera 字段不完整：{exc}") from exc
    if intrinsics.shape != (3, 3) or rotation.shape != (3, 3) or position.shape != (3,):
        raise ValueError("metric_camera 矩阵尺寸无效")
    if not (
        np.all(np.isfinite(intrinsics))
        and np.all(np.isfinite(rotation))
        and np.all(np.isfinite(position))
    ):
        raise ValueError("metric_camera 包含无效数值")
    if abs(float(np.linalg.det(rotation)) - 1.0) > 1e-3:
        raise ValueError("metric_camera 旋转矩阵不是有效右手正交旋转")
    if abs(float(np.linalg.det(intrinsics))) < 1e-9:
        raise ValueError("metric_camera 内参不可逆")
    return {
        "K": intrinsics,
        "R_world_from_camera": rotation,
        "position": position,
        "width": width,
        "height": height,
        "fx": float(intrinsics[0, 0]),
        "fy": float(intrinsics[1, 1]),
        "cx": float(intrinsics[0, 2]),
        "cy": float(intrinsics[1, 2]),
    }


def pixel_ray(
    camera: dict[str, Any], u: float, v: float
) -> tuple[np.ndarray, np.ndarray]:
    K = camera["K"]
    direction_cam = np.linalg.inv(K) @ np.array([u, v, 1.0], dtype=float)
    direction_world = camera["R_world_from_camera"] @ direction_cam
    direction_world /= np.linalg.norm(direction_world)
    return camera["position"].copy(), direction_world


def project_point(
    camera: dict[str, Any], point: np.ndarray
) -> tuple[float, float] | None:
    rel = np.asarray(point, dtype=float) - camera["position"]
    cam = camera["R_world_from_camera"].T @ rel
    if cam[2] <= 1e-6:
        return None
    u = camera["fx"] * cam[0] / cam[2] + camera["cx"]
    v = camera["fy"] * cam[1] / cam[2] + camera["cy"]
    return float(u), float(v)


def _fit_plane(
    points: np.ndarray, min_inliers: int
) -> tuple[np.ndarray | None, np.ndarray | None, float, np.ndarray | None, float]:
    """Robust local plane fit. Returns (normal, center, rms_m, inlier_points, ratio)."""
    if len(points) < min_inliers:
        return None, None, float("nan"), None, 0.0
    center = np.mean(points, axis=0)
    inliers = np.ones(len(points), dtype=bool)
    normal = None
    rms = float("nan")
    for _ in range(4):
        subset = points[inliers]
        if len(subset) < min_inliers:
            return None, None, float("nan"), None, 0.0
        center = np.mean(subset, axis=0)
        centered = subset - center
        cov = centered.T @ centered / max(len(subset), 1)
        try:
            eigvals, eigvecs = np.linalg.eigh(cov)
        except np.linalg.LinAlgError:
            return None, None, float("nan"), None, 0.0
        normal = eigvecs[:, 0]
        normal = normal / (np.linalg.norm(normal) + 1e-12)
        dist_all = np.abs((points - center) @ normal)
        dist_subset = dist_all[inliers]
        med = float(np.median(dist_subset))
        mad = float(np.median(np.abs(dist_subset - med)))
        threshold = max(0.008, med + 3.0 * 1.4826 * mad)
        new_inliers = dist_all <= threshold
        if new_inliers.sum() < min_inliers:
            return None, None, float("nan"), None, 0.0
        if np.array_equal(new_inliers, inliers):
            inliers = new_inliers
            break
        inliers = new_inliers
    subset = points[inliers]
    center = np.mean(subset, axis=0)
    centered = subset - center
    cov = centered.T @ centered / max(len(subset), 1)
    eigvals, eigvecs = np.linalg.eigh(cov)
    normal = eigvecs[:, 0]
    normal = normal / (np.linalg.norm(normal) + 1e-12)
    residuals = (subset - center) @ normal
    rms = float(np.sqrt(np.mean(residuals**2)))
    ratio = float(len(subset) / max(len(points), 1))
    return normal, center, rms, subset, ratio


def localize_pixel(
    lidar_xyz: np.ndarray,
    camera_raw: dict[str, Any],
    frame_index: int,
    u: float,
    v: float,
    thresholds: dict[str, Any] | None = None,
) -> HitResult:
    params = merge_thresholds(thresholds)
    try:
        camera = validate_metric_camera(camera_raw)
    except ValueError as exc:
        return HitResult(
            False,
            str(exc),
            frame_index,
            (u, v),
            {"error": str(exc)},
        )
    pixel = (float(u), float(v))
    if not (
        math.isfinite(pixel[0])
        and math.isfinite(pixel[1])
        and 0 <= pixel[0] < camera["width"]
        and 0 <= pixel[1] < camera["height"]
    ):
        return HitResult(
            False,
            "点击像素超出关键帧范围",
            frame_index,
            pixel,
            {"error": "像素越界"},
        )
    origin, ray_dir = pixel_ray(camera, pixel[0], pixel[1])
    rel = lidar_xyz - origin[None, :]
    # camera coordinates: x right, y down, z forward
    R = camera["R_world_from_camera"]
    cam_x = rel @ R[:, 0]
    cam_y = rel @ R[:, 1]
    cam_z = rel @ R[:, 2]
    valid = (cam_z > 0.25) & (cam_z < 25.0)
    if not valid.any():
        reason = "射线前方没有有效 LiDAR 点云"
        return HitResult(
            False,
            reason,
            frame_index,
            pixel,
            {
                "error": reason,
                "ray_origin_iris_m": _vec(origin),
                "ray_direction": _vec(ray_dir),
            },
            ray_origin=origin,
            ray_direction=ray_dir,
        )
    u_all = camera["fx"] * cam_x / np.maximum(cam_z, 1e-9) + camera["cx"]
    v_all = camera["fy"] * cam_y / np.maximum(cam_z, 1e-9) + camera["cy"]
    du = u_all - pixel[0]
    dv = v_all - pixel[1]
    d2 = du * du + dv * dv
    search_px = float(params["search_radius_px"])
    core_px = float(params["core_radius_px"])
    search_mask = valid & (d2 <= search_px * search_px)
    if int(search_mask.sum()) < int(params["min_cluster_points"]):
        reason = "射线附近 LiDAR 点云过疏，无法确认可见表面"
        return HitResult(
            False,
            reason,
            frame_index,
            pixel,
            {
                "error": reason,
                "candidate_points_near_ray": int(search_mask.sum()),
                "ray_origin_iris_m": _vec(origin),
                "ray_direction": _vec(ray_dir),
            },
            ray_origin=origin,
            ray_direction=ray_dir,
        )
    core_mask = search_mask & (d2 <= core_px * core_px)
    pool_mask = (
        core_mask
        if int(core_mask.sum()) >= int(params["min_cluster_points"])
        else search_mask
    )
    indices = np.flatnonzero(pool_mask)
    depths = cam_z[indices]
    order = np.argsort(depths)
    sorted_indices = indices[order]
    sorted_depths = depths[order]
    # Split along ray into depth layers; take the nearest visible layer.
    gap_limit = float(params["layer_gap_m"])
    gaps = np.diff(sorted_depths)
    split_points = np.flatnonzero(gaps > gap_limit) + 1
    boundaries = np.concatenate(([0], split_points, [len(sorted_depths)]))
    cluster_slice = None
    for idx in range(len(boundaries) - 1):
        start, end = int(boundaries[idx]), int(boundaries[idx + 1])
        if end - start >= int(params["min_cluster_points"]):
            cluster_slice = (start, end)
            break
    if cluster_slice is None:
        nearest_count = int(boundaries[1] - boundaries[0]) if len(boundaries) > 1 else 0
        reason = (
            "最近可见深度层点数不足，可能存在遮挡或点云过疏"
            if nearest_count < int(params["min_cluster_points"])
            else "未找到稳定的最近深度层"
        )
        return HitResult(
            False,
            reason,
            frame_index,
            pixel,
            {
                "error": reason,
                "candidate_points_near_ray": int(len(indices)),
                "nearest_layer_points": nearest_count,
                "ray_origin_iris_m": _vec(origin),
                "ray_direction": _vec(ray_dir),
            },
            ray_origin=origin,
            ray_direction=ray_dir,
        )
    start, end = cluster_slice
    cluster_indices = sorted_indices[start:end]
    cluster_points = lidar_xyz[cluster_indices]
    cluster_depths = cam_z[cluster_indices]
    cluster_center = np.median(cluster_points, axis=0)
    # Local surface fit around cluster center.
    fit_radius = float(params["fit_radius_m"])
    diff = lidar_xyz - cluster_center[None, :]
    dist2 = np.einsum("ij,ij->i", diff, diff)
    neighborhood = lidar_xyz[dist2 <= fit_radius * fit_radius]
    normal, plane_center, rms, inliers, inlier_ratio = _fit_plane(
        neighborhood, int(params["min_plane_inliers"])
    )
    if normal is None or plane_center is None or inliers is None:
        reason = "局部平面拟合不可靠（邻域点不足或残差过大）"
        return HitResult(
            False,
            reason,
            frame_index,
            pixel,
            {
                "error": reason,
                "neighborhood_points": int(len(neighborhood)),
                "cluster_points": int(len(cluster_indices)),
                "ray_origin_iris_m": _vec(origin),
                "ray_direction": _vec(ray_dir),
            },
            ray_origin=origin,
            ray_direction=ray_dir,
        )
    plane_rms_mm = rms * 1000.0
    if plane_rms_mm > float(params["max_plane_rms_mm"]):
        reason = (
            f"局部平面拟合残差 {plane_rms_mm:.1f} mm 超过阈值 "
            f"{float(params['max_plane_rms_mm']):.0f} mm（疑似曲面或边缘）"
        )
        return HitResult(
            False,
            reason,
            frame_index,
            pixel,
            {
                "error": reason,
                "neighborhood_points": int(len(neighborhood)),
                "inlier_points": int(len(inliers)),
                "inlier_ratio": round(inlier_ratio, 3),
                "plane_rms_mm": round(plane_rms_mm, 2),
                "ray_origin_iris_m": _vec(origin),
                "ray_direction": _vec(ray_dir),
            },
            ray_origin=origin,
            ray_direction=ray_dir,
        )
    # second eigenvalue extent check (avoid rank-deficient line fit)
    centered = inliers - plane_center
    cov = centered.T @ centered / max(len(inliers), 1)
    eigvals = np.linalg.eigvalsh(cov)
    extent = math.sqrt(max(float(eigvals[1]), 0.0))
    if extent < float(params["min_second_extent_m"]):
        reason = "局部平面支撑呈线状，平面法向不可靠"
        return HitResult(
            False,
            reason,
            frame_index,
            pixel,
            {
                "error": reason,
                "plane_second_extent_m": round(extent, 4),
                "ray_origin_iris_m": _vec(origin),
                "ray_direction": _vec(ray_dir),
            },
            ray_origin=origin,
            ray_direction=ray_dir,
        )
    # Orient plane normal toward the camera.
    if float(np.dot(normal, ray_dir)) > 0.0:
        normal = -normal
    denominator = float(np.dot(normal, ray_dir))
    if abs(denominator) < float(params["min_ray_plane_cos"]):
        reason = (
            f"射线与局部表面夹角过小（入射余弦 {abs(denominator):.2f}），"
            "命中位置不稳定"
        )
        return HitResult(
            False,
            reason,
            frame_index,
            pixel,
            {
                "error": reason,
                "ray_plane_cos": round(abs(denominator), 3),
                "plane_normal_iris": _vec(normal),
                "ray_origin_iris_m": _vec(origin),
                "ray_direction": _vec(ray_dir),
            },
            ray_origin=origin,
            ray_direction=ray_dir,
        )
    t = float(np.dot(normal, plane_center - origin) / denominator)
    if not math.isfinite(t) or t <= 0.0:
        reason = "射线与局部平面无正向交点"
        return HitResult(
            False,
            reason,
            frame_index,
            pixel,
            {
                "error": reason,
                "ray_origin_iris_m": _vec(origin),
                "ray_direction": _vec(ray_dir),
            },
            ray_origin=origin,
            ray_direction=ray_dir,
        )
    hit_point = origin + t * ray_dir
    hit_offset = float(np.linalg.norm(hit_point - plane_center))
    if hit_offset > float(params["max_hit_center_offset_m"]):
        reason = (
            f"射线与局部平面交点偏离点云支撑中心 {hit_offset * 1000:.0f} mm，"
            "疑似背景穿透或边缘误配"
        )
        return HitResult(
            False,
            reason,
            frame_index,
            pixel,
            {
                "error": reason,
                "hit_center_offset_m": round(hit_offset, 4),
                "ray_origin_iris_m": _vec(origin),
                "ray_direction": _vec(ray_dir),
            },
            ray_origin=origin,
            ray_direction=ray_dir,
        )
    hit_depth = float(np.dot(hit_point - origin, R[:, 2]))
    cluster_depth = float(np.median(cluster_depths))
    depth_offset_mm = abs(hit_depth - cluster_depth) * 1000.0
    if depth_offset_mm > float(params["max_depth_offset_mm"]):
        reason = (
            f"平面交点与最近深度层相差 {depth_offset_mm:.1f} mm，"
            "超过同一局部深度层阈值"
        )
        return HitResult(
            False,
            reason,
            frame_index,
            pixel,
            {
                "error": reason,
                "depth_offset_mm": round(depth_offset_mm, 2),
                "ray_origin_iris_m": _vec(origin),
                "ray_direction": _vec(ray_dir),
            },
            ray_origin=origin,
            ray_direction=ray_dir,
        )
    # Occlusion guard: any point much closer within the core should have been
    # selected; fail instead of silently jumping to a background plane.
    core_indices = np.flatnonzero(core_mask)
    if len(core_indices):
        core_depths = cam_z[core_indices]
        if float(core_depths.min()) < hit_depth - 0.15:
            reason = "点击像素被更近的前景遮挡，不能将背景平面作为命中点"
            return HitResult(
                False,
                reason,
                frame_index,
                pixel,
                {
                    "error": reason,
                    "foreground_min_depth_m": round(float(core_depths.min()), 3),
                    "hit_depth_m": round(hit_depth, 3),
                    "ray_origin_iris_m": _vec(origin),
                    "ray_direction": _vec(ray_dir),
                },
                ray_origin=origin,
                ray_direction=ray_dir,
            )
    reproj = project_point(camera, hit_point)
    self_reproj = (
        float(math.hypot(reproj[0] - pixel[0], reproj[1] - pixel[1]))
        if reproj
        else float("nan")
    )
    # Quality score (0..1), transparent components stored with hit.
    support_score = min(1.0, len(inliers) / 30.0)
    rms_score = max(0.0, 1.0 - plane_rms_mm / float(params["max_plane_rms_mm"]))
    incidence_score = min(1.0, abs(denominator) / 0.6)
    click_score = max(
        0.0,
        1.0 - math.sqrt(float(d2[cluster_indices].min())) / max(search_px, 1e-6),
    )
    quality = round(
        float(
            0.35 * support_score
            + 0.30 * rms_score
            + 0.20 * incidence_score
            + 0.15 * click_score
        ),
        4,
    )
    hit_payload = {
        "point_iris_m": _vec(hit_point),
        "depth_m": round(hit_depth, 4),
        "ray_distance_m": round(t, 4),
        "support_points": int(len(inliers)),
        "neighborhood_points": int(len(neighborhood)),
        "cluster_points": int(len(cluster_indices)),
        "inlier_ratio": round(inlier_ratio, 3),
        "plane_rms_mm": round(plane_rms_mm, 2),
        "plane_second_extent_m": round(extent, 4),
        "ray_plane_angle_deg": round(
            math.degrees(math.acos(min(1.0, abs(denominator)))), 2
        ),
        "ray_plane_cos": round(abs(denominator), 3),
        "normal_iris": _vec(normal),
        "plane_center_iris_m": _vec(plane_center),
        "ray_origin_iris_m": _vec(origin),
        "ray_direction": _vec(ray_dir),
        "self_reproj_px": round(self_reproj, 3),
        "quality": quality,
        "quality_terms": {
            "support": round(support_score, 3),
            "plane_rms": round(rms_score, 3),
            "incidence": round(incidence_score, 3),
            "click_center": round(click_score, 3),
        },
        "nearest_cluster_depth_m": round(cluster_depth, 4),
        "hit_center_offset_mm": round(hit_offset * 1000.0, 2),
        "hit_depth_offset_mm": round(depth_offset_mm, 2),
    }
    if quality < float(params["min_quality"]):
        reason = f"命中质量 {quality:.2f} 低于阈值 {float(params['min_quality']):.2f}"
        return HitResult(
            False,
            reason,
            frame_index,
            pixel,
            {**hit_payload, "error": reason},
            point=hit_point,
            normal=normal,
            plane_center=plane_center,
            ray_origin=origin,
            ray_direction=ray_dir,
            inlier_points=inliers,
            quality=quality,
        )
    return HitResult(
        True,
        "命中局部表面",
        frame_index,
        pixel,
        hit_payload,
        point=hit_point,
        normal=normal,
        plane_center=plane_center,
        ray_origin=origin,
        ray_direction=ray_dir,
        inlier_points=inliers,
        quality=quality,
    )


def _reprojection_error(
    camera_raw: dict[str, Any], point: np.ndarray, pixel: tuple[float, float]
) -> tuple[float | None, list[float] | None]:
    camera = validate_metric_camera(camera_raw)
    projected = project_point(camera, point)
    if projected is None:
        return None, None
    error = math.hypot(projected[0] - pixel[0], projected[1] - pixel[1])
    return error, [round(projected[0], 2), round(projected[1], 2)]


def evaluate_two_view(
    lidar_xyz: np.ndarray,
    camera_a_raw: dict[str, Any],
    camera_b_raw: dict[str, Any],
    frame_a: int,
    frame_b: int,
    pixel_a: tuple[float, float],
    pixel_b: tuple[float, float],
    thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    params = merge_thresholds(thresholds)
    hit_a = localize_pixel(
        lidar_xyz, camera_a_raw, frame_a, pixel_a[0], pixel_a[1], params
    )
    hit_b = localize_pixel(
        lidar_xyz, camera_b_raw, frame_b, pixel_b[0], pixel_b[1], params
    )
    failures: list[str] = []
    if not hit_a.ok:
        failures.append(f"视角A未命中：{hit_a.reason}")
    if not hit_b.ok:
        failures.append(f"视角B未命中：{hit_b.reason}")
    result: dict[str, Any] = {
        "passes": False,
        "failures": failures,
        "hit_a": hit_a.public(),
        "hit_b": hit_b.public(),
        "gap_mm": None,
        "normal_angle_deg": None,
        "cross_reproj_a_to_b_px": None,
        "cross_reproj_b_to_a_px": None,
        "point_a_to_plane_b_mm": None,
        "point_b_to_plane_a_mm": None,
        "fused": None,
        "thresholds": params,
        "coordinate_system": "IRIS 米制世界坐标（X/Y 水平，Z 向上，单位 m）",
    }
    if not hit_a.ok or not hit_b.ok:
        result["status"] = "待定位"
        result["reason"] = (
            "；".join(failures) if failures else "存在视角未命中可靠局部表面"
        )
        return result
    assert hit_a.point is not None and hit_b.point is not None
    assert hit_a.normal is not None and hit_b.normal is not None
    assert hit_a.plane_center is not None and hit_b.plane_center is not None
    point_a, point_b = hit_a.point, hit_b.point
    gap_mm = float(np.linalg.norm(point_a - point_b) * 1000.0)
    normal_dot = abs(float(np.dot(hit_a.normal, hit_b.normal)))
    normal_angle_deg = math.degrees(math.acos(max(-1.0, min(1.0, normal_dot))))
    proj_a_b, proj_a_b_px = _reprojection_error(camera_b_raw, point_a, pixel_b)
    proj_b_a, proj_b_a_px = _reprojection_error(camera_a_raw, point_b, pixel_a)
    point_a_to_plane_b_mm = abs(
        float(np.dot(hit_b.normal, point_a - hit_b.plane_center)) * 1000.0
    )
    point_b_to_plane_a_mm = abs(
        float(np.dot(hit_a.normal, point_b - hit_a.plane_center)) * 1000.0
    )
    result.update(
        {
            "gap_mm": round(gap_mm, 2),
            "normal_angle_deg": round(normal_angle_deg, 2),
            "cross_reproj_a_to_b_px": (
                round(proj_a_b, 2) if proj_a_b is not None else None
            ),
            "cross_reproj_b_to_a_px": (
                round(proj_b_a, 2) if proj_b_a is not None else None
            ),
            "reproj_a_to_b_pixel": proj_a_b_px,
            "reproj_b_to_a_pixel": proj_b_a_px,
            "point_a_to_plane_b_mm": round(point_a_to_plane_b_mm, 2),
            "point_b_to_plane_a_mm": round(point_b_to_plane_a_mm, 2),
        }
    )
    if proj_a_b is None or proj_b_a is None:
        failures.append("候选点无法重投影到另一视角（位于相机背后）")
    else:
        if proj_a_b > float(params["max_cross_reproj_px"]):
            failures.append(
                f"候选点A重投影到视角B误差 {proj_a_b:.1f} px 超过阈值 "
                f"{float(params['max_cross_reproj_px']):.0f} px"
            )
        if proj_b_a > float(params["max_cross_reproj_px"]):
            failures.append(
                f"候选点B重投影到视角A误差 {proj_b_a:.1f} px 超过阈值 "
                f"{float(params['max_cross_reproj_px']):.0f} px"
            )
    if gap_mm > float(params["max_gap_mm"]):
        failures.append(
            f"两个独立落点间距 {gap_mm:.1f} mm 超过阈值 "
            f"{float(params['max_gap_mm']):.0f} mm（可能不是同一物理部位）"
        )
    if normal_angle_deg > float(params["max_normal_angle_deg"]):
        failures.append(
            f"两个落点的局部表面法向夹角 {normal_angle_deg:.1f}° 超过阈值 "
            f"{float(params['max_normal_angle_deg']):.0f}°"
        )
    if point_a_to_plane_b_mm > float(params["max_point_to_other_plane_mm"]):
        failures.append(
            f"候选点A到视角B局部平面距离 {point_a_to_plane_b_mm:.1f} mm 超过阈值 "
            f"{float(params['max_point_to_other_plane_mm']):.0f} mm"
        )
    if point_b_to_plane_a_mm > float(params["max_point_to_other_plane_mm"]):
        failures.append(
            f"候选点B到视角A局部平面距离 {point_b_to_plane_a_mm:.1f} mm 超过阈值 "
            f"{float(params['max_point_to_other_plane_mm']):.0f} mm"
        )
    # Surface-plane fusion: weighted midpoint is snapped back to the fused local
    # plane so the final marker lies on the local surface rather than in air.
    if not failures:
        wa = max(hit_a.quality, 0.05)
        wb = max(hit_b.quality, 0.05)
        raw_fused = (wa * point_a + wb * point_b) / (wa + wb)
        n_a = hit_a.normal.copy()
        n_b = hit_b.normal.copy()
        if float(np.dot(n_a, n_b)) < 0.0:
            n_b = -n_b
        n_fused = wa * n_a + wb * n_b
        if np.linalg.norm(n_fused) < 1e-6:
            failures.append("局部表面法向相互抵消，无法确定融合平面")
        else:
            n_fused = n_fused / np.linalg.norm(n_fused)
            d_a = float(np.dot(n_a, hit_a.plane_center))
            d_b = float(np.dot(n_b, hit_b.plane_center))
            d_fused = (wa * d_a + wb * d_b) / (wa + wb)
            fused_point = (
                raw_fused - (float(np.dot(n_fused, raw_fused)) - d_fused) * n_fused
            )
            snap_mm = float(np.linalg.norm(fused_point - raw_fused) * 1000.0)
            fused_proj_a, fused_proj_a_px = _reprojection_error(
                camera_a_raw, fused_point, pixel_a
            )
            fused_proj_b, fused_proj_b_px = _reprojection_error(
                camera_b_raw, fused_point, pixel_b
            )
            if fused_proj_a is None or fused_proj_b is None:
                failures.append("融合点无法重投影到两个视角")
            else:
                if fused_proj_a > float(params["max_fused_reproj_px"]):
                    failures.append(
                        f"融合点在视角A重投影误差 {fused_proj_a:.1f} px 超过阈值 "
                        f"{float(params['max_fused_reproj_px']):.0f} px"
                    )
                if fused_proj_b > float(params["max_fused_reproj_px"]):
                    failures.append(
                        f"融合点在视角B重投影误差 {fused_proj_b:.1f} px 超过阈值 "
                        f"{float(params['max_fused_reproj_px']):.0f} px"
                    )
                if snap_mm > float(params["max_fused_snap_mm"]):
                    failures.append(
                        f"融合点回贴局部表面距离 {snap_mm:.1f} mm 超过阈值 "
                        f"{float(params['max_fused_snap_mm']):.0f} mm"
                    )
                if not failures:
                    result["fused"] = {
                        "point_iris_m": _vec(fused_point),
                        "raw_midpoint_iris_m": _vec(raw_fused),
                        "normal_iris": _vec(n_fused),
                        "snap_to_surface_mm": round(snap_mm, 2),
                        "reproj_error_a_px": round(fused_proj_a, 2),
                        "reproj_error_b_px": round(fused_proj_b, 2),
                        "reproj_pixel_a": fused_proj_a_px,
                        "reproj_pixel_b": fused_proj_b_px,
                        "weights": {
                            "a": round(wa / (wa + wb), 3),
                            "b": round(wb / (wa + wb), 3),
                        },
                        "fusion_method": "质量加权中点到两视角局部加权平面的正交投影（保证最终点落在局部表面）",
                    }
    result["failures"] = failures
    result["passes"] = len(failures) == 0 and result.get("fused") is not None
    if result["passes"]:
        result["status"] = "双视角一致"
        result["reason"] = "两视角命中同一局部表面并通过一致性阈值，已融合"
    else:
        result["status"] = "双视角不一致"
        result["reason"] = "；".join(failures) if failures else "一致性检查未通过"
    return result


def verify_third_view(
    lidar_xyz: np.ndarray,
    camera_raw: dict[str, Any],
    fused_point_iris_m: list[float] | np.ndarray,
    reference_pixel: tuple[float, float] | None = None,
    thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Check fused point in an uninvolved third view (reprojection + visibility)."""
    params = merge_thresholds(thresholds)
    camera = validate_metric_camera(camera_raw)
    point = np.asarray(fused_point_iris_m, dtype=float)
    projected = project_point(camera, point)
    if projected is None:
        return {
            "inside_image": False,
            "visible": False,
            "reason": "融合点位于第三视角相机背后",
        }
    u, v = projected
    inside = 0 <= u < camera["width"] and 0 <= v < camera["height"]
    rel = lidar_xyz - camera["position"][None, :]
    R = camera["R_world_from_camera"]
    cam_x = rel @ R[:, 0]
    cam_y = rel @ R[:, 1]
    cam_z = rel @ R[:, 2]
    fused_cam = R.T @ (point - camera["position"])
    fused_depth = float(fused_cam[2])
    valid = (cam_z > 0.25) & (cam_z < 25.0)
    u_all = camera["fx"] * cam_x / np.maximum(cam_z, 1e-9) + camera["cx"]
    v_all = camera["fy"] * cam_y / np.maximum(cam_z, 1e-9) + camera["cy"]
    d2 = (u_all - u) ** 2 + (v_all - v) ** 2
    near = valid & (d2 <= 8.0**2) & (cam_z < fused_depth - 0.15)
    occluded = bool(near.any())
    visible = bool(inside and not occluded)
    result: dict[str, Any] = {
        "projected_pixel": [round(u, 2), round(v, 2)],
        "inside_image": bool(inside),
        "visible": visible,
        "occluded_by_foreground": occluded,
        "fused_depth_m": round(fused_depth, 4),
        "nearest_foreground_depth_m": (
            round(float(cam_z[near].min()), 4) if occluded else None
        ),
        "reference_pixel": (
            [round(reference_pixel[0], 2), round(reference_pixel[1], 2)]
            if reference_pixel is not None
            else None
        ),
    }
    if reference_pixel is not None:
        result["reproj_error_px"] = round(
            math.hypot(u - reference_pixel[0], v - reference_pixel[1]), 2
        )
    if not inside:
        result["reason"] = "融合点投影超出第三视角图像范围"
    elif occluded:
        result["reason"] = "第三视角中融合点被前景遮挡"
    elif reference_pixel is None:
        result["reason"] = "第三视角投影可见（未提供人工点击参考）"
    else:
        result["reason"] = "第三视角投影与参考点击已比对"
    return result
