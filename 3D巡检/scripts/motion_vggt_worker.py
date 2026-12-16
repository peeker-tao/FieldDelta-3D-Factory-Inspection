"""Run official VGGT-1B on real keyframes of the motion demo and export a
colored point cloud plus per-frame depth/intrinsics/extrinsics cache.

Executed by ``scripts/prepare_motion_demo_data.py`` inside ``.venv-vggt`` (the
environment that has PyTorch + the official facebookresearch/vggt source).  The
motion demo only uses VGGT for 3D reconstruction of REAL video frames; scale is
uncalibrated and reported as relative units.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def main() -> None:
    parser = argparse.ArgumentParser(description="VGGT-1B 运动演示关键帧三维重建")
    parser.add_argument(
        "--images", type=Path, required=True, help="关键帧目录（按文件名排序）"
    )
    parser.add_argument(
        "--out", type=Path, required=True, help="输出目录（data/motion/cases/<id>/）"
    )
    parser.add_argument(
        "--vggt-source",
        type=Path,
        default=ROOT / "third_party" / "vggt-main",
    )
    parser.add_argument(
        "--weights",
        type=Path,
        default=ROOT / "models" / "vggt-1b" / "model.pt",
    )
    parser.add_argument("--device", choices=["auto", "cuda", "cpu"], default="cpu")
    parser.add_argument("--max-points", type=int, default=160_000)
    parser.add_argument("--confidence-threshold", type=float, default=1.0)
    parser.add_argument(
        "--cloud-frames",
        type=str,
        default="0",
        help="cloud.ply 使用哪些关键帧（逗号分隔；默认仅关键帧 0，避免运动目标多帧融合干扰）",
    )
    parser.add_argument(
        "--input-signature",
        type=str,
        default="",
        help="输入签名（视频/关键帧哈希），用于缓存失效检查，写入 vggt_frames.json",
    )
    args = parser.parse_args()

    image_dir = args.images.resolve()
    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    images = sorted(
        p for p in image_dir.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES
    )
    if len(images) < 2:
        raise SystemExit(f"关键帧不足 2 张：{image_dir}")
    if args.vggt_source.is_dir():
        sys.path.insert(0, str(args.vggt_source.resolve()))

    import torch  # noqa: PLC0415
    from vggt.models.vggt import VGGT  # noqa: PLC0415
    from vggt.utils.geometry import unproject_depth_map_to_point_map  # noqa: PLC0415
    from vggt.utils.load_fn import load_and_preprocess_images  # noqa: PLC0415
    from vggt.utils.pose_enc import pose_encoding_to_extri_intri  # noqa: PLC0415

    requested = args.device
    device = "cpu"
    if requested in ("auto", "cuda"):
        try:
            if torch.cuda.is_available():
                device = "cuda"
            elif requested == "cuda":
                raise SystemExit("CUDA 不可用")
        except Exception as exc:  # pragma: no cover - environment dependent
            if requested == "cuda":
                raise SystemExit(f"CUDA 不可用：{exc}") from exc
            device = "cpu"
    print(
        f"VGGT 设备：{device}；PyTorch {torch.__version__}；关键帧 {len(images)} 张",
        flush=True,
    )
    print("加载 VGGT-1B 权重（CPU 约 20 s / 3 帧推理约 1 分钟）…", flush=True)

    tensors = load_and_preprocess_images([str(p) for p in images], mode="pad")
    height, width = tensors.shape[-2:]
    dtype = (
        torch.bfloat16
        if device == "cuda" and torch.cuda.get_device_capability()[0] >= 8
        else (torch.float16 if device == "cuda" else torch.float32)
    )

    model = VGGT()
    state_dict = torch.load(
        args.weights, map_location="cpu", weights_only=True, mmap=True
    )
    model.load_state_dict(state_dict)
    del state_dict
    model = model.to(device).eval()
    tensors = tensors.to(device)
    batched = tensors[None]

    started = datetime.now(timezone.utc)
    if device == "cuda":
        autocast = torch.autocast(device_type="cuda", dtype=dtype)
    else:
        from contextlib import nullcontext  # noqa: PLC0415

        autocast = nullcontext()
    with torch.inference_mode(), autocast:
        aggregated, ps_idx = model.aggregator(batched)
        pose_encoding = model.camera_head(aggregated)[-1]
        extrinsics, intrinsics = pose_encoding_to_extri_intri(
            pose_encoding, (height, width)
        )
        depth, depth_conf = model.depth_head(
            aggregated, images=batched, patch_start_idx=ps_idx
        )
    elapsed = (datetime.now(timezone.utc) - started).total_seconds()
    print(f"VGGT 推理完成：{elapsed:.1f} s", flush=True)

    depths = depth.squeeze(0).detach().float().cpu().numpy()
    if depths.ndim == 3:
        depths = depths[..., None]
    depths_2d = depths[..., 0]
    conf = depth_conf.squeeze(0).detach().float().cpu().numpy()
    if conf.ndim == 4 and conf.shape[-1] == 1:
        conf = conf[..., 0]
    extr_np = extrinsics.squeeze(0).detach().float().cpu().numpy()
    intr_np = intrinsics.squeeze(0).detach().float().cpu().numpy()
    points = unproject_depth_map_to_point_map(depths, extr_np, intr_np)

    colors = [
        np.clip(tensors[i].permute(1, 2, 0).cpu().numpy() * 255.0, 0, 255).astype(
            np.uint8
        )
        for i in range(len(images))
    ]
    transforms = []
    for path in images:
        with Image.open(path) as im:
            ow, oh = im.size
        if ow >= oh:
            rw = width
            rh = max(14, round(oh * (width / ow) / 14) * 14)
        else:
            rh = height
            rw = max(14, round(ow * (height / oh) / 14) * 14)
        transforms.append(
            {
                "original_width": ow,
                "original_height": oh,
                "resized_width": rw,
                "resized_height": rh,
                "model_width": width,
                "model_height": height,
                "scale_x": rw / ow,
                "scale_y": rh / oh,
                "pad_left": (width - rw) // 2,
                "pad_top": (height - rh) // 2,
                "mapping": "VGGT load_and_preprocess_images(mode=pad)：最长边缩到 518 并按 14 对齐，居中白边填充到 518x518",
            }
        )

    def frame_valid_mask(idx: int) -> np.ndarray:
        valid = (
            np.isfinite(points[idx]).all(axis=-1)
            & np.isfinite(depths_2d[idx])
            & (depths_2d[idx] > 0)
            & np.isfinite(conf[idx])
            & (conf[idx] >= args.confidence_threshold)
        )
        tr = transforms[idx]
        region = np.zeros(valid.shape, dtype=bool)
        region[
            tr["pad_top"] : tr["pad_top"] + tr["resized_height"],
            tr["pad_left"] : tr["pad_left"] + tr["resized_width"],
        ] = True
        return valid & region

    def write_ply(path: Path, pts: np.ndarray, cols: np.ndarray) -> None:
        with path.open("w", encoding="ascii") as f:
            f.write(
                "ply\nformat ascii 1.0\ncomment source=facebookresearch/vggt official model output\n"
            )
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

    def capped(pts: np.ndarray, cols: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        if len(pts) > args.max_points:
            sel = np.linspace(0, len(pts) - 1, args.max_points, dtype=np.int64)
            return pts[sel], cols[sel]
        return pts, cols

    # 每个关键帧各自反投影一份彩色点云（同一 VGGT 世界坐标），供前端随输入关键帧切换
    per_keyframe: list[dict] = []
    for idx in range(len(images)):
        mask = frame_valid_mask(idx)
        pts = points[idx][mask]
        cols = colors[idx][mask]
        if not len(pts):
            continue
        pts, cols = capped(pts, cols)
        kf_path = out_dir / f"cloud_kf{idx:02d}.ply"
        write_ply(kf_path, pts, cols)
        per_keyframe.append(
            {"index": idx, "file": kf_path.name, "points": int(len(pts))}
        )
    print(
        f"每关键帧点云：{[(e['file'], e['points']) for e in per_keyframe]}", flush=True
    )

    # 默认 cloud.ply 使用 --cloud-frames 指定的关键帧（默认仅关键帧 0）
    selected_frames = {
        int(x) for x in str(args.cloud_frames).split(",") if x.strip().isdigit()
    }
    flat_points, flat_colors = [], []
    for idx in sorted(selected_frames):
        if not 0 <= idx < len(images):
            continue
        mask = frame_valid_mask(idx)
        pts = points[idx][mask]
        cols = colors[idx][mask]
        if len(pts):
            flat_points.append(pts)
            flat_colors.append(cols)
    if not flat_points:
        raise SystemExit("深度图中没有通过置信度阈值的有效点")
    all_points = np.concatenate(flat_points)
    all_colors = np.concatenate(flat_colors)
    all_points, all_colors = capped(all_points, all_colors)

    ply_path = out_dir / "cloud.ply"
    write_ply(ply_path, all_points, all_colors)

    np.savez_compressed(
        out_dir / "vggt_cache.npz",
        extrinsics=extr_np,
        intrinsics=intr_np,
        depth=depths_2d.astype(np.float32),
        depth_confidence=conf.astype(np.float32),
    )
    meta = {
        "model": ("facebook/VGGT-1B" if args.weights.resolve() ==
                  (ROOT / "models" / "vggt-1b" / "model.pt").resolve() else "VGGT-1B/local"),
        "device": device,
        "pytorch": torch.__version__,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(elapsed, 2),
        "frames": len(images),
        "image_files": [p.name for p in images],
        "depth_shape": list(depths_2d.shape),
        "cloud_points": int(len(all_points)),
        "cloud_frames": sorted(selected_frames),
        "per_keyframe_clouds": per_keyframe,
        "input_signature": args.input_signature or None,
        "confidence_threshold": args.confidence_threshold,
        "scale_status": "相对尺度（VGGT 未标定）",
        "transforms": transforms,
        "extrinsics_camera_from_world": extr_np.tolist(),
        "intrinsics": intr_np.tolist(),
        "depth_percentiles": {
            "p05": float(np.percentile(depths_2d, 5)),
            "p50": float(np.percentile(depths_2d, 50)),
            "p95": float(np.percentile(depths_2d, 95)),
        },
    }
    (out_dir / "vggt_frames.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"导出：{ply_path}（{len(all_points)} 点）；缓存 vggt_cache.npz / vggt_frames.json",
        flush=True,
    )


if __name__ == "__main__":
    main()
