"""Unified IRIS-v2 / Zone A metric geometry helpers.

Calibrated panorama/perspective convention (validated against Zone A LiDAR
color correlation over PANO_CHOP_1018/1019/1027/1028, peak at offset 180°):

- IRIS world metric: right-handed, X/Y horizontal, Z up, meters.
- ZF panorama equirectangular image: u→longitude (positive to the right),
  v→latitude (top = +90°).  RMX rotation is axis-angle; the axis is nearly ±Z,
  so its effective signed rotation about +Z is angle * sign(axis_z).
- The panorama centre longitude (lon=0) heading in IRIS world is
  phi = theta_eff + 180°.  Camera right at that heading is
  r_w = (sin(phi), -cos(phi), 0), up = (0,0,1), forward = (cos(phi), sin(phi), 0).
  The matrix M = [r_w, up, forward] has determinant -1 because the local render
  basis (right, up, forward) is physically left-handed; converting to the
  right-handed OpenCV camera basis [right, down=-up, forward] gives det +1.
- Perspective crop rendered by scripts/prepare_iris2_crops.py:
  forward_local = (sin(yaw)cos(pitch), sin(pitch), cos(yaw)cos(pitch))
  right_local = (cos(yaw), 0, -sin(yaw)); up_local = forward_local × right_local.
  Pinhole intrinsics with square pixels: fx = fy = (W/2)/tan(HFOV/2),
  cx=W/2, cy=H/2, principal centre.
- Display transform for Three.js (Y-up local meters):
  origin_iris_m = (ox, oy, oz)
  display = (x-ox, z-oz, -(y-oy))  (right-handed, Y up).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
PLY_DTYPE = np.dtype(
    [
        ("x", "<f4"),
        ("y", "<f4"),
        ("z", "<f4"),
        ("red", "u1"),
        ("green", "u1"),
        ("blue", "u1"),
        ("nx", "<f4"),
        ("ny", "<f4"),
        ("nz", "<f4"),
    ]
)


def load_station_map() -> dict[str, dict[str, Any]]:
    path = ROOT / "data/raw/iris2/parsed_stations.json"
    stations = json.loads(path.read_text(encoding="utf-8"))
    return {item["station"].split("(")[0]: item for item in stations["zf"]}


def effective_pano_yaw_deg(station: dict[str, Any]) -> float:
    axis = np.asarray(station["rotation_axis"], dtype=float)
    axis_norm = float(np.linalg.norm(axis)) or 1.0
    z_component = float(axis[2] / axis_norm)
    # Axis is nearly vertical; signed rotation about +Z.
    return float(station["rotation_angle_deg"]) * (1.0 if z_component >= 0 else -1.0)


def pano_heading_deg(station: dict[str, Any]) -> float:
    return effective_pano_yaw_deg(station) + 180.0


def crop_local_basis(yaw_deg: float, pitch_deg: float) -> np.ndarray:
    yaw = math.radians(yaw_deg)
    pitch = math.radians(pitch_deg)
    forward = np.array(
        [
            math.sin(yaw) * math.cos(pitch),
            math.sin(pitch),
            math.cos(yaw) * math.cos(pitch),
        ]
    )
    right = np.array([math.cos(yaw), 0.0, -math.sin(yaw)])
    up = np.cross(forward, right)
    up /= np.linalg.norm(up)
    return np.stack([right, up, forward], axis=1)


def pano_to_world_matrix(station: dict[str, Any]) -> np.ndarray:
    phi = math.radians(pano_heading_deg(station))
    r_w = np.array([math.sin(phi), -math.cos(phi), 0.0])
    u_w = np.array([0.0, 0.0, 1.0])
    f_w = np.array([math.cos(phi), math.sin(phi), 0.0])
    return np.stack([r_w, u_w, f_w], axis=1)


def build_metric_camera(
    crop: dict[str, Any], station: dict[str, Any]
) -> dict[str, Any]:
    direction = crop["crop_direction"]
    yaw_deg = float(direction["yaw_deg"])
    pitch_deg = float(direction["pitch_deg"])
    hfov_deg = float(direction["hfov_deg"])
    width = int(crop["output_size"][0])
    height = int(crop["output_size"][1])
    L = crop_local_basis(yaw_deg, pitch_deg)
    M = pano_to_world_matrix(station)
    world_cam = M @ L  # columns: right, up, forward (up ≈ world Z)
    right_w = world_cam[:, 0]
    up_w = world_cam[:, 1]
    forward_w = world_cam[:, 2]
    right_w = right_w / np.linalg.norm(right_w)
    up_w = up_w / np.linalg.norm(up_w)
    forward_w = forward_w / np.linalg.norm(forward_w)
    down_w = -up_w
    rotation = np.stack([right_w, down_w, forward_w], axis=1)
    # Re-orthogonalize to guarantee a valid proper rotation.
    u, _, vt = np.linalg.svd(rotation)
    rotation = u @ vt
    if np.linalg.det(rotation) < 0:
        u[:, -1] *= -1
        rotation = u @ vt
    fx = (width / 2.0) / math.tan(math.radians(hfov_deg) / 2.0)
    fy = fx
    K = np.array(
        [[fx, 0.0, width / 2.0], [0.0, fy, height / 2.0], [0.0, 0.0, 1.0]],
        dtype=float,
    )
    position = np.asarray(station["translation_m"], dtype=float)
    return {
        "coordinate_system": "IRIS 米制世界坐标（X/Y 水平，Z 向上，单位 m）",
        "position_iris_m": [round(float(v), 6) for v in position],
        "rotation_world_from_camera": [
            [round(float(v), 9) for v in row] for row in rotation
        ],
        "rotation_camera_from_world": [
            [round(float(v), 9) for v in row] for row in rotation.T
        ],
        "intrinsics": [[round(float(v), 6) for v in row] for row in K],
        "width": width,
        "height": height,
        "fx": round(float(fx), 6),
        "fy": round(float(fy), 6),
        "camera_axes": "OpenCV: x 右, y 下, z 前",
        "pano": {
            "station": crop.get("station"),
            "original_panorama": crop.get("original_panorama"),
            "pano_heading_world_deg": round(pano_heading_deg(station), 4),
            "effective_rmx_yaw_deg": round(effective_pano_yaw_deg(station), 4),
            "crop_yaw_deg": yaw_deg,
            "crop_pitch_deg": pitch_deg,
            "hfov_deg": hfov_deg,
            "vfov_deg": round(math.degrees(2.0 * math.atan2(height / 2.0, fy)), 4),
            "convention": "world heading = pano_heading - crop_yaw; center lon=0 heading = theta_eff+180°; Z up",
        },
    }


LIDAR_FULL_PATH = ROOT / "data/raw/iris2/zoneA_lidar_density_10pct_full.ply"
LIDAR_LEGACY_PATH = ROOT / "data/raw/iris2/zoneA_lidar_density_10pct.ply"


def default_lidar_path() -> Path:
    """Prefer the verified complete Zone A LiDAR file over the legacy path."""
    if LIDAR_FULL_PATH.is_file():
        return LIDAR_FULL_PATH
    return LIDAR_LEGACY_PATH


def load_lidar_memmap(
    path: Path | None = None,
) -> tuple[np.memmap, int]:
    ply_path = path or default_lidar_path()
    with ply_path.open("rb") as handle:
        while True:
            line = handle.readline()
            if not line:
                raise ValueError("PLY 缺少 end_header")
            if line.strip() == b"end_header":
                break
        offset = handle.tell()
    return np.memmap(ply_path, dtype=PLY_DTYPE, mode="r", offset=offset), offset


def display_origin_iris_m() -> list[float]:
    return [23.1589825, 12.29081165, 150.38855]


def iris_to_display(
    point: np.ndarray | list[float], origin: list[float] | None = None
) -> list[float]:
    ox, oy, oz = origin or display_origin_iris_m()
    x, y, z = float(point[0]), float(point[1]), float(point[2])
    return [round(x - ox, 6), round(z - oz, 6), round(-(y - oy), 6)]
