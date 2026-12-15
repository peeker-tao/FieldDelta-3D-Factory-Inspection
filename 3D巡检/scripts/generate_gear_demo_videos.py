"""Generate clearly-labelled synthetic fixed-camera gear bench videos.

These clips are programmatically rendered samples for software integration and
repeatable acceptance runs.  They are NOT real bench recordings; every clip
carries a visible watermark and the registry marks ``synthetic: true``.

Videos (640x480, 15 fps, WebM/VP9, browser playable):
- gear_normal_dip_recover: 30 rpm -> commanded slowdown to 14 rpm -> back to 30 rpm
- gear_short_occlusion: 30 rpm with marker occlusion and a blurred segment
- gear_visible_stop: 30 rpm -> visibly stopped (marker still visible)

The generator also writes ``data/gear/registry.json`` with default analysis
configs and the synthetic command profile used only for software self-checks.
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
GEAR_DIR = ROOT / "data" / "gear"
VIDEO_DIR = GEAR_DIR / "videos"

WIDTH, HEIGHT = 640, 480
FPS = 15
CENTER = (320, 240)
ROI = [150, 70, 340, 340]
TEETH = 14
OUTER_R = 158
ROOT_R = 132
BODY_R = 112
HUB_R = 30
MARKER_R = 98
MARKER_DOT_R = 10
MARKER_BGR = (0, 140, 255)  # orange marker, detectable in HSV range 0-30
GEAR_COLOR = (116, 124, 131)
GEAR_INNER = (88, 96, 103)
HUB_COLOR = (158, 166, 170)

DEFAULT_CONFIG = {
    "roi": ROI,
    "center": list(CENTER),
    "target_rpm": 30.0,
    "marker_hsv_lower": [0, 110, 110],
    "marker_hsv_upper": [30, 255, 255],
    "min_marker_area": 40,
    "max_marker_area": 3000,
    "min_circularity": 0.5,
    "min_quality": 0.35,
    "blur_var_min": 30.0,
    "max_marker_jump_px": 180.0,
    "window_sec": 1.2,
    "min_window_samples": 6,
    "min_valid_ratio": 0.5,
    "max_fit_rms_deg": 10.0,
    "deviation_ratio": 0.2,
    "deviation_duration_s": 1.0,
    "stop_rpm_eps": 1.0,
    "stop_duration_s": 1.5,
    "hysteresis_ratio": 0.5,
}


def rpm_at(t: float, control_points: list[list[float]]) -> float:
    points = [(float(p[0]), float(p[1])) for p in control_points]
    if t <= points[0][0]:
        return points[0][1]
    for (t0, r0), (t1, r1) in zip(points[:-1], points[1:]):
        if t0 <= t <= t1:
            if t1 - t0 <= 1e-9:
                return r1
            return r0 + (r1 - r0) * (t - t0) / (t1 - t0)
    return points[-1][1]


def build_angle_lookup(control_points: list[list[float]], duration: float):
    step = 1.0 / 600.0
    times = np.arange(0.0, duration + step, step)
    rpms = np.array([rpm_at(float(t), control_points) for t in times])
    deg_per_s = rpms * 6.0
    angle = np.concatenate(
        [[0.0], np.cumsum((deg_per_s[:-1] + deg_per_s[1:]) * 0.5 * step)]
    )

    def angle_at(t: float) -> float:
        return float(np.interp(t, times, angle))

    return angle_at


def polar(radius: float, angle_rad: float) -> tuple[float, float]:
    return CENTER[0] + radius * math.cos(angle_rad), CENTER[1] - radius * math.sin(
        angle_rad
    )


def draw_background() -> np.ndarray:
    image = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
    # Vertical gradient bench backdrop (low saturation so HSV mask ignores it).
    for y in range(HEIGHT):
        shade = int(28 + 16 * (1 - y / HEIGHT))
        image[y, :] = (shade + 10, shade + 4, shade)
    # Static mounting frame / plate behind the gear.
    cv2.circle(image, CENTER, 185, (52, 56, 59), -1)
    cv2.circle(image, CENTER, 185, (86, 92, 96), 3)
    for k in range(6):
        a = 2 * math.pi * k / 6 + 0.26
        bx, by = polar(168, a)
        cv2.circle(image, (int(bx), int(by)), 6, (112, 118, 122), -1)
    cv2.rectangle(image, (120, 420), (520, 458), (48, 52, 55), -1)
    cv2.rectangle(image, (120, 420), (520, 458), (78, 84, 88), 2)
    return image


def gear_polygon(angle_deg: float) -> np.ndarray:
    angle = math.radians(angle_deg)
    step = 2 * math.pi / TEETH
    points = []
    for k in range(TEETH):
        base = step * k
        for frac, radius in (
            (0.00, ROOT_R),
            (0.16, OUTER_R),
            (0.46, OUTER_R),
            (0.62, ROOT_R),
        ):
            points.append(polar(radius, base + frac * step + angle))
    return np.round(np.array(points)).astype(np.int32)


def draw_frame(
    base: np.ndarray,
    angle_deg: float,
    t: float,
    occluded: bool,
    blur_sigma: float,
    rng: np.random.Generator,
) -> np.ndarray:
    frame = base.copy()
    angle = math.radians(angle_deg)
    polygon = gear_polygon(angle_deg)
    cv2.fillPoly(frame, [polygon], GEAR_COLOR)
    cv2.polylines(frame, [polygon], True, (62, 68, 73), 2, cv2.LINE_AA)
    cv2.circle(frame, CENTER, BODY_R, GEAR_INNER, -1)
    cv2.circle(frame, CENTER, BODY_R, (58, 64, 69), 2)
    # Five lightening holes (rotate with the gear).
    for k in range(5):
        hx, hy = polar(74, angle + 2 * math.pi * k / 5 + 0.3)
        cv2.circle(frame, (int(round(hx)), int(round(hy))), 15, (34, 38, 42), -1)
        cv2.circle(frame, (int(round(hx)), int(round(hy))), 15, (70, 76, 81), 2)
    cv2.circle(frame, CENTER, HUB_R, HUB_COLOR, -1)
    cv2.circle(frame, CENTER, HUB_R, (72, 78, 82), 2)
    cv2.circle(frame, CENTER, 8, (60, 64, 68), -1)
    # Rotation marker: a solid orange dot on the gear face.
    mx, my = polar(MARKER_R, angle)
    mx_i, my_i = int(round(mx)), int(round(my))
    if not occluded:
        cv2.circle(frame, (mx_i, my_i), MARKER_DOT_R + 2, (36, 44, 52), -1)
        cv2.circle(frame, (mx_i, my_i), MARKER_DOT_R, MARKER_BGR, -1, cv2.LINE_AA)
        cv2.circle(frame, (mx_i, my_i), MARKER_DOT_R, (0, 90, 190), 1, cv2.LINE_AA)
    else:
        # Dark plate blocking the inner gear face, including the marker orbit.
        cv2.circle(frame, CENTER, 122, (26, 30, 34), -1)
        cv2.circle(frame, CENTER, 122, (58, 63, 68), 3)
        cv2.circle(frame, CENTER, 30, (48, 52, 56), -1)
    # Mild sensor/compression noise.
    noise = rng.normal(0.0, 2.2, frame.shape).astype(np.float32)
    frame = np.clip(frame.astype(np.float32) + noise, 0, 255).astype(np.uint8)
    # Fixed overlays outside the ROI.
    cv2.putText(
        frame,
        f"t={t:05.2f}s",
        (10, 24),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        (200, 215, 220),
        1,
        cv2.LINE_AA,
    )
    cv2.putText(
        frame,
        "SYNTHETIC BENCH SAMPLE - NOT REAL VIDEO",
        (150, 470),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.45,
        (170, 188, 196),
        1,
        cv2.LINE_AA,
    )
    if blur_sigma > 0:
        frame = cv2.GaussianBlur(frame, (0, 0), blur_sigma)
    return frame


def render_video(
    path: Path,
    duration: float,
    control_points: list[list[float]],
    occlusion_windows: list[tuple[float, float]],
    blur_windows: list[tuple[float, float]],
) -> dict:
    angle_at = build_angle_lookup(control_points, duration)
    rng = np.random.default_rng(20261215)
    base = draw_background()
    # OpenCV 的 VP90 写入 MP4 会使用 vp09 标签；浏览器可原生解码 MP4/VP9。
    # 本机 WebM 解复用器不可用、无 H.264 编码器，因此采用 MP4(VP9) 作为样例容器。
    writer = cv2.VideoWriter(
        str(path), cv2.VideoWriter_fourcc(*"VP90"), FPS, (WIDTH, HEIGHT)
    )
    if not writer.isOpened():
        raise RuntimeError(f"无法创建视频编码器：{path}")
    frame_count = int(round(duration * FPS))
    try:
        for index in range(frame_count):
            t = index / FPS
            occluded = any(a <= t <= b for a, b in occlusion_windows)
            blur_sigma = 9.0 if any(a <= t <= b for a, b in blur_windows) else 0.0
            angle = angle_at(t) % 360.0
            frame = draw_frame(base, angle, t, occluded, blur_sigma, rng)
            writer.write(frame)
    finally:
        writer.release()
    return {
        "fps": FPS,
        "width": WIDTH,
        "height": HEIGHT,
        "frame_count": frame_count,
        "duration_s": round(frame_count / FPS, 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, default=VIDEO_DIR)
    parser.add_argument("--registry", type=Path, default=GEAR_DIR / "registry.json")
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    args.registry.parent.mkdir(parents=True, exist_ok=True)

    samples = [
        {
            "id": "gear_normal_dip_recover",
            "filename": "gear_normal_dip_recover.mp4",
            "label": "正常转动 → 指令降速 → 恢复（程序化合成样例）",
            "notes": "合成样例视频（非实测台架视频）：0-4.0s 30rpm；4.0-4.45s 降速至 14rpm；4.45-10.0s 14rpm；10.0-10.45s 恢复至 30rpm。",
            "duration": 16.0,
            "control_points": [
                [0.0, 30.0],
                [4.0, 30.0],
                [4.45, 14.0],
                [10.0, 14.0],
                [10.45, 30.0],
                [16.0, 30.0],
            ],
            "occlusion": [],
            "blur": [],
            "anomaly_windows": [{"type": "转速偏低", "start_s": 4.0, "end_s": 10.0}],
            "normal_windows": [[0.0, 4.0], [10.45, 16.0]],
            "occlusion_windows": [],
            "blur_windows": [],
        },
        {
            "id": "gear_short_occlusion",
            "filename": "gear_short_occlusion.mp4",
            "label": "短时遮挡 + 画面模糊（程序化合成样例）",
            "notes": "合成样例视频（非实测台架视频）：恒定 30rpm；4.0-6.2s 标记被遮挡；9.0-10.0s 画面模糊。用于验证“无法测量”且不误报停转。",
            "duration": 14.0,
            "control_points": [[0.0, 30.0], [14.0, 30.0]],
            "occlusion": [(4.0, 6.2)],
            "blur": [(9.0, 10.0)],
            "anomaly_windows": [],
            "normal_windows": [[0.0, 4.0], [6.2, 9.0], [10.0, 14.0]],
            "occlusion_windows": [[4.0, 6.2]],
            "blur_windows": [[9.0, 10.0]],
        },
        {
            "id": "gear_visible_stop",
            "filename": "gear_visible_stop.mp4",
            "label": "可观测静止 → 停止（程序化合成样例）",
            "notes": "合成样例视频（非实测台架视频）：0-5.0s 30rpm；5.0-5.25s 降至 0；5.25-12s 静止且标记始终可见。",
            "duration": 12.0,
            "control_points": [[0.0, 30.0], [5.0, 30.0], [5.25, 0.0], [12.0, 0.0]],
            "occlusion": [],
            "blur": [],
            "anomaly_windows": [{"type": "停止", "start_s": 5.0, "end_s": 12.0}],
            "normal_windows": [[0.0, 5.0]],
            "occlusion_windows": [],
            "blur_windows": [],
        },
    ]

    entries = []
    for sample in samples:
        path = args.out_dir / sample["filename"]
        meta = render_video(
            path,
            sample["duration"],
            sample["control_points"],
            sample["occlusion"],
            sample["blur"],
        )
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        entry = {
            "id": sample["id"],
            "file": path.relative_to(ROOT).as_posix(),
            "label": sample["label"],
            "source": "程序化合成样例（非实测台架视频）",
            "dataset": "GEAR-SYNTHETIC",
            "synthetic": True,
            "notes": sample["notes"],
            "fps": meta["fps"],
            "width": meta["width"],
            "height": meta["height"],
            "frame_count": meta["frame_count"],
            "duration_s": meta["duration_s"],
            "config": config,
            "synthetic_truth": {
                "note": "生成脚本的指令转速曲线，仅用于软件联调自检（非独立编码器/转速计参考）。",
                "control_points": sample["control_points"],
                "anomaly_windows": sample["anomaly_windows"],
                "normal_windows": sample["normal_windows"],
                "occlusion_windows": sample["occlusion_windows"],
                "blur_windows": sample["blur_windows"],
            },
        }
        entries.append(entry)
        print(
            f"wrote {path} ({meta['frame_count']} frames, {meta['duration_s']} s, {path.stat().st_size} bytes)"
        )

    registry = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "note": "固定机位齿轮台架视频清单；synthetic=true 表示程序化合成样例（非实测台架视频）。",
        "videos": entries,
    }
    args.registry.write_text(
        json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"registry: {args.registry}")


if __name__ == "__main__":
    main()
