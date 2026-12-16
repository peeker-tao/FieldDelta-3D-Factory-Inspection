"""Two-period point cloud change inspection (baseline vs. rescan).

This module keeps the existing algorithm from ``scripts/compare_scene_changes.py``
(voxel sampling, bidirectional FLANN distance matching, 3D connected-component
region aggregation) and wraps it with the extra controls required for a real
factory change-inspection workflow:

- capture catalogue (station / capture id / time / source / cloud / photos /
  coordinate system / units / camera poses)
- pre-run validation (station, units, coordinate systems, common ROI coverage)
- fixed-reference registration checks and optional rigid refinement with
  residuals, excluding the expected-change region from the reference
- region ids, parameters, review status and visibility / occlusion flags
  (candidates with insufficient visibility stay "待复核")
- evidence images (same-view point cloud snapshots + capture photos)
- outputs compatible with the existing ``changes.ply`` / ``change_report.json``

No verdict about physical accuracy is fabricated here: synthetic captures are
explicitly flagged and no position error is reported unless an independent
ground truth is supplied.
"""

from __future__ import annotations

import json
import math
import os
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
CHANGES_DIR = DATA_DIR / "changes"
STATIONS_DIR = CHANGES_DIR / "stations"
UPLOADS_DIR = CHANGES_DIR / "uploads"
PHOTOS_DIR = CHANGES_DIR / "photos"
RUNS_DIR = CHANGES_DIR / "runs"
REGISTRY_PATH = CHANGES_DIR / "registry.json"
_REGISTRY_LOCK = threading.RLock()
EVIDENCE_ROOT = DATA_DIR / "evidence" / "changes"

ENGINE_VERSION = 1
DEFAULT_PARAMS: dict[str, Any] = {
    "voxel_mm": 20.0,
    "tolerance_mm": 60.0,
    "min_voxels": 8,
    "registration_mode": "pre_registered",
    "max_registration_p90_m": 0.05,
    "visibility_check": True,
}
PARAM_LIMITS = {
    "voxel_mm": (2.0, 500.0),
    "tolerance_mm": (5.0, 1000.0),
    "min_voxels": (1, 2000),
    "max_registration_p90_m": (0.005, 0.5),
}
REVIEW_STATUSES = ("待复核", "确认变化", "判为误报")
METRIC_UNITS = {"m", "meter", "meters", "metre", "metres", "米", "米制"}
EVIDENCE_MAX_POINTS = 160000
REGISTRATION_SAMPLE_LIMIT = 30000

COMPARISON_SYNTHETIC = "synthetic_shift_demo"
COMPARISON_SAME_PERIOD = "same_period_geometry"
COMPARISON_FIELD = "field_two_period"
PENDING_REAL_RESCAN_LABEL = "待补采真实复扫"


def _default_device_type(capture: dict[str, Any]) -> str:
    explicit = str(capture.get("device_type") or "").strip()
    if explicit:
        return explicit
    if capture.get("synthetic"):
        return "程序化合成点云（非实测设备）"
    dataset = str(capture.get("dataset") or "").upper()
    if "LIDAR" in dataset or "IRIS" in dataset:
        return "真实 LiDAR / VGGT 资产（设备类型待细化）"
    return "未注明"


def comparison_classification(
    baseline: dict[str, Any] | None,
    rescan: dict[str, Any] | None,
    station: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Classify a capture pair before showing any "real change" wording.

    - synthetic inputs -> 合成移位样例 (never called a real rescan)
    - two non-synthetic captures of the same station where the rescan is an
      independent field acquisition -> 现场双期比对
    - everything else (same-period LiDAR/VGGT, non-independent split) ->
      同一期几何对照
    """
    baseline = baseline or {}
    rescan = rescan or {}
    station = station or {}
    synthetic = bool(
        station.get("synthetic") or baseline.get("synthetic") or rescan.get("synthetic")
    )
    if synthetic:
        return {
            "kind": COMPARISON_SYNTHETIC,
            "label": "合成移位样例",
            "full_label": "合成移位样例（人为构造测试数据，非实测复扫）",
            "is_synthetic": True,
            "is_field_two_period": False,
            "is_same_period_comparison": False,
            "independent_rescan": False,
            "note": "合成移位样例：程序化生成的点云与照片，仅用于流程演示与阈值回归，不代表现场变化。",
        }
    same_station = bool(
        baseline.get("station_id")
        and baseline.get("station_id") == rescan.get("station_id")
        and (not station.get("id") or baseline.get("station_id") == station.get("id"))
    )
    rescan_independent = bool(rescan.get("independent_rescan"))
    baseline_acq = (
        baseline.get("acquisition_id")
        or baseline.get("same_period_group")
        or baseline.get("acquired_at")
    )
    rescan_acq = (
        rescan.get("acquisition_id")
        or rescan.get("same_period_group")
        or rescan.get("acquired_at")
    )
    different_acquisition = False
    if baseline_acq and rescan_acq:
        different_acquisition = str(baseline_acq) != str(rescan_acq)
    if baseline.get("acquisition_id") and rescan.get("acquisition_id"):
        different_acquisition = baseline.get("acquisition_id") != rescan.get(
            "acquisition_id"
        )
    if baseline.get("same_period_group") and baseline.get("same_period_group") == rescan.get("same_period_group"):
        different_acquisition = False
    if baseline.get("point_cloud") and rescan.get("point_cloud"):
        if str(baseline.get("point_cloud")) == str(rescan.get("point_cloud")):
            different_acquisition = False
    if same_station and rescan_independent and different_acquisition:
        return {
            "kind": COMPARISON_FIELD,
            "label": "现场双期比对",
            "full_label": "现场双期比对（同一工位两次真实独立采集）",
            "is_synthetic": False,
            "is_field_two_period": True,
            "is_same_period_comparison": False,
            "independent_rescan": True,
            "note": "两次输入为同一工位的真实独立采集；未提供独立现场测量时仅报告候选区域位置与系统估计位移。",
        }
    reasons = []
    if not same_station:
        reasons.append("两次采集不属于同一工位")
    if not rescan_independent:
        reasons.append("复扫期不是独立复扫采集")
    if not different_acquisition:
        reasons.append("两次输入来自同一采集批次、同一文件或缺少独立批次依据")
    return {
        "kind": COMPARISON_SAME_PERIOD,
        "label": "同一期几何对照",
        "full_label": "同一期几何对照（非现场双期变化验收）",
        "is_synthetic": False,
        "is_field_two_period": False,
        "is_same_period_comparison": True,
        "independent_rescan": False,
        "note": "同一期几何对照："
        + "、".join(reasons)
        + "；仅用于几何/重建对照，不能作为现场双期变化验收。",
    }


class ChangeValidationError(Exception):
    """Structured validation/processing failure with stage + concrete issues."""

    def __init__(
        self,
        stage: str,
        message: str,
        issues: list[dict[str, Any]] | None = None,
        code: str = "validation_error",
    ) -> None:
        super().__init__(message)
        self.stage = stage
        self.message = message
        self.issues = issues or [{"code": code, "message": message}]
        self.code = code

    def payload(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "code": self.code,
            "message": self.message,
            "issues": self.issues,
        }


ProgressCallback = Callable[[str, int, str], None]


# ---------------------------------------------------------------------------
# Algorithm reuse


def _compare_module():
    for path in (str(ROOT / "backend"), str(ROOT / "scripts")):
        if path not in sys.path:
            sys.path.insert(0, path)
    import compare_scene_changes as csc  # noqa: WPS433 (late import)
    from compare_reconstructions import load_ascii_ply  # noqa: WPS433

    return csc, load_ascii_ply


def load_ply(path: Path) -> tuple[np.ndarray, np.ndarray]:
    _, loader = _compare_module()
    points, colors = loader(path)
    points = np.asarray(points, dtype=np.float64)
    colors = np.asarray(colors, dtype=np.uint8)
    return points, colors


# ---------------------------------------------------------------------------
# Registry / catalogue


def ensure_dirs() -> None:
    for directory in (
        CHANGES_DIR,
        STATIONS_DIR,
        UPLOADS_DIR,
        PHOTOS_DIR,
        RUNS_DIR,
        EVIDENCE_ROOT,
    ):
        directory.mkdir(parents=True, exist_ok=True)


def load_registry() -> dict[str, Any]:
    with _REGISTRY_LOCK:
        ensure_dirs()
        if not REGISTRY_PATH.is_file():
            return {"generated_at": None, "note": "", "stations": [], "captures": []}
        payload = None
        for attempt in range(4):
            try:
                payload = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
                break
            except (OSError, ValueError):
                if attempt < 3:
                    time.sleep(0.03)
        if not isinstance(payload, dict):
            return {"generated_at": None, "note": "", "stations": [], "captures": []}
        payload.setdefault("stations", [])
        payload.setdefault("captures", [])
        return payload


def save_registry(registry: dict[str, Any]) -> None:
    with _REGISTRY_LOCK:
        ensure_dirs()
        text = json.dumps(registry, ensure_ascii=False, indent=2)
        temp_path = REGISTRY_PATH.with_name(
            f"{REGISTRY_PATH.name}.{os.getpid()}.{threading.get_ident()}.tmp"
        )
        temp_path.write_text(text, encoding="utf-8")
        for attempt in range(8):
            try:
                os.replace(temp_path, REGISTRY_PATH)
                return
            except PermissionError:
                if attempt < 7:
                    time.sleep(0.04)
                    continue
                REGISTRY_PATH.write_text(text, encoding="utf-8")
                temp_path.unlink(missing_ok=True)
                return


def _resolve_data_file(relative: str | Path, *, must_exist: bool = True) -> Path:
    candidate = Path(str(relative))
    if not candidate.is_absolute():
        candidate = (ROOT / candidate).resolve()
    else:
        candidate = candidate.resolve()
    if not candidate.is_relative_to(DATA_DIR.resolve()):
        raise ChangeValidationError(
            "资源校验", f"文件不在数据目录内：{relative}", code="path_outside_data"
        )
    if must_exist and not candidate.is_file():
        raise ChangeValidationError(
            "资源校验", f"文件不存在：{relative}", code="file_missing"
        )
    return candidate


def _relative(path: Path) -> str:
    resolved = path.resolve()
    if resolved.is_relative_to(ROOT.resolve()):
        return resolved.relative_to(ROOT.resolve()).as_posix()
    return str(resolved)


def _station_public(
    station: dict[str, Any], registry: dict[str, Any] | None = None
) -> dict[str, Any]:
    data = json.loads(json.dumps(station, ensure_ascii=False))
    data.setdefault("synthetic", False)
    data.setdefault("units", "m")
    source_registry = registry if registry is not None else load_registry()
    station_captures = [
        item
        for item in source_registry.get("captures", [])
        if item.get("station_id") == data.get("id")
    ]
    independent = [
        item
        for item in station_captures
        if not item.get("synthetic") and item.get("independent_rescan")
    ]
    data["capture_count"] = len(station_captures)
    data["independent_rescan_count"] = len(independent)
    real_pending = bool((not data.get("synthetic")) and len(independent) == 0)
    data["real_rescan_pending"] = real_pending
    if data.get("synthetic"):
        data["status_label"] = "合成移位样例（非实测复扫）"
        data["pending_rescan_text"] = "当前工位为合成移位样例，不代表真实复扫。"
    elif real_pending:
        data["status_label"] = PENDING_REAL_RESCAN_LABEL
        data["pending_rescan_text"] = (
            "待补采真实复扫：当前真实资产仅有单期（或同一期几何对照），缺少同一工位的真实独立复扫 T1/T2 采集。"
        )
    else:
        data["status_label"] = "已接入真实独立复扫"
        data["pending_rescan_text"] = ""
    data["formal_params"] = data.get("formal_params")
    data["threshold_calibration"] = data.get("threshold_calibration")
    return data


def _capture_public(
    capture: dict[str, Any], station: dict[str, Any] | None = None
) -> dict[str, Any]:
    data = json.loads(json.dumps(capture, ensure_ascii=False))
    path = None
    try:
        path = _resolve_data_file(data.get("point_cloud", ""), must_exist=False)
    except ChangeValidationError:
        path = None
    data["available"] = bool(path and path.is_file())
    photos = []
    for photo in data.get("photos") or []:
        try:
            photo_path = _resolve_data_file(photo, must_exist=False)
            photos.append(
                {
                    "path": _relative(photo_path),
                    "url": f"/{_relative(photo_path)}",
                    "available": photo_path.is_file(),
                }
            )
        except ChangeValidationError:
            continue
    data["photo_refs"] = photos
    data["cloud_url"] = f"/api/changes/captures/{data.get('id')}/cloud"
    data["station_synthetic"] = bool(
        (station or {}).get("synthetic", data.get("synthetic", False))
    )
    data["device_type"] = _default_device_type(capture)
    data["independent_rescan"] = bool(capture.get("independent_rescan", False))
    data["independent_rescan_label"] = (
        "是 · 独立复扫"
        if data["independent_rescan"]
        else (
            "否 · 合成移位样例"
            if capture.get("synthetic")
            else "否 · 同一期/非独立复扫"
        )
    )
    data["acquisition_id"] = capture.get("acquisition_id") or capture.get(
        "same_period_group"
    )
    data["route"] = str(capture.get("route") or "").strip() or None
    data["route_label"] = {
        "pre_registered_ply": "已配准米制 PLY（直接导入）",
        "lidar": "现场 LiDAR 采集",
        "photo_vggt": "手机/多视角照片 → 每期独立 VGGT → 固定控制点统一坐标与尺度",
        "synthetic": "合成测试数据（程序化生成，非实测复扫）",
    }.get(data["route"], data["route"])
    if not data["route"]:
        data["route_label"] = (
            "合成测试数据（程序化生成，非实测复扫）"
            if capture.get("synthetic")
            else "已配准米制 PLY（直接导入）"
        )
    data["standpoint"] = str(capture.get("standpoint") or "").strip() or None
    return data


def catalog() -> dict[str, Any]:
    registry = load_registry()
    stations = [
        _station_public(item, registry)
        for item in registry["stations"]
        if item.get("id")
    ]
    station_map = {item["id"]: item for item in stations}
    captures = []
    for item in registry["captures"]:
        if not item.get("id"):
            continue
        captures.append(_capture_public(item, station_map.get(item.get("station_id"))))
    return {
        "stations": stations,
        "captures": captures,
        "default_params": dict(DEFAULT_PARAMS),
        "review_statuses": list(REVIEW_STATUSES),
        "comparison_kinds": [
            {"kind": COMPARISON_SYNTHETIC, "label": "合成移位样例"},
            {"kind": COMPARISON_SAME_PERIOD, "label": "同一期几何对照"},
            {"kind": COMPARISON_FIELD, "label": "现场双期比对"},
        ],
        "pending_real_rescan_label": PENDING_REAL_RESCAN_LABEL,
        "engine_version": ENGINE_VERSION,
        "note": registry.get("note", ""),
    }


def get_station(station_id: str) -> dict[str, Any]:
    for station in load_registry()["stations"]:
        if station.get("id") == station_id:
            return station
    raise ChangeValidationError(
        "采集清单", f"工位不存在：{station_id}", code="station_not_found"
    )


def get_capture(capture_id: str) -> dict[str, Any]:
    for capture in load_registry()["captures"]:
        if capture.get("id") == capture_id:
            return capture
    raise ChangeValidationError(
        "采集清单", f"采集不存在：{capture_id}", code="capture_not_found"
    )


def _plausible_units(value: Any) -> bool:
    return str(value or "").strip().lower() in METRIC_UNITS


def _validate_capture_metadata(
    capture: dict[str, Any], label: str
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    if not capture.get("station_id"):
        issues.append({"code": "missing_station", "message": f"{label} 缺少工位 ID"})
    if not str(capture.get("point_cloud") or "").strip():
        issues.append(
            {"code": "missing_point_cloud", "message": f"{label} 缺少点云路径"}
        )
    else:
        try:
            path = _resolve_data_file(capture["point_cloud"], must_exist=False)
            if not path.is_file():
                issues.append(
                    {
                        "code": "point_cloud_missing_file",
                        "message": f"{label} 点云文件不存在：{capture['point_cloud']}（原始登记保留）",
                    }
                )
        except ChangeValidationError as exc:
            issues.append(
                {
                    "code": "point_cloud_outside_data",
                    "message": f"{label}：{exc.message}",
                }
            )
    if not str(capture.get("coordinate_system") or "").strip():
        issues.append(
            {"code": "missing_coordinate_system", "message": f"{label} 缺少坐标系说明"}
        )
    if not _plausible_units(capture.get("units")) and not capture.get(
        "allow_non_metric_evidence"
    ):
        issues.append(
            {
                "code": "units_not_metric",
                "message": f"{label} 单位不是米制（当前：{capture.get('units') or '缺失'}）；首版仅支持米制 PLY",
            }
        )
    if not str(capture.get("acquired_at") or "").strip():
        issues.append(
            {"code": "missing_acquired_at", "message": f"{label} 缺少采集时间"}
        )
    if not str(capture.get("source") or "").strip():
        issues.append({"code": "missing_source", "message": f"{label} 缺少数据来源"})
    if (
        capture.get("independent_rescan")
        and not str(capture.get("device_type") or "").strip()
    ):
        issues.append(
            {"code": "missing_device_type", "message": f"{label} 缺少采集设备类型"}
        )
    return issues


def _normalize_boxes(
    boxes: list[dict[str, Any]] | None, label: str
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for index, box in enumerate(boxes or []):
        candidate = (
            box.get("bounds")
            if isinstance(box, dict) and "bounds" in box and "min" not in box
            else box
        )
        if isinstance(candidate, dict):
            lo = candidate.get("min")
            hi = candidate.get("max")
        elif isinstance(candidate, (list, tuple)) and len(candidate) == 6:
            lo, hi = list(candidate[:3]), list(candidate[3:])
        else:
            raise ChangeValidationError(
                "采集清单",
                f"{label} 第 {index + 1} 个区域格式无效（需要 min/max 或 6 个数）",
                code="invalid_roi",
            )
        if (
            not isinstance(lo, (list, tuple))
            or not isinstance(hi, (list, tuple))
            or len(lo) < 3
            or len(hi) < 3
        ):
            raise ChangeValidationError(
                "采集清单",
                f"{label} 第 {index + 1} 个区域边界不完整",
                code="invalid_roi",
            )
        try:
            lo_f = [float(value) for value in lo[:3]]
            hi_f = [float(value) for value in hi[:3]]
        except (TypeError, ValueError):
            raise ChangeValidationError(
                "采集清单",
                f"{label} 第 {index + 1} 个区域边界不是数字",
                code="invalid_roi",
            )
        if not all(math.isfinite(value) for value in lo_f + hi_f) or not all(
            hi_v > lo_v for lo_v, hi_v in zip(lo_f, hi_f)
        ):
            raise ChangeValidationError(
                "采集清单",
                f"{label} 第 {index + 1} 个区域需满足 max > min",
                code="invalid_roi",
            )
        normalized.append(
            {
                "name": str(
                    (box.get("name") if isinstance(box, dict) else None)
                    or f"{label} {index + 1}"
                ),
                "min": lo_f,
                "max": hi_f,
            }
        )
    return normalized


def _normalize_roi(roi: Any, label: str = "共同可观测 ROI") -> list[float]:
    if isinstance(roi, dict):
        roi = list(roi.get("min", [])) + list(roi.get("max", []))
    if not isinstance(roi, (list, tuple)) or len(roi) != 6:
        raise ChangeValidationError(
            "范围校验",
            f"{label} 需要 6 个数：xmin ymin zmin xmax ymax zmax",
            code="invalid_roi",
        )
    try:
        values = [float(value) for value in roi]
    except (TypeError, ValueError):
        raise ChangeValidationError(
            "范围校验", f"{label} 包含非数字值", code="invalid_roi"
        )
    if not all(math.isfinite(value) for value in values):
        raise ChangeValidationError(
            "范围校验", f"{label} 包含无效数值", code="invalid_roi"
        )
    if not all(values[i + 3] > values[i] for i in range(3)):
        raise ChangeValidationError(
            "范围校验",
            f"{label} 需满足 xmax>xmin、ymax>ymin、zmax>zmin",
            code="invalid_roi",
        )
    return values


def _merge_params(station: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    params = dict(DEFAULT_PARAMS)
    params.update(station.get("default_params") or {})
    for key in ("voxel_mm", "tolerance_mm", "min_voxels", "max_registration_p90_m"):
        if payload.get(key) is not None:
            params[key] = payload[key]
    if payload.get("registration_mode"):
        params["registration_mode"] = str(payload["registration_mode"])
    if payload.get("visibility_check") is not None:
        params["visibility_check"] = bool(payload["visibility_check"])
    if params["registration_mode"] not in ("pre_registered", "refine"):
        raise ChangeValidationError(
            "参数校验", "配准模式仅支持 pre_registered 或 refine", code="invalid_params"
        )
    for key, (minimum, maximum) in PARAM_LIMITS.items():
        value = float(params[key])
        if not math.isfinite(value) or value < minimum or value > maximum:
            raise ChangeValidationError(
                "参数校验",
                f"参数 {key} 超出范围（{minimum} ~ {maximum}）",
                code="invalid_params",
            )
        params[key] = int(round(value)) if key == "min_voxels" else value
    if not (0 < params["voxel_mm"] <= params["tolerance_mm"]):
        raise ChangeValidationError(
            "参数校验", "参数需满足 0 < 体素大小 <= 距离容差", code="invalid_params"
        )
    return params


def _transform_matrix(transform: Any) -> tuple[np.ndarray, str]:
    if not transform:
        return np.eye(4), "identity"
    if not isinstance(transform, dict):
        raise ChangeValidationError(
            "配准校验", "坐标变换格式无效", code="invalid_transform"
        )
    kind = str(transform.get("type") or "identity")
    if kind == "identity" or (
        transform.get("matrix") is None and transform.get("rotation") is None
    ):
        return np.eye(4), "identity"
    if transform.get("matrix") is not None:
        matrix = np.asarray(transform["matrix"], dtype=np.float64)
        if matrix.shape != (4, 4) or not np.all(np.isfinite(matrix)):
            raise ChangeValidationError(
                "配准校验", "4×4 变换矩阵无效", code="invalid_transform"
            )
        return matrix, kind
    rotation = np.asarray(transform.get("rotation", np.eye(3)), dtype=np.float64)
    translation = np.asarray(
        transform.get("translation", [0.0, 0.0, 0.0]), dtype=np.float64
    ).reshape(3)
    scale = float(transform.get("scale", 1.0))
    if rotation.shape != (3, 3) or not math.isfinite(scale) or scale <= 0:
        raise ChangeValidationError(
            "配准校验", "旋转/尺度参数无效", code="invalid_transform"
        )
    matrix = np.eye(4)
    matrix[:3, :3] = scale * rotation
    matrix[:3, 3] = translation
    return matrix, kind


def _apply_matrix(points: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    if np.allclose(matrix, np.eye(4)):
        return points
    return points @ matrix[:3, :3].T + matrix[:3, 3]


def build_resolved_config(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate catalogue metadata / ROI / params and resolve defaults.

    Raises ``ChangeValidationError`` listing every concrete missing item so the
    UI can show exactly what is missing while the raw data stays untouched.
    """
    issues: list[dict[str, Any]] = []
    station_id = payload.get("station_id")
    baseline_id = payload.get("baseline_capture_id")
    rescan_id = payload.get("rescan_capture_id")
    if not baseline_id:
        issues.append(
            {"code": "missing_baseline", "message": "尚未选择基准期（T0）采集"}
        )
    if not rescan_id:
        issues.append({"code": "missing_rescan", "message": "尚未选择复扫期采集"})
    if baseline_id and rescan_id and baseline_id == rescan_id:
        issues.append(
            {"code": "same_capture", "message": "基准期与复扫期不能选择同一次采集"}
        )
    if issues:
        raise ChangeValidationError(
            "采集清单", "采集选择不完整", issues, code="missing_capture"
        )

    baseline = get_capture(str(baseline_id))
    rescan = get_capture(str(rescan_id))
    station_id = station_id or baseline.get("station_id")
    if station_id != baseline.get("station_id") or station_id != rescan.get(
        "station_id"
    ):
        issues.append(
            {
                "code": "station_mismatch",
                "message": "两期采集不属于同一工位（基准期：{} / 复扫期：{}）".format(
                    baseline.get("station_id"), rescan.get("station_id")
                ),
            }
        )
    station = get_station(str(station_id)) if not issues else None
    issues.extend(_validate_capture_metadata(baseline, "基准期"))
    issues.extend(_validate_capture_metadata(rescan, "复扫期"))
    # Independent rescans must never reuse the baseline file or the same acquisition batch.
    if rescan.get("independent_rescan") and not rescan.get("synthetic"):
        base_cloud = str(baseline.get("point_cloud") or "").strip()
        rescan_cloud = str(rescan.get("point_cloud") or "").strip()
        if base_cloud and rescan_cloud and base_cloud == rescan_cloud:
            issues.append(
                {
                    "code": "duplicate_rescan_source",
                    "message": "独立复扫不能复用基准期同一份点云文件，请提供真实独立采集的数据。",
                }
            )
        base_acq = (
            baseline.get("acquisition_id")
            or baseline.get("same_period_group")
            or baseline.get("acquired_at")
        )
        rescan_acq = (
            rescan.get("acquisition_id")
            or rescan.get("same_period_group")
            or rescan.get("acquired_at")
        )
        if base_acq and rescan_acq and str(base_acq) == str(rescan_acq):
            issues.append(
                {
                    "code": "not_independent_rescan",
                    "message": "复扫期标为独立复扫，但其采集批次/时间与基准期相同；不能当作现场双期比对。",
                }
            )
    if station is not None and not _plausible_units(station.get("units")):
        issues.append(
            {"code": "station_units_not_metric", "message": "工位单位不是米制"}
        )

    baseline_frame = str(baseline.get("coordinate_system") or "").strip()
    rescan_frame = str(rescan.get("coordinate_system") or "").strip()
    station_frame = str((station or {}).get("coordinate_system") or "").strip()
    if baseline_frame and rescan_frame and baseline_frame != rescan_frame:
        base_has_transform = bool(
            payload.get("baseline_transform") or baseline.get("transform")
        )
        rescan_has_transform = bool(
            payload.get("rescan_transform") or rescan.get("transform")
        )
        if not (base_has_transform and rescan_has_transform):
            issues.append(
                {
                    "code": "coordinate_frame_mismatch",
                    "message": "两期坐标系不一致且缺少其中一期的配准变换，请先完成坐标对齐",
                }
            )
    if issues:
        raise ChangeValidationError(
            "采集清单", "采集信息缺失或不一致", issues, code="invalid_capture_metadata"
        )

    assert station is not None
    params = _merge_params(station, payload)
    common_roi = _normalize_roi(
        payload.get("common_roi") or station.get("common_roi"), "共同可观测 ROI"
    )
    reference_source = payload.get("registration_reference_rois")
    if reference_source is None:
        reference_source = station.get("registration_reference_rois")
    reference_rois = _normalize_boxes(reference_source, "配准固定参考区")
    if not reference_rois:
        issues.append(
            {
                "code": "missing_registration_reference",
                "message": "缺少配准固定参考区（墙面/地面/固定支架或控制点）",
            }
        )
    exclude_source = payload.get("exclude_rois")
    if exclude_source is None:
        exclude_source = station.get("exclude_rois")
    exclude_rois = _normalize_boxes(exclude_source or [], "配准排除区")
    occluded_rois = list(rescan.get("occluded_rois") or [])
    occluded_rois.extend(payload.get("occluded_rois") or [])
    occluded_boxes: list[dict[str, Any]] = []
    for index, item in enumerate(occluded_rois):
        bounds = item.get("bounds") if isinstance(item, dict) else item
        if isinstance(bounds, (list, tuple)) and len(bounds) == 6:
            lo_b, hi_b = list(bounds[:3]), list(bounds[3:])
        elif isinstance(bounds, dict):
            lo_b, hi_b = bounds.get("min"), bounds.get("max")
        else:
            continue
        normalized = _normalize_boxes(
            [
                {
                    "name": (item.get("name") if isinstance(item, dict) else None)
                    or f"遮挡/盲区 {index + 1}",
                    "min": lo_b,
                    "max": hi_b,
                }
            ],
            "遮挡区",
        )
        occluded_boxes.extend(normalized)
    if issues:
        raise ChangeValidationError(
            "采集清单", "采集信息缺失或不一致", issues, code="invalid_capture_metadata"
        )

    baseline_transform = payload.get("baseline_transform") or baseline.get("transform")
    rescan_transform = payload.get("rescan_transform") or rescan.get("transform")
    baseline_matrix, _ = _transform_matrix(baseline_transform)
    rescan_matrix, _ = _transform_matrix(rescan_transform)
    return {
        "station": _station_public(station),
        "baseline": baseline,
        "rescan": rescan,
        "params": params,
        "common_roi": common_roi,
        "reference_rois": reference_rois,
        "exclude_rois": exclude_rois,
        "occluded_rois": occluded_boxes,
        "baseline_transform": baseline_transform,
        "rescan_transform": rescan_transform,
        "baseline_matrix": baseline_matrix,
        "rescan_matrix": rescan_matrix,
        "station_frame": station_frame,
        "comparison": comparison_classification(baseline, rescan, station),
        "occupancy_mode": bool(payload.get("occupancy_mode")),
        "occupancy": (
            payload.get("occupancy_snapshot")
            if isinstance(payload.get("occupancy_snapshot"), dict)
            else None
        ),
        "label": payload.get("label")
        or f"{baseline.get('label') or baseline_id} → {rescan.get('label') or rescan_id}",
    }


# ---------------------------------------------------------------------------
# Point masks, ICP registration, visibility


def _mask_boxes(
    points: np.ndarray,
    boxes: list[dict[str, Any]],
    *,
    exclude: list[dict[str, Any]] | None = None,
) -> np.ndarray:
    if not len(points):
        return np.zeros(0, dtype=bool)
    mask = np.zeros(len(points), dtype=bool)
    for box in boxes:
        lo = np.asarray(box["min"], dtype=np.float64)
        hi = np.asarray(box["max"], dtype=np.float64)
        mask |= ((points >= lo) & (points <= hi)).all(axis=1)
    for box in exclude or []:
        lo = np.asarray(box["min"], dtype=np.float64)
        hi = np.asarray(box["max"], dtype=np.float64)
        mask &= ~((points >= lo) & (points <= hi)).all(axis=1)
    return mask


def _box_overlap(a: dict[str, Any], b: dict[str, Any], margin: float = 0.0) -> bool:
    a_min = a.get("min", a.get("min_m"))
    a_max = a.get("max", a.get("max_m"))
    b_min = b.get("min", b.get("min_m"))
    b_max = b.get("max", b.get("max_m"))
    if a_min is None or a_max is None or b_min is None or b_max is None:
        return False
    for index in range(3):
        if (
            a_max[index] + margin <= b_min[index]
            or b_max[index] + margin <= a_min[index]
        ):
            return False
    return True


def _subsample(points: np.ndarray, limit: int, seed: int = 20261215) -> np.ndarray:
    if len(points) <= limit:
        return points
    rng = np.random.default_rng(seed)
    return points[rng.choice(len(points), limit, replace=False)]


def _nearest_distances(
    source: np.ndarray, reference: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    if not len(source) or not len(reference):
        return np.zeros(0, dtype=np.float32), np.zeros(0, dtype=np.int64)
    index = cv2.flann_Index(
        np.ascontiguousarray(reference, dtype=np.float32), {"algorithm": 1, "trees": 1}
    )
    indices, squared = index.knnSearch(
        np.ascontiguousarray(source, dtype=np.float32), 1, params={"checks": -1}
    )
    return np.sqrt(np.maximum(squared[:, 0], 0.0)), indices[:, 0]


def _residual_stats(
    distances: np.ndarray, inlier_threshold: float = 0.05
) -> dict[str, Any]:
    if not len(distances):
        return {
            "median_m": None,
            "p90_m": None,
            "rmse_m": None,
            "max_m": None,
            "inlier_ratio": None,
            "inlier_threshold_m": inlier_threshold,
            "points": 0,
        }
    distances = np.asarray(distances, dtype=np.float64)
    return {
        "median_m": round(float(np.median(distances)), 5),
        "p90_m": round(float(np.percentile(distances, 90)), 5),
        "rmse_m": round(float(np.sqrt(np.mean(distances * distances))), 5),
        "max_m": round(float(np.max(distances)), 5),
        "inlier_ratio": round(float((distances <= inlier_threshold).mean()), 4),
        "inlier_threshold_m": inlier_threshold,
        "points": int(len(distances)),
    }


def _rigid_fit(source: np.ndarray, target: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    src = np.asarray(source, dtype=np.float64)
    tgt = np.asarray(target, dtype=np.float64)
    mu_s, mu_t = src.mean(axis=0), tgt.mean(axis=0)
    xs, xt = src - mu_s, tgt - mu_t
    covariance = xs.T @ xt
    u, _, vt = np.linalg.svd(covariance)
    d = np.sign(np.linalg.det(vt.T @ u.T)) or 1.0
    rotation = vt.T @ np.diag([1.0, 1.0, d]) @ u.T
    translation = mu_t - rotation @ mu_s
    return rotation, translation


def _as_xyz(points: np.ndarray) -> np.ndarray:
    return (
        np.ascontiguousarray(points, dtype=np.float32)
        if len(points)
        else np.zeros((0, 3), dtype=np.float32)
    )


def _estimate_normals(points: np.ndarray, neighbors: int = 12) -> np.ndarray:
    if len(points) < neighbors:
        return np.tile(np.array([[0.0, 1.0, 0.0]]), (len(points), 1))
    index = cv2.flann_Index(
        np.ascontiguousarray(points, dtype=np.float32), {"algorithm": 1, "trees": 1}
    )
    knn, _ = index.knnSearch(
        np.ascontiguousarray(points, dtype=np.float32), neighbors, params={"checks": -1}
    )
    cloud = np.asarray(points, dtype=np.float64)
    patches = cloud[knn]
    centered = patches - patches.mean(axis=1, keepdims=True)
    covariance = np.einsum("nki,nkj->nij", centered, centered)
    _, vectors = np.linalg.eigh(covariance)
    normals = vectors[:, :, 0]
    norms = np.linalg.norm(normals, axis=1, keepdims=True)
    norms[norms < 1e-9] = 1.0
    return normals / norms


def _refine_rigid(
    rescan_points: np.ndarray,
    base_points: np.ndarray,
    reference_rois: list[dict[str, Any]],
    exclude_rois: list[dict[str, Any]],
    *,
    max_iterations: int = 25,
    inlier_percentile: float = 85.0,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Point-to-plane ICP on fixed reference regions (change area excluded)."""
    base_ref = _as_xyz(
        base_points[_mask_boxes(base_points, reference_rois, exclude=exclude_rois)]
    )
    rescan_ref = _as_xyz(
        rescan_points[_mask_boxes(rescan_points, reference_rois, exclude=exclude_rois)]
    )
    if len(base_ref) < 100 or len(rescan_ref) < 100:
        return np.eye(4), {
            "iterations": 0,
            "converged": False,
            "inliers": 0,
            "method": "point_to_plane",
        }
    base_sample = _subsample(base_ref, REGISTRATION_SAMPLE_LIMIT)
    rescan_sample = _subsample(rescan_ref, REGISTRATION_SAMPLE_LIMIT)
    normals = _estimate_normals(base_sample)
    matrix = np.eye(4)
    iterations = 0
    converged = False
    inliers = 0
    for iteration in range(max_iterations):
        iterations = iteration + 1
        current = _apply_matrix(rescan_sample.astype(np.float64), matrix)
        distances, indices = _nearest_distances(current, base_sample)
        target = base_sample[indices].astype(np.float64)
        normal = normals[indices].astype(np.float64)
        residuals = ((current - target) * normal).sum(axis=1)
        cutoff = float(np.percentile(np.abs(residuals), inlier_percentile))
        keep = np.abs(residuals) <= max(cutoff, 1e-6)
        inliers = int(keep.sum())
        if inliers < 50:
            break
        design = np.hstack([np.cross(current[keep], normal[keep]), normal[keep]])
        solution, *_ = np.linalg.lstsq(design, -residuals[keep], rcond=None)
        omega = solution[:3]
        translation = solution[3:]
        angle = float(np.linalg.norm(omega))
        if angle < 1e-12:
            rotation = np.eye(3)
        else:
            axis = omega / angle
            skew = np.array(
                [
                    [0.0, -axis[2], axis[1]],
                    [axis[2], 0.0, -axis[0]],
                    [-axis[1], axis[0], 0.0],
                ]
            )
            rotation = (
                np.eye(3)
                + math.sin(angle) * skew
                + (1.0 - math.cos(angle)) * (skew @ skew)
            )
        step = np.eye(4)
        step[:3, :3] = rotation
        step[:3, 3] = translation
        matrix = step @ matrix
        if angle < 0.0002 and float(np.linalg.norm(translation)) < 0.0002:
            converged = True
            break
    return matrix, {
        "iterations": iterations,
        "converged": converged,
        "inliers": inliers,
        "method": "point_to_plane",
    }


def compute_registration(
    base_points: np.ndarray,
    rescan_points: np.ndarray,
    reference_rois: list[dict[str, Any]],
    exclude_rois: list[dict[str, Any]],
    *,
    mode: str,
    max_p90_m: float,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Return (rescan->baseline matrix, registration report)."""
    overlaps = []
    for ref in reference_rois:
        for excluded in exclude_rois:
            if _box_overlap(ref, excluded):
                overlaps.append(
                    f"{ref['name']} 与 {excluded['name']} 重叠部分已剔除出配准参考"
                )
                break
    base_ref = base_points[
        _mask_boxes(base_points, reference_rois, exclude=exclude_rois)
    ]
    rescan_ref = rescan_points[
        _mask_boxes(rescan_points, reference_rois, exclude=exclude_rois)
    ]
    coverage = []
    for ref in reference_rois:
        ref_only = [ref]
        base_count = int(_mask_boxes(base_points, ref_only, exclude=exclude_rois).sum())
        rescan_count = int(
            _mask_boxes(rescan_points, ref_only, exclude=exclude_rois).sum()
        )
        coverage.append(
            {
                "name": ref["name"],
                "baseline_points": base_count,
                "rescan_points": rescan_count,
            }
        )
    if len(base_ref) < 100 or len(rescan_ref) < 100:
        raise ChangeValidationError(
            "配准校验",
            "固定参考区点数不足，无法验证配准（请检查参考区/排除区设置）",
            [
                {
                    "code": "registration_reference_too_small",
                    "message": f"固定参考区有效点：基准期 {len(base_ref)}，复扫期 {len(rescan_ref)}（各需 ≥ 100 点）",
                    "coverage": coverage,
                }
            ],
            code="registration_reference_too_small",
        )
    if mode == "refine":
        matrix, icp_info = _refine_rigid(
            rescan_points, base_points, reference_rois, exclude_rois
        )
        aligned = _apply_matrix(rescan_points, matrix)
    else:
        matrix = np.eye(4)
        icp_info = {"iterations": 0, "converged": True, "inliers": int(len(rescan_ref))}
        aligned = rescan_points
    base_ref_sample = _subsample(base_ref, REGISTRATION_SAMPLE_LIMIT)
    aligned_ref_sample = _subsample(
        aligned[_mask_boxes(aligned, reference_rois, exclude=exclude_rois)],
        REGISTRATION_SAMPLE_LIMIT,
    )
    distances, _ = _nearest_distances(aligned_ref_sample, base_ref_sample)
    residuals = _residual_stats(distances)
    p90 = residuals["p90_m"]
    quality = "ok" if p90 is not None and p90 <= max_p90_m else "review_required"
    notes = []
    if quality != "ok":
        notes.append(
            f"配准质量不足：固定参考区残差 P90={p90:.4f} m > 阈值 {max_p90_m:.3f} m，候选区域需人工复核，避免把整片设备边缘当成变化。"
            if p90 is not None
            else "配准质量不足：无法计算固定参考区残差，候选区域需人工复核。"
        )
    if overlaps:
        notes.extend(overlaps)
    if mode == "pre_registered":
        notes.append(
            "输入为预配准米制点云：配准变换为单位矩阵，同时计算固定参考区残差用于质量检查。"
        )
    else:
        notes.append(
            "已使用固定参考区做刚性精修（变化工具箱区域已从配准参考中排除），并保存变换矩阵与残差。"
        )
    report = {
        "mode": mode,
        "transform": {
            "rotation": np.round(matrix[:3, :3], 6).tolist(),
            "translation": np.round(matrix[:3, 3], 6).tolist(),
            "scale": 1.0,
            "matrix": np.round(matrix, 6).tolist(),
        },
        "reference_rois": reference_rois,
        "excluded_rois": exclude_rois,
        "reference_coverage": coverage,
        "points_used": {"baseline": int(len(base_ref)), "rescan": int(len(rescan_ref))},
        "residuals": residuals,
        "quality": quality,
        "quality_threshold_p90_m": max_p90_m,
        "icp": icp_info,
        "note": "；".join(notes),
    }
    return matrix, report


def camera_visible(
    point: np.ndarray, camera: dict[str, Any], margin: float = 0.0
) -> bool:
    """Check whether a station-frame point projects inside a camera frustum."""
    point = np.asarray(point, dtype=np.float64)[:3]
    if isinstance(camera.get("intrinsics"), list) and isinstance(
        camera.get("extrinsics_camera_from_world"), list
    ):
        intrinsics = np.asarray(camera["intrinsics"], dtype=np.float64)
        extrinsics = np.asarray(
            camera["extrinsics_camera_from_world"], dtype=np.float64
        )
        camera_point = extrinsics[:3, :3] @ point + extrinsics[:3, 3]
        if camera_point[2] <= 0.05:
            return False
        pixel = intrinsics @ camera_point
        u, v = pixel[0] / pixel[2], pixel[1] / pixel[2]
        width = float(camera.get("width") or 1280)
        height = float(camera.get("height") or 960)
        return (-margin * width <= u <= width * (1 + margin)) and (
            -margin * height <= v <= height * (1 + margin)
        )
    position = camera.get("position")
    look_at = camera.get("look_at") or camera.get("target")
    if not isinstance(position, (list, tuple)) or not isinstance(
        look_at, (list, tuple)
    ):
        return False
    eye = np.asarray(position, dtype=np.float64)[:3]
    target = np.asarray(look_at, dtype=np.float64)[:3]
    forward = target - eye
    norm = np.linalg.norm(forward)
    if norm < 1e-9:
        return False
    forward /= norm
    world_up = np.asarray(camera.get("up") or [0.0, 1.0, 0.0], dtype=np.float64)
    right = np.cross(forward, world_up)
    right_norm = np.linalg.norm(right)
    if right_norm < 1e-9:
        right = np.array([1.0, 0.0, 0.0])
    else:
        right /= right_norm
    up = np.cross(right, forward)
    relative = point - eye
    depth = float(relative @ forward)
    if depth <= 0.05:
        return False
    width = float(camera.get("width") or 1280)
    height = float(camera.get("height") or 960)
    hfov = math.radians(float(camera.get("hfov_deg") or 70.0))
    fx = (width / 2) / math.tan(hfov / 2)
    u = width / 2 + fx * float(relative @ right) / depth
    v = height / 2 - fx * float(relative @ up) / depth
    return (-margin * width <= u <= width * (1 + margin)) and (
        -margin * height <= v <= height * (1 + margin)
    )


def _region_sample_points(region: dict[str, Any]) -> np.ndarray:
    lo = np.asarray(region["min_m"], dtype=np.float64)
    hi = np.asarray(region["max_m"], dtype=np.float64)
    center = (lo + hi) / 2
    corners = np.array(
        [
            [x, y, z]
            for x in (lo[0], hi[0])
            for y in (lo[1], hi[1])
            for z in (lo[2], hi[2])
        ]
    )
    return np.vstack([center[None, :], corners])


def _camera_set_sees(points: np.ndarray, cameras: list[dict[str, Any]]) -> bool | None:
    if not cameras:
        return None
    return bool(
        any(camera_visible(point, camera) for camera in cameras for point in points)
    )


def check_region_visibility(
    region: dict[str, Any],
    baseline: dict[str, Any],
    rescan: dict[str, Any],
    occluded_rois: list[dict[str, Any]],
    *,
    enabled: bool,
    registration: dict[str, Any],
) -> dict[str, Any]:
    reasons: list[str] = []
    samples = _region_sample_points(region)
    baseline_cameras = baseline.get("camera_poses") or []
    rescan_cameras = rescan.get("camera_poses") or []
    baseline_visible = _camera_set_sees(samples, baseline_cameras)
    rescan_visible = _camera_set_sees(samples, rescan_cameras)
    method_parts = []
    status = "visible"
    occluded_names = [box["name"] for box in occluded_rois if _box_overlap(region, box)]
    if not enabled:
        method_parts.append("人工共同可观测 ROI（未启用可见性检查）")
    else:
        if baseline_cameras or rescan_cameras:
            method_parts.append("相机位姿/视野投影")
        else:
            method_parts.append("人工共同可观测 ROI（两期均无相机位姿）")
        if occluded_rois:
            method_parts.append("遮挡/盲区范围")
        if occluded_names:
            status = "occluded"
            reasons.append(
                f"候选区域落入遮挡/不可观测范围（{'、'.join(occluded_names)}），可见性证据不足"
            )
        if region["kind"] == "added":
            if baseline_visible is False:
                status = "insufficient"
                reasons.append(
                    "基准期相机视野未覆盖该区域，无法排除基准期盲区（仅复扫期可见）"
                )
            if rescan_visible is False:
                status = "insufficient"
                reasons.append("复扫期相机视野未覆盖该区域，新增候选缺少观测依据")
        else:
            if rescan_visible is False:
                status = "insufficient"
                reasons.append(
                    "复扫期相机视野未覆盖该区域，消失候选可能来自遮挡或未观测"
                )
            if baseline_visible is False:
                status = "insufficient"
                reasons.append("基准期相机视野未覆盖该区域，消失候选缺少基准观测依据")
    pending = bool(reasons)
    if registration.get("quality") != "ok":
        pending = True
        reasons.append(
            "配准质量不足（固定参考区残差 P90={} m > {} m），候选区域需人工复核".format(
                registration.get("residuals", {}).get("p90_m"),
                registration.get("quality_threshold_p90_m"),
            )
        )
    return {
        "status": "occluded" if occluded_names else status,
        "pending_review": pending,
        "reasons": reasons,
        "baseline_visible": baseline_visible,
        "rescan_visible": rescan_visible,
        "method": "+".join(method_parts),
        "occluded_rois": occluded_names,
    }


# ---------------------------------------------------------------------------
# Evidence rendering


def _default_camera(points: np.ndarray, roi: list[float]) -> dict[str, Any]:
    lo = np.asarray(roi[:3], dtype=np.float64)
    hi = np.asarray(roi[3:], dtype=np.float64)
    center = (lo + hi) / 2
    radius = float(np.linalg.norm(hi - lo)) / 2 or 1.0
    return {
        "position": (
            center + np.array([radius * 1.25, radius * 0.95, radius * 1.65])
        ).tolist(),
        "look_at": center.tolist(),
        "hfov_deg": 62.0,
        "width": 960,
        "height": 720,
        "detail": "自动证据视角（按比较范围包围盒生成）",
    }


def _camera_basis(
    camera: dict[str, Any],
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, float]:
    eye = np.asarray(camera["position"], dtype=np.float64)[:3]
    target = np.asarray(
        camera.get("look_at") or camera.get("target"), dtype=np.float64
    )[:3]
    forward = target - eye
    forward /= max(np.linalg.norm(forward), 1e-9)
    world_up = np.asarray(camera.get("up") or [0.0, 1.0, 0.0], dtype=np.float64)
    right = np.cross(forward, world_up)
    right /= max(np.linalg.norm(right), 1e-9)
    up = np.cross(right, forward)
    width = 960.0
    fx = (width / 2) / math.tan(math.radians(float(camera.get("hfov_deg") or 70.0)) / 2)
    return eye, forward, right, up, fx


def _project_points(
    points: np.ndarray, camera: dict[str, Any], width: int, height: int
):
    eye, forward, right, up, fx = _camera_basis(camera)
    relative = points - eye
    depth = relative @ forward
    x_cam = relative @ right
    y_cam = relative @ up
    valid = depth > 0.08
    with np.errstate(divide="ignore", invalid="ignore"):
        u = width / 2 + fx * x_cam / depth
        v = height / 2 - fx * y_cam / depth
    valid &= (
        np.isfinite(u)
        & np.isfinite(v)
        & (u > -width)
        & (u < width * 2)
        & (v > -height)
        & (v < height * 2)
    )
    return u, v, depth, valid


def _draw_points(
    image: np.ndarray,
    points: np.ndarray,
    colors: np.ndarray,
    camera: dict[str, Any],
    *,
    alpha: float = 1.0,
    radius: int = 1,
    override: tuple[int, int, int] | None = None,
) -> None:
    height, width = image.shape[:2]
    if not len(points):
        return
    if len(points) > EVIDENCE_MAX_POINTS:
        keep = np.random.default_rng(7).choice(
            len(points), EVIDENCE_MAX_POINTS, replace=False
        )
        points = points[keep]
        colors = colors[keep]
    u, v, depth, valid = _project_points(
        points.astype(np.float64), camera, width, height
    )
    if not np.any(valid):
        return
    u, v, depth = u[valid], v[valid], depth[valid]
    cols = colors[valid][:, ::-1].astype(np.float64)
    if override is not None:
        cols[:] = np.asarray(override, dtype=np.float64)[::-1]
    shade = np.clip(1.2 - depth * 0.14, 0.4, 1.12)[:, None]
    cols = np.clip(cols * shade, 0, 255).astype(np.uint8)
    if alpha < 1.0:
        cols = (cols.astype(np.float64) * alpha + 12 * (1 - alpha)).astype(np.uint8)
    order = np.argsort(-depth)
    px = np.round(u[order]).astype(np.int64)
    py = np.round(v[order]).astype(np.int64)
    cols = cols[order]
    span = max(0, radius)
    for dx in range(span + 1):
        for dy in range(span + 1):
            xx = px + dx
            yy = py + dy
            inside = (xx >= 0) & (xx < width) & (yy >= 0) & (yy < height)
            image[yy[inside], xx[inside]] = cols[inside]


def _draw_bbox(
    image: np.ndarray,
    bbox_min: list[float],
    bbox_max: list[float],
    camera: dict[str, Any],
    color: tuple[int, int, int],
    label: str,
) -> None:
    height, width = image.shape[:2]
    corners = _region_sample_points({"min_m": bbox_min, "max_m": bbox_max})
    u, v, depth, valid = _project_points(corners, camera, width, height)
    if valid.sum() >= 4:
        pts2d = np.stack([u[valid], v[valid]], axis=1).astype(np.int32)
        hull = cv2.convexHull(pts2d)
        cv2.polylines(image, [hull], True, color[::-1], 2, cv2.LINE_AA)
        anchor = pts2d[np.argmin(pts2d[:, 1])]
        cv2.putText(
            image,
            label,
            (int(max(8, min(width - 260, anchor[0]))), int(max(92, anchor[1] - 8))),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            color[::-1],
            2,
            cv2.LINE_AA,
        )


def render_evidence_image(
    path: Path,
    layers: list[dict[str, Any]],
    camera: dict[str, Any],
    *,
    title: str,
    subtitle: str,
    highlight: dict[str, Any] | None = None,
    highlight_points: np.ndarray | None = None,
    highlight_color: tuple[int, int, int] = (255, 118, 88),
    watermark: str | None = None,
) -> None:
    width, height = 960, 720
    image = np.zeros((height, width, 3), dtype=np.uint8)
    image[:] = (18, 24, 32)
    for layer in layers:
        _draw_points(
            image,
            layer["points"],
            layer["colors"],
            camera,
            alpha=float(layer.get("alpha", 1.0)),
            radius=int(layer.get("radius", 1)),
            override=layer.get("override"),
        )
    if highlight_points is not None and len(highlight_points):
        _draw_points(
            image,
            highlight_points,
            np.full((len(highlight_points), 3), 255, dtype=np.uint8),
            camera,
            override=highlight_color,
            radius=1,
        )
    if highlight is not None:
        _draw_bbox(
            image,
            highlight["min_m"],
            highlight["max_m"],
            camera,
            highlight_color,
            f"{highlight.get('id', '')} {highlight.get('label', '')}",
        )
    cv2.rectangle(image, (0, 0), (width, 64), (8, 16, 24), -1)
    cv2.putText(
        image,
        title,
        (14, 26),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.62,
        (235, 243, 245),
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        image,
        subtitle[:110],
        (14, 50),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.45,
        (130, 205, 190),
        1,
        cv2.LINE_AA,
    )
    if watermark:
        cv2.putText(
            image,
            watermark,
            (width - 470, height - 16),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (86, 198, 255),
            1,
            cv2.LINE_AA,
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), image, [cv2.IMWRITE_PNG_COMPRESSION, 5])


# ---------------------------------------------------------------------------
# Precheck + analysis


def _geometry_digest(points: np.ndarray) -> str:
    """Ignore vertex order, file headers and paint when checking for rescan reuse."""
    import hashlib
    xyz = np.array(points, dtype="<f8", order="C", copy=True)
    xyz[xyz == 0] = 0.0  # canonicalize negative zero
    order = np.lexsort((xyz[:, 2], xyz[:, 1], xyz[:, 0]))
    return hashlib.sha256(xyz[order]).hexdigest()


def _load_and_check(
    config: dict[str, Any], progress: ProgressCallback | None = None
) -> dict[str, Any]:
    def tick(stage: str, percent: int, message: str) -> None:
        if progress:
            progress(stage, percent, message)

    params = config["params"]
    baseline = config["baseline"]
    rescan = config["rescan"]
    for capture, label in ((baseline, "基准期"), (rescan, "复扫期")):
        if not _plausible_units(capture.get("units")):
            raise ChangeValidationError(
                "数据单位检查",
                f"{label}点云单位不是米制（当前：{capture.get('units') or '缺失'}）；数据单位不一致，需重扫并重新导入米制 PLY",
                [
                    {
                        "code": "units_not_metric",
                        "message": f"{label}单位：{capture.get('units') or '缺失'}（需要 m）",
                    }
                ],
                code="units_not_metric",
            )
    tick("加载两期点云", 10, f"读取基准期点云：{baseline.get('point_cloud')}")
    base_points_raw, base_colors = load_ply(_resolve_data_file(baseline["point_cloud"]))
    tick("加载两期点云", 16, f"读取复扫期点云：{rescan.get('point_cloud')}")
    rescan_points_raw, rescan_colors = load_ply(
        _resolve_data_file(rescan["point_cloud"])
    )
    if not len(base_points_raw) or not len(rescan_points_raw):
        raise ChangeValidationError(
            "加载点云", "点云为空，无法比较", code="empty_cloud"
        )
    fingerprints = {
        "method": "SHA-256 sorted XYZ float64 little-endian, raw input coordinates",
        "baseline": _geometry_digest(base_points_raw),
        "rescan": _geometry_digest(rescan_points_raw),
    }
    if (config["comparison"]["is_field_two_period"]
            and fingerprints["baseline"] == fingerprints["rescan"]):
        raise ChangeValidationError(
            "独立复扫检查", "两期原始点坐标完全一致，请核对采集来源并提供独立复扫。",
            code="duplicate_rescan_source",
        )
    base_points = _apply_matrix(base_points_raw, config["baseline_matrix"])
    rescan_points_own = _apply_matrix(rescan_points_raw, config["rescan_matrix"])
    if not np.all(np.isfinite(base_points)) or not np.all(
        np.isfinite(rescan_points_own)
    ):
        raise ChangeValidationError(
            "加载点云", "点云包含非有限坐标（NaN/Inf）", code="invalid_cloud"
        )

    roi = config["common_roi"]
    lo = np.asarray(roi[:3], dtype=np.float64)
    hi = np.asarray(roi[3:], dtype=np.float64)
    tolerance_m = params["tolerance_mm"] / 1000.0
    base_in_roi = int(((base_points >= lo) & (base_points <= hi)).all(axis=1).sum())
    rescan_in_roi = int(
        ((rescan_points_own >= lo) & (rescan_points_own <= hi)).all(axis=1).sum()
    )
    coverage_issues = []
    if base_in_roi == 0:
        coverage_issues.append(
            {
                "code": "roi_not_covered_baseline",
                "message": "基准期点云在共同比较范围内没有点",
            }
        )
    if rescan_in_roi == 0:
        coverage_issues.append(
            {
                "code": "roi_not_covered_rescan",
                "message": "复扫期点云在共同比较范围内没有点",
            }
        )
    if coverage_issues:
        raise ChangeValidationError(
            "共同范围覆盖检查",
            "共同可观测 ROI 未被两期点云覆盖",
            coverage_issues,
            code="roi_not_covered",
        )

    tick("配准与固定参考区残差", 24, "计算固定参考区配准与残差（变化区域已排除）")
    matrix, registration = compute_registration(
        base_points,
        rescan_points_own,
        config["reference_rois"],
        config["exclude_rois"],
        mode=params["registration_mode"],
        max_p90_m=params["max_registration_p90_m"],
    )
    rescan_points = _apply_matrix(rescan_points_own, matrix)
    registration["display_matrices"] = {
        "baseline": config["baseline_matrix"].tolist(),
        "rescan": (matrix @ config["rescan_matrix"]).tolist(),
    }
    registration["capture_transforms"] = {
        "baseline": config["baseline_transform"] or {"type": "identity"},
        "rescan": config["rescan_transform"] or {"type": "identity"},
    }
    return {
        "geometry_fingerprints": fingerprints,
        "base_points": base_points,
        "base_colors": base_colors,
        "rescan_points": rescan_points,
        "rescan_colors": rescan_colors,
        "base_points_raw_count": len(base_points_raw),
        "rescan_points_raw_count": len(rescan_points_raw),
        "coverage": {
            "baseline_in_roi": base_in_roi,
            "rescan_in_roi": rescan_in_roi,
            "baseline_ratio": round(base_in_roi / max(len(base_points), 1), 4),
            "rescan_ratio": round(rescan_in_roi / max(len(rescan_points_raw), 1), 4),
            "margin_m": tolerance_m,
        },
        "registration": registration,
    }


def precheck(payload: dict[str, Any]) -> dict[str, Any]:
    """Run all pre-flight checks; never mutates or deletes raw data."""
    try:
        config = build_resolved_config(payload)
        prepared = _load_and_check(config)
    except ChangeValidationError as exc:
        return {
            "ok": False,
            "stage": exc.stage,
            "message": exc.message,
            "issues": exc.issues,
            "resolved": None,
        }
    warnings: list[dict[str, Any]] = []
    comparison = config["comparison"]
    if comparison["kind"] == COMPARISON_SYNTHETIC:
        warnings.append(
            {
                "code": "synthetic_test_data",
                "message": "当前为合成移位样例（人为构造测试数据，非实测复扫），仅用于流程演示与阈值回归，不代表现场变化。",
            }
        )
    elif comparison["kind"] == COMPARISON_SAME_PERIOD:
        warnings.append(
            {
                "code": "same_period_geometry",
                "message": "同一期几何对照："
                + comparison.get("note", "").split("同一期几何对照：")[-1],
            }
        )
    if config["station"].get("real_rescan_pending"):
        warnings.append(
            {
                "code": "pending_real_rescan",
                "message": PENDING_REAL_RESCAN_LABEL
                + "：该真实工位尚无同一工位的真实独立复扫采集 T1/T2。",
            }
        )
    registration = prepared["registration"]
    base_public = _capture_public(config["baseline"], config["station"])
    rescan_public = _capture_public(config["rescan"], config["station"])
    return {
        "ok": True,
        "stage": "检查通过",
        "message": "采集信息、单位、坐标系、共同范围和固定参考区检查通过",
        "issues": [],
        "warnings": warnings,
        "resolved": {
            "station": config["station"],
            "baseline": base_public,
            "rescan": rescan_public,
            "comparison": comparison,
            "comparison_label": comparison["label"],
            "independent_rescan": comparison["independent_rescan"],
            "pending_real_rescan_label": (
                PENDING_REAL_RESCAN_LABEL
                if config["station"].get("real_rescan_pending")
                else None
            ),
            "params": config["params"],
            "common_roi": config["common_roi"],
            "reference_rois": config["reference_rois"],
            "exclude_rois": config["exclude_rois"],
            "occluded_rois": config["occluded_rois"],
            "coverage": prepared["coverage"],
            "registration": registration,
        },
    }


def _region_payload(
    region: dict[str, Any],
    origin: np.ndarray,
    region_id: str,
    kind: str,
    index: int,
    params: dict[str, Any],
) -> dict[str, Any]:
    center = np.asarray(region["center_m"], dtype=np.float64) + origin
    lo = np.asarray(region["min_m"], dtype=np.float64) + origin
    hi = np.asarray(region["max_m"], dtype=np.float64) + origin
    return {
        "id": region_id,
        "region_id": region_id,
        "index": index,
        "kind": kind,
        "label": "新增候选" if kind == "added" else "消失候选",
        "voxel_count": int(region["voxel_count"]),
        "center_m": center.round(4).tolist(),
        "min_m": lo.round(4).tolist(),
        "max_m": hi.round(4).tolist(),
        "params": {
            "voxel_mm": params["voxel_mm"],
            "tolerance_mm": params["tolerance_mm"],
            "min_voxels": params["min_voxels"],
        },
        "review_status": "待复核",
        "pending_review": False,
        "pending_reason": None,
        "visibility": None,
        "evidence": None,
        "pair": None,
    }


def analyze_pair(
    payload: dict[str, Any],
    run_id: str,
    *,
    progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    """Execute registration, comparison, visibility checks and evidence export."""
    started = time.time()
    timings: dict[str, float] = {}

    def tick(stage: str, percent: int, message: str) -> None:
        if progress:
            progress(stage, percent, message)

    def stamp(name: str, since: float) -> float:
        now = time.time()
        timings[name] = round((now - since) * 1000.0, 1)
        return now

    config = build_resolved_config(payload)
    params = config["params"]
    station = config["station"]
    baseline = config["baseline"]
    rescan = config["rescan"]
    comparison = config["comparison"]
    synthetic = bool(comparison["is_synthetic"])
    baseline_public = _capture_public(baseline, station)
    rescan_public = _capture_public(rescan, station)
    tick("校验采集信息", 5, "采集清单、单位、坐标系与参数校验通过")

    mark = time.time()
    prepared = _load_and_check(config, progress)
    mark = stamp("load_and_registration_ms", mark)
    registration = prepared["registration"]
    tick(
        "共同范围与配准",
        32,
        f"固定参考区残差 P90={registration['residuals']['p90_m']} m，配准质量 {registration['quality']}",
    )

    base_points = prepared["base_points"]
    rescan_points = prepared["rescan_points"]
    base_colors = prepared["base_colors"]
    rescan_colors = prepared["rescan_colors"]
    roi = config["common_roi"]
    bounds = (
        np.asarray(roi[:3], dtype=np.float64),
        np.asarray(roi[3:], dtype=np.float64),
    )
    lo, hi = bounds
    origin = (lo + hi) * 0.5
    voxel_m = params["voxel_mm"] / 1000.0
    tolerance_m = params["tolerance_mm"] / 1000.0
    minimum = int(params["min_voxels"])
    csc, _ = _compare_module()

    mark = time.time()
    tick(
        "裁剪共同 ROI 与体素采样",
        40,
        f"ROI {roi}；体素 {params['voxel_mm']} mm；容差 {params['tolerance_mm']} mm",
    )
    cropped = []
    for points in (base_points, rescan_points):
        keep = ((points >= lo - tolerance_m) & (points <= hi + tolerance_m)).all(axis=1)
        cloud = csc.voxel_sample(points[keep] - origin, voxel_m)
        if not len(cloud):
            raise ChangeValidationError(
                "共同范围覆盖检查",
                "两期点云都必须覆盖所选比较范围",
                code="roi_not_covered",
            )
        cropped.append(cloud)
    base_cloud, current_cloud = cropped
    stamp("voxel_sampling_ms", mark)
    tick(
        "裁剪共同 ROI 与体素采样",
        48,
        f"体素采样后：基准期 {len(base_cloud)} 点，复扫期 {len(current_cloud)} 点",
    )

    mark = time.time()
    tick("双向距离比较", 54, "基准期 → 复扫期（消失候选）最近邻匹配")
    inside_base = ((base_cloud >= lo - origin) & (base_cloud <= hi - origin)).all(
        axis=1
    )
    removed_mask = inside_base & csc.unmatched(base_cloud, current_cloud, tolerance_m)
    tick("双向距离比较", 62, "复扫期 → 基准期（新增候选）最近邻匹配")
    inside_current = (
        (current_cloud >= lo - origin) & (current_cloud <= hi - origin)
    ).all(axis=1)
    added_mask = inside_current & csc.unmatched(current_cloud, base_cloud, tolerance_m)
    removed_points = base_cloud[removed_mask]
    added_points = current_cloud[added_mask]
    stamp("bidirectional_match_ms", mark)

    tick("连通区域聚合与编号", 70, "聚合同类候选并筛选最小区域")
    raw_counts = {"removed": len(removed_points), "added": len(added_points)}
    removed_points, removed_regions = csc.regions(removed_points, voxel_m, minimum)
    added_points, added_regions = csc.regions(added_points, voxel_m, minimum)
    regions: list[dict[str, Any]] = []
    for index, region in enumerate(added_regions):
        regions.append(
            _region_payload(
                region, origin, f"{run_id}-A{index + 1:02d}", "added", index + 1, params
            )
        )
    for index, region in enumerate(removed_regions):
        regions.append(
            _region_payload(
                region,
                origin,
                f"{run_id}-R{index + 1:02d}",
                "removed",
                index + 1,
                params,
            )
        )

    tick("可见性与遮挡检查", 78, "检查候选区域在两期的相机视野与遮挡范围")
    for region in regions:
        visibility = check_region_visibility(
            region,
            baseline_public,
            rescan_public,
            config["occluded_rois"],
            enabled=bool(params.get("visibility_check", True)),
            registration=registration,
        )
        region["visibility"] = visibility
        region["pending_review"] = bool(visibility["pending_review"])
        region["pending_reason"] = (
            "；".join(visibility["reasons"]) if visibility["reasons"] else None
        )

    added_station = added_points + origin if len(added_points) else added_points
    removed_station = removed_points + origin if len(removed_points) else removed_points
    occupancy_result = None
    if config.get("occupancy_mode") and config.get("occupancy"):
        tick("检修区占用分析", 82, "按检修区边界/视线遮挡/未观测区域归类候选")
        from . import occupancy_inspection as occ_mod  # noqa: WPS433 (late import)

        occupancy_result = occ_mod.apply_occupancy(
            config,
            base_points,
            rescan_points,
            added_station,
            removed_station,
            regions,
            registration,
            baseline_public,
            rescan_public,
            config["occluded_rois"],
        )

    from .movement import assign_components, suggest_moves

    if (occupancy_result or {}).get("need_rescan"):
        # The occupancy gate rejected the coordinate frame. Suppress PLY as well.
        added_points, removed_points = added_points[:0], removed_points[:0]
        added_station, removed_station = added_station[:0], removed_station[:0]
        added_regions, removed_regions = [], []
    components = assign_components(regions, added_station, removed_station)
    movement_hints = suggest_moves(
        regions, components, voxel_m,
        enabled=(registration["quality"] == "ok" and params.get("visibility_check", True)
                 and not (occupancy_result or {}).get("need_rescan")
                 and comparison["kind"] != COMPARISON_SAME_PERIOD),
    )
    tick(
        "渲染证据与写入结果",
        86,
        "生成同视角前后期点云截图与 change_report.json / changes.ply",
    )
    mark = time.time()
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    evidence_dir = EVIDENCE_ROOT / run_id
    evidence_dir.mkdir(parents=True, exist_ok=True)
    camera = None
    for candidate_capture in (rescan_public, baseline_public):
        for pose in candidate_capture.get("camera_poses") or []:
            if (
                isinstance(pose, dict)
                and pose.get("position")
                and (pose.get("look_at") or pose.get("target"))
            ):
                camera = {
                    "position": pose.get("position"),
                    "look_at": pose.get("look_at") or pose.get("target"),
                    "hfov_deg": pose.get("hfov_deg", 70.0),
                    "width": pose.get("width", 960),
                    "height": pose.get("height", 720),
                }
                break
        if camera:
            break
    if camera is None:
        camera = _default_camera(base_points, roi)

    watermark = None
    if occupancy_result and comparison["is_synthetic"]:
        watermark = "SYNTHETIC OCCUPANCY TEST DATA - NOT REAL RESCAN"
    elif occupancy_result:
        watermark = None
    elif comparison["kind"] == COMPARISON_SYNTHETIC:
        watermark = "SYNTHETIC SHIFT SAMPLE - NOT REAL RESCAN"
    elif comparison["kind"] == COMPARISON_SAME_PERIOD:
        watermark = "SAME-PERIOD GEOMETRY COMPARISON - NOT REAL CHANGE"
    for region in regions:
        region_tag = region["id"]
        highlight_points = components[region_tag]
        color = (255, 118, 88) if region["kind"] == "added" else (82, 216, 229)
        baseline_image = evidence_dir / f"{region_tag}_baseline.png"
        rescan_image = evidence_dir / f"{region_tag}_rescan.png"
        overlay_image = evidence_dir / f"{region_tag}_overlay.png"
        subtitle_region = (
            f"{region_tag} {region['label']} · center {region['center_m']} m · "
            f"voxel {params['voxel_mm']} mm / tol {params['tolerance_mm']} mm / min {params['min_voxels']}"
        )
        if region.get("sightline"):
            subtitle_region += f" · 视线 {region['sightline'].get('label')}"
        render_evidence_image(
            baseline_image,
            [{"points": base_points, "colors": base_colors, "radius": 1}],
            camera,
            title=f"基准期 · {baseline_public.get('label')}（{baseline_public.get('acquired_at')}）",
            subtitle=subtitle_region,
            highlight=region,
            highlight_color=(255, 214, 77),
            highlight_points=None,
            watermark=watermark,
        )
        render_evidence_image(
            rescan_image,
            [{"points": rescan_points, "colors": rescan_colors, "radius": 1}],
            camera,
            title=f"复扫期 · {rescan_public.get('label')}（{rescan_public.get('acquired_at')}）",
            subtitle=subtitle_region,
            highlight=region,
            highlight_color=(255, 214, 77),
            highlight_points=None,
            watermark=watermark,
        )
        render_evidence_image(
            overlay_image,
            [
                {
                    "points": base_points,
                    "colors": base_colors,
                    "radius": 1,
                    "alpha": 0.55,
                },
                {
                    "points": rescan_points,
                    "colors": rescan_colors,
                    "radius": 1,
                    "alpha": 0.75,
                },
            ],
            camera,
            title=f"变化叠加 · {baseline_public.get('label')} ↔ {rescan_public.get('label')}",
            subtitle=subtitle_region,
            highlight=region,
            highlight_color=color,
            highlight_points=highlight_points,
            watermark=watermark,
        )
        region["evidence"] = {
            "baseline_image": _relative(baseline_image),
            "rescan_image": _relative(rescan_image),
            "overlay_image": _relative(overlay_image),
            "baseline_image_url": f"/{_relative(baseline_image)}",
            "rescan_image_url": f"/{_relative(rescan_image)}",
            "overlay_image_url": f"/{_relative(overlay_image)}",
            "photos_baseline": baseline_public.get("photo_refs", []),
            "photos_rescan": rescan_public.get("photo_refs", []),
            "camera": camera,
        }

    report_regions = [
        {
            "id": region["id"],
            "type": region["kind"],
            "label": region["label"],
            "center_m": region["center_m"],
            "min_m": region["min_m"],
            "max_m": region["max_m"],
            "voxel_count": region["voxel_count"],
            "ply_offset": region["ply_offset"],
            "observed_extent_m": region["observed_extent_m"],
            "params": region["params"],
            "review_status": region["review_status"],
            "pending_review": region["pending_review"],
            "pending_reason": region["pending_reason"],
            "visibility": region["visibility"],
            "sightline": region.get("sightline"),
            "in_inspection_zone": region.get("in_inspection_zone"),
            "zone_scope": region.get("zone_scope"),
            "occupancy_candidate": region.get("occupancy_candidate"),
            "recommended_review": region.get("recommended_review"),
            "evidence": region.get("evidence"),
        }
        for region in regions
    ]
    added_regions_report = [item for item in report_regions if item["type"] == "added"]
    removed_regions_report = [
        item for item in report_regions if item["type"] == "removed"
    ]
    report = {
        "geometry_fingerprints": prepared["geometry_fingerprints"],
        "movement_hints": movement_hints,
        "movement_note": "仅对双期可见且平移后形状相似的区域提出假设，重叠率不是概率。尺寸为可观测变化范围。PLY 从 ply_offset 开始连续 voxel_count 个顶点，起点为 0。人工确认另见 pairs。",
        "noise_filter": {
            "unmatched_before_filter": raw_counts,
            "discarded_voxels": sum(raw_counts.values()) - len(removed_points) - len(added_points),
            "exported_voxels": len(removed_points) + len(added_points),
        },
        "before": baseline_public.get("point_cloud"),
        "after": rescan_public.get("point_cloud"),
        "roi_m": roi,
        "voxel_mm": params["voxel_mm"],
        "tolerance_mm": params["tolerance_mm"],
        "min_voxels": params["min_voxels"],
        "added_candidates": added_regions_report,
        "removed_candidates": removed_regions_report,
        "limits": "两期输入须已配准到同一米制坐标。遮挡或视角变化可导致假候选。",
        "run_id": run_id,
        "station_id": station.get("id"),
        "station_name": station.get("name"),
        "comparison": comparison,
        "comparison_kind": comparison["kind"],
        "comparison_label": comparison["label"],
        "independent_rescan": comparison["independent_rescan"],
        "baseline_capture": {
            "id": baseline_public.get("id"),
            "station_id": baseline_public.get("station_id"),
            "period": baseline_public.get("period"),
            "label": baseline_public.get("label"),
            "acquired_at": baseline_public.get("acquired_at"),
            "source": baseline_public.get("source"),
            "dataset": baseline_public.get("dataset"),
            "device_type": baseline_public.get("device_type"),
            "independent_rescan": baseline_public.get("independent_rescan"),
            "synthetic": baseline_public.get("synthetic"),
            "coordinate_system": baseline_public.get("coordinate_system"),
            "units": baseline_public.get("units"),
            "point_cloud": baseline_public.get("point_cloud"),
            "photos": baseline_public.get("photo_refs"),
        },
        "rescan_capture": {
            "id": rescan_public.get("id"),
            "station_id": rescan_public.get("station_id"),
            "period": rescan_public.get("period"),
            "label": rescan_public.get("label"),
            "acquired_at": rescan_public.get("acquired_at"),
            "source": rescan_public.get("source"),
            "dataset": rescan_public.get("dataset"),
            "device_type": rescan_public.get("device_type"),
            "independent_rescan": rescan_public.get("independent_rescan"),
            "synthetic": rescan_public.get("synthetic"),
            "coordinate_system": rescan_public.get("coordinate_system"),
            "units": rescan_public.get("units"),
            "point_cloud": rescan_public.get("point_cloud"),
            "photos": rescan_public.get("photo_refs"),
        },
        "registration": registration,
        "applied_params": params,
        "station_formal_params": station.get("formal_params"),
        "threshold_calibration": station.get("threshold_calibration"),
        "occupancy": occupancy_result,
        "occupancy_mode": bool(occupancy_result),
        "candidates": report_regions,
        "synthetic": synthetic,
        "engine_version": ENGINE_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status_note": "待复核状态由人工复核更新；合成移位样例与同一期几何对照不代表现场双期变化；未提供独立测量时不报告位置误差。",
    }
    report_path = run_dir / "change_report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    changes_ply = run_dir / "changes.ply"
    csc.write_change_ply(changes_ply, origin, added_points, removed_points)
    preview_path = run_dir / "index.html"
    from .pair_review import write_review
    write_review(preview_path, report, (base_points, base_colors),
                 (rescan_points, rescan_colors), components)
    stamp("evidence_and_write_ms", mark)

    duration_ms = round((time.time() - started) * 1000.0, 1)
    pending_count = sum(1 for region in regions if region["pending_review"])
    summary = {
        "movement_hints": movement_hints,
        "added_count": len(added_regions),
        "removed_count": len(removed_regions),
        "candidate_count": len(regions),
        "pending_count": pending_count,
        "confirmed_visible_count": len(regions) - pending_count,
        "baseline_points": prepared["base_points_raw_count"],
        "rescan_points": prepared["rescan_points_raw_count"],
        "baseline_in_roi": prepared["coverage"]["baseline_in_roi"],
        "rescan_in_roi": prepared["coverage"]["rescan_in_roi"],
        "voxel_sampled_baseline": int(len(base_cloud)),
        "voxel_sampled_rescan": int(len(current_cloud)),
        "added_points": int(len(added_points)),
        "removed_points": int(len(removed_points)),
        "voxel_mm": params["voxel_mm"],
        "tolerance_mm": params["tolerance_mm"],
        "min_voxels": params["min_voxels"],
        "registration_quality": registration["quality"],
        "registration_p90_m": registration["residuals"]["p90_m"],
        "comparison_kind": comparison["kind"],
        "comparison_label": comparison["label"],
        "independent_rescan": comparison["independent_rescan"],
        "synthetic": synthetic,
        "duration_ms": duration_ms,
        "timings": timings,
    }
    if occupancy_result:
        summary.update(
            {
                "occupancy_mode": True,
                "occupancy_status": occupancy_result.get("status"),
                "occupancy_candidate_count": occupancy_result.get(
                    "occupancy_candidate_count"
                ),
                "outside_change_count": occupancy_result.get("outside_change_count"),
                "visible_candidate_count": occupancy_result.get(
                    "visible_candidate_count"
                ),
                "unobserved_ratio": occupancy_result.get("unobserved_ratio"),
                "need_rescan": occupancy_result.get("need_rescan"),
                "need_retake": occupancy_result.get("need_retake"),
                "baseline_version": occupancy_result.get("baseline_version_id"),
                "threshold_version": occupancy_result.get("threshold_version"),
                "acquisition_route": occupancy_result.get("acquisition_route"),
            }
        )
    tick(
        "完成",
        100,
        (
            f"{occupancy_result['status']}：区内占用候选 {occupancy_result['occupancy_candidate_count']} 处，待补拍区域 {len(occupancy_result['unobserved_areas'])} 处"
            if occupancy_result
            else f"新增候选 {summary['added_count']} 处，消失候选 {summary['removed_count']} 处，待复核 {pending_count} 处"
        ),
    )
    return {
        "run_id": run_id,
        "station": station,
        "baseline_capture": baseline_public,
        "rescan_capture": rescan_public,
        "params": params,
        "common_roi": roi,
        "reference_rois": config["reference_rois"],
        "exclude_rois": config["exclude_rois"],
        "occluded_rois": config["occluded_rois"],
        "registration": registration,
        "regions": regions,
        "summary": summary,
        "comparison": comparison,
        "comparison_label": comparison["label"],
        "independent_rescan": comparison["independent_rescan"],
        "occupancy": occupancy_result,
        "occupancy_mode": bool(occupancy_result),
        "station_formal_params": station.get("formal_params"),
        "threshold_calibration": station.get("threshold_calibration"),
        "report_path": _relative(report_path),
        "changes_ply_path": _relative(changes_ply),
        "preview_path": _relative(preview_path),
        "synthetic": report["synthetic"],
        "generated_at": report["generated_at"],
    }


# ---------------------------------------------------------------------------
# Capture import helpers


def register_capture(entry: dict[str, Any]) -> dict[str, Any]:
    capture_id = str(entry.get("id") or "").strip() or f"capture-{uuid.uuid4().hex[:8]}"
    station_id = str(entry.get("station_id") or "").strip()
    if not station_id:
        raise ChangeValidationError(
            "采集清单", "导入采集必须指定工位 ID", code="missing_station"
        )
    registry = load_registry()
    if not any(station.get("id") == station_id for station in registry["stations"]):
        raise ChangeValidationError(
            "采集清单",
            f"工位不存在：{station_id}（请先登记工位或选择已有工位）",
            code="station_not_found",
        )
    point_cloud = str(entry.get("point_cloud") or "").strip()
    if not point_cloud:
        raise ChangeValidationError(
            "采集清单", "缺少点云路径", code="missing_point_cloud"
        )
    resolved = _resolve_data_file(point_cloud)
    points, _ = load_ply(resolved)
    if not len(points) or not np.isfinite(points).all():
        raise ChangeValidationError("采集清单", "点云为空或坐标无效", code="invalid_cloud")
    boxes = [
        [
            float(points[:, 0].min()),
            float(points[:, 1].min()),
            float(points[:, 2].min()),
        ],
        [
            float(points[:, 0].max()),
            float(points[:, 1].max()),
            float(points[:, 2].max()),
        ],
    ]
    station = next((s for s in registry["stations"] if s.get("id") == station_id), None)
    synthetic = bool(entry.get("synthetic", False))
    independent_rescan = bool(entry.get("independent_rescan", False))
    if independent_rescan and not synthetic:
        digest = _geometry_digest(points)
        for existing in registry["captures"]:
            if (
                existing.get("station_id") != station_id
                or existing.get("id") == capture_id
            ):
                continue
            existing_cloud = str(existing.get("point_cloud") or "").strip()
            try:
                existing_resolved = (
                    _resolve_data_file(existing_cloud, must_exist=False)
                    if existing_cloud
                    else None
                )
            except ChangeValidationError:
                existing_resolved = None
            if existing_resolved is not None and existing_resolved == resolved:
                raise ChangeValidationError(
                    "采集清单",
                    f"不得复用已有采集的点云文件作为独立复扫：{existing.get('id')}",
                    [
                        {
                            "code": "duplicate_rescan_source",
                            "message": "独立复扫必须使用真实独立采集的点云文件，不能复用基准期或同一期文件。",
                        }
                    ],
                    code="duplicate_rescan_source",
                )
            existing_acq = existing.get("acquisition_id") or existing.get("acquired_at")
            new_acq = entry.get("acquisition_id") or entry.get("acquired_at")
            if existing_acq and new_acq and str(existing_acq) == str(new_acq):
                raise ChangeValidationError(
                    "采集清单",
                    f"独立复扫的采集批次/时间不能与已有采集 {existing.get('id')} 相同",
                    [
                        {
                            "code": "not_independent_rescan",
                            "message": "独立复扫需为另一次现场采集，请输入独立的采集时间或采集批次号。",
                        }
                    ],
                    code="not_independent_rescan",
                )
            if (existing_resolved is not None and existing_resolved.is_file()
                    and existing_resolved.stat().st_size == resolved.stat().st_size
                    and _geometry_digest(load_ply(existing_resolved)[0]) == digest):
                raise ChangeValidationError(
                    "采集清单", f"点坐标与已有采集 {existing.get('id')} 完全相同",
                    code="duplicate_rescan_source",
                )
    record = {
        "id": capture_id,
        "station_id": station_id,
        "period": str(entry.get("period") or "T1"),
        "label": str(entry.get("label") or capture_id),
        "acquired_at": str(
            entry.get("acquired_at") or datetime.now(timezone.utc).isoformat()
        ),
        "source": str(entry.get("source") or "本地导入已配准米制 PLY（来源待补充）"),
        "dataset": str(entry.get("dataset") or "CHANGE-IMPORTED"),
        "device_type": str(entry.get("device_type") or _default_device_type(entry)),
        "independent_rescan": independent_rescan,
        "acquisition_id": entry.get("acquisition_id"),
        "same_period_group": entry.get("same_period_group"),
        "synthetic": synthetic,
        "point_cloud": _relative(resolved),
        "point_count": int(len(points)),
        "bbox_m": {
            "min": [round(v, 4) for v in boxes[0]],
            "max": [round(v, 4) for v in boxes[1]],
        },
        "photos": [str(item) for item in entry.get("photos") or []],
        "coordinate_system": str(
            entry.get("coordinate_system")
            or (station.get("coordinate_system") if station else "")
        ),
        "units": str(entry.get("units") or "m"),
        "camera_poses": entry.get("camera_poses") or [],
        "occluded_rois": entry.get("occluded_rois") or [],
        "transform": entry.get("transform")
        or {"type": "identity", "note": "导入时声明已配准到工位坐标"},
        "route": entry.get("route"),
        "standpoint": entry.get("standpoint"),
        "measurement": entry.get("measurement"),
        "note": str(
            entry.get("note")
            or "用户导入的已配准米制 PLY；坐标系与单位按导入表单记录。"
        ),
    }
    issues = _validate_capture_metadata(record, "导入采集")
    if issues:
        raise ChangeValidationError(
            "采集清单", "导入采集信息不完整", issues, code="invalid_capture_metadata"
        )
    registry["captures"] = [
        item for item in registry["captures"] if item.get("id") != capture_id
    ]
    registry["captures"].append(record)
    save_registry(registry)
    return _capture_public(record, station)


def save_threshold_calibration(
    station_id: str,
    *,
    source_run_id: str,
    baseline_capture_id: str,
    rescan_capture_id: str,
    params: dict[str, Any],
    registration: dict[str, Any],
    summary: dict[str, Any],
    reference_rois: list[dict[str, Any]],
    exclude_rois: list[dict[str, Any]],
    note: str | None = None,
) -> dict[str, Any]:
    """Persist the T0→T1 calibrated parameter set as the station formal thresholds."""
    registry = load_registry()
    station = next(
        (item for item in registry["stations"] if item.get("id") == station_id), None
    )
    if station is None:
        raise ChangeValidationError(
            "采集清单", f"工位不存在：{station_id}", code="station_not_found"
        )
    residuals = (registration or {}).get("residuals") or {}
    calibration = {
        "source_run_id": source_run_id,
        "baseline_capture_id": baseline_capture_id,
        "rescan_capture_id": rescan_capture_id,
        "calibrated_at": datetime.now(timezone.utc).isoformat(),
        "params": dict(params),
        "registration_mode": (registration or {}).get("mode"),
        "registration_quality": (registration or {}).get("quality"),
        "registration_residuals": {
            "median_m": residuals.get("median_m"),
            "p90_m": residuals.get("p90_m"),
            "rmse_m": residuals.get("rmse_m"),
            "max_m": residuals.get("max_m"),
            "inlier_ratio": residuals.get("inlier_ratio"),
        },
        "registration_quality_threshold_p90_m": (registration or {}).get(
            "quality_threshold_p90_m"
        ),
        "reference_rois": reference_rois,
        "exclude_rois": exclude_rois,
        "static_false_alarm_regions": int((summary or {}).get("added_count", 0))
        + int((summary or {}).get("removed_count", 0)),
        "added_count": (summary or {}).get("added_count"),
        "removed_count": (summary or {}).get("removed_count"),
        "pending_count": (summary or {}).get("pending_count"),
        "duration_ms": (summary or {}).get("duration_ms"),
        "note": note
        or "由 T0→T1 静止对照实测残差与静止误报确定；T0→T2 变化检测沿用同一组参数。",
    }
    station["formal_params"] = dict(params)
    station["threshold_calibration"] = calibration
    save_registry(registry)
    return {"station": _station_public(station, registry), "calibration": calibration}


def next_run_id() -> str:
    return f"ChangeRun-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6]}"
