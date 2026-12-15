from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import cv2


def export_filtered_cloud(scene_dir: Path, project: Path, max_points: int) -> None:
    manifest_path = scene_dir / "scene.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    with np.load(scene_dir / Path(manifest["depth_cache"]).name) as cache:
        depth = cache["depth"]
        confidence = cache["depth_confidence"]
        poses = cache["extrinsics"]
        intrinsics = cache["intrinsics"]

    count, height, width = depth.shape
    if count < 2 or len(manifest["cameras"]) != count or max_points < 1:
        raise ValueError("Expected at least two aligned camera/depth entries and a positive point limit")
    yy, xx = np.indices((height, width))
    pixel_rays = np.stack((xx, yy, np.ones_like(xx)), axis=-1)
    valid = np.isfinite(depth) & (depth > 0) & np.isfinite(confidence)
    valid &= confidence >= float(manifest.get("confidence_threshold", 1))
    before = int(valid.sum())
    colors = []
    for index, camera in enumerate(manifest["cameras"]):
        transform = camera["preprocess"]
        top, left = transform["pad_top"], transform["pad_left"]
        resized_width, resized_height = transform["resized_width"], transform["resized_height"]
        interior = (xx >= left) & (xx < left + resized_width)
        interior &= (yy >= top) & (yy < top + resized_height)
        valid[index] &= interior
        image = cv2.imdecode(np.fromfile(project / camera["image"], dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError(f"Could not load keyframe {camera['image']}")
        rgb = cv2.resize(image, (resized_width, resized_height), interpolation=cv2.INTER_CUBIC)[:, :, ::-1]
        canvas = np.zeros((height, width, 3), dtype=np.uint8)
        canvas[top:top + resized_height, left:left + resized_width] = np.asarray(rgb)
        colors.append(canvas)

    after_padding = int(valid.sum())
    all_points, all_colors = [], []
    for index, pose in enumerate(poses):
        cam = (pixel_rays[valid[index]] @ np.linalg.inv(intrinsics[index]).T) * depth[index][valid[index], None]
        world = (cam - pose[:, 3]) @ np.linalg.inv(pose[:, :3]).T
        supported = np.zeros(len(world), dtype=bool)
        for other, target in enumerate(poses):
            if other == index:
                continue
            target_xyz = world @ target[:, :3].T + target[:, 3]
            candidates = np.flatnonzero(target_xyz[:, 2] > 0)
            xyz = target_xyz[candidates]
            uvw = xyz @ intrinsics[other].T
            uv = np.rint(uvw[:, :2] / uvw[:, 2, None]).astype(int)
            inside = (uv[:, 0] >= 0) & (uv[:, 0] < width) & (uv[:, 1] >= 0) & (uv[:, 1] < height)
            u, v = uv[inside].T
            z = xyz[inside, 2]
            observed = depth[other, v, u]
            agrees = valid[other, v, u] & (np.abs(observed - z) <= 0.05 * np.maximum(observed, z))
            supported[candidates[inside][agrees]] = True
        all_points.append(world[supported])
        all_colors.append(colors[index][valid[index]][supported])

    points = np.concatenate(all_points)
    rgb = np.concatenate(all_colors)
    supported_count = len(points)
    if not supported_count:
        raise ValueError("No points agree with another view at 5% relative depth tolerance")
    if supported_count > max_points:
        sample = np.linspace(0, supported_count - 1, max_points, dtype=np.int64)
        points, rgb = points[sample], rgb[sample]
    output = scene_dir / "cloud_filtered.ply"
    with output.open("w", encoding="ascii") as handle:
        handle.write(
            "ply\nformat ascii 1.0\ncomment VGGT filtered by cross-view depth consistency\n"
            f"element vertex {len(points)}\nproperty float x\nproperty float y\nproperty float z\n"
            "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n"
        )
        np.savetxt(handle, np.column_stack((points, rgb)), fmt="%.6f %.6f %.6f %d %d %d")

    manifest["point_cloud"] = output.relative_to(project).as_posix()
    manifest["point_count"] = len(points)
    manifest["point_cloud_filter"] = {
        "relative_depth_tolerance": 0.05,
        "valid_before_crop": before,
        "valid_after_crop": after_padding,
        "supported_by_another_view": supported_count,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Valid: {before}; after padding mask: {after_padding}; cross-view supported: {supported_count}; display: {len(points)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Filter a cached VGGT display cloud without rerunning inference.")
    parser.add_argument("scene_dir", type=Path)
    parser.add_argument("--max-points", type=int, default=150_000)
    arguments = parser.parse_args()
    export_filtered_cloud(arguments.scene_dir.resolve(), Path(__file__).resolve().parents[1], arguments.max_points)
