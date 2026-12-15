"""Run the official VGGT-1B model and export depth-unprojected color PLY + metadata.

Run inside a Python environment with the official facebookresearch/vggt source,
its dependencies, a compatible PyTorch install and weights access configured.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="用官方 VGGT-1B 对 RGB 图像目录执行建图并导出缓存资产"
    )
    parser.add_argument("--images", type=Path, required=True, help="待建图图像文件夹")
    parser.add_argument("--output", type=Path, required=True, help="输出场景目录")
    parser.add_argument(
        "--vggt-source",
        type=Path,
        default=ROOT / "third_party" / "vggt-main",
        help="官方 facebookresearch/vggt 源码目录；也可设置 VGGT_SOURCE",
    )
    parser.add_argument(
        "--weights",
        type=Path,
        default=ROOT / "models" / "vggt-1b" / "model.pt",
        help="本地 VGGT-1B 权重 model.pt；不存在时尝试 HuggingFace 在线加载",
    )
    parser.add_argument(
        "--device",
        choices=["auto", "cuda", "cpu"],
        default="auto",
        help="优先 CUDA；不可用或被系统策略阻止时回退 CPU",
    )
    parser.add_argument(
        "--title",
        default=None,
        help="scene.json 场景标题，默认使用输出目录名",
    )
    parser.add_argument(
        "--source-label",
        default="真实 VGGT 官方权重推理",
        help="scene.json 中的来源标识",
    )
    parser.add_argument(
        "--max-frames",
        type=int,
        default=4,
        help="最多处理图像数量；默认 4 以适配 8GB 显存，测量可用显存后再提高",
    )
    parser.add_argument(
        "--stride", type=int, default=1, help="按文件名排序后的取帧步长"
    )
    parser.add_argument(
        "--max-points", type=int, default=200_000, help="PLY 最大点数，均匀采样限制内存"
    )
    parser.add_argument(
        "--confidence-threshold", type=float, default=1.0, help="VGGT 深度置信度下限"
    )
    args = parser.parse_args()

    image_dir = args.images.resolve()
    output_dir = args.output.resolve()
    if not image_dir.is_dir():
        raise SystemExit(f"图像目录不存在：{image_dir}")
    scenes_root = (ROOT / "data" / "scenes").resolve()
    if not output_dir.is_relative_to(scenes_root) or output_dir == scenes_root:
        raise SystemExit(f"建图输出目录必须在项目场景缓存目录内：{scenes_root}")
    if (
        output_dir == image_dir
        or image_dir in output_dir.parents
        or output_dir in image_dir.parents
    ):
        raise SystemExit(
            "建图输出目录不能与输入图像目录相同或互相嵌套，避免覆盖输入或误读输出。"
        )
    if args.stride < 1:
        raise SystemExit("--stride 必须大于等于 1")
    if args.max_frames < 2 or args.max_frames > 30:
        raise SystemExit("--max-frames 必须为 2–30 之间")
    source = args.vggt_source or (
        Path(os.environ["VGGT_SOURCE"])
        if "VGGT_SOURCE" in os.environ
        else ROOT / "third_party" / "vggt-main"
    )
    if source and source.is_dir():
        sys.path.insert(0, str(source.resolve()))
    images = sorted(
        p for p in image_dir.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES
    )
    images = images[:: max(1, args.stride)][: args.max_frames]
    if len(images) < 2:
        raise SystemExit("建图至少需要 2 张重叠 RGB 图像。")
    if args.max_points < 1:
        raise SystemExit("--max-points 必须大于 0")

    try:
        import torch
        from vggt.models.vggt import VGGT
        from vggt.utils.geometry import unproject_depth_map_to_point_map
        from vggt.utils.load_fn import load_and_preprocess_images
        from vggt.utils.pose_enc import pose_encoding_to_extri_intri
    except Exception as exc:
        raise SystemExit(
            f"无法导入官方 VGGT/PyTorch 依赖：{exc}\n请在官方 VGGT 安装环境中运行；不会降级伪造重建结果。"
        ) from exc
    requested_device = args.device
    cuda_error = None
    if requested_device in ("auto", "cuda"):
        try:
            cuda_available = torch.cuda.is_available()
        except Exception as exc:  # CUDA DLL can be blocked by Windows policy.
            cuda_available = False
            cuda_error = exc
        if cuda_available and requested_device == "cuda":
            device = "cuda"
        elif cuda_available:
            device = "cuda"
        elif requested_device == "cuda":
            raise SystemExit(
                f"CUDA 不可用：{cuda_error or 'torch.cuda.is_available() 为 False'}"
            )
        else:
            device = "cpu"
            if cuda_error:
                print(f"CUDA 回退 CPU：{cuda_error}")
    else:
        device = "cpu"
    print(f"VGGT 推理设备：{device}；PyTorch {torch.__version__}")

    tensors = load_and_preprocess_images([str(p) for p in images], mode="pad")
    height, width = tensors.shape[-2:]
    estimated_depth_cache_gb = (
        len(images) * height * width * (4 + 4 + 3 + 12) / (1024**3)
    )
    requested_points = len(images) * int(height) * int(width)
    if requested_points > 1_500_000 or estimated_depth_cache_gb > 1.5:
        raise SystemExit(
            f"当前安全配置预计深度/点图数据过大：{requested_points:,} 像素帧，约 {estimated_depth_cache_gb:.1f} GiB 原始缓存。请减少帧数或使用更大显存设备；本脚本不会未经显存验证强行运行。"
        )
    output_dir.mkdir(parents=True, exist_ok=True)
    if device == "cuda":
        major, _ = torch.cuda.get_device_capability()
        dtype = torch.bfloat16 if major >= 8 else torch.float16
    else:
        dtype = torch.float32
    weights_path = args.weights.resolve() if args.weights else None
    if weights_path and weights_path.is_file():
        print(f"加载本地 VGGT-1B 权重：{weights_path}")
        model = VGGT()
        state_dict = torch.load(
            weights_path, map_location="cpu", weights_only=True, mmap=True
        )
        model.load_state_dict(state_dict)
        del state_dict
    else:
        print("本地权重不存在，尝试从 HuggingFace 加载 facebook/VGGT-1B")
        model = VGGT.from_pretrained("facebook/VGGT-1B")
    model = model.to(device).eval()
    tensors = tensors.to(device)
    batched = tensors[None]
    height, width = tensors.shape[-2:]
    started = datetime.now(timezone.utc)
    if device == "cuda":
        autocast = torch.autocast(device_type="cuda", dtype=dtype)
    else:
        from contextlib import nullcontext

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
    elapsed_seconds = (datetime.now(timezone.utc) - started).total_seconds()
    # Keep the trailing singleton channel for the official unprojection helper;
    # save the 2D depth stack separately for backend pixel sampling.
    depths_with_channel = depth.squeeze(0).detach().float().cpu().numpy()
    if depths_with_channel.ndim == 3:
        depths_with_channel = depths_with_channel[..., None]
    if depths_with_channel.ndim != 4 or depths_with_channel.shape[-1] != 1:
        raise SystemExit(
            f"深度张量形状异常：{depths_with_channel.shape}，预期 (S, H, W, 1)"
        )
    depths_2d = depths_with_channel[..., 0]
    confidences = depth_conf.squeeze(0).detach().float().cpu().numpy()
    if confidences.ndim == 4 and confidences.shape[-1] == 1:
        confidences = confidences[..., 0]
    extrinsics_np = extrinsics.squeeze(0).detach().float().cpu().numpy()
    intrinsics_np = intrinsics.squeeze(0).detach().float().cpu().numpy()
    print(
        f"反投影输入深度形状：{depths_with_channel.shape}；"
        f"后端深度缓存形状：{depths_2d.shape}"
    )
    points = unproject_depth_map_to_point_map(
        depths_with_channel, extrinsics_np, intrinsics_np
    )

    # Color PLY with the exact tensor that entered the model (resize + white padding).
    colors = [
        np.clip(tensors[index].permute(1, 2, 0).cpu().numpy() * 255.0, 0, 255).astype(
            np.uint8
        )
        for index in range(len(images))
    ]
    transforms = []
    for path in images:
        with Image.open(path) as im:
            original_width, original_height = im.size
        if original_width >= original_height:
            resized_width = width
            resized_height = max(
                14, round(original_height * (width / original_width) / 14) * 14
            )
        else:
            resized_height = height
            resized_width = max(
                14, round(original_width * (height / original_height) / 14) * 14
            )
        pad_left = (width - resized_width) // 2
        pad_top = (height - resized_height) // 2
        transforms.append(
            {
                "original_width": original_width,
                "original_height": original_height,
                "resized_width": resized_width,
                "resized_height": resized_height,
                "model_width": width,
                "model_height": height,
                "scale_x": resized_width / original_width,
                "scale_y": resized_height / original_height,
                "crop_left": 0,
                "crop_top": 0,
                "pad_left": pad_left,
                "pad_top": pad_top,
                "mapping": "VGGT load_and_preprocess_images(mode=pad): 最长边缩放到518并按14对齐，居中白边填充到518x518",
            }
        )

    flat_points, flat_colors = [], []
    for frame_index in range(len(images)):
        valid = (
            np.isfinite(points[frame_index]).all(axis=-1)
            & np.isfinite(depths_2d[frame_index])
            & (depths_2d[frame_index] > 0)
        )
        valid &= np.isfinite(confidences[frame_index]) & (
            confidences[frame_index] >= args.confidence_threshold
        )
        transform = transforms[frame_index]
        top, left = transform["pad_top"], transform["pad_left"]
        image_region = np.zeros(valid.shape, dtype=bool)
        image_region[
            top : top + transform["resized_height"],
            left : left + transform["resized_width"],
        ] = True
        valid &= image_region
        frame_points = points[frame_index][valid]
        frame_colors = colors[frame_index][valid]
        if len(frame_points):
            flat_points.append(frame_points)
            flat_colors.append(frame_colors)
    if not flat_points:
        raise SystemExit("深度图中没有通过置信度阈值的有效点。")
    all_points = np.concatenate(flat_points)
    all_colors = np.concatenate(flat_colors)
    if len(all_points) > args.max_points:
        indices = np.linspace(0, len(all_points) - 1, args.max_points, dtype=np.int64)
        all_points, all_colors = all_points[indices], all_colors[indices]

    ply_path = output_dir / "cloud.ply"
    with ply_path.open("w", encoding="ascii") as f:
        f.write(
            "ply\nformat ascii 1.0\ncomment source=facebookresearch/vggt official model output\n"
        )
        f.write(
            f"element vertex {len(all_points)}\nproperty float x\nproperty float y\nproperty float z\n"
        )
        f.write(
            "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n"
        )
        for p, c in zip(all_points, all_colors):
            f.write(
                f"{p[0]:.6f} {p[1]:.6f} {p[2]:.6f} {int(c[0])} {int(c[1])} {int(c[2])}\n"
            )

    np.savez_compressed(
        output_dir / "camera_depth_cache.npz",
        extrinsics=extrinsics_np,
        intrinsics=intrinsics_np,
        depth=depths_2d,
        depth_confidence=confidences,
    )
    crop_meta: dict[str, dict] = {}
    crop_manifest_path = image_dir / "crop_manifest.json"
    if crop_manifest_path.is_file():
        try:
            crop_manifest = json.loads(crop_manifest_path.read_text(encoding="utf-8"))
            crop_meta = {
                str(item.get("file")): item
                for item in crop_manifest.get("crops", [])
                if item.get("file")
            }
        except (OSError, ValueError, TypeError):
            crop_meta = {}
    camera_records = []
    for i, path in enumerate(images):
        display_image = str(path)
        if path.is_relative_to(ROOT / "data" / "raw"):
            display_image = path.relative_to(ROOT).as_posix()
        elif path.is_relative_to(ROOT / "data" / "evidence"):
            display_image = path.relative_to(ROOT).as_posix()
        else:
            display_image = ""
        metadata = crop_meta.get(path.name, {})
        camera_records.append(
            {
                "image": display_image,
                "extrinsics_camera_from_world": extrinsics_np[i].tolist(),
                "intrinsics": intrinsics_np[i].tolist(),
                "preprocess": transforms[i],
                "depth_cache_index": i,
                "station": metadata.get("station"),
                "original_panorama": metadata.get("original_panorama"),
                "crop_direction": metadata.get("crop_direction"),
                "crop_rect_panorama": metadata.get("crop_rect_panorama"),
                "source_dataset": metadata.get("source_dataset", "IRIS-v2"),
            }
        )
    (output_dir / "pixel_transforms.json").write_text(
        json.dumps(camera_records, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    manifest = {
        "title": args.title or output_dir.name,
        "source": args.source_label,
        "scene_type": "vggt-inference",
        "model": "facebook/VGGT-1B",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "inference": {
            "device": device,
            "pytorch": torch.__version__,
            "elapsed_seconds": round(elapsed_seconds, 2),
            "frames": len(images),
            "depth_shape_for_unprojection": list(depths_with_channel.shape),
            "depth_shape_saved": list(depths_2d.shape),
        },
        "scale_status": "未校准",
        "coordinate_system": "VGGT 场景坐标（尺度未校准）",
        "point_cloud": f"data/scenes/{output_dir.name}/cloud.ply",
        "point_count": int(len(all_points)),
        "demo": False,
        "confidence_threshold": args.confidence_threshold,
        "cameras": camera_records,
        "pixel_transforms": "pixel_transforms.json",
        "depth_cache": f"data/scenes/{output_dir.name}/camera_depth_cache.npz",
        "alignment": None,
        "scale_calibration": None,
        "warning": "VGGT 单目/多视角推理尺度未通过已知距离校准，不代表米制坐标",
    }
    (output_dir / "scene.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"VGGT 推理完成：{len(images)} views, {len(all_points)} points -> {output_dir}"
    )
    print("说明：尺度未校准；需要已知距离/参考坐标后才可报告真实定位误差。")


if __name__ == "__main__":
    main()
