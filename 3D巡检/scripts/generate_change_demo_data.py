"""Generate clearly-labelled synthetic two-period point clouds for change inspection.

The real IRIS/VGGT assets in this repository come from one single site visit, so
they cannot validate a real change (T0/T1/T2/T3).  This script builds a small
metric workshop station with a fixed floor/wall/rack and a movable toolbox:

- T0 baseline:           toolbox at A
- T1 static rescan:      toolbox still at A (different sampling/noise; used to
                         tune tolerances and count static false alarms)
- T2 change rescan:      toolbox moved from A to B
- T3 occluded rescan:    toolbox at B, but B is largely occluded/unobservable

Every generated capture is marked ``synthetic: true`` with an explicit source
note and watermarked photos.  The real IRIS captures are also registered in the
same catalogue with ``synthetic: false`` and a note that no independent rescan
exists yet.
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CHANGES_DIR = ROOT / "data" / "changes"
STATION_DIR = CHANGES_DIR / "stations" / "toolbox-station-01"
PHOTOS_DIR = CHANGES_DIR / "photos"
REGISTRY_PATH = CHANGES_DIR / "registry.json"

STATION_ID = "toolbox-station-01"
COORDINATE_SYSTEM = "工位米制坐标（X 向右，Y 向上，Z 向前；单位 m）"
SYNTHETIC_SOURCE = "合成移位样例（程序化生成点云，非实测复扫）"
WATERMARK = "SYNTHETIC TEST DATA - NOT REAL RESCAN"

TOOLBOX_A = (-0.60, 0.14, 0.25)
TOOLBOX_B = (0.45, 0.14, 0.35)
TOOLBOX_SIZE = (0.52, 0.28, 0.34)
OCCLUDED_ROI = [0.15, 0.0, 0.10, 1.05, 0.52, 0.78]


def sample_plane(
    origin: np.ndarray,
    u_axis: np.ndarray,
    v_axis: np.ndarray,
    u_extent: float,
    v_extent: float,
    step: float,
    color: tuple[int, int, int],
    rng: np.random.Generator,
) -> tuple[np.ndarray, np.ndarray]:
    nu = max(2, int(round(u_extent / step)) + 1)
    nv = max(2, int(round(v_extent / step)) + 1)
    uu, vv = np.meshgrid(np.linspace(0.0, u_extent, nu), np.linspace(0.0, v_extent, nv))
    uu = uu.ravel() + rng.uniform(-step * 0.35, step * 0.35, nu * nv)
    vv = vv.ravel() + rng.uniform(-step * 0.35, step * 0.35, nu * nv)
    points = origin[None, :] + uu[:, None] * u_axis[None, :] + vv[:, None] * v_axis[None, :]
    colors = np.tile(np.asarray(color, dtype=np.uint8), (len(points), 1))
    return points.astype(np.float64), colors


def sample_box(
    center: tuple[float, float, float],
    size: tuple[float, float, float],
    step: float,
    color: tuple[int, int, int],
    rng: np.random.Generator,
    keep_mask=None,
) -> tuple[np.ndarray, np.ndarray]:
    cx, cy, cz = center
    sx, sy, sz = size
    x0, y0, z0 = cx - sx / 2, cy - sy / 2, cz - sz / 2
    ex = np.array([1.0, 0.0, 0.0])
    ey = np.array([0.0, 1.0, 0.0])
    ez = np.array([0.0, 0.0, 1.0])
    faces = [
        (np.array([x0, y0, z0]), ex, ez, sx, sz),          # bottom
        (np.array([x0, y0 + sy, z0]), ex, ez, sx, sz),     # top (lid)
        (np.array([x0, y0, z0]), ex, ey, sx, sy),          # back
        (np.array([x0, y0, z0 + sz]), ex, ey, sx, sy),     # front
        (np.array([x0, y0, z0]), ez, ey, sz, sy),          # left
        (np.array([x0 + sx, y0, z0]), ez, ey, sz, sy),     # right
    ]
    blocks = []
    for index, (origin, u, v, ue, ve) in enumerate(faces):
        face_color = color if index != 1 else (min(255, color[0] + 16), min(255, color[1] + 22), color[2])
        pts, cols = sample_plane(origin, u, v, ue, ve, step, face_color, rng)
        blocks.append((pts, cols))
    points = np.concatenate([block[0] for block in blocks], axis=0)
    colors = np.concatenate([block[1] for block in blocks], axis=0)
    if keep_mask is not None:
        keep = keep_mask(points)
        points, colors = points[keep], colors[keep]
    return points, colors


def sample_cylinder(
    base: tuple[float, float, float],
    radius: float,
    height: float,
    step: float,
    color: tuple[int, int, int],
    rng: np.random.Generator,
) -> tuple[np.ndarray, np.ndarray]:
    circumference = 2 * math.pi * radius
    n_theta = max(8, int(round(circumference / step)))
    n_y = max(4, int(round(height / step)) + 1)
    theta = np.linspace(0, 2 * math.pi, n_theta, endpoint=False)
    yy = np.linspace(0.0, height, n_y)
    tt, hh = np.meshgrid(theta, yy)
    radius_noise = radius + rng.normal(0.0, step * 0.12, tt.shape)
    points = np.stack([
        base[0] + radius_noise.ravel() * np.cos(tt.ravel()),
        base[1] + hh.ravel(),
        base[2] + radius_noise.ravel() * np.sin(tt.ravel()),
    ], axis=1)
    colors = np.tile(np.asarray(color, dtype=np.uint8), (len(points), 1))
    return points, colors


def build_cloud(
    toolbox_center: tuple[float, float, float],
    *,
    seed: int,
    noise_sigma: float,
    dropout: float = 0.0,
    toolbox_keep_mask=None,
    toolbox_dropout: float = 0.0,
) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    blocks: list[tuple[np.ndarray, np.ndarray]] = []
    # Floor (y = 0), back wall (z = -1.4), left wall (x = -1.8) - fixed reference.
    blocks.append(sample_plane(np.array([-1.8, 0.0, -1.4]), np.array([1.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]), 3.6, 2.8, 0.024, (72, 84, 92), rng))
    blocks.append(sample_plane(np.array([-1.8, 0.02, -1.42]), np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0]), 3.6, 2.15, 0.024, (92, 102, 108), rng))
    blocks.append(sample_plane(np.array([-1.82, 0.02, -1.4]), np.array([0.0, 0.0, 1.0]), np.array([0.0, 1.0, 0.0]), 2.8, 2.15, 0.024, (84, 94, 100), rng))
    # Fixed rack / bracket on the right side.
    rack = sample_box((1.20, 0.42, -1.05), (0.70, 0.84, 0.60), 0.022, (128, 134, 138), rng)
    blocks.append(rack)
    blocks.append(sample_box((1.20, 0.88, -1.05), (0.76, 0.06, 0.66), 0.018, (142, 148, 150), rng))
    # Fixed red pillar and a thin pipe on the back wall.
    blocks.append(sample_cylinder((-1.36, 0.0, -1.04), 0.105, 1.85, 0.028, (171, 66, 56), rng))
    blocks.append(sample_cylinder((0.15, 1.55, -1.34), 0.045, 0.65, 0.022, (86, 143, 133), rng))
    blocks.append(sample_cylinder((-1.36, 1.85, -1.04), 0.105, 0.03, 0.028, (171, 66, 56), rng))
    # Movable toolbox.
    toolbox = sample_box(
        toolbox_center,
        TOOLBOX_SIZE,
        0.012,
        (226, 158, 46),
        rng,
        keep_mask=toolbox_keep_mask,
    )
    if toolbox_dropout > 0 and len(toolbox[0]):
        keep = rng.random(len(toolbox[0])) > toolbox_dropout
        toolbox = (toolbox[0][keep], toolbox[1][keep])
    blocks.append(toolbox)
    points = np.concatenate([block[0] for block in blocks], axis=0)
    colors = np.concatenate([block[1] for block in blocks], axis=0)
    if dropout > 0:
        keep = rng.random(len(points)) > dropout
        points, colors = points[keep], colors[keep]
    if noise_sigma > 0:
        points = points + rng.normal(0.0, noise_sigma, points.shape)
    return points.astype(np.float32), colors.astype(np.uint8)


def write_ply(path: Path, points: np.ndarray, colors: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    records = np.empty(len(points), dtype=[
        ("x", "<f4"), ("y", "<f4"), ("z", "<f4"),
        ("red", "u1"), ("green", "u1"), ("blue", "u1"),
    ])
    records["x"], records["y"], records["z"] = points.T
    records["red"], records["green"], records["blue"] = colors.T
    with path.open("wb") as output:
        output.write((
            "ply\nformat binary_little_endian 1.0\n"
            "comment synthetic change-inspection test data; units meters\n"
            f"element vertex {len(records)}\n"
            "property float x\nproperty float y\nproperty float z\n"
            "property uchar red\nproperty uchar green\nproperty uchar blue\n"
            "end_header\n"
        ).encode("ascii"))
        output.write(records.tobytes())


def camera_basis(position: list[float], look_at: list[float]):
    eye = np.asarray(position, dtype=np.float64)
    target = np.asarray(look_at, dtype=np.float64)
    forward = target - eye
    forward /= np.linalg.norm(forward)
    world_up = np.array([0.0, 1.0, 0.0])
    right = np.cross(forward, world_up)
    if np.linalg.norm(right) < 1e-6:
        right = np.array([1.0, 0.0, 0.0])
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)
    return eye, forward, right, up


def render_photo(
    path: Path,
    points: np.ndarray,
    colors: np.ndarray,
    camera: dict,
    title: str,
    subtitle: str,
    highlight_roi: list[float] | None = None,
) -> None:
    width, height = 1280, 960
    eye, forward, right, up = camera_basis(camera["position"], camera["look_at"])
    fx = (width / 2) / math.tan(math.radians(camera["hfov_deg"]) / 2)
    relative = points.astype(np.float64) - eye
    depth = relative @ forward
    x_cam = relative @ right
    y_cam = relative @ up
    valid = depth > 0.08
    if not np.any(valid):
        image = np.zeros((height, width, 3), dtype=np.uint8)
    else:
        u = width / 2 + fx * x_cam[valid] / depth[valid]
        v = height / 2 - fx * y_cam[valid] / depth[valid]
        d = depth[valid]
        cols = colors[valid][:, ::-1].astype(np.float64)  # RGB -> BGR
        # Simple depth shading so the perspective reads as a photo.
        shade = np.clip(1.25 - d * 0.18, 0.45, 1.15)[:, None]
        cols = np.clip(cols * shade, 0, 255).astype(np.uint8)
        order = np.argsort(-d)
        u, v, cols, d = u[order], v[order], cols[order], d[order]
        px = np.round(u).astype(np.int64)
        py = np.round(v).astype(np.int64)
        image = np.zeros((height, width, 3), dtype=np.uint8)
        image[:] = (18, 26, 34)
        for dx in (0, 1):
            for dy in (0, 1):
                xx = px + dx
                yy = py + dy
                inside = (xx >= 0) & (xx < width) & (yy >= 0) & (yy < height)
                image[yy[inside], xx[inside]] = cols[inside]
        if highlight_roi is not None:
            lo = np.asarray(highlight_roi[:3], dtype=np.float64)
            hi = np.asarray(highlight_roi[3:], dtype=np.float64)
            corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
            rel = corners - eye
            cd = rel @ forward
            if np.all(cd > 0.05):
                cu = width / 2 + fx * (rel @ right) / cd
                cv = height / 2 - fx * (rel @ up) / cd
                pts2d = np.stack([cu, cv], axis=1).astype(np.int32)
                hull = cv2.convexHull(pts2d)
                cv2.polylines(image, [hull], True, (64, 190, 255), 2, cv2.LINE_AA)
    cv2.rectangle(image, (0, 0), (width, 74), (8, 18, 26), -1)
    cv2.putText(image, title, (18, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.72, (236, 244, 245), 2, cv2.LINE_AA)
    cv2.putText(image, subtitle, (18, 58), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (126, 206, 190), 1, cv2.LINE_AA)
    cv2.putText(image, WATERMARK, (width - 560, height - 22), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (88, 200, 255), 2, cv2.LINE_AA)
    cv2.imwrite(str(path), image, [cv2.IMWRITE_PNG_COMPRESSION, 5])


CAMERA = {
    "id": "fixed-cam-01",
    "position": [-0.25, 1.55, 2.60],
    "look_at": [0.0, 0.35, 0.0],
    "hfov_deg": 78.0,
    "detail": "固定机位；程序化样例相机（非真实标定相机）",
}


def main() -> None:
    STATION_DIR.mkdir(parents=True, exist_ok=True)
    PHOTOS_DIR.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now(timezone.utc).isoformat()

    t0_points, t0_colors = build_cloud(TOOLBOX_A, seed=101, noise_sigma=0.0018)
    t1_points, t1_colors = build_cloud(TOOLBOX_A, seed=202, noise_sigma=0.0042, dropout=0.05)
    t2_points, t2_colors = build_cloud(TOOLBOX_B, seed=303, noise_sigma=0.0020, dropout=0.02)
    # T3: toolbox moved to B but only a narrow strip on the left side is observable;
    # the rest of B is in an occlusion / blind zone and declared via occluded_rois.
    t3_keep = lambda pts: pts[:, 0] <= TOOLBOX_B[0] - TOOLBOX_SIZE[0] / 2 + 0.16
    t3_points, t3_colors = build_cloud(
        TOOLBOX_B,
        seed=404,
        noise_sigma=0.0022,
        dropout=0.03,
        toolbox_keep_mask=t3_keep,
    )

    files = {
        "T0": STATION_DIR / "T0_baseline_toolbox_A.ply",
        "T1": STATION_DIR / "T1_static_rescan_toolbox_A.ply",
        "T2": STATION_DIR / "T2_change_rescan_toolbox_B.ply",
        "T3": STATION_DIR / "T3_occluded_rescan_toolbox_B.ply",
    }
    clouds = {"T0": (t0_points, t0_colors), "T1": (t1_points, t1_colors), "T2": (t2_points, t2_colors), "T3": (t3_points, t3_colors)}
    for key, path in files.items():
        write_ply(path, clouds[key][0], clouds[key][1])

    photos = {
        "T0": (PHOTOS_DIR / "T0_baseline_toolbox_A.png", "T0 基准期 · 工具箱在 A", "程序化合成照片（非真实拍摄）；工具箱位于 A", [-0.9, 0.0, 0.0, -0.25, 0.32, 0.5]),
        "T1": (PHOTOS_DIR / "T1_static_rescan_toolbox_A.png", "T1 静止复扫 · 工具箱仍在 A", "程序化合成照片（非真实拍摄）；不同采样/噪声", [-0.9, 0.0, 0.0, -0.25, 0.32, 0.5]),
        "T2": (PHOTOS_DIR / "T2_change_rescan_toolbox_B.png", "T2 合成移位样例 · 工具箱移到 B", "程序化合成照片（非真实拍摄）；合成移位样例，非实测复扫", [0.15, 0.0, 0.15, 0.75, 0.32, 0.55]),
        "T3": (PHOTOS_DIR / "T3_occluded_rescan_toolbox_B.png", "T3 遮挡对照 · B 处大部分被遮挡", "程序化合成照片（非真实拍摄）；仅左侧少量可见", [0.15, 0.0, 0.10, 1.05, 0.52, 0.78]),
    }
    for key, (path, title, subtitle, roi) in photos.items():
        render_photo(path, clouds[key][0], clouds[key][1], CAMERA, title, subtitle, roi)

    def capture(capture_id: str, period: str, label: str, acquired_at: str, path: Path, photo: Path, extra: dict | None = None) -> dict:
        entry = {
            "id": capture_id,
            "station_id": STATION_ID,
            "period": period,
            "label": label,
            "acquired_at": acquired_at,
            "source": SYNTHETIC_SOURCE,
            "dataset": "CHANGE-SYNTHETIC",
            "device_type": "程序化合成点云（非实测设备）",
            "independent_rescan": False,
            "acquisition_id": f"synthetic-{period}",
            "synthetic": True,
            "point_cloud": path.resolve().relative_to(ROOT).as_posix(),
            "point_count": int(len(clouds[period][0])),
            "photos": [photo.resolve().relative_to(ROOT).as_posix()],
            "coordinate_system": COORDINATE_SYSTEM,
            "units": "m",
            "camera_poses": [CAMERA],
            "occluded_rois": [],
            "transform": {"type": "identity", "note": "两期样例已预配准到同一工位米制坐标；配准仍会计算固定参考区残差"},
            "note": "人为构造的变化验证样例，非真实复扫数据；用于验证软件流程与阈值，不代表实测精度。",
        }
        if extra:
            entry.update(extra)
        return entry

    station_captures = [
        capture("T0-baseline-A", "T0", "T0 基准期 · 工具箱在 A（合成）", "2026-12-15T08:00:00+00:00", files["T0"], photos["T0"][0]),
        capture(
            "T1-static-A", "T1", "T1 静止复扫 · 工具箱仍在 A（合成）", "2026-12-15T08:10:00+00:00", files["T1"], photos["T1"][0],
            {"note": "人为构造的静止对照：同一几何，不同采样、5% 丢点与 4.2 mm 噪声；用于设定容差并统计静止误报。"},
        ),
        capture(
            "T2-moved-B", "T2", "T2 合成移位样例 · 工具箱移到 B", "2026-12-15T08:20:00+00:00", files["T2"], photos["T2"][0],
            {"note": "人为构造的合成移位样例（非实测复扫）：工具箱从 A(-0.60, 0.14, 0.25) 移到 B(0.45, 0.14, 0.35)。"},
        ),
        capture(
            "T3-occluded-B", "T3", "T3 遮挡对照 · 工具箱在 B 但大部分被遮挡（合成）", "2026-12-15T08:30:00+00:00", files["T3"], photos["T3"][0],
            {
                "occluded_rois": [{"name": "T3 复扫遮挡/盲区（人为构造）", "bounds": OCCLUDED_ROI}],
                "note": "人为构造的遮挡对照：工具箱位于 B，但复扫只保留 B 左侧少量可见点，其余落在遮挡/不可观测范围，用于验证“待复核”。",
            },
        ),
    ]

    scene_dir = ROOT / "data" / "scenes" / "iris2-zoneA-valve"
    scene_manifest = {}
    if (scene_dir / "scene.json").is_file():
        scene_manifest = json.loads((scene_dir / "scene.json").read_text(encoding="utf-8"))
    scene_created = scene_manifest.get("created_at") or "2026-12-15T05:31:58+00:00"
    real_photos = [
        path.resolve().relative_to(ROOT).as_posix()
        for path in sorted((scene_dir / "keyframes").glob("frame_*.jpg"))
    ]

    stations = [
        {
            "id": STATION_ID,
            "name": "工位 01 · 工具箱移位验证工位（合成样例）",
            "source": "合成移位样例（程序化生成点云，非实测复扫）",
            "dataset": "CHANGE-SYNTHETIC",
            "synthetic": True,
            "coordinate_system": COORDINATE_SYSTEM,
            "units": "m",
            "common_roi": [-1.7, 0.0, -1.3, 1.65, 1.9, 1.2],
            "registration_reference_rois": [
                {"name": "地面固定参考区", "min": [-1.7, 0.0, -1.3], "max": [1.65, 0.08, 1.2]},
                {"name": "后墙固定参考区", "min": [-1.7, 0.08, -1.45], "max": [1.65, 2.1, -1.25]},
                {"name": "左侧墙固定参考区", "min": [-1.9, 0.08, -1.3], "max": [-1.72, 2.1, 1.2]},
                {"name": "右侧固定支架", "min": [0.82, 0.0, -1.4], "max": [1.62, 0.95, -0.72]},
                {"name": "左侧固定立柱", "min": [-1.5, 0.0, -1.18], "max": [-1.2, 1.9, -0.9]},
            ],
            "exclude_rois": [
                {"name": "工具箱可能变化区域（排除在配准参考之外）", "min": [-0.95, 0.0, -0.05], "max": [0.8, 0.48, 0.65]},
            ],
            "default_params": {"voxel_mm": 20.0, "tolerance_mm": 60.0, "min_voxels": 8, "registration_mode": "pre_registered"},
            "default_baseline_id": "T0-baseline-A",
            "default_rescan_id": "T1-static-A",
            "demo_rescan_ids": {"static": "T1-static-A", "change": "T2-moved-B", "occluded": "T3-occluded-B"},
            "truth": {
                "note": "合成样例的构造真值，仅用于验收统计，不是独立测量。",
                "toolbox_a_center_m": list(TOOLBOX_A),
                "toolbox_b_center_m": list(TOOLBOX_B),
                "toolbox_size_m": list(TOOLBOX_SIZE),
                "expected_change_removed_center_m": list(TOOLBOX_A),
                "expected_change_added_center_m": list(TOOLBOX_B),
                "expected_displacement_m": round(math.dist(TOOLBOX_A, TOOLBOX_B), 4),
                "expected_occluded_roi": OCCLUDED_ROI,
            },
            "note": "所有 T0/T1/T2/T3 均为程序化合成的测试点云（合成移位样例），不是真实扫描复扫；真实工位验收需要同一工位独立复扫。",
        },
        {
            "id": "iris2-zoneA-valve",
            "name": "IRIS-v2 Zone A 阀门工位（真实单期资产，待补采真实复扫）",
            "source": "真实 IRIS-v2 LiDAR 实扫 + 同站 VGGT-1B 重建（同一期现场）",
            "dataset": "IRIS-REAL",
            "synthetic": False,
            "coordinate_system": "Three.js Y-up 展示坐标（米，原点与 IRIS 展示坐标一致）",
            "units": "m",
            "common_roi": [-1.6, 0.7, 1.4, 0.9, 2.3, 3.3],
            "registration_reference_rois": [
                {"name": "阀门周边固定参考区（真实资产未独立复扫，仅联调）", "min": [-1.6, 0.7, 1.4], "max": [0.9, 2.3, 3.3]},
            ],
            "exclude_rois": [],
            "default_params": {"voxel_mm": 20.0, "tolerance_mm": 60.0, "min_voxels": 8, "registration_mode": "pre_registered"},
            "default_baseline_id": "iris2-T0-lidar",
            "default_rescan_id": "iris2-T0-vggt4",
            "demo_rescan_ids": {},
            "truth": None,
            "pending_field_rescan": True,
            "data_dir": "data/changes/stations/real-station-01",
            "note": "真实扫描资产来自同一期现场：LiDAR 与 VGGT 为不同传感器/重建入口，缺少独立复扫。两期比对仅用于“同一期几何对照”与软件联调，不能作为真实变化验收；界面显示“待补采真实复扫”。",
        },
    ]

    # 待补采真实工位模板（reaL-station-01）由独立脚本维护，生成器同步写入注册表。
    try:
        import sys as _sys
        _sys.path.insert(0, str(ROOT / "scripts"))
        from prepare_real_change_station import pending_station_entry
        stations.append(pending_station_entry())
    except Exception as _exc:  # noqa: BLE001
        print(f"warn: pending real station template not added: {_exc}")

    real_captures = [
        {
            "id": "iris2-T0-lidar",
            "station_id": "iris2-zoneA-valve",
            "period": "T0",
            "label": "IRIS-v2 LiDAR 实扫参考（单期基准）",
            "acquired_at": scene_created,
            "source": "真实 IRIS-v2 LiDAR 实扫（10% 密度抽样，1,200,000 点）",
            "dataset": "IRIS-REAL",
            "device_type": "IRIS-v2 全景 LiDAR（真实单期）",
            "independent_rescan": False,
            "acquisition_id": f"iris2-single-period-{scene_created}",
            "synthetic": False,
            "point_cloud": "data/scenes/iris2-zoneA-valve/lidar_reference.ply",
            "photos": real_photos,
            "coordinate_system": "Three.js Y-up 展示坐标（米，原点与 IRIS 展示坐标一致）",
            "units": "m",
            "camera_poses": [],
            "occluded_rois": [],
            "transform": {"type": "identity", "note": "场景展示坐标"},
            "note": "真实扫描，但只有一期；缺少独立第二期复扫。",
        },
        {
            "id": "iris2-T0-vggt4",
            "station_id": "iris2-zoneA-valve",
            "period": "T0",
            "label": "IRIS-v2 4 视角 VGGT-1B 重建（同一期，仅联调）",
            "acquired_at": scene_created,
            "source": "真实 IRIS-v2 4 视角 VGGT-1B 重建（精化点云 137,352 点，相似尺度校准）",
            "dataset": "IRIS-REAL",
            "device_type": "IRIS-v2 4 视角 VGGT-1B 重建（同一期真实资产）",
            "independent_rescan": False,
            "acquisition_id": f"iris2-single-period-{scene_created}",
            "synthetic": False,
            "point_cloud": "data/scenes/iris2-zoneA-valve/cloud_refined.ply",
            "photos": real_photos,
            "coordinate_system": "Three.js Y-up 展示坐标（米，原点与 IRIS 展示坐标一致）",
            "units": "m",
            "camera_poses": [],
            "occluded_rois": [],
            "transform": {"type": "identity", "note": "场景展示坐标（按站点位置相似校准）"},
            "note": "真实重建，但与 LiDAR 属同一期现场且传感器/重建方式不同；仅用于联调，不构成真实变化验收。",
        },
    ]

    registry = {
        "generated_at": generated_at,
        "note": "两期采集清单。synthetic=true 为合成移位样例（非实测复扫）；synthetic=false 为真实资产（同一期几何对照）；real-station-01 为待补采真实复扫的三期目录模板。",
        "stations": stations,
        "captures": station_captures + real_captures,
    }
    REGISTRY_PATH.write_text(json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "registry": str(REGISTRY_PATH),
        "counts": {key: len(clouds[key][0]) for key in clouds},
        "files": {key: str(path) for key, path in files.items()},
        "photos": {key: str(value[0]) for key, value in photos.items()},
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
