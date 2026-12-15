"""Fixed-station maintenance-zone occupancy inspection (pilot).

This module sits on top of :mod:`app.change_inspection` and reuses the existing
two-period comparison, registration, threshold calibration, evidence rendering
and review pipeline, while adding the maintenance-zone workflow:

- Station administration config (``occupancy`` block in ``registry.json``):
  inspection zone, fixed registration reference zones, capture standpoints,
  control points, confirmed empty baseline versions and thresholds versions.
- Daily inspector flow: pick a station, import/select the rescan capture, the
  active empty baseline version and active threshold version are applied
  automatically, and the comparison result is converted into reviewable
  occupancy candidates.
- Sightline / occlusion classification using camera poses + cloud-derived
  foreground depth buffers (or declared occlusion zones).  If there is no
  camera / depth evidence the candidate is kept and marked
  ``视线未验证 / 待复核``.  Unobserved zone voxels are never counted as empty.
- Overall day status: 配准失败 / 需重扫, 观测不足, 检出占用候选,
  已观测范围内未发现占用.

No fabricated accuracy numbers: synthetic captures stay flagged as synthetic
and independent measurements are required for any real error figures.
"""

from __future__ import annotations

import json
import math
import uuid
from collections import deque
from datetime import datetime, timezone
from typing import Any

import numpy as np

from . import change_inspection as ci

OCCUPANCY_STATUS_CANDIDATE = "检出占用候选"
OCCUPANCY_STATUS_EMPTY = "已观测范围内未发现占用"
OCCUPANCY_STATUS_INSUFFICIENT = "观测不足"
OCCUPANCY_STATUS_REGISTRATION_FAILED = "配准失败"
OCCUPANCY_STATUSES = (
    OCCUPANCY_STATUS_CANDIDATE,
    OCCUPANCY_STATUS_EMPTY,
    OCCUPANCY_STATUS_INSUFFICIENT,
    OCCUPANCY_STATUS_REGISTRATION_FAILED,
)
OCCUPANCY_REVIEW_STATUSES = ("待复核", "确认占用", "判为误报", "需补拍")
ROUTE_LABELS = {
    "pre_registered_ply": "已配准米制 PLY（直接导入）",
    "lidar": "现场 LiDAR 采集",
    "photo_vggt": "手机/多视角照片 → 每期独立 VGGT → 固定控制点统一坐标与尺度",
    "synthetic": "合成测试数据（程序化生成，非实测复扫）",
}
SIGHTLINE_LABELS = {
    "visible": "可见表面",
    "foreground_occluded": "前景遮挡",
    "insufficient": "无足够观测",
    "unverified": "视线未验证 / 待复核",
}
UNOBSERVED_RATIO_LIMIT = 0.10


# ---------------------------------------------------------------------------
# Small helpers


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _deep(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


def _threshold_defaults(station: dict[str, Any]) -> dict[str, Any]:
    params = dict(ci.DEFAULT_PARAMS)
    params.update(station.get("default_params") or {})
    params.update(station.get("formal_params") or {})
    return params


def _normalize_zone(value: Any, label: str = "检修区边界") -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, dict) and "min" in value and "max" in value:
        name = str(value.get("name") or label)
        box = {"name": name, "min": value.get("min"), "max": value.get("max")}
    elif isinstance(value, (list, tuple)) and len(value) == 6:
        box = {"name": label, "min": list(value[:3]), "max": list(value[3:])}
    else:
        raise ci.ChangeValidationError(
            "工位配置",
            f"{label}格式无效（需要 min/max 或 6 个数）",
            code="invalid_inspection_zone",
        )
    normalized = ci._normalize_boxes([box], label)[0]
    return {
        "name": normalized["name"],
        "min": normalized["min"],
        "max": normalized["max"],
    }


def _normalize_boxes_safe(value: Any, label: str) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ci.ChangeValidationError(
            "工位配置", f"{label}格式无效（需要数组）", code="invalid_roi"
        )
    return ci._normalize_boxes(value, label)


def default_occupancy_config(station: dict[str, Any]) -> dict[str, Any]:
    thresholds = _threshold_defaults(station)
    return {
        "enabled": False,
        "inspection_zone": None,
        "capture_standpoints": [],
        "control_points": [],
        "control_point_tolerance_m": 0.08,
        "acquisition_route": "pre_registered_ply",
        "common_roi": station.get("common_roi"),
        "registration_reference_rois": station.get("registration_reference_rois") or [],
        "exclude_rois": station.get("exclude_rois") or [],
        "thresholds": {
            **thresholds,
            "version": 0,
            "version_id": "TV-0000",
            "updated_at": None,
            "note": "未保存工位阈值，暂用默认参数",
        },
        "threshold_history": [],
        "baseline_versions": [],
        "active_baseline_version": None,
        "note": "",
    }


def occupancy_config(station: dict[str, Any]) -> dict[str, Any]:
    stored = (
        station.get("occupancy") if isinstance(station.get("occupancy"), dict) else {}
    )
    config = default_occupancy_config(station)
    config.update(_deep(stored))
    config["enabled"] = bool(config.get("enabled"))
    if config.get("inspection_zone") is not None:
        try:
            config["inspection_zone"] = _normalize_zone(config["inspection_zone"])
        except ci.ChangeValidationError:
            config["inspection_zone"] = None
    config.setdefault("capture_standpoints", [])
    config.setdefault("control_points", [])
    config.setdefault("threshold_history", [])
    config.setdefault("baseline_versions", [])
    if not isinstance(config.get("thresholds"), dict):
        config["thresholds"] = _threshold_defaults(station)
    return config


def capture_route_label(capture: dict[str, Any] | None) -> str:
    if not capture:
        return "—"
    route = str(capture.get("route") or "").strip()
    if route:
        return ROUTE_LABELS.get(route, route)
    if capture.get("synthetic"):
        return ROUTE_LABELS["synthetic"]
    return ROUTE_LABELS["pre_registered_ply"]


# ---------------------------------------------------------------------------
# Public station view / config administration


def station_occupancy_public(
    station: dict[str, Any], registry: dict[str, Any] | None = None
) -> dict[str, Any]:
    registry = registry if registry is not None else ci.load_registry()
    occ = occupancy_config(station)
    thresholds = dict(occ.get("thresholds") or _threshold_defaults(station))
    versions = list(occ.get("baseline_versions") or [])
    active_version_id = occ.get("active_baseline_version")
    active_version = next(
        (item for item in versions if item.get("version_id") == active_version_id), None
    )
    baseline_public = None
    baseline_capture = None
    if active_version:
        try:
            baseline_capture = ci.get_capture(str(active_version.get("capture_id")))
            baseline_public = ci._capture_public(baseline_capture, station)
        except ci.ChangeValidationError:
            baseline_capture = None
            baseline_public = None
    captures = []
    for cap in registry.get("captures", []):
        if cap.get("station_id") != station.get("id"):
            continue
        public = ci._capture_public(cap, station)
        public["route_label"] = capture_route_label(cap)
        captures.append(public)
    pending_setup = bool(
        occ.get("enabled")
        and (
            not active_version
            or not baseline_public
            or occ.get("inspection_zone") is None
        )
    )
    return {
        **occ,
        "enabled": bool(occ.get("enabled")),
        "active_thresholds": thresholds,
        "active_baseline_version": active_version,
        "active_baseline_capture": baseline_public,
        "captures": captures,
        "capture_count": len(captures),
        "route_label": ROUTE_LABELS.get(
            str(occ.get("acquisition_route") or "pre_registered_ply"),
            str(occ.get("acquisition_route")),
        ),
        "pending_setup": pending_setup,
        "station_synthetic": bool(station.get("synthetic")),
        "station_status_label": station.get("status_label"),
        "real_rescan_pending": bool(station.get("real_rescan_pending")),
    }


def _load_station(station_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    registry = ci.load_registry()
    station = next(
        (item for item in registry["stations"] if item.get("id") == station_id), None
    )
    if station is None:
        raise ci.ChangeValidationError(
            "工位配置", f"工位不存在：{station_id}", code="station_not_found"
        )
    return registry, station


def _normalize_standpoints(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ci.ChangeValidationError(
            "工位配置", "采集站位说明需要数组", code="invalid_standpoints"
        )
    result = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ci.ChangeValidationError(
                "工位配置", f"第 {index + 1} 个站位格式无效", code="invalid_standpoints"
            )
        entry = dict(item)
        entry.setdefault("id", f"S{index + 1}")
        entry["description"] = str(entry.get("description") or "")
        if entry.get("position") is not None:
            try:
                position = [float(v) for v in entry["position"][:3]]
                if len(position) != 3 or not all(math.isfinite(v) for v in position):
                    raise ValueError
                entry["position"] = position
            except (TypeError, ValueError):
                raise ci.ChangeValidationError(
                    "工位配置",
                    f"站位 {entry['id']} 位置无效",
                    code="invalid_standpoints",
                )
        result.append(entry)
    return result


def _normalize_control_points(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ci.ChangeValidationError(
            "工位配置", "固定控制点需要数组", code="invalid_control_points"
        )
    result = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ci.ChangeValidationError(
                "工位配置",
                f"第 {index + 1} 个控制点格式无效",
                code="invalid_control_points",
            )
        raw = item.get("position_m", item.get("position"))
        try:
            position = [float(v) for v in raw[:3]]
            if len(position) != 3 or not all(math.isfinite(v) for v in position):
                raise ValueError
        except (TypeError, ValueError):
            raise ci.ChangeValidationError(
                "工位配置",
                f"控制点 {index + 1} 缺少有效 position_m",
                code="invalid_control_points",
            )
        result.append(
            {
                "id": str(item.get("id") or f"CP{index + 1}"),
                "position_m": position,
                "description": str(item.get("description") or ""),
            }
        )
    return result


def _ensure_zone_excluded(
    exclude_rois: list[dict[str, Any]], zone: dict[str, Any] | None
) -> list[dict[str, Any]]:
    if not zone:
        return exclude_rois
    zone_box = {
        "name": "检修区可能移动物品区域（排除在配准参考之外）",
        "min": zone["min"],
        "max": zone["max"],
    }
    for box in exclude_rois:
        lo = np.asarray(box["min"], dtype=np.float64)
        hi = np.asarray(box["max"], dtype=np.float64)
        zlo = np.asarray(zone_box["min"], dtype=np.float64)
        zhi = np.asarray(zone_box["max"], dtype=np.float64)
        if np.allclose(lo, zlo, atol=1e-6) and np.allclose(hi, zhi, atol=1e-6):
            return exclude_rois
    return [*exclude_rois, zone_box]


def update_station_config(station_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Admin one-time station configuration (zone, reference, standpoints, thresholds)."""
    registry, station = _load_station(station_id)
    occ = occupancy_config(station)
    if "enabled" in payload:
        occ["enabled"] = bool(payload["enabled"])
    if "inspection_zone" in payload:
        occ["inspection_zone"] = _normalize_zone(payload.get("inspection_zone"))
    if "common_roi" in payload:
        occ["common_roi"] = ci._normalize_roi(
            payload.get("common_roi"), "共同可观测 ROI"
        )
    reference_rois = None
    if "registration_reference_rois" in payload:
        reference_rois = _normalize_boxes_safe(
            payload.get("registration_reference_rois"), "配准固定参考区"
        )
        if not reference_rois:
            raise ci.ChangeValidationError(
                "工位配置",
                "至少需要 1 个固定配准参考区（墙面/地面/固定支架）",
                code="missing_registration_reference",
            )
        occ["registration_reference_rois"] = reference_rois
    if "capture_standpoints" in payload:
        occ["capture_standpoints"] = _normalize_standpoints(
            payload.get("capture_standpoints")
        )
    if "control_points" in payload:
        occ["control_points"] = _normalize_control_points(payload.get("control_points"))
    if payload.get("control_point_tolerance_m") is not None:
        tolerance = float(payload["control_point_tolerance_m"])
        if not math.isfinite(tolerance) or not (0.001 <= tolerance <= 2.0):
            raise ci.ChangeValidationError(
                "工位配置",
                "控制点容差需在 0.001 ~ 2.0 m",
                code="invalid_control_points",
            )
        occ["control_point_tolerance_m"] = tolerance
    if payload.get("acquisition_route"):
        route = str(payload["acquisition_route"])
        if route not in ROUTE_LABELS:
            raise ci.ChangeValidationError(
                "工位配置", f"不支持的采集路线：{route}", code="invalid_route"
            )
        occ["acquisition_route"] = route
    if payload.get("note") is not None:
        occ["note"] = str(payload.get("note"))
    incoming_thresholds = payload.get("thresholds")
    if isinstance(incoming_thresholds, dict):
        base_thresholds = dict(occ.get("thresholds") or _threshold_defaults(station))
        merged = ci._merge_params(station, {**base_thresholds, **incoming_thresholds})
        compare_keys = (
            "voxel_mm",
            "tolerance_mm",
            "min_voxels",
            "registration_mode",
            "max_registration_p90_m",
            "visibility_check",
        )
        changed = any(
            base_thresholds.get(key) != merged.get(key) for key in compare_keys
        )
        base_version = int(base_thresholds.get("version") or 0)
        new_version = base_version + 1 if changed or base_version == 0 else base_version
        current = {
            **merged,
            "version": new_version,
            "version_id": f"TV-{new_version:04d}",
            "updated_at": _now(),
            "note": str(
                incoming_thresholds.get("note") or base_thresholds.get("note") or ""
            ),
        }
        occ["thresholds"] = current
        history = [
            item
            for item in occ.get("threshold_history") or []
            if item.get("version_id") != current["version_id"]
        ]
        history.append(_deep(current))
        occ["threshold_history"] = sorted(
            history, key=lambda item: item.get("version", 0)
        )
    exclude_rois = occ.get("exclude_rois")
    if "exclude_rois" in payload:
        exclude_rois = _normalize_boxes_safe(payload.get("exclude_rois"), "配准排除区")
    exclude_rois = _ensure_zone_excluded(
        list(exclude_rois or []), occ.get("inspection_zone")
    )
    occ["exclude_rois"] = exclude_rois
    if (
        payload.get("enabled") is None
        and occ.get("inspection_zone")
        and occ.get("registration_reference_rois")
    ):
        # Admin saved an explicit zone/reference set: treat occupancy as enabled unless disabled explicitly.
        if "inspection_zone" in payload or "registration_reference_rois" in payload:
            occ["enabled"] = True
    station["occupancy"] = occ
    # Keep pipeline-usable station-level fields aligned with occupancy settings.
    if occ.get("common_roi"):
        station["common_roi"] = occ["common_roi"]
    if occ.get("registration_reference_rois"):
        station["registration_reference_rois"] = occ["registration_reference_rois"]
    if exclude_rois:
        station["exclude_rois"] = exclude_rois
    ci.save_registry(registry)
    return station_occupancy_public(station, registry)


def publish_baseline(station_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Publish a new confirmed empty-baseline version (explicit confirmation required)."""
    if payload.get("confirm") is not True:
        raise ci.ChangeValidationError(
            "空置基准更新",
            "更新空置基准需要管理员明确确认（confirm=true），且不会删除旧版本",
            code="baseline_confirm_required",
        )
    capture_id = str(payload.get("capture_id") or "").strip()
    if not capture_id:
        raise ci.ChangeValidationError(
            "空置基准更新", "缺少作为空置基准的采集 ID", code="missing_baseline_capture"
        )
    registry, station = _load_station(station_id)
    capture = ci.get_capture(capture_id)
    if capture.get("station_id") != station_id:
        raise ci.ChangeValidationError(
            "空置基准更新",
            "空置基准采集必须属于当前工位",
            code="baseline_station_mismatch",
        )
    metadata_issues = ci._validate_capture_metadata(capture, "空置基准")
    if not ci._plausible_units(capture.get("units")) and not any(
        item.get("code") == "units_not_metric" for item in metadata_issues
    ):
        metadata_issues.append(
            {
                "code": "units_not_metric",
                "message": "空置基准必须是米制 PLY（当前：{}）".format(
                    capture.get("units") or "缺失"
                ),
            }
        )
    if metadata_issues:
        raise ci.ChangeValidationError(
            "空置基准更新",
            "空置基准采集信息不完整",
            metadata_issues,
            code="invalid_baseline_capture",
        )
    occ = occupancy_config(station)
    versions = list(occ.get("baseline_versions") or [])
    version_number = max([int(item.get("version") or 0) for item in versions] + [0]) + 1
    version_id = f"BV-{version_number:04d}"
    activate = bool(payload.get("activate", True))
    previous_active = occ.get("active_baseline_version")
    entry = {
        "version": version_number,
        "version_id": version_id,
        "capture_id": capture_id,
        "label": str(payload.get("label") or capture.get("label") or capture_id),
        "confirmed_empty": True,
        "confirmed_at": _now(),
        "confirmed_by": str(payload.get("confirmed_by") or "管理员"),
        "note": str(payload.get("note") or ""),
        "active": activate,
        "previous_active": previous_active,
        "capture_acquired_at": capture.get("acquired_at"),
        "capture_device_type": ci._capture_public(capture, station).get("device_type"),
        "capture_source": capture.get("source"),
    }
    if activate:
        for item in versions:
            item["active"] = False
        occ["active_baseline_version"] = version_id
    versions.append(entry)
    occ["baseline_versions"] = sorted(versions, key=lambda item: item.get("version", 0))
    if not occ.get("active_baseline_version"):
        entry["active"] = True
        occ["active_baseline_version"] = version_id
    # A confirmed empty baseline also enables the occupancy workflow if zone/reference exist.
    if occ.get("inspection_zone") and occ.get("registration_reference_rois"):
        occ["enabled"] = True
    station["occupancy"] = occ
    station["default_baseline_id"] = capture_id
    ci.save_registry(registry)
    return station_occupancy_public(station, registry)


def activate_baseline(station_id: str, version_id: str) -> dict[str, Any]:
    registry, station = _load_station(station_id)
    occ = occupancy_config(station)
    versions = occ.get("baseline_versions") or []
    target = next(
        (item for item in versions if item.get("version_id") == version_id), None
    )
    if target is None:
        raise ci.ChangeValidationError(
            "空置基准版本",
            f"基准版本不存在：{version_id}",
            code="baseline_version_not_found",
        )
    try:
        ci.get_capture(str(target.get("capture_id")))
    except ci.ChangeValidationError as exc:
        raise ci.ChangeValidationError(
            "空置基准版本",
            f"基准版本对应采集不存在：{exc.message}",
            code="baseline_capture_missing",
        )
    for item in versions:
        item["active"] = item.get("version_id") == version_id
    occ["active_baseline_version"] = version_id
    station["occupancy"] = occ
    station["default_baseline_id"] = target.get("capture_id")
    ci.save_registry(registry)
    return station_occupancy_public(station, registry)


def build_inspect_payload(
    station_id: str,
    rescan_capture_id: str,
    *,
    client_request_id: str | None = None,
    note: str | None = None,
    overrides: dict[str, Any] | None = None,
    label: str | None = None,
) -> dict[str, Any]:
    """Daily inspector flow: auto-apply active empty baseline + active thresholds."""
    registry, station = _load_station(station_id)
    occ = occupancy_config(station)
    if not occ.get("enabled"):
        raise ci.ChangeValidationError(
            "工位配置",
            "该工位尚未启用检修区巡检配置（请管理员先完成工位配置）",
            code="occupancy_not_enabled",
        )
    zone = occ.get("inspection_zone")
    if not zone:
        raise ci.ChangeValidationError(
            "工位配置", "缺少检修区边界", code="missing_inspection_zone"
        )
    versions = occ.get("baseline_versions") or []
    active_version = next(
        (
            item
            for item in versions
            if item.get("version_id") == occ.get("active_baseline_version")
        ),
        None,
    )
    if active_version is None:
        raise ci.ChangeValidationError(
            "工位配置",
            "该工位尚未确认空置基准（需管理员发布并确认空置基准版本）",
            code="no_active_baseline",
        )
    baseline_capture = ci.get_capture(str(active_version.get("capture_id")))
    rescan_capture = ci.get_capture(str(rescan_capture_id))
    if rescan_capture.get("station_id") != station_id:
        raise ci.ChangeValidationError(
            "采集清单", "本次复扫采集不属于所选工位", code="station_mismatch"
        )
    if str(active_version.get("capture_id")) == str(rescan_capture_id):
        raise ci.ChangeValidationError(
            "采集清单", "本次复扫不能与当前空置基准是同一采集", code="same_capture"
        )
    thresholds = dict(occ.get("thresholds") or _threshold_defaults(station))
    overrides = overrides or {}
    for key in (
        "voxel_mm",
        "tolerance_mm",
        "min_voxels",
        "registration_mode",
        "max_registration_p90_m",
        "visibility_check",
    ):
        if overrides.get(key) is not None:
            thresholds[key] = overrides[key]
    normalized_thresholds = ci._merge_params(station, thresholds)
    threshold_version = str(thresholds.get("version_id") or "TV-0000")
    threshold_note = str(thresholds.get("note") or "")
    exclude_rois = _ensure_zone_excluded(
        list(occ.get("exclude_rois") or station.get("exclude_rois") or []), zone
    )
    reference_rois = (
        occ.get("registration_reference_rois")
        or station.get("registration_reference_rois")
        or []
    )
    common_roi = occ.get("common_roi") or station.get("common_roi")
    snapshot = {
        "enabled": True,
        "station_id": station_id,
        "station_name": station.get("name"),
        "inspection_zone": zone,
        "baseline_version": active_version,
        "threshold_version": threshold_version,
        "threshold_note": threshold_note,
        "thresholds": {
            **normalized_thresholds,
            "version_id": threshold_version,
            "version": thresholds.get("version"),
            "note": threshold_note,
        },
        "capture_standpoints": occ.get("capture_standpoints") or [],
        "control_points": occ.get("control_points") or [],
        "control_point_tolerance_m": occ.get("control_point_tolerance_m", 0.08),
        "acquisition_route": occ.get("acquisition_route")
        or rescan_capture.get("route")
        or "pre_registered_ply",
    }
    snapshot["rescan_route"] = rescan_capture.get("route") or None
    snapshot["rescan_route_label"] = capture_route_label(rescan_capture)
    snapshot["baseline_route_label"] = capture_route_label(baseline_capture)
    payload = {
        "station_id": station_id,
        "baseline_capture_id": str(active_version.get("capture_id")),
        "rescan_capture_id": str(rescan_capture_id),
        "common_roi": common_roi,
        "voxel_mm": normalized_thresholds["voxel_mm"],
        "tolerance_mm": normalized_thresholds["tolerance_mm"],
        "min_voxels": normalized_thresholds["min_voxels"],
        "registration_mode": normalized_thresholds["registration_mode"],
        "max_registration_p90_m": normalized_thresholds["max_registration_p90_m"],
        "visibility_check": normalized_thresholds["visibility_check"],
        "registration_reference_rois": reference_rois,
        "exclude_rois": exclude_rois,
        "occluded_rois": [],
        "label": label
        or f"{station.get('name') or station_id} · 检修区巡检 · {rescan_capture.get('label') or rescan_capture_id}",
        "client_request_id": client_request_id,
        "occupancy_mode": True,
        "occupancy_snapshot": _deep(snapshot),
        "occupancy_meta": {
            "inspection_zone": zone,
            "baseline_version": active_version.get("version_id"),
            "threshold_version": threshold_version,
            "thresholds": snapshot["thresholds"],
            "acquisition_route": snapshot["acquisition_route"],
            "rescan_route": snapshot["rescan_route"],
            "note": note,
        },
    }
    return payload


# ---------------------------------------------------------------------------
# Camera depth buffers / sightline classification


def _camera_projection(
    points: np.ndarray, camera: dict[str, Any]
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, float, float]:
    pts = np.asarray(points, dtype=np.float64)
    if pts.ndim == 1:
        pts = pts[None, :]
    pts = pts[:, :3]
    if isinstance(camera.get("intrinsics"), list) and isinstance(
        camera.get("extrinsics_camera_from_world"), list
    ):
        intrinsics = np.asarray(camera["intrinsics"], dtype=np.float64)
        extrinsics = np.asarray(
            camera["extrinsics_camera_from_world"], dtype=np.float64
        )
        cam_pts = pts @ extrinsics[:3, :3].T + extrinsics[:3, 3]
        depth = cam_pts[:, 2]
        valid = depth > 0.05
        with np.errstate(divide="ignore", invalid="ignore"):
            u = intrinsics[0, 0] * cam_pts[:, 0] / depth + intrinsics[0, 2]
            v = intrinsics[1, 1] * cam_pts[:, 1] / depth + intrinsics[1, 2]
        width = float(camera.get("width") or 1280)
        height = float(camera.get("height") or 960)
        valid &= (
            np.isfinite(u)
            & np.isfinite(v)
            & (u >= -width * 0.05)
            & (u <= width * 1.05)
            & (v >= -height * 0.05)
            & (v <= height * 1.05)
        )
        return u, v, depth, valid, width, height
    position = camera.get("position")
    look_at = camera.get("look_at") or camera.get("target")
    if not isinstance(position, (list, tuple)) or not isinstance(
        look_at, (list, tuple)
    ):
        return (
            np.zeros(len(pts)),
            np.zeros(len(pts)),
            np.zeros(len(pts)),
            np.zeros(len(pts), dtype=bool),
            1280.0,
            960.0,
        )
    eye = np.asarray(position, dtype=np.float64)[:3]
    target = np.asarray(look_at, dtype=np.float64)[:3]
    forward = target - eye
    norm = float(np.linalg.norm(forward))
    if norm < 1e-9:
        return (
            np.zeros(len(pts)),
            np.zeros(len(pts)),
            np.zeros(len(pts)),
            np.zeros(len(pts), dtype=bool),
            1280.0,
            960.0,
        )
    forward /= norm
    world_up = np.asarray(camera.get("up") or [0.0, 1.0, 0.0], dtype=np.float64)
    right = np.cross(forward, world_up)
    right_norm = float(np.linalg.norm(right))
    if right_norm < 1e-9:
        right = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    else:
        right /= right_norm
    up = np.cross(right, forward)
    width = float(camera.get("width") or 1280)
    height = float(camera.get("height") or 960)
    hfov = math.radians(float(camera.get("hfov_deg") or 70.0))
    fx = (width / 2.0) / math.tan(hfov / 2.0)
    relative = pts - eye
    depth = relative @ forward
    valid = depth > 0.05
    with np.errstate(divide="ignore", invalid="ignore"):
        u = width / 2.0 + fx * (relative @ right) / depth
        v = height / 2.0 - fx * (relative @ up) / depth
    valid &= (
        np.isfinite(u)
        & np.isfinite(v)
        & (u >= -width * 0.05)
        & (u <= width * 1.05)
        & (v >= -height * 0.05)
        & (v <= height * 1.05)
    )
    return u, v, depth, valid, width, height


def build_depth_buffer(
    points: np.ndarray, camera: dict[str, Any], *, scale: int = 8
) -> dict[str, Any] | None:
    if not len(points):
        return None
    u, v, depth, valid, width, height = _camera_projection(points, camera)
    if not np.any(valid):
        return None
    bw = max(8, int(round(width / scale)))
    bh = max(6, int(round(height / scale)))
    ui = np.floor(u[valid] / width * bw).astype(np.int64)
    vi = np.floor(v[valid] / height * bh).astype(np.int64)
    inside = (ui >= 0) & (ui < bw) & (vi >= 0) & (vi < bh)
    if not np.any(inside):
        return None
    ui, vi, d = ui[inside], vi[inside], depth[valid][inside]
    buffer = np.full((bh, bw), np.inf, dtype=np.float64)
    np.minimum.at(buffer, (vi, ui), d)
    return {
        "buffer": buffer,
        "bw": bw,
        "bh": bh,
        "width": width,
        "height": height,
        "camera": camera,
        "camera_id": camera.get("id"),
        "scale_x": bw / width,
        "scale_y": bh / height,
    }


def build_depth_maps(
    points: np.ndarray, cameras: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    sample = points
    if len(sample) > 250000:
        keep = np.random.default_rng(11).choice(len(sample), 250000, replace=False)
        sample = sample[keep]
    maps = []
    for camera in cameras or []:
        if not isinstance(camera, dict):
            continue
        depth_map = build_depth_buffer(sample, camera)
        if depth_map is not None:
            maps.append(depth_map)
    return maps


def _lookup_depth(
    depth_map: dict[str, Any], points: np.ndarray, radius: int = 2
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (min observed depth in pixel neighbourhood, projection depth, valid)."""
    u, v, depth, valid, width, height = _camera_projection(points, depth_map["camera"])
    observed = np.full(len(points), np.inf, dtype=np.float64)
    in_frame = np.zeros(len(points), dtype=bool)
    buffer = depth_map["buffer"]
    bh, bw = buffer.shape
    for index in range(len(points)):
        if not valid[index]:
            continue
        px = int(math.floor(u[index] * depth_map["scale_x"]))
        py = int(math.floor(v[index] * depth_map["scale_y"]))
        if px < 0 or px >= bw or py < 0 or py >= bh:
            continue
        in_frame[index] = True
        y0, y1 = max(0, py - radius), min(bh, py + radius + 1)
        x0, x1 = max(0, px - radius), min(bw, px + radius + 1)
        patch = buffer[y0:y1, x0:x1]
        if np.any(np.isfinite(patch)):
            observed[index] = float(np.min(patch))
    return observed, depth, in_frame


def _box_intersects_boxes(
    box: dict[str, Any], boxes: list[dict[str, Any]], margin: float = 0.0
) -> list[dict[str, Any]]:
    return [item for item in boxes if ci._box_overlap(box, item, margin=margin)]


def _point_in_box(point: np.ndarray, box: dict[str, Any], margin: float = 0.0) -> bool:
    lo = np.asarray(box["min"], dtype=np.float64) - margin
    hi = np.asarray(box["max"], dtype=np.float64) + margin
    return bool(np.all(point >= lo) and np.all(point <= hi))


def _region_box(region: dict[str, Any]) -> dict[str, Any]:
    if "min" in region and "max" in region:
        return region
    return {
        "name": str(region.get("label") or region.get("id") or ""),
        "min": region["min_m"],
        "max": region["max_m"],
    }


def classify_region_sightline(
    region: dict[str, Any],
    region_points: np.ndarray | None,
    depth_maps: list[dict[str, Any]],
    occluded_rois: list[dict[str, Any]],
    *,
    margin_m: float = 0.08,
) -> dict[str, Any]:
    """Classify candidate visibility using foreground depth (scan sightline)."""
    relevant_occluded = _box_intersects_boxes(_region_box(region), occluded_rois)
    occluded_names = [item.get("name") for item in relevant_occluded]
    if not depth_maps:
        return {
            "status": "unverified",
            "label": SIGHTLINE_LABELS["unverified"],
            "pending_review": True,
            "reasons": ["缺少相机位姿/深度或扫描视线证据，视线未验证 / 待复核"],
            "observed_fraction": None,
            "foreground_fraction": None,
            "cameras_used": 0,
            "method": "无相机/深度证据（仅两份 PLY）",
            "occluded_rois": occluded_names,
            "partially_occluded": bool(occluded_names),
            "samples": 0,
        }
    if region_points is not None and len(region_points):
        sample = np.asarray(region_points, dtype=np.float64)
        if len(sample) > 80:
            keep = np.random.default_rng(17).choice(len(sample), 80, replace=False)
            sample = sample[keep]
    else:
        sample = ci._region_sample_points(region)
    visible_samples = 0
    foreground_samples = 0
    compared_samples = 0
    for point in sample:
        best_visible = False
        best_foreground = False
        for depth_map in depth_maps:
            observed, depth, in_frame = _lookup_depth(depth_map, point[None, :])
            if not in_frame[0]:
                continue
            if not math.isfinite(float(observed[0])):
                continue
            compared_samples += 1
            if (
                observed[0] >= depth[0] - margin_m
                and observed[0] <= depth[0] + margin_m
            ):
                best_visible = True
            elif observed[0] < depth[0] - margin_m:
                best_foreground = True
        if best_visible:
            visible_samples += 1
        elif best_foreground:
            foreground_samples += 1
    total = max(len(sample), 1)
    visible_fraction = round(visible_samples / total, 3)
    foreground_fraction = round(foreground_samples / total, 3)
    reasons: list[str] = []
    if visible_samples > 0:
        status = "visible"
        label = SIGHTLINE_LABELS["visible"]
        pending = False
    elif foreground_samples > 0:
        status = "foreground_occluded"
        label = SIGHTLINE_LABELS["foreground_occluded"]
        pending = True
        reasons.append(
            "前景深度早于候选表面：候选区域被前景物体遮挡（前景遮挡），需人工复核/补拍"
        )
    else:
        status = "insufficient"
        label = SIGHTLINE_LABELS["insufficient"]
        pending = True
        reasons.append(
            "候选区域像素处无有效前景深度或视线不可达（无足够观测），不能作为确认依据"
        )
    partially_occluded = bool(occluded_names)
    if occluded_names:
        if visible_samples > 0:
            pending = True
            reasons.append(
                "候选区域部分落入遮挡/盲区范围（{}），可见性证据不完整，需补拍".format(
                    "、".join(occluded_names)
                )
            )
        elif status == "visible":
            status = "insufficient"
            label = SIGHTLINE_LABELS["insufficient"]
    if status != "visible" and pending is False:
        pending = True
    return {
        "status": status,
        "label": label,
        "pending_review": pending,
        "reasons": reasons,
        "observed_fraction": visible_fraction,
        "foreground_fraction": foreground_fraction,
        "compared_samples": compared_samples,
        "cameras_used": len(depth_maps),
        "method": "相机位姿/内参 + 点云投影前景深度缓冲（扫描视线）",
        "occluded_rois": occluded_names,
        "partially_occluded": partially_occluded,
        "samples": int(total),
    }


# ---------------------------------------------------------------------------
# Zone coverage (unobserved voxels must never count as empty)


def _cluster_grid(
    mask: np.ndarray, xs: np.ndarray, ys: np.ndarray, zs: np.ndarray, step: float
) -> list[dict[str, Any]]:
    """6-connected components of a boolean (nx, ny, nz) voxel grid."""
    nx, ny, nz = mask.shape
    visited = np.zeros_like(mask, dtype=bool)
    components: list[dict[str, Any]] = []
    for ix in range(nx):
        for iy in range(ny):
            for iz in range(nz):
                if not mask[ix, iy, iz] or visited[ix, iy, iz]:
                    continue
                queue = deque([(ix, iy, iz)])
                visited[ix, iy, iz] = True
                cells = []
                while queue:
                    cx, cy, cz = queue.popleft()
                    cells.append((cx, cy, cz))
                    for dx, dy, dz in (
                        (1, 0, 0),
                        (-1, 0, 0),
                        (0, 1, 0),
                        (0, -1, 0),
                        (0, 0, 1),
                        (0, 0, -1),
                    ):
                        tx, ty, tz = cx + dx, cy + dy, cz + dz
                        if (
                            0 <= tx < nx
                            and 0 <= ty < ny
                            and 0 <= tz < nz
                            and mask[tx, ty, tz]
                            and not visited[tx, ty, tz]
                        ):
                            visited[tx, ty, tz] = True
                            queue.append((tx, ty, tz))
                points = np.array(
                    [[xs[a], ys[b], zs[c]] for a, b, c in cells], dtype=np.float64
                )
                lo = points.min(axis=0) - step / 2
                hi = points.max(axis=0) + step / 2
                components.append(
                    {
                        "voxels": len(cells),
                        "center_m": np.round(points.mean(axis=0), 4).tolist(),
                        "min_m": np.round(lo, 4).tolist(),
                        "max_m": np.round(hi, 4).tolist(),
                    }
                )
    components.sort(key=lambda item: item["voxels"], reverse=True)
    return components


def _camera_position(camera: dict[str, Any]) -> np.ndarray | None:
    position = camera.get("position")
    if isinstance(position, (list, tuple)) and len(position) >= 3:
        return np.asarray(position[:3], dtype=np.float64)
    extrinsics = camera.get("extrinsics_camera_from_world")
    if isinstance(extrinsics, list):
        matrix = np.asarray(extrinsics, dtype=np.float64)
        if matrix.shape == (4, 4):
            rotation = matrix[:3, :3]
            translation = matrix[:3, 3]
            try:
                return -rotation.T @ translation
            except ValueError:
                return None
    return None


def _segment_hits_box(
    start: np.ndarray, end: np.ndarray, box: dict[str, Any], padding: float = 0.02
) -> bool:
    lo = np.asarray(box["min"], dtype=np.float64) - padding
    hi = np.asarray(box["max"], dtype=np.float64) + padding
    direction = end - start
    t_min, t_max = 0.0, 1.0
    for axis in range(3):
        if abs(direction[axis]) < 1e-12:
            if start[axis] < lo[axis] or start[axis] > hi[axis]:
                return False
            continue
        inv = 1.0 / direction[axis]
        t1 = (lo[axis] - start[axis]) * inv
        t2 = (hi[axis] - start[axis]) * inv
        if t1 > t2:
            t1, t2 = t2, t1
        t_min = max(t_min, t1)
        t_max = min(t_max, t2)
        if t_min > t_max:
            return False
    # Require a hit strictly before the voxel (not at the endpoint).
    return t_max > 0.0 and t_min < 0.999


def analyze_zone_coverage(
    zone: dict[str, Any],
    depth_maps: list[dict[str, Any]],
    occluded_rois: list[dict[str, Any]],
    candidate_boxes: list[dict[str, Any]],
    *,
    step: float = 0.10,
    margin_m: float = 0.08,
) -> dict[str, Any]:
    lo = np.asarray(zone["min"], dtype=np.float64)
    hi = np.asarray(zone["max"], dtype=np.float64)
    extent = hi - lo
    nx = max(3, int(math.ceil(extent[0] / step)))
    ny = max(3, int(math.ceil(extent[1] / step)))
    nz = max(3, int(math.ceil(extent[2] / step)))
    xs = lo[0] + (np.arange(nx) + 0.5) * extent[0] / nx
    ys = lo[1] + (np.arange(ny) + 0.5) * extent[1] / ny
    zs = lo[2] + (np.arange(nz) + 0.5) * extent[2] / nz
    grid = np.stack(np.meshgrid(xs, ys, zs, indexing="ij"), axis=-1)  # nx,ny,nz,3
    flat = grid.reshape(-1, 3)
    total = len(flat)
    occupied_mask = np.zeros((nx, ny, nz), dtype=bool)
    for box in candidate_boxes or []:
        box_lo = np.asarray(box["min"], dtype=np.float64) - 0.05
        box_hi = np.asarray(box["max"], dtype=np.float64) + 0.05
        occupied_mask |= np.all((grid >= box_lo) & (grid <= box_hi), axis=-1)
    occluded_mask = np.zeros((nx, ny, nz), dtype=bool)
    for box in occluded_rois or []:
        box_lo = np.asarray(box["min"], dtype=np.float64)
        box_hi = np.asarray(box["max"], dtype=np.float64)
        occluded_mask |= np.all((grid >= box_lo) & (grid <= box_hi), axis=-1)
    observed_mask = np.zeros((nx, ny, nz), dtype=bool)
    method = "相机位姿 + 点云投影前景深度缓冲（扫描视线）"
    if not depth_maps:
        method = "无相机/深度可见性证据"
    else:
        for dm in depth_maps:
            observed_flat, depth_flat, in_frame = _lookup_depth(dm, flat)
            reached = (
                in_frame
                & np.isfinite(observed_flat)
                & (observed_flat >= depth_flat - margin_m)
            )
            observed_mask |= reached.reshape(nx, ny, nz)
    occupied_mask &= ~occluded_mask
    observed_mask |= occupied_mask
    unobserved_mask = ~(observed_mask | occupied_mask | occluded_mask) | occluded_mask
    unobserved_mask &= ~occupied_mask
    # Voxels behind a detected candidate object are self-occluded by the detected
    # object itself; they are not counted as free space, but they also should not
    # push an otherwise clear candidate detection into "insufficient observation".
    shadow_mask = np.zeros((nx, ny, nz), dtype=bool)
    if candidate_boxes and depth_maps:
        camera_positions = [
            position
            for dm in depth_maps
            if (position := _camera_position(dm["camera"])) is not None
        ]
        if camera_positions and unobserved_mask.any():
            blocked_indices = np.argwhere(unobserved_mask & ~occluded_mask)
            for ix, iy, iz in blocked_indices:
                voxel = grid[ix, iy, iz]
                for camera_position in camera_positions:
                    if any(
                        _segment_hits_box(camera_position, voxel, box)
                        for box in candidate_boxes
                    ):
                        shadow_mask[ix, iy, iz] = True
                        break
    shadow_voxels = int(shadow_mask.sum())
    unobserved_mask &= ~shadow_mask
    min_component_voxels = max(4, int(round(total * 0.01)))
    raw_components = _cluster_grid(unobserved_mask, xs, ys, zs, step)
    significant_components = [
        component
        for component in raw_components
        if component["voxels"] >= min_component_voxels
    ]
    ignored_voxels = sum(
        component["voxels"]
        for component in raw_components
        if component["voxels"] < min_component_voxels
    )
    unobserved_voxels = sum(component["voxels"] for component in significant_components)
    observed_voxels = total - unobserved_voxels - shadow_voxels
    unobserved_areas = [
        {"name": f"需补拍区域 {index + 1}", **component}
        for index, component in enumerate(significant_components)
    ]
    return {
        "voxel_step_m": step,
        "zone_voxels": total,
        "observed_voxels": observed_voxels,
        "unobserved_voxels": unobserved_voxels,
        "ignored_small_unobserved_voxels": int(ignored_voxels),
        "min_unobserved_component_voxels": min_component_voxels,
        "object_shadow_voxels": shadow_voxels,
        "object_shadow_ratio": round(shadow_voxels / max(total, 1), 4),
        "occupied_voxels": int(occupied_mask.sum()),
        "occluded_declared_voxels": int((occluded_mask & ~occupied_mask).sum()),
        "observed_ratio": round(observed_voxels / max(total, 1), 4),
        "unobserved_ratio": round(unobserved_voxels / max(total, 1), 4),
        "unobserved_areas": unobserved_areas,
        "method": method,
        "has_depth_evidence": bool(depth_maps),
    }


def check_control_points(
    points: np.ndarray, control_points: list[dict[str, Any]], tolerance_m: float
) -> dict[str, Any]:
    if not control_points:
        return {
            "configured": False,
            "ok": True,
            "tolerance_m": tolerance_m,
            "points": [],
        }
    cloud = (
        points
        if len(points) <= 120000
        else points[
            np.random.default_rng(19).choice(len(points), 120000, replace=False)
        ]
    )
    cloud_xyz = np.asarray(cloud, dtype=np.float32)[:, :3]
    results = []
    for cp in control_points:
        target = np.asarray(cp["position_m"], dtype=np.float32)[None, :]
        distances, _ = ci._nearest_distances(target, cloud_xyz)
        distance = float(distances[0])
        results.append(
            {
                "id": cp.get("id"),
                "description": cp.get("description"),
                "position_m": cp.get("position_m"),
                "nearest_surface_m": round(distance, 4),
                "ok": bool(distance <= tolerance_m),
            }
        )
    return {
        "configured": True,
        "ok": all(item["ok"] for item in results),
        "tolerance_m": tolerance_m,
        "max_residual_m": round(max(item["nearest_surface_m"] for item in results), 4),
        "points": results,
        "note": "固定控制点校验：检查点云在控制点世界坐标附近是否有表面点，用于 phone→VGGT 路线的共同坐标/尺度核对。",
    }


# ---------------------------------------------------------------------------
# Occupancy analysis (called from change_inspection.analyze_pair)


def apply_occupancy(
    config: dict[str, Any],
    base_points: np.ndarray,
    rescan_points: np.ndarray,
    added_station: np.ndarray,
    removed_station: np.ndarray,
    regions: list[dict[str, Any]],
    registration: dict[str, Any],
    baseline_public: dict[str, Any],
    rescan_public: dict[str, Any],
    occluded_rois: list[dict[str, Any]],
) -> dict[str, Any]:
    snapshot = config.get("occupancy") or {}
    station = config.get("station") or {}
    station_id = str(station.get("id") or snapshot.get("station_id") or "")
    zone = snapshot.get("inspection_zone")
    if isinstance(zone, (list, tuple)) and len(zone) == 6:
        zone = {"name": "检修区", "min": list(zone[:3]), "max": list(zone[3:])}
    if not isinstance(zone, dict) or "min" not in zone or "max" not in zone:
        raise ci.ChangeValidationError(
            "工位配置",
            "缺少检修区边界（inspection_zone）",
            code="missing_inspection_zone",
        )
    zone = {
        "name": str(zone.get("name") or "检修区"),
        "min": [float(v) for v in zone["min"]],
        "max": [float(v) for v in zone["max"]],
    }

    # ---- control points (phone/VGGT route scale & coordinate verification) ----
    control_points = snapshot.get("control_points") or []
    control_tolerance = float(snapshot.get("control_point_tolerance_m") or 0.08)
    control_check = check_control_points(
        rescan_points, control_points, control_tolerance
    )
    route = str(
        rescan_public.get("route")
        or snapshot.get("acquisition_route")
        or "pre_registered_ply"
    )

    # ---- camera depth buffers ----
    rescan_cameras = [
        cam
        for cam in (rescan_public.get("camera_poses") or [])
        if isinstance(cam, dict)
    ]
    baseline_cameras = [
        cam
        for cam in (baseline_public.get("camera_poses") or [])
        if isinstance(cam, dict)
    ]
    rescan_maps = build_depth_maps(rescan_points, rescan_cameras)
    baseline_maps = build_depth_maps(base_points, baseline_cameras)
    any_camera = bool(rescan_cameras or baseline_cameras)
    sightline_method = (
        "相机位姿 + 点云投影前景深度缓冲（扫描视线）"
        if (rescan_maps or baseline_maps)
        else "无相机/深度可见性证据（仅两份 PLY）"
    )

    registration_quality = registration.get("quality")
    registration_p90 = (registration.get("residuals") or {}).get("p90_m")
    registration_threshold = registration.get("quality_threshold_p90_m")
    registration_failed_reasons: list[str] = []
    if registration_quality != "ok":
        registration_failed_reasons.append(
            "固定参考区配准残差 P90={} m 超过阈值 {} m，配准质量不足，需重扫".format(
                registration_p90, registration_threshold
            )
        )
    if control_check.get("configured") and not control_check.get("ok"):
        failed = [item["id"] for item in control_check["points"] if not item["ok"]]
        registration_failed_reasons.append(
            f"固定控制点校验未通过（{', '.join(str(x) for x in failed)} 超出 {control_tolerance} m），共同坐标/尺度需重新验证，需重扫"
        )
    if registration_failed_reasons:
        # Fixed-reference registration / control-point scale check failed: the
        # geometry comparison itself is invalid, so do not emit hundreds of
        # spurious candidate regions.  Keep the raw capture & failure reasons.
        regions.clear()

    # ---- zone coverage before region flags (candidate boxes = in-zone added regions) ----
    def region_in_zone(region: dict[str, Any]) -> bool:
        center = np.asarray(region["center_m"], dtype=np.float64)
        if _point_in_box(center, zone):
            return True
        return ci._box_overlap(_region_box(region), zone)

    in_zone_added_boxes = [
        _region_box(r)
        for r in regions
        if r.get("kind") == "added" and region_in_zone(r)
    ]
    coverage = analyze_zone_coverage(
        zone, rescan_maps, occluded_rois, in_zone_added_boxes
    )
    unobserved_areas = (
        [] if registration_failed_reasons else coverage["unobserved_areas"]
    )
    unobserved_boxes = [
        {"name": item["name"], "min": item["min_m"], "max": item["max_m"]}
        for item in unobserved_areas
    ]

    def region_points_of(region: dict[str, Any]) -> np.ndarray:
        source = added_station if region.get("kind") == "added" else removed_station
        if not len(source):
            return np.zeros((0, 3), dtype=np.float64)
        lo = np.asarray(region["min_m"], dtype=np.float64) - 0.03
        hi = np.asarray(region["max_m"], dtype=np.float64) + 0.03
        mask = ((source >= lo) & (source <= hi)).all(axis=1)
        points = source[mask]
        if len(points) > 80:
            keep = np.random.default_rng(23).choice(len(points), 80, replace=False)
            points = points[keep]
        return np.asarray(points, dtype=np.float64)

    # ---- per-region classification ----
    for region in regions:
        in_zone = region_in_zone(region)
        region["in_inspection_zone"] = bool(in_zone)
        region["zone_scope"] = "in_zone" if in_zone else "outside_zone"
        region["occupancy_candidate"] = bool(in_zone and region.get("kind") == "added")
        depth_maps = rescan_maps if region.get("kind") == "added" else baseline_maps
        if not depth_maps:
            depth_maps = rescan_maps or baseline_maps
        sightline = classify_region_sightline(
            region, region_points_of(region), depth_maps, occluded_rois
        )
        # Does the region touch unobserved/occluded areas of the inspection zone?
        partial_unobserved = False
        unobserved_names: list[str] = []
        if in_zone:
            region_box = _region_box(region)
            for box in unobserved_boxes:
                if ci._box_overlap(region_box, box, margin=0.03):
                    partial_unobserved = True
                    unobserved_names.append(box["name"])
            for box in occluded_rois:
                if ci._box_overlap(region_box, box, margin=0.03):
                    partial_unobserved = True
                    if box.get("name") and box["name"] not in unobserved_names:
                        unobserved_names.append(box["name"])
        if partial_unobserved and region.get("kind") == "added" and in_zone:
            sightline["pending_review"] = True
            sightline["partially_occluded"] = True
            reason = "候选区域部分落在未观测/遮挡范围（{}），需补拍后再确认".format(
                "、".join(unobserved_names) or "需补拍区域"
            )
            if reason not in sightline["reasons"]:
                sightline["reasons"].append(reason)
        if registration_failed_reasons:
            sightline["pending_review"] = True
            for reason in registration_failed_reasons:
                if reason not in sightline["reasons"]:
                    sightline["reasons"].append(reason)
        # combined visibility payload persisted in change_regions.visibility
        base_visibility = region.get("visibility") or {}
        combined = dict(base_visibility)
        combined["status"] = sightline["status"]
        combined["sightline"] = sightline
        combined["in_inspection_zone"] = bool(in_zone)
        combined["zone_scope"] = region["zone_scope"]
        combined["occupancy_candidate"] = region["occupancy_candidate"]
        combined["partial_unobserved"] = partial_unobserved
        combined["unobserved_areas"] = unobserved_names
        combined["method"] = sightline.get("method")
        reasons = []
        if base_visibility.get("pending_review"):
            for reason in base_visibility.get("reasons") or []:
                if reason not in reasons:
                    reasons.append(reason)
        for reason in sightline.get("reasons") or []:
            if reason not in reasons:
                reasons.append(reason)
        if not in_zone:
            reasons = [
                reason
                for reason in reasons
                if "遮挡/盲区" not in reason or sightline.get("occluded_rois")
            ]
        region["visibility"] = combined
        region["sightline"] = sightline
        region["pending_review"] = bool(
            sightline.get("pending_review")
            or (base_visibility.get("pending_review") and in_zone)
        )
        if not in_zone:
            # Outside-zone changes are shown in the 3D comparison, not counted as zone occupancy.
            region["pending_review"] = bool(sightline.get("pending_review"))
        region["pending_reason"] = "；".join(reasons) if reasons else None
        region["recommended_review"] = (
            "需补拍"
            if (
                in_zone
                and (
                    sightline.get("status") in ("foreground_occluded", "insufficient")
                    or partial_unobserved
                    or registration_failed_reasons
                )
            )
            else "待复核"
        )
        combined["recommended_review"] = region["recommended_review"]

    occupancy_candidates = [r for r in regions if r.get("occupancy_candidate")]
    outside_changes = [r for r in regions if not r.get("in_inspection_zone")]
    removed_in_zone = [
        r for r in regions if r.get("in_inspection_zone") and r.get("kind") == "removed"
    ]
    visible_candidates = [
        r
        for r in occupancy_candidates
        if (r.get("sightline") or {}).get("status") == "visible"
    ]
    retake_candidates = [
        r
        for r in regions
        if r.get("in_inspection_zone") and r.get("recommended_review") == "需补拍"
    ]

    overall_reasons: list[str] = []
    need_rescan = bool(registration_failed_reasons)
    need_retake = (not registration_failed_reasons) and (
        bool(unobserved_areas)
        or any(
            (r.get("sightline") or {}).get("status")
            in ("foreground_occluded", "insufficient", "unverified")
            for r in occupancy_candidates
        )
    )
    if registration_failed_reasons:
        status = OCCUPANCY_STATUS_REGISTRATION_FAILED
        overall_reasons.extend(registration_failed_reasons)
    else:
        coverage_insufficient = (not coverage["has_depth_evidence"]) or (
            coverage["unobserved_ratio"] > UNOBSERVED_RATIO_LIMIT
        )
        if coverage_insufficient:
            status = OCCUPANCY_STATUS_INSUFFICIENT
            if not coverage["has_depth_evidence"]:
                overall_reasons.append(
                    "缺少相机位姿/深度或扫描视线证据，无法确认未观测区域为空置"
                )
            if coverage["unobserved_ratio"] > UNOBSERVED_RATIO_LIMIT:
                overall_reasons.append(
                    f"检修区内未观测/遮挡体积占比 {coverage['unobserved_ratio'] * 100:.1f}%（超过 {UNOBSERVED_RATIO_LIMIT * 100:.0f}% 阈值），存在需补拍区域"
                )
            if occupancy_candidates and not visible_candidates:
                overall_reasons.append(
                    "区内候选区域均无可确认的可见表面证据（待复核/需补拍）"
                )
            elif occupancy_candidates:
                overall_reasons.append(
                    f"区内已检出 {len(occupancy_candidates)} 处占用候选，但存在未观测/遮挡区域，需补拍后确认"
                )
        elif occupancy_candidates and not visible_candidates:
            status = OCCUPANCY_STATUS_INSUFFICIENT
            overall_reasons.append(
                "区内候选区域缺少可确认的可见表面证据（待复核/需补拍）"
            )
        elif occupancy_candidates:
            status = OCCUPANCY_STATUS_CANDIDATE
            overall_reasons.append(
                f"检修区内检出 {len(occupancy_candidates)} 处新增占用候选（来源：当前复扫与空置基准的双向点云比较）"
            )
        else:
            status = OCCUPANCY_STATUS_EMPTY
            overall_reasons.append("检修区在当前已观测范围内未发现新增占用候选")
    if need_rescan:
        overall_reasons.append(
            "需重扫：请检查采集单位/共同覆盖/固定参考区配准后重新导入本次复扫；本次采集证据已保留"
        )
    if unobserved_areas:
        overall_reasons.append(
            "需补拍区域：{}".format(
                "、".join(
                    f"{item['name']}（{item['voxels']} 体素）"
                    for item in unobserved_areas[:4]
                )
            )
        )
    # Overall pending review applies when no clean candidates exist or observation is partial.
    overall_status = status
    baseline_version = snapshot.get("baseline_version") or {}
    if isinstance(baseline_version, str):
        baseline_version = {"version_id": baseline_version}
    occupancy = {
        "enabled": True,
        "mode": "fixed_station_maintenance_zone",
        "status": overall_status,
        "status_label": overall_status,
        "need_rescan": need_rescan,
        "need_retake": need_retake,
        "reasons": overall_reasons,
        "inspection_zone": zone,
        "baseline_version": baseline_version,
        "baseline_version_id": (
            baseline_version.get("version_id")
            if isinstance(baseline_version, dict)
            else None
        ),
        "baseline_capture_id": baseline_public.get("id"),
        "baseline_acquired_at": baseline_public.get("acquired_at"),
        "baseline_source": baseline_public.get("source"),
        "threshold_version": snapshot.get("threshold_version"),
        "thresholds": snapshot.get("thresholds"),
        "threshold_note": snapshot.get("threshold_note"),
        "capture_standpoints": snapshot.get("capture_standpoints") or [],
        "control_points": snapshot.get("control_points") or [],
        "control_point_tolerance_m": control_tolerance,
        "control_point_check": control_check,
        "acquisition_route": route,
        "acquisition_route_label": ROUTE_LABELS.get(route, route),
        "rescan_route": rescan_public.get("route"),
        "rescan_route_label": rescan_public.get("route_label")
        or capture_route_label(rescan_public),
        "station_id": station_id,
        "station_name": station.get("name"),
        "rescan_capture_id": rescan_public.get("id"),
        "rescan_acquired_at": rescan_public.get("acquired_at"),
        "rescan_source": rescan_public.get("source"),
        "rescan_device_type": rescan_public.get("device_type"),
        "rescan_standpoint": rescan_public.get("standpoint"),
        "registration": {
            "quality": registration_quality,
            "p90_m": registration_p90,
            "median_m": (registration.get("residuals") or {}).get("median_m"),
            "max_p90_m": registration_threshold,
            "mode": registration.get("mode"),
        },
        "coverage": coverage,
        "unobserved_areas": unobserved_areas,
        "observed_ratio": coverage["observed_ratio"],
        "unobserved_ratio": coverage["unobserved_ratio"],
        "occupancy_candidate_count": len(occupancy_candidates),
        "occupancy_candidate_ids": [r["id"] for r in occupancy_candidates],
        "visible_candidate_count": len(visible_candidates),
        "outside_change_count": len(outside_changes),
        "outside_change_ids": [r["id"] for r in outside_changes],
        "removed_in_zone_count": len(removed_in_zone),
        "retake_candidate_ids": [r["id"] for r in retake_candidates],
        "sightline_method": sightline_method,
        "has_visibility_evidence": bool(rescan_maps or baseline_maps),
        "review_statuses": list(OCCUPANCY_REVIEW_STATUSES),
        "note": "占用由巡检员根据证据确认（确认占用 / 判为误报 / 需补拍）；未观测区域不计入空置；合成测试结果不代表实测精度。",
    }
    return occupancy
