"""Prepare / import a real three-period station for change inspection.

The repository currently has no independent field rescan, so this script has two
modes:

1. ``--prepare`` (default): create the three-period data directory template for
   the real station ``real-station-01`` (T0 baseline / T1 static rescan /
   T2 change rescan) and register the station as ``待补采真实复扫`` in
   ``data/changes/registry.json`` together with the required file checklist.
2. ``--manifest path/to/manifest.json``: validate a filled three-period
   manifest (files, PLY readability, metric units, timestamps, device type,
   independent rescan flags, distinct point clouds/photos) and register the
   station + three captures into the existing registry.  Raw files are never
   modified or deleted.

The script purposely rejects reusing one point cloud file (or the same photo
set / acquisition batch) for multiple periods so a second "rescan" cannot be
faked by re-exporting the baseline.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
STATION_ID = "real-station-01"
STATION_DIR_REL = f"data/changes/stations/{STATION_ID}"
STATION_DIR = ROOT / STATION_DIR_REL

if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))
from app import change_inspection as ci  # noqa: E402

REQUIRED_FILES = [
    f"{STATION_DIR_REL}/T0_baseline/pointcloud.ply",
    f"{STATION_DIR_REL}/T0_baseline/photos/*.jpg|png  (T0 现场原图，至少 1 张)",
    f"{STATION_DIR_REL}/T1_static_rescan/pointcloud.ply",
    f"{STATION_DIR_REL}/T1_static_rescan/photos/*.jpg|png  (T1 现场原图，至少 1 张)",
    f"{STATION_DIR_REL}/T2_change_rescan/pointcloud.ply",
    f"{STATION_DIR_REL}/T2_change_rescan/photos/*.jpg|png  (T2 现场原图，至少 1 张)",
    f"{STATION_DIR_REL}/T2_change_rescan/field_measurement.json  (可选：独立现场测量记录)",
    f"{STATION_DIR_REL}/manifest.json  (填写后运行 python scripts/prepare_real_change_station.py --manifest ...)",
    f"{STATION_DIR_REL}/README.md  (目录说明与文件清单)",
]

PLANNED_CAPTURES = [
    {
        "period": "T0",
        "role": "基准期",
        "capture_id": "real-T0-baseline",
        "independent_rescan": False,
        "required": [
            "pointcloud.ply",
            "photos（至少 1 张）",
            "采集时间",
            "设备类型",
            "数据来源",
        ],
    },
    {
        "period": "T1",
        "role": "静止复扫（用于配准残差与静止误报标定）",
        "capture_id": "real-T1-static",
        "independent_rescan": True,
        "required": [
            "pointcloud.ply",
            "photos（至少 1 张）",
            "采集时间",
            "设备类型",
            "数据来源",
            "独立采集批次号",
        ],
    },
    {
        "period": "T2",
        "role": "变化复扫（工具箱 A→B）",
        "capture_id": "real-T2-change",
        "independent_rescan": True,
        "required": [
            "pointcloud.ply",
            "photos（至少 1 张，需含移动前后现场照片）",
            "采集时间",
            "设备类型",
            "数据来源",
            "独立采集批次号",
            "可选 field_measurement.json（独立现场测量）",
        ],
    },
]

README_TEXT = r"""# 真实工位三期采集目录（待补采真实复扫）

本目录为真实工厂工位 `real-station-01` 的三期点云与现场证据模板。
当前仓库只有同一期真实 IRIS LiDAR / VGGT 资产，**尚未采集真实独立复扫**，因此界面显示“待补采真实复扫”，真实工位验收项标记为“待验收”。

## 目录与文件清单

```
data/changes/stations/real-station-01/
├── manifest.json                     # 填写完成后用于导入登记（schema 见 manifest.template.json）
├── T0_baseline/
│   ├── pointcloud.ply                # T0 基准期米制点云（工具箱在 A）
│   └── photos/                       # T0 现场原图（至少 1 张）
├── T1_static_rescan/
│   ├── pointcloud.ply                # T1 静止复扫米制点云（工具箱未移动，独立重新采集）
│   └── photos/                       # T1 现场原图（至少 1 张）
└── T2_change_rescan/
    ├── pointcloud.ply                # T2 变化复扫米制点云（工具箱移到 B，独立重新采集）
    ├── photos/                       # T2 现场原图（至少 1 张，建议含 A/B 前后照片）
    └── field_measurement.json        # 可选：独立现场测量（尺/全站仪/控制点等）
```

## 采集与导入要求

- 同一工位、同一坐标系、单位米（m）；如采用手机照片路线，请分别用三次独立采集的多视角照片独立运行 VGGT，并用同一组固定控制点统一尺度和坐标后再导出米制 PLY。
- 不得用同一批照片重新裁切充当第二次采集；不得用修改同一份点云的方式冒充现场物体移动。
- T1/T2 必须为独立采集（独立采集时间、独立采集批次号、不同点云文件与不同照片集合）。
- 保留原始照片或扫描文件，不要覆盖原图；导入脚本只登记路径，不修改/不删除原始文件。
- 工位配置（共同 ROI、固定参考区、变化排除区）请在 `manifest.json` 的 `station` 段填写；固定参考区应包含墙面/地面/固定支架，变化区域列入 `exclude_rois`。
- 填好后运行：

```powershell
.\.venv\Scripts\python.exe scripts\prepare_real_change_station.py --manifest data\changes\stations\real-station-01\manifest.json
```

脚本会校验文件、点云可读性、单位、时间、设备类型、独立复扫标记与文件去重，通过后登记到 `data/changes/registry.json`（启动后在“变化巡检”页面选择 `real-station-01` 即可继续 T0→T1 标定与 T0→T2 变化检测）。

## 当前状态

- 状态：`待补采真实复扫`
- 数据目录：`data/changes/stations/real-station-01`
- 合成测试数据（`toolbox-station-01`）仅用于功能回归与演示，不代表真实工位验收。
"""


def _manifest_template() -> dict:
    return {
        "note": "填写本清单后运行 python scripts/prepare_real_change_station.py --manifest <本文件路径>；所有路径需在 data/ 目录内。",
        "station": {
            "id": STATION_ID,
            "name": "真实工位 01（工具箱移位验证）",
            "source": "现场真实采集（待补采）",
            "dataset": "CHANGE-REAL",
            "coordinate_system": "工位米制坐标（X 向右，Y 向上，Z 向前；单位 m）",
            "units": "m",
            "common_roi": [-1.5, 0.0, -1.2, 1.5, 1.8, 1.2],
            "registration_reference_rois": [
                {
                    "name": "地面固定参考区（现场标注）",
                    "min": [-1.5, 0.0, -1.2],
                    "max": [1.5, 0.08, 1.2],
                },
                {
                    "name": "后墙/固定结构参考区（现场标注）",
                    "min": [-1.5, 0.08, -1.3],
                    "max": [1.5, 1.8, -1.1],
                },
            ],
            "exclude_rois": [
                {
                    "name": "工具箱可能变化区域（现场标注）",
                    "min": [-0.95, 0.0, -0.05],
                    "max": [0.8, 0.48, 0.65],
                }
            ],
            "default_params": {
                "voxel_mm": 20.0,
                "tolerance_mm": 60.0,
                "min_voxels": 8,
                "registration_mode": "pre_registered",
            },
            "occupancy": {
                "enabled": False,
                "inspection_zone": {
                    "name": "检修区（现场标注后修改）",
                    "min": [0.05, 0.0, 0.02],
                    "max": [0.85, 0.45, 0.68],
                },
                "capture_standpoints": [
                    {
                        "id": "S1",
                        "description": "固定采集站位 1（请填写现场说明与可选位置）",
                    },
                    {
                        "id": "S2",
                        "description": "固定采集站位 2（请填写现场说明与可选位置）",
                    },
                ],
                "control_points": [
                    {
                        "id": "CP1",
                        "position_m": [-1.5, 0.02, -1.2],
                        "description": "固定控制点 1（请改为现场实测坐标）",
                    },
                    {
                        "id": "CP2",
                        "position_m": [0.0, 1.8, -1.38],
                        "description": "固定控制点 2（请改为现场实测坐标）",
                    },
                    {
                        "id": "CP3",
                        "position_m": [1.2, 0.9, -1.05],
                        "description": "固定控制点 3（请改为现场实测坐标）",
                    },
                ],
                "control_point_tolerance_m": 0.08,
                "acquisition_route": "pre_registered_ply",
                "thresholds": {
                    "voxel_mm": 20.0,
                    "tolerance_mm": 60.0,
                    "min_voxels": 8,
                    "registration_mode": "pre_registered",
                    "max_registration_p90_m": 0.05,
                    "visibility_check": True,
                    "version": 0,
                    "version_id": "TV-0000",
                    "updated_at": None,
                    "note": "未保存现场阈值；管理员导入后先用空置对照轮次标定并保存版本",
                },
                "threshold_history": [],
                "baseline_versions": [],
                "active_baseline_version": None,
                "note": "真实工位检修区配置模版：导入已配准米制 PLY 后，管理员按现场标注修改检修区、固定参考区、站位与固定控制点，并用空置复扫轮次确认空置基准版本和阈值版本；手机照片→每期独立 VGGT 时用固定控制点校验共同坐标与尺度。",
            },
            "note": "真实工位配置；ROI/固定参考区/排除区请按现场实际坐标修改。",
        },
        "captures": [
            {
                "id": "real-T0-baseline",
                "period": "T0",
                "label": "T0 基准期 · 工具箱在 A",
                "acquired_at": "2026-12-15T08:00:00+08:00",
                "source": "现场真实采集：LiDAR / RGB-D / 手机多视角照片+VGGT（三选一填写）",
                "device_type": "LiDAR / RGB-D / 手机多视角照片+VGGT（填写实际设备类型）",
                "independent_rescan": False,
                "acquisition_id": "field-T0-20261215-0800",
                "point_cloud": f"{STATION_DIR_REL}/T0_baseline/pointcloud.ply",
                "photos": [f"{STATION_DIR_REL}/T0_baseline/photos/photo_01.jpg"],
                "coordinate_system": "工位米制坐标（X 向右，Y 向上，Z 向前；单位 m）",
                "units": "m",
                "camera_poses": [],
                "occluded_rois": [],
                "transform": {
                    "type": "identity",
                    "note": "已配准到工位米制坐标；或填写变换矩阵",
                },
                "note": "T0 基准期真实采集；工具箱放在 A。",
            },
            {
                "id": "real-T1-static",
                "period": "T1",
                "label": "T1 静止复扫 · 工具箱仍在 A",
                "acquired_at": "2026-12-15T08:20:00+08:00",
                "source": "现场真实复扫（独立采集）",
                "device_type": "与 T0 同一种设备",
                "independent_rescan": True,
                "acquisition_id": "field-T1-20261215-0820",
                "point_cloud": f"{STATION_DIR_REL}/T1_static_rescan/pointcloud.ply",
                "photos": [f"{STATION_DIR_REL}/T1_static_rescan/photos/photo_01.jpg"],
                "coordinate_system": "工位米制坐标（X 向右，Y 向上，Z 向前；单位 m）",
                "units": "m",
                "camera_poses": [],
                "occluded_rois": [],
                "transform": {
                    "type": "identity",
                    "note": "已配准到工位米制坐标；或填写变换矩阵",
                },
                "note": "T1 静止复扫：工具箱未移动，独立重新采集，用于配准残差与静止误报标定。",
            },
            {
                "id": "real-T2-change",
                "period": "T2",
                "label": "T2 变化复扫 · 工具箱移到 B",
                "acquired_at": "2026-12-15T08:40:00+08:00",
                "source": "现场真实复扫（独立采集）",
                "device_type": "与 T0 同一种设备",
                "independent_rescan": True,
                "acquisition_id": "field-T2-20261215-0840",
                "point_cloud": f"{STATION_DIR_REL}/T2_change_rescan/pointcloud.ply",
                "photos": [f"{STATION_DIR_REL}/T2_change_rescan/photos/photo_01.jpg"],
                "coordinate_system": "工位米制坐标（X 向右，Y 向上，Z 向前；单位 m）",
                "units": "m",
                "camera_poses": [],
                "occluded_rois": [],
                "transform": {
                    "type": "identity",
                    "note": "已配准到工位米制坐标；或填写变换矩阵",
                },
                "measurement": {
                    "note": "可选：填写独立现场测量记录（如尺/全站仪测得的位移），无则不填"
                },
                "note": "T2 变化复扫：工具箱已移到 B，保留前后照片与现场测量记录。",
            },
        ],
    }


def ensure_pending_files() -> None:
    STATION_DIR.mkdir(parents=True, exist_ok=True)
    for period_dir in ("T0_baseline", "T1_static_rescan", "T2_change_rescan"):
        (STATION_DIR / period_dir / "photos").mkdir(parents=True, exist_ok=True)
        (STATION_DIR / period_dir / "README.txt").write_text(
            f"{period_dir}：请放入 pointcloud.ply（米制、已配准到工位坐标）与 photos/ 现场原图。\n",
            encoding="utf-8",
        )
    (STATION_DIR / "README.md").write_text(README_TEXT, encoding="utf-8")
    template_path = STATION_DIR / "manifest.template.json"
    if not template_path.is_file():
        template_path.write_text(
            json.dumps(_manifest_template(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    manifest_path = STATION_DIR / "manifest.json"
    if not manifest_path.is_file():
        template = _manifest_template()
        template["note"] = (
            "待补采：请将示例路径替换为真实三期文件后运行 "
            "python scripts/prepare_real_change_station.py --manifest <本文件路径>。"
        )
        manifest_path.write_text(
            json.dumps(template, ensure_ascii=False, indent=2), encoding="utf-8"
        )


def pending_station_entry() -> dict:
    template = _manifest_template()["station"]
    return {
        "id": STATION_ID,
        "name": "真实工位 01（待补采真实复扫）",
        "source": "现场真实采集（待补采 T0/T1/T2 三期数据）",
        "dataset": "CHANGE-REAL",
        "synthetic": False,
        "coordinate_system": template["coordinate_system"],
        "units": "m",
        "common_roi": template["common_roi"],
        "registration_reference_rois": template["registration_reference_rois"],
        "exclude_rois": template["exclude_rois"],
        "default_params": template["default_params"],
        "occupancy": template.get("occupancy"),
        "default_baseline_id": "real-T0-baseline",
        "default_rescan_id": "real-T1-static",
        "demo_rescan_ids": {},
        "truth": None,
        "pending_field_rescan": True,
        "data_dir": STATION_DIR_REL,
        "required_files": REQUIRED_FILES,
        "planned_captures": PLANNED_CAPTURES,
        "note": "真实工位模板：当前目录尚未提供真实独立采集的 T0/T1/T2 点云与照片，界面显示“待补采真实复扫”，该项真实工位验收为待验收。",
    }


def prepare_pending(register: bool = True) -> dict:
    ensure_pending_files()
    if register:
        registry = ci.load_registry()
        existing_ids = [item.get("id") for item in registry["stations"]]
        entry = pending_station_entry()
        if STATION_ID in existing_ids:
            registry["stations"] = [
                entry if item.get("id") == STATION_ID else item
                for item in registry["stations"]
            ]
        else:
            registry["stations"].append(entry)
        registry["note"] = (
            "两期采集清单。synthetic=true 为合成移位样例（非实测复扫）；"
            "synthetic=false 为真实资产；real-station-01 为待补采真实复扫的三期数据目录模板。"
        )
        ci.save_registry(registry)
    return {
        "station_id": STATION_ID,
        "data_dir": STATION_DIR_REL,
        "required_files": REQUIRED_FILES,
        "manifest_template": f"{STATION_DIR_REL}/manifest.template.json",
        "manifest": f"{STATION_DIR_REL}/manifest.json",
        "status": "待补采真实复扫",
    }


def _file_digest(path: Path) -> str:
    digest = hashlib.sha1()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_data_path(value: str, label: str, issues: list[dict]) -> Path | None:
    candidate = Path(str(value or "").strip())
    if not candidate:
        issues.append({"field": label, "message": "路径为空"})
        return None
    resolved = (
        (ROOT / candidate).resolve()
        if not candidate.is_absolute()
        else candidate.resolve()
    )
    try:
        resolved.relative_to(DATA_DIR.resolve())
    except ValueError:
        issues.append({"field": label, "message": f"文件不在 data/ 目录内：{value}"})
        return None
    if not resolved.is_file():
        issues.append({"field": label, "message": f"文件不存在：{value}"})
        return None
    return resolved


def validate_manifest(manifest: dict) -> tuple[dict, list[dict]]:
    issues: list[dict] = []
    station = (
        manifest.get("station") if isinstance(manifest.get("station"), dict) else {}
    )
    station_id = str(station.get("id") or STATION_ID).strip()
    for key in ("id", "name", "source", "coordinate_system", "units"):
        if not str(station.get(key) or "").strip():
            issues.append({"field": f"station.{key}", "message": "工位配置缺少必填项"})
    if str(station.get("units") or "").lower() not in ci.METRIC_UNITS:
        issues.append({"field": "station.units", "message": "工位单位必须为米（m）"})
    roi = station.get("common_roi")
    if not isinstance(roi, list) or len(roi) != 6:
        issues.append(
            {"field": "station.common_roi", "message": "共同可观测 ROI 需要 6 个数"}
        )
    reference_rois = station.get("registration_reference_rois")
    if not isinstance(reference_rois, list) or not reference_rois:
        issues.append(
            {
                "field": "station.registration_reference_rois",
                "message": "至少需要 1 个固定参考区（墙面/地面/固定支架）",
            }
        )
    exclude_rois = station.get("exclude_rois")
    if not isinstance(exclude_rois, list) or not exclude_rois:
        issues.append(
            {
                "field": "station.exclude_rois",
                "message": "需要提供变化区域排除区（避免工具箱区域参与配准）",
            }
        )

    captures = (
        manifest.get("captures") if isinstance(manifest.get("captures"), list) else []
    )
    by_period: dict[str, dict] = {}
    for index, capture in enumerate(captures):
        if not isinstance(capture, dict):
            issues.append(
                {"field": f"captures[{index}]", "message": "采集条目格式无效"}
            )
            continue
        period = str(capture.get("period") or "").strip().upper()
        if period in by_period:
            issues.append(
                {"field": f"captures[{index}].period", "message": f"{period} 期次重复"}
            )
        by_period[period] = capture
    for period in ("T0", "T1", "T2"):
        if period not in by_period:
            issues.append(
                {
                    "field": "captures",
                    "message": f"缺少 {period} 采集（需 T0 基准期 / T1 静止复扫 / T2 变化复扫 三期）",
                }
            )

    cloud_digests: dict[str, str] = {}
    photo_sets: dict[str, tuple[str, ...]] = {}
    acquisitions: dict[str, str] = {}
    capture_entries: list[dict] = []

    for period in ("T0", "T1", "T2"):
        capture = by_period.get(period)
        if not capture:
            continue
        prefix = f"captures.{period}"
        capture_id = str(capture.get("id") or f"real-{period}").strip()
        for key in (
            "label",
            "acquired_at",
            "source",
            "device_type",
            "coordinate_system",
        ):
            if not str(capture.get(key) or "").strip():
                issues.append(
                    {"field": f"{prefix}.{key}", "message": f"{period} 缺少 {key}"}
                )
        if str(capture.get("units") or "").lower() not in ci.METRIC_UNITS:
            issues.append(
                {"field": f"{prefix}.units", "message": f"{period} 单位必须为米（m）"}
            )
        independent = bool(capture.get("independent_rescan"))
        if period == "T0" and independent:
            issues.append(
                {
                    "field": f"{prefix}.independent_rescan",
                    "message": "T0 为基准期，不应标为独立复扫",
                }
            )
        if period in ("T1", "T2") and not independent:
            issues.append(
                {
                    "field": f"{prefix}.independent_rescan",
                    "message": f"{period} 必须为真实独立复扫（independent_rescan=true）",
                }
            )
        acquisition_id = str(capture.get("acquisition_id") or "").strip()
        if not acquisition_id:
            issues.append(
                {
                    "field": f"{prefix}.acquisition_id",
                    "message": f"{period} 缺少独立采集批次号",
                }
            )
        elif acquisition_id in acquisitions:
            issues.append(
                {
                    "field": f"{prefix}.acquisition_id",
                    "message": f"{period} 采集批次号与 {acquisitions[acquisition_id]} 相同，不能作为独立复扫",
                }
            )
        else:
            acquisitions[acquisition_id] = period

        cloud_path = _resolve_data_path(
            capture.get("point_cloud", ""), f"{prefix}.point_cloud", issues
        )
        if cloud_path is not None:
            digest = _file_digest(cloud_path)
            if digest in cloud_digests:
                issues.append(
                    {
                        "field": f"{prefix}.point_cloud",
                        "message": f"{period} 点云文件与 {cloud_digests[digest]} 完全相同，禁止复用同一份点云充当独立复扫",
                    }
                )
            else:
                cloud_digests[digest] = period
            try:
                points, _ = ci.load_ply(cloud_path)
                if len(points) == 0:
                    issues.append(
                        {
                            "field": f"{prefix}.point_cloud",
                            "message": f"{period} 点云为空",
                        }
                    )
                elif not np.all(np.isfinite(points)):
                    issues.append(
                        {
                            "field": f"{prefix}.point_cloud",
                            "message": f"{period} 点云包含非有限坐标",
                        }
                    )
            except Exception as exc:  # noqa: BLE001 - report exact file error to user
                issues.append(
                    {
                        "field": f"{prefix}.point_cloud",
                        "message": f"{period} 点云读取失败：{exc}",
                    }
                )

        photos = (
            capture.get("photos") if isinstance(capture.get("photos"), list) else []
        )
        if not photos:
            issues.append(
                {
                    "field": f"{prefix}.photos",
                    "message": f"{period} 至少需要 1 张现场原图/证据照片",
                }
            )
        photo_digests: list[str] = []
        for photo_index, photo in enumerate(photos):
            photo_path = _resolve_data_path(
                photo, f"{prefix}.photos[{photo_index}]", issues
            )
            if photo_path is not None:
                photo_digests.append(_file_digest(photo_path))
        if photo_digests:
            signature = tuple(sorted(photo_digests))
            if signature in photo_sets:
                issues.append(
                    {
                        "field": f"{prefix}.photos",
                        "message": f"{period} 照片集合与 {photo_sets[signature]} 完全相同，禁止用同一批照片充当独立复扫",
                    }
                )
            else:
                photo_sets[signature] = period

        if period in ("T1", "T2") and str(capture.get("acquired_at") or "").strip():
            for other_period in ("T0",):
                other = by_period.get(other_period)
                if (
                    other
                    and str(other.get("acquired_at") or "").strip()
                    == str(capture.get("acquired_at")).strip()
                ):
                    issues.append(
                        {
                            "field": f"{prefix}.acquired_at",
                            "message": f"{period} 采集时间与 {other_period} 完全相同，独立复扫需为另一次现场采集",
                        }
                    )
        capture_entries.append(
            {
                "id": capture_id,
                "station_id": station_id,
                "period": period,
                "label": str(capture.get("label") or capture_id),
                "acquired_at": str(capture.get("acquired_at") or ""),
                "source": str(capture.get("source") or ""),
                "dataset": str(capture.get("dataset") or "CHANGE-REAL"),
                "device_type": str(capture.get("device_type") or ""),
                "independent_rescan": independent,
                "acquisition_id": acquisition_id or None,
                "same_period_group": capture.get("same_period_group"),
                "synthetic": bool(capture.get("synthetic", False)),
                "point_cloud": capture.get("point_cloud"),
                "photos": photos,
                "coordinate_system": str(capture.get("coordinate_system") or ""),
                "units": str(capture.get("units") or "m"),
                "camera_poses": capture.get("camera_poses") or [],
                "occluded_rois": capture.get("occluded_rois") or [],
                "transform": capture.get("transform")
                or {"type": "identity", "note": "导入时声明已配准到工位坐标"},
                "measurement": capture.get("measurement"),
                "note": str(capture.get("note") or ""),
            }
        )

    station_entry = {
        "id": station_id,
        "name": str(station.get("name") or "真实工位"),
        "source": str(station.get("source") or "现场真实采集"),
        "dataset": str(station.get("dataset") or "CHANGE-REAL"),
        "synthetic": False,
        "coordinate_system": str(station.get("coordinate_system") or ""),
        "units": "m",
        "common_roi": roi,
        "registration_reference_rois": reference_rois or [],
        "exclude_rois": exclude_rois or [],
        "default_params": station.get("default_params")
        or {
            "voxel_mm": 20.0,
            "tolerance_mm": 60.0,
            "min_voxels": 8,
            "registration_mode": "pre_registered",
        },
        "default_baseline_id": str(
            next(
                (c["id"] for c in capture_entries if c["period"] == "T0"),
                "real-T0-baseline",
            )
        ),
        "default_rescan_id": str(
            next(
                (c["id"] for c in capture_entries if c["period"] == "T1"),
                "real-T1-static",
            )
        ),
        "demo_rescan_ids": {
            "static": str(
                next((c["id"] for c in capture_entries if c["period"] == "T1"), "")
            ),
            "change": str(
                next((c["id"] for c in capture_entries if c["period"] == "T2"), "")
            ),
        },
        "truth": None,
        "data_dir": STATION_DIR_REL,
        "required_files": REQUIRED_FILES,
        "note": str(station.get("note") or "真实工位三期采集。"),
    }
    return {"station": station_entry, "captures": capture_entries}, issues


def import_manifest(manifest_path: Path, *, dry_run: bool = False) -> dict:
    path = manifest_path if manifest_path.is_absolute() else (ROOT / manifest_path)
    if not path.is_file():
        raise SystemExit(f"清单文件不存在：{manifest_path}")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise SystemExit(f"清单 JSON 无效：{exc}")
    validated, issues = validate_manifest(manifest)
    if issues:
        print(json.dumps({"ok": False, "issues": issues}, ensure_ascii=False, indent=2))
        raise SystemExit(2)
    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "station": validated["station"]["id"],
            "captures": [item["id"] for item in validated["captures"]],
        }
    registry = ci.load_registry()
    station_entry = validated["station"]
    station_id = station_entry["id"]
    registry["stations"] = [
        item for item in registry["stations"] if item.get("id") != station_id
    ]
    registry["stations"].append(station_entry)
    # Replace existing captures of this imported station with the manifest captures.
    manifest_ids = {item["id"] for item in validated["captures"]}
    registry["captures"] = [
        item
        for item in registry["captures"]
        if not (item.get("station_id") == station_id and item.get("id") in manifest_ids)
    ]
    ci.save_registry(registry)
    registered = []
    for entry in validated["captures"]:
        try:
            registered.append(ci.register_capture(entry))
        except ci.ChangeValidationError as exc:
            print(
                json.dumps(
                    {"ok": False, "stage": exc.stage, "issues": exc.issues},
                    ensure_ascii=False,
                    indent=2,
                )
            )
            raise SystemExit(2)
    return {
        "ok": True,
        "station": station_id,
        "captures": [item["id"] for item in registered],
        "counts": {item["id"]: item.get("point_count") for item in registered},
        "registered_at": datetime.now(timezone.utc).isoformat(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prepare/import a real three-period change-inspection station"
    )
    parser.add_argument(
        "--prepare", action="store_true", help="创建待补采真实工位目录模板并登记工位"
    )
    parser.add_argument(
        "--manifest", type=str, default="", help="填写完成的三期采集清单 JSON"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="仅校验清单，不写入注册表"
    )
    args = parser.parse_args()
    if args.manifest:
        result = import_manifest(Path(args.manifest), dry_run=args.dry_run)
    else:
        result = prepare_pending(register=not args.dry_run)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
