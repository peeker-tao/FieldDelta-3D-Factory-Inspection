"""Export tunable VGGT candidate points with per-point attributes.

Reads the existing scene depth cache (padding / invalid depth excluded for
good), unprojects every valid pixel into the scene's display coordinates and
stores per-point attributes used by the front-end filter presets:

- depth confidence (from VGGT depth_confidence)
- source frame index
- cross-view relative depth error for every other view (or "not observable")
- neighbourhood density (3x3x3 voxel neighbourhood count, excluding self)

The candidate binary is written plane-by-plane (little-endian) so the browser
can create typed-array views without per-point parsing.  Preset statistics are
computed here with exactly the same rules as the front-end filter.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]

SENTINEL_UNOBSERVABLE = 65535
ERROR_SCALE = 65534.0

PRESETS = [
    {
        "id": "complete",
        "label": "完整",
        "cross_view_tolerance": 0.15,
        "min_support": 0,
        "min_neighbors": 0,
        "single_view_opacity": 0.3,
        "description": "全部有效深度候选点（补边/无效深度始终排除）；单视角可见点低透明度，深度冲突点橙色显示。",
    },
    {
        "id": "balanced",
        "label": "均衡",
        "cross_view_tolerance": 0.05,
        "min_support": 1,
        "min_neighbors": 20,
        "single_view_opacity": 0.3,
        "description": "至少 1 个其他视角深度一致（相对误差 ≤5%）且邻域密度 ≥20。",
    },
    {
        "id": "denoise",
        "label": "去噪",
        "cross_view_tolerance": 0.03,
        "min_support": 1,
        "min_neighbors": 60,
        "single_view_opacity": 0.3,
        "description": "更严格的跨视角容差（≤3%）和邻域密度（≥60），抑制重影与孤立噪点。",
    },
]


def load_depth_cache(scene_dir: Path, manifest: dict) -> dict:
    cache_ref = Path(str(manifest.get("depth_cache", "")))
    cache_path = (
        (ROOT / cache_ref).resolve()
        if cache_ref.parts[:2] == ("data", "scenes")
        else (scene_dir / cache_ref).resolve()
    )
    cache = np.load(cache_path, allow_pickle=False)
    return {
        "extrinsics": np.asarray(cache["extrinsics"], dtype=np.float64),
        "intrinsics": np.asarray(cache["intrinsics"], dtype=np.float64),
        "depth": np.asarray(cache["depth"], dtype=np.float32),
        "confidence": np.asarray(cache["depth_confidence"], dtype=np.float32),
    }


def neighbor_density(xyz: np.ndarray, voxel_m: float) -> np.ndarray:
    if len(xyz) == 0:
        return np.zeros(0, dtype=np.int64)
    coords = np.floor(xyz / float(voxel_m)).astype(np.int64)
    uniq, inverse, counts = np.unique(
        coords, axis=0, return_inverse=True, return_counts=True
    )
    mins = uniq.min(axis=0)
    shifted = uniq - mins
    base = shifted.max(axis=0) + 3
    bx, by, bz = int(base[0]), int(base[1]), int(base[2])
    codes = ((shifted[:, 0] + 1) * by + (shifted[:, 1] + 1)) * bz + (shifted[:, 2] + 1)
    order = np.argsort(codes)
    codes_sorted = codes[order]
    counts_sorted = counts[order]
    neighbor = counts_sorted.astype(np.int64).copy()
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                if dx == 0 and dy == 0 and dz == 0:
                    continue
                delta = dx * by * bz + dy * bz + dz
                target = codes_sorted + delta
                pos = np.searchsorted(codes_sorted, target)
                clipped = np.clip(pos, 0, len(codes_sorted) - 1)
                match = (pos < len(codes_sorted)) & (codes_sorted[clipped] == target)
                neighbor[match] += counts_sorted[clipped[match]]
    density_sorted = neighbor - 1  # exclude the point itself
    density_by_original_code = np.zeros(len(uniq), dtype=np.int64)
    density_by_original_code[order] = density_sorted
    return density_by_original_code[inverse]


def filter_candidates(
    *,
    count: int,
    frames: np.ndarray,
    frame_count: int,
    errs: np.ndarray,
    density: np.ndarray,
    tolerance: float,
    min_support: int,
    min_neighbors: int,
) -> dict:
    other_count = frame_count - 1
    support = np.zeros(count, dtype=np.int16)
    observed = np.zeros(count, dtype=np.int16)
    tol_code = int(round(max(0.0, min(1.0, tolerance)) * ERROR_SCALE))
    for col in range(other_count):
        codes = errs[:, col]
        valid = codes != SENTINEL_UNOBSERVABLE
        observed += valid.astype(np.int16)
        support += (valid & (codes <= tol_code)).astype(np.int16)
    isolated = density < int(min_neighbors)
    if int(min_support) >= 1:
        allowed = support >= max(int(min_support), 1)
    else:
        allowed = np.ones(count, dtype=bool)
    visible = allowed & ~isolated
    supported = visible & (support >= 1)
    single = visible & (support == 0) & (observed == 0)
    conflict = visible & (support == 0) & (observed > 0)
    return {
        "visible": int(visible.sum()),
        "supported": int(supported.sum()),
        "single_view": int(single.sum()),
        "conflict": int(conflict.sum()),
        "isolated_dropped": int(isolated.sum()),
        "allowed": allowed,
        "isolated": isolated,
        "supported_mask": supported,
        "single_mask": single,
        "conflict_mask": conflict,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--scene-dir", type=Path, default=ROOT / "data/scenes/iris2-zoneA-valve"
    )
    parser.add_argument("--density-voxel-m", type=float, default=0.02)
    args = parser.parse_args()
    scene_dir = args.scene_dir.resolve()
    manifest_path = scene_dir / "scene.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    cameras = manifest["cameras"]
    frame_count = len(cameras)
    if frame_count < 2:
        raise SystemExit("至少需要 2 个视角")
    if frame_count > 6:
        raise SystemExit("当前导出仅支持不超过 6 个视角")
    cache = load_depth_cache(scene_dir, manifest)
    depth_stack = cache["depth"]
    confidence_stack = cache["confidence"]
    extrinsics = cache["extrinsics"]
    intrinsics = cache["intrinsics"]
    count_frames, height, width = depth_stack.shape
    if count_frames != frame_count:
        raise SystemExit(
            f"深度缓存帧数 {count_frames} 与场景相机数 {frame_count} 不一致"
        )
    raw_R = [np.asarray(E[:3, :3], dtype=np.float64).T for E in extrinsics]
    raw_C = np.array(
        [-R @ np.asarray(E[:3, 3], dtype=np.float64) for R, E in zip(raw_R, extrinsics)]
    )
    # Per-frame interior (padding excluded) and valid depth masks.
    interiors: list[np.ndarray] = []
    depth_valid: list[np.ndarray] = []
    colors: list[np.ndarray] = []
    for index, camera in enumerate(cameras):
        pre = camera["preprocess"]
        top, left = int(pre["pad_top"]), int(pre["pad_left"])
        rw, rh = int(pre["resized_width"]), int(pre["resized_height"])
        interior = np.zeros((height, width), dtype=bool)
        y0, y1 = max(0, top), min(height, top + rh)
        x0, x1 = max(0, left), min(width, left + rw)
        interior[y0:y1, x0:x1] = True
        depth = depth_stack[index]
        valid = interior & np.isfinite(depth) & (depth > 0.0)
        if not np.isfinite(confidence_stack[index]).all():
            pass
        image_path = ROOT / str(camera["image"])
        image = cv2.imdecode(np.fromfile(image_path, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise SystemExit(f"无法读取关键帧图像：{image_path}")
        resized = cv2.resize(image, (rw, rh), interpolation=cv2.INTER_CUBIC)[:, :, ::-1]
        canvas = np.zeros((height, width, 3), dtype=np.uint8)
        canvas[y0:y1, x0:x1] = resized[: y1 - y0, : x1 - x0]
        colors.append(canvas)
        interiors.append(interior)
        depth_valid.append(valid)
    print(
        "interior pixels per frame:",
        [int(interior.sum()) for interior in interiors],
        "valid depth pixels per frame:",
        [int(valid.sum()) for valid in depth_valid],
    )
    xyz_parts, rgb_parts, conf_parts, frame_parts = [], [], [], []
    frame_slices: list[tuple[int, int, int]] = []
    for index in range(frame_count):
        ys, xs = np.nonzero(depth_valid[index])
        start = sum(len(part) for part in xyz_parts)
        if len(xs) == 0:
            frame_slices.append((index, start, start))
            continue
        dep = depth_stack[index][ys, xs].astype(np.float64)
        pixels = np.stack(
            [
                xs.astype(np.float64),
                ys.astype(np.float64),
                np.ones_like(xs, dtype=np.float64),
            ],
            axis=1,
        )
        invK = np.linalg.inv(intrinsics[index])
        cam_xyz = (pixels @ invK.T) * dep[:, None]
        world = cam_xyz @ raw_R[index].T + raw_C[index][None, :]
        xyz_parts.append(world)
        rgb_parts.append(colors[index][ys, xs])
        conf = confidence_stack[index][ys, xs].astype(np.float64)
        conf = np.where(np.isfinite(conf), conf, 0.0)
        conf_parts.append(conf)
        frame_parts.append(np.full(len(xs), index, dtype=np.uint8))
        frame_slices.append((index, start, start + len(xs)))
    if not xyz_parts:
        raise SystemExit("深度缓存中没有有效深度候选点")
    xyz = np.concatenate(xyz_parts, axis=0).astype(np.float64)
    rgb = np.concatenate(rgb_parts, axis=0).astype(np.uint8)
    confidence = np.concatenate(conf_parts, axis=0).astype(np.float32)
    frames = np.concatenate(frame_parts, axis=0).astype(np.uint8)
    count = len(xyz)
    print(f"candidate points: {count:,}")
    # Cross-view relative depth errors (per frame, other views in ascending order).
    other_cols = frame_count - 1
    errs = np.full((count, other_cols), SENTINEL_UNOBSERVABLE, dtype=np.uint16)
    for index in range(frame_count):
        start, end = frame_slices[index][1], frame_slices[index][2]
        if end <= start:
            continue
        world = xyz[start:end]
        others = [j for j in range(frame_count) if j != index]
        for col, j in enumerate(others):
            cam = (world - raw_C[j][None, :]) @ raw_R[j]
            z = cam[:, 2]
            front = z > 0.05
            proj = cam @ intrinsics[j].T
            u = np.rint(proj[:, 0] / np.maximum(proj[:, 2], 1e-9)).astype(np.int64)
            v = np.rint(proj[:, 1] / np.maximum(proj[:, 2], 1e-9)).astype(np.int64)
            inside = front & (u >= 0) & (u < width) & (v >= 0) & (v < height)
            ui = np.clip(u, 0, width - 1)
            vi = np.clip(v, 0, height - 1)
            other_interior = interiors[j][vi, ui]
            observed = depth_stack[j][vi, ui]
            observable = (
                inside & other_interior & np.isfinite(observed) & (observed > 0.0)
            )
            denom = np.maximum(np.maximum(observed, z), 1e-9)
            rel_err = np.abs(observed - z) / denom
            code = np.where(
                observable,
                np.rint(np.clip(rel_err, 0.0, 1.0) * ERROR_SCALE).astype(np.int64),
                SENTINEL_UNOBSERVABLE,
            )
            errs[start:end, col] = code.astype(np.uint16)
    # Neighbourhood density (3x3x3 voxel neighbourhood, excluding self).
    density_raw = neighbor_density(xyz, args.density_voxel_m)
    density = np.clip(density_raw, 0, 65535).astype(np.uint16)
    print(
        "density percentiles (p10,p25,p50,p75,p90,p99):",
        [int(v) for v in np.percentile(density_raw, [10, 25, 50, 75, 90, 99])],
        "max",
        int(density_raw.max()),
    )
    # Presets stats.
    preset_stats = []
    for preset in PRESETS:
        result = filter_candidates(
            count=count,
            frames=frames,
            frame_count=frame_count,
            errs=errs,
            density=density,
            tolerance=float(preset["cross_view_tolerance"]),
            min_support=int(preset["min_support"]),
            min_neighbors=int(preset["min_neighbors"]),
        )
        stats = {
            key: result[key]
            for key in (
                "visible",
                "supported",
                "single_view",
                "conflict",
                "isolated_dropped",
            )
        }
        preset_stats.append({"id": preset["id"], "label": preset["label"], **stats})
        print(f"preset {preset['id']}: {stats}")
    # Write plane-by-plane binary.
    binary_path = scene_dir / "vggt_candidates.bin"
    arrays = []
    content_parts: list[bytes] = []
    offset = 0

    def add_plane(name: str, array: np.ndarray, dtype: str, components: int) -> None:
        nonlocal offset
        pad = (4 - offset % 4) % 4
        if pad:
            content_parts.append(b"\x00" * pad)
            offset += pad
        data = np.ascontiguousarray(array).tobytes()
        arrays.append(
            {
                "name": name,
                "dtype": dtype,
                "components": components,
                "offset": offset,
                "bytes": len(data),
            }
        )
        content_parts.append(data)
        offset += len(data)

    add_plane("xyz", xyz.astype("<f4"), "float32", 3)
    add_plane("rgb", rgb.astype(np.uint8), "uint8", 3)
    add_plane("confidence", confidence.astype("<f4"), "float32", 1)
    add_plane("density", density.astype("<u2"), "uint16", 1)
    add_plane("errs", errs.astype("<u2"), "uint16", other_cols)
    add_plane("frames", frames.astype(np.uint8), "uint8", 1)
    binary_path.write_bytes(b"".join(content_parts))
    bbox_min = xyz.min(axis=0)
    bbox_max = xyz.max(axis=0)
    center = (bbox_min + bbox_max) * 0.5
    radius = float(np.linalg.norm(bbox_max - center))
    meta = {
        "version": 1,
        "scene_id": manifest.get("scene_id") or scene_dir.name,
        "source": "现有 VGGT 深度缓存逐像素反投影（scene 显示坐标，米）",
        "coordinate_system": manifest.get("coordinate_system"),
        "binary": binary_path.relative_to(ROOT).as_posix(),
        "meta": (scene_dir / "vggt_candidates_meta.json").relative_to(ROOT).as_posix(),
        "count": int(count),
        "byte_length": int(offset),
        "frames": frame_count,
        "other_view_columns": other_cols,
        "other_view_mapping": "对来源帧 f（frames 数组），errs 的 3 列依次对应按帧号升序排列的其余视角（排除 f 自身）；65535=该视角不可观测（投影出界/补边/无有效深度），否则为相对深度误差 = |z_other-z| / max(z_other,z)，编码值/65534。",
        "arrays": arrays,
        "always_excluded": "预处理补边像素与无效深度（非有限或 <=0）在导出前已永久排除。",
        "density": {
            "definition": "3x3x3 体素邻域内候选点数量（不含自身）",
            "voxel_m": args.density_voxel_m,
        },
        "confidence": {
            "source": "VGGT depth_confidence 原值",
            "note": "可作为显示属性；当前过滤三参数为跨视角深度容差、最低支持视角数、孤立点过滤。",
        },
        "error_encoding": {
            "sentinel_unobservable": SENTINEL_UNOBSERVABLE,
            "scale": ERROR_SCALE,
            "formula": "relative_depth_error = code / 65534 (0..1)",
        },
        "bbox_display_m": {
            "min": [round(float(v), 4) for v in bbox_min],
            "max": [round(float(v), 4) for v in bbox_max],
            "center": [round(float(v), 4) for v in center],
            "radius": round(radius, 4),
        },
        "presets": PRESETS,
        "preset_stats": preset_stats,
        "safety_note": "候选点过滤只用于 VGGT 图层显示；不修改深度缓存、定位缓存或历史巡检记录坐标。",
    }
    meta_path = scene_dir / "vggt_candidates_meta.json"
    meta_path.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    manifest["vggt_candidates"] = {
        "enabled": True,
        "count": meta["count"],
        "byte_length": meta["byte_length"],
        "frames": frame_count,
        "other_view_columns": other_cols,
        "data_url": "/api/scene/vggt-candidates/data",
        "meta_url": "/api/scene/vggt-candidates/meta",
        "binary": meta["binary"],
        "meta_path": meta["meta"],
        "arrays": arrays,
        "presets": PRESETS,
        "preset_stats": preset_stats,
        "density": meta["density"],
        "error_encoding": meta["error_encoding"],
        "bbox_display_m": meta["bbox_display_m"],
        "note": meta["safety_note"],
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"binary: {binary_path} ({offset / 1e6:.1f} MB, {count:,} points)")
    print(f"meta: {meta_path}")


if __name__ == "__main__":
    main()
