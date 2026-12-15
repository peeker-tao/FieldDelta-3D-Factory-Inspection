"""Generate synthetic demo images and a clearly labeled procedural scene asset."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "data" / "demo"
DEMO.mkdir(parents=True, exist_ok=True)


def gauge_image(angle_degrees: float, filename: str) -> None:
    size = 480
    image = np.full((size, size, 3), (35, 44, 49), dtype=np.uint8)
    center, radius = (240, 240), 170
    cv2.circle(image, center, radius + 16, (54, 68, 72), -1, cv2.LINE_AA)
    cv2.circle(image, center, radius, (206, 214, 205), -1, cv2.LINE_AA)
    cv2.circle(image, center, radius, (78, 93, 88), 3, cv2.LINE_AA)
    # The gauge's visual scale runs from 0 to 8, counter-clockwise.
    for value in range(9):
        theta = np.deg2rad(205 - value * 31)
        inner = (
            int(center[0] + np.cos(theta) * 132),
            int(center[1] - np.sin(theta) * 132),
        )
        outer = (
            int(center[0] + np.cos(theta) * (151 if value % 2 == 0 else 143)),
            int(center[1] - np.sin(theta) * (151 if value % 2 == 0 else 143)),
        )
        color = (60, 75, 235) if value >= 7 else (41, 58, 53)
        cv2.line(image, inner, outer, color, 5 if value % 2 == 0 else 3, cv2.LINE_AA)
        label = (
            int(center[0] + np.cos(theta) * 108),
            int(center[1] - np.sin(theta) * 108),
        )
        cv2.putText(
            image,
            str(value),
            (label[0] - 8, label[1] + 8),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            (40, 54, 52),
            2,
            cv2.LINE_AA,
        )
    theta = np.deg2rad(angle_degrees)
    tip = (int(center[0] + np.cos(theta) * 125), int(center[1] - np.sin(theta) * 125))
    cv2.line(image, center, tip, (35, 45, 205), 8, cv2.LINE_AA)
    cv2.circle(image, center, 13, (50, 67, 68), -1, cv2.LINE_AA)
    cv2.circle(image, center, 6, (183, 157, 89), -1, cv2.LINE_AA)
    cv2.putText(
        image,
        "SIMULATED GAUGE",
        (114, 55),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.65,
        (170, 190, 186),
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        image,
        "bar",
        (220, 389),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (83, 103, 97),
        2,
        cv2.LINE_AA,
    )
    cv2.imwrite(str(DEMO / filename), image, [cv2.IMWRITE_JPEG_QUALITY, 95])


def thermal_image(filename: str) -> None:
    h, w = 360, 480
    y, x = np.mgrid[0:h, 0:w]
    temperature = (25 + 2 * np.sin(x / 55) + 1.4 * np.cos(y / 48)).astype(np.float32)
    hot = ((x - 295) ** 2 / 42**2 + (y - 185) ** 2 / 36**2) < 1
    temperature[hot] += 18 + 4 * np.exp(
        -((x[hot] - 295) ** 2 + (y[hot] - 185) ** 2) / 400
    )
    normalized = np.clip((temperature - 18) * 5, 0, 255).astype(np.uint8)
    image = cv2.applyColorMap(normalized, cv2.COLORMAP_JET)
    image[hot] = (0, 0, 255)
    cv2.rectangle(image, (35, 32), (445, 330), (220, 220, 220), 2)
    cv2.putText(
        image,
        "SIMULATED THERMAL / NO CALIBRATION",
        (39, 23),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.48,
        (245, 245, 245),
        1,
        cv2.LINE_AA,
    )
    cv2.imwrite(str(DEMO / filename), image, [cv2.IMWRITE_JPEG_QUALITY, 95])
    np.save(DEMO / "thermal_temperature.npy", temperature)


def make_point_cloud() -> None:
    # A lightweight sampled cloud proxy, not VGGT output or measured LiDAR.
    points: list[tuple[float, float, float, int, int, int]] = []
    rng = np.random.default_rng(20261215)
    for _ in range(2200):
        x = rng.uniform(-5.3, 5.3)
        z = rng.uniform(-4.4, 4.4)
        points.append((x, 0.02 + rng.normal(0, 0.018), z, 43, 69, 75))
    # Pump casing as noisy cuboid surfaces.
    for _ in range(1200):
        x, y, z = (
            rng.uniform(-3.05, -1.35),
            rng.uniform(0.12, 1.14),
            rng.uniform(-1.3, -0.1),
        )
        face = rng.integers(0, 3)
        if face == 0:
            x = rng.choice([-3.05, -1.35])
        elif face == 1:
            y = rng.choice([0.12, 1.14])
        else:
            z = rng.choice([-1.3, -0.1])
        points.append((x, y, z, 60, 112, 121))
    # Upright and horizontal pipe samples.
    for _ in range(900):
        t = rng.uniform(0, 1)
        theta = rng.uniform(0, 2 * np.pi)
        radius = 0.14 + rng.normal(0, 0.012)
        if t < 0.45:
            x, y, z = (
                -0.72 + np.cos(theta) * radius,
                0.65 + t * 1.65,
                -0.7 + np.sin(theta) * radius,
            )
        else:
            x, y, z = (
                -0.72 + (t - 0.45) / 0.55 * 2.2,
                2.3 + np.cos(theta) * radius,
                -0.7 + np.sin(theta) * radius,
            )
        points.append((x, y, z, 134, 157, 157))
    path = DEMO / "scene_proxy.ply"
    with path.open("w", encoding="ascii") as f:
        f.write(
            "ply\nformat ascii 1.0\ncomment SIMULATED procedural proxy; NOT VGGT reconstruction or measured LiDAR\n"
        )
        f.write(
            f"element vertex {len(points)}\nproperty float x\nproperty float y\nproperty float z\n"
        )
        f.write(
            "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n"
        )
        for p in points:
            f.write(f"{p[0]:.4f} {p[1]:.4f} {p[2]:.4f} {p[3]} {p[4]} {p[5]}\n")


gauge_image(90, "gauge_normal.jpg")
gauge_image(166, "gauge_out_of_range.jpg")
thermal_image("thermal_hotspot.jpg")
make_point_cloud()
scene = {
    "title": "A区泵阀巡检工位",
    "source": "模拟样例 / 程序化构建",
    "scene_type": "simulated-procedural",
    "scale_status": "未校准",
    "coordinate_system": "场景坐标（单位未标定）",
    "point_cloud": "data/demo/scene_proxy.ply",
    "point_count": 4300,
    "demo": True,
    "reconstruction_engine": "procedural-demo",
    "devices": [
        {
            "id": "P-101",
            "name": "泵体 P-101",
            "kind": "离心泵",
            "state": "运行正常",
            "position": [-2.2, 0.8, -0.7],
            "color": "#56cbb4",
        },
        {
            "id": "G-201",
            "name": "仪表 G-201",
            "kind": "压力表",
            "state": "待巡检",
            "position": [1.5, 1.48, -0.35],
            "color": "#e4ad55",
        },
        {
            "id": "C-01",
            "name": "控制柜 C-01",
            "kind": "控制柜",
            "state": "运行正常",
            "position": [2.85, 0.47, 1.05],
            "color": "#83a4aa",
        },
    ],
    "demo_assets": {
        "gauge_normal": "data/demo/gauge_normal.jpg",
        "gauge_out_of_range": "data/demo/gauge_out_of_range.jpg",
        "thermal_hotspot": "data/demo/thermal_hotspot.jpg",
        "thermal_temperature_matrix": "data/demo/thermal_temperature.npy",
    },
}
(DEMO / "scene.json").write_text(
    json.dumps(scene, ensure_ascii=False, indent=2), encoding="utf-8"
)
print(f"Generated explicitly simulated assets under {DEMO}")
