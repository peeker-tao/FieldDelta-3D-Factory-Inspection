"""Attach provenance metadata, a reproducible two-view sample and experiment
links to the valve-region scene manifest.

Run after ``verify_lidar_projection.py`` and ``prepare_metric_scene.py``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "backend"))
import iris2_geometry as g

TARGET_IRIS_M = [22.6695, 9.8683, 151.8018]


def project(metric_camera: dict, point_iris: list[float]) -> list[int]:
    K = np.asarray(metric_camera["intrinsics"], dtype=float)
    R = np.asarray(metric_camera["rotation_world_from_camera"], dtype=float)
    C = np.asarray(metric_camera["position_iris_m"], dtype=float)
    cam = R.T @ (np.asarray(point_iris, dtype=float) - C)
    uv = K @ cam
    u, v = float(uv[0] / uv[2]), float(uv[1] / uv[2])
    return [int(round(u)), int(round(v))]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--scene-dir", type=Path, default=ROOT / "data/scenes/iris2-zoneA-valve"
    )
    args = parser.parse_args()
    scene_dir = args.scene_dir.resolve()
    manifest_path = scene_dir / "scene.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    cameras = manifest["cameras"]
    experiments = scene_dir / "experiments"
    pose_report = json.loads(
        (experiments / "pose_comparison.json").read_text(encoding="utf-8")
    )
    refine_report = json.loads(
        (experiments / "refine_vggt_report.json").read_text(encoding="utf-8")
    )
    filter_info = manifest.get("point_cloud_filter", {})
    raw_pose = pose_report["raw_pose"]
    ba_pose = pose_report["ba_pose"]
    # Reproducible two-view sample: project the valve target into the first two
    # adjacent stations and round to integer crop pixels.
    frame_a, frame_b = 0, 1
    pixel_a = project(cameras[frame_a]["metric_camera"], TARGET_IRIS_M)
    pixel_b = project(cameras[frame_b]["metric_camera"], TARGET_IRIS_M)
    manifest["scene_id"] = scene_dir.name
    manifest["coordinate_system"] = (
        "IRIS 米制世界坐标（双视角定位与 LiDAR 底图）+ Three.js Y-up 展示坐标"
        "（VGGT 阀门点云已按 IRIS 站点位置相似对齐）"
    )
    manifest["scale_status"] = (
        "LiDAR 米制已对齐（双视角定位）；VGGT 4 视角阀门点云已按 IRIS 站点位置相似校准到显示米制坐标"
        "（比例 "
        f"{refine_report['similarity_vggt_to_iris']['scale_m_per_vggt']} m/VGGT 单位，非绝对精度标定）"
    )
    if isinstance(manifest.get("reference_lidar"), dict):
        manifest["reference_lidar"]["note"] = (
            "LiDAR 与双视角相机在 IRIS 米制世界坐标下对齐；VGGT 点云按 IRIS 站点位置相似校准到展示坐标，"
            "仅作重建对照入口，默认巡检仍使用彩色 LiDAR 实扫。"
        )
    manifest["point_cloud_provenance"] = {
        "id": "vggt-4view-valve-refined",
        "label": "VGGT-1B 4 视角阀门区域点云（精化 + 站点位置相似对齐）",
        "source": "IRIS-v2 相邻站点 PANO_CHOP_1018/1019/1027/1028 的 HFOV 70° 透视裁切，官方 VGGT-1B（CPU）推理深度与位姿",
        "filter_method": (
            "去除预处理补边像素 + 跨视角深度一致性筛选"
            f"（相对深度 {round(float(refine_report.get('relative_tolerance', 0.05)) * 100, 1)}%，"
            f"至少 {refine_report.get('min_support', 1)} 个其他视角支持）"
            f" + {round(float(refine_report.get('voxel_m', 0.005)) * 1000)} mm 米制体素融合"
            f" + {refine_report.get('max_voxel_spread_mm', 40)} mm 离散度去重影 + 孤立体素去除"
        ),
        "pose_source": (
            "VGGT 原始位姿；对照实验的 SIFT+LM 位姿优化（BA）未改善（朝向误差增大），未采用。"
            f"相机中心按实际对齐站点（索引 {refine_report.get('align_frames')}）的 IRIS 实测位置做相似对齐："
            f"比例 {refine_report.get('align_ratio_median')} m/VGGT 单位，"
            f"比例相对离散 {round(float(refine_report.get('align_ratio_relative_spread') or 0) * 100, 2)}%，"
            f"对齐中心 RMS {refine_report.get('align_center_rms_m')} m；"
            f"4 站全量位姿核对平均朝向误差 {raw_pose['orientation_mean_deg']}°"
        ),
        "scale_status": (
            "已按 IRIS 站点位置做相似尺度校准到显示米制坐标（比例 "
            f"{refine_report['similarity_vggt_to_iris']['scale_m_per_vggt']} m/VGGT 单位）；"
            "没有独立控制点，因此属于站位置信校准而非绝对精度标定"
        ),
        "alignment": {
            "types": "相似变换（尺度 + 旋转 + 平移，仅用 IRIS 实测相机中心）",
            "align_frames": refine_report.get("align_frames"),
            "scale_m_per_vggt": refine_report["similarity_vggt_to_iris"][
                "scale_m_per_vggt"
            ],
            "center_rms_m": refine_report.get("align_center_rms_m"),
            "ratio_relative_spread": refine_report.get("align_ratio_relative_spread"),
            "orientation_mean_deg": raw_pose["orientation_mean_deg"],
            "four_station_center_rms_m": raw_pose["center_rms_m"],
            "ba_rejected_reason": (
                f"BA 中心 RMS {ba_pose['center_rms_m']} m、朝向误差 {ba_pose['orientation_mean_deg']}°"
                f"（原始 {raw_pose['orientation_mean_deg']}°），未改善"
            ),
        },
        "filter_stats": filter_info,
        "baseline_old_3view": "data/scenes/iris2-zoneA-metric/cloud_filtered.ply",
        "artifacts": {
            "refined_display_cloud": (scene_dir / "cloud_refined.ply")
            .relative_to(ROOT)
            .as_posix(),
            "refined_metric_cloud": "data/scenes/iris2-zoneA-valve/experiments/cloud_refined_metric.ply",
            "raw_4view_scene": "data/scenes/_valve_vggt_raw",
            "mvs_known_pose_cloud": "data/scenes/iris2-zoneA-valve/experiments/cloud_mvs_known_pose_metric.ply",
        },
        "note": (
            "页面默认巡检底图仍是彩色 LiDAR 实扫；VGGT 图层保留为对照/重建入口，"
            "双视角米制定位记录只在 LiDAR 图层显示标记，VGGT 关键帧记录只在 VGGT 图层显示标记。"
        ),
    }
    manifest["two_view_sample"] = {
        "label": "阀门/红色立柱区域（相邻站点 PANO_CHOP_1018 + PANO_CHOP_1019）",
        "frame_a": frame_a,
        "frame_b": frame_b,
        "station_a": cameras[frame_a]["station"],
        "station_b": cameras[frame_b]["station"],
        "pixel_a": pixel_a,
        "pixel_b": pixel_b,
        "mismatch_frame_a": frame_b,
        "mismatch_frame_b": min(2, len(cameras) - 1),
        "mismatch_pixel_a": pixel_b,
        "mismatch_pixel_b": [300, 300],
        "target_iris_m": TARGET_IRIS_M,
        "source": "按 IRIS 站姿与裁切内参将阀门目标点投影到两幅相邻站裁切图的整数像素，供缓存/开发模式复现同一人工点击。",
    }
    manifest["experiments"] = {
        "report": "reports/vggt_geometry_improvement.md",
        "geometry_comparison": "data/scenes/iris2-zoneA-valve/experiments/geometry_comparison.json",
        "screenshots": {
            "overview": "data/scenes/iris2-zoneA-valve/experiments/comparison_overview.jpg",
            "closeup": "data/scenes/iris2-zoneA-valve/experiments/comparison_closeup.jpg",
        },
        "pose_comparison": "data/scenes/iris2-zoneA-valve/experiments/pose_comparison.json",
        "refine_report": "data/scenes/iris2-zoneA-valve/experiments/refine_vggt_report.json",
        "mvs_report": "data/scenes/iris2-zoneA-valve/experiments/mvs_known_pose_report.json",
    }
    manifest["source"] = (
        "IRIS-v2 LiDAR 实扫（巡检底图）+ IRIS-v2 4 相邻站裁切 VGGT-1B（阀门区域对照/重建入口）"
    )
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("two_view_sample:", manifest["two_view_sample"])
    print("provenance:", manifest["point_cloud_provenance"]["scale_status"])
    print("updated:", manifest_path)


if __name__ == "__main__":
    main()
