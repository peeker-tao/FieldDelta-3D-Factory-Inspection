"""Fixed-camera single-gear video inspection (OpenCV marker tracking).

The module is intentionally independent of the FastAPI layer: it loads videos
from the gear registry, tracks a coloured rotation marker inside a configured
gear ROI, unwraps the marker angle across 0/360 degrees, estimates RPM in a
sliding time window and produces sustained anomaly events with recovery times.

Design notes:
- Marker detection is the first-version fixed-marker approach (HSV threshold +
  contour geometry).  No CoTracker dependency is needed for short clips.
- Measurement is only reported when enough valid observations exist in the
  sliding window; otherwise the status is ``无法测量``.  ``停止`` is only
  declared when the marker is continuously observable and stationary for the
  configured duration, so occlusion or tracking failure never becomes a false
  stop alarm.
- If an external encoder/tachometer reference is supplied it is time-aligned
  and the video RPM error is reported; without one the absolute accuracy fields
  stay empty (null) as required.
"""

from __future__ import annotations

import json
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
GEAR_DIR = DATA_DIR / "gear"
VIDEO_DIR = GEAR_DIR / "videos"
ANALYSIS_DIR = GEAR_DIR / "analysis"
REGISTRY_PATH = GEAR_DIR / "registry.json"
DEVICES_PATH = GEAR_DIR / "devices.json"

VIDEO_EXTENSIONS = {".webm", ".mp4", ".avi", ".mov", ".mkv", ".m4v"}
ENGINE_VERSION = 3

DEFAULT_CONFIG: dict[str, Any] = {
    "roi": [150, 70, 340, 340],
    "center": [320, 240],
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
    "min_window_span_s": 0.4,
    "min_valid_ratio": 0.5,
    "max_fit_rms_deg": 10.0,
    "deviation_ratio": 0.2,
    "deviation_duration_s": 1.0,
    "stop_rpm_eps": 1.0,
    "stop_duration_s": 1.5,
    "hysteresis_ratio": 0.5,
    "unwrap_reset_gap_s": 0.7,
    "evidence_before_s": 0.6,
    "evidence_after_s": 0.6,
}

CONFIG_LIMITS: dict[str, tuple[float, float]] = {
    "target_rpm": (0.1, 12000.0),
    "min_marker_area": (1, 200000),
    "max_marker_area": (1, 500000),
    "min_circularity": (0.05, 1.0),
    "min_quality": (0.0, 1.0),
    "blur_var_min": (0.0, 10000.0),
    "max_marker_jump_px": (5.0, 5000.0),
    "window_sec": (0.1, 10.0),
    "min_window_samples": (2, 500),
    "min_window_span_s": (0.05, 10.0),
    "min_valid_ratio": (0.05, 1.0),
    "max_fit_rms_deg": (1.0, 180.0),
    "deviation_ratio": (0.01, 0.95),
    "deviation_duration_s": (0.1, 30.0),
    "stop_rpm_eps": (0.0, 100.0),
    "stop_duration_s": (0.2, 60.0),
    "hysteresis_ratio": (0.05, 0.95),
    "unwrap_reset_gap_s": (0.1, 10.0),
    "evidence_before_s": (0.0, 5.0),
    "evidence_after_s": (0.0, 5.0),
}


# ---------------------------------------------------------------------------
# Registry / catalog helpers


def ensure_dirs() -> None:
    for directory in (GEAR_DIR, VIDEO_DIR, ANALYSIS_DIR):
        directory.mkdir(parents=True, exist_ok=True)


def _slug(text: str) -> str:
    return (
        "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in text).strip("-")
        or "video"
    )


def probe_video(path: Path) -> dict[str, Any]:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError(f"无法打开视频文件：{path}")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if not math.isfinite(fps) or fps <= 0.05:
            fps = 15.0
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    finally:
        cap.release()
    if width <= 0 or height <= 0:
        raise ValueError("视频尺寸无效")
    duration = round(frame_count / fps, 3) if frame_count > 0 else 0.0
    return {
        "fps": round(fps, 4),
        "width": width,
        "height": height,
        "frame_count": frame_count,
        "duration_s": duration,
    }


def load_registry() -> dict[str, Any]:
    ensure_dirs()
    if not REGISTRY_PATH.is_file():
        return {"generated_at": None, "note": "", "videos": []}
    try:
        payload = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"generated_at": None, "note": "", "videos": []}
    if not isinstance(payload.get("videos"), list):
        payload["videos"] = []
    return payload


def save_registry(registry: dict[str, Any]) -> None:
    ensure_dirs()
    REGISTRY_PATH.write_text(
        json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def load_devices() -> list[dict[str, Any]]:
    ensure_dirs()
    if not DEVICES_PATH.is_file():
        return []
    try:
        payload = json.loads(DEVICES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if isinstance(payload, dict):
        payload = payload.get("devices", [])
    return [item for item in payload if isinstance(item, dict) and item.get("id")]


def _video_public(entry: dict[str, Any]) -> dict[str, Any]:
    path = (ROOT / str(entry.get("file", ""))).resolve()
    probe = {}
    if path.is_file():
        try:
            probe = probe_video(path)
        except ValueError:
            probe = {}
    merged = {
        "id": entry.get("id"),
        "file": entry.get("file"),
        "label": entry.get("label") or entry.get("id"),
        "source": entry.get("source") or "本地导入视频（待配置）",
        "dataset": entry.get("dataset") or "GEAR-VIDEO",
        "synthetic": bool(entry.get("synthetic", False)),
        "notes": entry.get("notes") or "",
        "fps": probe.get("fps", entry.get("fps")),
        "width": probe.get("width", entry.get("width")),
        "height": probe.get("height", entry.get("height")),
        "frame_count": probe.get("frame_count", entry.get("frame_count")),
        "duration_s": probe.get("duration_s", entry.get("duration_s")),
        "config": merge_config(DEFAULT_CONFIG, entry.get("config") or {}),
        "synthetic_truth": entry.get("synthetic_truth"),
        "created_at": entry.get("created_at"),
        "available": path.is_file(),
        "url": f"/api/gear/videos/{entry.get('id')}/file",
    }
    return merged


def list_videos() -> list[dict[str, Any]]:
    registry = load_registry()
    entries = [entry for entry in registry["videos"] if entry.get("id")]
    known_files = {
        str(Path(str(entry.get("file", ""))).as_posix())
        for entry in entries
        if entry.get("file")
    }
    # Auto-discover dropped-in files so fixed-camera clips can be imported by
    # simply placing them under data/gear/videos.
    if VIDEO_DIR.is_dir():
        for path in sorted(VIDEO_DIR.iterdir()):
            if not path.is_file() or path.suffix.lower() not in VIDEO_EXTENSIONS:
                continue
            relative = path.relative_to(ROOT).as_posix()
            if relative in known_files:
                continue
            try:
                probe = probe_video(path)
            except ValueError:
                continue
            entries.append(
                {
                    "id": _slug(path.stem),
                    "file": relative,
                    "label": path.stem,
                    "source": "本地导入固定机位视频（未登记）",
                    "dataset": "GEAR-VIDEO",
                    "synthetic": False,
                    "notes": "自动发现于 data/gear/videos；请确认 ROI/轴心/目标转速后再分析。",
                    "config": json.loads(json.dumps(DEFAULT_CONFIG)),
                    **probe,
                }
            )
    return [_video_public(entry) for entry in entries]


def get_video(video_id: str) -> dict[str, Any]:
    for entry in list_videos():
        if entry.get("id") == video_id:
            if not entry.get("available"):
                raise FileNotFoundError(f"视频文件不存在：{entry.get('file')}")
            return entry
    raise KeyError(f"视频不存在：{video_id}")


def register_video(
    path: Path,
    *,
    video_id: str | None = None,
    label: str | None = None,
    source: str | None = None,
    dataset: str | None = None,
    synthetic: bool = False,
    notes: str = "",
    config: dict[str, Any] | None = None,
    synthetic_truth: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ensure_dirs()
    path = path.resolve()
    if not path.is_file():
        raise FileNotFoundError(f"视频文件不存在：{path}")
    if not path.is_relative_to(ROOT.resolve()):
        raise ValueError("视频必须位于项目目录内")
    if path.suffix.lower() not in VIDEO_EXTENSIONS:
        raise ValueError("不支持的视频格式")
    probe = probe_video(path)
    registry = load_registry()
    existing = None
    relative = path.relative_to(ROOT).as_posix()
    for entry in registry["videos"]:
        if entry.get("file") == relative or (video_id and entry.get("id") == video_id):
            existing = entry
            break
    new_id = video_id or (existing or {}).get("id") or _slug(path.stem)
    entry = {
        "id": new_id,
        "file": relative,
        "label": label or (existing or {}).get("label") or path.stem,
        "source": source or (existing or {}).get("source") or "本地导入固定机位视频",
        "dataset": dataset or (existing or {}).get("dataset") or "GEAR-VIDEO",
        "synthetic": bool(synthetic or (existing or {}).get("synthetic", False)),
        "notes": notes or (existing or {}).get("notes") or "",
        "config": merge_config(
            DEFAULT_CONFIG,
            config if config is not None else (existing or {}).get("config") or {},
        ),
        "synthetic_truth": (
            synthetic_truth
            if synthetic_truth is not None
            else (existing or {}).get("synthetic_truth")
        ),
        "created_at": (existing or {}).get("created_at")
        or datetime.now(timezone.utc).isoformat(),
        **probe,
    }
    if existing is not None:
        registry["videos"] = [
            entry if item is existing else item for item in registry["videos"]
        ]
    else:
        registry["videos"].append(entry)
    save_registry(registry)
    return _video_public(entry)


# ---------------------------------------------------------------------------
# Config helpers


def _as_float(value: Any, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"参数 {name} 必须为数字") from exc
    if not math.isfinite(number):
        raise ValueError(f"参数 {name} 必须为有限数字")
    return number


def _as_point(value: Any, name: str, length: int) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != length:
        raise ValueError(f"参数 {name} 必须包含 {length} 个数字")
    return [float(_as_float(item, name)) for item in value]


def merge_config(
    base: dict[str, Any] | None, override: dict[str, Any] | None
) -> dict[str, Any]:
    merged = json.loads(json.dumps(DEFAULT_CONFIG))
    for source in (base or {}, override or {}):
        if not isinstance(source, dict):
            continue
        for key, value in source.items():
            if value is not None:
                merged[key] = value
    merged["roi"] = [int(round(v)) for v in _as_point(merged["roi"], "roi", 4)]
    merged["center"] = [round(v, 2) for v in _as_point(merged["center"], "center", 2)]
    merged["marker_hsv_lower"] = [
        int(round(v))
        for v in _as_point(merged["marker_hsv_lower"], "marker_hsv_lower", 3)
    ]
    merged["marker_hsv_upper"] = [
        int(round(v))
        for v in _as_point(merged["marker_hsv_upper"], "marker_hsv_upper", 3)
    ]
    if merged["roi"][2] <= 0 or merged["roi"][3] <= 0:
        raise ValueError("ROI 宽高必须为正数")
    if (
        merged["marker_hsv_upper"][1] < merged["marker_hsv_lower"][1]
        or merged["marker_hsv_upper"][2] < merged["marker_hsv_lower"][2]
    ):
        raise ValueError("标记 HSV 上限不能小于下限")
    for key, (low, high) in CONFIG_LIMITS.items():
        number = _as_float(merged[key], key)
        if not low <= number <= high:
            raise ValueError(f"参数 {key}={number} 超出允许范围 [{low}, {high}]")
        merged[key] = number
    for key in (
        "min_marker_area",
        "max_marker_area",
        "min_window_samples",
        "roi",
        "center",
        "marker_hsv_lower",
        "marker_hsv_upper",
    ):
        if key in merged:
            merged[key] = merged[key]
    if merged["max_marker_area"] <= merged["min_marker_area"]:
        raise ValueError("max_marker_area 必须大于 min_marker_area")
    return merged


# ---------------------------------------------------------------------------
# Tracking / measurement


def _detect_marker(
    frame: np.ndarray,
    config: dict[str, Any],
    previous_marker: tuple[float, float] | None,
) -> dict[str, Any]:
    x, y, w, h = [int(v) for v in config["roi"]]
    image_h, image_w = frame.shape[:2]
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(image_w, x + w), min(image_h, y + h)
    if x1 <= x0 or y1 <= y0:
        return {"ok": False, "reason": "ROI 超出画面", "quality": 0.0, "blur_var": 0.0}
    roi = frame[y0:y1, x0:x1]
    gray_roi = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    blur_var = float(cv2.Laplacian(gray_roi, cv2.CV_64F).var())
    if blur_var < float(config["blur_var_min"]):
        return {
            "ok": False,
            "reason": f"画面模糊（Laplacian 方差 {blur_var:.1f} < {float(config['blur_var_min']):.1f}）",
            "quality": 0.0,
            "blur_var": round(blur_var, 2),
        }
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    lower = np.array(config["marker_hsv_lower"], dtype=np.uint8)
    upper = np.array(config["marker_hsv_upper"], dtype=np.uint8)
    mask = cv2.inRange(hsv, lower, upper)
    kernel = np.ones((3, 3), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    min_area = float(config["min_marker_area"])
    max_area = float(config["max_marker_area"])
    min_circ = float(config["min_circularity"])
    for contour in contours:
        area = float(cv2.contourArea(contour))
        if area < min_area or area > max_area:
            continue
        perimeter = float(cv2.arcLength(contour, True))
        if perimeter <= 1e-6:
            continue
        circularity = float(min(1.0, 4.0 * math.pi * area / (perimeter * perimeter)))
        if circularity < min_circ:
            continue
        moments = cv2.moments(contour)
        if moments["m00"] <= 1e-6:
            continue
        cx = moments["m10"] / moments["m00"] + x0
        cy = moments["m01"] / moments["m00"] + y0
        distance_penalty = 0.0
        if previous_marker is not None:
            distance = math.hypot(cx - previous_marker[0], cy - previous_marker[1])
            jump = float(config["max_marker_jump_px"])
            if distance > jump:
                # A sudden jump is a tracking failure rather than a real
                # observation; still keep it as candidate only if much larger.
                distance_penalty = min(1.0, (distance - jump) / max(jump, 1.0))
        score = (
            circularity * 0.55
            + min(1.0, area / max(min_area * 2.0, 1.0)) * 0.45
            - distance_penalty
        )
        if best is None or score > best["score"]:
            best = {
                "score": score,
                "area": area,
                "circularity": circularity,
                "marker": (cx, cy),
            }
    if best is None:
        return {
            "ok": False,
            "reason": "未检测到可识别的转动标记",
            "quality": 0.0,
            "blur_var": round(blur_var, 2),
        }
    blur_score = min(1.0, blur_var / max(float(config["blur_var_min"]) * 3.0, 1e-6))
    area_score = min(1.0, best["area"] / max(min_area * 2.0, 1.0))
    quality = 0.45 * best["circularity"] + 0.35 * area_score + 0.20 * blur_score
    quality = float(max(0.0, min(1.0, quality)))
    if quality < float(config["min_quality"]):
        return {
            "ok": False,
            "reason": f"标记检测质量不足（{quality:.2f} < {float(config['min_quality']):.2f}）",
            "quality": round(quality, 3),
            "blur_var": round(blur_var, 2),
            "marker": [round(best["marker"][0], 2), round(best["marker"][1], 2)],
        }
    if previous_marker is not None:
        distance = math.hypot(
            best["marker"][0] - previous_marker[0],
            best["marker"][1] - previous_marker[1],
        )
        if distance > float(config["max_marker_jump_px"]):
            return {
                "ok": False,
                "reason": f"标记位置跳变过大（{distance:.1f} px）",
                "quality": round(quality, 3),
                "blur_var": round(blur_var, 2),
                "marker": [round(best["marker"][0], 2), round(best["marker"][1], 2)],
            }
    return {
        "ok": True,
        "reason": None,
        "quality": round(quality, 3),
        "blur_var": round(blur_var, 2),
        "marker": [round(best["marker"][0], 2), round(best["marker"][1], 2)],
        "area": round(best["area"], 1),
        "circularity": round(best["circularity"], 3),
    }


def _classify_instant(
    abs_rpm: float, config: dict[str, Any], previous: str | None
) -> str:
    target = float(config["target_rpm"])
    ratio = float(config["deviation_ratio"])
    hys = float(config["hysteresis_ratio"])
    stop_eps = float(config["stop_rpm_eps"])
    if (
        previous == "转速偏低"
        and abs_rpm < target * (1.0 - ratio * hys)
        and abs_rpm > stop_eps
    ):
        return "转速偏低"
    if previous == "转速偏高" and abs_rpm > target * (1.0 + ratio * hys):
        return "转速偏高"
    if previous == "停止" and abs_rpm <= stop_eps * (1.0 + hys):
        return "停止"
    if abs_rpm <= stop_eps:
        return "停止"
    if abs_rpm < target * (1.0 - ratio):
        return "转速偏低"
    if abs_rpm > target * (1.0 + ratio):
        return "转速偏高"
    return "正常"


def _finalize_event(
    event: dict[str, Any], timeline: list[dict[str, Any]], config: dict[str, Any]
) -> None:
    onset = float(event["onset_time_s"])
    end = event.get("end_time_s")
    last_time = float(timeline[-1]["t"]) if timeline else onset
    limit = float(end) if end is not None else last_time + 1e-6
    rpms: list[float] = []
    times: list[float] = []
    for sample in timeline:
        t = float(sample["t"])
        if onset - 1e-6 <= t <= limit + 1e-6 and sample.get("rpm") is not None:
            rpms.append(abs(float(sample["rpm"])))
            times.append(t)
    event["samples"] = len(rpms)
    if rpms:
        arr = np.asarray(rpms, dtype=float)
        event["measured_rpm_median"] = round(float(np.median(arr)), 3)
        event["measured_rpm_mean"] = round(float(np.mean(arr)), 3)
        event["measured_rpm_min"] = round(float(np.min(arr)), 3)
        event["measured_rpm_max"] = round(float(np.max(arr)), 3)
        target = float(config["target_rpm"])
        event["target_rpm"] = target
        event["max_deviation_ratio"] = round(
            float(np.max(np.abs(arr - target))) / max(target, 1e-6), 4
        )
    else:
        event["measured_rpm_median"] = None
        event["measured_rpm_mean"] = None
        event["measured_rpm_min"] = None
        event["measured_rpm_max"] = None
        event["target_rpm"] = float(config["target_rpm"])
        event["max_deviation_ratio"] = None
    event["alert_time_s"] = round(float(event["alert_time_s"]), 3)
    event["onset_time_s"] = round(onset, 3)
    event["end_time_s"] = round(float(end), 3) if end is not None else None
    event["recovery_time_s"] = event["end_time_s"]
    event["recovered"] = bool(event.get("recovered", False))
    if end is not None:
        event["duration_s"] = round(float(end) - onset, 3)
    else:
        event["duration_s"] = round(max(last_time - onset, 0.0), 3)
    event["review_status"] = "待复核"
    event["target_rpm"] = float(config["target_rpm"])


def _command_rpm_at(t: float, control_points: list[list[float]]) -> float:
    points = [(float(p[0]), float(p[1])) for p in control_points]
    if not points:
        return float("nan")
    if t <= points[0][0]:
        return points[0][1]
    for (t0, r0), (t1, r1) in zip(points[:-1], points[1:]):
        if t0 <= t <= t1:
            if t1 - t0 <= 1e-9:
                return r1
            return r0 + (r1 - r0) * (t - t0) / (t1 - t0)
    return points[-1][1]


def align_reference(
    timeline: list[dict[str, Any]],
    reference: dict[str, Any] | None,
    *,
    search_range_s: float = 2.0,
    step_s: float = 0.05,
) -> dict[str, Any] | None:
    """Time-align an independent encoder/tachometer series to the video trace."""
    if not reference:
        return None
    times_raw = reference.get("timestamps_s")
    rpm_raw = reference.get("rpm")
    if not isinstance(times_raw, list) or not isinstance(rpm_raw, list):
        raise ValueError("参考转速需包含 timestamps_s 与 rpm 两个数组")
    if len(times_raw) != len(rpm_raw) or len(times_raw) < 3:
        raise ValueError("参考转速时间与数值长度不一致或数据过少")
    ref_t = np.asarray([float(v) for v in times_raw], dtype=float)
    ref_r = np.asarray([float(v) for v in rpm_raw], dtype=float)
    if not (np.all(np.isfinite(ref_t)) and np.all(np.isfinite(ref_r))):
        raise ValueError("参考转速包含无效值")
    order = np.argsort(ref_t)
    ref_t, ref_r = ref_t[order], ref_r[order]
    video_t = []
    video_r = []
    for sample in timeline:
        if sample.get("rpm") is None:
            continue
        video_t.append(float(sample.get("rpm_time_s", sample["t"])))
        video_r.append(abs(float(sample["rpm"])))
    if len(video_t) < 3:
        return {
            "source_label": reference.get("label") or "外部参考转速",
            "offset_s": None,
            "pairs": 0,
            "metrics": None,
            "note": "视频有效转速过少，无法与参考转速对齐",
        }
    vt = np.asarray(video_t)
    vr = np.asarray(video_r)
    best = None
    for offset in np.arange(-search_range_s, search_range_s + 1e-9, step_s):
        query = vt + offset
        inside = (query >= ref_t[0]) & (query <= ref_t[-1])
        pairs = int(inside.sum())
        if pairs < max(3, int(len(vt) * 0.3)):
            continue
        interp = np.interp(query[inside], ref_t, ref_r)
        err = vr[inside] - interp
        # Mean absolute error keeps transitions informative, unlike a median
        # that is flat while both series sit at a constant speed.
        score = float(np.mean(np.abs(err)))
        if best is None or score < best["score"]:
            best = {
                "score": score,
                "offset_s": round(float(offset), 3),
                "pairs": pairs,
                "errors": err,
                "query": query[inside],
                "video": vr[inside],
                "reference": interp,
            }
    if best is None:
        return {
            "source_label": reference.get("label") or "外部参考转速",
            "offset_s": None,
            "pairs": 0,
            "metrics": None,
            "note": "视频与参考转速时间没有足够重叠",
        }
    err = best["errors"]
    metrics = {
        "median_abs_error_rpm": round(float(np.median(np.abs(err))), 4),
        "mae_rpm": round(float(np.mean(np.abs(err))), 4),
        "rmse_rpm": round(float(np.sqrt(np.mean(err * err))), 4),
        "max_abs_error_rpm": round(float(np.max(np.abs(err))), 4),
        "median_signed_error_rpm": round(float(np.median(err)), 4),
    }
    return {
        "source_label": reference.get("label") or "外部参考转速",
        "offset_s": best["offset_s"],
        "pairs": best["pairs"],
        "metrics": metrics,
        "search_range_s": search_range_s,
        "step_s": step_s,
        "note": "按偏移搜寻找最小平均绝对误差，将参考时间 t_ref=t_video+offset 对齐（视频转速时间戳为滑动窗中点，已补偿窗口滞后）；误差单位为 rpm。",
    }


def _synthetic_self_check(
    timeline: list[dict[str, Any]],
    events: list[dict[str, Any]],
    truth: dict[str, Any] | None,
    config: dict[str, Any],
) -> dict[str, Any] | None:
    if not truth:
        return None
    control_points = truth.get("control_points") or []
    anomaly_windows = truth.get("anomaly_windows") or []
    normal_windows = truth.get("normal_windows") or []
    matched_events: set[int] = set()
    matched_windows: list[dict[str, Any]] = []
    for window in anomaly_windows:
        w_type = window.get("type")
        w_start = float(window.get("start_s", 0.0))
        w_end = float(window.get("end_s", 1e9))
        candidate = None
        for index, event in enumerate(events):
            if index in matched_events:
                continue
            if event.get("type") != w_type:
                continue
            onset = float(event.get("onset_time_s", 0.0))
            end_time = event.get("end_time_s")
            if onset <= w_end + 2.0 and (
                end_time is None or float(end_time) >= w_start - 1.0
            ):
                candidate = index
                break
        if candidate is not None:
            matched_events.add(candidate)
            event = events[candidate]
            matched_windows.append(
                {
                    "type": w_type,
                    "command_start_s": w_start,
                    "command_end_s": w_end,
                    "event_onset_s": event.get("onset_time_s"),
                    "event_alert_s": event.get("alert_time_s"),
                    "event_recovery_s": event.get("end_time_s"),
                    "detection_delay_s": round(
                        float(event.get("alert_time_s", 0.0)) - w_start, 3
                    ),
                    "recovery_delay_s": (
                        round(float(event["end_time_s"]) - w_end, 3)
                        if event.get("end_time_s") is not None
                        else None
                    ),
                }
            )
    false_alarms = [
        {
            "type": event.get("type"),
            "onset_time_s": event.get("onset_time_s"),
            "alert_time_s": event.get("alert_time_s"),
        }
        for index, event in enumerate(events)
        if index not in matched_events
    ]
    missed = []
    for window in anomaly_windows:
        if not any(
            m["type"] == window.get("type")
            and m["command_start_s"] == float(window.get("start_s", 0.0))
            for m in matched_windows
        ):
            missed.append(window)
    # RPM measurement error against generator command (software self-check only).
    rpm_errors = []
    normal_rpm_errors = []
    if control_points:
        for sample in timeline:
            if sample.get("rpm") is None:
                continue
            t = float(sample.get("rpm_time_s", sample["t"]))
            command = _command_rpm_at(t, control_points)
            if not math.isfinite(command):
                continue
            error = abs(float(sample["rpm"])) - abs(float(command))
            rpm_errors.append(error)
            in_normal = any(
                float(win[0]) <= t <= float(win[1])
                for win in normal_windows
                if len(win) >= 2
            )
            if in_normal:
                normal_rpm_errors.append(error)

    def stats(values: list[float]) -> dict[str, Any] | None:
        if not values:
            return None
        arr = np.asarray(values, dtype=float)
        return {
            "median_abs_error_rpm": round(float(np.median(np.abs(arr))), 3),
            "mae_rpm": round(float(np.mean(np.abs(arr))), 3),
            "p90_abs_error_rpm": round(float(np.percentile(np.abs(arr), 90)), 3),
            "max_abs_error_rpm": round(float(np.max(np.abs(arr))), 3),
        }

    false_alarm_in_normal = [
        event
        for index, event in enumerate(events)
        if index not in matched_events
        and any(
            float(win[0]) <= float(event.get("onset_time_s", 0.0)) <= float(win[1])
            for win in normal_windows
            if len(win) >= 2
        )
    ]
    return {
        "label": "合成指令自检（非独立编码器/转速计参考，仅用于软件联调）",
        "truth_note": truth.get("note"),
        "expected_windows": anomaly_windows,
        "matched_windows": matched_windows,
        "false_alarm_count": len(false_alarms),
        "false_alarms": false_alarms,
        "false_alarm_in_command_normal_count": len(false_alarm_in_normal),
        "missed_alarm_count": len(missed),
        "missed_windows": missed,
        "rpm_error_vs_command": stats(rpm_errors),
        "normal_segment_rpm_error_vs_command": stats(normal_rpm_errors),
    }


def analyze_video(
    video_path: Path,
    config: dict[str, Any] | None = None,
    *,
    reference: dict[str, Any] | None = None,
    synthetic_truth: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = merge_config(DEFAULT_CONFIG, config or {})
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError(f"无法打开视频：{video_path}")
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    if not math.isfinite(fps) or fps <= 0.05:
        fps = 15.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    cx, cy = [float(v) for v in cfg["center"]]
    raw: list[dict[str, Any]] = []
    try:
        frame_index = 0
        previous_marker: tuple[float, float] | None = None
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            t = frame_index / fps
            detection = _detect_marker(frame, cfg, previous_marker)
            entry: dict[str, Any] = {
                "frame": frame_index,
                "t": round(t, 4),
                "detected": bool(detection["ok"]),
                "reason": detection.get("reason"),
                "marker": detection.get("marker"),
                "quality": detection.get("quality", 0.0),
                "blur_var": detection.get("blur_var"),
                "angle_deg": None,
                "unwrap_deg": None,
                "segment": None,
                "rpm": None,
                "rpm_reason": None,
                "direction": None,
            }
            if detection["ok"] and detection.get("marker"):
                mx, my = [float(v) for v in detection["marker"]]
                previous_marker = (mx, my)
                angle = math.degrees(math.atan2(-(my - cy), mx - cx)) % 360.0
                entry["angle_deg"] = round(angle, 3)
            raw.append(entry)
            frame_index += 1
    finally:
        cap.release()
    if not raw:
        raise ValueError("视频中没有可读取的帧")
    # Angle unwrapping with segment reset after long observation gaps.
    last_time: float | None = None
    last_unwrapped: float | None = None
    last_rate: float = 0.0
    segment = 0
    for entry in raw:
        if not entry["detected"] or entry["angle_deg"] is None:
            continue
        angle = float(entry["angle_deg"])
        t = float(entry["t"])
        if (
            last_unwrapped is None
            or last_time is None
            or (t - last_time) > float(cfg["unwrap_reset_gap_s"])
        ):
            segment += 1
            unwrapped = angle
        else:
            predicted = last_unwrapped + last_rate * (t - last_time)
            k = round((predicted - angle) / 360.0)
            unwrapped = angle + 360.0 * k
        rate = (
            (unwrapped - last_unwrapped) / (t - last_time)
            if last_time is not None and t > last_time
            else last_rate
        )
        entry["unwrap_deg"] = round(unwrapped, 3)
        entry["segment"] = segment
        last_unwrapped = unwrapped
        last_time = t
        last_rate = rate
    # Sliding-window RPM estimation.
    all_times = np.asarray([float(entry["t"]) for entry in raw], dtype=float)
    window_sec = float(cfg["window_sec"])
    min_samples = int(cfg["min_window_samples"])
    min_span = float(cfg["min_window_span_s"])
    min_ratio = float(cfg["min_valid_ratio"])
    max_rms = float(cfg["max_fit_rms_deg"])
    for index, entry in enumerate(raw):
        t = float(entry["t"])
        left_time = t - window_sec
        frame_left = int(np.searchsorted(all_times, left_time - 1e-9, side="left"))
        frames_in_window = index - frame_left + 1
        candidates = []
        for j in range(index, frame_left - 1, -1):
            other = raw[j]
            if not other["detected"] or other["unwrap_deg"] is None:
                continue
            if other["segment"] != entry["segment"]:
                # Only use the current unwrap segment; older segments belong to
                # before an observation gap.
                continue
            candidates.append(other)
        valid_count = len(candidates)
        entry["valid_ratio"] = round(valid_count / max(frames_in_window, 1), 3)
        entry["window_samples"] = valid_count
        if not entry["detected"] or entry["unwrap_deg"] is None:
            entry["rpm_reason"] = entry.get("reason") or "未检测到标记"
            continue
        if valid_count < min_samples:
            entry["rpm_reason"] = f"有效观测不足（{valid_count} < {min_samples}）"
            continue
        span = t - min(float(c["t"]) for c in candidates)
        if span < min_span:
            entry["rpm_reason"] = f"观测时间跨度不足（{span:.2f}s < {min_span:.2f}s）"
            continue
        if entry["valid_ratio"] < min_ratio:
            entry["rpm_reason"] = (
                f"有效观测占比不足（{entry['valid_ratio']:.2f} < {min_ratio:.2f}）"
            )
            continue
        times = np.asarray([float(c["t"]) for c in candidates], dtype=float)
        unwrapped = np.asarray(
            [float(c["unwrap_deg"]) for c in candidates], dtype=float
        )
        t0 = float(times[0])
        slope, intercept = np.polyfit(times - t0, unwrapped, 1)
        residuals = unwrapped - (slope * (times - t0) + intercept)
        rms = float(np.sqrt(np.mean(residuals * residuals)))
        entry["fit_rms_deg"] = round(rms, 3)
        if rms > max_rms:
            entry["rpm_reason"] = f"角度拟合残差过大（{rms:.2f}° > {max_rms:.2f}°）"
            continue
        rpm = float(slope / 6.0)
        entry["rpm"] = round(rpm, 3)
        # Timestamp the velocity estimate at the window midpoint to remove the
        # inherent half-window lag when aligning against an external reference.
        entry["rpm_time_s"] = round(0.5 * (float(times[0]) + float(times[-1])), 4)
        if abs(rpm) <= float(cfg["stop_rpm_eps"]):
            entry["direction"] = "静止"
        else:
            entry["direction"] = "ccw" if rpm > 0 else "cw"
    # Condition classification / confirmation state machine.
    events: list[dict[str, Any]] = []
    active_event: dict[str, Any] | None = None
    candidate: dict[str, Any] | None = None
    previous_condition: str | None = None
    for entry in raw:
        if entry["rpm"] is None:
            candidate = None
            entry["condition"] = None
            entry["pending_condition"] = None
            entry["status"] = "无法测量"
            continue
        abs_rpm = abs(float(entry["rpm"]))
        condition = _classify_instant(abs_rpm, cfg, previous_condition)
        previous_condition = condition
        entry["condition"] = condition
        if condition == "正常":
            candidate = None
            if active_event is not None:
                active_event["end_time_s"] = float(entry["t"])
                active_event["recovery_time_s"] = float(entry["t"])
                active_event["recovered"] = True
                _finalize_event(active_event, raw, cfg)
                events.append(active_event)
                active_event = None
            entry["status"] = "正常"
            entry["pending_condition"] = None
            continue
        if candidate is None or candidate["type"] != condition:
            candidate = {"type": condition, "onset_time_s": float(entry["t"])}
        required = (
            float(cfg["stop_duration_s"])
            if condition == "停止"
            else float(cfg["deviation_duration_s"])
        )
        sustained = (float(entry["t"]) - candidate["onset_time_s"]) >= required - 1e-6
        if sustained:
            if active_event is not None and active_event["type"] != condition:
                close_time = candidate["onset_time_s"]
                active_event["end_time_s"] = close_time
                active_event["recovery_time_s"] = close_time
                active_event["recovered"] = True
                _finalize_event(active_event, raw, cfg)
                events.append(active_event)
                active_event = None
            if active_event is None:
                active_event = {
                    "event_index": len(events),
                    "type": condition,
                    "onset_time_s": candidate["onset_time_s"],
                    "alert_time_s": float(entry["t"]),
                    "end_time_s": None,
                    "recovery_time_s": None,
                    "recovered": False,
                }
            entry["status"] = condition
            entry["pending_condition"] = None
        else:
            entry["status"] = "确认中"
            entry["pending_condition"] = condition
    if active_event is not None:
        _finalize_event(active_event, raw, cfg)
        events.append(active_event)
        active_event = None
    # Default fields for front-end convenience.
    last_time = float(raw[-1]["t"])
    duration_s = round(last_time + 1.0 / fps, 3)
    valid_frames = sum(1 for entry in raw if entry["detected"])
    measured_frames = sum(1 for entry in raw if entry["rpm"] is not None)
    unavailable_frames = sum(1 for entry in raw if entry["status"] == "无法测量")
    streak = 0
    max_streak = 0
    for entry in raw:
        if entry["status"] == "无法测量":
            streak += 1
            max_streak = max(max_streak, streak)
        else:
            streak = 0
    rpm_values = [float(entry["rpm"]) for entry in raw if entry["rpm"] is not None]
    status_counts: dict[str, int] = {}
    for entry in raw:
        status_counts[entry["status"]] = status_counts.get(entry["status"], 0) + 1
    summary = {
        "duration_s": duration_s,
        "fps": round(fps, 4),
        "frame_count": len(raw),
        "detected_frames": valid_frames,
        "detected_ratio": round(valid_frames / len(raw), 4),
        "measured_frames": measured_frames,
        "measured_ratio": round(measured_frames / len(raw), 4),
        "unavailable_frames": unavailable_frames,
        "unavailable_time_s": round(unavailable_frames / fps, 3),
        "longest_unavailable_s": round(max_streak / fps, 3),
        "status_counts": status_counts,
        "event_count": len(events),
        "events": [
            {
                "event_index": event.get("event_index"),
                "type": event["type"],
                "onset_time_s": event.get("onset_time_s"),
                "alert_time_s": event.get("alert_time_s"),
                "end_time_s": event.get("end_time_s"),
                "recovery_time_s": event.get("recovery_time_s"),
                "recovered": event.get("recovered"),
                "measured_rpm_median": event.get("measured_rpm_median"),
                "target_rpm": event.get("target_rpm"),
            }
            for event in events
        ],
        "rpm_min": round(float(min(rpm_values)), 3) if rpm_values else None,
        "rpm_max": round(float(max(rpm_values)), 3) if rpm_values else None,
        "rpm_median_abs": (
            round(float(np.median(np.abs(rpm_values))), 3) if rpm_values else None
        ),
    }
    reference_result = align_reference(raw, reference) if reference else None
    accuracy = {
        "independent_reference_supplied": bool(reference_result),
        "reference_rpm_error": (
            reference_result.get("metrics") if reference_result else None
        ),
        "note": (
            "已提供外部参考转速并完成时间对齐，误差字段为视频转速相对参考的误差（rpm）。"
            if reference_result
            else "未提供独立编码器/转速计参考，绝对精度（视频转速误差）字段留空，待实测。"
        ),
    }
    if reference_result is not None:
        reference_result["accuracy"] = accuracy
    for entry in raw:
        entry.pop("blur_var", None)
    return {
        "video": {
            "fps": round(fps, 4),
            "width": width,
            "height": height,
            "frame_count": len(raw),
            "duration_s": duration_s,
        },
        "config": cfg,
        "timeline": raw,
        "events": events,
        "reference": reference_result,
        "accuracy": accuracy,
        "synthetic_self_check": _synthetic_self_check(
            raw, events, synthetic_truth, cfg
        ),
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# Evidence frames


def _annotate_frame(
    frame: np.ndarray,
    sample: dict[str, Any] | None,
    config: dict[str, Any],
    title: str,
) -> np.ndarray:
    image = frame.copy()
    x, y, w, h = [int(v) for v in config["roi"]]
    cx, cy = [int(round(float(v))) for v in config["center"]]
    cv2.rectangle(image, (x, y), (x + w, y + h), (90, 220, 180), 1, cv2.LINE_AA)
    cv2.drawMarker(image, (cx, cy), (90, 220, 180), cv2.MARKER_CROSS, 14, 1)
    if sample and sample.get("marker"):
        mx, my = [int(round(float(v))) for v in sample["marker"]]
        cv2.circle(image, (mx, my), 15, (0, 230, 255), 2, cv2.LINE_AA)
        cv2.line(image, (cx, cy), (mx, my), (0, 230, 255), 1, cv2.LINE_AA)
    lines = [
        title,
        f"t={float(sample['t']):.2f}s" if sample else "",
        (
            f"rpm={float(sample['rpm']):.1f} / target {float(config['target_rpm']):.1f}"
            if sample and sample.get("rpm") is not None
            else "rpm=无法测量"
        ),
        f"status={sample.get('status') if sample else '—'}",
    ]
    y_text = 25
    for line in lines:
        if not line:
            continue
        cv2.putText(
            image,
            line,
            (10, y_text),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.58,
            (235, 245, 248),
            2,
            cv2.LINE_AA,
        )
        y_text += 24
    return image


def render_event_evidence(
    video_path: Path,
    timeline: list[dict[str, Any]],
    config: dict[str, Any],
    event: dict[str, Any],
    evidence_dir: Path,
    prefix: str,
    *,
    source_label: str | None = None,
) -> dict[str, Any]:
    """Save annotated frames around an anomaly and a stitched overview image."""
    evidence_dir.mkdir(parents=True, exist_ok=True)
    fps = 15.0
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError(f"无法打开视频：{video_path}")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or fps) or fps
        frames: list[np.ndarray] = []
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            frames.append(frame)
    finally:
        cap.release()
    if not frames:
        return {"frames": [], "composite": None}
    duration = len(frames) / fps
    onset = float(event.get("onset_time_s", 0.0))
    alert = float(event.get("alert_time_s", onset))
    end = event.get("end_time_s")
    before_t = max(0.0, onset - float(config.get("evidence_before_s", 0.6)))
    after_t = (
        min(
            max(duration - 1.0 / fps, 0.0),
            float(end) + float(config.get("evidence_after_s", 0.6)),
        )
        if end is not None
        else min(
            max(duration - 1.0 / fps, 0.0),
            alert + float(config.get("evidence_after_s", 0.6)),
        )
    )
    targets = [
        ("异常前", before_t),
        ("异常起始", onset),
        ("告警确认", alert),
        ("恢复后" if end is not None else "结束前", after_t),
    ]
    timeline_by_frame = {int(item["frame"]): item for item in timeline}
    saved: list[dict[str, Any]] = []
    panels: list[np.ndarray] = []
    for index, (label, t) in enumerate(targets):
        frame_index = int(round(max(0.0, min(t, duration - 1.0 / fps)) * fps))
        frame_index = max(0, min(frame_index, len(frames) - 1))
        sample = timeline_by_frame.get(frame_index)
        annotated = _annotate_frame(
            frames[frame_index],
            sample,
            config,
            f"{label} · {'SYNTHETIC' if source_label and '合成' in source_label else 'VIDEO'}",
        )
        file_name = f"{prefix}_{index}_{_slug(label)}.jpg"
        path = evidence_dir / file_name
        cv2.imwrite(str(path), annotated, [cv2.IMWRITE_JPEG_QUALITY, 90])
        saved.append(
            {
                "label": label,
                "t": round(float(t), 3),
                "frame": frame_index,
                "path": str(path),
            }
        )
        panels.append(annotated)
    height = max(panel.shape[0] for panel in panels)
    normalized = []
    for panel in panels:
        if panel.shape[0] != height:
            pad = np.zeros((height, panel.shape[1], 3), dtype=np.uint8)
            pad[: panel.shape[0]] = panel
            normalized.append(pad)
        else:
            normalized.append(panel)
    composite = np.hstack(normalized)
    composite_path = evidence_dir / f"{prefix}_composite.jpg"
    cv2.imwrite(str(composite_path), composite, [cv2.IMWRITE_JPEG_QUALITY, 88])
    return {
        "frames": saved,
        "composite": str(composite_path),
        "time_range_s": [
            round(onset, 3),
            round(float(end), 3) if end is not None else None,
        ],
        "alert_time_s": round(alert, 3),
        "recovery_time_s": round(float(end), 3) if end is not None else None,
        "before_time_s": round(before_t, 3),
        "after_time_s": round(after_t, 3),
    }


def parse_reference_csv(text: str, label: str = "参考转速 CSV") -> dict[str, Any]:
    lines = [
        line.strip() for line in text.replace(";", ",").splitlines() if line.strip()
    ]
    timestamps: list[float] = []
    rpms: list[float] = []
    for line in lines:
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 2:
            continue
        try:
            t = float(parts[0])
            rpm = float(parts[1])
        except ValueError:
            continue  # header or comment line
        if math.isfinite(t) and math.isfinite(rpm):
            timestamps.append(t)
            rpms.append(rpm)
    if len(timestamps) < 3:
        raise ValueError("参考转速 CSV 至少需要 3 行 time_s,rpm 数据")
    return {"timestamps_s": timestamps, "rpm": rpms, "label": label}


def new_id(prefix: str) -> str:
    return f"{prefix}-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6]}"
