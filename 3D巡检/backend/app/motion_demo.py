"""Real-data 3D motion annotation demo (齿轮转动 / 物体移动).

The demo assets are produced offline by ``scripts/prepare_motion_demo_data.py``
(VGGT-1B reconstruction of real video keyframes + optical-flow motion analysis)
and stored under ``data/motion/``.  This module serves the case registry and
re-evaluates the detection rules from stored per-sample measurements so that
thresholds can be adjusted live in the UI.

Honesty notes:
- Videos are REAL public footage (see ``source`` on each case); no synthetic
  video is generated here.
- Angular velocity / area / pixel motion are real measurements on the video
  time axis; 3D coordinates come from VGGT and are in relative (uncalibrated)
  units.
- Rules are a demonstration of inspection logic, not a field-validated fault
  detector.
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
MOTION_DIR = ROOT / "data" / "motion"
CASES_DIR = MOTION_DIR / "cases"
REGISTRY_PATH = MOTION_DIR / "registry.json"

VALID_KINDS = {"gear_rotation", "object_movement"}

DEFAULT_GEAR_PARAMS: dict[str, Any] = {
    "target_rpm": None,
    "target_source": "auto_baseline",
    "deviation_ratio": 0.25,
    "stop_rpm_eps": 0.05,
    "deviation_duration_s": 1.0,
    "stop_duration_s": 1.5,
}

DEFAULT_OBJECT_PARAMS: dict[str, Any] = {
    "zone_enabled": True,
    "min_area_px": 0,
    "min_duration_s": 0.3,
    "gap_tolerance_s": 0.6,
    "event_label": None,
}


class MotionDemoError(Exception):
    def __init__(
        self, message: str, code: str = "motion_demo_error", status: int = 400
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


# ---------------------------------------------------------------------------
# Registry / case loading


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def registry_available() -> bool:
    return REGISTRY_PATH.is_file()


def load_registry() -> dict[str, Any]:
    if not REGISTRY_PATH.is_file():
        return {
            "cases": [],
            "note": "尚未生成真实运动演示资产（运行 scripts/prepare_motion_demo_data.py）",
        }
    try:
        registry = _read_json(REGISTRY_PATH)
    except (OSError, ValueError) as exc:
        raise MotionDemoError(
            f"运动演示注册表读取失败：{exc}", code="registry_unreadable", status=500
        ) from exc
    if not isinstance(registry.get("cases"), list):
        registry["cases"] = []
    return registry


def _safe_case_id(case_id: str) -> str:
    clean = str(case_id or "").strip()
    if not clean or any(
        ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
        for ch in clean
    ):
        raise MotionDemoError("无效的用例 ID", code="invalid_case_id", status=400)
    return clean


def list_cases() -> list[dict[str, Any]]:
    registry = load_registry()
    out = []
    for entry in registry.get("cases", []):
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        out.append(entry)
    return out


def get_registry_entry(case_id: str) -> dict[str, Any]:
    case_id = _safe_case_id(case_id)
    for entry in list_cases():
        if entry.get("id") == case_id:
            return entry
    raise MotionDemoError(
        f"未找到运动演示用例：{case_id}", code="case_not_found", status=404
    )


def load_case(case_id: str) -> dict[str, Any]:
    case_id = _safe_case_id(case_id)
    case_dir = (CASES_DIR / case_id).resolve()
    if not case_dir.is_relative_to(CASES_DIR.resolve()):
        raise MotionDemoError("无效的用例路径", code="invalid_case_id", status=400)
    path = case_dir / "case.json"
    if not path.is_file():
        raise MotionDemoError(
            f"用例数据不存在：{case_id}", code="case_not_found", status=404
        )
    payload = _read_json(path)
    if payload.get("kind") not in VALID_KINDS:
        raise MotionDemoError("用例类型无效", code="invalid_case_kind", status=500)
    return payload


def case_video_path(case: dict[str, Any]) -> Path:
    rel = str((case.get("video") or {}).get("path") or "")
    path = (ROOT / rel).resolve()
    if not rel or not path.is_relative_to(MOTION_DIR.resolve()) or not path.is_file():
        raise MotionDemoError("视频文件不存在", code="video_missing", status=404)
    return path


# ---------------------------------------------------------------------------
# Evaluation of gear rotation rules


def _as_float(value: Any, default: float) -> float:
    try:
        v = float(value)
        if math.isfinite(v):
            return v
    except (TypeError, ValueError):
        pass
    return default


def _merge_gear_params(
    case: dict[str, Any], params: dict[str, Any] | None
) -> dict[str, Any]:
    defaults = dict(DEFAULT_GEAR_PARAMS)
    defaults.update(case.get("defaults") or {})
    merged = dict(defaults)
    if isinstance(params, dict):
        for key in (
            "target_rpm",
            "deviation_ratio",
            "stop_rpm_eps",
            "deviation_duration_s",
            "stop_duration_s",
        ):
            if key in params and params[key] is not None:
                merged[key] = params[key]
        if "target_source" in params and params["target_source"]:
            merged["target_source"] = str(params["target_source"])
    samples = (case.get("analysis") or {}).get("samples") or []
    baseline_rpm = _baseline_rpm(samples)
    target = merged.get("target_rpm")
    if target is None:
        target = baseline_rpm
        merged["target_source"] = merged.get("target_source") or "auto_baseline"
    target_f = _as_float(target, 0.0)
    if abs(target_f) < 1e-6:
        target_f = 0.45 if target_f >= 0 else -0.45
    merged["target_rpm"] = round(target_f, 4)
    merged["deviation_ratio"] = max(
        0.01, min(5.0, _as_float(merged.get("deviation_ratio"), 0.25))
    )
    merged["stop_rpm_eps"] = max(0.0, _as_float(merged.get("stop_rpm_eps"), 0.05))
    merged["deviation_duration_s"] = max(
        0.1, _as_float(merged.get("deviation_duration_s"), 1.0)
    )
    merged["stop_duration_s"] = max(0.1, _as_float(merged.get("stop_duration_s"), 1.5))
    merged["baseline_rpm"] = round(baseline_rpm, 4)
    return merged


def _baseline_rpm(samples: list[dict[str, Any]]) -> float:
    vals = [
        float(s.get("rpm_smooth", s.get("rpm", 0.0)) or 0.0)
        for s in samples[: min(len(samples), 8)]
    ]
    vals = [v for v in vals if math.isfinite(v)]
    if not vals:
        return 0.0
    vals.sort()
    n = len(vals)
    return vals[n // 2] if n % 2 else 0.5 * (vals[n // 2 - 1] + vals[n // 2])


def evaluate_gear(
    case: dict[str, Any], params: dict[str, Any] | None = None
) -> dict[str, Any]:
    merged = _merge_gear_params(case, params)
    samples = (case.get("analysis") or {}).get("samples") or []
    target = float(merged["target_rpm"])
    target_dir = 1 if target > 0 else -1
    dev_ratio = float(merged["deviation_ratio"])
    stop_eps = float(merged["stop_rpm_eps"])
    dev_dur = float(merged["deviation_duration_s"])
    stop_dur = float(merged["stop_duration_s"])

    states: list[dict[str, Any]] = []
    for s in samples:
        rpm = float(s.get("rpm_smooth", s.get("rpm", 0.0)) or 0.0)
        quality = float(s.get("quality", 1.0) or 0.0)
        if quality < 0.35:
            state = "无法测量"
            reason = "光流质量不足"
        elif abs(rpm) <= stop_eps:
            state = "停止（可见静止）"
            reason = f"|rpm| ≤ {stop_eps:.3f}"
        elif (rpm > 0 and target_dir < 0) or (rpm < 0 and target_dir > 0):
            state = "反转"
            reason = "转动方向与目标方向相反"
        else:
            rel = abs(rpm - target) / abs(target)
            if rel > dev_ratio:
                state = "转速偏低" if abs(rpm) < abs(target) else "转速偏高"
                reason = f"|rpm-target|/|target| = {rel:.2f} > {dev_ratio:.2f}"
            else:
                state = "正常"
                reason = ""
        states.append(
            {
                "t": s.get("t"),
                "rpm": round(rpm, 4),
                "angle_deg": s.get("angle_deg"),
                "quality": quality,
                "state": state,
                "reason": reason,
            }
        )

    events = _gear_events(states, dev_dur, stop_dur)
    abnormal = [
        e
        for e in events
        if e["type"] in ("转速偏低", "转速偏高", "停止（可见静止）", "反转")
    ]
    unmeasurable = [e for e in events if e["type"] == "无法测量"]
    if abnormal:
        primary = max(
            abnormal, key=lambda e: (e["duration_s"], e["end_s"] - e["start_s"])
        )
        overall = "检出运动异常"
        overall_detail = f"检出 {len(abnormal)} 段异常（主要：{primary['type']}）"
    elif unmeasurable:
        overall = "部分时段无法测量"
        overall_detail = f"{len(unmeasurable)} 段无法测量（观测质量不足，未判停转）"
    else:
        overall = "正常"
        overall_detail = "全程在阈值范围内稳定转动"

    summary = (case.get("analysis") or {}).get("summary") or {}
    return {
        "kind": "gear_rotation",
        "params": merged,
        "states": states,
        "events": events,
        "summary": {
            "overall_status": overall,
            "overall_detail": overall_detail,
            "event_count": len(events),
            "abnormal_event_count": len(abnormal),
            "measured_rpm_median": summary.get("rpm_median"),
            "measured_rpm_p10": summary.get("rpm_p10"),
            "measured_rpm_p90": summary.get("rpm_p90"),
            "direction": summary.get("direction"),
            "total_rotation_deg": summary.get("total_rotation_deg"),
            "target_rpm": merged["target_rpm"],
            "deviation_ratio": merged["deviation_ratio"],
            "stop_rpm_eps": merged["stop_rpm_eps"],
            "sample_count": len(states),
        },
    }


def _gear_events(
    states: list[dict[str, Any]], dev_dur: float, stop_dur: float
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    if not states:
        return events
    current: dict[str, Any] | None = None

    def close() -> None:
        nonlocal current
        if current is None:
            return
        needed = (
            stop_dur
            if current["type"] == "停止（可见静止）"
            else (
                dev_dur if current["type"] in ("转速偏低", "转速偏高", "反转") else 0.5
            )
        )
        if current["duration_s"] >= needed - 1e-9:
            events.append(
                {
                    "type": current["type"],
                    "start_s": round(current["start_s"], 3),
                    "end_s": round(current["end_s"], 3),
                    "duration_s": round(current["duration_s"], 3),
                    "peak_t": round(current["peak_t"], 3),
                    "sample_count": current["sample_count"],
                    "rpm_min": round(current["rpm_min"], 4),
                    "rpm_max": round(current["rpm_max"], 4),
                    "rpm_median": round(current["rpm_median"], 4),
                    "reason": current["reason"],
                }
            )
        current = None

    for st in states:
        state = st["state"]
        t = float(st["t"] or 0.0)
        rpm = float(st["rpm"] or 0.0)
        if state == "正常":
            close()
            continue
        if current is None or current["type"] != state:
            close()
            current = {
                "type": state,
                "start_s": t,
                "end_s": t,
                "duration_s": 0.0,
                "peak_t": t,
                "sample_count": 0,
                "rpm_min": rpm,
                "rpm_max": rpm,
                "rpm_values": [],
                "reason": st.get("reason") or "",
            }
        current["end_s"] = t
        current["duration_s"] = current["end_s"] - current["start_s"]
        current["sample_count"] += 1
        current["rpm_values"].append(rpm)
        current["rpm_min"] = min(current["rpm_min"], rpm)
        current["rpm_max"] = max(current["rpm_max"], rpm)
        current["rpm_median"] = float(
            sorted(current["rpm_values"])[len(current["rpm_values"]) // 2]
        )
    close()
    return events


# ---------------------------------------------------------------------------
# Evaluation of object-movement rules


def _case_zone(case: dict[str, Any]) -> dict[str, Any]:
    zone = case.get("zone")
    if isinstance(zone, dict) and zone:
        return zone
    nested = (case.get("analysis") or {}).get("zone")
    return nested if isinstance(nested, dict) else {}


def _merge_object_params(
    case: dict[str, Any], params: dict[str, Any] | None
) -> dict[str, Any]:
    defaults = dict(DEFAULT_OBJECT_PARAMS)
    defaults.update(case.get("defaults") or {})
    merged = dict(defaults)
    if isinstance(params, dict):
        if "zone_enabled" in params and params["zone_enabled"] is not None:
            merged["zone_enabled"] = bool(params["zone_enabled"])
        if "min_area_px" in params and params["min_area_px"] is not None:
            merged["min_area_px"] = max(0, int(_as_float(params["min_area_px"], 0.0)))
        if "min_duration_s" in params and params["min_duration_s"] is not None:
            merged["min_duration_s"] = max(
                0.0, _as_float(params["min_duration_s"], 0.3)
            )
        if "gap_tolerance_s" in params and params["gap_tolerance_s"] is not None:
            merged["gap_tolerance_s"] = max(
                0.0, _as_float(params["gap_tolerance_s"], 0.6)
            )
        if "event_label" in params and params["event_label"]:
            merged["event_label"] = str(params["event_label"])
    zone = _case_zone(case)
    merged["zone_name"] = zone.get("name") or "监测区"
    merged["zone_rect_px"] = zone.get("rect_px")
    if not merged.get("event_label"):
        merged["event_label"] = (
            case["defaults"].get("event_label")
            if isinstance(case.get("defaults"), dict)
            else None
        )
    return merged


def _metric_meters_per_unit(case: dict[str, Any]) -> float | None:
    cal = (case.get("reconstruction") or {}).get("metric_calibration") or {}
    if not cal.get("available"):
        return None
    try:
        value = float(cal.get("meters_per_unit"))
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and value > 0 else None


def evaluate_object(
    case: dict[str, Any], params: dict[str, Any] | None = None
) -> dict[str, Any]:
    merged = _merge_object_params(case, params)
    mpu = _metric_meters_per_unit(case)
    analysis = case.get("analysis") or {}
    samples = analysis.get("samples") or []
    zone = _case_zone(case)
    rect = zone.get("rect_px") or [0, 0, 0, 0]
    zx0, zy0, zx1, zy1 = [float(x) for x in rect]
    zone_enabled = bool(merged["zone_enabled"])
    min_area = float(merged["min_area_px"])
    label = str(merged.get("event_label") or f"移动目标进入{merged['zone_name']}")
    if not zone_enabled:
        label = "画面中出现移动目标"

    def obj_in_scope(obj: dict[str, Any]) -> bool:
        if float(obj.get("area_px") or 0.0) < min_area:
            return False
        if not zone_enabled:
            return True
        cx, cy = obj.get("centroid_px") or [0, 0]
        return zx0 <= float(cx) <= zx1 and zy0 <= float(cy) <= zy1

    active: dict[int, dict[str, Any]] = {}
    events: list[dict[str, Any]] = []
    gap_tol = max(0.0, _as_float(merged.get("gap_tolerance_s"), 0.6))

    def close(tid: int) -> None:
        ev = active.pop(tid)
        dur = ev["end_s"] - ev["start_s"]
        if dur < float(merged["min_duration_s"]) - 1e-9:
            return
        segs = ev["segments"]
        disp = None
        supported = [s for s in segs if s.get("centroid_3d")]
        usable = [s for s in supported if s.get("usable_for_displacement", True)]
        first_c = usable[0]["centroid_3d"] if usable else None
        last_c = usable[-1]["centroid_3d"] if usable else None
        if len(usable) >= 2 and first_c and last_c:
            disp = round(
                math.sqrt(
                    sum((float(a) - float(b)) ** 2 for a, b in zip(first_c, last_c))
                ),
                4,
            )
        events.append(
            {
                "type": label,
                "track_id": tid,
                "start_s": round(ev["start_s"], 3),
                "end_s": round(ev["end_s"], 3),
                "duration_s": round(dur, 3),
                "sample_count": len(segs),
                "max_area_px": ev["max_area_px"],
                "peak_t": round(ev["peak_t"], 3),
                "depth_frames": len(supported),
                "displacement_frames": len(usable),
                "displacement_interval_s": [usable[0]["t"], usable[-1]["t"]] if disp is not None else None,
                "depth_interval_s": [supported[0]["t"], supported[-1]["t"]] if supported else None,
                "displacement_vggt_units": disp,
                "displacement_m": (
                    round(float(disp) * mpu, 4)
                    if disp is not None and mpu is not None
                    else None
                ),
                "displacement_note": (
                    "已用已知长度参考标定：VGGT 相对单位 × 米/单位换算（非直接测量，需现场校验）"
                    if mpu is not None
                    else "VGGT 相对尺度（未做外部标定），非米制测量"
                ),
                "zone_name": merged["zone_name"],
                "in_zone": zone_enabled,
                "path_3d": [s.get("centroid_3d") for s in segs if s.get("centroid_3d")],
                "path_px": [s.get("centroid_px") for s in segs],
                "frames": [
                    {
                        "t": s.get("t"),
                        "bbox_px": s.get("bbox_px"),
                        "centroid_px": s.get("centroid_px"),
                        "centroid_3d": s.get("centroid_3d"),
                        "area_px": s.get("area_px"),
                        "cloud_offset": s.get("cloud_offset"),
                        "cloud_count": s.get("cloud_count", 0),
                        "support_ratio": s.get("support_ratio"),
                        "depth_method": s.get("depth_method"),
                        **{k: s.get(k) for k in ("mask_source", "pose_t_s", "coverage",
                           "mask_transfer_fraction", "interpolated_fraction", "usable_for_displacement")},
                        "keyframe_t_s": s.get("keyframe_t_s"),
                    }
                    for s in segs
                ],
            }
        )

    states: list[dict[str, Any]] = []
    max_objects = 0
    frames_with_scope = 0
    for s in samples:
        objs = s.get("objects") or []
        scoped = [o for o in objs if obj_in_scope(o)]
        if scoped:
            frames_with_scope += 1
        max_objects = max(max_objects, len(scoped))
        states.append(
            {
                "t": s.get("t"),
                "motion_px": s.get("motion_px"),
                "object_count": len(scoped),
                "total_objects": len(objs),
                "in_scope": bool(scoped),
            }
        )
        seen: set[int] = set()
        for obj in scoped:
            tid = int(obj.get("track_id") or 0)
            seen.add(tid)
            if tid not in active:
                active[tid] = {
                    "start_s": float(s["t"]),
                    "end_s": float(s["t"]),
                    "max_area_px": int(obj.get("area_px") or 0),
                    "peak_t": float(s["t"]),
                    "sample_count": 0,
                    "segments": [],
                }
            ev = active[tid]
            ev["end_s"] = float(s["t"])
            ev["sample_count"] += 1
            if int(obj.get("area_px") or 0) > ev["max_area_px"]:
                ev["max_area_px"] = int(obj.get("area_px") or 0)
                ev["peak_t"] = float(s["t"])
            ev["segments"].append({**obj, "t": s["t"]})
        t_now = float(s.get("t") or 0.0)
        for tid in list(active.keys()):
            if tid not in seen and (t_now - active[tid]["end_s"]) > gap_tol:
                close(tid)
    for tid in list(active.keys()):
        close(tid)
    events.sort(key=lambda e: (e["start_s"], e["type"]))
    abnormal = events
    if abnormal:
        primary = max(events, key=lambda e: (e["duration_s"], e["max_area_px"]))
        overall = "检出移动目标"
        overall_detail = (
            f"检出 {len(events)} 段移动目标事件（最长 {primary['duration_s']:.1f} s）"
        )
    else:
        primary = None
        overall = "未发现移动目标"
        overall_detail = "当前阈值与监测区内未检出移动目标"
    summary = analysis.get("summary") or {}
    return {
        "kind": "object_movement",
        "params": merged,
        "states": states,
        "events": events,
        "summary": {
            "overall_status": overall,
            "overall_detail": overall_detail,
            "event_count": len(events),
            "frames_with_scope_object": frames_with_scope,
            "max_objects_in_scope": max_objects,
            "sample_count": len(states),
            "zone_name": merged["zone_name"],
            "zone_enabled": zone_enabled,
            "peak_motion_px": summary.get("peak_motion_px"),
            "track_count": summary.get("track_count"),
            "primary_event": (
                {
                    "type": primary["type"],
                    "start_s": primary["start_s"],
                    "end_s": primary["end_s"],
                    "duration_s": primary["duration_s"],
                    "displacement_vggt_units": primary.get("displacement_vggt_units"),
                }
                if primary
                else None
            ),
        },
    }


# ---------------------------------------------------------------------------
# Public API helpers


def evaluate(
    case: dict[str, Any], params: dict[str, Any] | None = None
) -> dict[str, Any]:
    if case.get("kind") == "gear_rotation":
        return evaluate_gear(case, params)
    return evaluate_object(case, params)


def public_case_detail(
    case_id: str, params: dict[str, Any] | None = None
) -> dict[str, Any]:
    entry = get_registry_entry(case_id)
    case = load_case(case_id)
    evaluation = evaluate(case, params)
    analysis = case.get("analysis") or {}
    reconstruction = case.get("reconstruction") or {}
    return {
        "id": case["id"],
        "kind": case["kind"],
        "title": case["title"],
        "subtitle": case["subtitle"],
        "source": case.get("source"),
        "video": case.get("video"),
        "evidence": case.get("evidence", []),
        "defaults": case.get("defaults"),
        "declarations": case.get("declarations", []),
        "declarations_note": "真实公开视频素材；3D 为 VGGT 相对尺度；规则为演示性巡检逻辑，非现场精度验收",
        "roi": analysis.get("roi"),
        "zone": analysis.get("zone"),
        "analysis_summary": analysis.get("summary"),
        "reconstruction": {
            "engine": reconstruction.get("engine"),
            "model": reconstruction.get("model"),
            "weights_sha256": reconstruction.get("weights_sha256"),
            "device": reconstruction.get("device"),
            "inference_seconds": reconstruction.get("inference_seconds"),
            "keyframes": reconstruction.get("keyframes"),
            "cloud_points": reconstruction.get("cloud_points"),
            "cloud_url": reconstruction.get("cloud_url"),
            "cloud_keyframes": reconstruction.get("cloud_keyframes") or [],
            "default_cloud_keyframe": reconstruction.get("default_cloud_keyframe", 0),
            "input_signature": reconstruction.get("input_signature"),
            "pipeline_version": reconstruction.get("pipeline_version"),
            "scale_status": reconstruction.get("scale_status"),
            "coordinate_system": reconstruction.get("coordinate_system"),
            "cloud_frames": reconstruction.get("cloud_frames"),
            "scene_bounds": reconstruction.get("scene_bounds"),
            "gear": reconstruction.get("gear"),
            "gear_cloud": reconstruction.get("gear_cloud"),
            "scene_cloud": reconstruction.get("scene_cloud"),
            "dynamic": reconstruction.get("dynamic"),
            "zone_3d": reconstruction.get("zone_3d"),
            "metric_calibration": reconstruction.get("metric_calibration"),
            "note": reconstruction.get("note"),
        },
        "registry": entry,
        "evaluation": evaluation,
        "case_json_url": f"/data/motion/cases/{case['id']}/case.json",
    }


def evaluate_by_id(
    case_id: str, payload: dict[str, Any] | None = None
) -> dict[str, Any]:
    case = load_case(case_id)
    params = None
    if isinstance(payload, dict):
        params = (
            payload.get("params")
            if isinstance(payload.get("params"), dict)
            else payload
        )
    result = evaluate(case, params)
    return {
        "case_id": case["id"],
        "title": case["title"],
        "kind": case["kind"],
        **result,
        "params": result.get("params"),
    }


def case_report(case_id: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Engineering inspection report: case metadata, params, evaluation and events."""
    case = load_case(case_id)
    evaluation = evaluate(case, params)
    analysis = case.get("analysis") or {}
    reconstruction = case.get("reconstruction") or {}
    return {
        "report_type": "motion_inspection",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "case_id": case["id"],
        "kind": case["kind"],
        "title": case["title"],
        "source": case.get("source"),
        "video": case.get("video"),
        "params": evaluation.get("params"),
        "summary": evaluation.get("summary"),
        "events": evaluation.get("events"),
        "analysis_summary": analysis.get("summary"),
        "scale": {
            "scale_status": reconstruction.get("scale_status"),
            "metric_calibration": reconstruction.get("metric_calibration"),
        },
        "reconstruction": {
            "engine": reconstruction.get("engine"),
            "weights_sha256": reconstruction.get("weights_sha256"),
            "model": reconstruction.get("model"),
            "keyframes": reconstruction.get("keyframes"),
            "input_signature": reconstruction.get("input_signature"),
            "scene_cloud": reconstruction.get("scene_cloud"),
            "gear_cloud": reconstruction.get("gear_cloud"),
            "dynamic": {
                k: v
                for k, v in (reconstruction.get("dynamic") or {}).items()
                if k != "samples"
            },
        },
        "declarations": case.get("declarations"),
    }


def case_public_list() -> dict[str, Any]:
    registry = load_registry()
    cases = list_cases()
    return {
        "available": bool(cases),
        "count": len(cases),
        "scale_status": registry.get("scale_status") or "相对尺度（VGGT 未标定）",
        "note": registry.get("note"),
        "cases": cases,
    }


def evidence_bundle(case_id: str, params: dict | None = None) -> bytes:
    """Export event-specific RGB point sets with timestamps in VGGT coordinates."""
    import io
    import zipfile
    import numpy as np

    report = case_report(case_id, params)
    folder = CASES_DIR / case_id
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=2) as archive:
        scene = report["reconstruction"]["scene_cloud"] or {}
        if scene.get("available"):
            archive.write(folder / "cloud_scene.ply", "scene.ply")
        report["interpretation"] = (
            "事件由二维运动和监测区规则触发。PLY 为 VGGT 相对坐标。"
            "time_s 为视频秒数。逐点深度由关键帧跟踪估计，位移为有效帧可见区域质心之差。"
            "缺少三维支持时仅记录二维事件。不可据此确认实体身份或现场尺寸。"
        )
        xyz = rgb = np.empty((0, 3))
        if report["kind"] == "object_movement" and report["reconstruction"]["dynamic"].get("available"):
            xyz = np.fromfile(folder / "dynamic.bin", "<f4").reshape(-1, 3)
            rgb = np.fromfile(folder / "dynamic_rgb.bin", "u1").reshape(-1, 3)
            if len(xyz) != len(rgb) or not np.isfinite(xyz).all():
                raise ValueError("变化点云数据不完整")
            dtype = [("xyz", "<f4", 3), ("rgb", "u1", 3), ("time_s", "<f4")]
            for i, event in enumerate(report["events"], 1):
                chunks = []
                for frame in event["frames"]:
                    start, n = frame["cloud_offset"], frame["cloud_count"]
                    if not n:
                        continue
                    if start < 0 or n < 0 or start + n > len(xyz):
                        raise ValueError("变化点云范围错误")
                    block = np.empty(n, dtype=dtype)
                    block["xyz"], block["rgb"] = xyz[start:start+n], rgb[start:start+n]
                    block["time_s"] = frame["t"]
                    chunks.append(block)
                if chunks:
                    data = np.concatenate(chunks)
                    name = f"events/{i:03d}-track-{event['track_id']}.ply"
                    header = (f"ply\nformat binary_little_endian 1.0\ncomment relative VGGT scale\nelement vertex {len(data)}\n"
                              "property float x\nproperty float y\nproperty float z\nproperty uchar red\n"
                              "property uchar green\nproperty uchar blue\nproperty float time_s\nend_header\n")
                    archive.writestr(name, header.encode("ascii") + data.tobytes())
                    event["point_cloud"] = name
                    event["point_count"] = len(data)
        if report["kind"] == "object_movement":
            from .cloud_review import review_page
            page = review_page(report, folder / "cloud_scene.ply", xyz, rgb, folder / "video.mp4")
            archive.writestr("review.html", page)
        archive.writestr("report.json", json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return out.getvalue()
