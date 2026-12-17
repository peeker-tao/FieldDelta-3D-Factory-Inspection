from __future__ import annotations

import json
import io
import hashlib
import math
import os
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from . import change_inspection
from . import motion_demo
from . import occupancy_inspection
from . import gear_monitor
from .metric_localization import (
    DEFAULT_THRESHOLDS,
    THRESHOLD_RATIONALE,
    evaluate_two_view,
    merge_thresholds,
    project_point as metric_project_point,
    validate_metric_camera,
    verify_third_view,
)

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
DEMO_DIR = DATA_DIR / "demo"
EVIDENCE_DIR = DATA_DIR / "evidence"
FRONTEND_DIST = ROOT / "frontend" / "dist"
DB_PATH = DATA_DIR / "inspection.sqlite3"
DEMO_DIR.mkdir(parents=True, exist_ok=True)
EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="工业设备间三维巡检与红外异常定位系统", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def initialize_db() -> None:
    with db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS inspections (
                id TEXT PRIMARY KEY, device_id TEXT NOT NULL, anomaly_type TEXT NOT NULL,
                captured_at TEXT NOT NULL, evidence_path TEXT NOT NULL,
                status TEXT NOT NULL, x REAL, y REAL, z REAL,
                review_status TEXT NOT NULL DEFAULT '待复核', source TEXT NOT NULL,
                angle REAL, temperature REAL, reference_temperature REAL, delta REAL,
                details TEXT NOT NULL DEFAULT '{}'
            )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS submission_keys (
                client_key TEXT PRIMARY KEY,
                record_id TEXT NOT NULL,
                created_at TEXT NOT NULL
            )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS gear_runs (
                id TEXT PRIMARY KEY, video_id TEXT NOT NULL, device_id TEXT NOT NULL,
                scene_id TEXT NOT NULL, label TEXT, source TEXT,
                config TEXT NOT NULL, created_at TEXT NOT NULL,
                analysis_id TEXT, analysis_path TEXT, summary TEXT NOT NULL,
                event_record_ids TEXT NOT NULL DEFAULT '[]',
                client_request_id TEXT, reference TEXT, synthetic_truth TEXT
            )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS change_runs (
                id TEXT PRIMARY KEY, dedupe_key TEXT, station_id TEXT NOT NULL,
                baseline_capture_id TEXT NOT NULL, rescan_capture_id TEXT NOT NULL,
                label TEXT, params TEXT NOT NULL, common_roi TEXT NOT NULL,
                registration TEXT, baseline_transform TEXT, rescan_transform TEXT,
                reference_rois TEXT, exclude_rois TEXT, occluded_rois TEXT,
                status TEXT NOT NULL DEFAULT 'queued', progress TEXT NOT NULL DEFAULT '{}',
                error TEXT, summary TEXT NOT NULL DEFAULT '{}', report_path TEXT,
                changes_ply_path TEXT, preview_path TEXT,
                event_record_ids TEXT NOT NULL DEFAULT '[]', pairs TEXT NOT NULL DEFAULT '[]',
                client_request_id TEXT, created_at TEXT NOT NULL, completed_at TEXT,
                synthetic INTEGER NOT NULL DEFAULT 0,
                occupancy_mode INTEGER NOT NULL DEFAULT 0, baseline_version TEXT,
                threshold_version TEXT, occupancy_status TEXT, occupancy_meta TEXT
            )""")
        for column, ddl in (
            ("occupancy_mode", "occupancy_mode INTEGER NOT NULL DEFAULT 0"),
            ("baseline_version", "baseline_version TEXT"),
            ("threshold_version", "threshold_version TEXT"),
            ("occupancy_status", "occupancy_status TEXT"),
            ("occupancy_meta", "occupancy_meta TEXT"),
        ):
            existing_columns = {
                row[1]
                for row in conn.execute("PRAGMA table_info(change_runs)").fetchall()
            }
            if column not in existing_columns:
                conn.execute(f"ALTER TABLE change_runs ADD COLUMN {ddl}")
        conn.execute("""CREATE TABLE IF NOT EXISTS change_regions (
                id TEXT PRIMARY KEY, run_id TEXT NOT NULL, kind TEXT NOT NULL,
                label TEXT NOT NULL, center_x REAL, center_y REAL, center_z REAL,
                min_x REAL, min_y REAL, min_z REAL, max_x REAL, max_y REAL, max_z REAL,
                voxel_count INTEGER, params TEXT, review_status TEXT NOT NULL DEFAULT '待复核',
                pending_review INTEGER NOT NULL DEFAULT 0, pending_reason TEXT,
                visibility TEXT, record_id TEXT, evidence TEXT, note TEXT, reviewed_at TEXT
            )""")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_change_regions_run ON change_regions(run_id)"
        )


@app.on_event("startup")
def startup() -> None:
    initialize_db()


class ReviewRequest(BaseModel):
    review_status: str = Field(pattern="^(待复核|已完成)$")


class GaugeRequest(BaseModel):
    image_path: str
    device_id: str = "仪表-01"
    roi: list[int] | None = None
    center: list[int] | None = None
    normal_angle_range: list[float] = [35.0, 145.0]
    camera_pose: list[list[float]] | None = None
    intrinsics: list[list[float]] | None = None
    depth_path: str | None = None
    depth_transform_path: str | None = None
    depth_index: int = 0
    confidence_threshold: float = 1.0
    demo_mode: bool = False
    origin: str = "RGB"


class ThermalRequest(BaseModel):
    image_path: str
    device_id: str = "泵体-01"
    rgb_image_path: str | None = None
    temperature_matrix_path: str | None = None
    roi: list[int] | None = None
    reference_roi: list[int] | None = None
    demo_mode: bool = False
    origin: str = "thermal"


class KeyframeInspectionRequest(BaseModel):
    frame_index: int
    pixel_x: float
    pixel_y: float
    client_request_id: str | None = None
    device_id: str = "IRIS-ZoneA-设备点"
    anomaly_type: str = "设备巡检点"
    device_kind: str = "设备"
    note: str | None = None
    confidence_threshold: float = 1.0


class TwoViewInspectionRequest(BaseModel):
    frame_a: int
    pixel_a_x: float
    pixel_a_y: float
    frame_b: int
    pixel_b_x: float
    pixel_b_y: float
    device_id: str = "IRIS-ZoneA-双视角点"
    anomaly_type: str = "双视角同部位定位"
    device_kind: str = "设备"
    note: str | None = None
    thresholds: dict[str, float] | None = None
    verify_frame: int | None = None
    verify_pixel_x: float | None = None
    verify_pixel_y: float | None = None
    client_request_id: str | None = None


class PairedInspectionRequest(BaseModel):
    rgb_image_path: str
    thermal_image_path: str
    device_id: str
    gauge_roi: list[int] | None = None
    gauge_center: list[int] | None = None
    normal_angle_range: list[float] = [35.0, 145.0]
    thermal_roi: list[int] | None = None
    reference_roi: list[int] | None = None
    temperature_matrix_path: str | None = None
    camera_pose: list[list[float]] | None = None
    intrinsics: list[list[float]] | None = None
    depth_path: str | None = None
    depth_transform_path: str | None = None
    depth_index: int = 0
    demo_mode: bool = False


class GearReferenceInput(BaseModel):
    timestamps_s: list[float]
    rpm: list[float]
    label: str | None = None


class GearRunRequest(BaseModel):
    video_id: str
    device_id: str | None = None
    config: dict[str, Any] | None = None
    reference: GearReferenceInput | None = None
    client_request_id: str | None = None
    label: str | None = None
    include_timeline: bool = True


class GearImportRequest(BaseModel):
    path: str
    label: str | None = None
    source: str | None = None
    notes: str | None = None
    config: dict[str, Any] | None = None


class ChangeRunRequest(BaseModel):
    station_id: str | None = None
    baseline_capture_id: str
    rescan_capture_id: str
    common_roi: list[float] | None = None
    registration_mode: str | None = None
    registration_reference_rois: list[dict[str, Any]] | None = None
    exclude_rois: list[dict[str, Any]] | None = None
    occluded_rois: list[dict[str, Any]] | None = None
    baseline_transform: dict[str, Any] | None = None
    rescan_transform: dict[str, Any] | None = None
    voxel_mm: float | None = None
    tolerance_mm: float | None = None
    min_voxels: int | None = None
    max_registration_p90_m: float | None = None
    visibility_check: bool | None = None
    label: str | None = None
    client_request_id: str | None = None
    occupancy_mode: bool = False
    occupancy_snapshot: dict[str, Any] | None = None
    occupancy_meta: dict[str, Any] | None = None


class ChangeRegionReviewRequest(BaseModel):
    review_status: str = Field(pattern="^(待复核|确认占用|判为误报|需补拍|确认变化)$")


class OccupancyInspectRequest(BaseModel):
    station_id: str
    rescan_capture_id: str
    client_request_id: str | None = None
    label: str | None = None
    note: str | None = None
    voxel_mm: float | None = None
    tolerance_mm: float | None = None
    min_voxels: int | None = None
    registration_mode: str | None = None
    max_registration_p90_m: float | None = None
    visibility_check: bool | None = None


class OccupancyBaselineRequest(BaseModel):
    capture_id: str
    label: str | None = None
    note: str | None = None
    confirm: bool = False
    activate: bool = True
    confirmed_by: str | None = None


class ChangeMovePairRequest(BaseModel):
    added_region_id: str
    removed_region_id: str
    note: str | None = None


class ChangeCaptureCreate(BaseModel):
    id: str | None = None
    station_id: str
    period: str = "T1"
    label: str
    acquired_at: str | None = None
    source: str | None = None
    dataset: str | None = None
    device_type: str | None = None
    route: str | None = None
    standpoint: str | None = None
    independent_rescan: bool = False
    acquisition_id: str | None = None
    same_period_group: str | None = None
    synthetic: bool = False
    point_cloud: str
    photos: list[str] | None = None
    coordinate_system: str | None = None
    units: str = "m"
    camera_poses: list[dict[str, Any]] | None = None
    occluded_rois: list[dict[str, Any]] | None = None
    transform: dict[str, Any] | None = None
    measurement: dict[str, Any] | None = None
    note: str | None = None


class ChangeThresholdSaveRequest(BaseModel):
    source_run_id: str
    note: str | None = None


def store_record(record: dict[str, Any]) -> dict[str, Any]:
    with db() as conn:
        conn.execute(
            """INSERT INTO inspections
            (id, device_id, anomaly_type, captured_at, evidence_path, status, x, y, z,
             review_status, source, angle, temperature, reference_temperature, delta, details)
            VALUES (:id,:device_id,:anomaly_type,:captured_at,:evidence_path,:status,:x,:y,:z,
             :review_status,:source,:angle,:temperature,:reference_temperature,:delta,:details)""",
            {
                **record,
                "details": json.dumps(record.get("details", {}), ensure_ascii=False),
            },
        )
    return record


def row_to_record(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["details"] = json.loads(item["details"] or "{}")
    return item


def normalize_client_key(value: str | None) -> str | None:
    if value is None:
        return None
    key = value.strip()
    if not key:
        return None
    if len(key) > 128:
        raise HTTPException(
            status_code=422, detail="client_request_id 长度不能超过 128"
        )
    return key


def lookup_submission_record(client_key: str | None) -> dict[str, Any] | None:
    """Return the existing record for a retried submission key (idempotency)."""
    if not client_key:
        return None
    with db() as conn:
        row = conn.execute(
            "SELECT record_id FROM submission_keys WHERE client_key=?", (client_key,)
        ).fetchone()
        if row is None:
            return None
        existing = conn.execute(
            "SELECT * FROM inspections WHERE id=?", (row["record_id"],)
        ).fetchone()
    if existing is None:
        return None
    record = row_to_record(existing)
    record["details"]["idempotent_replay"] = True
    return record


def remember_submission(client_key: str | None, record_id: str) -> None:
    if not client_key:
        return
    with db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO submission_keys (client_key, record_id, created_at) VALUES (?,?,?)",
            (client_key, record_id, datetime.now(timezone.utc).isoformat()),
        )


def read_image(image_path: str) -> np.ndarray:
    candidate = (ROOT / image_path).resolve()
    if not candidate.is_relative_to(ROOT.resolve()) or not candidate.is_file():
        raise HTTPException(status_code=404, detail="图像文件不存在或路径无效")
    image = cv2.imread(str(candidate), cv2.IMREAD_COLOR)
    if image is None:
        raise HTTPException(status_code=400, detail="无法读取图像")
    return image


def save_evidence(image: np.ndarray, prefix: str) -> str:
    name = f"{prefix}_{uuid.uuid4().hex[:10]}.jpg"
    cv2.imwrite(str(EVIDENCE_DIR / name), image, [cv2.IMWRITE_JPEG_QUALITY, 90])
    return f"data/evidence/{name}"


def rotate_point(
    angle_deg: float, center: tuple[int, int], radius: int
) -> tuple[int, int]:
    radians = math.radians(angle_deg)
    return center[0] + int(radius * math.cos(radians)), center[1] - int(
        radius * math.sin(radians)
    )


def detect_needle(
    image: np.ndarray, roi: list[int] | None, center_override: list[int] | None
) -> tuple[float | None, np.ndarray, str]:
    annotated = image.copy()
    height, width = image.shape[:2]
    x, y, w, h = roi if roi and len(roi) == 4 else [0, 0, width, height]
    x, y = max(0, x), max(0, y)
    w, h = min(width - x, w), min(height - y, h)
    crop = image[y : y + h, x : x + w]
    if crop.size == 0:
        return None, annotated, "识别失败：ROI 无效"
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 35, 110)
    lines = cv2.HoughLinesP(
        edges,
        1,
        np.pi / 180,
        threshold=max(20, min(w, h) // 5),
        minLineLength=max(18, min(w, h) // 5),
        maxLineGap=max(8, min(w, h) // 12),
    )
    if center_override and len(center_override) == 2:
        cx, cy = center_override[0] - x, center_override[1] - y
    else:
        circles = cv2.HoughCircles(
            cv2.medianBlur(gray, 5),
            cv2.HOUGH_GRADIENT,
            1.2,
            minDist=max(20, min(w, h) // 2),
            param1=100,
            param2=35,
            minRadius=max(10, min(w, h) // 5),
            maxRadius=max(12, min(w, h) // 2),
        )
        if circles is not None:
            cx, cy, _ = max(circles[0], key=lambda c: c[2])
            cx, cy = int(cx), int(cy)
        else:
            cx, cy = w // 2, h // 2
    candidates: list[tuple[float, float, int, int]] = []
    if lines is not None:
        # OpenCV builds differ: HoughLinesP returns either (N, 1, 4) or (N, 4).
        for x1, y1, x2, y2 in np.asarray(lines).reshape(-1, 4):
            p1 = np.array([x1, y1], dtype=float)
            p2 = np.array([x2, y2], dtype=float)
            center = np.array([cx, cy], dtype=float)
            d1, d2 = np.linalg.norm(p1 - center), np.linalg.norm(p2 - center)
            length = np.linalg.norm(p1 - p2)
            if length < min(w, h) * 0.18:
                continue
            tip = p1 if d1 > d2 else p2
            base = p2 if d1 > d2 else p1
            if min(d1, d2) > min(w, h) * 0.22:
                continue
            # Clockwise image coordinates are converted to a conventional gauge angle.
            angle = (math.degrees(math.atan2(-(tip[1] - cy), tip[0] - cx)) + 360) % 360
            score = length / (1 + min(d1, d2))
            candidates.append((score, angle, int(tip[0]), int(tip[1])))
    if not candidates:
        return None, annotated, "识别失败：未检测到有效指针"
    _, angle, tx, ty = max(candidates, key=lambda item: item[0])
    cv2.rectangle(annotated, (x, y), (x + w, y + h), (42, 201, 168), 2)
    cv2.circle(annotated, (x + cx, y + cy), 5, (245, 180, 55), -1)
    cv2.line(annotated, (x + cx, y + cy), (x + tx, y + ty), (60, 75, 255), 3)
    cv2.putText(
        annotated,
        f"{angle:.1f} deg",
        (x + 12, y + 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.8,
        (60, 75, 255),
        2,
    )
    return angle, annotated, "识别成功"


def project_gauge_point(
    angle: float,
    image_shape: tuple[int, ...],
    roi: list[int] | None,
    center: list[int] | None,
    intrinsics: list[list[float]] | None,
    camera_pose: list[list[float]] | None,
    depth_path: str | None,
    depth_index: int = 0,
    confidence_threshold: float = 1.0,
    target_pixel: list[int] | None = None,
    depth_transform_path: str | None = None,
) -> tuple[list[float] | None, str]:
    if not depth_path:
        return None, "待定位：缺少深度缓存"
    if not depth_path.startswith("data/scenes/"):
        return None, "待定位：深度缓存路径无效"
    if Path(depth_path).suffix != ".npz" and (not intrinsics or not camera_pose):
        return None, "待定位：缺少相机位姿或内参"
    depth_file = (ROOT / depth_path).resolve()
    if (
        not depth_file.is_relative_to((ROOT / "data" / "scenes").resolve())
        or not depth_file.is_file()
    ):
        return None, "待定位：深度缓存不可用"
    if depth_file.suffix == ".npz":
        if not depth_file.is_file():
            return None, "待定位：深度缓存无效"
        try:
            with np.load(depth_file, allow_pickle=False) as cache:
                depth_stack = cache["depth"]
                conf_stack = cache["depth_confidence"]
                k_stack = cache["intrinsics"]
                pose_stack = cache["extrinsics"]
                if (
                    not 0
                    <= depth_index
                    < min(
                        len(depth_stack), len(conf_stack), len(k_stack), len(pose_stack)
                    )
                ):
                    return None, "待定位：深度帧索引无效"
                depth = np.asarray(depth_stack[depth_index], dtype=np.float32)
                confidence = np.asarray(conf_stack[depth_index], dtype=np.float32)
                intrinsics_array = np.asarray(k_stack[depth_index], dtype=float)
                extrinsics = np.asarray(pose_stack[depth_index], dtype=float)
                if depth.ndim == 3 and depth.shape[-1] == 1:
                    depth = depth[..., 0]
                if confidence.ndim == 3 and confidence.shape[-1] == 1:
                    confidence = confidence[..., 0]
                cache_manifest_path = depth_file.parent / "pixel_transforms.json"
                camera_records = (
                    json.loads(cache_manifest_path.read_text(encoding="utf-8"))
                    if cache_manifest_path.is_file()
                    else []
                )
                frame_transform = (
                    camera_records[depth_index].get("preprocess", {})
                    if depth_index < len(camera_records)
                    else {}
                )
        except (OSError, KeyError, ValueError):
            return None, "待定位：深度缓存格式无效"
        if confidence.shape != depth.shape:
            return None, "待定位：深度与置信度尺寸不一致"
    else:
        try:
            depth = np.load(depth_file, allow_pickle=False)
        except (OSError, ValueError):
            return None, "待定位：深度缓存格式无效"
        confidence = None
        intrinsics_array = np.asarray(intrinsics, dtype=float)
        extrinsics = np.asarray(camera_pose, dtype=float)
        frame_transform = {}
        if depth_transform_path:
            transform_file = (ROOT / depth_transform_path).resolve()
            if (
                not transform_file.is_relative_to((ROOT / "data" / "scenes").resolve())
                or not transform_file.is_file()
            ):
                return None, "待定位：像素变换清单不可用"
            try:
                frame_transform = json.loads(transform_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None, "待定位：像素变换清单格式无效"
    if isinstance(frame_transform, list):
        frame_transform = (
            frame_transform[depth_index].get("preprocess", {})
            if 0 <= depth_index < len(frame_transform)
            else {}
        )
    if not np.all(np.isfinite(intrinsics_array)) or not np.all(np.isfinite(extrinsics)):
        return None, "待定位：相机内外参包含无效值"
    h, w = image_shape[:2]
    x, y, rw, rh = roi if roi else [0, 0, w, h]
    original_pixel = (
        target_pixel
        if target_pixel
        else (center if center else [x + rw // 2, y + rh // 2])
    )
    cx, cy = int(original_pixel[0]), int(original_pixel[1])
    if not (0 <= cx < w and 0 <= cy < h):
        return None, "待定位：检测像素超出原图范围"
    if depth.ndim != 2:
        return None, "待定位：深度缓存维度无效"
    if depth.shape != (h, w):
        original_width = int(frame_transform.get("original_width", w))
        original_height = int(frame_transform.get("original_height", h))
        if (original_width, original_height) != (w, h):
            return None, "待定位：图像尺寸与建图关键帧不一致"
        scale_x = float(frame_transform.get("scale_x", 1.0))
        scale_y = float(frame_transform.get("scale_y", 1.0))
        pad_left = int(frame_transform.get("pad_left", 0))
        pad_top = int(frame_transform.get("pad_top", 0))
        cx = int(round(cx * scale_x + pad_left))
        cy = int(round(cy * scale_y + pad_top))
        if not (0 <= cx < depth.shape[1] and 0 <= cy < depth.shape[0]):
            return None, "待定位：关键帧像素变换后超出深度范围"
    else:
        cx, cy = int(original_pixel[0]), int(original_pixel[1])
    if depth.ndim != 2 or not (0 <= cy < depth.shape[0] and 0 <= cx < depth.shape[1]):
        return None, "待定位：无有效深度"
    z = float(depth[cy, cx])
    if not np.isfinite(z) or z <= 0:
        return None, "待定位：无有效深度"
    if confidence is not None and (
        not np.isfinite(confidence[cy, cx]) or confidence[cy, cx] < confidence_threshold
    ):
        return None, "待定位：深度置信度不足"
    if intrinsics_array.shape != (3, 3) or extrinsics.shape not in ((3, 4), (4, 4)):
        return None, "待定位：相机内外参矩阵格式无效"
    if abs(float(np.linalg.det(intrinsics_array))) < 1e-10:
        return None, "待定位：相机内参不可逆"
    k = intrinsics_array
    pixel = np.array([cx, cy, 1.0])
    camera_xyz = np.linalg.inv(k) @ pixel * z
    pose = np.eye(4)
    pose[:3, :4] = extrinsics[:3, :4]
    # VGGT's extrinsics are camera-from-world; invert to recover the scene-space point.
    world = np.linalg.inv(pose) @ np.array([*camera_xyz, 1.0])
    return [round(float(v), 4) for v in world[:3]], "已定位"


@app.get("/api/health")
def health() -> dict[str, Any]:
    has_vggt_scene = (DATA_DIR / "scenes").exists() and any(
        (DATA_DIR / "scenes").glob("*/scene.json")
    )
    active_scene_id = None
    try:
        active_scene_id = (scene() or {}).get("scene_id")
    except HTTPException:
        active_scene_id = None
    return {
        "status": "ok",
        "mode": "cached-vggt" if has_vggt_scene else "simulated-demo",
        "vggt_available": has_vggt_scene,
        "scene_id": active_scene_id,
        "message": (
            "已存在 VGGT 场景缓存"
            if has_vggt_scene
            else "当前为模拟样例闭环；配置模型与图像后可启用建图任务"
        ),
    }


@app.get("/favicon.ico")
def favicon():
    return Response(status_code=204)


@app.get("/api/scene")
def scene() -> dict[str, Any]:
    scene_root = DATA_DIR / "scenes"
    if scene_root.exists():
        manifests = sorted(
            scene_root.glob("*/scene.json"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        selected_manifest = None
        for manifest_path in manifests:
            try:
                if manifest_path.parent.name.startswith("_"):
                    # Working/experimental directories are never auto-selected.
                    continue
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                if manifest.get("experimental"):
                    continue
                point_cloud_ref = Path(str(manifest.get("point_cloud", "")))
                cloud = (
                    (ROOT / point_cloud_ref).resolve()
                    if point_cloud_ref.parts[:2] == ("data", "scenes")
                    else (manifest_path.parent / point_cloud_ref).resolve()
                )
                cache_path = manifest.get("depth_cache")
                cache_ref = Path(str(cache_path)) if cache_path is not None else None
                cache_file = (
                    (
                        (ROOT / cache_ref).resolve()
                        if cache_ref and cache_ref.parts[:2] == ("data", "scenes")
                        else (manifest_path.parent / cache_ref).resolve()
                    )
                    if cache_ref
                    else None
                )
                cache_valid = (
                    cache_file is not None
                    and cache_file.is_file()
                    and cache_file.is_relative_to((ROOT / "data" / "scenes").resolve())
                )
                cache_ref_valid = cache_ref is not None and cache_ref.parts[:2] == (
                    "data",
                    "scenes",
                )
                transforms_ref = Path(str(manifest.get("pixel_transforms", "")))
                transforms_file = (
                    (manifest_path.parent / transforms_ref).resolve()
                    if transforms_ref.name
                    else None
                )
                transforms_valid = (
                    transforms_file is not None
                    and transforms_file.is_file()
                    and transforms_file.is_relative_to(
                        (ROOT / "data" / "scenes").resolve()
                    )
                )
                if (
                    cloud.is_file()
                    and cloud.is_relative_to((ROOT / "data" / "scenes").resolve())
                    and cache_valid
                    and cache_ref_valid
                    and transforms_valid
                ):
                    manifest["asset_base"] = (
                        f"/data/scenes/{manifest_path.parent.name}/"
                    )
                    manifest["scene_dir"] = f"data/scenes/{manifest_path.parent.name}"
                    manifest["scene_id"] = (
                        manifest.get("scene_id") or manifest_path.parent.name
                    )
                    manifest.setdefault("devices", [])
                    selected_manifest = manifest
                    break
            except (OSError, ValueError, TypeError):
                continue
        if selected_manifest is not None:
            return selected_manifest
        if manifests:
            raise HTTPException(
                status_code=409,
                detail="找到场景清单，但 PLY 或深度缓存缺失；拒绝静默回退到模拟场景",
            )
    path = DEMO_DIR / "scene.json"
    if not path.exists():
        raise HTTPException(
            status_code=404, detail="演示场景未生成，请先运行 scripts/generate_demo.py"
        )
    return json.loads(path.read_text(encoding="utf-8"))


@app.get("/api/scene/manifest")
def scene_manifest() -> dict[str, Any]:
    manifest = scene()
    if not manifest.get("scene_dir"):
        return manifest
    manifest_file = ROOT / str(manifest["scene_dir"]) / "scene.json"
    if (
        not manifest_file.resolve().is_relative_to((ROOT / "data" / "scenes").resolve())
        or not manifest_file.is_file()
    ):
        raise HTTPException(status_code=404, detail="场景清单文件不可用")
    return json.loads(manifest_file.read_text(encoding="utf-8"))


@app.get("/api/scene/cameras")
def scene_cameras() -> list[dict[str, Any]]:
    manifest = scene_manifest()
    cameras = manifest.get("cameras")
    if not isinstance(cameras, list):
        raise HTTPException(status_code=404, detail="当前场景没有逐帧相机参数清单")
    return cameras


@app.get("/api/scene/point-cloud")
def point_cloud() -> FileResponse:
    manifest = scene()
    point_cloud_ref = Path(str(manifest.get("point_cloud", "")))
    if not point_cloud_ref.name:
        raise HTTPException(status_code=404, detail="场景清单没有点云资产路径")
    candidate = (
        (ROOT / point_cloud_ref).resolve()
        if point_cloud_ref.parts[:2] == ("data", "scenes")
        else (DATA_DIR / "demo" / point_cloud_ref.name).resolve()
    )
    if not candidate.is_relative_to(ROOT.resolve()) or not candidate.is_file():
        raise HTTPException(status_code=404, detail="场景点云文件不存在")
    return FileResponse(
        candidate, media_type="application/octet-stream", filename=candidate.name
    )


@app.get("/api/scene/source-image/{frame_index}")
def scene_source_image(frame_index: int) -> FileResponse:
    cameras = scene_cameras()
    if not 0 <= frame_index < len(cameras):
        raise HTTPException(status_code=404, detail="相机帧索引无效")
    image_ref = Path(str(cameras[frame_index].get("image", "")))
    source_path = (
        (ROOT / image_ref).resolve()
        if not image_ref.is_absolute()
        else image_ref.resolve()
    )
    raw_root = (ROOT / "data" / "raw").resolve()
    if not str(cameras[frame_index].get("image", "")):
        raise HTTPException(
            status_code=404,
            detail="源图保存在工程外，需重新导入或复制到 data/raw 后建图",
        )
    if source_path.is_relative_to(raw_root) and source_path.is_file():
        return FileResponse(source_path)
    if source_path.is_relative_to(EVIDENCE_DIR.resolve()) and source_path.is_file():
        return FileResponse(source_path)
    if (
        source_path.is_relative_to((DATA_DIR / "scenes").resolve())
        and source_path.is_file()
    ):
        return FileResponse(source_path)
    cache_manifest = scene()
    transforms_path = (
        ROOT / str(cache_manifest.get("scene_dir", "")) / "pixel_transforms.json"
    ).resolve()
    try:
        transforms = json.loads(transforms_path.read_text(encoding="utf-8"))
        fallback_path = Path(str(transforms[frame_index].get("image", ""))).resolve()
    except (OSError, ValueError, IndexError, TypeError):
        raise HTTPException(
            status_code=404, detail="真实建图原图不在允许的数据目录或已不可用"
        )
    if (
        not fallback_path.is_relative_to((ROOT / "data" / "evidence").resolve())
        or not fallback_path.is_file()
    ):
        raise HTTPException(
            status_code=404, detail="真实建图原图不在允许的数据目录或已不可用"
        )
    return FileResponse(fallback_path)


@app.get("/api/scene/reference-lidar")
def reference_lidar() -> FileResponse:
    manifest = scene()
    reference = manifest.get("reference_lidar")
    if not isinstance(reference, dict) or not reference.get("path"):
        raise HTTPException(status_code=404, detail="当前场景没有配置 LiDAR 参考点云")
    reference_ref = Path(str(reference["path"]))
    candidate = (
        (ROOT / reference_ref).resolve()
        if reference_ref.parts[:2] == ("data", "scenes")
        else (ROOT / str(manifest.get("scene_dir", "")) / reference_ref).resolve()
    )
    if (
        not candidate.is_relative_to((DATA_DIR / "scenes").resolve())
        or not candidate.is_file()
    ):
        raise HTTPException(status_code=404, detail="LiDAR 参考点云文件不存在")
    return FileResponse(
        candidate, media_type="application/octet-stream", filename=candidate.name
    )


@app.get("/api/scene/depth-frame/{frame_index}")
def scene_depth_frame(frame_index: int) -> FileResponse:
    manifest = scene_manifest()
    cache_ref = Path(str(manifest.get("depth_cache", "")))
    if cache_ref.parts[:2] != ("data", "scenes") or cache_ref.suffix != ".npz":
        raise HTTPException(status_code=404, detail="当前场景没有深度缓存")
    cache_path = (ROOT / cache_ref).resolve()
    if (
        not cache_path.is_relative_to((ROOT / "data" / "scenes").resolve())
        or not cache_path.is_file()
    ):
        raise HTTPException(status_code=404, detail="深度缓存文件无效")
    try:
        with np.load(cache_path, allow_pickle=False) as cache:
            depth_stack = cache["depth"]
            confidence_stack = cache["depth_confidence"]
            if not 0 <= frame_index < min(len(depth_stack), len(confidence_stack)):
                raise HTTPException(status_code=404, detail="深度帧索引无效")
            depth = np.asarray(depth_stack[frame_index], dtype=np.float32)
            confidence = np.asarray(confidence_stack[frame_index], dtype=np.float32)
        if depth.ndim == 3 and depth.shape[-1] == 1:
            depth = depth[..., 0]
        if confidence.ndim == 3 and confidence.shape[-1] == 1:
            confidence = confidence[..., 0]
        payload = io.BytesIO()
        np.savez_compressed(payload, depth=depth, confidence=confidence)
        payload.seek(0)
    except (OSError, KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="深度缓存无法读取") from exc
    return Response(
        content=payload.getvalue(),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename=depth-frame-{frame_index}.npz"
        },
    )


@app.get("/api/scene/depth-cache")
def depth_cache() -> FileResponse:
    manifest = scene()
    cache_ref = Path(str(manifest.get("depth_cache", "")))
    if not manifest.get("scene_dir") or cache_ref.suffix != ".npz":
        raise HTTPException(status_code=404, detail="当前场景没有可用的 VGGT 深度缓存")
    if cache_ref.parts[:2] != ("data", "scenes"):
        raise HTTPException(status_code=404, detail="VGGT 深度缓存路径无效")
    candidate = (ROOT / str(manifest["scene_dir"]) / cache_ref.name).resolve()
    if (
        not candidate.is_relative_to((ROOT / "data" / "scenes").resolve())
        or not candidate.is_file()
    ):
        raise HTTPException(status_code=404, detail="VGGT 深度缓存不存在")
    return FileResponse(
        candidate, media_type="application/octet-stream", filename=candidate.name
    )


@app.post("/api/upload")
async def upload_image(file: UploadFile = File(...)) -> dict[str, str]:
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=415, detail="仅支持上传图像文件")
    content = await file.read()
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="图像不能超过 20 MB")
    if not content:
        raise HTTPException(status_code=400, detail="上传图像不能为空")
    decoded = cv2.imdecode(np.frombuffer(content, dtype=np.uint8), cv2.IMREAD_COLOR)
    if decoded is None:
        raise HTTPException(status_code=400, detail="上传内容不是可读取的图像")
    name = f"upload_{uuid.uuid4().hex[:12]}.jpg"
    path = EVIDENCE_DIR / name
    if not cv2.imwrite(str(path), decoded):
        path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail="无法保存上传图像")
    return {"path": f"data/evidence/{name}"}


@app.post("/api/upload/temperature-matrix")
async def upload_temperature_matrix(file: UploadFile = File(...)) -> dict[str, str]:
    if Path(file.filename or "").suffix.lower() != ".npy":
        raise HTTPException(
            status_code=415, detail="温度矩阵目前仅支持 .npy float32 文件"
        )
    content = await file.read()
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="温度矩阵不能超过 20 MB")
    if not content:
        raise HTTPException(status_code=400, detail="温度矩阵不能为空")
    name = f"temperature_{uuid.uuid4().hex[:12]}.npy"
    path = EVIDENCE_DIR / name
    path.write_bytes(content)
    try:
        matrix = np.load(path, allow_pickle=False)
        if matrix.ndim != 2 or not np.issubdtype(matrix.dtype, np.number):
            raise ValueError("温度矩阵必须是二维数值数组")
        if matrix.size > 20_000_000 or not np.isfinite(matrix).any():
            raise ValueError("矩阵尺寸过大或不含有效温度值")
        if matrix.dtype != np.float32:
            matrix = matrix.astype(np.float32)
            np.save(path, matrix, allow_pickle=False)
    except (OSError, ValueError) as exc:
        path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"温度矩阵无效：{exc}") from exc
    return {
        "path": f"data/evidence/{name}",
        "shape": f"{matrix.shape[1]}×{matrix.shape[0]}",
    }


@app.get("/api/inspections")
def inspections() -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM inspections ORDER BY captured_at DESC"
        ).fetchall()
    return [serialize_record(row_to_record(row)) for row in rows]


@app.get("/api/inspections/alerts")
def alerts() -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM inspections WHERE status NOT IN (?, ?) ORDER BY captured_at DESC",
            ("正常", "无候选热点"),
        ).fetchall()
    return [serialize_record(row_to_record(row)) for row in rows]


def serialize_record(record: dict[str, Any]) -> dict[str, Any]:
    detail = record.get("details", {})
    if detail.get("source_original_path"):
        detail["source_original_path"] = "(retained internally)"
    return record


@app.get("/api/inspections/summary")
def inspection_summary() -> dict[str, int]:
    with db() as conn:
        total = conn.execute("SELECT COUNT(*) FROM inspections").fetchone()[0]
        alerts_count = conn.execute(
            "SELECT COUNT(*) FROM inspections WHERE status NOT IN (?, ?)",
            ("正常", "无候选热点"),
        ).fetchone()[0]
        reviewed = conn.execute(
            "SELECT COUNT(*) FROM inspections WHERE review_status = ?", ("已完成",)
        ).fetchone()[0]
    return {"total": total, "alerts": alerts_count, "reviewed": reviewed}


@app.post("/api/demo/reset")
def reset_demo_records() -> dict[str, int]:
    with db() as conn:
        cursor = conn.execute("DELETE FROM inspections WHERE source = ?", ("模拟样例",))
    return {"deleted": cursor.rowcount}


@app.post("/api/inspections/keyframe")
def inspect_keyframe(request: KeyframeInspectionRequest) -> dict[str, Any]:
    """Create an inspection point by clicking a VGGT keyframe image."""
    client_key = normalize_client_key(request.client_request_id)
    replayed = lookup_submission_record(client_key)
    if replayed is not None:
        return replayed
    manifest = scene()
    if manifest.get("demo") or not manifest.get("scene_dir"):
        raise HTTPException(
            status_code=409, detail="当前不是真实 VGGT 场景，无法按关键帧定位"
        )
    cameras = manifest.get("cameras")
    if not isinstance(cameras, list) or not cameras:
        raise HTTPException(status_code=404, detail="当前场景没有关键帧相机参数")
    if not 0 <= request.frame_index < len(cameras):
        raise HTTPException(status_code=404, detail="关键帧索引无效")
    if not math.isfinite(request.pixel_x) or not math.isfinite(request.pixel_y):
        raise HTTPException(status_code=422, detail="点击像素必须为有效数值")
    if request.confidence_threshold < 0 or not math.isfinite(
        request.confidence_threshold
    ):
        raise HTTPException(status_code=422, detail="置信度阈值必须为非负数")
    camera = cameras[request.frame_index]
    image_ref = str(camera.get("image", ""))
    if not image_ref:
        raise HTTPException(status_code=404, detail="关键帧源图路径不可用")
    image_rel = Path(image_ref)
    if image_rel.is_absolute():
        raise HTTPException(status_code=400, detail="关键帧源图必须位于项目数据目录")
    image_file = (ROOT / image_rel).resolve()
    scenes_root = (DATA_DIR / "scenes").resolve()
    if not image_file.is_relative_to(ROOT.resolve()) or not image_file.is_file():
        raise HTTPException(status_code=404, detail="关键帧源图文件不存在")
    image = cv2.imread(str(image_file), cv2.IMREAD_COLOR)
    if image is None:
        raise HTTPException(status_code=400, detail="无法读取关键帧源图")
    height, width = image.shape[:2]
    pixel_x, pixel_y = float(request.pixel_x), float(request.pixel_y)
    if not (0 <= pixel_x < width and 0 <= pixel_y < height):
        raise HTTPException(status_code=422, detail="点击位置超出关键帧原图范围")
    rounded_x, rounded_y = int(round(pixel_x)), int(round(pixel_y))
    transforms_path = Path(str(manifest.get("scene_dir", ""))) / "pixel_transforms.json"
    transform: dict[str, Any] = {}
    try:
        records = json.loads((ROOT / transforms_path).read_text(encoding="utf-8"))
        if isinstance(records, list) and request.frame_index < len(records):
            transform = records[request.frame_index].get("preprocess", {}) or {}
    except (OSError, ValueError, TypeError):
        transform = {}
    depth_cache_ref = str(manifest.get("depth_cache", ""))
    depth_x = depth_y = None
    depth_value = confidence_value = None
    depth_shape = None
    if depth_cache_ref.startswith("data/scenes/"):
        cache_file = (ROOT / depth_cache_ref).resolve()
        if cache_file.is_file():
            try:
                with np.load(cache_file, allow_pickle=False) as cache:
                    depth_stack = cache["depth"]
                    depth_frame = np.asarray(depth_stack[request.frame_index])
                    if depth_frame.ndim == 3 and depth_frame.shape[-1] == 1:
                        depth_frame = depth_frame[..., 0]
                    depth_shape = list(depth_frame.shape)
                    if depth_frame.shape != (height, width):
                        scale_x = float(transform.get("scale_x", 1.0))
                        scale_y = float(transform.get("scale_y", 1.0))
                        depth_x = int(
                            round(
                                rounded_x * scale_x + int(transform.get("pad_left", 0))
                            )
                        )
                        depth_y = int(
                            round(
                                rounded_y * scale_y + int(transform.get("pad_top", 0))
                            )
                        )
                    else:
                        depth_x, depth_y = rounded_x, rounded_y
                    if (
                        0 <= depth_x < depth_frame.shape[1]
                        and 0 <= depth_y < depth_frame.shape[0]
                    ):
                        depth_value = round(float(depth_frame[depth_y, depth_x]), 4)
                    confidence_stack = cache.get("depth_confidence")
                    if confidence_stack is not None:
                        confidence_frame = np.asarray(
                            confidence_stack[request.frame_index]
                        )
                        if (
                            confidence_frame.ndim == 3
                            and confidence_frame.shape[-1] == 1
                        ):
                            confidence_frame = confidence_frame[..., 0]
                        if (
                            0 <= depth_x < confidence_frame.shape[1]
                            and 0 <= depth_y < confidence_frame.shape[0]
                        ):
                            confidence_value = round(
                                float(confidence_frame[depth_y, depth_x]), 4
                            )
            except (OSError, KeyError, ValueError, IndexError):
                depth_shape = None
    point, localization = project_gauge_point(
        0.0,
        image.shape,
        None,
        None,
        None,
        None,
        depth_cache_ref,
        request.frame_index,
        request.confidence_threshold,
        [rounded_x, rounded_y],
    )
    status = "已定位" if point is not None else "待定位"
    # Prefer the scenario-local keyframe copy so static evidence can always be shown.
    evidence_rel = (
        image_file.relative_to(ROOT).as_posix()
        if image_file.is_relative_to(scenes_root)
        else None
    )
    if evidence_rel is None:
        evidence_name = f"keyframe_{uuid.uuid4().hex[:10]}.jpg"
        if not cv2.imwrite(
            str(EVIDENCE_DIR / evidence_name),
            image,
            [cv2.IMWRITE_JPEG_QUALITY, 90],
        ):
            raise HTTPException(status_code=500, detail="无法保存关键帧证据")
        evidence_rel = f"data/evidence/{evidence_name}"
    record = store_record(
        {
            "id": uuid.uuid4().hex,
            "device_id": request.device_id,
            "anomaly_type": request.anomaly_type,
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "evidence_path": evidence_rel,
            "status": status,
            "x": point[0] if point else None,
            "y": point[1] if point else None,
            "z": point[2] if point else None,
            "review_status": "待复核",
            "source": manifest.get("source", "真实 VGGT 场景"),
            "angle": None,
            "temperature": None,
            "reference_temperature": None,
            "delta": None,
            "details": {
                "localization": localization,
                "localization_status": status,
                "layer": "vggt",
                "geometry_source": {
                    "final_marker": "VGGT-1B 深度反投影（场景坐标，尺度未校准）",
                    "coordinate_space": "vggt_scene",
                },
                "scene_id": manifest.get("scene_id")
                or Path(str(manifest.get("scene_dir", ""))).name,
                "frame_index": request.frame_index,
                "source_image": image_ref,
                "clicked_pixel_image": [round(pixel_x, 2), round(pixel_y, 2)],
                "clicked_pixel_depth": (
                    [depth_x, depth_y]
                    if depth_x is not None and depth_y is not None
                    else None
                ),
                "depth_value_at_click": depth_value,
                "depth_confidence_at_click": confidence_value,
                "depth_shape": depth_shape,
                "pixel_transform": transform,
                "device_kind": request.device_kind,
                "note": request.note,
                "keyframe_station": camera.get("station"),
                "crop_direction": camera.get("crop_direction"),
                "original_panorama": camera.get("original_panorama"),
                "client_request_id": client_key,
            },
        }
    )
    remember_submission(client_key, record["id"])
    return record


@app.post("/api/inspections/gauge")
def inspect_gauge(request: GaugeRequest) -> dict[str, Any]:
    started = time.perf_counter()
    if not request.image_path.startswith(("data/demo/", "data/evidence/")):
        raise HTTPException(status_code=400, detail="RGB 图像路径来源无效")
    image_path = (ROOT / request.image_path).resolve()
    if not image_path.is_relative_to(
        DEMO_DIR.resolve()
    ) and not image_path.is_relative_to(EVIDENCE_DIR.resolve()):
        raise HTTPException(status_code=400, detail="RGB 图像路径越界")
    image = read_image(request.image_path)
    is_demo_image = image_path.is_relative_to(DEMO_DIR.resolve())
    if not is_demo_image and not image_path.is_relative_to(EVIDENCE_DIR.resolve()):
        raise HTTPException(
            status_code=400, detail="表盘图像必须是已上传证据或明确的模拟样例"
        )
    if request.demo_mode and not is_demo_image:
        raise HTTPException(
            status_code=400, detail="模拟模式只允许使用 data/demo 中生成的样例"
        )
    height, width = image.shape[:2]
    if request.roi is not None and (
        len(request.roi) != 4
        or request.roi[2] <= 0
        or request.roi[3] <= 0
        or request.roi[0] < 0
        or request.roi[1] < 0
        or request.roi[0] >= width
        or request.roi[1] >= height
    ):
        raise HTTPException(
            status_code=422, detail="表盘 ROI 必须位于图像范围内，且宽高为正数"
        )
    if request.center is not None and (
        len(request.center) != 2
        or not (0 <= request.center[0] < width and 0 <= request.center[1] < height)
    ):
        raise HTTPException(status_code=422, detail="表盘中心点必须位于图像范围内")
    if (
        not np.isfinite(request.confidence_threshold)
        or request.confidence_threshold < 0
    ):
        raise HTTPException(status_code=422, detail="深度置信度阈值必须为非负数")
    if request.depth_index < 0:
        raise HTTPException(status_code=422, detail="深度帧索引不能为负数")
    angle, annotated, recognition = detect_needle(image, request.roi, request.center)
    if (
        len(request.normal_angle_range) != 2
        or request.normal_angle_range[0] > request.normal_angle_range[1]
    ):
        raise HTTPException(
            status_code=422,
            detail="normal_angle_range 必须为递增的 [最小角度, 最大角度]",
        )
    low, high = request.normal_angle_range
    anomaly = angle is not None and not (low <= angle <= high)
    roi_x, roi_y, roi_w, roi_h = request.roi if request.roi else (0, 0, width, height)
    cx_local, cy_local = (
        request.center if request.center else (roi_x + roi_w // 2, roi_y + roi_h // 2)
    )
    needle_pixel = None
    if angle is not None:
        needle_pixel = [
            int(cx_local + math.cos(math.radians(angle)) * min(roi_w, roi_h) * 0.32),
            int(cy_local - math.sin(math.radians(angle)) * min(roi_w, roi_h) * 0.32),
        ]
    evidence = save_evidence(annotated, "gauge")
    original_evidence_path = None
    if image_path.is_relative_to(DEMO_DIR.resolve()):
        original_evidence_path = request.image_path
    else:
        original_name = f"gauge_source_{uuid.uuid4().hex[:10]}.jpg"
        original_file = EVIDENCE_DIR / original_name
        if not cv2.imwrite(str(original_file), image, [cv2.IMWRITE_JPEG_QUALITY, 90]):
            (ROOT / evidence).unlink(missing_ok=True)
            raise HTTPException(status_code=500, detail="无法保存仪表原始证据")
        original_evidence_path = f"data/evidence/{original_name}"
    point, localization = (
        project_gauge_point(
            angle or 0,
            image.shape,
            request.roi,
            request.center,
            request.intrinsics,
            request.camera_pose,
            request.depth_path,
            request.depth_index,
            request.confidence_threshold,
            needle_pixel,
            request.depth_transform_path,
        )
        if angle is not None
        else (None, "待定位：仪表识别失败")
    )
    status = "越界" if anomaly else ("正常" if angle is not None else "识别失败")
    record = store_record(
        {
            "id": uuid.uuid4().hex,
            "device_id": request.device_id,
            "anomaly_type": (
                "仪表越界"
                if anomaly
                else ("仪表识别失败" if angle is None else "仪表状态")
            ),
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "evidence_path": evidence,
            "status": status,
            "x": point[0] if point else None,
            "y": point[1] if point else None,
            "z": point[2] if point else None,
            "review_status": "待复核",
            "source": (
                "模拟样例" if request.demo_mode and is_demo_image else "用户导入图像"
            ),
            "angle": round(angle, 2) if angle is not None else None,
            "temperature": None,
            "reference_temperature": None,
            "delta": None,
            "details": {
                "recognition": recognition,
                "localization": localization,
                "original_path": original_evidence_path,
                "source_original_path": request.image_path,
                "needle_pixel": needle_pixel,
                "evidence_kind": request.origin,
                "normal_angle_range": [low, high],
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        }
    )
    return record


@app.post("/api/demo/run/gauge")
def run_demo_gauge() -> dict[str, Any]:
    scene_data = json.loads((DEMO_DIR / "scene.json").read_text(encoding="utf-8"))
    demo_path = scene_data.get("demo_assets", {}).get("gauge_out_of_range")
    if not demo_path:
        raise HTTPException(status_code=404, detail="模拟仪表图像未生成")
    request = GaugeRequest(
        image_path=demo_path,
        device_id="G-201",
        roi=[0, 0, 480, 480],
        center=[240, 240],
        normal_angle_range=[35, 145],
        demo_mode=True,
    )
    record = inspect_gauge(request)
    record["details"]["original_path"] = demo_path
    return record


@app.post("/api/demo/run/gauge/normal")
def run_demo_gauge_normal() -> dict[str, Any]:
    scene_data = json.loads((DEMO_DIR / "scene.json").read_text(encoding="utf-8"))
    demo_path = scene_data.get("demo_assets", {}).get("gauge_normal")
    if not demo_path:
        raise HTTPException(status_code=404, detail="模拟正常仪表图像未生成")
    request = GaugeRequest(
        image_path=demo_path,
        device_id="G-201",
        roi=[0, 0, 480, 480],
        center=[240, 240],
        normal_angle_range=[35, 145],
        demo_mode=True,
    )
    record = inspect_gauge(request)
    record["details"]["original_path"] = demo_path
    return record


def roi_slice(roi: list[int] | None, width: int, height: int) -> tuple[slice, slice]:
    x, y, w, h = roi if roi and len(roi) == 4 else [0, 0, width, height]
    x, y = max(0, x), max(0, y)
    return slice(y, min(height, y + h)), slice(x, min(width, x + w))


@app.post("/api/inspections/thermal")
def inspect_thermal(request: ThermalRequest) -> dict[str, Any]:
    started = time.perf_counter()
    if not request.image_path.startswith(("data/demo/", "data/evidence/")):
        raise HTTPException(status_code=400, detail="热像图路径来源无效")
    image_path = (ROOT / request.image_path).resolve()
    if not image_path.is_relative_to(
        DEMO_DIR.resolve()
    ) and not image_path.is_relative_to(EVIDENCE_DIR.resolve()):
        raise HTTPException(status_code=400, detail="热像图路径越界")
    image = read_image(request.image_path)
    is_demo_image = image_path.is_relative_to(DEMO_DIR.resolve())
    if not is_demo_image and not image_path.is_relative_to(EVIDENCE_DIR.resolve()):
        raise HTTPException(
            status_code=400, detail="热像图必须是已上传证据或明确的模拟样例"
        )
    if request.demo_mode and not is_demo_image:
        raise HTTPException(
            status_code=400, detail="模拟模式只允许使用 data/demo 中生成的样例"
        )
    h, w = image.shape[:2]
    for label, region in (
        ("热像 ROI", request.roi),
        ("参考 ROI", request.reference_roi),
    ):
        if region is not None and (
            len(region) != 4
            or region[2] <= 0
            or region[3] <= 0
            or region[0] < 0
            or region[1] < 0
            or region[0] >= w
            or region[1] >= h
        ):
            raise HTTPException(
                status_code=422, detail=f"{label} 必须位于图像范围内，且宽高为正数"
            )
    if request.roi and request.reference_roi:
        tx, ty, tw, th = request.roi
        rx, ry, rw, rh = request.reference_roi
        if max(tx, rx) < min(tx + tw, rx + rw) and max(ty, ry) < min(ty + th, ry + rh):
            raise HTTPException(status_code=422, detail="目标 ROI 与参考 ROI 不能重叠")
    if request.temperature_matrix_path and request.roi is None:
        request.roi = [
            w // 5,
            h // 5,
            max(1, w - 2 * (w // 5)),
            max(1, h - 2 * (h // 5)),
        ]
    ys, xs = roi_slice(request.roi, w, h)
    crop = image[ys, xs]
    if crop.size == 0:
        raise HTTPException(status_code=422, detail="热像 ROI 范围为空")
    temperature = reference = delta = None
    values = None
    if request.temperature_matrix_path:
        if not request.temperature_matrix_path.startswith(
            ("data/evidence/", "data/demo/")
        ):
            raise HTTPException(status_code=400, detail="温度矩阵路径来源无效")
        matrix_path = (ROOT / request.temperature_matrix_path).resolve()
        allowed_matrix_roots = [EVIDENCE_DIR.resolve()]
        if request.demo_mode and is_demo_image:
            allowed_matrix_roots.append(DEMO_DIR.resolve())
        if (
            not any(matrix_path.is_relative_to(root) for root in allowed_matrix_roots)
            or not matrix_path.is_file()
        ):
            raise HTTPException(status_code=404, detail="温度矩阵文件不存在")
        try:
            matrix = np.load(matrix_path, allow_pickle=False).astype(np.float32)
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="温度矩阵文件无效") from exc
        if matrix.ndim != 2 or not np.isfinite(matrix).any():
            raise HTTPException(
                status_code=400, detail="温度矩阵必须为含有效值的二维数组"
            )
        if matrix.size > 20_000_000:
            raise HTTPException(status_code=413, detail="温度矩阵超过处理上限")
        if matrix.shape != (h, w):
            matrix = cv2.resize(matrix, (w, h), interpolation=cv2.INTER_NEAREST)
        matrix = matrix.copy()
        matrix[~np.isfinite(matrix)] = np.nan
        values = matrix[ys, xs]
        if request.reference_roi:
            ref_y, ref_x = roi_slice(request.reference_roi, w, h)
            reference_values = matrix[ref_y, ref_x]
        else:
            reference_mask = np.zeros((h, w), dtype=bool)
            reference_mask[ys, xs] = True
            edge = max(2, min(h, w) // 30)
            inner = np.zeros((h, w), dtype=bool)
            roi_x, roi_y = xs.start or 0, ys.start or 0
            roi_x1, roi_y1 = xs.stop or w, ys.stop or h
            inner[
                max(0, roi_y + edge) : max(0, roi_y1 - edge),
                max(0, roi_x + edge) : max(0, roi_x1 - edge),
            ] = True
            border_mask = reference_mask & ~inner
            reference_values = (
                matrix[border_mask] if border_mask.any() else matrix[reference_mask]
            )
        if reference_values.size == 0 or not np.isfinite(reference_values).any():
            raise HTTPException(status_code=422, detail="参考区域没有有效温度值")
        if not np.isfinite(values).any():
            raise HTTPException(status_code=422, detail="目标 ROI 没有有效温度值")
        reference = float(np.nanmedian(reference_values))
        threshold = 5.0
        mask = (np.isfinite(values) & (values >= reference + threshold)).astype(
            np.uint8
        )
        temperature = float(np.nanmax(values))
        delta = temperature - reference
        label = "热点"
    else:
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        # Candidate colors for common iron/jet palettes; no temperature inference is made.
        mask = cv2.inRange(hsv, np.array([0, 70, 80]), np.array([18, 255, 255]))
        mask |= cv2.inRange(hsv, np.array([165, 70, 80]), np.array([179, 255, 255]))
        mask |= cv2.inRange(hsv, np.array([19, 130, 120]), np.array([40, 255, 255]))
        label = "疑似热点"
        values = None
        if request.roi is None:
            # Pseudocolor-only fallback uses a central equipment ROI to avoid flagging
            # hot legends, timestamps, or borders of the thermal camera overlay.
            roi_margin_y, roi_margin_x = max(1, h // 5), max(1, w // 5)
            mask[:roi_margin_y, :] = 0
            mask[h - roi_margin_y :, :] = 0
            mask[:, :roi_margin_x] = 0
            mask[:, w - roi_margin_x :] = 0
    if temperature is not None and reference is not None and values is not None:
        # A calibrated temperature matrix is the authoritative detector; don't require a
        # coincidentally red palette pixel to confirm its thresholded thermal component.
        mask = (np.isfinite(values) & (values >= reference + 5.0)).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    annotated = image.copy()
    ox, oy = (xs.start or 0), (ys.start or 0)
    if mask.shape != (h, w):
        full_mask = np.zeros((h, w), dtype=np.uint8)
        full_mask[ys, xs] = mask
        mask = full_mask
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        ox, oy = 0, 0
    candidates = [
        c
        for c in contours
        if cv2.contourArea(c) >= max(12, crop.shape[0] * crop.shape[1] * 0.001)
    ]
    if temperature is not None:
        temperature_threshold = max(12.0, crop.shape[0] * crop.shape[1] * 0.001)
        candidates = [
            c for c in candidates if cv2.contourArea(c) >= temperature_threshold
        ]
    for contour in candidates:
        contour += np.array([[[ox, oy]]])
        cv2.drawContours(annotated, [contour], -1, (60, 75, 255), 2)
    hotspot_center = None
    if candidates:
        largest = max(candidates, key=cv2.contourArea)
        moments = cv2.moments(largest)
        if moments["m00"] > 0:
            hotspot_center = [
                int(moments["m10"] / moments["m00"]) + ox,
                int(moments["m01"] / moments["m00"]) + oy,
            ]
    has_candidates = len(candidates) > 0
    anomaly = has_candidates and (delta is None or delta >= 5.0)
    if temperature is not None:
        view_values = values if values is not None else matrix
        clean_heatmap = cv2.applyColorMap(
            cv2.normalize(
                np.nan_to_num(view_values), None, 0, 255, cv2.NORM_MINMAX
            ).astype(np.uint8),
            cv2.COLORMAP_JET,
        )
        if clean_heatmap.shape[:2] != (h, w):
            full_heatmap = image.copy()
            full_heatmap[ys, xs] = clean_heatmap
            clean_heatmap = full_heatmap
    else:
        clean_heatmap = image.copy()
    source_name = f"thermal_source_{uuid.uuid4().hex[:10]}.jpg"
    source_file = EVIDENCE_DIR / source_name
    if not cv2.imwrite(str(source_file), clean_heatmap, [cv2.IMWRITE_JPEG_QUALITY, 90]):
        raise HTTPException(status_code=500, detail="无法保存热像原始证据")
    source_path = f"data/evidence/{source_name}"
    evidence = save_evidence(annotated, "thermal")
    if not has_candidates:
        record_type = "热像状态" if temperature is not None else "热像未识别"
    elif anomaly:
        record_type = "热像异常"
    else:
        record_type = "热像状态"
    status = (
        "疑似热点"
        if has_candidates and delta is None
        else (
            "热点" if anomaly else ("正常" if temperature is not None else "无候选热点")
        )
    )
    localization_status = (
        "待定位：尚未配置双光外参与设备表面求交" if has_candidates else "无热点位置"
    )
    try:
        record = store_record(
            {
                "id": uuid.uuid4().hex,
                "device_id": request.device_id,
                "anomaly_type": record_type,
                "captured_at": datetime.now(timezone.utc).isoformat(),
                "evidence_path": evidence,
                "status": status,
                "x": None,
                "y": None,
                "z": None,
                "review_status": "待复核",
                "source": (
                    "模拟样例"
                    if request.demo_mode and is_demo_image
                    else "用户导入热像"
                ),
                "angle": None,
                "temperature": (
                    round(temperature, 2) if temperature is not None else None
                ),
                "reference_temperature": (
                    round(reference, 2) if reference is not None else None
                ),
                "delta": round(delta, 2) if delta is not None else None,
                "details": {
                    "hotspot_count": len(candidates),
                    "hotspot_pixel": hotspot_center,
                    "original_path": source_path,
                    "source_original_path": request.image_path,
                    "evidence_kind": request.origin,
                    "localization": localization_status,
                    "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
                    "temperature_unit": "°C" if temperature is not None else None,
                },
            }
        )
    except Exception:
        source_file.unlink(missing_ok=True)
        (ROOT / evidence).unlink(missing_ok=True)
        raise
    return record


@app.post("/api/demo/run/thermal")
def run_demo_thermal() -> dict[str, Any]:
    scene_data = json.loads((DEMO_DIR / "scene.json").read_text(encoding="utf-8"))
    demo_path = scene_data.get("demo_assets", {}).get("thermal_hotspot")
    if not demo_path:
        raise HTTPException(status_code=404, detail="模拟热像未生成")
    matrix_path = scene_data.get("demo_assets", {}).get("thermal_temperature_matrix")
    return inspect_thermal(
        ThermalRequest(
            image_path=demo_path,
            temperature_matrix_path=matrix_path,
            device_id="P-101",
            demo_mode=True,
        )
    )


@app.post("/api/demo/run/paired")
def run_demo_paired() -> dict[str, Any]:
    demo_manifest = json.loads((DEMO_DIR / "scene.json").read_text(encoding="utf-8"))
    assets = demo_manifest.get("demo_assets", {})
    if not all(
        assets.get(key)
        for key in (
            "gauge_out_of_range",
            "thermal_hotspot",
            "thermal_temperature_matrix",
        )
    ):
        raise HTTPException(status_code=404, detail="模拟双光样例未生成")
    result = inspect_paired(
        PairedInspectionRequest(
            rgb_image_path=assets["gauge_out_of_range"],
            thermal_image_path=assets["thermal_hotspot"],
            temperature_matrix_path=assets["thermal_temperature_matrix"],
            device_id="G-201",
            gauge_roi=[0, 0, 480, 480],
            gauge_center=[240, 240],
            demo_mode=True,
        )
    )
    return {
        "device_id": result["device_id"],
        "rgb": result["rgb"],
        "thermal": result["thermal"],
        "registration": result["registration"],
    }


@app.post("/api/inspections/paired")
def inspect_paired(request: PairedInspectionRequest) -> dict[str, Any]:
    """Confirm device identity from RGB first, then create a paired thermal record."""
    if request.demo_mode and (
        not request.rgb_image_path.startswith("data/demo/")
        or not request.thermal_image_path.startswith("data/demo/")
    ):
        raise HTTPException(
            status_code=400, detail="模拟双光模式只能使用 data/demo 中生成的样例"
        )
    rgb_path = (ROOT / request.rgb_image_path).resolve()
    thermal_path = (ROOT / request.thermal_image_path).resolve()
    if not rgb_path.is_relative_to(
        EVIDENCE_DIR.resolve()
    ) and not rgb_path.is_relative_to(DEMO_DIR.resolve()):
        raise HTTPException(
            status_code=400, detail="RGB 图像必须是已上传证据或明确的模拟样例"
        )
    if not thermal_path.is_relative_to(
        EVIDENCE_DIR.resolve()
    ) and not thermal_path.is_relative_to(DEMO_DIR.resolve()):
        raise HTTPException(
            status_code=400, detail="热像图必须是已上传证据或明确的模拟样例"
        )
    rgb = inspect_gauge(
        GaugeRequest(
            image_path=request.rgb_image_path,
            device_id=request.device_id,
            roi=request.gauge_roi,
            center=request.gauge_center,
            normal_angle_range=request.normal_angle_range,
            camera_pose=request.camera_pose,
            intrinsics=request.intrinsics,
            depth_path=request.depth_path,
            depth_transform_path=request.depth_transform_path,
            depth_index=request.depth_index,
            demo_mode=request.demo_mode,
            origin="RGB",
        )
    )
    thermal = inspect_thermal(
        ThermalRequest(
            image_path=request.thermal_image_path,
            device_id=rgb["device_id"],
            roi=request.thermal_roi,
            reference_roi=request.reference_roi,
            temperature_matrix_path=request.temperature_matrix_path,
            demo_mode=request.demo_mode,
            origin="thermal",
        )
    )
    with db() as conn:
        conn.execute(
            "UPDATE inspections SET details=json_set(details, '$.paired_record_id', ?) WHERE id=?",
            (thermal["id"], rgb["id"]),
        )
        conn.execute(
            "UPDATE inspections SET details=json_set(details, '$.paired_record_id', ?) WHERE id=?",
            (rgb["id"], thermal["id"]),
        )
    rgb["details"]["paired_record_id"] = thermal["id"]
    thermal["details"]["paired_record_id"] = rgb["id"]
    return {
        "device_id": rgb["device_id"],
        "rgb": rgb,
        "thermal": thermal,
        "registration": "未配置双光外参；两个记录按设备编号配对，热点三维位置待定位",
    }


@app.patch("/api/inspections/{inspection_id}/review")
def update_review(inspection_id: str, request: ReviewRequest) -> dict[str, Any]:
    with db() as conn:
        cursor = conn.execute(
            "UPDATE inspections SET review_status=? WHERE id=?",
            (request.review_status, inspection_id),
        )
        row = conn.execute(
            "SELECT * FROM inspections WHERE id=?", (inspection_id,)
        ).fetchone()
    if cursor.rowcount == 0 or row is None:
        raise HTTPException(status_code=404, detail="巡检记录不存在")
    return serialize_record(row_to_record(row))


@app.get("/api/inspections/export")
def export_inspections() -> StreamingResponse:
    rows = inspections()
    payload = "\ufeff" + "\n".join(
        json.dumps(item, ensure_ascii=False) for item in rows
    )
    return StreamingResponse(
        iter([payload]),
        media_type="application/x-ndjson",
        headers={
            "Content-Disposition": "attachment; filename=inspection-records.ndjson"
        },
    )


@app.get("/api/inspections/{inspection_id}")
def get_inspection(inspection_id: str) -> dict[str, Any]:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM inspections WHERE id=?", (inspection_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="巡检记录不存在")
    return serialize_record(row_to_record(row))


@app.get("/api/inspections/{inspection_id}/paired")
def get_paired_inspection(inspection_id: str) -> dict[str, Any]:
    selected = get_inspection(inspection_id)
    paired_id = selected.get("details", {}).get("paired_record_id")
    paired = None
    if paired_id:
        try:
            paired = get_inspection(str(paired_id))
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
    return {"record": selected, "paired": paired}


_LIDAR_CACHE: dict[str, tuple[tuple[int, int], np.ndarray]] = {}


def _display_origin(manifest: dict[str, Any]) -> list[float]:
    transform = manifest.get("display_transform") or {}
    origin = transform.get("origin_iris_m")
    if isinstance(origin, list) and len(origin) == 3:
        return [float(v) for v in origin]
    return [23.1589825, 12.29081165, 150.38855]


def _iris_to_display(point: Any, origin: list[float]) -> list[float]:
    ox, oy, oz = origin
    x, y, z = float(point[0]), float(point[1]), float(point[2])
    return [round(x - ox, 6), round(z - oz, 6), round(-(y - oy), 6)]


def _load_localization_lidar(manifest: dict[str, Any]) -> np.ndarray:
    loc = manifest.get("localization_lidar")
    if not isinstance(loc, dict) or not loc.get("path"):
        raise HTTPException(
            status_code=409,
            detail="当前场景未配置米制 LiDAR 定位缓存（localization_lidar）",
        )
    ref = Path(str(loc["path"]))
    if ref.parts[:2] != ("data", "scenes"):
        raise HTTPException(status_code=400, detail="LiDAR 定位缓存路径无效")
    candidate = (ROOT / ref).resolve()
    scenes_root = (DATA_DIR / "scenes").resolve()
    if not candidate.is_relative_to(scenes_root) or not candidate.is_file():
        raise HTTPException(status_code=404, detail="LiDAR 定位缓存文件不存在")
    stat = candidate.stat()
    signature = (int(stat.st_size), int(stat.st_mtime_ns))
    cached = _LIDAR_CACHE.get(str(candidate))
    if cached is not None and cached[0] == signature:
        return cached[1]
    try:
        if candidate.suffix.lower() == ".npy":
            point_array = np.load(candidate, mmap_mode="r", allow_pickle=False)
        else:
            with np.load(candidate, allow_pickle=False) as data:
                point_array = np.asarray(
                    data["xyz"] if "xyz" in data else data[data.files[0]]
                )
        point_array = np.asarray(point_array, dtype=np.float32)
        if point_array.ndim != 2 or point_array.shape[1] < 3:
            raise ValueError("LiDAR 定位缓存必须是 N×3 数组")
        point_array = np.ascontiguousarray(point_array[:, :3])
        if not np.all(np.isfinite(point_array[: min(len(point_array), 1000)])):
            raise ValueError("LiDAR 定位缓存包含无效坐标")
    except (OSError, ValueError, KeyError, IndexError) as exc:
        raise HTTPException(
            status_code=500, detail=f"LiDAR 定位缓存无法读取：{exc}"
        ) from exc
    _LIDAR_CACHE.clear()
    _LIDAR_CACHE[str(candidate)] = (signature, point_array)
    return point_array


def _frame_image(
    manifest: dict[str, Any], frame_index: int
) -> tuple[dict[str, Any], str, Path, np.ndarray]:
    cameras = manifest.get("cameras")
    if not isinstance(cameras, list) or not cameras:
        raise HTTPException(status_code=404, detail="当前场景没有关键帧相机参数")
    if not 0 <= frame_index < len(cameras):
        raise HTTPException(status_code=404, detail="关键帧索引无效")
    camera = cameras[frame_index]
    image_ref = str(camera.get("image", ""))
    if not image_ref:
        raise HTTPException(status_code=404, detail="关键帧源图路径不可用")
    image_rel = Path(image_ref)
    if image_rel.is_absolute():
        raise HTTPException(status_code=400, detail="关键帧源图必须位于项目数据目录")
    image_file = (ROOT / image_rel).resolve()
    raw_root = (DATA_DIR / "raw").resolve()
    scenes_root = (DATA_DIR / "scenes").resolve()
    if (
        not (
            image_file.is_relative_to(raw_root)
            or image_file.is_relative_to(scenes_root)
        )
        or not image_file.is_file()
    ):
        raise HTTPException(status_code=404, detail="关键帧源图文件不存在")
    image = cv2.imread(str(image_file), cv2.IMREAD_COLOR)
    if image is None:
        raise HTTPException(status_code=400, detail="无法读取关键帧源图")
    return camera, image_ref, image_file, image


def _project_iris_point(
    camera: dict[str, Any], point: np.ndarray
) -> dict[str, Any] | None:
    metric = camera.get("metric_camera")
    if not isinstance(metric, dict):
        return None
    try:
        projected = metric_project_point(
            validate_metric_camera(camera), np.asarray(point, dtype=float)
        )
    except ValueError:
        return None
    if projected is None:
        return None
    width = float(metric.get("width", 0))
    height = float(metric.get("height", 0))
    u, v = projected
    return {
        "pixel": [round(u, 2), round(v, 2)],
        "inside_image": bool(0 <= u < width and 0 <= v < height),
    }


def _vggt_baseline(
    manifest: dict[str, Any],
    frame_index: int,
    pixel: tuple[float, float],
    image: np.ndarray,
) -> dict[str, Any]:
    depth_cache_ref = str(manifest.get("depth_cache", ""))
    point, status = project_gauge_point(
        0.0,
        image.shape,
        None,
        None,
        None,
        None,
        depth_cache_ref,
        frame_index,
        1.0,
        [int(round(pixel[0])), int(round(pixel[1]))],
    )
    return {
        "status": status,
        "point_vggt_scene": point,
        "coordinate_system": "VGGT 场景坐标（尺度未校准）",
        "geometry_source": "VGGT-1B 深度反投影（未校准，仅作对照）",
    }


def _draw_cross(
    image: np.ndarray,
    pixel: tuple[float, float] | list[float] | None,
    color: tuple[int, int, int],
    radius: int,
) -> None:
    if pixel is None:
        return
    height, width = image.shape[:2]
    u, v = float(pixel[0]), float(pixel[1])
    if not (0 <= u < width and 0 <= v < height):
        return
    center = (int(round(u)), int(round(v)))
    cv2.drawMarker(
        image, center, color, cv2.MARKER_CROSS, 2 * radius + 2, 2, cv2.LINE_AA
    )
    cv2.circle(image, center, radius, color, 2, cv2.LINE_AA)


def _two_view_evidence(
    image_a: np.ndarray,
    image_b: np.ndarray,
    result: dict[str, Any],
    station_a: str,
    station_b: str,
) -> str:
    panel_a = image_a.copy()
    panel_b = image_b.copy()
    red = (55, 65, 245)
    cyan = (255, 215, 45)
    yellow = (40, 230, 255)
    click_a = result["hit_a"].get("pixel_original")
    click_b = result["hit_b"].get("pixel_original")
    _draw_cross(panel_a, click_a, red, 15)
    _draw_cross(panel_b, click_b, cyan, 10)
    if result.get("reproj_b_to_a_pixel"):
        _draw_cross(panel_a, result["reproj_b_to_a_pixel"], cyan, 10)
    if result.get("reproj_a_to_b_pixel"):
        _draw_cross(panel_b, result["reproj_a_to_b_pixel"], red, 15)
    fused = result.get("fused")
    if isinstance(fused, dict):
        _draw_cross(panel_a, fused.get("reproj_pixel_a"), yellow, 5)
        _draw_cross(panel_b, fused.get("reproj_pixel_b"), yellow, 5)
    gap = result.get("gap_mm")
    header_a = f"A {station_a} | click {click_a}"
    header_b = f"B {station_b} | click {click_b}"
    cv2.rectangle(panel_a, (0, 0), (panel_a.shape[1], 34), (16, 24, 32), -1)
    cv2.rectangle(panel_b, (0, 0), (panel_b.shape[1], 34), (16, 24, 32), -1)
    cv2.putText(
        panel_a,
        header_a,
        (10, 24),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        (230, 240, 250),
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        panel_b,
        header_b,
        (10, 24),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        (230, 240, 250),
        2,
        cv2.LINE_AA,
    )
    footer = (
        f"status={result.get('status')} | gap={gap if gap is not None else 'n/a'} mm | "
        f"reproj A->B={result.get('cross_reproj_a_to_b_px')} px | "
        f"B->A={result.get('cross_reproj_b_to_a_px')} px | red=A, cyan=B, yellow=fused"
    )
    composite = np.hstack([panel_a, panel_b])
    cv2.rectangle(
        composite,
        (0, composite.shape[0] - 34),
        (composite.shape[1], composite.shape[0]),
        (16, 24, 32),
        -1,
    )
    cv2.putText(
        composite,
        footer,
        (10, composite.shape[0] - 11),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.62,
        (230, 240, 250),
        2,
        cv2.LINE_AA,
    )
    name = f"two_view_{uuid.uuid4().hex[:10]}.jpg"
    cv2.imwrite(str(EVIDENCE_DIR / name), composite, [cv2.IMWRITE_JPEG_QUALITY, 90])
    return f"data/evidence/{name}"


@app.post("/api/inspections/two-view")
def inspect_two_view(request: TwoViewInspectionRequest) -> dict[str, Any]:
    """Independent metric hits in two keyframes + consistency check + surface fusion."""
    started = time.perf_counter()
    client_key = normalize_client_key(request.client_request_id)
    replayed = lookup_submission_record(client_key)
    if replayed is not None:
        return replayed
    manifest = scene()
    if manifest.get("demo") or not manifest.get("scene_dir"):
        raise HTTPException(
            status_code=409, detail="当前不是真实场景，无法执行双视角米制定位"
        )
    if request.frame_a == request.frame_b:
        raise HTTPException(status_code=422, detail="两个视角必须选择不同的关键帧")
    for value in (
        request.pixel_a_x,
        request.pixel_a_y,
        request.pixel_b_x,
        request.pixel_b_y,
    ):
        if not math.isfinite(value):
            raise HTTPException(status_code=422, detail="点击像素必须为有效数值")
    if request.thresholds is not None:
        for key, value in request.thresholds.items():
            if key not in DEFAULT_THRESHOLDS:
                raise HTTPException(status_code=422, detail=f"未知阈值字段：{key}")
            if not math.isfinite(float(value)) or float(value) < 0:
                raise HTTPException(status_code=422, detail=f"阈值 {key} 必须为非负数")
    camera_a, image_ref_a, _, image_a = _frame_image(manifest, request.frame_a)
    camera_b, image_ref_b, _, image_b = _frame_image(manifest, request.frame_b)
    pixel_a = (float(request.pixel_a_x), float(request.pixel_a_y))
    pixel_b = (float(request.pixel_b_x), float(request.pixel_b_y))
    for label, pixel, image in (("A", pixel_a, image_a), ("B", pixel_b, image_b)):
        height, width = image.shape[:2]
        if not (0 <= pixel[0] < width and 0 <= pixel[1] < height):
            raise HTTPException(
                status_code=422, detail=f"视角{label}点击位置超出关键帧图像范围"
            )
    if not isinstance(camera_a.get("metric_camera"), dict) or not isinstance(
        camera_b.get("metric_camera"), dict
    ):
        raise HTTPException(
            status_code=409,
            detail="关键帧缺少 metric_camera 米制标定字段，无法双视角定位",
        )
    thresholds = merge_thresholds(request.thresholds)
    lidar_xyz = _load_localization_lidar(manifest)
    result = evaluate_two_view(
        lidar_xyz,
        camera_a,
        camera_b,
        request.frame_a,
        request.frame_b,
        pixel_a,
        pixel_b,
        thresholds,
    )
    origin = _display_origin(manifest)
    # Attach display coordinates and cross-view projections for the 3D/2D UI.
    for hit_key in ("hit_a", "hit_b"):
        hit = result.get(hit_key) or {}
        point = hit.get("point_iris_m")
        if point is not None:
            hit["point_display_m"] = _iris_to_display(point, origin)
    fused = result.get("fused")
    if isinstance(fused, dict) and fused.get("point_iris_m") is not None:
        fused["point_display_m"] = _iris_to_display(fused["point_iris_m"], origin)
    point_a = (result.get("hit_a") or {}).get("point_iris_m")
    point_b = (result.get("hit_b") or {}).get("point_iris_m")
    fused_point = fused.get("point_iris_m") if isinstance(fused, dict) else None
    cameras = manifest.get("cameras", [])
    projections = {
        "a": [
            (
                _project_iris_point(cam, np.asarray(point_a, dtype=float))
                if point_a is not None
                else None
            )
            for cam in cameras
        ],
        "b": [
            (
                _project_iris_point(cam, np.asarray(point_b, dtype=float))
                if point_b is not None
                else None
            )
            for cam in cameras
        ],
        "fused": [
            (
                _project_iris_point(cam, np.asarray(fused_point, dtype=float))
                if fused_point is not None
                else None
            )
            for cam in cameras
        ],
    }
    result["projections"] = projections

    # Explicit third-view verification (in addition to automatic check of any other frame).
    third_view_checks: list[dict[str, Any]] = []
    verify_frame = request.verify_frame
    if verify_frame is not None and not 0 <= verify_frame < len(cameras):
        raise HTTPException(status_code=404, detail="第三视角关键帧索引无效")
    verify_ref_pixel = None
    if (
        request.verify_pixel_x is not None
        and request.verify_pixel_y is not None
        and math.isfinite(request.verify_pixel_x)
        and math.isfinite(request.verify_pixel_y)
    ):
        verify_ref_pixel = (
            float(request.verify_pixel_x),
            float(request.verify_pixel_y),
        )
        if verify_frame is None:
            raise HTTPException(
                status_code=422, detail="提供第三视角点击像素时必须指定 verify_frame"
            )
    if fused_point is not None:
        for index, camera in enumerate(cameras):
            if index in (request.frame_a, request.frame_b):
                continue
            if not isinstance(camera.get("metric_camera"), dict):
                continue
            ref_pixel = verify_ref_pixel if verify_frame == index else None
            check = verify_third_view(
                lidar_xyz,
                camera,
                fused_point,
                ref_pixel,
                thresholds,
            )
            check.update(
                {
                    "frame_index": index,
                    "station": camera.get("station"),
                    "geometry_source": "未参与融合的第三视角 LiDAR 投影可见性/重投影复核",
                }
            )
            third_view_checks.append(check)
    explicit_verify = None
    if (
        fused_point is not None
        and verify_frame is not None
        and verify_frame in (request.frame_a, request.frame_b)
    ):
        explicit_verify = verify_third_view(
            lidar_xyz,
            cameras[verify_frame],
            fused_point,
            verify_ref_pixel,
            thresholds,
        )
        explicit_verify.update(
            {"frame_index": verify_frame, "note": "显式指定的复核帧与融合帧重叠"}
        )

    vggt_baseline = {
        "a": _vggt_baseline(manifest, request.frame_a, pixel_a, image_a),
        "b": _vggt_baseline(manifest, request.frame_b, pixel_b, image_b),
    }
    result["third_view_checks"] = third_view_checks
    result["explicit_verify"] = explicit_verify
    evidence_rel = _two_view_evidence(
        image_a,
        image_b,
        result,
        str(camera_a.get("station") or f"frame {request.frame_a}"),
        str(camera_b.get("station") or f"frame {request.frame_b}"),
    )
    passes = bool(result.get("passes") and fused_point is not None)
    if passes:
        status = "双视角一致"
        x, y, z = fused_point
    elif result.get("hit_a", {}).get("ok") and result.get("hit_b", {}).get("ok"):
        status = "双视角不一致"
        x = y = z = None
    else:
        status = "待定位"
        x = y = z = None
    frames_detail = []
    for index, pixel, camera, image_ref, image in (
        (request.frame_a, pixel_a, camera_a, image_ref_a, image_a),
        (request.frame_b, pixel_b, camera_b, image_ref_b, image_b),
    ):
        height, width = image.shape[:2]
        frames_detail.append(
            {
                "frame_index": index,
                "station": camera.get("station"),
                "original_panorama": camera.get("original_panorama"),
                "image": image_ref,
                "image_size": [width, height],
                "crop_direction": camera.get("crop_direction"),
                "clicked_pixel": [round(pixel[0], 2), round(pixel[1], 2)],
                "metric_camera": camera.get("metric_camera"),
            }
        )
    details = {
        "two_view": result,
        "layer": "lidar",
        "final_status": result.get("status"),
        "reason": result.get("reason"),
        "failures": result.get("failures", []),
        "frames": frames_detail,
        "clicked_pixel_a": [round(pixel_a[0], 2), round(pixel_a[1], 2)],
        "clicked_pixel_b": [round(pixel_b[0], 2), round(pixel_b[1], 2)],
        "coordinate_system": manifest.get("metric_coordinate_system")
        or "IRIS 米制世界坐标（X/Y 水平，Z 向上，单位 m）",
        "display_transform": manifest.get("display_transform"),
        "thresholds": thresholds,
        "threshold_rationale": {
            key: THRESHOLD_RATIONALE.get(key, "")
            for key in thresholds
            if key in THRESHOLD_RATIONALE
        },
        "client_request_id": client_key,
        "geometry_source": {
            "final_marker": "IRIS-v2 Zone A LiDAR 局部平面求交 + 双视角一致性检查 + 局部表面正交回贴融合（米制）",
            "candidate_points": "各视角独立射线与最近可见深度层局部平面求交（IRIS 米制 LiDAR）",
            "vggt_baseline": "VGGT-1B 深度反投影（场景坐标未校准，仅作对照）",
        },
        "vggt_baseline": vggt_baseline,
        "third_view_checks": third_view_checks,
        "explicit_verify": explicit_verify,
        "scene_id": manifest.get("scene_id")
        or Path(str(manifest.get("scene_dir", ""))).name,
        "device_kind": request.device_kind,
        "note": request.note,
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
    }
    record = store_record(
        {
            "id": uuid.uuid4().hex,
            "device_id": request.device_id,
            "anomaly_type": request.anomaly_type,
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "evidence_path": evidence_rel,
            "status": status,
            "x": round(float(x), 6) if x is not None else None,
            "y": round(float(y), 6) if y is not None else None,
            "z": round(float(z), 6) if z is not None else None,
            "review_status": "待复核",
            "source": "IRIS-v2 双视角米制定位",
            "angle": None,
            "temperature": None,
            "reference_temperature": None,
            "delta": None,
            "details": details,
        }
    )
    remember_submission(client_key, record["id"])
    return record


# ---------------------------------------------------------------------------
# Tunable VGGT candidate points (display-only filtering; never touches records)


def _candidate_path(info: dict[str, Any], key: str) -> Path:
    ref = Path(str(info.get(key, "")))
    candidate = (
        (ROOT / ref).resolve()
        if ref.parts[:2] == ("data", "scenes")
        else (ROOT / str(info.get("scene_dir", "")) / ref).resolve()
    )
    if (
        not candidate.is_relative_to((DATA_DIR / "scenes").resolve())
        or not candidate.is_file()
    ):
        raise HTTPException(status_code=404, detail="VGGT 候选点文件不存在")
    return candidate


@app.get("/api/scene/vggt-candidates/meta")
def vggt_candidates_meta() -> dict[str, Any]:
    manifest = scene()
    info = manifest.get("vggt_candidates")
    if not isinstance(info, dict) or not info.get("enabled"):
        raise HTTPException(status_code=404, detail="当前场景没有导出 VGGT 可调候选点")
    meta_ref = Path(str(info.get("meta_path", "")))
    meta_path = (ROOT / meta_ref).resolve()
    if (
        not meta_path.is_relative_to((DATA_DIR / "scenes").resolve())
        or not meta_path.is_file()
    ):
        raise HTTPException(status_code=404, detail="VGGT 候选点元数据不存在")
    return json.loads(meta_path.read_text(encoding="utf-8"))


@app.get("/api/scene/vggt-candidates/data")
def vggt_candidates_data() -> FileResponse:
    manifest = scene()
    info = manifest.get("vggt_candidates")
    if not isinstance(info, dict) or not info.get("enabled"):
        raise HTTPException(status_code=404, detail="当前场景没有导出 VGGT 可调候选点")
    binary_ref = Path(str(info.get("binary", "")))
    candidate = (ROOT / binary_ref).resolve()
    if (
        not candidate.is_relative_to((DATA_DIR / "scenes").resolve())
        or not candidate.is_file()
    ):
        raise HTTPException(status_code=404, detail="VGGT 候选点数据文件不存在")
    return FileResponse(
        candidate,
        media_type="application/octet-stream",
        filename=candidate.name,
        headers={"Cache-Control": "public, max-age=3600"},
    )


# ---------------------------------------------------------------------------
# Dynamic gear bench video inspection


def _gear_public_devices() -> list[dict[str, Any]]:
    return gear_monitor.load_devices()


def _select_gear_device(video_id: str, device_id: str | None) -> dict[str, Any]:
    devices = _gear_public_devices()
    if device_id:
        for device in devices:
            if device.get("id") == device_id:
                return device
        raise HTTPException(status_code=404, detail=f"齿轮设备不存在：{device_id}")
    for device in devices:
        if video_id in (device.get("video_ids") or []):
            return device
    if devices:
        return devices[0]
    raise HTTPException(
        status_code=409, detail="尚未配置齿轮台架设备（data/gear/devices.json）"
    )


def _gear_evidence_ref(path: str | Path) -> str:
    candidate = Path(path).resolve()
    try:
        return candidate.relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return str(candidate)


@app.get("/api/gear/devices")
def gear_devices() -> dict[str, Any]:
    devices = _gear_public_devices()
    return {
        "devices": devices,
        "source_note": "齿轮台架设备与 IRIS-v2 厂房资产各自标明来源；当前台架视频为程序化合成样例（非实测台架视频）。",
    }


@app.get("/api/gear/videos")
def gear_videos() -> list[dict[str, Any]]:
    return gear_monitor.list_videos()


@app.post("/api/gear/videos/upload")
async def gear_video_upload(
    file: UploadFile = File(...),
    label: str | None = None,
    source: str | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    gear_monitor.ensure_dirs()
    original = Path(file.filename or "gear-video.webm")
    suffix = original.suffix.lower()
    if suffix not in gear_monitor.VIDEO_EXTENSIONS:
        raise HTTPException(
            status_code=422, detail="仅支持 webm/mp4/avi/mov/mkv 固定机位视频"
        )
    stem = (
        "".join(
            ch if ch.isalnum() or ch in "-_" else "-" for ch in original.stem
        ).strip("-")
        or "gear-video"
    )
    target_name = f"{stem}-{uuid.uuid4().hex[:6]}{suffix}"
    target = gear_monitor.VIDEO_DIR / target_name
    total = 0
    try:
        with target.open("wb") as handle:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > 300 * 1024 * 1024:
                    raise HTTPException(
                        status_code=413, detail="视频文件过大（上限 300 MB）"
                    )
                handle.write(chunk)
        entry = gear_monitor.register_video(
            target,
            video_id=stem,
            label=label or original.stem,
            source=source or "本地导入固定机位视频（待确认是否实测）",
            notes=notes
            or "通过上传导入；请确认 ROI、轴心、标记 HSV 与目标转速后再分析。",
            synthetic=False,
        )
    except HTTPException:
        target.unlink(missing_ok=True)
        raise
    except (OSError, ValueError) as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"视频导入失败：{exc}") from exc
    await file.close()
    return entry


@app.post("/api/gear/videos/import")
def gear_video_import(request: GearImportRequest) -> dict[str, Any]:
    candidate = (ROOT / request.path).resolve()
    if not candidate.is_relative_to((ROOT / "data").resolve()):
        raise HTTPException(
            status_code=422, detail="仅支持导入项目 data 目录内的固定机位视频"
        )
    try:
        return gear_monitor.register_video(
            candidate,
            label=request.label,
            source=request.source or "本地导入固定机位视频（待确认是否实测）",
            notes=request.notes or "",
            config=request.config,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/gear/videos/{video_id}/file")
def gear_video_file(video_id: str) -> FileResponse:
    try:
        video = gear_monitor.get_video(video_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    path = (ROOT / str(video["file"])).resolve()
    if not path.is_relative_to((DATA_DIR).resolve()) or not path.is_file():
        raise HTTPException(status_code=404, detail="视频文件不存在")
    media = "video/webm" if path.suffix.lower() == ".webm" else "video/mp4"
    return FileResponse(path, media_type=media, filename=path.name)


def _gear_analyze_cached(
    video: dict[str, Any],
    config: dict[str, Any],
    reference: dict[str, Any] | None,
) -> tuple[dict[str, Any], str, Path]:
    video_path = (ROOT / str(video["file"])).resolve()
    if not video_path.is_file() or not video_path.is_relative_to(DATA_DIR.resolve()):
        raise HTTPException(status_code=404, detail="视频文件不存在")
    gear_monitor.ensure_dirs()
    stat = video_path.stat()
    key_payload = {
        "engine_version": gear_monitor.ENGINE_VERSION,
        "file": video["file"],
        "size": stat.st_size,
        "mtime": int(stat.st_mtime),
        "config": config,
        "reference": reference,
        "synthetic_truth": video.get("synthetic_truth"),
    }
    analysis_key = hashlib.sha1(
        json.dumps(key_payload, sort_keys=True, ensure_ascii=False, default=str).encode(
            "utf-8"
        )
    ).hexdigest()[:20]
    analysis_path = gear_monitor.ANALYSIS_DIR / f"{analysis_key}.json"
    if analysis_path.is_file():
        try:
            return (
                json.loads(analysis_path.read_text(encoding="utf-8")),
                analysis_key,
                analysis_path,
            )
        except (OSError, ValueError):
            pass
    try:
        analysis = gear_monitor.analyze_video(
            video_path,
            config,
            reference=reference,
            synthetic_truth=video.get("synthetic_truth"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"视频分析失败：{exc}") from exc
    analysis_path.write_text(
        json.dumps(analysis, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return analysis, analysis_key, analysis_path


def _gear_run_row_summary(row: sqlite3.Row) -> dict[str, Any]:
    config = json.loads(row["config"] or "{}")
    summary = json.loads(row["summary"] or "{}")
    return {
        "id": row["id"],
        "video_id": row["video_id"],
        "device_id": row["device_id"],
        "scene_id": row["scene_id"],
        "label": row["label"],
        "source": row["source"],
        "created_at": row["created_at"],
        "analysis_id": row["analysis_id"],
        "event_record_ids": json.loads(row["event_record_ids"] or "[]"),
        "summary": summary,
        "target_rpm": config.get("target_rpm"),
    }


@app.post("/api/gear/analyze")
def gear_analyze_preview(request: GearRunRequest) -> dict[str, Any]:
    try:
        video = gear_monitor.get_video(request.video_id)
    except (KeyError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    try:
        config = gear_monitor.merge_config(video.get("config"), request.config)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    reference = request.reference.model_dump() if request.reference else None
    if reference is not None:
        reference["label"] = reference.get("label") or "外部参考转速（未命名）"
    try:
        analysis, analysis_key, _ = _gear_analyze_cached(video, config, reference)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "analysis_id": analysis_key,
        "video": video,
        "config": config,
        **analysis,
    }


@app.post("/api/gear/runs")
def gear_create_run(request: GearRunRequest) -> dict[str, Any]:
    client_key = normalize_client_key(request.client_request_id)
    if client_key:
        with db() as conn:
            existing = conn.execute(
                "SELECT * FROM gear_runs WHERE client_request_id=?", (client_key,)
            ).fetchone()
        if existing is not None:
            detail = _gear_run_detail(existing["id"])
            detail["idempotent_replay"] = True
            return detail
    try:
        video = gear_monitor.get_video(request.video_id)
    except (KeyError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    device = _select_gear_device(request.video_id, request.device_id)
    try:
        config = gear_monitor.merge_config(video.get("config"), request.config)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    reference = request.reference.model_dump() if request.reference else None
    if reference is not None:
        reference["label"] = reference.get("label") or "外部参考转速（未命名）"
    try:
        analysis, analysis_key, analysis_path = _gear_analyze_cached(
            video, config, reference
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    video_path = (ROOT / str(video["file"])).resolve()
    run_id = gear_monitor.new_id("GearRun")
    created_at = datetime.now(timezone.utc).isoformat()
    event_records: list[str] = []
    anchor = device.get("anchor_display") or [0.0, 0.0, 0.0]
    events: list[dict[str, Any]] = []
    for event in analysis.get("events", []):
        evidence = gear_monitor.render_event_evidence(
            video_path,
            analysis["timeline"],
            config,
            event,
            EVIDENCE_DIR,
            prefix=f"{run_id}-e{event.get('event_index', len(event_records))}",
            source_label=video.get("source"),
        )
        evidence_public = {
            "frames": [
                {
                    "label": frame.get("label"),
                    "t": frame.get("t"),
                    "frame": frame.get("frame"),
                    "path": _gear_evidence_ref(frame.get("path", "")),
                }
                for frame in evidence.get("frames", [])
            ],
            "composite": (
                _gear_evidence_ref(evidence.get("composite"))
                if evidence.get("composite")
                else None
            ),
            "time_range_s": evidence.get("time_range_s"),
            "alert_time_s": evidence.get("alert_time_s"),
            "recovery_time_s": evidence.get("recovery_time_s"),
        }
        record_id = uuid.uuid4().hex
        composite_ref = evidence_public.get("composite") or (
            evidence_public["frames"][0]["path"] if evidence_public["frames"] else ""
        )
        record = {
            "id": record_id,
            "device_id": device.get("id"),
            "anomaly_type": f"齿轮{event.get('type')}",
            "captured_at": created_at,
            "evidence_path": composite_ref,
            "status": str(event.get("type")),
            "x": float(anchor[0]),
            "y": float(anchor[1]),
            "z": float(anchor[2]),
            "review_status": "待复核",
            "source": video.get("source") or device.get("source"),
            "angle": event.get("measured_rpm_median"),
            "temperature": None,
            "reference_temperature": None,
            "delta": None,
            "details": {
                "layer": "gear",
                "scene_id": device.get("scene_id"),
                "mounted_scene_id": device.get("mounted_scene_id"),
                "coordinate_system": device.get("coordinate_space")
                or "Three.js Y-up 展示坐标（米）",
                "device": {
                    "id": device.get("id"),
                    "name": device.get("name"),
                    "kind": device.get("kind"),
                    "source": device.get("source"),
                    "dataset": device.get("dataset"),
                    "synthetic": device.get("synthetic"),
                    "anchor_display": anchor,
                    "rotation_axis": device.get("rotation_axis"),
                },
                "gear": {
                    "run_id": run_id,
                    "video_id": video.get("id"),
                    "video_label": video.get("label"),
                    "video_source": video.get("source"),
                    "video_synthetic": video.get("synthetic"),
                    "video_file": video.get("file"),
                    "event_index": event.get("event_index"),
                    "alert_type": event.get("type"),
                    "onset_time_s": event.get("onset_time_s"),
                    "alert_time_s": event.get("alert_time_s"),
                    "end_time_s": event.get("end_time_s"),
                    "recovery_time_s": event.get("recovery_time_s"),
                    "recovered": event.get("recovered"),
                    "duration_s": event.get("duration_s"),
                    "measured_rpm": event.get("measured_rpm_median"),
                    "measured_rpm_min": event.get("measured_rpm_min"),
                    "measured_rpm_max": event.get("measured_rpm_max"),
                    "target_rpm": config.get("target_rpm"),
                    "direction": next(
                        (
                            sample.get("direction")
                            for sample in analysis["timeline"]
                            if sample.get("rpm") is not None
                            and event.get("onset_time_s") is not None
                            and float(sample["t"]) >= float(event["onset_time_s"])
                        ),
                        None,
                    ),
                    "thresholds": {
                        "deviation_ratio": config.get("deviation_ratio"),
                        "deviation_duration_s": config.get("deviation_duration_s"),
                        "stop_rpm_eps": config.get("stop_rpm_eps"),
                        "stop_duration_s": config.get("stop_duration_s"),
                    },
                    "evidence": evidence_public,
                    "source_note": "齿轮台架视频数据与 IRIS-v2 厂房点云资产各自标明来源；厂房点云保持原样作为三维底图。",
                },
                "reference": analysis.get("reference"),
                "accuracy": analysis.get("accuracy"),
                "synthetic_self_check": analysis.get("synthetic_self_check"),
                "self_check_note": (video.get("synthetic_truth") or {}).get("note"),
            },
        }
        store_record(record)
        event_records.append(record_id)
        enriched = dict(event)
        enriched["record_id"] = record_id
        enriched["review_status"] = "待复核"
        enriched["evidence"] = evidence_public
        events.append(enriched)
    run_summary = dict(analysis.get("summary", {}))
    run_summary["events"] = [
        {
            "event_index": event.get("event_index"),
            "type": event.get("type"),
            "onset_time_s": event.get("onset_time_s"),
            "alert_time_s": event.get("alert_time_s"),
            "end_time_s": event.get("end_time_s"),
            "recovery_time_s": event.get("recovery_time_s"),
            "recovered": event.get("recovered"),
            "measured_rpm_median": event.get("measured_rpm_median"),
            "target_rpm": event.get("target_rpm"),
            "record_id": event.get("record_id"),
            "review_status": event.get("review_status"),
        }
        for event in events
    ]
    run_summary["event_count"] = len(events)
    with db() as conn:
        conn.execute(
            """INSERT INTO gear_runs
            (id, video_id, device_id, scene_id, label, source, config, created_at,
             analysis_id, analysis_path, summary, event_record_ids, client_request_id,
             reference, synthetic_truth)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                run_id,
                video.get("id"),
                device.get("id"),
                device.get("scene_id"),
                request.label or video.get("label"),
                video.get("source"),
                json.dumps(config, ensure_ascii=False),
                created_at,
                analysis_key,
                (
                    analysis_path.resolve().relative_to(ROOT.resolve()).as_posix()
                    if analysis_path.resolve().is_relative_to(ROOT.resolve())
                    else str(analysis_path.resolve())
                ),
                json.dumps(run_summary, ensure_ascii=False),
                json.dumps(event_records),
                client_key,
                json.dumps(reference, ensure_ascii=False) if reference else None,
                (
                    json.dumps(video.get("synthetic_truth"), ensure_ascii=False)
                    if video.get("synthetic_truth")
                    else None
                ),
            ),
        )
    return _gear_run_detail(run_id)


def _gear_run_detail(run_id: str) -> dict[str, Any]:
    with db() as conn:
        row = conn.execute("SELECT * FROM gear_runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail=f"齿轮运行记录不存在：{run_id}")
        record_ids = json.loads(row["event_record_ids"] or "[]")
        records = []
        for record_id in record_ids:
            rec = conn.execute(
                "SELECT * FROM inspections WHERE id=?", (record_id,)
            ).fetchone()
            if rec is not None:
                records.append(row_to_record(rec))
    analysis: dict[str, Any] = {}
    analysis_ref = Path(str(row["analysis_path"] or ""))
    analysis_path = (
        (ROOT / analysis_ref).resolve()
        if not analysis_ref.is_absolute()
        else analysis_ref
    )
    if analysis_path.is_file():
        try:
            analysis = json.loads(analysis_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            analysis = {}
    try:
        video = gear_monitor.get_video(row["video_id"])
    except (KeyError, FileNotFoundError):
        video = None
    devices = _gear_public_devices()
    device = next(
        (item for item in devices if item.get("id") == row["device_id"]), None
    )
    records_by_index = {
        int(rec["details"].get("gear", {}).get("event_index", -1)): rec
        for rec in records
    }
    events = []
    for index, event in enumerate(analysis.get("events", [])):
        enriched = dict(event)
        rec = records_by_index.get(int(event.get("event_index", index))) or (
            records[index] if index < len(records) else None
        )
        if rec is not None:
            gear_details = rec["details"].get("gear", {})
            enriched["record_id"] = rec["id"]
            enriched["review_status"] = rec["review_status"]
            enriched["evidence"] = gear_details.get("evidence")
            enriched["evidence_path"] = rec["evidence_path"]
        events.append(enriched)
    summary = json.loads(row["summary"] or "{}")
    if events:
        summary["events"] = [
            {
                "event_index": event.get("event_index"),
                "type": event.get("type"),
                "onset_time_s": event.get("onset_time_s"),
                "alert_time_s": event.get("alert_time_s"),
                "end_time_s": event.get("end_time_s"),
                "recovery_time_s": event.get("recovery_time_s"),
                "recovered": event.get("recovered"),
                "measured_rpm_median": event.get("measured_rpm_median"),
                "target_rpm": event.get("target_rpm"),
                "record_id": event.get("record_id"),
                "review_status": event.get("review_status"),
            }
            for event in events
        ]
    return {
        "id": row["id"],
        "video_id": row["video_id"],
        "device_id": row["device_id"],
        "scene_id": row["scene_id"],
        "label": row["label"],
        "source": row["source"],
        "created_at": row["created_at"],
        "config": json.loads(row["config"] or "{}"),
        "analysis_id": row["analysis_id"],
        "summary": summary,
        "timeline": analysis.get("timeline", []),
        "events": events,
        "reference": analysis.get("reference"),
        "accuracy": analysis.get("accuracy"),
        "synthetic_self_check": analysis.get("synthetic_self_check"),
        "video": video,
        "device": device,
        "event_record_ids": record_ids,
        "target_rpm": json.loads(row["config"] or "{}").get("target_rpm"),
        "client_request_id": row["client_request_id"],
    }


@app.get("/api/gear/runs")
def gear_runs() -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM gear_runs ORDER BY created_at DESC LIMIT 60"
        ).fetchall()
    return [_gear_run_row_summary(row) for row in rows]


@app.get("/api/gear/runs/{run_id}")
def gear_run_detail(run_id: str) -> dict[str, Any]:
    return _gear_run_detail(run_id)


# ---------------------------------------------------------------------------
# Two-period point cloud change inspection


def _change_progress(
    stage: str, percent: int, message: str, *, failed: bool = False
) -> str:
    return json.dumps(
        {
            "stage": stage,
            "percent": percent,
            "message": message,
            "failed": failed,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
        ensure_ascii=False,
    )


def _change_dedupe_key(payload: dict[str, Any], config: dict[str, Any]) -> str:
    def file_signature(relative: Any) -> dict[str, Any] | None:
        if not relative:
            return None
        try:
            path = (ROOT / str(relative)).resolve()
            stat = path.stat()
            return {
                "path": path.relative_to(ROOT.resolve()).as_posix(),
                "size": stat.st_size,
                "mtime": int(stat.st_mtime),
            }
        except (OSError, ValueError):
            return {"path": str(relative)}

    canonical = {
        "engine_version": change_inspection.ENGINE_VERSION,
        "station_id": config["station"].get("id"),
        "baseline_capture_id": config["baseline"].get("id"),
        "rescan_capture_id": config["rescan"].get("id"),
        "points": [
            file_signature(config["baseline"].get("point_cloud")),
            file_signature(config["rescan"].get("point_cloud")),
        ],
        "params": config["params"],
        "common_roi": config["common_roi"],
        "reference_rois": config["reference_rois"],
        "exclude_rois": config["exclude_rois"],
        "occluded_rois": config["occluded_rois"],
        "baseline_transform": config["baseline_transform"],
        "rescan_transform": config["rescan_transform"],
        "occupancy_mode": bool(payload.get("occupancy_mode")),
        "occupancy_snapshot": payload.get("occupancy_snapshot"),
    }
    return hashlib.sha1(
        json.dumps(canonical, sort_keys=True, ensure_ascii=False, default=str).encode(
            "utf-8"
        )
    ).hexdigest()


def _change_region_public(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    visibility = data.get("visibility")
    evidence = data.get("evidence")
    params = data.get("params")
    try:
        visibility = json.loads(visibility) if visibility else None
    except ValueError:
        visibility = None
    try:
        evidence = json.loads(evidence) if evidence else None
    except ValueError:
        evidence = None
    try:
        params = json.loads(params) if params else {}
    except ValueError:
        params = {}

    def triple(prefix: str) -> list[float] | None:
        values = [data.get(f"{prefix}_{axis}") for axis in ("x", "y", "z")]
        return (
            [float(value) for value in values]
            if all(value is not None for value in values)
            else None
        )

    sightline = None
    in_inspection_zone = None
    zone_scope = None
    occupancy_candidate = None
    recommended_review = None
    if isinstance(visibility, dict):
        sightline = visibility.get("sightline")
        in_inspection_zone = visibility.get("in_inspection_zone")
        zone_scope = visibility.get("zone_scope")
        occupancy_candidate = visibility.get("occupancy_candidate")
        recommended_review = visibility.get("recommended_review") or (
            "需补拍"
            if isinstance(sightline, dict)
            and (
                sightline.get("status") in ("foreground_occluded", "insufficient")
                or sightline.get("partially_occluded")
            )
            else None
        )
    return {
        "id": data["id"],
        "region_id": data["id"],
        "run_id": data["run_id"],
        "kind": data["kind"],
        "label": data["label"],
        "center_m": triple("center"),
        "min_m": triple("min"),
        "max_m": triple("max"),
        "voxel_count": data.get("voxel_count"),
        "params": params,
        "review_status": data.get("review_status") or "待复核",
        "pending_review": bool(data.get("pending_review")),
        "pending_reason": data.get("pending_reason"),
        "visibility": visibility,
        "sightline": sightline,
        "in_inspection_zone": in_inspection_zone,
        "zone_scope": zone_scope,
        "occupancy_candidate": occupancy_candidate,
        "recommended_review": recommended_review,
        "evidence": evidence,
        "record_id": data.get("record_id"),
        "note": data.get("note"),
        "reviewed_at": data.get("reviewed_at"),
        "pair": None,
    }


def _change_capture_public(capture_id: str | None) -> dict[str, Any] | None:
    if not capture_id:
        return None
    try:
        capture = change_inspection.get_capture(capture_id)
        station = None
        try:
            station = change_inspection.get_station(str(capture.get("station_id")))
        except change_inspection.ChangeValidationError:
            station = None
        return change_inspection._capture_public(capture, station)
    except change_inspection.ChangeValidationError:
        return None


def _enrich_change_report(run_id: str, report: dict[str, Any]) -> dict[str, Any]:
    """Merge data-source / comparison metadata into a report (also for older runs)."""
    with db() as conn:
        row = conn.execute("SELECT * FROM change_runs WHERE id=?", (run_id,)).fetchone()
    if row is None:
        return report
    try:
        station_raw = change_inspection.get_station(str(row["station_id"]))
        station_public = change_inspection._station_public(station_raw)
        station_public["occupancy"] = occupancy_inspection.station_occupancy_public(
            station_raw
        )
    except change_inspection.ChangeValidationError:
        station_public = None
    baseline_public = _change_capture_public(row["baseline_capture_id"])
    rescan_public = _change_capture_public(row["rescan_capture_id"])
    comparison = change_inspection.comparison_classification(
        baseline_public
        or {"id": row["baseline_capture_id"], "station_id": row["station_id"]},
        rescan_public
        or {"id": row["rescan_capture_id"], "station_id": row["station_id"]},
        station_public,
    )
    try:
        summary = json.loads(row["summary"] or "{}")
    except ValueError:
        summary = {}
    if summary.get("comparison_kind") and summary.get("comparison_label"):
        comparison["kind"] = summary["comparison_kind"]
        comparison["label"] = summary["comparison_label"]
    try:
        params = json.loads(row["params"] or "{}")
    except ValueError:
        params = {}
    report["station_id"] = row["station_id"]
    report["station_name"] = (station_public or {}).get("name")
    report["comparison"] = comparison
    report["comparison_kind"] = comparison.get("kind")
    report["comparison_label"] = comparison.get("label")
    report["independent_rescan"] = bool(comparison.get("independent_rescan"))
    report["applied_params"] = params
    report["station_formal_params"] = (station_public or {}).get("formal_params")
    report["threshold_calibration"] = (station_public or {}).get(
        "threshold_calibration"
    )
    report["synthetic"] = bool(comparison.get("is_synthetic"))
    report["occupancy_mode"] = (
        bool(row["occupancy_mode"]) if "occupancy_mode" in row.keys() else False
    )
    report["occupancy_status"] = (
        row["occupancy_status"] if "occupancy_status" in row.keys() else None
    )
    report["baseline_version"] = (
        row["baseline_version"] if "baseline_version" in row.keys() else None
    )
    report["threshold_version"] = (
        row["threshold_version"] if "threshold_version" in row.keys() else None
    )
    if report["occupancy_mode"]:
        report["occupancy"] = _occupancy_detail_from_row(row, summary)

    def enrich_capture(
        target_key: str, public: dict[str, Any] | None, fallback_id: str
    ) -> None:
        existing = (
            report.get(target_key) if isinstance(report.get(target_key), dict) else {}
        )
        source = public or {}
        existing.update(
            {
                "id": source.get("id", fallback_id),
                "station_id": source.get("station_id", row["station_id"]),
                "period": source.get("period"),
                "label": source.get("label"),
                "acquired_at": source.get("acquired_at"),
                "source": source.get("source"),
                "dataset": source.get("dataset"),
                "device_type": source.get("device_type"),
                "independent_rescan": bool(source.get("independent_rescan")),
                "synthetic": bool(source.get("synthetic")),
                "coordinate_system": source.get("coordinate_system"),
                "units": source.get("units"),
                "point_cloud": source.get("point_cloud"),
                "photos": source.get("photo_refs") or existing.get("photos") or [],
            }
        )
        report[target_key] = existing

    enrich_capture("baseline_capture", baseline_public, row["baseline_capture_id"])
    enrich_capture("rescan_capture", rescan_public, row["rescan_capture_id"])
    report["status_note"] = (
        "待复核状态由人工复核更新；合成移位样例与同一期几何对照不代表现场双期变化；"
        "未提供独立测量时不报告位置误差。"
    )
    return report


def _occupancy_detail_from_row(
    row: sqlite3.Row, summary: dict[str, Any]
) -> dict[str, Any] | None:
    if not ("occupancy_mode" in row.keys() and row["occupancy_mode"]):
        return None
    raw = row["occupancy_meta"] if "occupancy_meta" in row.keys() else None
    try:
        meta = json.loads(raw) if raw else {}
    except ValueError:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    status = (
        (row["occupancy_status"] if "occupancy_status" in row.keys() else None)
        or summary.get("occupancy_status")
        or meta.get("status")
    )
    detail = dict(meta)
    detail["status"] = status
    detail["status_label"] = status
    detail.setdefault(
        "occupancy_candidate_count", summary.get("occupancy_candidate_count")
    )
    detail.setdefault("outside_change_count", summary.get("outside_change_count"))
    detail.setdefault("visible_candidate_count", summary.get("visible_candidate_count"))
    detail.setdefault("unobserved_ratio", summary.get("unobserved_ratio"))
    detail.setdefault("need_rescan", summary.get("need_rescan"))
    detail.setdefault("need_retake", summary.get("need_retake"))
    detail.setdefault(
        "baseline_version_id",
        summary.get("baseline_version") or detail.get("baseline_version"),
    )
    detail.setdefault(
        "threshold_version",
        summary.get("threshold_version") or detail.get("threshold_version"),
    )
    return detail


def _change_run_detail(
    run_id: str, *, idempotent_replay: bool = False
) -> dict[str, Any]:
    with db() as conn:
        row = conn.execute("SELECT * FROM change_runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail=f"变化比对运行不存在：{run_id}")
        region_rows = conn.execute(
            "SELECT * FROM change_regions WHERE run_id=? "
            "ORDER BY CASE kind WHEN 'added' THEN 0 ELSE 1 END, voxel_count DESC",
            (run_id,),
        ).fetchall()
    try:
        params = json.loads(row["params"] or "{}")
    except ValueError:
        params = {}
    try:
        summary = json.loads(row["summary"] or "{}")
    except ValueError:
        summary = {}
    try:
        progress = json.loads(row["progress"] or "{}")
    except ValueError:
        progress = {}
    try:
        error = json.loads(row["error"]) if row["error"] else None
    except ValueError:
        error = None
    try:
        registration = json.loads(row["registration"]) if row["registration"] else None
    except ValueError:
        registration = None
    try:
        pairs = json.loads(row["pairs"] or "[]")
    except ValueError:
        pairs = []
    try:
        record_ids = json.loads(row["event_record_ids"] or "[]")
    except ValueError:
        record_ids = []

    def capture_public(capture_id: str | None) -> dict[str, Any] | None:
        if not capture_id:
            return None
        try:
            station = None
            capture = change_inspection.get_capture(capture_id)
            try:
                station = change_inspection.get_station(str(capture.get("station_id")))
            except change_inspection.ChangeValidationError:
                station = None
            return change_inspection._capture_public(capture, station)
        except change_inspection.ChangeValidationError:
            return None

    try:
        station_raw = change_inspection.get_station(str(row["station_id"]))
        station_public = change_inspection._station_public(station_raw)
        station_public["occupancy"] = occupancy_inspection.station_occupancy_public(
            station_raw
        )
    except change_inspection.ChangeValidationError:
        station_public = None

    regions = [_change_region_public(item) for item in region_rows]
    pair_lookup: dict[str, dict[str, Any]] = {}
    for pair in pairs:
        added = pair.get("added_region_id")
        removed = pair.get("removed_region_id")
        if added:
            pair_lookup[added] = {
                "role": "added",
                "paired_region_id": removed,
                "displacement_m": pair.get("displacement_m"),
                "delta_m": pair.get("delta_m"),
                "confirmed_at": pair.get("confirmed_at"),
                "note": pair.get("note"),
            }
        if removed:
            pair_lookup[removed] = {
                "role": "removed",
                "paired_region_id": added,
                "displacement_m": pair.get("displacement_m"),
                "delta_m": pair.get("delta_m"),
                "confirmed_at": pair.get("confirmed_at"),
                "note": pair.get("note"),
            }
    for region in regions:
        if region["id"] in pair_lookup:
            region["pair"] = pair_lookup[region["id"]]
    baseline_public = capture_public(row["baseline_capture_id"])
    rescan_public = capture_public(row["rescan_capture_id"])
    comparison = change_inspection.comparison_classification(
        baseline_public
        or {"id": row["baseline_capture_id"], "station_id": row["station_id"]},
        rescan_public
        or {"id": row["rescan_capture_id"], "station_id": row["station_id"]},
        station_public,
    )
    if summary.get("comparison_kind") and summary.get("comparison_label"):
        comparison["kind"] = summary["comparison_kind"]
        comparison["label"] = summary["comparison_label"]
    occupancy_mode = (
        bool(row["occupancy_mode"]) if "occupancy_mode" in row.keys() else False
    )
    occupancy_detail = (
        _occupancy_detail_from_row(row, summary) if occupancy_mode else None
    )
    detail = {
        "id": row["id"],
        "run_id": row["id"],
        "station_id": row["station_id"],
        "station": station_public,
        "baseline_capture_id": row["baseline_capture_id"],
        "rescan_capture_id": row["rescan_capture_id"],
        "baseline_capture": baseline_public,
        "rescan_capture": rescan_public,
        "comparison": comparison,
        "comparison_kind": comparison.get("kind"),
        "comparison_label": comparison.get("label"),
        "independent_rescan": bool(comparison.get("independent_rescan")),
        "occupancy_mode": occupancy_mode,
        "occupancy": occupancy_detail,
        "occupancy_status": (
            row["occupancy_status"] if "occupancy_status" in row.keys() else None
        )
        or summary.get("occupancy_status"),
        "baseline_version": (
            row["baseline_version"] if "baseline_version" in row.keys() else None
        )
        or summary.get("baseline_version"),
        "threshold_version": (
            row["threshold_version"] if "threshold_version" in row.keys() else None
        )
        or summary.get("threshold_version"),
        "station_formal_params": (station_public or {}).get("formal_params"),
        "threshold_calibration": (station_public or {}).get("threshold_calibration"),
        "label": row["label"],
        "params": params,
        "common_roi": json.loads(row["common_roi"] or "[]") or [],
        "reference_rois": (
            json.loads(row["reference_rois"] or "[]") if row["reference_rois"] else []
        ),
        "exclude_rois": (
            json.loads(row["exclude_rois"] or "[]") if row["exclude_rois"] else []
        ),
        "occluded_rois": (
            json.loads(row["occluded_rois"] or "[]") if row["occluded_rois"] else []
        ),
        "registration": registration,
        "status": row["status"],
        "progress": progress,
        "error": error,
        "summary": summary,
        "regions": regions,
        "added_candidates": [region for region in regions if region["kind"] == "added"],
        "removed_candidates": [
            region for region in regions if region["kind"] == "removed"
        ],
        "pairs": pairs,
        "record_ids": record_ids,
        "report_path": row["report_path"],
        "report_url": (
            f"/api/changes/runs/{row['id']}/report" if row["report_path"] else None
        ),
        "changes_ply_url": (
            f"/api/changes/runs/{row['id']}/changes.ply"
            if row["changes_ply_path"]
            else None
        ),
        "preview_url": (
            f"/api/changes/runs/{row['id']}/preview" if row["preview_path"] else None
        ),
        "synthetic": bool(row["synthetic"]),
        "created_at": row["created_at"],
        "completed_at": row["completed_at"],
        "client_request_id": row["client_request_id"],
        "engine_version": change_inspection.ENGINE_VERSION,
    }
    if idempotent_replay:
        detail["idempotent_replay"] = True
    return detail


def _change_run_row_summary(row: sqlite3.Row) -> dict[str, Any]:
    try:
        summary = json.loads(row["summary"] or "{}")
    except ValueError:
        summary = {}
    try:
        progress = json.loads(row["progress"] or "{}")
    except ValueError:
        progress = {}
    try:
        error = json.loads(row["error"]) if row["error"] else None
    except ValueError:
        error = None
    return {
        "id": row["id"],
        "station_id": row["station_id"],
        "baseline_capture_id": row["baseline_capture_id"],
        "rescan_capture_id": row["rescan_capture_id"],
        "label": row["label"],
        "status": row["status"],
        "created_at": row["created_at"],
        "completed_at": row["completed_at"],
        "synthetic": bool(row["synthetic"]),
        "comparison_kind": summary.get("comparison_kind"),
        "comparison_label": summary.get("comparison_label"),
        "independent_rescan": summary.get("independent_rescan"),
        "occupancy_mode": (
            bool(row["occupancy_mode"]) if "occupancy_mode" in row.keys() else False
        ),
        "occupancy_status": (
            row["occupancy_status"] if "occupancy_status" in row.keys() else None
        )
        or summary.get("occupancy_status"),
        "baseline_version": (
            row["baseline_version"] if "baseline_version" in row.keys() else None
        )
        or summary.get("baseline_version"),
        "threshold_version": (
            row["threshold_version"] if "threshold_version" in row.keys() else None
        )
        or summary.get("threshold_version"),
        "occupancy_candidate_count": summary.get("occupancy_candidate_count"),
        "unobserved_ratio": summary.get("unobserved_ratio"),
        "summary": summary,
        "progress": progress,
        "error_message": (error or {}).get("message") if error else None,
        "report_path": row["report_path"],
    }


def _sync_change_report(run_id: str) -> None:
    with db() as conn:
        row = conn.execute("SELECT * FROM change_runs WHERE id=?", (run_id,)).fetchone()
        if row is None or not row["report_path"]:
            return
        region_rows = conn.execute(
            "SELECT id, review_status, pending_review, pending_reason, visibility FROM change_regions WHERE run_id=?",
            (run_id,),
        ).fetchall()
        pairs = json.loads(row["pairs"] or "[]")
    report_path = ROOT / str(row["report_path"])
    if not report_path.is_file():
        return
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    updates = {item["id"]: item for item in region_rows}
    for key in ("candidates", "added_candidates", "removed_candidates"):
        for entry in report.get(key) or []:
            source = updates.get(entry.get("id"))
            if source:
                entry["review_status"] = source["review_status"]
                entry["pending_review"] = bool(source["pending_review"])
                entry["pending_reason"] = source["pending_reason"]
                entry["visibility"] = (
                    json.loads(source["visibility"]) if source["visibility"] else None
                )
    report["pairs"] = pairs
    report = _enrich_change_report(run_id, report)
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _persist_change_run(
    run_id: str, payload: dict[str, Any], result: dict[str, Any]
) -> None:
    station = result.get("station") or {}
    baseline = result.get("baseline_capture") or {}
    rescan = result.get("rescan_capture") or {}
    registration = result.get("registration") or {}
    comparison = result.get("comparison") or {}
    occupancy = result.get("occupancy") or None
    is_occupancy = bool(occupancy)
    completed_at = datetime.now(timezone.utc).isoformat()
    record_ids: list[str] = []
    region_rows: list[tuple[Any, ...]] = []
    for region in result.get("regions", []):
        record_id = uuid.uuid4().hex
        record_ids.append(record_id)
        evidence = region.get("evidence") or {}
        composite_path = (
            evidence.get("overlay_image") or evidence.get("rescan_image") or ""
        )
        captures_summary = {
            "baseline": {
                "id": baseline.get("id"),
                "station_id": baseline.get("station_id"),
                "period": baseline.get("period"),
                "label": baseline.get("label"),
                "acquired_at": baseline.get("acquired_at"),
                "source": baseline.get("source"),
                "device_type": baseline.get("device_type"),
                "independent_rescan": baseline.get("independent_rescan"),
                "synthetic": baseline.get("synthetic"),
                "dataset": baseline.get("dataset"),
                "point_cloud": baseline.get("point_cloud"),
                "coordinate_system": baseline.get("coordinate_system"),
                "units": baseline.get("units"),
                "photos": baseline.get("photo_refs", []),
            },
            "rescan": {
                "id": rescan.get("id"),
                "station_id": rescan.get("station_id"),
                "period": rescan.get("period"),
                "label": rescan.get("label"),
                "acquired_at": rescan.get("acquired_at"),
                "source": rescan.get("source"),
                "device_type": rescan.get("device_type"),
                "independent_rescan": rescan.get("independent_rescan"),
                "synthetic": rescan.get("synthetic"),
                "dataset": rescan.get("dataset"),
                "point_cloud": rescan.get("point_cloud"),
                "coordinate_system": rescan.get("coordinate_system"),
                "units": rescan.get("units"),
                "photos": rescan.get("photo_refs", []),
            },
        }
        change_payload = {
            "run_id": run_id,
            "region_id": region["id"],
            "region_kind": region["kind"],
            "region_label": region["label"],
            "center_m": region["center_m"],
            "min_m": region["min_m"],
            "max_m": region["max_m"],
            "voxel_count": region["voxel_count"],
            "params": region["params"],
            "review_status": region["review_status"],
            "pending_review": region["pending_review"],
            "pending_reason": region["pending_reason"],
            "visibility": region["visibility"],
            "evidence": evidence,
            "captures": captures_summary,
            "comparison": comparison,
            "comparison_kind": comparison.get("kind"),
            "comparison_label": comparison.get("label"),
            "independent_rescan": comparison.get("independent_rescan"),
            "station_id": station.get("id"),
            "station_name": station.get("name"),
            "sightline": region.get("sightline"),
            "in_inspection_zone": region.get("in_inspection_zone"),
            "zone_scope": region.get("zone_scope"),
            "occupancy_candidate": region.get("occupancy_candidate"),
            "recommended_review": region.get("recommended_review"),
            "registration_summary": {
                "mode": registration.get("mode"),
                "quality": registration.get("quality"),
                "p90_m": (registration.get("residuals") or {}).get("p90_m"),
                "max_p90_m": registration.get("quality_threshold_p90_m"),
                "note": registration.get("note"),
            },
            "synthetic": result.get("synthetic"),
            "source_note": "数据来源、采集时间、工位编号与是否独立复扫均随采集清单保存；未提供独立测量时不报告位置误差。",
        }
        in_zone = region.get("in_inspection_zone")
        occupancy_candidate = bool(region.get("occupancy_candidate"))
        if is_occupancy:
            if occupancy_candidate:
                anomaly_type = "检修区占用候选"
            elif in_zone is False:
                anomaly_type = "检修区外变化"
            elif region.get("kind") == "removed":
                anomaly_type = "检修区移除变化"
            else:
                anomaly_type = "检修区变化候选"
        else:
            anomaly_type = "两期变化候选"
        occupancy_record = None
        if is_occupancy:
            occupancy_record = {
                "run_id": run_id,
                "region_id": region["id"],
                "overall_status": occupancy.get("status"),
                "in_inspection_zone": in_zone,
                "zone_scope": region.get("zone_scope"),
                "occupancy_candidate": occupancy_candidate,
                "sightline": region.get("sightline"),
                "recommended_review": region.get("recommended_review"),
                "baseline_version": occupancy.get("baseline_version_id"),
                "threshold_version": occupancy.get("threshold_version"),
                "inspection_zone": occupancy.get("inspection_zone"),
                "unobserved_areas": occupancy.get("unobserved_areas"),
                "review_status": region["review_status"],
                "reasons": occupancy.get("reasons"),
                "rescan_acquired_at": occupancy.get("rescan_acquired_at"),
                "rescan_device_type": occupancy.get("rescan_device_type"),
                "rescan_source": occupancy.get("rescan_source"),
                "acquisition_route_label": occupancy.get("acquisition_route_label"),
            }
        record = {
            "id": record_id,
            "device_id": region["id"],
            "anomaly_type": anomaly_type,
            "captured_at": completed_at,
            "evidence_path": composite_path,
            "status": region["label"],
            "x": float(region["center_m"][0]),
            "y": float(region["center_m"][1]),
            "z": float(region["center_m"][2]),
            "review_status": "待复核",
            "source": station.get("source")
            or (
                "合成测试数据（非实测复扫）"
                if result.get("synthetic")
                else "检修区占用巡检"
            ),
            "angle": None,
            "temperature": None,
            "reference_temperature": None,
            "delta": None,
            "details": {
                "layer": "occupancy" if is_occupancy else "change",
                "scene_id": station.get("id"),
                "station_id": station.get("id"),
                "station_name": station.get("name"),
                "coordinate_system": station.get("coordinate_system"),
                "run_id": run_id,
                "region_id": region["id"],
                "review_status": "待复核",
                "comparison": comparison,
                "comparison_kind": comparison.get("kind"),
                "comparison_label": comparison.get("label"),
                "independent_rescan": comparison.get("independent_rescan"),
                "occupancy": occupancy_record,
                "occupancy_status": occupancy.get("status") if occupancy else None,
                "change": change_payload,
                "synthetic": result.get("synthetic"),
            },
        }
        store_record(record)
        region["record_id"] = record_id
        region_rows.append(
            (
                region["id"],
                run_id,
                region["kind"],
                region["label"],
                float(region["center_m"][0]),
                float(region["center_m"][1]),
                float(region["center_m"][2]),
                float(region["min_m"][0]),
                float(region["min_m"][1]),
                float(region["min_m"][2]),
                float(region["max_m"][0]),
                float(region["max_m"][1]),
                float(region["max_m"][2]),
                int(region["voxel_count"]),
                json.dumps(region["params"], ensure_ascii=False),
                region["review_status"],
                1 if region["pending_review"] else 0,
                region["pending_reason"],
                json.dumps(region["visibility"], ensure_ascii=False),
                record_id,
                json.dumps(region["evidence"], ensure_ascii=False),
                None,
                None,
            )
        )
    summary = dict(result.get("summary") or {})
    summary["record_ids"] = record_ids
    if is_occupancy:
        summary.update(
            {
                "occupancy_mode": True,
                "occupancy_status": occupancy.get("status"),
                "occupancy_candidate_count": occupancy.get("occupancy_candidate_count"),
                "outside_change_count": occupancy.get("outside_change_count"),
                "visible_candidate_count": occupancy.get("visible_candidate_count"),
                "unobserved_ratio": occupancy.get("unobserved_ratio"),
                "need_rescan": occupancy.get("need_rescan"),
                "need_retake": occupancy.get("need_retake"),
                "baseline_version": occupancy.get("baseline_version_id"),
                "threshold_version": occupancy.get("threshold_version"),
            }
        )
    with db() as conn:
        conn.execute("DELETE FROM change_regions WHERE run_id=?", (run_id,))
        conn.executemany(
            """INSERT INTO change_regions
            (id, run_id, kind, label, center_x, center_y, center_z,
             min_x, min_y, min_z, max_x, max_y, max_z, voxel_count, params,
             review_status, pending_review, pending_reason, visibility, record_id,
             evidence, note, reviewed_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            region_rows,
        )
        conn.execute(
            """UPDATE change_runs SET status='completed', progress=?, summary=?,
               registration=?, report_path=?, changes_ply_path=?, preview_path=?,
               event_record_ids=?, completed_at=?, synthetic=?, error=NULL,
               occupancy_mode=?, baseline_version=?, threshold_version=?,
               occupancy_status=?, occupancy_meta=?
               WHERE id=?""",
            (
                _change_progress(
                    "完成",
                    100,
                    (
                        "占用巡检完成，候选区域与证据已保存"
                        if is_occupancy
                        else "比对完成，候选区域与证据已保存"
                    ),
                ),
                json.dumps(summary, ensure_ascii=False),
                json.dumps(registration, ensure_ascii=False),
                result.get("report_path"),
                result.get("changes_ply_path"),
                result.get("preview_path"),
                json.dumps(record_ids),
                completed_at,
                1 if result.get("synthetic") else 0,
                1 if is_occupancy else 0,
                occupancy.get("baseline_version_id") if occupancy else None,
                occupancy.get("threshold_version") if occupancy else None,
                occupancy.get("status") if occupancy else None,
                json.dumps(occupancy, ensure_ascii=False) if occupancy else None,
                run_id,
            ),
        )


def _execute_change_run(run_id: str, payload: dict[str, Any]) -> None:
    def on_progress(stage: str, percent: int, message: str) -> None:
        with db() as conn:
            conn.execute(
                "UPDATE change_runs SET progress=? WHERE id=?",
                (_change_progress(stage, percent, message), run_id),
            )

    try:
        with db() as conn:
            conn.execute(
                "UPDATE change_runs SET status='running', progress=?, error=NULL WHERE id=?",
                (_change_progress("准备中", 2, "已启动比对任务"), run_id),
            )
        result = change_inspection.analyze_pair(payload, run_id, progress=on_progress)
        _persist_change_run(run_id, payload, result)
    except change_inspection.ChangeValidationError as exc:
        error = exc.payload()
        occupancy_failed = bool(payload.get("occupancy_mode"))
        if occupancy_failed:
            error["need_rescan"] = True
            error["occupancy_status"] = (
                occupancy_inspection.OCCUPANCY_STATUS_REGISTRATION_FAILED
            )
        with db() as conn:
            conn.execute(
                "UPDATE change_runs SET status='failed', error=?, progress=?, occupancy_status=?, occupancy_meta=? WHERE id=?",
                (
                    json.dumps(error, ensure_ascii=False),
                    _change_progress(
                        error["stage"], 100, error["message"], failed=True
                    ),
                    (
                        occupancy_inspection.OCCUPANCY_STATUS_REGISTRATION_FAILED
                        if occupancy_failed
                        else None
                    ),
                    (
                        json.dumps(
                            {
                                **(payload.get("occupancy_meta") or {}),
                                "status": occupancy_inspection.OCCUPANCY_STATUS_REGISTRATION_FAILED,
                                "need_rescan": True,
                                "reasons": [error.get("message")]
                                + [
                                    item.get("message")
                                    for item in error.get("issues", [])
                                    if item.get("message")
                                    and item.get("message") != error.get("message")
                                ],
                            },
                            ensure_ascii=False,
                        )
                        if occupancy_failed
                        else None
                    ),
                    run_id,
                ),
            )
    except Exception as exc:  # unexpected processing failure
        error = {
            "stage": "处理异常",
            "code": type(exc).__name__,
            "message": f"比对处理异常：{exc}",
            "issues": [{"code": type(exc).__name__, "message": str(exc)}],
        }
        with db() as conn:
            conn.execute(
                "UPDATE change_runs SET status='failed', error=?, progress=? WHERE id=?",
                (
                    json.dumps(error, ensure_ascii=False),
                    _change_progress("处理异常", 100, error["message"], failed=True),
                    run_id,
                ),
            )


def _reset_failed_change_run(run_id: str) -> None:
    with db() as conn:
        region_rows = conn.execute(
            "SELECT record_id FROM change_regions WHERE run_id=?", (run_id,)
        ).fetchall()
        for item in region_rows:
            if item["record_id"]:
                conn.execute("DELETE FROM inspections WHERE id=?", (item["record_id"],))
        conn.execute("DELETE FROM change_regions WHERE run_id=?", (run_id,))
        conn.execute(
            """UPDATE change_runs SET status='queued', progress=?, error=NULL,
               summary='{}', registration=NULL, report_path=NULL, changes_ply_path=NULL,
               preview_path=NULL, event_record_ids='[]', pairs='[]', completed_at=NULL,
               occupancy_status='queued'
               WHERE id=?""",
            (_change_progress("准备中", 0, "重新开始比对"), run_id),
        )


@app.get("/api/changes/catalog")
def changes_catalog() -> dict[str, Any]:
    catalog = change_inspection.catalog()
    for station in catalog.get("stations", []):
        try:
            raw = change_inspection.get_station(str(station.get("id")))
            station["occupancy"] = occupancy_inspection.station_occupancy_public(raw)
        except change_inspection.ChangeValidationError:
            station["occupancy"] = None
    return catalog


@app.post("/api/changes/precheck")
def changes_precheck(request: ChangeRunRequest) -> dict[str, Any]:
    return change_inspection.precheck(request.model_dump())


@app.post("/api/changes/captures")
def changes_register_capture(request: ChangeCaptureCreate) -> dict[str, Any]:
    try:
        return change_inspection.register_capture(request.model_dump())
    except change_inspection.ChangeValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.payload()) from exc


@app.post("/api/changes/stations/{station_id}/thresholds")
def changes_save_thresholds(
    station_id: str, request: ChangeThresholdSaveRequest
) -> dict[str, Any]:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM change_runs WHERE id=?", (request.source_run_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=404, detail=f"比对运行不存在：{request.source_run_id}"
        )
    if row["station_id"] != station_id:
        raise HTTPException(
            status_code=422, detail="来源运行不属于所选工位，无法保存正式阈值"
        )
    if row["status"] != "completed":
        raise HTTPException(
            status_code=422, detail="只有已完成的比对运行可以保存为正式阈值"
        )
    try:
        params = json.loads(row["params"] or "{}")
        registration = json.loads(row["registration"]) if row["registration"] else {}
        summary = json.loads(row["summary"] or "{}")
        reference_rois = (
            json.loads(row["reference_rois"] or "[]") if row["reference_rois"] else []
        )
        exclude_rois = (
            json.loads(row["exclude_rois"] or "[]") if row["exclude_rois"] else []
        )
        saved = change_inspection.save_threshold_calibration(
            station_id,
            source_run_id=row["id"],
            baseline_capture_id=row["baseline_capture_id"],
            rescan_capture_id=row["rescan_capture_id"],
            params=params,
            registration=registration,
            summary=summary,
            reference_rois=reference_rois,
            exclude_rois=exclude_rois,
            note=request.note,
        )
    except change_inspection.ChangeValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.payload()) from exc
    return {"station_id": station_id, "source_run_id": row["id"], **saved}


@app.post("/api/changes/captures/upload")
async def changes_upload_capture(
    file: UploadFile = File(...),
    station_id: str = Form(...),
    label: str = Form(...),
    period: str = Form("T1"),
    capture_id: str = Form(""),
    acquired_at: str = Form(""),
    source: str = Form(""),
    dataset: str = Form(""),
    device_type: str = Form(""),
    route: str = Form(""),
    standpoint: str = Form(""),
    independent_rescan: bool = Form(False),
    acquisition_id: str = Form(""),
    same_period_group: str = Form(""),
    synthetic: bool = Form(False),
    coordinate_system: str = Form(""),
    units: str = Form("m"),
    photos: str = Form("[]"),
    photo_files: list[UploadFile] | None = File(None),
    camera_poses: str = Form("[]"),
    occluded_rois: str = Form("[]"),
    transform: str = Form(""),
    measurement: str = Form(""),
    allow_non_metric: bool = Form(False),
    note: str = Form(""),
) -> dict[str, Any]:
    filename = str(file.filename or "").lower()
    if not filename.endswith(".ply"):
        raise HTTPException(
            status_code=422, detail="首版仅支持导入 PLY 点云文件（.ply）"
        )
    new_id = capture_id.strip() or (
        f"upload-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6]}"
    )
    safe_id = (
        "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in new_id).strip("-")
        or new_id
    )
    change_inspection.ensure_dirs()
    target = change_inspection.UPLOADS_DIR / f"{safe_id}.ply"
    total = 0
    with target.open("wb") as output:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > 800 * 1024 * 1024:
                output.close()
                target.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="PLY 文件超过 800 MB 上限")
            output.write(chunk)
    try:
        parsed_photos = json.loads(photos) if photos else []
        parsed_cameras = json.loads(camera_poses) if camera_poses else []
        parsed_occluded = json.loads(occluded_rois) if occluded_rois else []
        parsed_transform = json.loads(transform) if transform.strip() else None
        parsed_measurement = json.loads(measurement) if measurement.strip() else None
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail=f"表单 JSON 字段无效：{exc}"
        ) from exc

    def as_list(value: Any) -> list[Any]:
        if isinstance(value, list):
            return value
        return [value] if value else []

    saved_photos = [str(item) for item in as_list(parsed_photos)]
    if photo_files:
        change_inspection.PHOTOS_DIR.mkdir(parents=True, exist_ok=True)
        for index, upload in enumerate(photo_files):
            if upload is None or not upload.filename:
                continue
            original_suffix = Path(upload.filename).suffix.lower()
            if original_suffix not in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
                raise HTTPException(
                    status_code=422,
                    detail=f"现场证据照片仅支持 PNG/JPG/JPEG/WEBP/BMP：{upload.filename}",
                )
            photo_name = f"{safe_id}_photo_{index + 1:02d}{original_suffix}"
            photo_path = change_inspection.PHOTOS_DIR / photo_name
            total_photo = 0
            with photo_path.open("wb") as output:
                while True:
                    chunk = await upload.read(1024 * 1024)
                    if not chunk:
                        break
                    total_photo += len(chunk)
                    if total_photo > 60 * 1024 * 1024:
                        output.close()
                        photo_path.unlink(missing_ok=True)
                        raise HTTPException(
                            status_code=413, detail="单张照片超过 60 MB 上限"
                        )
                    output.write(chunk)
            saved_photos.append(
                photo_path.resolve().relative_to(ROOT.resolve()).as_posix()
            )

    entry = {
        "station_id": station_id,
        "period": period,
        "label": label,
        "acquired_at": acquired_at or datetime.now(timezone.utc).isoformat(),
        "source": source or "本地导入已配准米制 PLY（来源待补充）",
        "dataset": dataset or "CHANGE-IMPORTED",
        "device_type": device_type or "未注明",
        "route": route or None,
        "standpoint": standpoint or None,
        "independent_rescan": bool(independent_rescan),
        "acquisition_id": acquisition_id or None,
        "same_period_group": same_period_group or None,
        "synthetic": bool(synthetic),
        "point_cloud": target.resolve().relative_to(ROOT.resolve()).as_posix(),
        "photos": saved_photos,
        "coordinate_system": coordinate_system,
        "units": units,
        "allow_non_metric_evidence": bool(allow_non_metric),
        "camera_poses": as_list(parsed_cameras),
        "occluded_rois": as_list(parsed_occluded),
        "transform": parsed_transform,
        "measurement": parsed_measurement,
        "note": note
        or "用户导入的已配准米制 PLY；原始文件保留在 data/changes/uploads。",
    }
    try:
        capture = change_inspection.register_capture(entry)
    except change_inspection.ChangeValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.payload()) from exc
    return capture


@app.get("/api/changes/captures/{capture_id}/cloud")
def changes_capture_cloud(capture_id: str) -> FileResponse:
    try:
        capture = change_inspection.get_capture(capture_id)
        path = change_inspection._resolve_data_file(capture["point_cloud"])
    except change_inspection.ChangeValidationError as exc:
        raise HTTPException(status_code=404, detail=exc.message) from exc
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename=path.name,
        headers={"Cache-Control": "public, max-age=300"},
    )


@app.post("/api/changes/runs")
def changes_start_run(request: ChangeRunRequest) -> dict[str, Any]:
    payload = request.model_dump()
    client_key = normalize_client_key(request.client_request_id)
    if client_key:
        with db() as conn:
            existing = conn.execute(
                "SELECT * FROM change_runs WHERE client_request_id=?", (client_key,)
            ).fetchone()
        if existing is not None:
            return _change_run_detail(existing["id"], idempotent_replay=True)
    try:
        config = change_inspection.build_resolved_config(payload)
    except change_inspection.ChangeValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.payload()) from exc
    dedupe_key = _change_dedupe_key(payload, config)
    with db() as conn:
        existing = conn.execute(
            "SELECT * FROM change_runs WHERE dedupe_key=?", (dedupe_key,)
        ).fetchone()
    if existing is not None:
        if existing["status"] == "failed":
            run_id = existing["id"]
            _reset_failed_change_run(run_id)
            with db() as conn:
                conn.execute(
                    "UPDATE change_runs SET client_request_id=?, label=?, created_at=? WHERE id=?",
                    (
                        client_key,
                        config["label"],
                        datetime.now(timezone.utc).isoformat(),
                        run_id,
                    ),
                )
        else:
            return _change_run_detail(existing["id"], idempotent_replay=True)
    else:
        run_id = change_inspection.next_run_id()
        created_at = datetime.now(timezone.utc).isoformat()
        occupancy_meta = (
            payload.get("occupancy_meta")
            if isinstance(payload.get("occupancy_meta"), dict)
            else None
        )
        occupancy_mode = bool(payload.get("occupancy_mode"))
        with db() as conn:
            conn.execute(
                """INSERT INTO change_runs
                (id, dedupe_key, station_id, baseline_capture_id, rescan_capture_id,
                 label, params, common_roi, baseline_transform, rescan_transform,
                 reference_rois, exclude_rois, occluded_rois, status, progress,
                 summary, pairs, event_record_ids, client_request_id, created_at, synthetic,
                 occupancy_mode, baseline_version, threshold_version, occupancy_status, occupancy_meta)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    run_id,
                    dedupe_key,
                    config["station"].get("id"),
                    config["baseline"].get("id"),
                    config["rescan"].get("id"),
                    config["label"],
                    json.dumps(config["params"], ensure_ascii=False),
                    json.dumps(config["common_roi"], ensure_ascii=False),
                    json.dumps(
                        config["baseline_transform"] or {"type": "identity"},
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        config["rescan_transform"] or {"type": "identity"},
                        ensure_ascii=False,
                    ),
                    json.dumps(config["reference_rois"], ensure_ascii=False),
                    json.dumps(config["exclude_rois"], ensure_ascii=False),
                    json.dumps(config["occluded_rois"], ensure_ascii=False),
                    "queued",
                    _change_progress("排队中", 0, "等待开始比对"),
                    "{}",
                    "[]",
                    "[]",
                    client_key,
                    created_at,
                    (
                        1
                        if (
                            config["station"].get("synthetic")
                            or config["baseline"].get("synthetic")
                            or config["rescan"].get("synthetic")
                        )
                        else 0
                    ),
                    1 if occupancy_mode else 0,
                    (occupancy_meta or {}).get("baseline_version"),
                    (occupancy_meta or {}).get("threshold_version"),
                    "queued" if occupancy_mode else None,
                    (
                        json.dumps(occupancy_meta, ensure_ascii=False)
                        if occupancy_meta
                        else None
                    ),
                ),
            )
    threading.Thread(
        target=_execute_change_run, args=(run_id, payload), daemon=True
    ).start()
    return _change_run_detail(run_id)


@app.get("/api/changes/runs")
def changes_runs() -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM change_runs ORDER BY created_at DESC LIMIT 60"
        ).fetchall()
    return [_change_run_row_summary(row) for row in rows]


@app.get("/api/changes/runs/{run_id}")
def changes_run_detail(run_id: str) -> dict[str, Any]:
    return _change_run_detail(run_id)


@app.post("/api/changes/runs/{run_id}/regions/{region_id}/review")
def changes_region_review(
    run_id: str, region_id: str, request: ChangeRegionReviewRequest
) -> dict[str, Any]:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM change_regions WHERE id=? AND run_id=?", (region_id, run_id)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail=f"变化候选不存在：{region_id}")
        reviewed_at = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "UPDATE change_regions SET review_status=?, reviewed_at=? WHERE id=?",
            (request.review_status, reviewed_at, region_id),
        )
        record_id = row["record_id"]
        if record_id:
            record_row = conn.execute(
                "SELECT * FROM inspections WHERE id=?", (record_id,)
            ).fetchone()
            if record_row is not None:
                details = json.loads(record_row["details"] or "{}")
                details["review_status"] = request.review_status
                details["reviewed_at"] = reviewed_at
                change_detail = details.get("change")
                if isinstance(change_detail, dict):
                    change_detail["review_status"] = request.review_status
                    change_detail["reviewed_at"] = reviewed_at
                occupancy_detail = details.get("occupancy")
                if isinstance(occupancy_detail, dict):
                    occupancy_detail["review_status"] = request.review_status
                    occupancy_detail["reviewed_at"] = reviewed_at
                details["occupancy_review_status"] = request.review_status
                inspection_review = (
                    "待复核" if request.review_status == "待复核" else "已完成"
                )
                conn.execute(
                    "UPDATE inspections SET review_status=?, details=? WHERE id=?",
                    (
                        inspection_review,
                        json.dumps(details, ensure_ascii=False),
                        record_id,
                    ),
                )
    _sync_change_report(run_id)
    return _change_run_detail(run_id)


@app.get("/api/occupancy/stations")
def occupancy_stations() -> list[dict[str, Any]]:
    registry = change_inspection.load_registry()
    result = []
    for station in registry.get("stations", []):
        try:
            public = occupancy_inspection.station_occupancy_public(station, registry)
        except Exception:  # noqa: BLE001 - skip malformed station entries
            continue
        if not public.get("enabled") and station.get("id") not in (
            "iris2-zoneA-valve",
            "real-station-01",
        ):
            # Keep disabled demo stations out of the daily occupancy selector, except real pending stations.
            continue
        result.append(
            {
                "station_id": station.get("id"),
                "name": station.get("name"),
                "source": station.get("source"),
                "synthetic": bool(station.get("synthetic")),
                "real_rescan_pending": bool(station.get("real_rescan_pending")),
                "status_label": station.get("status_label"),
                "note": station.get("note"),
                "occupancy": public,
            }
        )
    return result


@app.get("/api/occupancy/stations/{station_id}/config")
def occupancy_station_config(station_id: str) -> dict[str, Any]:
    try:
        raw = change_inspection.get_station(station_id)
    except change_inspection.ChangeValidationError as exc:
        raise HTTPException(status_code=404, detail=exc.payload()) from exc
    return occupancy_inspection.station_occupancy_public(raw)


@app.put("/api/occupancy/stations/{station_id}/config")
def occupancy_update_station_config(
    station_id: str, payload: dict[str, Any] = Body(...)
) -> dict[str, Any]:
    try:
        return occupancy_inspection.update_station_config(station_id, payload)
    except change_inspection.ChangeValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.payload()) from exc


@app.post("/api/occupancy/stations/{station_id}/baselines")
def occupancy_publish_baseline(
    station_id: str, request: OccupancyBaselineRequest
) -> dict[str, Any]:
    try:
        return occupancy_inspection.publish_baseline(station_id, request.model_dump())
    except change_inspection.ChangeValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.payload()) from exc


@app.post("/api/occupancy/stations/{station_id}/baselines/{version_id}/activate")
def occupancy_activate_baseline(station_id: str, version_id: str) -> dict[str, Any]:
    try:
        return occupancy_inspection.activate_baseline(station_id, version_id)
    except change_inspection.ChangeValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.payload()) from exc


@app.post("/api/occupancy/inspect")
def occupancy_inspect(request: OccupancyInspectRequest) -> dict[str, Any]:
    overrides = {
        key: value
        for key, value in {
            "voxel_mm": request.voxel_mm,
            "tolerance_mm": request.tolerance_mm,
            "min_voxels": request.min_voxels,
            "registration_mode": request.registration_mode,
            "max_registration_p90_m": request.max_registration_p90_m,
            "visibility_check": request.visibility_check,
        }.items()
        if value is not None
    }
    try:
        payload = occupancy_inspection.build_inspect_payload(
            request.station_id,
            request.rescan_capture_id,
            client_request_id=request.client_request_id,
            note=request.note,
            overrides=overrides,
            label=request.label,
        )
    except change_inspection.ChangeValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.payload()) from exc
    client_key = normalize_client_key(request.client_request_id)
    if client_key:
        with db() as conn:
            existing = conn.execute(
                "SELECT * FROM change_runs WHERE client_request_id=?", (client_key,)
            ).fetchone()
        if existing is not None:
            return _change_run_detail(existing["id"], idempotent_replay=True)
    try:
        change_inspection.build_resolved_config(payload)
    except change_inspection.ChangeValidationError as exc:
        error = exc.payload()
        error["need_rescan"] = True
        error["occupancy_status"] = (
            occupancy_inspection.OCCUPANCY_STATUS_REGISTRATION_FAILED
        )
        reasons = [error.get("message")] + [
            item.get("message")
            for item in (error.get("issues") or [])
            if item.get("message") and item.get("message") != error.get("message")
        ]
        meta = {
            **(payload.get("occupancy_meta") or {}),
            **(payload.get("occupancy_snapshot") or {}),
            "status": occupancy_inspection.OCCUPANCY_STATUS_REGISTRATION_FAILED,
            "need_rescan": True,
            "need_retake": False,
            "reasons": reasons,
            "occupancy_candidate_count": 0,
            "outside_change_count": 0,
            "visible_candidate_count": 0,
            "unobserved_areas": [],
        }
        meta.update(payload.get("occupancy_meta") or {})
        meta["status"] = occupancy_inspection.OCCUPANCY_STATUS_REGISTRATION_FAILED
        meta["need_rescan"] = True
        meta["reasons"] = reasons
        run_id = change_inspection.next_run_id()
        created_at = datetime.now(timezone.utc).isoformat()
        station_raw = change_inspection.get_station(request.station_id)
        station_public = change_inspection._station_public(station_raw)
        with db() as conn:
            conn.execute(
                """INSERT INTO change_runs
                (id, dedupe_key, station_id, baseline_capture_id, rescan_capture_id,
                 label, params, common_roi, baseline_transform, rescan_transform,
                 reference_rois, exclude_rois, occluded_rois, status, progress,
                 error, summary, pairs, event_record_ids, client_request_id, created_at,
                 completed_at, synthetic, occupancy_mode, baseline_version,
                 threshold_version, occupancy_status, occupancy_meta)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    run_id,
                    None,
                    request.station_id,
                    payload["baseline_capture_id"],
                    payload["rescan_capture_id"],
                    payload.get("label"),
                    json.dumps(
                        {
                            "voxel_mm": payload.get("voxel_mm"),
                            "tolerance_mm": payload.get("tolerance_mm"),
                            "min_voxels": payload.get("min_voxels"),
                            "registration_mode": payload.get("registration_mode"),
                            "max_registration_p90_m": payload.get(
                                "max_registration_p90_m"
                            ),
                            "visibility_check": payload.get("visibility_check"),
                        },
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        payload.get("common_roi")
                        or station_public.get("common_roi")
                        or [],
                        ensure_ascii=False,
                    ),
                    json.dumps({"type": "identity"}, ensure_ascii=False),
                    json.dumps({"type": "identity"}, ensure_ascii=False),
                    json.dumps(
                        payload.get("registration_reference_rois") or [],
                        ensure_ascii=False,
                    ),
                    json.dumps(payload.get("exclude_rois") or [], ensure_ascii=False),
                    json.dumps(payload.get("occluded_rois") or [], ensure_ascii=False),
                    "failed",
                    _change_progress(
                        error["stage"], 100, error["message"], failed=True
                    ),
                    json.dumps(error, ensure_ascii=False),
                    json.dumps(
                        {
                            "occupancy_mode": True,
                            "occupancy_status": occupancy_inspection.OCCUPANCY_STATUS_REGISTRATION_FAILED,
                            "need_rescan": True,
                            "baseline_version": (
                                payload.get("occupancy_meta") or {}
                            ).get("baseline_version"),
                            "threshold_version": (
                                payload.get("occupancy_meta") or {}
                            ).get("threshold_version"),
                        },
                        ensure_ascii=False,
                    ),
                    "[]",
                    "[]",
                    client_key,
                    created_at,
                    created_at,
                    (
                        1
                        if (
                            station_public.get("synthetic")
                            or bool(
                                payload.get("occupancy_snapshot", {}).get("synthetic")
                            )
                        )
                        else 0
                    ),
                    1,
                    (payload.get("occupancy_meta") or {}).get("baseline_version"),
                    (payload.get("occupancy_meta") or {}).get("threshold_version"),
                    occupancy_inspection.OCCUPANCY_STATUS_REGISTRATION_FAILED,
                    json.dumps(meta, ensure_ascii=False),
                ),
            )
        return _change_run_detail(run_id)
    return changes_start_run(ChangeRunRequest(**payload))


@app.get("/api/occupancy/runs")
def occupancy_runs(station_id: str | None = None) -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM change_runs WHERE occupancy_mode=1 ORDER BY created_at DESC LIMIT 80"
        ).fetchall()
    summaries = [_change_run_row_summary(row) for row in rows]
    if station_id:
        summaries = [item for item in summaries if item.get("station_id") == station_id]
    return summaries


@app.post("/api/changes/runs/{run_id}/move-pairs")
def changes_move_pair(run_id: str, request: ChangeMovePairRequest) -> dict[str, Any]:
    with db() as conn:
        run_row = conn.execute(
            "SELECT * FROM change_runs WHERE id=?", (run_id,)
        ).fetchone()
        if run_row is None:
            raise HTTPException(status_code=404, detail=f"变化比对运行不存在：{run_id}")
        added_row = conn.execute(
            "SELECT * FROM change_regions WHERE id=? AND run_id=? AND kind='added'",
            (request.added_region_id, run_id),
        ).fetchone()
        removed_row = conn.execute(
            "SELECT * FROM change_regions WHERE id=? AND run_id=? AND kind='removed'",
            (request.removed_region_id, run_id),
        ).fetchone()
        if added_row is None or removed_row is None:
            raise HTTPException(
                status_code=404,
                detail="需分别选择一个“新增候选”和一个“消失候选”才能确认同一次移位",
            )
        added_center = np.asarray(
            [added_row["center_x"], added_row["center_y"], added_row["center_z"]],
            dtype=np.float64,
        )
        removed_center = np.asarray(
            [removed_row["center_x"], removed_row["center_y"], removed_row["center_z"]],
            dtype=np.float64,
        )
        delta = added_center - removed_center
        displacement = float(np.linalg.norm(delta))
        pairs = json.loads(run_row["pairs"] or "[]")
        pairs = [
            pair
            for pair in pairs
            if pair.get("added_region_id")
            not in (request.added_region_id, request.removed_region_id)
            and pair.get("removed_region_id")
            not in (request.added_region_id, request.removed_region_id)
        ]
        pairs.append(
            {
                "id": f"pair-{uuid.uuid4().hex[:8]}",
                "added_region_id": request.added_region_id,
                "removed_region_id": request.removed_region_id,
                "from_center_m": np.round(removed_center, 4).tolist(),
                "to_center_m": np.round(added_center, 4).tolist(),
                "delta_m": np.round(delta, 4).tolist(),
                "displacement_m": round(displacement, 4),
                "note": request.note,
                "confirmed_at": datetime.now(timezone.utc).isoformat(),
                "note_text": "由巡检人员确认的一增一减同一次移位；位移为两候选中心差，非独立测量精度。",
            }
        )
        conn.execute(
            "UPDATE change_runs SET pairs=? WHERE id=?",
            (json.dumps(pairs, ensure_ascii=False), run_id),
        )
    _sync_change_report(run_id)
    return _change_run_detail(run_id)


@app.get("/api/changes/runs/{run_id}/changes.ply")
def changes_run_ply(run_id: str) -> FileResponse:
    with db() as conn:
        row = conn.execute(
            "SELECT changes_ply_path FROM change_runs WHERE id=?", (run_id,)
        ).fetchone()
    if row is None or not row["changes_ply_path"]:
        raise HTTPException(status_code=404, detail="变化点云尚未生成")
    path = (ROOT / str(row["changes_ply_path"])).resolve()
    if not path.is_file():
        raise HTTPException(status_code=404, detail="变化点云文件不存在")
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename="changes.ply",
        headers={"Cache-Control": "public, max-age=300"},
    )


@app.get("/api/changes/runs/{run_id}/preview")
def changes_run_preview(run_id: str) -> FileResponse:
    with db() as conn:
        row = conn.execute(
            "SELECT preview_path FROM change_runs WHERE id=?", (run_id,)
        ).fetchone()
    if row is None or not row["preview_path"]:
        raise HTTPException(status_code=404, detail="变化预览尚未生成")
    path = (ROOT / str(row["preview_path"])).resolve()
    if not path.is_file():
        raise HTTPException(status_code=404, detail="变化预览文件不存在")
    return FileResponse(path, media_type="text/html")


@app.get("/api/changes/runs/{run_id}/report")
def changes_run_report(run_id: str) -> dict[str, Any]:
    with db() as conn:
        row = conn.execute(
            "SELECT report_path FROM change_runs WHERE id=?", (run_id,)
        ).fetchone()
    if row is None or not row["report_path"]:
        raise HTTPException(status_code=404, detail="变化报告尚未生成")
    path = (ROOT / str(row["report_path"])).resolve()
    if not path.is_file():
        raise HTTPException(status_code=404, detail="变化报告文件不存在")
    report = json.loads(path.read_text(encoding="utf-8"))
    report = _enrich_change_report(run_id, report)
    try:
        path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError:
        pass
    return report


EMBEDDED_MOTION_DEMOS = ("rh20t", "iris", "rgbd", "industrial", "factory", "arm")


@app.get("/api/motion/embedded")
def motion_embedded() -> dict[str, Any]:
    """Availability of the self-contained embedded demo pages under data/motion.

    Those pages are generated locally by scripts/pack_*.py and are not shipped
    with the repository (data/ is ignored), so the console checks first and
    shows build instructions instead of a blank iframe on a fresh clone.
    """
    motion_root = (DATA_DIR / "motion").resolve()
    items: dict[str, dict[str, Any]] = {}
    for name in EMBEDDED_MOTION_DEMOS:
        page = (motion_root / name / "index.html").resolve()
        available = page.is_relative_to(motion_root) and page.is_file()
        items[name] = {
            "url": f"/data/motion/{name}/index.html",
            "available": available,
            "size_mb": round(page.stat().st_size / 1_048_576, 1) if available else None,
        }
    return {
        "available": {name: item["available"] for name, item in items.items()},
        "items": items,
    }


@app.get("/api/motion/cases")
def motion_cases() -> dict[str, Any]:
    return motion_demo.case_public_list()


@app.get("/api/motion/cases/{case_id}")
def motion_case_detail(case_id: str) -> dict[str, Any]:
    try:
        return motion_demo.public_case_detail(case_id)
    except motion_demo.MotionDemoError as exc:
        raise HTTPException(
            status_code=exc.status, detail={"code": exc.code, "message": exc.message}
        ) from exc


@app.post("/api/motion/cases/{case_id}/evaluate")
def motion_case_evaluate(
    case_id: str, payload: dict[str, Any] = Body(default={})
) -> dict[str, Any]:
    try:
        return motion_demo.evaluate_by_id(case_id, payload)
    except motion_demo.MotionDemoError as exc:
        raise HTTPException(
            status_code=exc.status, detail={"code": exc.code, "message": exc.message}
        ) from exc


@app.post("/api/motion/cases/{case_id}/evidence.zip")
def motion_evidence_export(case_id: str, payload: dict[str, Any] = Body(default={})):
    try:
        data = motion_demo.evidence_bundle(case_id, payload.get("params"))
    except motion_demo.MotionDemoError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    except (ValueError, OSError) as exc:
        raise HTTPException(
            status_code=409, detail="点云数据不完整，请重新生成"
        ) from exc
    return Response(
        data,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="inspection.zip"'},
    )


@app.get("/api/motion/cases/{case_id}/report")
def motion_case_report(case_id: str, format: str = "json"):
    """Export an engineering inspection report (JSON or CSV events table)."""
    try:
        report = motion_demo.case_report(case_id)
    except motion_demo.MotionDemoError as exc:
        raise HTTPException(
            status_code=exc.status, detail={"code": exc.code, "message": exc.message}
        ) from exc
    if format.lower() != "csv":
        return report
    import csv
    import io

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "case_id",
            "kind",
            "event_type",
            "start_s",
            "end_s",
            "duration_s",
            "peak_t",
            "sample_count",
            "max_area_px",
            "displacement_vggt_units",
            "displacement_m",
            "scale_status",
        ]
    )
    scale_status = (report.get("scale") or {}).get("scale_status") or ""
    for ev in report.get("events") or []:
        writer.writerow(
            [
                report["case_id"],
                report["kind"],
                ev.get("type"),
                ev.get("start_s"),
                ev.get("end_s"),
                ev.get("duration_s"),
                ev.get("peak_t"),
                ev.get("sample_count"),
                ev.get("max_area_px"),
                ev.get("displacement_vggt_units"),
                ev.get("displacement_m"),
                scale_status,
            ]
        )
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="motion-report-{case_id}.csv"'
        },
    )


@app.get("/api/motion/cases/{case_id}/video")
def motion_case_video(case_id: str):
    try:
        case = motion_demo.load_case(case_id)
        path = motion_demo.case_video_path(case)
    except motion_demo.MotionDemoError as exc:
        raise HTTPException(
            status_code=exc.status, detail={"code": exc.code, "message": exc.message}
        ) from exc
    return FileResponse(path, media_type="video/mp4")


@app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
def api_not_found(rest: str) -> dict[str, Any]:
    """Keep unknown API paths JSON 404 instead of falling back to the SPA."""
    raise HTTPException(status_code=404, detail=f"接口不存在：/api/{rest}")


def _frontend_file(relative: str) -> Path | None:
    if not FRONTEND_DIST.is_dir():
        return None
    dist_root = FRONTEND_DIST.resolve()
    candidate = (dist_root / relative).resolve()
    if candidate.is_relative_to(dist_root) and candidate.is_file():
        return candidate
    return None


@app.get("/")
def frontend_index():
    index = _frontend_file("index.html")
    if index is None:
        raise HTTPException(
            status_code=404,
            detail="前端尚未构建（frontend/dist 不存在），请先运行 npm --prefix frontend run build",
        )
    return FileResponse(index)


@app.get("/assets/{asset_path:path}")
def frontend_assets(asset_path: str):
    candidate = _frontend_file(f"assets/{asset_path}")
    if candidate is None:
        raise HTTPException(status_code=404, detail="前端静态资源不存在")
    return FileResponse(candidate)


@app.get("/{asset_path:path}")
def static_assets(asset_path: str):
    normalized_parts = Path(asset_path).as_posix().split("/")
    parts = tuple(normalized_parts)
    allowed = len(parts) >= 2 and parts[:2] in (
        ("data", "evidence"),
        ("data", "demo"),
        ("data", "scenes"),
        ("data", "changes"),
        ("data", "motion"),
        ("frontend", "public"),
    )
    if allowed:
        candidate = (ROOT / asset_path).resolve()
        allowed_roots = [
            EVIDENCE_DIR.resolve(),
            DEMO_DIR.resolve(),
            (DATA_DIR / "scenes").resolve(),
            (DATA_DIR / "changes").resolve(),
            (DATA_DIR / "motion").resolve(),
            (ROOT / "frontend" / "public").resolve(),
        ]
        if (
            candidate.is_relative_to(ROOT.resolve())
            and any(candidate.is_relative_to(root) for root in allowed_roots)
            and candidate.is_file()
        ):
            return FileResponse(candidate)
        raise HTTPException(status_code=404, detail="文件不存在")
    # Built frontend (cache mode unified single entry). API and data routes are
    # registered before this catch-all, so they always win over the SPA fallback.
    direct = _frontend_file(asset_path)
    if direct is not None:
        return FileResponse(direct)
    if "." not in Path(asset_path).name:
        index = _frontend_file("index.html")
        if index is not None:
            return FileResponse(index)
    raise HTTPException(status_code=404, detail="文件不存在")
