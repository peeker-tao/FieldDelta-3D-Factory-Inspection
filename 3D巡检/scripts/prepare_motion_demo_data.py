"""Build the REAL-DATA 3D motion annotation demo assets.

Pipeline (per case):
1. copy the real source video (downloaded by ``fetch_motion_demo_data.py``) into
   ``data/motion/cases/<id>/video.mp4`` for browser playback;
2. extract keyframes and run VGGT-1B (official weights, CPU) via
   ``scripts/motion_vggt_worker.py`` to reconstruct a colored 3D scene cloud +
   per-keyframe depth/intrinsics/extrinsics;
3. analyse real motion:
   - ``gear_rotation``: robust rotational optical-flow fitting inside the gear
     ROI -> measured angular velocity / accumulated angle / direction;
   - ``object_movement``: optical-flow motion mask + connected components ->
     moving-object bounding boxes / centroids, lifted into 3D using VGGT depth;
4. fit 3D annotation geometry:
   - gear: rotation plane (normal), center, ring radius from reconstructed 3D
     points inside the 2D gear ROI;
   - object: 3D zone box (from the reconstructed scene inside the image zone),
     per-sample moving-object 3D points / centroids / trajectories;
5. write annotated evidence frames, ``case.json`` and ``data/motion/registry.json``.

Scale note: VGGT output is in relative (uncalibrated) units; angular velocity and
image-space metrics are real measurements on the video time axis.  All motion
logic is a demonstrable inspection rule set on REAL footage, not a field-validated
fault detector.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
MOTION_DIR = DATA_DIR / "motion"
SOURCE_DIR = MOTION_DIR / "source"
CASES_DIR = MOTION_DIR / "cases"
VGGT_PYTHON = ROOT / ".venv-vggt" / "Scripts" / "python.exe"
WORKER = ROOT / "scripts" / "motion_vggt_worker.py"
PIPELINE_VERSION = "motion-vggt-v4-dense-dynamic-clouds"
# VGGT cache signature version tracks VGGT inputs only (video/keyframes/worker args),
# so downstream analysis/cloud improvements reuse the expensive reconstruction.
VGGT_CACHE_VERSION = "motion-vggt-v3-dynamic-clouds-5kf"
MAX_DYN_POINTS_PER_SAMPLE = 2600


# ---------------------------------------------------------------------------
# Case definitions (real public footage; ROI/zone coordinates in source pixels)


CASES: list[dict] = [
    {
        "id": "gear-clock-30674",
        "kind": "gear_rotation",
        "title": "真实旧时钟齿轮转动 · 三维重建运动标注",
        "subtitle": "Old Clock Gears Rotating（Mixkit #30674，真实拍摄）",
        "source_key": "mixkit_30674",
        "video_file": "mixkit_30674.mp4",
        # Reference-image segmentation measured on Mixkit 30674, frame at 10.01 s.
        # These outlines only select observed RGB-D points, never generate geometry.
        "component_mask": {"center": [357, 193], "rim": [138, 152], "tips": 169,
                           "spokes": 5, "spoke_width": 39, "hub": 49,
                           "bore": 21, "holes": [[276,195],[333,115],[424,144],[425,243],[336,275]]},
        "roi": {"center_px": [360, 180], "radius_px": 172, "name": "主齿轮工作区"},
        "keyframe_times_s": [1.2, 5.6, 10.0, 14.3, 18.6],
        "sample_step_s": 0.25,
        "flow_scale": 0.5,
        "defaults": {
            "target_rpm": -0.45,
            "target_source": "本片段前 2 s 实测中位转速（自动基线，负值=画面逆时针）",
            "deviation_ratio": 0.25,
            "stop_rpm_eps": 0.05,
            "deviation_duration_s": 1.0,
            "stop_duration_s": 1.5,
        },
    },
    {
        "id": "object-lathe-2244",
        "kind": "object_movement",
        "title": "真实车床操作面板 · 手部进入操作区 · 三维重建运动标注",
        "subtitle": "Worker operating an industrial lathe（Mixkit #2244，真实拍摄）",
        "source_key": "mixkit_2244",
        "video_file": "mixkit_2244.mp4",
        "zone": {
            "name": "车床操作面板区",
            "rect_px": [40, 10, 620, 240],
            "note": "车床操作面板按钮/旋钮区域（图像矩形），3D 区域由 VGGT 点云在该矩形内反投影得到",
        },
        "keyframe_times_s": [0.2, 1.2, 2.2, 3.2, 4.2, 5.2, 6.2, 7.2, 8.2, 9.2],
        "sample_step_s": 0.2,
        "flow_scale": 0.5,
        "defaults": {
            "min_area_px": 500,
            "flow_threshold_px": 1.0,
            "zone_mode": "centroid_in_zone",
            "min_duration_s": 0.4,
            "gap_tolerance_s": 1.0,
            "event_label": "手部/移动目标进入车床操作面板区",
        },
    },
    {
        "id": "object-conveyor-20770",
        "kind": "object_movement",
        "title": "真实仓库传送带 · 包裹移动 · 三维重建运动标注",
        "subtitle": "Parcels on a Conveyor Belt（Mixkit #20770，真实拍摄）",
        "source_key": "mixkit_20770",
        "video_file": "mixkit_20770.mp4",
        "zone": {
            "name": "传送带监测区",
            "rect_px": [140, 80, 460, 350],
            "note": "传送带中部监测区（图像矩形），3D 区域由 VGGT 点云反投影得到",
        },
        "keyframe_times_s": [0.4, 1.2, 2.0, 2.8, 3.6, 4.4, 5.2, 6.0, 6.8, 7.6],
        "sample_step_s": 0.2,
        "flow_scale": 0.5,
        "defaults": {
            "min_area_px": 320,
            "flow_threshold_px": 0.9,
            "zone_mode": "centroid_in_zone",
            "event_label": "移动目标经过传送带监测区",
        },
    },
    {
        "id": "object-placer-46965",
        "kind": "object_movement",
        "title": "真实贴装设备 · 运动头移动 · 三维重建运动标注",
        "subtitle": "Machine Placing Components on a Circuit Board（Mixkit #46965，真实拍摄）",
        "source_key": "mixkit_46965",
        "video_file": "mixkit_46965.mp4",
        "zone": {
            "name": "作业头监测区",
            "rect_px": [150, 20, 520, 300],
            "note": "设备作业头活动区（图像矩形），3D 区域由 VGGT 点云在该矩形内反投影得到",
        },
        "keyframe_times_s": [0.4, 5.7, 10.4, 15.4, 19.0],
        "sample_step_s": 0.2,
        "flow_scale": 0.5,
        "defaults": {
            "min_area_px": 220,
            "flow_threshold_px": 0.8,
            "zone_mode": "centroid_in_zone",
            "min_duration_s": 0.4,
            "gap_tolerance_s": 1.0,
            "event_label": "移动目标进入作业头监测区",
        },
    },
    {
        "id": "object-factoryline-21797",
        "kind": "object_movement",
        "title": "真实工厂控制柜与传送线 · 物料移动 · 三维重建运动标注",
        "subtitle": "Conveyor Inside a Factory（Mixkit #21797，真实拍摄）",
        "source_key": "mixkit_21797",
        "video_file": "mixkit_21797.mp4",
        "zone": {
            "name": "传送线物料通道",
            "rect_px": [40, 230, 620, 352],
            "note": "画面下方传送线物料通道（图像矩形），3D 区域由 VGGT 点云在该矩形内反投影得到",
        },
        "keyframe_times_s": [0.5, 7.5, 14.5, 21.5, 28.0],
        "sample_step_s": 0.25,
        "flow_scale": 0.5,
        "defaults": {
            "min_area_px": 140,
            "flow_threshold_px": 0.8,
            "zone_mode": "centroid_in_zone",
            "min_duration_s": 0.4,
            "gap_tolerance_s": 1.0,
            "event_label": "物料/移动目标经过传送线监测区",
        },
    },
]


# ---------------------------------------------------------------------------
# Small utilities


def _json_dump(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _json_load(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def probe_video(path: Path) -> dict:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise SystemExit(f"无法打开视频：{path}")
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0) or 24.0
    frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    cap.release()
    return {
        "fps": round(fps, 3),
        "frame_count": frames,
        "duration_s": round(frames / fps, 3) if fps else 0.0,
        "width": width,
        "height": height,
    }


def read_frame(cap: cv2.VideoCapture, frame_index: int) -> np.ndarray | None:
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(frame_index))
    ok, frame = cap.read()
    return frame if ok else None


def rotation_from_flow(
    flow: np.ndarray,
    roi_circle_orig: tuple[float, float, float] | None,
    scale: float,
    step: int = 10,
    iters: int = 6,
) -> tuple[float, float, float]:
    """Robustly fit v = omega x (p - c_img) + t on a grid of flow vectors.

    Returns (omega_rad_per_step, quality, motion_px_median) where omega > 0 means
    clockwise on screen (x right, y down).
    """
    h, w = flow.shape[:2]
    cx_img, cy_img = w / 2.0, h / 2.0
    ys, xs = np.mgrid[step // 2 : h : step, step // 2 : w : step]
    xs_i = xs.astype(int)
    ys_i = ys.astype(int)
    fx = flow[ys_i, xs_i, 0].astype(np.float64).ravel()
    fy = flow[ys_i, xs_i, 1].astype(np.float64).ravel()
    px = (xs.astype(np.float64) - cx_img).ravel()
    py = (ys.astype(np.float64) - cy_img).ravel()
    if roi_circle_orig is not None:
        ox = xs.astype(np.float64).ravel() / scale
        oy = ys.astype(np.float64).ravel() / scale
        d2 = (ox - roi_circle_orig[0]) ** 2 + (oy - roi_circle_orig[1]) ** 2
        mask = d2 <= roi_circle_orig[2] ** 2
        if int(mask.sum()) < 40:
            return 0.0, 0.0, 0.0
        fx, fy, px, py = fx[mask], fy[mask], px[mask], py[mask]
    row = np.arange(px.size)
    M = np.zeros((2 * px.size, 3))
    M[2 * row, 0] = -py
    M[2 * row, 1] = 1.0
    M[2 * row + 1, 0] = px
    M[2 * row + 1, 2] = 1.0
    b = np.zeros(2 * px.size)
    b[2 * row] = fx
    b[2 * row + 1] = fy
    w0 = np.ones(px.size)
    theta = np.zeros(3)
    for _ in range(iters):
        W = np.sqrt(np.repeat(w0, 2))
        theta, *_ = np.linalg.lstsq(M * W[:, None], b * W, rcond=None)
        pred = M @ theta
        res = np.sqrt(
            (pred[2 * row] - b[2 * row]) ** 2
            + (pred[2 * row + 1] - b[2 * row + 1]) ** 2
        )
        scale_res = np.median(res) + 1e-3
        w0 = 1.0 / (1.0 + (res / (2.5 * scale_res)) ** 2)
    omega = float(theta[0])
    motion_px = float(np.median(np.sqrt(fx**2 + fy**2))) / scale
    return omega, float(w0.mean()), motion_px


def rolling_median(values: list[float], window: int) -> list[float]:
    out: list[float] = []
    half = window // 2
    n = len(values)
    for i in range(n):
        seg = values[max(0, i - half) : min(n, i + half + 1)]
        out.append(float(np.median(seg)))
    return out


# ---------------------------------------------------------------------------
# VGGT reconstruction and 3D helpers


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def vggt_input_signature(
    video_path: Path, keyframes: list[dict], frames_dir: Path
) -> str:
    """Fingerprint of everything that shapes the VGGT output (input -> output link)."""
    payload = {
        "pipeline": VGGT_CACHE_VERSION,
        "video_sha256": _sha256_file(video_path),
        "keyframe_frames": [kf["frame_index"] for kf in keyframes],
        "keyframe_times_s": [kf["t_s"] for kf in keyframes],
        "keyframe_image_sha256": [
            _sha256_file(frames_dir / Path(kf["image"]).name) for kf in keyframes
        ],
        "cloud_frames": "0",
        "confidence_threshold": 1.0,
        "max_points": 160_000,
    }
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def ensure_vggt_case(
    case: dict, case_dir: Path, video_path: Path, force: bool = False
) -> dict:
    """Extract keyframes and run VGGT -> cloud.ply / cloud_kfNN.ply / vggt_cache.npz / vggt_frames.json.

    The cached VGGT result is reused ONLY when the input signature matches
    (video content + keyframe frames/times + worker parameters); any input change
    re-runs VGGT so the output point clouds follow the input.
    """
    meta_path = case_dir / "vggt_frames.json"
    frames_dir = case_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    for old in frames_dir.glob("frame_*.jpg"):
        old.unlink()
    key_meta_path = case_dir / "keyframes.json"

    cap = cv2.VideoCapture(str(video_path))
    info = probe_video(video_path)
    keyframes = []
    for i, t_s in enumerate(case["keyframe_times_s"]):
        idx = int(
            round(min(max(t_s, 0.0), max(info["duration_s"] - 0.05, 0.0)) * info["fps"])
        )
        frame = read_frame(cap, idx)
        if frame is None:
            continue
        img_path = frames_dir / f"frame_{i:02d}.jpg"
        cv2.imwrite(str(img_path), frame)
        keyframes.append(
            {
                "index": i,
                "t_s": round(idx / info["fps"], 3),
                "frame_index": idx,
                "image": f"frames/{img_path.name}",
            }
        )
    cap.release()
    if len(keyframes) < 2:
        raise SystemExit(f"{case['id']}: 关键帧不足 2 张")

    signature = vggt_input_signature(video_path, keyframes, frames_dir)
    weights = case.get("_weights")
    if weights:
        signature = hashlib.sha256((signature + case["_weight_hash"]).encode()).hexdigest()
    cache_ok = False
    cache_reason = "missing"
    if (
        meta_path.is_file()
        and (case_dir / "cloud.ply").is_file()
        and (case_dir / "vggt_cache.npz").is_file()
    ):
        try:
            prev_meta = _json_load(meta_path)
        except Exception:  # noqa: BLE001
            prev_meta = {}
        prev_sig = prev_meta.get("input_signature")
        per_kf = prev_meta.get("per_keyframe_clouds") or []
        clouds_ok = len(per_kf) == len(keyframes) and all(
            (case_dir / str(c["file"])).is_file() for c in per_kf
        )
        if prev_sig == signature and clouds_ok:
            cache_ok = True
        elif not prev_sig:
            cache_reason = "旧缓存缺少输入签名"
        elif prev_sig != signature:
            cache_reason = "输入已变化（视频/关键帧/参数），输入签名不一致"
        else:
            cache_reason = "关键帧点云不完整"

    need_run = force or not cache_ok
    if need_run:
        if not VGGT_PYTHON.is_file():
            raise SystemExit(f"缺少 VGGT 虚拟环境：{VGGT_PYTHON}")
        cmd = [
            str(VGGT_PYTHON),
            str(WORKER),
            "--images",
            str(frames_dir),
            "--out",
            str(case_dir),
            "--device",
            "cpu",
            "--cloud-frames",
            "0",
            "--input-signature",
            signature,
        ]
        if weights:
            cmd.extend(["--weights", str(weights)])
        why = "强制重跑" if force else cache_reason
        print(
            f"[vggt] {case['id']} 运行 VGGT：{len(keyframes)} 关键帧（{why}；CPU，约 30-60 s）…",
            flush=True,
        )
        started = time.time()
        proc = subprocess.run(
            cmd,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
        if proc.returncode != 0:
            raise SystemExit(
                f"VGGT 失败（{case['id']}）：\n{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}"
            )
        print(
            f"[vggt] {case['id']} 完成，用时 {time.time() - started:.1f} s", flush=True
        )
    else:
        print(
            f"[vggt] {case['id']} 复用已有重建结果（输入签名一致 {signature[:12]}）",
            flush=True,
        )

    vggt_meta = _json_load(meta_path)
    transforms = vggt_meta.get("transforms") or []
    for kf in keyframes:
        if kf["index"] < len(transforms):
            kf["transform"] = transforms[kf["index"]]
        if kf["index"] < len(vggt_meta.get("extrinsics_camera_from_world", [])):
            kf["extrinsics_camera_from_world"] = vggt_meta[
                "extrinsics_camera_from_world"
            ][kf["index"]]
            kf["intrinsics"] = vggt_meta["intrinsics"][kf["index"]]
        kf["image_url"] = f"/data/motion/cases/{case['id']}/{kf['image']}"
    _json_dump(key_meta_path, keyframes)
    return {"info": info, "keyframes": keyframes, "vggt_meta": vggt_meta}


def load_vggt_cache(case_dir: Path) -> dict:
    data = np.load(case_dir / "vggt_cache.npz")
    return {
        "depth": data["depth"].astype(np.float32),
        "conf": data["depth_confidence"].astype(np.float32),
        "extrinsics": data["extrinsics"].astype(np.float64),
        "intrinsics": data["intrinsics"].astype(np.float64),
    }


def map_px_to_model(u: float, v: float, tr: dict) -> tuple[float, float]:
    return u * tr["scale_x"] + tr["pad_left"], v * tr["scale_y"] + tr["pad_top"]


def lookup_depth(cache: dict, kf: dict, u: float, v: float) -> tuple[float, float]:
    """Return (depth, confidence) at original-frame pixel (u, v) for a keyframe."""
    tr = kf["transform"]
    mu, mv = map_px_to_model(u, v, tr)
    h, w = cache["depth"].shape[1:]
    if not (0 <= mu < w and 0 <= mv < h):
        return 0.0, 0.0
    idx = kf["index"]
    iu, iv = int(round(mu)), int(round(mv))
    return float(cache["depth"][idx, iv, iu]), float(cache["conf"][idx, iv, iu])


def unproject_world(depth: float, u: float, v: float, kf: dict) -> np.ndarray | None:
    if not np.isfinite(depth) or depth <= 0:
        return None
    tr = kf["transform"]
    mu, mv = map_px_to_model(u, v, tr)
    K = np.asarray(kf["intrinsics"], dtype=np.float64)
    E = np.asarray(kf["extrinsics_camera_from_world"], dtype=np.float64)
    fx, fy = K[0, 0], K[1, 1]
    cx, cy = K[0, 2], K[1, 2]
    cam = np.array([(mu - cx) * depth / fx, (mv - cy) * depth / fy, depth])
    R = E[:, :3]
    t = E[:, 3]
    return R.T @ (cam - t)


def nearest_keyframe(keyframes: list[dict], t_s: float) -> dict:
    return min(keyframes, key=lambda k: abs(k["t_s"] - t_s))


def calibrate_metric(case: dict, keyframes: list[dict], cache: dict) -> dict:
    """Optional metric calibration: known length between two pixels on a keyframe."""
    ref = case.get("metric_reference")
    if not isinstance(ref, dict):
        return {"available": False, "note": "未提供外部已知长度，保持 VGGT 相对尺度"}
    try:
        p1 = [float(x) for x in ref["p1_px"]]
        p2 = [float(x) for x in ref["p2_px"]]
        distance_m = float(ref["distance_m"])
    except (KeyError, TypeError, ValueError):
        return {
            "available": False,
            "note": "标定参考格式不正确（需 p1_px/p2_px/distance_m）",
        }
    if not (np.isfinite(distance_m) and distance_m > 0):
        return {"available": False, "note": "标定长度必须为正数"}
    kf_ref = ref.get("keyframe_index")
    kf = next(
        (k for k in keyframes if kf_ref is not None and int(k["index"]) == int(kf_ref)),
        keyframes[0],
    )
    depth1, conf1 = lookup_depth(cache, kf, p1[0], p1[1])
    depth2, conf2 = lookup_depth(cache, kf, p2[0], p2[1])
    world1 = unproject_world(depth1, p1[0], p1[1], kf)
    world2 = unproject_world(depth2, p2[0], p2[1], kf)
    if world1 is None or world2 is None:
        return {"available": False, "note": "参考点深度无效，无法标定"}
    units = float(np.linalg.norm(world1 - world2))
    if not (np.isfinite(units) and units > 1e-6):
        return {"available": False, "note": "参考点三维距离过小，无法标定"}
    meters_per_unit = distance_m / units
    return {
        "available": True,
        "meters_per_unit": round(meters_per_unit, 6),
        "distance_m": round(distance_m, 4),
        "distance_relative_units": round(units, 5),
        "reference_keyframe_index": int(kf["index"]),
        "reference_keyframe_t_s": float(kf["t_s"]),
        "p1_px": p1,
        "p2_px": p2,
        "depth_conf": [round(float(conf1), 3), round(float(conf2), 3)],
        "method": "已知长度参考：同一关键帧两个像素的 VGGT 深度反投影三维距离 ↔ 实际米制长度",
        "note": "标定后可将 VGGT 相对尺度换算为米；精度受 VGGT 深度噪声与参考点选取影响，建议现场用已知尺寸标尺校验",
    }


def read_ply_ascii(
    path: Path, max_points: int = 400_000
) -> tuple[np.ndarray, np.ndarray]:
    pts, cols = [], []
    with path.open("r", encoding="ascii", errors="ignore") as f:
        for line in f:
            if line.startswith("end_header"):
                break
        for line in f:
            parts = line.split()
            if len(parts) < 6:
                continue
            pts.append((float(parts[0]), float(parts[1]), float(parts[2])))
            cols.append((int(parts[3]), int(parts[4]), int(parts[5])))
            if len(pts) >= max_points:
                break
    return np.asarray(pts, dtype=np.float32), np.asarray(cols, dtype=np.uint8)


def write_ply_ascii(
    path: Path, pts: np.ndarray, cols: np.ndarray, comment: str = ""
) -> None:
    with path.open("w", encoding="ascii") as f:
        f.write("ply\nformat ascii 1.0\n")
        if comment:
            f.write(f"comment {comment}\n")
        f.write(
            f"element vertex {len(pts)}\nproperty float x\nproperty float y\nproperty float z\n"
        )
        f.write(
            "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n"
        )
        for p, c in zip(pts, cols):
            f.write(
                f"{p[0]:.6f} {p[1]:.6f} {p[2]:.6f} {int(c[0])} {int(c[1])} {int(c[2])}\n"
            )


def voxel_downsample(
    pts: np.ndarray, cols: np.ndarray, voxel: float
) -> tuple[np.ndarray, np.ndarray]:
    keys = np.floor(pts.astype(np.float64) / max(voxel, 1e-6)).astype(np.int64)
    _, idx = np.unique(keys, axis=0, return_index=True)
    return pts[idx], cols[idx]


def gear_disc_mask(
    world: np.ndarray,
    gear3d: dict,
    radial_scale: float = 1.15,
    thickness_scale: float = 0.5,
) -> np.ndarray:
    """Points lying in the fitted gear plane/ring (the rotating component)."""
    center = np.asarray(gear3d["center"], dtype=np.float64)
    u = np.asarray(gear3d["u_axis"], dtype=np.float64)
    v = np.asarray(gear3d["v_axis"], dtype=np.float64)
    n = np.asarray(gear3d["normal"], dtype=np.float64)
    radius = float(gear3d["ring_radius"])
    rel = world.astype(np.float64) - center
    a = rel @ u
    b = rel @ v
    d = rel @ n
    rho = np.sqrt(a * a + b * b)
    return (rho <= radius * radial_scale) & (
        np.abs(d) <= max(radius * thickness_scale, 1e-4)
    )


def _lookup_depth_batch(
    cache: dict, kf: dict, u: np.ndarray, v: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    tr = kf["transform"]
    dep = cache["depth"][kf["index"]]
    conf = cache["conf"][kf["index"]]
    mu = u * tr["scale_x"] + tr["pad_left"]
    mv = v * tr["scale_y"] + tr["pad_top"]
    h, w = dep.shape[:2]
    inside = (mu >= 0) & (mu < w) & (mv >= 0) & (mv < h)
    iu = np.clip(np.round(mu).astype(int), 0, w - 1)
    iv = np.clip(np.round(mv).astype(int), 0, h - 1)
    d = dep[iv, iu].astype(np.float64)
    c = conf[iv, iu].astype(np.float64)
    d = np.where(inside, d, 0.0)
    c = np.where(inside, c, 0.0)
    return d, c


def unproject_world_batch(
    d: np.ndarray, u: np.ndarray, v: np.ndarray, kf: dict
) -> np.ndarray:
    tr = kf["transform"]
    mu = u * tr["scale_x"] + tr["pad_left"]
    mv = v * tr["scale_y"] + tr["pad_top"]
    K = np.asarray(kf["intrinsics"], dtype=np.float64)
    E = np.asarray(kf["extrinsics_camera_from_world"], dtype=np.float64)
    fx, fy, cx, cy = K[0, 0], K[1, 1], K[0, 2], K[1, 2]
    cam = np.stack([(mu - cx) * d / fx, (mv - cy) * d / fy, d], axis=1)
    R = E[:, :3]
    t = E[:, 3]
    return (cam - t) @ R


def unproject_plane_batch(
    u: np.ndarray, v: np.ndarray, depth: float, kf: dict
) -> np.ndarray:
    """Lift 2D pixels onto a plane of constant camera depth (dense coherent object card)."""
    d = np.full(len(u), float(depth), dtype=np.float64)
    return unproject_world_batch(d, u, v, kf)


def observed_gear(world, gear, reference, spec, margin=0):
    """Separate the fitted component from the surrounding plates in the reference view."""
    mask = gear_disc_mask(world, gear, 1.15, .50)
    if not spec:
        return mask
    E, K = np.asarray(reference["extrinsics_camera_from_world"]), np.asarray(reference["intrinsics"])
    tr = reference["transform"]
    cam = world @ E[:, :3].T + E[:, 3]
    uv = (cam @ K.T)[:, :2] / np.maximum(cam[:, 2:3], 1e-8)
    x, y = ((uv - [tr["pad_left"], tr["pad_top"]]) / [tr["scale_x"], tr["scale_y"]]).T
    dx, dy = x - spec["center"][0], y - spec["center"][1]
    rho = np.hypot(dx,dy)
    step = 2*np.pi/spec["spokes"]
    angle = (np.arctan2(dy,dx)-np.pi+step/2) % step - step/2
    inner, outer = spec["rim"]
    inner -= margin
    outer += margin
    spoke = (np.abs(np.sin(angle))*rho <= spec["spoke_width"]/2 + margin) & (rho < inner)
    hub = rho <= spec["hub"] + margin
    # Use image-space tooth sectors at the observed outer edge.
    tooth = np.cos(30*np.arctan2(dy,dx)) > .26 - .20*margin
    rim = (rho >= inner) & ((rho <= outer) | (tooth & (rho <= spec["tips"] + margin)))
    mask &= (spoke | hub | rim) & (rho > spec["bore"] - margin)
    for hx,hy in spec["holes"]:
        mask &= (x-hx)**2 + (y-hy)**2 > (10-margin)**2
    return mask


def build_gear_component(
    case: dict, case_dir: Path, keyframes: list[dict], cache: dict, gear3d: dict
) -> dict:
    """Extract the 3D point cloud of the rotating gear component from the fitted gear plane."""
    if not gear3d.get("available"):
        return {"available": False}
    mid_index = int(gear3d.get("keyframe_index", len(keyframes) // 2))
    kf = next(
        (k for k in keyframes if int(k["index"]) == mid_index),
        keyframes[len(keyframes) // 2],
    )
    out_pts, out_cols, contributions = [], [], []
    # All keyframes are registered in one VGGT frame. The case-specific mask
    # selects only measured points that project to the annotated component.
    for view in sorted(keyframes, key=lambda v: abs(v["index"]-mid_index)):
        img = cv2.imread(str(case_dir / view["image"]))
        if img is None:
            continue
        ys, xs = np.indices(img.shape[:2])
        u,v = xs.ravel(),ys.ravel()
        d, c = _lookup_depth_batch(cache,view,u,v)
        ok = np.isfinite(d) & (d>0) & np.isfinite(c) & (c>1.001)
        u,v = u[ok],v[ok]
        world = unproject_world_batch(d[ok],u,v,view)
        mask = observed_gear(world,gear3d,kf,case.get("component_mask"))
        if not mask.any():
            continue
        selected = world[mask]
        votes = depth_support(selected,keyframes,view,cache)
        keep = votes >= min(2,len(keyframes)-1)
        if not keep.any():
            continue
        out_pts.append(selected[keep])
        out_cols.append(img[v[mask][keep],u[mask][keep],::-1])
        contributions.append({"index": int(view["index"]), "observed": int(keep.sum())})
    if not out_pts:
        return {"available": False}
    pts = np.concatenate(out_pts).astype(np.float32)
    cols = np.concatenate(out_cols).astype(np.uint8)
    voxel = max(float(gear3d["ring_radius"]) * .009, 1e-5)
    keys = np.floor(pts/voxel).astype(np.int32)
    indices = np.unique(keys, axis=0, return_index=True)[1]
    if len(indices)>85000:
        indices = indices[np.linspace(0,len(indices)-1,85000,dtype=int)]
    starts = np.cumsum([0]+[v["observed"] for v in contributions])
    for i, view in enumerate(contributions):
        view["retained"] = int(((indices>=starts[i]) & (indices<starts[i+1])).sum())
    pts, cols = pts[indices],cols[indices]
    out = case_dir / "cloud_gear.ply"
    write_ply_ascii(out, pts, cols, "VGGT-1B gear component cloud (relative scale)")
    lo = np.percentile(pts, 2, axis=0)
    hi = np.percentile(pts, 98, axis=0)
    angle_at_ref = 0.0
    return {
        "available": True,
        "url": f"/data/motion/cases/{case['id']}/{out.name}",
        "points": int(len(pts)),
        "contributions": contributions,
        "mask_method": "参考图手工标注轮缘与轮辐范围" if case.get("component_mask") else "拟合圆盘",
        "reference_keyframe_index": int(kf["index"]),
        "reference_t_s": float(kf["t_s"]),
        "bbox_min": [round(float(x), 5) for x in lo],
        "bbox_max": [round(float(x), 5) for x in hi],
        "note": "齿轮组件 3D 点云（多帧 VGGT 深度反投影，按部件区域与跨帧深度一致性筛选）；随时间按实测光流转角绕拟合轴转动；相对尺度",
    }


def depth_support(world, keyframes, current, cache, masks=None):
    """Check static surfaces against other views, in each camera's depth units."""
    support = np.zeros(len(world), dtype=np.int32)
    for other in keyframes:
        if other["index"] == current["index"]:
            continue
        E = np.asarray(other["extrinsics_camera_from_world"])
        K = np.asarray(other["intrinsics"])
        cam = world @ E[:, :3].T + E[:, 3]
        z = cam[:, 2]
        tr = other["transform"]
        u, v = ((cam @ K.T)[:, :2] / np.maximum(z[:, None], 1e-8)).T
        u = (u - tr["pad_left"]) / tr["scale_x"]
        v = (v - tr["pad_top"]) / tr["scale_y"]
        d, c = _lookup_depth_batch(cache, other, u, v)
        inside = (u >= 0) & (v >= 0) & (u < tr["original_width"]) & (v < tr["original_height"])
        if masks is not None:
            inside &= ~sample_mask(masks[other["index"]], u, v)
        support += inside & (z > 0) & (c > 1.001) & (np.abs(z - d) <= 0.03 * z)
    return support


def build_scene_cloud(
    case: dict,
    case_dir: Path,
    keyframes: list[dict],
    cache: dict,
    exclude_fn,
    max_points: int = 260_000, masks=None,
) -> dict:
    """Merge all keyframe VGGT clouds into one scene cloud (dynamic component excluded)."""
    pts_all: list[np.ndarray] = []
    cols_all: list[np.ndarray] = []
    eligible = supported = 0
    for kf in keyframes:
        img = cv2.imread(str(case_dir / kf["image"]))
        if img is None:
            continue
        h, w = img.shape[:2]
        us = np.arange(0, w, 1, dtype=np.float64)
        vs = np.arange(0, h, 1, dtype=np.float64)
        uu, vv = np.meshgrid(us, vs)
        uu = uu.ravel()
        vv = vv.ravel()
        d, c = _lookup_depth_batch(cache, kf, uu, vv)
        ok = np.isfinite(d) & (d > 0) & np.isfinite(c) & (c >= 1.0)
        if not ok.any():
            continue
        uu, vv, d = uu[ok], vv[ok], d[ok]
        world = unproject_world_batch(d, uu, vv, kf)
        exclude = exclude_fn(kf, world, np.stack([uu, vv], axis=1))
        eligible += int((~exclude).sum())
        votes = depth_support(world, keyframes, kf, cache, masks)
        consistent = (votes >= min(2, len(keyframes) - 1)) & (c[ok] > 1.001)
        supported += int((consistent & ~exclude).sum())
        keep = ~exclude & consistent
        if keep.any():
            pts_all.append(world[keep].astype(np.float32))
            cols_all.append(
                img[vv[keep].astype(int), uu[keep].astype(int)][:, ::-1].astype(
                    np.uint8
                )
            )
    if not pts_all:
        return {"available": False}
    pts = np.concatenate(pts_all)
    cols = np.concatenate(cols_all)
    lo, hi = np.percentile(pts, 2, axis=0), np.percentile(pts, 98, axis=0)
    diag = float(np.linalg.norm(hi - lo))
    voxel = max(diag * 0.0018, 1e-4)
    pts, cols = voxel_downsample(pts, cols, voxel)
    if len(pts) > max_points:
        sel = np.linspace(0, len(pts) - 1, max_points).astype(np.int64)
        pts, cols = pts[sel], cols[sel]
    out = case_dir / "cloud_scene.ply"
    write_ply_ascii(
        out, pts, cols, "VGGT-1B merged multi-keyframe scene cloud (relative scale)"
    )
    return {
        "available": True,
        "url": f"/data/motion/cases/{case['id']}/{out.name}",
        "points": int(len(pts)),
        "keyframes": len(keyframes),
        "quality": {
            "input_static_points": eligible,
            "supported_points": supported,
            "support_ratio": round(supported / max(1, eligible), 4),
            "other_views_required": min(2, len(keyframes) - 1),
            "relative_depth_tolerance": 0.03,
            "review": len(keyframes) < 3 or supported < 0.6 * eligible,
        },
        "voxel_units": round(voxel, 5),
        "scene_bounds": {
            "min": [round(float(x), 5) for x in lo],
            "max": [round(float(x), 5) for x in hi],
            "center": [round(float(x), 5) for x in (lo + hi) / 2],
        },
        "note": "多关键帧 VGGT 点云在共同世界坐标下的合并场景点云（已剔除按 2D/VGGT 反投影判定的运动组件区域，避免运动目标重影）；相对尺度",
    }


# ---------------------------------------------------------------------------
# Gear rotation analysis


def analyze_gear(
    video_path: Path, case: dict, keyframes: list[dict], cache: dict
) -> dict:
    info = probe_video(video_path)
    fps = info["fps"]
    step_s = float(case["sample_step_s"])
    scale = float(case["flow_scale"])
    roi = case["roi"]
    roi_circle = (
        float(roi["center_px"][0]),
        float(roi["center_px"][1]),
        float(roi["radius_px"]),
    )
    cap = cv2.VideoCapture(str(video_path))
    n = info["frame_count"]
    step_frames = max(1, int(round(step_s * fps)))
    samples: list[dict] = []
    cumulative = 0.0
    idx = 0
    while idx + step_frames < n:
        f1 = read_frame(cap, idx)
        f2 = read_frame(cap, idx + step_frames)
        if f1 is None or f2 is None:
            break
        g1 = cv2.cvtColor(cv2.resize(f1, None, fx=scale, fy=scale), cv2.COLOR_BGR2GRAY)
        g2 = cv2.cvtColor(cv2.resize(f2, None, fx=scale, fy=scale), cv2.COLOR_BGR2GRAY)
        flow = cv2.calcOpticalFlowFarneback(g1, g2, None, 0.5, 3, 15, 3, 5, 1.2, 0)
        omega, quality, motion_px = rotation_from_flow(flow, roi_circle, scale)
        deg = math.degrees(omega)
        rpm = deg / step_s / 6.0
        cumulative += deg
        t_mid = (idx + step_frames * 0.5) / fps
        samples.append(
            {
                "t": round(t_mid, 3),
                "rpm": round(rpm, 4),
                "angle_deg": round(cumulative, 2),
                "quality": round(quality, 3),
                "motion_px": round(motion_px, 3),
            }
        )
        idx += step_frames
    cap.release()
    if not samples:
        raise SystemExit(f"{case['id']}: 齿轮运动采样为空")
    rpms = [s["rpm"] for s in samples]
    smooth = rolling_median(rpms, 5)
    for s, r in zip(samples, smooth):
        s["rpm_smooth"] = round(r, 4)
        if abs(r) <= float(case["defaults"]["stop_rpm_eps"]):
            s["direction"] = "静止"
        else:
            s["direction"] = "顺时针（画面）" if r > 0 else "逆时针（画面）"
    rpms_arr = np.asarray(smooth)
    q_arr = np.asarray([s["quality"] for s in samples])
    valid = q_arr >= 0.35
    rpm_med = (
        float(np.median(rpms_arr[valid])) if valid.any() else float(np.median(rpms_arr))
    )
    direction = "顺时针（画面）" if rpm_med > 0 else "逆时针（画面）"
    # automatic baseline: median of the first ~2 s
    baseline_len = max(4, int(round(2.0 / step_s)))
    baseline = float(np.median(rpms_arr[:baseline_len]))
    summary = {
        "rpm_median": round(rpm_med, 4),
        "rpm_p10": round(float(np.percentile(rpms_arr, 10)), 4),
        "rpm_p90": round(float(np.percentile(rpms_arr, 90)), 4),
        "direction": direction,
        "total_rotation_deg": round(cumulative, 2),
        "baseline_rpm": round(baseline, 4),
        "baseline_direction": "顺时针（画面）" if baseline > 0 else "逆时针（画面）",
        "sample_count": len(samples),
        "quality_median": round(float(np.median(q_arr)), 3),
        "valid_ratio": round(float(valid.mean()), 3),
        "measurement": "视频时间轴上的真实测量（光流旋转场稳健拟合）；非独立转速计标定，视频可能为慢动作素材",
    }
    # --- 3D annotation: fit gear plane / ring from reconstructed points in ROI ---
    gear3d = fit_gear_3d(roi, case, keyframes, cache)
    return {"samples": samples, "summary": summary, "gear3d": gear3d}


def fit_gear_3d(roi: dict, case: dict, keyframes: list[dict], cache: dict) -> dict:
    kf = keyframes[len(keyframes) // 2]
    cx, cy = float(roi["center_px"][0]), float(roi["center_px"][1])
    radius = float(roi["radius_px"])
    pts: list[np.ndarray] = []
    step = 3.0
    angle_n = 56
    for rr in np.linspace(max(radius * 0.25, 8.0), radius, 11):
        for k in range(angle_n):
            th = 2 * math.pi * k / angle_n
            u = cx + rr * math.cos(th)
            v = cy + rr * math.sin(th)
            depth, conf = lookup_depth(cache, kf, u, v)
            if depth <= 0 or conf < 0.5:
                continue
            p = unproject_world(depth, u, v, kf)
            if p is not None:
                pts.append(p)
    if len(pts) < 30:
        # fallback: dense grid inside circle
        pts = []
        for u in np.arange(cx - radius, cx + radius, step * 1.5):
            for v in np.arange(cy - radius, cy + radius, step * 1.5):
                if (u - cx) ** 2 + (v - cy) ** 2 > radius**2:
                    continue
                depth, conf = lookup_depth(cache, kf, float(u), float(v))
                if depth <= 0 or conf < 0.5:
                    continue
                p = unproject_world(depth, float(u), float(v), kf)
                if p is not None:
                    pts.append(p)
    if len(pts) < 10:
        return {"available": False, "reason": "ROI 内有效深度点不足"}
    arr = np.stack(pts)
    center = np.median(arr, axis=0)
    centered = arr - center
    # robust plane fit: drop points far from median distance (depth outliers)
    dist = np.linalg.norm(centered, axis=1)
    keep = dist <= np.percentile(dist, 92)
    centered_k = centered[keep]
    cov = centered_k.T @ centered_k / max(len(centered_k), 1)
    eigvals, eigvecs = np.linalg.eigh(cov)
    normal = eigvecs[:, 0]
    normal = normal / (np.linalg.norm(normal) + 1e-12)
    E = np.asarray(kf["extrinsics_camera_from_world"], dtype=np.float64)
    R = E[:, :3]
    t = E[:, 3]
    cam_pos = -R.T @ t
    if np.dot(normal, cam_pos - center) < 0:
        normal = -normal
    signed = centered_k @ normal
    plane_rms = float(np.sqrt(np.mean(signed**2)))
    # in-plane basis: image right (+x) & image down (+y) projected into plane
    cam_right = R.T @ np.array([1.0, 0.0, 0.0])
    cam_down = R.T @ np.array([0.0, 1.0, 0.0])
    u_vec = cam_right - normal * np.dot(cam_right, normal)
    if np.linalg.norm(u_vec) < 1e-6:
        u_vec = eigvecs[:, 2]
    u_vec = u_vec / (np.linalg.norm(u_vec) + 1e-12)
    v_vec = cam_down - normal * np.dot(cam_down, normal)
    v_vec = v_vec - u_vec * np.dot(v_vec, u_vec)
    if np.linalg.norm(v_vec) < 1e-6:
        v_vec = np.cross(normal, u_vec)
    v_vec = v_vec / (np.linalg.norm(v_vec) + 1e-12)
    # ring radius from in-plane distance distribution
    in_plane_u = centered_k @ u_vec
    in_plane_v = centered_k @ v_vec
    radial = np.sqrt(in_plane_u**2 + in_plane_v**2)
    ring_radius = float(np.percentile(radial, 90))
    inlier = arr[keep]
    pmin = np.percentile(inlier, 2, axis=0)
    pmax = np.percentile(inlier, 98, axis=0)
    return {
        "available": True,
        "keyframe_index": kf["index"],
        "keyframe_t_s": kf["t_s"],
        "center": [round(float(x), 5) for x in center],
        "normal": [round(float(x), 5) for x in normal],
        "u_axis": [round(float(x), 5) for x in u_vec],
        "v_axis": [round(float(x), 5) for x in v_vec],
        "ring_radius": round(ring_radius, 5),
        "plane_rms": round(plane_rms, 5),
        "inlier_points": int(keep.sum()),
        "sampled_points": int(len(arr)),
        "bbox_min": [round(float(x), 5) for x in pmin],
        "bbox_max": [round(float(x), 5) for x in pmax],
        "camera_position": [round(float(x), 5) for x in cam_pos],
    }


# ---------------------------------------------------------------------------
# Object movement analysis


def load_tracks(folder, video, info):
    path = folder / "tracked_masks.npz"
    if not path.exists():
        return None
    with np.load(path, allow_pickle=False) as data:
        if str(data["sha256"]) != hashlib.sha256(video.read_bytes()).hexdigest():
            return None
        masks = data["masks"]
    if masks.shape != (info["frame_count"], info["height"], info["width"]) or masks.dtype != np.uint8:
        raise ValueError("逐帧掩膜与视频尺寸不一致")
    return masks


def track_components(labels, min_area):
    result = []
    for label in np.unique(labels):
        if not label:
            continue
        y, x = np.where(labels == label)
        if len(x) >= min_area:
            result.append(dict(mask_index=int(label), area_px=len(x),
                               bbox_px=[int(x.min()), int(y.min()), int(x.max()+1), int(y.max()+1)],
                               centroid_px=[round(float(x.mean()), 1), round(float(y.mean()), 1)]))
    return result


def sample_mask(mask, u, v):
    h, w = mask.shape
    return mask[np.rint(v).astype(int).clip(0, h-1), np.rint(u).astype(int).clip(0, w-1)]


def extend_depth(region, x, y, depth, good, radius=8):
    """Fill short gaps within one connected foreground component. Never borrow background."""
    if good.sum() < 12:
        return 0
    missing = np.ones(region.shape, np.uint8)
    missing[y[good], x[good]] = 0
    distance, nearest = cv2.distanceTransformWithLabels(
        missing, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    _, parts = cv2.connectedComponents(region.astype(np.uint8))
    index = np.zeros(int(nearest.max())+1, dtype=int)
    index[nearest[y[good], x[good]]] = np.flatnonzero(good)
    src = index[nearest[y, x]]
    fill = ~good & (distance[y, x] <= radius) & (parts[y, x] == parts[y[src], x[src]])
    depth[fill] = depth[src[fill]]
    good[fill] = True
    return int(fill.sum())


def analyze_objects(
    video_path: Path, case: dict, keyframes: list[dict], cache: dict, case_dir: Path
) -> dict:
    info = probe_video(video_path)
    fps = info["fps"]
    width, height = info["width"], info["height"]
    step_s = float(case["sample_step_s"])
    scale = float(case["flow_scale"])
    defaults = case["defaults"]
    flow_thresh = float(defaults["flow_threshold_px"])
    min_area = int(defaults["min_area_px"])
    zone = case["zone"]
    zx0, zy0, zx1, zy1 = [float(x) for x in zone["rect_px"]]
    cap = cv2.VideoCapture(str(video_path))
    n = info["frame_count"]
    step_frames = max(1, int(round(step_s * fps)))
    flow_dt_frames = max(1, int(round(0.12 * fps)))
    samples: list[dict] = []
    tracks: dict[int, dict] = {}
    next_track_id = 1
    dyn_chunks: list[np.ndarray] = []
    dyn_cols_chunks: list[np.ndarray] = []
    dyn_samples: list[dict] = []
    dyn_offset = 0
    tracked = load_tracks(case_dir, video_path, info)
    limit = 16000 if tracked is not None else MAX_DYN_POINTS_PER_SAMPLE
    flow_masks = {}
    templates = {}
    if tracked is not None:
        for key in keyframes:
            layer = tracked[key["frame_index"]]
            for target in track_components(layer, min_area):
                tid = target["mask_index"]
                rect = np.array(target["bbox_px"])
                templates.setdefault(tid, []).append((key, rect, target["area_px"]))
    gray_keys = {k["index"]: cv2.imread(str(case_dir / k["image"]), 0) for k in keyframes}
    idx = 0
    while idx + step_frames < n:
        frame = read_frame(cap, idx)
        frame_next = read_frame(cap, idx + flow_dt_frames)
        if frame is None or frame_next is None:
            break
        t_s = idx / fps
        g1 = cv2.cvtColor(
            cv2.resize(frame, None, fx=scale, fy=scale), cv2.COLOR_BGR2GRAY
        )
        g2 = cv2.cvtColor(
            cv2.resize(frame_next, None, fx=scale, fy=scale), cv2.COLOR_BGR2GRAY
        )
        flow = cv2.calcOpticalFlowFarneback(g1, g2, None, 0.5, 3, 15, 3, 5, 1.2, 0)
        # 全局相机运动补偿：网格点上 RANSAC 拟合相似变换，扣除背景整体位移（手持/云台抖动）
        gh, gw = g1.shape[:2]
        grid_x, grid_y = np.meshgrid(
            np.linspace(6, gw - 6, 12), np.linspace(6, gh - 6, 8)
        )
        src_pts = np.stack([grid_x.ravel(), grid_y.ravel()], axis=1).astype(np.float32)
        gxi = np.clip(src_pts[:, 0].astype(int), 0, gw - 1)
        gyi = np.clip(src_pts[:, 1].astype(int), 0, gh - 1)
        fx_s = flow[..., 0][gyi, gxi]
        fy_s = flow[..., 1][gyi, gxi]
        dst_pts = src_pts + np.stack([fx_s, fy_s], axis=1)
        cam_motion_px = 0.0
        M = None
        inliers = None
        try:
            M, inliers = cv2.estimateAffinePartial2D(
                src_pts,
                dst_pts,
                method=cv2.RANSAC,
                ransacReprojThreshold=1.2,
                maxIters=2000,
                confidence=0.995,
            )
        except cv2.error:
            M = None
        if M is not None and inliers is not None and float(inliers.mean()) >= 0.35:
            ys_g, xs_g = np.mgrid[0:gh, 0:gw].astype(np.float32)
            pred_x = M[0, 0] * xs_g + M[0, 1] * ys_g + M[0, 2] - xs_g
            pred_y = M[1, 0] * xs_g + M[1, 1] * ys_g + M[1, 2] - ys_g
            cam_motion_px = (
                float(np.median(np.sqrt(pred_x**2 + pred_y**2)))
                / scale
                * (flow_dt_frames / fps)
                / 0.12
            )
            res_x = flow[..., 0] - pred_x
            res_y = flow[..., 1] - pred_y
        else:
            res_x = flow[..., 0]
            res_y = flow[..., 1]
        mag = np.sqrt(res_x**2 + res_y**2) / scale * 0.12 / (flow_dt_frames / fps)
        # resize magnitude to original resolution for mask/bbox clarity
        mag_big = cv2.resize(mag, (width, height), interpolation=cv2.INTER_LINEAR)
        mask = (mag_big >= flow_thresh).astype(np.uint8) * 255
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        mask = cv2.morphologyEx(
            mask,
            cv2.MORPH_CLOSE,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)),
        )
        num, labels, stats, centroids = cv2.connectedComponentsWithStats(
            mask, connectivity=8
        )
        comps = []
        for ci in range(1, num):
            area = int(stats[ci, cv2.CC_STAT_AREA])
            if area < min_area:
                continue
            # 整帧级别连通域多为残余背景/抖动，不作为单一移动目标
            if area > 0.45 * width * height:
                continue
            x0 = int(stats[ci, cv2.CC_STAT_LEFT])
            y0 = int(stats[ci, cv2.CC_STAT_TOP])
            w = int(stats[ci, cv2.CC_STAT_WIDTH])
            h = int(stats[ci, cv2.CC_STAT_HEIGHT])
            cx_p, cy_p = float(centroids[ci][0]), float(centroids[ci][1])
            comps.append(
                {
                    "bbox_px": [x0, y0, x0 + w, y0 + h],
                    "centroid_px": [round(cx_p, 1), round(cy_p, 1)],
                    "area_px": area,
                    "mask_index": ci,
                }
            )
        comps.sort(key=lambda c: -c["area_px"])
        comps = comps[:6]
        if tracked is not None:
            labels = tracked[idx]
            comps = track_components(labels, min_area)
        else:
            flow_masks[idx] = (mask > 0)
        pose = nearest_keyframe(keyframes, t_s)
        objects = []
        sample_dyn_pts: list[np.ndarray] = []
        sample_dyn_cols: list[np.ndarray] = []
        share = max(320, limit // max(len(comps), 1))
        for comp in comps:
            kf = pose
            cx_p, cy_p = comp["centroid_px"]
            in_zone = (zx0 <= cx_p <= zx1) and (zy0 <= cy_p <= zy1)
            # tracking by nearest centroid
            best_id = None
            best_dist = 180.0
            for tid, trk in tracks.items():
                dt = t_s - trk["last_t"]
                if dt <= 0 or dt > 2.0:
                    continue
                d = math.hypot(cx_p - trk["last_px"][0], cy_p - trk["last_px"][1])
                if d < best_dist:
                    best_dist = d
                    best_id = tid
            if tracked is not None:
                best_id = comp["mask_index"]
                tracks.setdefault(best_id, {"samples": []})
                box = np.array(comp["bbox_px"])
                size = box[2:] - box[:2]
                def cost(item):
                    key, rect, area = item
                    shape = np.abs(np.log((rect[2:]-rect[:2]) / size)).sum()
                    return shape + .25*abs(np.log(area / comp["area_px"])) + .12*abs(t_s-key["t_s"])
                if best_id in templates:
                    kf, target_box, _ = min(templates[best_id], key=cost)
            if best_id is None:
                best_id = next_track_id
                next_track_id += 1
                tracks[best_id] = {
                    "last_t": t_s,
                    "last_px": (cx_p, cy_p),
                    "samples": [],
                }
            tracks[best_id]["last_t"] = t_s
            tracks[best_id]["last_px"] = (cx_p, cy_p)
            tracks[best_id]["samples"].append(t_s)
            # dense region pixels of the moving component (whole silhouette, evenly sampled)
            region = labels == comp["mask_index"]
            ys, xs = np.where(region)
            if len(xs) == 0:
                xs, ys = np.array([int(round(cx_p))]), np.array([int(round(cy_p))])
            if len(xs) > 5 * share:
                pick = np.linspace(0, len(xs) - 1, 5 * share).astype(np.int64)
                xs_s, ys_s = xs[pick], ys[pick]
            else:
                xs_s, ys_s = xs, ys
            # Transfer depth only along reversible image correspondences.
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            ref = gray_keys[kf["index"]]
            xy = np.column_stack((xs_s, ys_s)).astype(np.float32)
            prior = None
            if best_id in templates:
                ratio = (target_box[2:] - target_box[:2]) / size
                prior = np.float32(target_box[:2] + (xy-box[:2])*ratio)
            mapped, forward, error = cv2.calcOpticalFlowPyrLK(
                gray, ref, xy, None if prior is None else prior.copy(),
                flags=0 if prior is None else cv2.OPTFLOW_USE_INITIAL_FLOW)
            back, reverse, _ = cv2.calcOpticalFlowPyrLK(
                ref, gray, mapped, xy.copy(), flags=cv2.OPTFLOW_USE_INITIAL_FLOW)
            d, conf = _lookup_depth_batch(cache, kf, *mapped.T)
            good = (forward.ravel() == 1) & (reverse.ravel() == 1)
            good &= (np.linalg.norm(back - xy, axis=1) <= 1.5) & (error.ravel() < 20)
            good &= (mapped >= 0).all(axis=1) & (mapped < [width, height]).all(axis=1)
            good &= np.isfinite(d) & (d > 0) & np.isfinite(conf) & (conf > 1.001)
            if tracked is not None:
                good &= sample_mask(tracked[kf["frame_index"]], *mapped.T) == best_id
            if good.any():
                median = np.median(d[good])
                mad = np.median(np.abs(d[good] - median))
                good &= np.abs(d - median) <= max(0.025 * median, 4.5 * mad)
            if good.sum() < 12:
                good[:] = False
            supported_ratio = float(good.mean())
            transferred = 0
            if prior is not None and np.all((ratio >= .52) & (ratio <= 1.92)):
                # Approximate depth for low-texture areas, using only this instance.
                target = tracked[kf["frame_index"]] == best_id
                interior = cv2.erode(target.astype(np.uint8), np.ones((5,5),np.uint8))
                match = sample_mask(interior, *prior.T) > 0
                estimated, confidence = _lookup_depth_batch(cache, kf, *prior.T)
                match &= np.isfinite(estimated) & (estimated > 0) & (confidence > 1.001)
                if match.mean() > .45:
                    center = np.median(estimated[match])
                    spread = np.median(np.abs(estimated[match]-center))
                    valid = np.abs(estimated-center) <= max(.025*center, 4.5*spread)
                    add = match & valid & ~good
                    d[add] = estimated[add]
                    good |= add
                    transferred = int(add.sum())
            filled = extend_depth(region, xs_s, ys_s, d, good) if tracked is not None else 0
            if good.sum() > share:
                accepted = np.flatnonzero(good)
                good[:] = False
                good[accepted[np.linspace(0, len(accepted) - 1, share, dtype=int)]] = True
            # Map reference-camera z to the camera used for the current image rays.
            z = d[good]
            if pose["index"] != kf["index"]:
                rays = unproject_world_batch(np.ones_like(z), xs_s[good], ys_s[good], pose)
                camera = np.asarray(pose["extrinsics_camera_from_world"])
                origin = -camera[:, :3].T @ camera[:, 3]
                row = np.asarray(kf["extrinsics_camera_from_world"])[2]
                scale_z = (rays-origin) @ row[:3]
                z = (z - (row[:3] @ origin + row[3])) / np.maximum(scale_z, 1e-8)
                valid = (scale_z > .1) & (z > 0) & np.isfinite(z)
                good[np.flatnonzero(good)[~valid]] = False
                z = z[valid]
            arr = unproject_world_batch(z, xs_s[good], ys_s[good], pose)
            cols = frame[ys_s[good], xs_s[good]][:, ::-1]
            depth_mean = float(np.median(z)) if good.any() else float("nan")
            if len(arr):
                sample_dyn_pts.append(arr.astype(np.float32))
                sample_dyn_cols.append(cols.astype(np.uint8))
                centroid3d = np.median(arr, axis=0)
                bmin = np.percentile(arr, 5, axis=0)
                bmax = np.percentile(arr, 95, axis=0)
                stride_pts = max(1, len(arr) // 36)
                pts_vis = arr[::stride_pts][:36]
            else:
                centroid3d = np.array([np.nan, np.nan, np.nan])
                bmin = np.array([np.nan] * 3)
                bmax = np.array([np.nan] * 3)
                pts_vis = np.zeros((0, 3))
            obj = {
                "track_id": best_id,
                "bbox_px": comp["bbox_px"],
                "centroid_px": comp["centroid_px"],
                "area_px": comp["area_px"],
                "in_zone": bool(in_zone),
                "cloud_offset": dyn_offset + sum(map(len, sample_dyn_pts)) - len(arr),
                "cloud_count": len(arr),
                "support_ratio": round(supported_ratio, 4),
                "pose_t_s": pose["t_s"],
                "usable_for_displacement": bool(len(arr) and (tracked is None or supported_ratio >= .5)),
                "mask_transfer_fraction": round(transferred / len(xs_s), 4),
                "coverage": round((supported_ratio + (filled+transferred)/len(xs_s)), 4),
                "interpolated_fraction": round(filled / len(xs_s), 4),
                "mask_source": "sam2_prompt" if tracked is not None else "flow",
                "depth_method": ("mask_guided_estimate" if transferred else "tracked_keyframe_estimate") if len(arr) else "2d_only",
                "keyframe_t_s": kf["t_s"],
                "depth": round(depth_mean, 4) if np.isfinite(depth_mean) else None,
                "centroid_3d": (
                    [round(float(x), 5) for x in centroid3d]
                    if np.isfinite(centroid3d).all()
                    else None
                ),
                "bbox_3d": {
                    "min": (
                        [round(float(x), 5) for x in bmin]
                        if np.isfinite(bmin).all()
                        else None
                    ),
                    "max": (
                        [round(float(x), 5) for x in bmax]
                        if np.isfinite(bmax).all()
                        else None
                    ),
                },
                "points_3d": [[round(float(x), 5) for x in p] for p in pts_vis],
            }
            objects.append(obj)
        samples.append(
            {
                "t": round(t_s, 3),
                "motion_px": round(float(np.percentile(mag, 90)), 3),
                "camera_motion_px": round(cam_motion_px, 3),
                "objects": objects,
            }
        )
        if not sample_dyn_pts:
            dyn_samples.append({"t": round(t_s, 3), "offset": dyn_offset, "count": 0, "components": 0})
        if sample_dyn_pts:
            arr_dyn = np.concatenate(sample_dyn_pts).astype(np.float32)
            cols_dyn = np.concatenate(sample_dyn_cols).astype(np.uint8)
            if len(arr_dyn) > limit:
                sel = np.linspace(
                    0, len(arr_dyn) - 1, limit
                ).astype(np.int64)
                arr_dyn, cols_dyn = arr_dyn[sel], cols_dyn[sel]
            dyn_chunks.append(arr_dyn)
            dyn_cols_chunks.append(cols_dyn)
            dyn_samples.append(
                {
                    "t": round(t_s, 3),
                    "offset": int(dyn_offset),
                    "count": int(len(arr_dyn)),
                    "components": len(comps),
                    "centroid": [
                        round(float(x), 5) for x in np.median(arr_dyn, axis=0)
                    ],
                    "bbox_min": [
                        round(float(x), 5) for x in np.percentile(arr_dyn, 5, axis=0)
                    ],
                    "bbox_max": [
                        round(float(x), 5) for x in np.percentile(arr_dyn, 95, axis=0)
                    ],
                }
            )
            dyn_offset += int(len(arr_dyn))
        idx += step_frames
    cap.release()
    dynamic = {"available": False}
    if dyn_chunks:
        buffer = np.concatenate(dyn_chunks).astype("<f4")
        buf_path = case_dir / "dynamic.bin"
        buffer.tofile(buf_path)
        rgb_buffer = np.concatenate(dyn_cols_chunks).astype(np.uint8)
        rgb_path = case_dir / "dynamic_rgb.bin"
        rgb_buffer.tofile(rgb_path)
        dynamic = {
            "available": True,
            "buffer_url": f"/data/motion/cases/{case['id']}/{buf_path.name}",
            "colors_url": f"/data/motion/cases/{case['id']}/{rgb_path.name}",
            "color_format": "rgb24",
            "total_points": int(len(buffer)),
            "max_points_per_sample": limit,
            "samples": dyn_samples,
            "note": "每个采样时刻移动组件的密集 3D 区域点云（前景轮廓内双向光流匹配关键帧深度，弱纹理处按同一目标轮廓估计关键帧深度，连通区内最多补 8 像素缺口，按最近相机位姿估计，弱证据仅保留二维检测，RGB 为当前帧真实颜色）；随视频时间替换显示内容（不保留旧位置）；VGGT 相对尺度",
        }
    # zone 3D bounding box from reconstructed points within the image zone rect
    exclusion = {}
    for k in keyframes:
        index = k["frame_index"]
        if tracked is not None:
            fg = tracked[index] > 0
        else:
            fg = np.zeros((height, width), bool)
            for i, flow_mask in flow_masks.items():
                if abs(i-index) <= step_frames:
                    fg |= flow_mask
        exclusion[k["index"]] = cv2.dilate(fg.astype(np.uint8), np.ones((7,7),np.uint8)) > 0
    zone_3d = fit_zone_3d(zone, case, keyframes, cache)
    # default events
    events = evaluate_object_events(samples, defaults, zone["name"])
    frames_with_motion = sum(1 for s in samples if s["objects"])
    frames_with_zone = sum(
        1 for s in samples if any(o["in_zone"] for o in s["objects"])
    )
    summary = {
        "sample_count": len(samples),
        "frames_with_motion": frames_with_motion,
        "frames_with_zone_object": frames_with_zone,
        "max_objects_per_sample": max((len(s["objects"]) for s in samples), default=0),
        "peak_motion_px": round(max((s["motion_px"] for s in samples), default=0.0), 3),
        "peak_camera_motion_px": round(
            max((s.get("camera_motion_px", 0.0) for s in samples), default=0.0), 3
        ),
        "track_count": len(tracks),
        "event_count": len(events),
        "event_labels": sorted({e["type"] for e in events}),
        "zone_name": zone["name"],
        "measurement": "真实视频时间轴上的运动检测（RANSAC 全局相机运动补偿后的残差光流）与 VGGT 深度反投影；三维坐标为 VGGT 相对尺度（未标定）",
    }
    return {
        "samples": samples,
        "summary": summary,
        "_exclusion": exclusion,
        "segmentation": "sam2_prompt" if tracked is not None else "flow",
        "zone_3d": zone_3d,
        "events": events,
        "dynamic": dynamic,
    }


def fit_zone_3d(zone: dict, case: dict, keyframes: list[dict], cache: dict) -> dict:
    kf = keyframes[0]
    x0, y0, x1, y1 = [float(x) for x in zone["rect_px"]]
    pts = []
    for u in np.linspace(x0, x1, 14):
        for v in np.linspace(y0, y1, 9):
            depth, conf = lookup_depth(cache, kf, float(u), float(v))
            if depth <= 0 or conf < 0.3:
                continue
            p = unproject_world(depth, float(u), float(v), kf)
            if p is not None:
                pts.append(p)
    if len(pts) < 6:
        return {"available": False}
    arr = np.stack(pts)
    pmin = np.percentile(arr, 5, axis=0)
    pmax = np.percentile(arr, 95, axis=0)
    return {
        "available": True,
        "keyframe_index": kf["index"],
        "keyframe_t_s": kf["t_s"],
        "rect_px": [x0, y0, x1, y1],
        "min": [round(float(x), 5) for x in pmin],
        "max": [round(float(x), 5) for x in pmax],
        "points": [
            [round(float(x), 5) for x in p] for p in arr[:: max(1, len(arr) // 40)]
        ],
    }


def evaluate_object_events(
    samples: list[dict], params: dict, zone_name: str
) -> list[dict]:
    """Group samples where a tracked object is inside the zone (gap-tolerant)."""
    label = params.get("event_label") or f"移动目标进入{zone_name}"
    gap_tol = float(params.get("gap_tolerance_s", 0.6))
    min_dur = float(params.get("min_duration_s", 0.3))
    active: dict[int, dict] = {}
    events: list[dict] = []

    def close_event(tid: int) -> None:
        ev = active.pop(tid)
        dur = ev["end_s"] - ev["start_s"]
        segments = ev["segments"]
        if dur < min_dur - 1e-9:
            return
        supported = [s["centroid_3d"] for s in segments if s["centroid_3d"] and s.get("usable_for_displacement", True)]
        first, last = (supported[0], supported[-1]) if len(supported) >= 2 else (None, None)
        disp = None
        if first and last:
            disp = round(float(np.linalg.norm(np.array(last) - np.array(first))), 4)
        events.append(
            {
                "type": label,
                "track_id": tid,
                "start_s": round(ev["start_s"], 3),
                "end_s": round(ev["end_s"], 3),
                "duration_s": round(dur, 3),
                "sample_count": len(segments),
                "max_area_px": ev["max_area_px"],
                "peak_t": round(ev["peak_t"], 3),
                "displacement_vggt_units": disp,
                "in_zone": True,
                "zone_name": zone_name,
                "displacement_note": "VGGT 相对尺度（未做外部标定），非米制测量",
                "path_3d": [s["centroid_3d"] for s in segments if s["centroid_3d"]],
                "path_px": [s["centroid_px"] for s in segments],
                "frames": [
                    {
                        "t": s["t"],
                        "bbox_px": s["bbox_px"],
                        "centroid_px": s["centroid_px"],
                        "centroid_3d": s["centroid_3d"],
                        "points_3d": s["points_3d"][:12] if s.get("points_3d") else [],
                        "area_px": s["area_px"],
                    }
                    for s in segments
                ],
            }
        )

    for sample in samples:
        t_s = sample["t"]
        seen_ids: set[int] = set()
        for obj in sample["objects"]:
            if not obj["in_zone"]:
                continue
            tid = int(obj["track_id"])
            seen_ids.add(tid)
            if tid not in active:
                active[tid] = {
                    "start_s": t_s,
                    "end_s": t_s,
                    "max_area_px": obj["area_px"],
                    "peak_t": t_s,
                    "segments": [],
                }
            ev = active[tid]
            ev["end_s"] = t_s
            if obj["area_px"] > ev["max_area_px"]:
                ev["max_area_px"] = obj["area_px"]
                ev["peak_t"] = t_s
            ev["segments"].append(
                {
                    "t": t_s,
                    "bbox_px": obj["bbox_px"],
                    "centroid_px": obj["centroid_px"],
                    "centroid_3d": obj["centroid_3d"],
                    "usable_for_displacement": obj.get("usable_for_displacement", True),
                    "points_3d": obj.get("points_3d") or [],
                    "area_px": obj["area_px"],
                }
            )
        for tid in list(active.keys()):
            if tid not in seen_ids and (t_s - active[tid]["end_s"]) > gap_tol:
                close_event(tid)
    for tid in list(active.keys()):
        close_event(tid)
    events.sort(key=lambda e: (e["start_s"], e["type"]))
    return events


# ---------------------------------------------------------------------------
# Evidence rendering


def render_gear_evidence(
    case: dict, case_dir: Path, video_path: Path, analysis: dict
) -> list[str]:
    info = probe_video(video_path)
    roi = case["roi"]
    cx, cy = float(roi["center_px"][0]), float(roi["center_px"][1])
    radius = float(roi["radius_px"])
    samples = analysis["samples"]
    if not samples:
        return []
    targets = [samples[0], samples[len(samples) // 2], samples[-1]]
    cap = cv2.VideoCapture(str(video_path))
    out_dir = case_dir / "evidence"
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list[str] = []
    for i, s in enumerate(targets):
        idx = int(round(min(max(s["t"], 0.0), info["duration_s"] - 0.05) * info["fps"]))
        frame = read_frame(cap, idx)
        if frame is None:
            continue
        vis = frame.copy()
        cv2.circle(vis, (int(cx), int(cy)), int(radius), (80, 235, 120), 2)
        cv2.ellipse(
            vis,
            (int(cx), int(cy)),
            (int(radius), int(radius)),
            0,
            -100,
            30,
            (32, 168, 255),
            3,
        )
        ang = math.radians(s["angle_deg"])
        mx = int(cx + radius * math.cos(ang))
        my = int(cy + radius * math.sin(ang))
        cv2.circle(vis, (mx, my), 9, (32, 168, 255), -1)
        cv2.circle(vis, (int(cx), int(cy)), 5, (80, 235, 120), -1)
        dir_en = (
            "CW(screen)"
            if s["rpm_smooth"] > 0
            else ("CCW(screen)" if s["rpm_smooth"] < 0 else "STOP")
        )
        lines = [
            f"t={s['t']:.1f}s  angle={s['angle_deg']:+.1f}deg  rpm={s['rpm_smooth']:+.2f}",
            f"direction={dir_en}  quality={s['quality']:.2f}  motion={s['motion_px']:.2f}px",
            "3D: VGGT plane/ring annotation (relative scale)",
        ]
        for li, text in enumerate(lines):
            cv2.putText(
                vis,
                text,
                (12, 22 + li * 20),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.48,
                (0, 0, 0),
                3,
            )
            cv2.putText(
                vis,
                text,
                (12, 22 + li * 20),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.48,
                (235, 245, 250),
                1,
            )
        out = out_dir / f"gear_annot_{i + 1:02d}.jpg"
        cv2.imwrite(str(out), vis)
        paths.append(out.relative_to(ROOT).as_posix())
    cap.release()
    # montage
    if len(paths) >= 2:
        imgs = [cv2.imread(str(ROOT / p)) for p in paths]
        cv2.imwrite(str(out_dir / "gear_comparison.jpg"), np.hstack(imgs))
        paths.append((out_dir / "gear_comparison.jpg").relative_to(ROOT).as_posix())
    return paths


def render_object_evidence(
    case: dict, case_dir: Path, video_path: Path, analysis: dict
) -> list[str]:
    info = probe_video(video_path)
    zone = case["zone"]
    zx0, zy0, zx1, zy1 = [int(x) for x in zone["rect_px"]]
    samples = analysis["samples"]
    events = analysis.get("events") or []
    if not samples:
        return []
    picks: list[dict] = []
    if events:
        # choose up to 3 samples near the start / peak / end of the largest event
        ev = max(events, key=lambda e: (e["duration_s"], e["max_area_px"]))
        target_ts = [ev["start_s"], ev["peak_t"], ev["end_s"]]
        for t_req in target_ts:
            picks.append(min(samples, key=lambda s: abs(s["t"] - t_req)))
        if len(picks) == 0:
            picks = [samples[len(samples) // 2]]
        # dedupe by time
        seen = set()
        uniq = []
        for p in picks:
            key = round(p["t"], 2)
            if key in seen:
                continue
            seen.add(key)
            uniq.append(p)
        picks = uniq
    else:
        picks = [samples[0], samples[len(samples) // 2], samples[-1]]
    cap = cv2.VideoCapture(str(video_path))
    out_dir = case_dir / "evidence"
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list[str] = []
    for i, s in enumerate(picks):
        idx = int(round(min(max(s["t"], 0.0), info["duration_s"] - 0.05) * info["fps"]))
        frame = read_frame(cap, idx)
        if frame is None:
            continue
        vis = frame.copy()
        cv2.rectangle(vis, (zx0, zy0), (zx1, zy1), (80, 235, 120), 2)
        cv2.putText(
            vis,
            "ZONE",
            (zx0 + 6, max(zy0 - 8, 16)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (80, 235, 120),
            2,
        )
        for obj in s["objects"]:
            x0, y0, x1, y1 = [int(v) for v in obj["bbox_px"]]
            color = (45, 90, 255) if obj["in_zone"] else (32, 168, 255)
            cv2.rectangle(vis, (x0, y0), (x1, y1), color, 2)
            label = f"T{obj['track_id']} {'IN' if obj['in_zone'] else 'OUT'} {obj['area_px']}px2"
            cv2.putText(
                vis,
                label,
                (x0 + 2, max(y0 - 5, 14)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.42,
                color,
                1,
            )
            cx_p, cy_p = [int(v) for v in obj["centroid_px"]]
            cv2.circle(vis, (cx_p, cy_p), 4, color, -1)
        header = [
            f"t={s['t']:.1f}s  moving_objects={len(s['objects'])}  motion={s['motion_px']:.1f}px",
            "3D: VGGT depth unprojection (relative scale)",
        ]
        for li, text in enumerate(header):
            cv2.putText(
                vis,
                text,
                (12, 22 + li * 20),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.48,
                (0, 0, 0),
                3,
            )
            cv2.putText(
                vis,
                text,
                (12, 22 + li * 20),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.48,
                (235, 245, 250),
                1,
            )
        out = out_dir / f"object_annot_{i + 1:02d}.jpg"
        cv2.imwrite(str(out), vis)
        paths.append(out.relative_to(ROOT).as_posix())
    cap.release()
    if len(paths) >= 2:
        imgs = [cv2.imread(str(ROOT / p)) for p in paths]
        cv2.imwrite(str(out_dir / "object_comparison.jpg"), np.hstack(imgs))
        paths.append((out_dir / "object_comparison.jpg").relative_to(ROOT).as_posix())
    return paths


# ---------------------------------------------------------------------------
# Main build


def build_case(case: dict, sources: dict, reuse_vggt: bool = True) -> dict:
    case_id = case["id"]
    case_dir = CASES_DIR / case_id
    case_dir.mkdir(parents=True, exist_ok=True)
    src = case.get("_source") or sources.get(case["source_key"])
    if not src:
        raise SystemExit(
            f"缺少来源记录：{case['source_key']}（先运行 scripts/fetch_motion_demo_data.py）"
        )
    src_video = Path(str(src["local_file"]))
    if not src_video.is_absolute():
        src_video = ROOT / src_video
    if not src_video.is_file():
        raise SystemExit(f"缺少真实视频：{src_video}")
    video_dst = case_dir / "video.mp4"
    # All selected sources are H.264/MP4-compatible; copy for browser playback.
    if not video_dst.exists() or _sha256_file(video_dst) != _sha256_file(src_video):
        if src_video.suffix.lower() == ".mp4":
            shutil.copy2(src_video, video_dst)
        else:
            # Transcode WebM/Ogg → MP4(VP9) using OpenCV VP90 (browser decodable)
            cap = cv2.VideoCapture(str(src_video))
            fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
            w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            writer = cv2.VideoWriter(
                str(video_dst), cv2.VideoWriter_fourcc(*"VP90"), fps, (w, h)
            )
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                writer.write(frame)
            writer.release()
            cap.release()
    info = probe_video(video_dst)

    recons = ensure_vggt_case(case, case_dir, video_dst, force=not reuse_vggt)
    keyframes = recons["keyframes"]
    vggt_meta = recons["vggt_meta"]

    cache = load_vggt_cache(case_dir)
    metric_calibration = calibrate_metric(case, keyframes, cache)
    cloud_pts, _ = read_ply_ascii(case_dir / "cloud.ply")
    cmin = np.percentile(cloud_pts, 2, axis=0)
    cmax = np.percentile(cloud_pts, 98, axis=0)
    scene_bounds = {
        "min": [round(float(x), 5) for x in cmin],
        "max": [round(float(x), 5) for x in cmax],
        "center": [round(float(x), 5) for x in (cmin + cmax) / 2],
    }

    per_kf_clouds = {
        int(c["index"]): c
        for c in (vggt_meta.get("per_keyframe_clouds") or [])
        if isinstance(c, dict) and "index" in c
    }
    cloud_keyframes = []
    for kf in keyframes:
        entry = per_kf_clouds.get(int(kf["index"]))
        if not entry:
            continue
        cloud_keyframes.append(
            {
                "index": kf["index"],
                "t_s": kf["t_s"],
                "frame_index": kf["frame_index"],
                "url": f"/data/motion/cases/{case_id}/{entry['file']}",
                "points": int(entry.get("points") or 0),
                "image_url": kf["image_url"],
                "transform": kf.get("transform"),
            }
        )
    if not cloud_keyframes:
        cloud_keyframes = [
            {
                "index": keyframes[0]["index"],
                "t_s": keyframes[0]["t_s"],
                "frame_index": keyframes[0]["frame_index"],
                "url": f"/data/motion/cases/{case_id}/cloud.ply",
                "points": int(vggt_meta.get("cloud_points") or len(cloud_pts)),
                "image_url": keyframes[0]["image_url"],
                "transform": keyframes[0].get("transform"),
            }
        ]

    reconstruction = {
        "engine": "VGGT-1B（本地推理）",
        "model": vggt_meta.get("model", "facebook/VGGT-1B"),
        "weights_sha256": case.get("_weight_hash"),
        "device": vggt_meta.get("device", "cpu"),
        "inference_seconds": vggt_meta.get("elapsed_seconds"),
        "keyframes": len(keyframes),
        "cloud_points": int(vggt_meta.get("cloud_points") or len(cloud_pts)),
        "cloud_url": f"/data/motion/cases/{case_id}/cloud.ply",
        "cloud_keyframes": cloud_keyframes,
        "default_cloud_keyframe": 0,
        "input_signature": vggt_meta.get("input_signature"),
        "pipeline_version": PIPELINE_VERSION,
        "scale_status": (
            f"已标定（1 相对单位 = {metric_calibration['meters_per_unit']:.5f} m）"
            if metric_calibration.get("available")
            else "相对尺度（VGGT 未标定）"
        ),
        "metric_calibration": metric_calibration,
        "coordinate_system": "VGGT 场景坐标（相机位姿与深度由 VGGT 估计；已提供已知长度参考时可换算米制）",
        "cloud_frames": vggt_meta.get("cloud_frames", [0]),
        "scene_bounds": scene_bounds,
        "keyframes_meta": [
            {
                "index": kf["index"],
                "t_s": kf["t_s"],
                "frame_index": kf["frame_index"],
                "image_url": kf["image_url"],
                "extrinsics_camera_from_world": kf.get("extrinsics_camera_from_world"),
                "intrinsics": kf.get("intrinsics"),
                "transform": kf.get("transform"),
            }
            for kf in keyframes
        ],
        "note": "真实视频关键帧经官方 VGGT-1B 推理得到深度/相机位姿；每关键帧各自反投影为彩色点云（cloud_kfNN.ply，同一 VGGT 世界坐标）；cloud_scene.ply 为多关键帧合并场景点云（剔除运动组件区域，无旧位置残留）；齿轮用例另导出齿轮组件点云 cloud_gear.ply 随实测转角转动；物体用例另导出每采样移动组件密集区域点云 dynamic.bin + dynamic_rgb.bin（双向跟踪逐点深度估计，非逐帧独立重建，真实颜色）；修改输入（视频/关键帧时间）会改变输入签名并自动重跑 VGGT；未标定时为相对尺度。",
    }

    if case["kind"] == "gear_rotation":
        analysis = analyze_gear(video_dst, case, keyframes, cache)
        reconstruction["gear"] = analysis["gear3d"]
        gear3d = analysis["gear3d"]
        analysis["roi"] = {
            "center_px": case["roi"]["center_px"],
            "radius_px": case["roi"]["radius_px"],
            "name": case["roi"]["name"],
            "note": "ROI 为原视频像素坐标；旋转拟合取 ROI 内光流；3D 齿轮平面/圆环由 ROI 内 VGGT 深度反投影点拟合",
        }
        if gear3d.get("available") and case.get("component_mask"):
            ref = keyframes[gear3d["keyframe_index"]]
            center = np.asarray(gear3d["center"])
            E = np.asarray(ref["extrinsics_camera_from_world"])
            z = float(E[2, :3] @ center + E[2, 3])
            gear3d["center"] = unproject_world(z, *case["component_mask"]["center"], ref).tolist()
        gear_cloud = build_gear_component(case, case_dir, keyframes, cache, gear3d)

        def exclude_gear(kf: dict, world: np.ndarray, uv: np.ndarray) -> np.ndarray:
            if not gear3d.get("available"):
                return np.zeros(len(world), dtype=bool)
            return observed_gear(world, gear3d, keyframes[gear3d["keyframe_index"]], case.get("component_mask"), margin=5)

        scene_cloud = build_scene_cloud(case, case_dir, keyframes, cache, exclude_gear)
        reconstruction["gear_cloud"] = gear_cloud
        reconstruction["scene_cloud"] = scene_cloud
        reconstruction["dynamic"] = {
            "mode": "gear_rotation",
            "available": bool(gear_cloud.get("available")),
            "points": int(gear_cloud.get("points") or 0),
            "reference_t_s": gear_cloud.get("reference_t_s"),
            "note": "齿轮组件点云随视频时间按实测光流转角绕拟合齿轮轴转动；场景点云已剔除齿轮圆盘区域，只显示当前姿态的齿轮组件；VGGT 相对尺度",
        }
        analysis["gear_cloud"] = {
            k: gear_cloud.get(k) for k in ("available", "points", "reference_t_s")
        }
        evidence = render_gear_evidence(case, case_dir, video_dst, analysis)
    else:
        analysis = analyze_objects(video_dst, case, keyframes, cache, case_dir)
        analysis["zone"] = case["zone"]
        reconstruction["zone_3d"] = analysis["zone_3d"]
        samples = analysis.get("samples", [])

        exclusion = analysis.pop("_exclusion")

        def exclude_objects(kf: dict, world: np.ndarray, uv: np.ndarray) -> np.ndarray:
            return sample_mask(exclusion[kf["index"]], *uv.T)

        scene_cloud = build_scene_cloud(
            case, case_dir, keyframes, cache, exclude_objects, masks=exclusion
        )
        reconstruction["scene_cloud"] = scene_cloud
        reconstruction["dynamic"] = analysis.get("dynamic") or {"available": False}
        evidence = render_object_evidence(case, case_dir, video_dst, analysis)

    payload = {
        "schema": 1,
        "id": case_id,
        "kind": case["kind"],
        "title": case["title"],
        "subtitle": case["subtitle"],
        "source": {
            "provider": src.get("provider") or "用户提供",
            "title": src.get("title") or case["title"],
            "author": src.get("author") or "用户",
            "license": src.get("license") or "用户提供素材（自行确认授权）",
            "license_url": src.get("license_url") or "",
            "page_url": src.get("page_url") or "",
            "url": src.get("url") or "",
            "notes": src.get("notes") or "",
            "is_real_footage": True,
            "synthetic": False,
            "sha256": src.get("sha256"),
            "attribution": f"“{src.get('title') or case['title']}” by {src.get('author') or '用户'} / {src.get('provider') or '用户提供'} ({src.get('license') or '用户提供素材'})",
        },
        "video": {
            "path": f"data/motion/cases/{case_id}/video.mp4",
            "url": f"/data/motion/cases/{case_id}/video.mp4",
            **info,
        },
        "evidence": evidence,
        "defaults": case["defaults"],
        "roi": case.get("roi"),
        "zone": case.get("zone"),
        "analysis": analysis,
        "reconstruction": reconstruction,
        "declarations": [
            "本演示使用真实拍摄素材（非程序化合成），视频来源/作者/许可见 source 字段",
            "运动量为视频时间轴上的真实测量；若素材为慢动作拍摄，转速仅代表视频时间轴，非设备额定转速",
            (
                f"三维几何由 VGGT-1B 估计，已用已知长度参考标定为米制换算（1 相对单位 = {metric_calibration['meters_per_unit']:.5f} m）；精度受深度噪声与参考点影响，仍需现场校验"
                if metric_calibration.get("available")
                else "三维几何由 VGGT-1B 估计，尺度未通过外部标定（相对单位），不代表米制精度"
            ),
            "异常规则（转速偏差/停转/反转；移动目标进入区域）用于巡检判定逻辑，未在真实工厂开展精度验收",
        ],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    _json_dump(case_dir / "case.json", payload)
    print(
        f"[case] {case_id}: kind={case['kind']} samples={len(analysis.get('samples', []))} "
        f"evidence={len(evidence)} cloud={reconstruction['cloud_points']} pts",
        flush=True,
    )
    return payload


def _parse_float_list(text: str) -> list[float]:
    return [float(x) for x in str(text).split(",") if x.strip() != ""]


def case_from_cli(args) -> tuple[dict, dict]:
    """Build a case config + source record from a user-supplied video (engineering workflow)."""
    video = Path(args.video).expanduser().resolve()
    if not video.is_file():
        raise SystemExit(f"视频不存在：{video}")
    info = probe_video(video)
    raw_id = (
        args.id
        or f"custom-{hashlib.sha256(str(video).encode('utf-8')).hexdigest()[:8]}"
    )
    case_id = re.sub(r"[^A-Za-z0-9_.-]", "-", raw_id).strip("-") or "custom-case"
    dur = max(float(info["duration_s"]), 0.5)
    if args.keyframes:
        keyframe_times = _parse_float_list(args.keyframes)
    else:
        keyframe_times = [
            round(min(max(x, 0.0), dur - 0.05), 3)
            for x in np.linspace(dur * 0.05, dur * 0.95, 5)
        ]
    if len(keyframe_times) < 2:
        raise SystemExit("需要至少 2 个关键帧时间（--keyframes t1,t2,...）")
    metric_reference = None
    if args.metric_length:
        vals = _parse_float_list(args.metric_length)
        if len(vals) != 6:
            raise SystemExit(
                "--metric-length 格式：keyframe_index,u1,v1,u2,v2,length_m（同一关键帧两个像素点 + 实际长度米）"
            )
        metric_reference = {
            "keyframe_index": int(vals[0]),
            "p1_px": [vals[1], vals[2]],
            "p2_px": [vals[3], vals[4]],
            "distance_m": vals[5],
        }
    if args.kind == "gear":
        if not args.roi:
            raise SystemExit("齿轮用例需 --roi cx,cy,radius_px（齿轮区域像素坐标）")
        cx, cy, radius = _parse_float_list(args.roi)[:3]
        case = {
            "id": case_id,
            "kind": "gear_rotation",
            "title": args.title or f"用户视频齿轮转动 · 三维重建运动标注（{case_id}）",
            "subtitle": args.subtitle
            or f"用户提供视频 {video.name}（{info['width']}x{info['height']} @ {info['fps']} fps）",
            "source_key": "user_video",
            "roi": {
                "center_px": [cx, cy],
                "radius_px": radius,
                "name": args.roi_name or "齿轮工作区",
            },
            "keyframe_times_s": keyframe_times,
            "sample_step_s": float(args.step),
            "flow_scale": 0.5,
            "metric_reference": metric_reference,
            "defaults": {
                "target_rpm": float(
                    args.target_rpm if args.target_rpm is not None else 0.0
                ),
                "target_source": "用户指定目标转速",
                "deviation_ratio": 0.25,
                "stop_rpm_eps": 0.05,
                "deviation_duration_s": 1.0,
                "stop_duration_s": 1.5,
            },
        }
    else:
        if not args.zone:
            raise SystemExit("物体用例需 --zone x0,y0,x1,y1（监测区像素矩形）")
        zx0, zy0, zx1, zy1 = _parse_float_list(args.zone)[:4]
        zone_name = args.zone_name or "监测区"
        case = {
            "id": case_id,
            "kind": "object_movement",
            "title": args.title or f"用户视频移动目标 · 三维重建运动标注（{case_id}）",
            "subtitle": args.subtitle
            or f"用户提供视频 {video.name}（{info['width']}x{info['height']} @ {info['fps']} fps）",
            "source_key": "user_video",
            "zone": {
                "name": zone_name,
                "rect_px": [zx0, zy0, zx1, zy1],
                "note": "用户指定监测区（原视频像素矩形），3D 区域由 VGGT 点云在该矩形内反投影得到",
            },
            "keyframe_times_s": keyframe_times,
            "sample_step_s": float(args.step),
            "flow_scale": 0.5,
            "metric_reference": metric_reference,
            "defaults": {
                "min_area_px": float(args.min_area),
                "flow_threshold_px": float(args.flow_threshold),
                "zone_mode": "centroid_in_zone",
                "min_duration_s": 0.4,
                "gap_tolerance_s": 1.0,
                "event_label": args.event_label or f"移动目标进入{zone_name}",
            },
        }
    source = {
        "title": video.name,
        "author": args.author or "用户",
        "provider": "用户提供",
        "license": args.license or "用户提供素材（自行确认授权）",
        "license_url": "",
        "page_url": "",
        "url": "",
        "notes": f"通过 prepare_motion_demo_data.py --video 接入：{video}",
        "local_file": str(video),
    }
    case["_source"] = source
    return case, source


def main() -> int:
    parser = argparse.ArgumentParser(
        description="生成真实数据 3D 运动标注资产（内置真实素材用例 / 接入任意用户视频）"
    )
    parser.add_argument("--only", default="", help="仅处理指定内置 case id（逗号分隔）")
    parser.add_argument(
        "--no-reuse-vggt", action="store_true", help="强制重新运行 VGGT"
    )
    # ---- engineering workflow: process an arbitrary user video ----
    parser.add_argument("--video", default="", help="用户视频路径（接入工程现场视频）")
    parser.add_argument("--kind", choices=["object", "gear"], default="object")
    parser.add_argument("--id", default="", help="自定义用例 ID（字母/数字/._-）")
    parser.add_argument("--title", default="")
    parser.add_argument("--subtitle", default="")
    parser.add_argument("--zone", default="", help="监测区像素矩形 x0,y0,x1,y1")
    parser.add_argument("--zone-name", default="")
    parser.add_argument("--roi", default="", help="齿轮 ROI：cx,cy,radius_px")
    parser.add_argument("--roi-name", default="")
    parser.add_argument(
        "--keyframes", default="", help="关键帧时间（秒，逗号分隔；默认 5 帧均布）"
    )
    parser.add_argument("--step", type=float, default=0.25, help="采样步长（秒）")
    parser.add_argument(
        "--min-area", type=float, default=200.0, help="物体最小面积（px²）"
    )
    parser.add_argument(
        "--flow-threshold", type=float, default=0.8, help="残差光流阈值（px/0.12s）"
    )
    parser.add_argument("--event-label", default="")
    parser.add_argument(
        "--target-rpm", type=float, default=None, help="齿轮目标转速（rpm）"
    )
    parser.add_argument(
        "--metric-length",
        default="",
        help="米制标定：keyframe_index,u1,v1,u2,v2,length_m",
    )
    parser.add_argument("--author", default="")
    parser.add_argument("--license", default="")
    parser.add_argument("--weights", type=Path, help="已获授权的本地 VGGT 兼容 model.pt")
    parser.add_argument("--weights-sha256", help="从可信来源独立核对的完整权重 SHA-256")
    args = parser.parse_args()
    custom = {}
    if args.weights or args.weights_sha256:
        if not args.weights or not args.weights.is_file() or not args.weights_sha256:
            parser.error("请同时指定本地 --weights 文件和 --weights-sha256")
        digest = _sha256_file(args.weights)
        if digest != args.weights_sha256.lower():
            parser.error("权重 SHA-256 不一致，未执行重建")
        custom = {"_weights": str(args.weights.resolve()), "_weight_hash": digest}
    existing_registry = MOTION_DIR / "registry.json"
    CASES_DIR.mkdir(parents=True, exist_ok=True)
    if args.video:
        case, _source = case_from_cli(args)
        case.update(custom)
        payload = build_case(case, {}, reuse_vggt=not args.no_reuse_vggt)
        entry = _registry_entry(payload)
        prev = (
            _json_load(existing_registry).get("cases", [])
            if existing_registry.is_file()
            else []
        )
        by_id = {e["id"]: e for e in prev}
        by_id[entry["id"]] = entry
        order = [c["id"] for c in CASES] + [entry["id"]]
        entries = []
        for cid in order:
            if cid in by_id and by_id[cid] not in entries:
                entries.append(by_id[cid])
        for cid, e in by_id.items():
            if e not in entries:
                entries.append(e)
        registry = {
            "schema": 1,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "note": "3D 重建运动标注注册表；data/ 目录不随 Git 提交，可用 fetch/prepare 脚本重建或 --video 接入用户视频。",
            "scale_status": "见各用例 scale_status（默认 VGGT 相对尺度，提供 --metric-length 后为米制换算）",
            "cases": entries,
        }
        _json_dump(existing_registry, registry)
        print(
            f"完成（用户视频）：{entry['id']} -> {existing_registry.relative_to(ROOT)}（共 {len(entries)} 个用例）",
            flush=True,
        )
        return 0
    sources_path = SOURCE_DIR / "sources.json"
    if not sources_path.is_file():
        raise SystemExit(
            "缺少 data/motion/source/sources.json，请先运行 scripts/fetch_motion_demo_data.py（或使用 --video 接入自己的视频）"
        )
    sources = _json_load(sources_path).get("sources", {})
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    entries = []
    for case in CASES:
        if only and case["id"] not in only:
            # keep existing registry entry if present
            case_json = CASES_DIR / case["id"] / "case.json"
            if case_json.is_file():
                payload = _json_load(case_json)
                entries.append(_registry_entry(payload))
            continue
        payload = build_case({**case, **custom}, sources, reuse_vggt=not args.no_reuse_vggt)
        entries.append(_registry_entry(payload))
    if existing_registry.is_file() and only:
        # merge entries by id with previous registry
        prev = _json_load(existing_registry).get("cases", [])
        by_id = {e["id"]: e for e in prev}
        for e in entries:
            by_id[e["id"]] = e
        order = [c["id"] for c in CASES] + [
            e["id"] for e in prev if e["id"] not in {c["id"] for c in CASES}
        ]
        entries = [by_id[i] for i in order if i in by_id]
    registry = {
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "note": "真实公开视频素材与用户视频的 3D 重建运动标注注册表；data/ 目录不随 Git 提交，可用 fetch/prepare 脚本重建。",
        "scale_status": "相对尺度（VGGT 未标定）",
        "cases": entries,
    }
    _json_dump(existing_registry, registry)
    print(
        f"完成：{len(entries)} 个真实运动演示用例 -> {existing_registry.relative_to(ROOT)}",
        flush=True,
    )
    return 0


def _registry_entry(payload: dict) -> dict:
    analysis = payload.get("analysis", {})
    summary = analysis.get("summary", {}) if isinstance(analysis, dict) else {}
    return {
        "id": payload["id"],
        "kind": payload["kind"],
        "title": payload["title"],
        "subtitle": payload["subtitle"],
        "source": payload["source"],
        "video_url": payload["video"]["url"],
        "cloud_url": payload["reconstruction"]["cloud_url"],
        "cloud_keyframes": payload["reconstruction"].get("cloud_keyframes", []),
        "scene_cloud": payload["reconstruction"].get("scene_cloud"),
        "dynamic": {
            "mode": payload["reconstruction"].get("dynamic", {}).get("mode"),
            "available": payload["reconstruction"].get("dynamic", {}).get("available"),
            "points": payload["reconstruction"].get("dynamic", {}).get("points")
            or payload["reconstruction"].get("dynamic", {}).get("total_points"),
        },
        "input_signature": payload["reconstruction"].get("input_signature"),
        "cloud_points": payload["reconstruction"]["cloud_points"],
        "duration_s": payload["video"]["duration_s"],
        "width": payload["video"]["width"],
        "height": payload["video"]["height"],
        "fps": payload["video"]["fps"],
        "scale_status": payload["reconstruction"]["scale_status"],
        "metric_calibration": payload["reconstruction"].get("metric_calibration"),
        "reconstruction_engine": "VGGT-1B",
        "has_3d": True,
        "evidence": payload.get("evidence", []),
        "summary": {
            "rpm_median": summary.get("rpm_median"),
            "rpm_p10": summary.get("rpm_p10"),
            "rpm_p90": summary.get("rpm_p90"),
            "direction": summary.get("direction"),
            "total_rotation_deg": summary.get("total_rotation_deg"),
            "event_count": summary.get(
                "event_count",
                len(analysis.get("events", []) if isinstance(analysis, dict) else []),
            ),
            "max_objects_per_sample": summary.get("max_objects_per_sample"),
            "frames_with_motion": summary.get("frames_with_motion"),
            "peak_motion_px": summary.get("peak_motion_px"),
            "zone_name": summary.get("zone_name"),
        },
        "case_url": f"/data/motion/cases/{payload['id']}/case.json",
    }


if __name__ == "__main__":
    sys.exit(main())
