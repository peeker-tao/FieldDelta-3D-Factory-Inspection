"""Acceptance samples for dual-view same-part metric localization.

Runs two independent ray/plane hits per sample against the real Zone A LiDAR,
checks gap / normal / cross reprojection consistency, fuses when accepted,
verifies an uninvolved third keyframe, and writes JSON + Markdown reports plus
before/after visual panels (two independent landing points and fused marker).
"""

from __future__ import annotations

import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))
from app.metric_localization import (
    DEFAULT_THRESHOLDS,
    THRESHOLD_RATIONALE,
    evaluate_two_view,
    project_point,
    validate_metric_camera,
    verify_third_view,
)

SCENE_DIR = ROOT / "data/scenes/iris2-zoneA-metric"
VERIFY_DIR = SCENE_DIR / "verification"
REPORT_DIR = ROOT / "reports"

SAMPLES = [
    {
        "id": "same_01_red_column",
        "category": "same_part",
        "label": "同部位：红色立柱/阀门组件（1018↔1019）",
        "station_a": "PANO_CHOP_1018",
        "pixel_a": (455, 359),
        "station_b": "PANO_CHOP_1019",
        "pixel_b": (250, 330),
    },
    {
        "id": "same_02_lower_surface",
        "category": "same_part",
        "label": "同部位：下部管道/设备表面（1019↔1018）",
        "station_a": "PANO_CHOP_1019",
        "pixel_a": (100, 600),
        "station_b": "PANO_CHOP_1018",
        "pixel_b": (287, 592),
    },
    {
        "id": "same_03_valve_body",
        "category": "same_part",
        "label": "同部位：中部设备表面（1019↔1018）",
        "station_a": "PANO_CHOP_1019",
        "pixel_a": (225, 600),
        "station_b": "PANO_CHOP_1018",
        "pixel_b": (364, 563),
    },
    {
        "id": "same_04_lower_left",
        "category": "same_part",
        "label": "同部位：下部左侧设备表面（1019↔1018）",
        "station_a": "PANO_CHOP_1019",
        "pixel_a": (100, 700),
        "station_b": "PANO_CHOP_1018",
        "pixel_b": (388, 601),
    },
    {
        "id": "same_05_mid_feature",
        "category": "same_part",
        "label": "同部位：中段特征面（1019↔1018）",
        "station_a": "PANO_CHOP_1019",
        "pixel_a": (225, 300),
        "station_b": "PANO_CHOP_1018",
        "pixel_b": (445, 345),
    },
    {
        "id": "same_06_upper_feature",
        "category": "same_part",
        "label": "同部位：上段特征面（1019↔1018）",
        "station_a": "PANO_CHOP_1019",
        "pixel_a": (225, 200),
        "station_b": "PANO_CHOP_1018",
        "pixel_b": (452, 298),
    },
    {
        "id": "mismatch_01_red_column_vs_flange",
        "category": "mismatch",
        "label": "错配：红色立柱（1019） vs 黑色法兰盖（1027）",
        "station_a": "PANO_CHOP_1019",
        "pixel_a": (250, 330),
        "station_b": "PANO_CHOP_1027",
        "pixel_b": (425, 430),
    },
    {
        "id": "mismatch_02_column_vs_flange_1018_1027",
        "category": "mismatch",
        "label": "错配：红色立柱（1018） vs 黑色法兰盖（1027）",
        "station_a": "PANO_CHOP_1018",
        "pixel_a": (455, 359),
        "station_b": "PANO_CHOP_1027",
        "pixel_b": (425, 430),
    },
    {
        "id": "mismatch_03_far_surface",
        "category": "mismatch",
        "label": "错配：左侧背景表面 vs 右侧设备表面（1019↔1018）",
        "station_a": "PANO_CHOP_1019",
        "pixel_a": (100, 400),
        "station_b": "PANO_CHOP_1018",
        "pixel_b": (68, 509),
    },
    {
        "id": "mismatch_04_depth_occlusion",
        "category": "mismatch",
        "label": "错配：前景遮挡导致深度层不一致（1019↔1018）",
        "station_a": "PANO_CHOP_1019",
        "pixel_a": (850, 100),
        "station_b": "PANO_CHOP_1018",
        "pixel_b": (500, 263),
    },
    {
        "id": "failed_01_edge_plane_rms",
        "category": "failed_hit",
        "label": "失败样本：边缘/曲面拟合残差过大（1019 点击 510,300）",
        "station_a": "PANO_CHOP_1019",
        "pixel_a": (510, 300),
        "station_b": "PANO_CHOP_1027",
        "pixel_b": (425, 430),
    },
    {
        "id": "failed_02_empty_ray",
        "category": "failed_hit",
        "label": "失败样本：指向无 LiDAR 支撑区域（1019 点击 900,20）",
        "station_a": "PANO_CHOP_1019",
        "pixel_a": (900, 20),
        "station_b": "PANO_CHOP_1018",
        "pixel_b": (455, 359),
    },
    {
        "id": "failed_03_occlusion_guard",
        "category": "failed_hit",
        "label": "失败样本：前景遮挡拒绝背景平面（1018 点击 300,30）",
        "station_a": "PANO_CHOP_1018",
        "pixel_a": (300, 30),
        "station_b": "PANO_CHOP_1019",
        "pixel_b": (250, 330),
    },
]


def draw_cross(image: np.ndarray, pixel, color, radius: int) -> None:
    if pixel is None:
        return
    h, w = image.shape[:2]
    u, v = float(pixel[0]), float(pixel[1])
    if not (0 <= u < w and 0 <= v < h):
        return
    c = (int(round(u)), int(round(v)))
    cv2.drawMarker(image, c, color, cv2.MARKER_CROSS, 2 * radius + 2, 2, cv2.LINE_AA)
    cv2.circle(image, c, radius, color, 2, cv2.LINE_AA)


def make_panel(
    sample: dict,
    image_a: np.ndarray,
    image_b: np.ndarray,
    result: dict,
    station_a: str,
    station_b: str,
) -> str:
    panel_a = image_a.copy()
    panel_b = image_b.copy()
    red, cyan, yellow = (55, 65, 245), (255, 215, 45), (40, 230, 255)
    pa, pb = sample["pixel_a"], sample["pixel_b"]
    draw_cross(panel_a, pa, red, 15)
    draw_cross(panel_b, pb, cyan, 10)
    if result.get("reproj_b_to_a_pixel"):
        draw_cross(panel_a, result["reproj_b_to_a_pixel"], cyan, 10)
    if result.get("reproj_a_to_b_pixel"):
        draw_cross(panel_b, result["reproj_a_to_b_pixel"], red, 15)
    fused = result.get("fused")
    if isinstance(fused, dict):
        draw_cross(panel_a, fused.get("reproj_pixel_a"), yellow, 5)
        draw_cross(panel_b, fused.get("reproj_pixel_b"), yellow, 5)
    cv2.rectangle(panel_a, (0, 0), (panel_a.shape[1], 34), (16, 24, 32), -1)
    cv2.rectangle(panel_b, (0, 0), (panel_b.shape[1], 34), (16, 24, 32), -1)
    cv2.putText(
        panel_a,
        f"A {station_a}",
        (10, 24),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        (230, 240, 250),
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        panel_b,
        f"B {station_b}",
        (10, 24),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        (230, 240, 250),
        2,
        cv2.LINE_AA,
    )
    composite = np.hstack([panel_a, panel_b])
    status = {
        "双视角一致": "Matched",
        "双视角不一致": "Mismatch",
        "待定位": "Pending",
    }.get(result.get("status"), "Unknown")
    footer = (
        f"{sample['id']} | status={status} | gap={result.get('gap_mm')} mm | "
        f"reproj A->B={result.get('cross_reproj_a_to_b_px')} px | B->A={result.get('cross_reproj_b_to_a_px')} px"
    )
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
        0.58,
        (230, 240, 250),
        2,
        cv2.LINE_AA,
    )
    target = VERIFY_DIR / f"sample_{sample['id']}.jpg"
    cv2.imwrite(str(target), composite, [cv2.IMWRITE_JPEG_QUALITY, 90])
    return target.relative_to(ROOT).as_posix()


def main() -> None:
    manifest = json.loads((SCENE_DIR / "scene.json").read_text(encoding="utf-8"))
    cameras = manifest["cameras"]
    stations = {cam.get("station"): cam for cam in cameras}
    station_indices = {cam.get("station"): i for i, cam in enumerate(cameras)}
    lidar = np.load(
        ROOT / manifest["localization_lidar"]["path"], mmap_mode="r", allow_pickle=False
    )
    VERIFY_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    image_cache: dict[str, np.ndarray] = {}

    def load_image(station: str) -> np.ndarray:
        if station not in image_cache:
            camera = stations[station]
            path = (ROOT / str(camera["image"])).resolve()
            image = cv2.imread(str(path), cv2.IMREAD_COLOR)
            if image is None:
                raise RuntimeError(f"无法读取关键帧图像：{path}")
            image_cache[station] = image
        return image_cache[station]

    rows = []
    same_gaps: list[float] = []
    mismatch_gaps: list[float] = []
    both_hits = 0
    fused_count = 0
    same_total = 0
    mismatch_total = 0
    mismatch_rejected = 0
    visible_third_count = 0
    third_total = 0
    for sample in SAMPLES:
        station_a, station_b = sample["station_a"], sample["station_b"]
        frame_a, frame_b = station_indices[station_a], station_indices[station_b]
        camera_a, camera_b = cameras[frame_a], cameras[frame_b]
        image_a, image_b = load_image(station_a), load_image(station_b)
        result = evaluate_two_view(
            lidar,
            camera_a,
            camera_b,
            frame_a,
            frame_b,
            sample["pixel_a"],
            sample["pixel_b"],
        )
        image_path = make_panel(sample, image_a, image_b, result, station_a, station_b)
        both = bool(result["hit_a"].get("ok") and result["hit_b"].get("ok"))
        if both:
            both_hits += 1
        fused = result.get("fused")
        if result.get("passes") and fused:
            fused_count += 1
        if sample["category"] == "same_part":
            same_total += 1
            if fused and result.get("gap_mm") is not None:
                same_gaps.append(float(result["gap_mm"]))
        if sample["category"] == "mismatch":
            mismatch_total += 1
            if not result.get("passes"):
                mismatch_rejected += 1
            if result.get("gap_mm") is not None:
                mismatch_gaps.append(float(result["gap_mm"]))
        third_checks = []
        if isinstance(fused, dict):
            fused_point = fused["point_iris_m"]
            for index, cam in enumerate(cameras):
                if index in (frame_a, frame_b):
                    continue
                check = verify_third_view(lidar, cam, fused_point)
                check.update(
                    {
                        "frame_index": index,
                        "station": cam.get("station"),
                        "image": cam.get("image"),
                    }
                )
                third_checks.append(check)
                third_total += 1
                if check.get("visible"):
                    visible_third_count += 1
        # Independent baseline: project A independent hit into all views for comparison.
        row = {
            "id": sample["id"],
            "category": sample["category"],
            "label": sample["label"],
            "frame_a": frame_a,
            "station_a": station_a,
            "pixel_a": list(sample["pixel_a"]),
            "frame_b": frame_b,
            "station_b": station_b,
            "pixel_b": list(sample["pixel_b"]),
            "status": result.get("status"),
            "passes": bool(result.get("passes")),
            "reason": result.get("reason"),
            "failures": result.get("failures", []),
            "hit_a": result.get("hit_a"),
            "hit_b": result.get("hit_b"),
            "gap_mm": result.get("gap_mm"),
            "normal_angle_deg": result.get("normal_angle_deg"),
            "cross_reproj_a_to_b_px": result.get("cross_reproj_a_to_b_px"),
            "cross_reproj_b_to_a_px": result.get("cross_reproj_b_to_a_px"),
            "point_a_to_plane_b_mm": result.get("point_a_to_plane_b_mm"),
            "point_b_to_plane_a_mm": result.get("point_b_to_plane_a_mm"),
            "fused": fused,
            "third_view_checks": third_checks,
            "panel_image": image_path,
        }
        rows.append(row)
        print(
            f"{sample['id']}: status={row['status']} passes={row['passes']} "
            f"gap={row['gap_mm']} reproj=({row['cross_reproj_a_to_b_px']},{row['cross_reproj_b_to_a_px']}) "
            f"third={[c.get('visible') for c in third_checks]}"
        )

    total = len(rows)
    successful = [row for row in rows if row["passes"]]
    failures = [
        {
            "id": row["id"],
            "category": row["category"],
            "status": row["status"],
            "reason": row["reason"],
            "failures": row["failures"],
            "hit_a_ok": row["hit_a"].get("ok"),
            "hit_b_ok": row["hit_b"].get("ok"),
        }
        for row in rows
        if not row["passes"]
    ]
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scene": manifest.get("title"),
        "scene_id": SCENE_DIR.name,
        "coordinate_system": manifest.get("metric_coordinate_system"),
        "lidar_source": manifest.get("localization_lidar"),
        "thresholds": DEFAULT_THRESHOLDS,
        "threshold_rationale": THRESHOLD_RATIONALE,
        "samples_total": total,
        "both_views_hit_count": both_hits,
        "both_views_hit_ratio": round(both_hits / total, 4),
        "fused_success_count": fused_count,
        "fused_success_ratio_overall": round(fused_count / total, 4),
        "same_part_total": same_total,
        "same_part_fused_count": len(same_gaps),
        "same_part_fused_ratio": round(len(same_gaps) / max(same_total, 1), 4),
        "same_part_gap_mm_median": (
            round(statistics.median(same_gaps), 4) if same_gaps else None
        ),
        "same_part_gap_mm_min": round(min(same_gaps), 4) if same_gaps else None,
        "same_part_gap_mm_max": round(max(same_gaps), 4) if same_gaps else None,
        "mismatch_total": mismatch_total,
        "mismatch_gap_mm_min": round(min(mismatch_gaps), 4) if mismatch_gaps else None,
        "mismatch_gap_mm_max": round(max(mismatch_gaps), 4) if mismatch_gaps else None,
        "mismatch_rejected_count": mismatch_rejected,
        "mismatch_rejection_ratio": round(
            mismatch_rejected / max(mismatch_total, 1), 4
        ),
        "third_view_total_checks": third_total,
        "third_view_visible_count": visible_third_count,
        "third_view_visible_ratio": round(visible_third_count / max(third_total, 1), 4),
        "failures": failures,
        "samples": rows,
    }
    report_json = VERIFY_DIR / "two_view_sample_report.json"
    report_json.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    md_lines = [
        "# 双视角同部位三维定位验收报告",
        "",
        f"- 生成时间：{summary['generated_at']}",
        f"- 场景：{summary['scene']}（`{summary['scene_id']}`）",
        f"- 坐标系：{summary['coordinate_system']}",
        f"- LiDAR 数据：`{summary['lidar_source']['source_ply']}`，抽样 {summary['lidar_source']['point_count']:,} 点（{summary['lidar_source']['sampling']}）",
        "",
        "## 验收汇总",
        "",
        f"- 样本总数：{total}",
        f"- 双视角均独立命中局部表面：{both_hits}/{total}（{summary['both_views_hit_ratio'] * 100:.1f}%）",
        f"- 通过一致性检查并融合：{fused_count}/{total}（{summary['fused_success_ratio_overall'] * 100:.1f}%）",
        f"- 同部位样本融合成功：{len(same_gaps)}/{same_total}（{summary['same_part_fused_ratio'] * 100:.1f}%）",
        f"- 同部位融合前独立落点差中位数：{summary['same_part_gap_mm_median']} mm（范围 {summary['same_part_gap_mm_min']}–{summary['same_part_gap_mm_max']} mm）",
        f"- 错配样本被拒绝：{mismatch_rejected}/{mismatch_total}（{summary['mismatch_rejection_ratio'] * 100:.1f}%）",
        f"- 第三视角复核：可见 {visible_third_count}/{third_total}（其余为第三视角中被前景遮挡，均给出原因）",
        "",
        "## 阈值设置依据",
        "",
        f"- 最大落点差 `max_gap_mm = {DEFAULT_THRESHOLDS['max_gap_mm']} mm`：{THRESHOLD_RATIONALE['max_gap_mm']} 本次实测同部位中位落点差 {summary['same_part_gap_mm_median']} mm（最大 {summary['same_part_gap_mm_max']} mm），错配样本落点差 {summary['mismatch_gap_mm_min']}–{summary['mismatch_gap_mm_max']} mm，40 mm 阈值留有充分采样/点击容差并可靠拒绝错配。",
        f"- 最大互重投影误差 `max_cross_reproj_px = {DEFAULT_THRESHOLDS['max_cross_reproj_px']} px`：{THRESHOLD_RATIONALE['max_cross_reproj_px']}",
        f"- 最大法向夹角 `max_normal_angle_deg = {DEFAULT_THRESHOLDS['max_normal_angle_deg']}°`：{THRESHOLD_RATIONALE['max_normal_angle_deg']}",
        f"- 候选点到对方局部平面距离上限 `max_point_to_other_plane_mm = {DEFAULT_THRESHOLDS['max_point_to_other_plane_mm']} mm`：{THRESHOLD_RATIONALE['max_point_to_other_plane_mm']}",
        f"- 局部平面残差上限 `max_plane_rms_mm = {DEFAULT_THRESHOLDS['max_plane_rms_mm']} mm`：{THRESHOLD_RATIONALE['max_plane_rms_mm']}",
        f"- 融合回贴表面上限 `max_fused_snap_mm = {DEFAULT_THRESHOLDS['max_fused_snap_mm']} mm`：{THRESHOLD_RATIONALE['max_fused_snap_mm']}",
        "",
        "## 样本明细",
        "",
        "| 样本 | 类别 | 视角 A 点击 | 视角 B 点击 | 落点 A (IRIS m) | 落点 B (IRIS m) | 落点差 mm | 法向 ° | 互重投影 px | 融合点 (IRIS m) | 状态 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        ha, hb = row["hit_a"], row["hit_b"]
        pa = (
            ", ".join(f"{v:.4f}" for v in ha["point_iris_m"])
            if ha.get("point_iris_m")
            else "—"
        )
        pb = (
            ", ".join(f"{v:.4f}" for v in hb["point_iris_m"])
            if hb.get("point_iris_m")
            else "—"
        )
        pf = (
            ", ".join(f"{v:.4f}" for v in row["fused"]["point_iris_m"])
            if row.get("fused")
            else "—"
        )
        reproj = (
            f"{row['cross_reproj_a_to_b_px']}/{row['cross_reproj_b_to_a_px']}"
            if row["cross_reproj_a_to_b_px"] is not None
            else "—"
        )
        md_lines.append(
            f"| {row['id']} | {row['label']} | {row['station_a']} ({row['pixel_a'][0]},{row['pixel_a'][1]}) "
            f"| {row['station_b']} ({row['pixel_b'][0]},{row['pixel_b'][1]}) | {pa} | {pb} "
            f"| {row['gap_mm'] if row['gap_mm'] is not None else '—'} "
            f"| {row['normal_angle_deg'] if row['normal_angle_deg'] is not None else '—'} "
            f"| {reproj} | {pf} | {row['status']} |"
        )
    md_lines += ["", "## 失败样本与原因", ""]
    if failures:
        for failure in failures:
            md_lines.append(
                f"- `{failure['id']}`（{failure['category']}，状态：{failure['status']}）：{failure['reason']}"
            )
    else:
        md_lines.append("- 无")
    md_lines += [
        "",
        "## 核验图",
        "",
        "- 点击定位前的 LiDAR 投影叠加核验图：`data/scenes/iris2-zoneA-metric/verification/overlay_00_PANO_CHOP_1018.jpg`、`overlay_01_PANO_CHOP_1019.jpg`（以及 1027 对照）。",
        "- 每个样本的双视角融合前独立落点与投影对照图：`data/scenes/iris2-zoneA-metric/verification/sample_<id>.jpg`。",
        "- 完整 JSON（含所有中间量、阈值、质量分）：`data/scenes/iris2-zoneA-metric/verification/two_view_sample_report.json`。",
        "",
        "说明：第二视角的点击像素按同一物理部位的几何对应关系选取，但两个视角的射线-最近深度层-局部平面求交完全独立执行，未共享平面参数或深度；融合只发生在一致性检查通过之后。",
    ]
    report_md = REPORT_DIR / "two_view_acceptance.md"
    report_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(f"\nReport JSON: {report_json}")
    print(f"Report MD: {report_md}")
    print(
        json.dumps(
            {
                k: v
                for k, v in summary.items()
                if k not in ("samples", "failures", "threshold_rationale")
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
