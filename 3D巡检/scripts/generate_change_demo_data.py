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

try:  # Optional CJK font support so photo titles stay readable (cv2 fonts are ASCII-only).
    from PIL import Image as PILImage
    from PIL import ImageDraw, ImageFont
except Exception:  # pragma: no cover - Pillow is optional for this generator
    PILImage = None
    ImageDraw = None
    ImageFont = None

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
TOOLBOX_C = (-1.15, 0.14, 0.55)
TOOLBOX_SIZE = (0.52, 0.28, 0.34)
OCCLUDED_ROI = [0.15, 0.0, 0.10, 1.05, 0.52, 0.78]
# Fixed-station maintenance-zone occupancy pilot (synthetic validation rounds).
INSPECTION_ZONE = {
    "name": "检修区（合成工位 01 固定工位；工具箱 B 位置）",
    "min": [0.05, 0.0, 0.02],
    "max": [0.85, 0.45, 0.68],
}
STANDPOINTS = [
    {
        "id": "S1",
        "description": "固定机位 1：正面俯视检修区（合成样例相机，非真实标定）",
        "position": [-0.25, 1.55, 2.60],
    },
    {
        "id": "S2",
        "description": "固定机位 2：左前侧斜视检修区（合成样例相机，非真实标定）",
        "position": [-1.75, 1.45, 1.55],
    },
]
CONTROL_POINTS = [
    {"id": "CP1", "position_m": [-1.5, 0.02, -1.2], "description": "地面左后固定点"},
    {"id": "CP2", "position_m": [0.0, 1.8, -1.38], "description": "后墙中部固定点"},
    {"id": "CP3", "position_m": [1.2, 0.9, -1.05], "description": "右侧固定支架顶部"},
]
OCCUPANCY_EXCLUDE = {
    "name": "工具箱可能变化区域（A/B/C，排除在配准参考之外）",
    "min": [-1.5, 0.0, -0.05],
    "max": [0.92, 0.52, 0.72],
}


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
    points = (
        origin[None, :] + uu[:, None] * u_axis[None, :] + vv[:, None] * v_axis[None, :]
    )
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
        (np.array([x0, y0, z0]), ex, ez, sx, sz),  # bottom
        (np.array([x0, y0 + sy, z0]), ex, ez, sx, sz),  # top (lid)
        (np.array([x0, y0, z0]), ex, ey, sx, sy),  # back
        (np.array([x0, y0, z0 + sz]), ex, ey, sx, sy),  # front
        (np.array([x0, y0, z0]), ez, ey, sz, sy),  # left
        (np.array([x0 + sx, y0, z0]), ez, ey, sz, sy),  # right
    ]
    blocks = []
    for index, (origin, u, v, ue, ve) in enumerate(faces):
        face_color = (
            color
            if index != 1
            else (min(255, color[0] + 16), min(255, color[1] + 22), color[2])
        )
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
    points = np.stack(
        [
            base[0] + radius_noise.ravel() * np.cos(tt.ravel()),
            base[1] + hh.ravel(),
            base[2] + radius_noise.ravel() * np.sin(tt.ravel()),
        ],
        axis=1,
    )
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
    blocks.append(
        sample_plane(
            np.array([-1.8, 0.0, -1.4]),
            np.array([1.0, 0.0, 0.0]),
            np.array([0.0, 0.0, 1.0]),
            3.6,
            2.8,
            0.024,
            (72, 84, 92),
            rng,
        )
    )
    blocks.append(
        sample_plane(
            np.array([-1.8, 0.02, -1.42]),
            np.array([1.0, 0.0, 0.0]),
            np.array([0.0, 1.0, 0.0]),
            3.6,
            2.15,
            0.024,
            (92, 102, 108),
            rng,
        )
    )
    blocks.append(
        sample_plane(
            np.array([-1.82, 0.02, -1.4]),
            np.array([0.0, 0.0, 1.0]),
            np.array([0.0, 1.0, 0.0]),
            2.8,
            2.15,
            0.024,
            (84, 94, 100),
            rng,
        )
    )
    # Fixed rack / bracket on the right side.
    rack = sample_box(
        (1.20, 0.42, -1.05), (0.70, 0.84, 0.60), 0.022, (128, 134, 138), rng
    )
    blocks.append(rack)
    blocks.append(
        sample_box((1.20, 0.88, -1.05), (0.76, 0.06, 0.66), 0.018, (142, 148, 150), rng)
    )
    # Fixed red pillar and a thin pipe on the back wall.
    blocks.append(
        sample_cylinder((-1.36, 0.0, -1.04), 0.105, 1.85, 0.028, (171, 66, 56), rng)
    )
    blocks.append(
        sample_cylinder((0.15, 1.55, -1.34), 0.045, 0.65, 0.022, (86, 143, 133), rng)
    )
    blocks.append(
        sample_cylinder((-1.36, 1.85, -1.04), 0.105, 0.03, 0.028, (171, 66, 56), rng)
    )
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
    records = np.empty(
        len(points),
        dtype=[
            ("x", "<f4"),
            ("y", "<f4"),
            ("z", "<f4"),
            ("red", "u1"),
            ("green", "u1"),
            ("blue", "u1"),
        ],
    )
    records["x"], records["y"], records["z"] = points.T
    records["red"], records["green"], records["blue"] = colors.T
    with path.open("wb") as output:
        output.write(
            (
                "ply\nformat binary_little_endian 1.0\n"
                "comment synthetic change-inspection test data; units meters\n"
                f"element vertex {len(records)}\n"
                "property float x\nproperty float y\nproperty float z\n"
                "property uchar red\nproperty uchar green\nproperty uchar blue\n"
                "end_header\n"
            ).encode("ascii")
        )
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


def _cjk_font(size: int, bold: bool = False):
    if ImageFont is None:
        return None
    candidates = (
        [r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\msyh.ttc"]
        if bold
        else [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\msyhbd.ttc"]
    )
    for candidate in candidates:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                continue
    return None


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
            corners = np.array(
                [
                    [x, y, z]
                    for x in (lo[0], hi[0])
                    for y in (lo[1], hi[1])
                    for z in (lo[2], hi[2])
                ]
            )
            rel = corners - eye
            cd = rel @ forward
            if np.all(cd > 0.05):
                cu = width / 2 + fx * (rel @ right) / cd
                cv = height / 2 - fx * (rel @ up) / cd
                pts2d = np.stack([cu, cv], axis=1).astype(np.int32)
                hull = cv2.convexHull(pts2d)
                cv2.polylines(image, [hull], True, (64, 190, 255), 2, cv2.LINE_AA)
    cv2.rectangle(image, (0, 0), (width, 74), (8, 18, 26), -1)
    title_font = _cjk_font(26, bold=True)
    subtitle_font = _cjk_font(16)
    watermark_font = _cjk_font(20, bold=True)
    if PILImage is not None and title_font is not None:
        pil = PILImage.fromarray(image[:, :, ::-1].copy())
        draw = ImageDraw.Draw(pil)
        draw.text((18, 9), title, font=title_font, fill=(236, 244, 245))
        draw.text((18, 45), subtitle, font=subtitle_font, fill=(190, 206, 126))
        draw.text(
            (width - 560, height - 44),
            WATERMARK,
            font=watermark_font,
            fill=(255, 200, 88),
        )
        image = np.asarray(pil)[:, :, ::-1].copy()
    else:
        cv2.putText(
            image,
            title,
            (18, 30),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.72,
            (236, 244, 245),
            2,
            cv2.LINE_AA,
        )
        cv2.putText(
            image,
            subtitle,
            (18, 58),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (126, 206, 190),
            1,
            cv2.LINE_AA,
        )
        cv2.putText(
            image,
            WATERMARK,
            (width - 560, height - 22),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.62,
            (88, 200, 255),
            2,
            cv2.LINE_AA,
        )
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
    t1_points, t1_colors = build_cloud(
        TOOLBOX_A, seed=202, noise_sigma=0.0042, dropout=0.05
    )
    t2_points, t2_colors = build_cloud(
        TOOLBOX_B, seed=303, noise_sigma=0.0020, dropout=0.02
    )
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
    # T4 removal control: toolbox moved back to A (outside the inspection zone).
    t4_points, t4_colors = build_cloud(
        TOOLBOX_A, seed=505, noise_sigma=0.0036, dropout=0.04
    )
    # T5 outside-zone control: toolbox placed at C, outside the inspection zone.
    t5_points, t5_colors = build_cloud(
        TOOLBOX_C, seed=606, noise_sigma=0.0020, dropout=0.02
    )
    # T6 unit-mismatch control: T2 geometry exported in millimetres (units=mm).
    t6_points = (t2_points.astype(np.float64) * 1000.0).astype(np.float32)
    t6_colors = t2_colors.copy()
    # T7 registration-failure control: whole scene shifted so fixed-reference residual fails.
    t7_points = (t2_points.astype(np.float64) + np.array([0.22, 0.05, 0.18])).astype(
        np.float32
    )
    t7_colors = t2_colors.copy()

    files = {
        "T0": STATION_DIR / "T0_baseline_toolbox_A.ply",
        "T1": STATION_DIR / "T1_static_rescan_toolbox_A.ply",
        "T2": STATION_DIR / "T2_change_rescan_toolbox_B.ply",
        "T3": STATION_DIR / "T3_occluded_rescan_toolbox_B.ply",
        "T4": STATION_DIR / "T4_removed_toolbox_A.ply",
        "T5": STATION_DIR / "T5_outside_zone_toolbox_C.ply",
        "T6": STATION_DIR / "T6_unit_mm_rescan_toolbox_B.ply",
        "T7": STATION_DIR / "T7_bad_registration_toolbox_B.ply",
    }
    clouds = {
        "T0": (t0_points, t0_colors),
        "T1": (t1_points, t1_colors),
        "T2": (t2_points, t2_colors),
        "T3": (t3_points, t3_colors),
        "T4": (t4_points, t4_colors),
        "T5": (t5_points, t5_colors),
        "T6": (t6_points, t6_colors),
        "T7": (t7_points, t7_colors),
    }
    for key, path in files.items():
        write_ply(path, clouds[key][0], clouds[key][1])

    photos = {
        "T0": (
            PHOTOS_DIR / "T0_baseline_toolbox_A.png",
            "T0 基准期 · 工具箱在 A",
            "程序化合成照片（非真实拍摄）；工具箱位于 A",
            [-0.9, 0.0, 0.0, -0.25, 0.32, 0.5],
        ),
        "T1": (
            PHOTOS_DIR / "T1_static_rescan_toolbox_A.png",
            "T1 静止复扫 · 工具箱仍在 A",
            "程序化合成照片（非真实拍摄）；不同采样/噪声",
            [-0.9, 0.0, 0.0, -0.25, 0.32, 0.5],
        ),
        "T2": (
            PHOTOS_DIR / "T2_change_rescan_toolbox_B.png",
            "T2 合成移位样例 · 工具箱移到 B",
            "程序化合成照片（非真实拍摄）；合成移位样例，非实测复扫",
            [0.15, 0.0, 0.15, 0.75, 0.32, 0.55],
        ),
        "T3": (
            PHOTOS_DIR / "T3_occluded_rescan_toolbox_B.png",
            "T3 遮挡对照 · B 处大部分被遮挡",
            "程序化合成照片（非真实拍摄）；仅左侧少量可见",
            [0.15, 0.0, 0.10, 1.05, 0.52, 0.78],
        ),
        "T4": (
            PHOTOS_DIR / "T4_removed_toolbox_A.png",
            "T4 移除对照 · 工具箱移回 A（检修区外）",
            "程序化合成照片（非真实拍摄）；合成移除对照，非实测复扫",
            [-0.9, 0.0, 0.0, -0.25, 0.32, 0.5],
        ),
        "T5": (
            PHOTOS_DIR / "T5_outside_zone_toolbox_C.png",
            "T5 区域外对照 · 工具箱在检修区外 C",
            "程序化合成照片（非真实拍摄）；检修区外变化不应进入告警列表",
            [-1.45, 0.0, 0.3, -0.85, 0.34, 0.8],
        ),
        "T6": (
            PHOTOS_DIR / "T6_unit_mm_rescan_toolbox_B.png",
            "T6 单位错误对照 · 点云以 mm 导出",
            "程序化合成照片（非真实拍摄）；应显示需重扫并保留采集证据",
            [0.05, 0.0, 0.02, 0.85, 0.45, 0.68],
        ),
        "T7": (
            PHOTOS_DIR / "T7_bad_registration_toolbox_B.png",
            "T7 配准失败对照 · 整体偏移",
            "程序化合成照片（非真实拍摄）；固定参考区残差超限，应显示需重扫",
            [0.05, 0.0, 0.02, 0.85, 0.45, 0.68],
        ),
    }
    for key, (path, title, subtitle, roi) in photos.items():
        render_points = clouds["T2"][0] if key == "T6" else clouds[key][0]
        render_colors = clouds["T2"][1] if key == "T6" else clouds[key][1]
        render_photo(path, render_points, render_colors, CAMERA, title, subtitle, roi)

    def capture(
        capture_id: str,
        period: str,
        label: str,
        acquired_at: str,
        path: Path,
        photo: Path,
        extra: dict | None = None,
    ) -> dict:
        entry = {
            "id": capture_id,
            "station_id": STATION_ID,
            "period": period,
            "label": label,
            "acquired_at": acquired_at,
            "source": SYNTHETIC_SOURCE,
            "dataset": "CHANGE-SYNTHETIC",
            "device_type": "程序化合成点云（非实测设备）",
            "route": "pre_registered_ply",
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
            "transform": {
                "type": "identity",
                "note": "两期样例已预配准到同一工位米制坐标；配准仍会计算固定参考区残差",
            },
            "note": "人为构造的变化验证样例，非真实复扫数据；用于验证软件流程与阈值，不代表实测精度。",
        }
        if extra:
            entry.update(extra)
        return entry

    station_captures = [
        capture(
            "T0-baseline-A",
            "T0",
            "T0 基准期 · 工具箱在 A（合成）",
            "2026-12-15T08:00:00+00:00",
            files["T0"],
            photos["T0"][0],
        ),
        capture(
            "T1-static-A",
            "T1",
            "T1 静止复扫 · 工具箱仍在 A（合成）",
            "2026-12-15T08:10:00+00:00",
            files["T1"],
            photos["T1"][0],
            {
                "note": "人为构造的静止对照：同一几何，不同采样、5% 丢点与 4.2 mm 噪声；用于设定容差并统计静止误报。"
            },
        ),
        capture(
            "T2-moved-B",
            "T2",
            "T2 合成移位样例 · 工具箱移到 B",
            "2026-12-15T08:20:00+00:00",
            files["T2"],
            photos["T2"][0],
            {
                "note": "人为构造的合成移位样例（非实测复扫）：工具箱从 A(-0.60, 0.14, 0.25) 移到 B(0.45, 0.14, 0.35)。"
            },
        ),
        capture(
            "T3-occluded-B",
            "T3",
            "T3 遮挡对照 · 工具箱在 B 但大部分被遮挡（合成）",
            "2026-12-15T08:30:00+00:00",
            files["T3"],
            photos["T3"][0],
            {
                "occluded_rois": [
                    {"name": "T3 复扫遮挡/盲区（人为构造）", "bounds": OCCLUDED_ROI}
                ],
                "note": "人为构造的遮挡对照：工具箱位于 B，但复扫只保留 B 左侧少量可见点，其余落在遮挡/不可观测范围，用于验证“待复核”。",
            },
        ),
        capture(
            "T4-removed-A",
            "T4",
            "T4 移除对照 · 工具箱移回 A（检修区外，合成）",
            "2026-12-15T08:40:00+00:00",
            files["T4"],
            photos["T4"][0],
            {
                "independent_rescan": True,
                "standpoint": "S1",
                "note": "合成移除对照：工具箱从检修区 B 移回 A，检修区恢复空置；用于验证结果恢复并保留历史占用记录。",
            },
        ),
        capture(
            "T5-outside-C",
            "T5",
            "T5 区域外对照 · 工具箱放在检修区外 C（合成）",
            "2026-12-15T08:50:00+00:00",
            files["T5"],
            photos["T5"][0],
            {
                "independent_rescan": True,
                "standpoint": "S1",
                "note": "合成区域外对照：工具箱放在检修区外的 C(-1.15, 0.14, 0.55)，应只出现在三维对照，不进入检修区告警列表。",
            },
        ),
        capture(
            "T6-unit-mm",
            "T6",
            "T6 单位错误对照 · 以 mm 导出的复扫（合成）",
            "2026-12-15T09:00:00+00:00",
            files["T6"],
            photos["T6"][0],
            {
                "units": "mm",
                "allow_non_metric_evidence": True,
                "independent_rescan": True,
                "standpoint": "S1",
                "note": "合成单位错误对照：几何与 T2 相同但坐标单位为 mm（数值×1000），用于验证数据单位不一致时显示需重扫并保留本次采集证据。",
            },
        ),
        capture(
            "T7-bad-registration",
            "T7",
            "T7 配准失败对照 · 整体偏移的复扫（合成）",
            "2026-12-15T09:10:00+00:00",
            files["T7"],
            photos["T7"][0],
            {
                "independent_rescan": True,
                "standpoint": "S1",
                "note": "合成配准失败对照：整幅点云平移 (0.22, 0.05, 0.18) m 导致固定参考区配准残差超限，用于验证显示需重扫与具体原因并保留采集证据。",
            },
        ),
    ]

    scene_dir = ROOT / "data" / "scenes" / "iris2-zoneA-valve"
    scene_manifest = {}
    if (scene_dir / "scene.json").is_file():
        scene_manifest = json.loads(
            (scene_dir / "scene.json").read_text(encoding="utf-8")
        )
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
                {
                    "name": "地面固定参考区",
                    "min": [-1.7, 0.0, -1.3],
                    "max": [1.65, 0.08, 1.2],
                },
                {
                    "name": "后墙固定参考区",
                    "min": [-1.7, 0.08, -1.45],
                    "max": [1.65, 2.1, -1.25],
                },
                {
                    "name": "左侧墙固定参考区",
                    "min": [-1.9, 0.08, -1.3],
                    "max": [-1.72, 2.1, 1.2],
                },
                {
                    "name": "右侧固定支架",
                    "min": [0.82, 0.0, -1.4],
                    "max": [1.62, 0.95, -0.72],
                },
                {
                    "name": "左侧固定立柱",
                    "min": [-1.5, 0.0, -1.18],
                    "max": [-1.2, 1.9, -0.9],
                },
            ],
            "exclude_rois": [OCCUPANCY_EXCLUDE],
            "occupancy": {
                "enabled": True,
                "inspection_zone": INSPECTION_ZONE,
                "capture_standpoints": STANDPOINTS,
                "control_points": CONTROL_POINTS,
                "control_point_tolerance_m": 0.08,
                "acquisition_route": "pre_registered_ply",
                "common_roi": [-1.7, 0.0, -1.3, 1.65, 1.9, 1.2],
                "registration_reference_rois": [
                    {
                        "name": "地面固定参考区",
                        "min": [-1.7, 0.0, -1.3],
                        "max": [1.65, 0.08, 1.2],
                    },
                    {
                        "name": "后墙固定参考区",
                        "min": [-1.7, 0.08, -1.45],
                        "max": [1.65, 2.1, -1.25],
                    },
                    {
                        "name": "左侧墙固定参考区",
                        "min": [-1.9, 0.08, -1.3],
                        "max": [-1.72, 2.1, 1.2],
                    },
                    {
                        "name": "右侧固定支架",
                        "min": [0.82, 0.0, -1.4],
                        "max": [1.62, 0.95, -0.72],
                    },
                    {
                        "name": "左侧固定立柱",
                        "min": [-1.5, 0.0, -1.18],
                        "max": [-1.2, 1.9, -0.9],
                    },
                ],
                "exclude_rois": [
                    OCCUPANCY_EXCLUDE,
                    {
                        "name": "检修区可能移动物品区域（排除在配准参考之外）",
                        "min": list(INSPECTION_ZONE["min"]),
                        "max": list(INSPECTION_ZONE["max"]),
                    },
                ],
                "thresholds": {
                    "voxel_mm": 20.0,
                    "tolerance_mm": 60.0,
                    "min_voxels": 8,
                    "registration_mode": "pre_registered",
                    "max_registration_p90_m": 0.05,
                    "visibility_check": True,
                    "version": 1,
                    "version_id": "TV-0001",
                    "updated_at": generated_at,
                    "note": "合成样例初始阈值（仅用于软件联调，不是现场标定结果）",
                },
                "threshold_history": [
                    {
                        "voxel_mm": 20.0,
                        "tolerance_mm": 60.0,
                        "min_voxels": 8,
                        "registration_mode": "pre_registered",
                        "max_registration_p90_m": 0.05,
                        "visibility_check": True,
                        "version": 1,
                        "version_id": "TV-0001",
                        "updated_at": generated_at,
                        "note": "合成样例初始阈值（仅用于软件联调，不是现场标定结果）",
                    }
                ],
                "baseline_versions": [
                    {
                        "version": 1,
                        "version_id": "BV-0001",
                        "capture_id": "T0-baseline-A",
                        "label": "T0 空置基准 · 工具箱在检修区外 A（合成）",
                        "confirmed_empty": True,
                        "confirmed_at": generated_at,
                        "confirmed_by": "合成样例管理员（脚本生成，仅用于联调）",
                        "note": "T0 时空置检修区（工具箱在 A，位于检修区外）；合成样例，非现场确认。",
                        "active": True,
                        "capture_acquired_at": "2026-12-15T08:00:00+00:00",
                        "capture_device_type": "程序化合成点云（非实测设备）",
                        "capture_source": SYNTHETIC_SOURCE,
                    }
                ],
                "active_baseline_version": "BV-0001",
                "note": "检修区固定为工具箱 B 位置；墙面/地面/立柱/固定支架作为配准参考；工具箱可能移动区域排除出配准参考。所有轮次均为合成联调数据。",
            },
            "default_params": {
                "voxel_mm": 20.0,
                "tolerance_mm": 60.0,
                "min_voxels": 8,
                "registration_mode": "pre_registered",
            },
            "default_baseline_id": "T0-baseline-A",
            "default_rescan_id": "T1-static-A",
            "demo_rescan_ids": {
                "static": "T1-static-A",
                "change": "T2-moved-B",
                "occluded": "T3-occluded-B",
                "removed": "T4-removed-A",
                "outside_zone": "T5-outside-C",
                "unit_mismatch": "T6-unit-mm",
                "bad_registration": "T7-bad-registration",
            },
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
            "note": "所有 T0~T7 均为程序化合成的测试点云（合成移位/占用对照样例），不是真实扫描复扫；真实工位验收需要同一工位独立复扫。检修区占用巡检默认用 BV-0001（T0）作为空置基准。",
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
                {
                    "name": "阀门周边固定参考区（真实资产未独立复扫，仅联调）",
                    "min": [-1.6, 0.7, 1.4],
                    "max": [0.9, 2.3, 3.3],
                },
            ],
            "exclude_rois": [],
            "default_params": {
                "voxel_mm": 20.0,
                "tolerance_mm": 60.0,
                "min_voxels": 8,
                "registration_mode": "pre_registered",
            },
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
            "transform": {
                "type": "identity",
                "note": "场景展示坐标（按站点位置相似校准）",
            },
            "note": "真实重建，但与 LiDAR 属同一期现场且传感器/重建方式不同；仅用于联调，不构成真实变化验收。",
        },
    ]

    registry = {
        "generated_at": generated_at,
        "note": "两期采集清单。synthetic=true 为合成移位样例（非实测复扫）；synthetic=false 为真实资产（同一期几何对照）；real-station-01 为待补采真实复扫的三期目录模板。",
        "stations": stations,
        "captures": station_captures + real_captures,
    }
    REGISTRY_PATH.write_text(
        json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "registry": str(REGISTRY_PATH),
                "counts": {key: len(clouds[key][0]) for key in clouds},
                "files": {key: str(path) for key, path in files.items()},
                "photos": {key: str(value[0]) for key, value in photos.items()},
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
