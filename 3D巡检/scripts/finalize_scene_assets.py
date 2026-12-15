"""Finalize a real VGGT scene directory for the web app.

- Copies cropped keyframes to data/scenes/<scene>/keyframes and updates paths.
- Downsamples the real IRIS-v1 Zone A LiDAR cloud for browser reference display.
- Adds non-aligned reference metadata without claiming scale calibration.
"""

from __future__ import annotations

import argparse
import json
import shutil
import struct
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
PLY_DTYPE = np.dtype(
    [
        ("x", "<f4"),
        ("y", "<f4"),
        ("z", "<f4"),
        ("red", "u1"),
        ("green", "u1"),
        ("blue", "u1"),
        ("nx", "<f4"),
        ("ny", "<f4"),
        ("nz", "<f4"),
    ]
)
PLY_OUT_DTYPE = np.dtype(
    [
        ("x", "<f4"),
        ("y", "<f4"),
        ("z", "<f4"),
        ("red", "u1"),
        ("green", "u1"),
        ("blue", "u1"),
    ]
)


def read_binary_ply(path: Path) -> tuple[dict, np.memmap]:
    raw = path.open("rb")
    header_lines = []
    while True:
        line = raw.readline()
        if not line:
            raise ValueError("PLY 缺少 end_header")
        header_lines.append(line.decode("ascii"))
        if line.strip() == b"end_header":
            break
    data_offset = raw.tell()
    raw.close()
    header = {"header_lines": header_lines, "data_offset": data_offset}
    for line in header_lines:
        if line.startswith("element vertex "):
            header["vertex_count"] = int(line.split()[-1])
        if "binary_little_endian" in line:
            header["binary_little_endian"] = True
    return header, np.memmap(path, dtype=PLY_DTYPE, mode="r", offset=data_offset)


def write_lidar_reference(
    raw_path: Path,
    output_path: Path,
    sample_count: int,
    rng_seed: int = 20260429,
) -> dict:
    header, source = read_binary_ply(raw_path)
    total = int(header.get("vertex_count", len(source)))
    if total <= 0:
        raise ValueError("LiDAR 点云为空")
    if sample_count >= total:
        indices = np.arange(total, dtype=np.int64)
    else:
        rng = np.random.default_rng(rng_seed)
        indices = np.sort(rng.choice(total, size=sample_count, replace=False))
    sampled = source[indices]
    xyz = np.stack([sampled["x"], sampled["y"], sampled["z"]], axis=1).astype(
        np.float32
    )
    rgb = np.stack([sampled["red"], sampled["green"], sampled["blue"]], axis=1).astype(
        np.uint8
    )
    output = np.empty(len(sampled), dtype=PLY_OUT_DTYPE)
    output["x"], output["y"], output["z"] = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    output["red"], output["green"], output["blue"] = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    header_text = (
        "ply\n"
        "format binary_little_endian 1.0\n"
        "comment source=IRIS-v1 Zone A density 10% LiDAR reference subdivision\n"
        f"comment sampled_from={total} sampled_points={len(sampled)}\n"
        f"element vertex {len(sampled)}\n"
        "property float x\nproperty float y\nproperty float z\n"
        "property uchar red\nproperty uchar green\nproperty uchar blue\n"
        "end_header\n"
    )
    with output_path.open("wb") as handle:
        handle.write(header_text.encode("ascii"))
        handle.write(output.tobytes())
    mins = xyz.min(axis=0)
    maxs = xyz.max(axis=0)
    del source
    return {
        "label": "LiDAR 参考（IRIS-v1 Zone A / 10%）",
        "path": f"data/scenes/{output_path.parent.name}/{output_path.name}",
        "source": "IRIS-v1 point_cloud_stations_merged_zoneA_density_10%.ply",
        "original_point_count": total,
        "point_count": int(len(sampled)),
        "sampling": f"按固定随机种子均匀抽取 {len(sampled):,} 点，保留原始毫米坐标与 RGB",
        "coordinate_system": "IRIS 场景坐标（毫米，未与 VGGT 对齐）",
        "units": "毫米（原始 IRIS 坐标，未缩放）",
        "aligned": False,
        "scale_calibrated": False,
        "bbox_min_raw": [round(float(v), 4) for v in mins],
        "bbox_max_raw": [round(float(v), 4) for v in maxs],
        "bbox_size_raw": [round(float(v), 4) for v in (maxs - mins)],
        "note": "与 VGGT 重建分别保留各自场景坐标；未完成尺度校准和坐标对齐前仅做视觉几何对照，不报告厘米误差。",
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene-dir", type=Path, required=True)
    parser.add_argument(
        "--lidar",
        type=Path,
        default=ROOT / "data/raw/iris2/zoneA_lidar_density_10pct.ply",
    )
    parser.add_argument("--lidar-points", type=int, default=400_000)
    args = parser.parse_args()
    scene_dir = args.scene_dir.resolve()
    scenes_root = (ROOT / "data" / "scenes").resolve()
    if not scene_dir.is_relative_to(scenes_root) or not scene_dir.is_dir():
        raise SystemExit("场景目录必须位于 data/scenes 内")
    manifest_path = scene_dir / "scene.json"
    transforms_path = scene_dir / "pixel_transforms.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    transforms = json.loads(transforms_path.read_text(encoding="utf-8"))
    keyframes_dir = scene_dir / "keyframes"
    keyframes_dir.mkdir(exist_ok=True)
    for index, camera in enumerate(manifest.get("cameras", [])):
        image_ref = str(camera.get("image", ""))
        if not image_ref:
            continue
        source = (ROOT / image_ref).resolve()
        if not source.is_file():
            source = Path(image_ref).resolve()
        if not source.is_file():
            raise SystemExit(f"关键帧源图不存在：{image_ref}")
        target_name = f"frame_{index:03d}{source.suffix.lower() or '.jpg'}"
        target = keyframes_dir / target_name
        if source.resolve() != target.resolve():
            shutil.copy2(source, target)
        rel = f"data/scenes/{scene_dir.name}/keyframes/{target_name}"
        camera["source_crop_file"] = image_ref
        camera["image"] = rel
        if index < len(transforms):
            transforms[index]["image"] = rel
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    transforms_path.write_text(
        json.dumps(transforms, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"已复制 {len(manifest.get('cameras', []))} 个关键帧并更新路径")
    if args.lidar.is_file():
        reference = write_lidar_reference(
            args.lidar, scene_dir / "lidar_reference.ply", args.lidar_points
        )
        manifest["reference_lidar"] = reference
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            f"LiDAR 参考已生成：{reference['point_count']} 点，"
            f"包围盒(mm)={reference['bbox_size_raw']}"
        )
    else:
        print(f"未找到 LiDAR 原始文件，跳过参考点云：{args.lidar}")
    print(f"场景清单：{manifest_path}")


if __name__ == "__main__":
    main()
