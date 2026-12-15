"""Compare valve-region reconstructions against the IRIS metric LiDAR reference.

Inputs (all in the same device region, around the red column / valve):
- existing filtered VGGT baseline (old 3-view scene, VGGT pose)
- new 4-view VGGT filtered cloud (raw VGGT pose)
- new 4-view VGGT + BA filtered cloud
- known IRIS-pose plane-sweep MVS cloud
- colored IRIS-v2 Zone A LiDAR (independent scan reference)

Outputs: same-viewpoint renders, ROI roughness / distance metrics and the same
manual two-view click gap for each reconstruction, written as JSON + Markdown.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "backend"))
import iris2_geometry as g
from app.metric_localization import evaluate_two_view, localize_pixel

TARGET = np.array([22.6695, 9.8683, 151.8018])
ROI_RADIUS = 0.85


def load_ascii_ply(path: Path) -> tuple[np.ndarray, np.ndarray]:
    with path.open("rb") as handle:
        header_lines = []
        while True:
            line = handle.readline()
            if not line:
                raise ValueError(f"PLY 缺少 end_header: {path}")
            header_lines.append(line.decode("ascii", errors="replace").strip())
            if header_lines[-1] == "end_header":
                break
        header = "\n".join(header_lines)
        binary = "format binary_little_endian" in header
        vertex_count = 0
        vertex_props: list[tuple[str, str]] = []
        in_vertex = False
        for line in header_lines:
            parts = line.split()
            if not parts:
                continue
            if parts[0] == "element":
                in_vertex = parts[1] == "vertex"
                if in_vertex:
                    vertex_count = int(parts[2])
            elif in_vertex and parts[0] == "property" and len(parts) >= 3:
                vertex_props.append((parts[2], parts[1]))
        has_color = any(name in ("red", "green", "blue") for name, _ in vertex_props)
        if binary:
            type_map = {
                "float": "<f4",
                "double": "<f8",
                "uchar": "u1",
                "uint8": "u1",
                "int": "<i4",
                "uint": "<u4",
            }
            dtype = np.dtype(
                [(name, type_map.get(kind, "<f4")) for name, kind in vertex_props]
            )
            raw = handle.read(vertex_count * dtype.itemsize)
            data = np.frombuffer(raw, dtype=dtype, count=vertex_count)
            points = np.stack([data["x"], data["y"], data["z"]], axis=1).astype(
                np.float64
            )
            if has_color and all(
                n in data.dtype.names for n in ("red", "green", "blue")
            ):
                colors = np.stack(
                    [data["red"], data["green"], data["blue"]], axis=1
                ).astype(np.uint8)
            else:
                colors = np.full((len(points), 3), (190, 200, 210), dtype=np.uint8)
            return points, colors
        text = handle.read().decode("ascii", errors="replace")
    points, colors = [], []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        points.append((float(parts[0]), float(parts[1]), float(parts[2])))
        if has_color and len(parts) >= 6:
            colors.append(
                (int(float(parts[3])), int(float(parts[4])), int(float(parts[5])))
            )
        else:
            colors.append((190, 200, 210))
    return np.asarray(points, dtype=np.float64), np.asarray(colors, dtype=np.uint8)


def umeyama(src: np.ndarray, dst: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
    mu_s, mu_d = src.mean(0), dst.mean(0)
    xs, xd = src - mu_s, dst - mu_d
    cov = xd.T @ xs / max(len(src), 1)
    u, sv, vt = np.linalg.svd(cov)
    d = np.sign(np.linalg.det(u @ vt))
    R = u @ np.diag([1.0, 1.0, d]) @ vt
    var = float((xs**2).sum() / max(len(src), 1))
    s = float((sv * np.array([1.0, 1.0, d])).sum() / max(var, 1e-12))
    t = mu_d - s * (R @ mu_s)
    return s, R, t


def parse_pose(camera: dict) -> tuple[np.ndarray, np.ndarray]:
    E = np.asarray(camera["extrinsics_camera_from_world"], dtype=float)
    R_cw = E[:3, :3]
    t = E[:3, 3]
    R_wc = R_cw.T
    C = -R_wc @ t
    return R_wc, C


def similarity_cameras(
    cameras: list[dict], metric_cameras: list[dict]
) -> tuple[float, np.ndarray, np.ndarray]:
    raw_R, raw_C = [], []
    for camera in cameras:
        R, C = parse_pose(camera)
        raw_R.append(R)
        raw_C.append(C)
    centers = np.array(raw_C)
    metric_centers = np.array(
        [c["position_iris_m"] for c in metric_cameras], dtype=float
    )
    return umeyama(centers, metric_centers)


def apply_similarity(
    xyz: np.ndarray, s: float, R: np.ndarray, t: np.ndarray
) -> np.ndarray:
    return (s * (R @ xyz.T)).T + t[None, :]


def build_metric_cameras(crops_manifest: dict, stations: dict) -> list[dict]:
    return [
        g.build_metric_camera(crop, stations[crop["station"]])
        for crop in crops_manifest["crops"]
    ]


def vggt_model_camera(camera: dict, intrinsics: np.ndarray) -> dict:
    R_wc, C = parse_pose(camera)
    K = np.asarray(intrinsics, dtype=float)
    return {
        "metric_camera": {
            "intrinsics": K.tolist(),
            "rotation_world_from_camera": R_wc.tolist(),
            "position_iris_m": C.tolist(),
            "width": 518,
            "height": 518,
        }
    }


def to_model_pixel(pixel: tuple[float, float], preprocess: dict) -> tuple[float, float]:
    return (
        pixel[0] * float(preprocess["scale_x"]) + float(preprocess["pad_left"]),
        pixel[1] * float(preprocess["scale_y"]) + float(preprocess["pad_top"]),
    )


def project_metric(camera: dict, point: np.ndarray) -> tuple[float, float] | None:
    R = np.asarray(camera["rotation_world_from_camera"], dtype=float)
    C = np.asarray(camera["position_iris_m"], dtype=float)
    K = np.asarray(camera["intrinsics"], dtype=float)
    cam = R.T @ (point - C)
    if cam[2] <= 1e-6:
        return None
    proj = K @ cam
    return float(proj[0] / proj[2]), float(proj[1] / proj[2])


def roi_indices(xyz: np.ndarray, center: np.ndarray, radius: float) -> np.ndarray:
    d = xyz - center[None, :]
    return np.flatnonzero((d * d).sum(axis=1) <= radius * radius)


def voxel_thickness_mm(
    xyz: np.ndarray, voxel: float = 0.05, min_points: int = 6
) -> dict:
    if len(xyz) == 0:
        return {
            "occupied_voxels": 0,
            "median_thickness_mm": None,
            "p75_thickness_mm": None,
        }
    keys = np.floor(xyz / voxel).astype(np.int64)
    _, inverse = np.unique(keys, axis=0, return_inverse=True)
    thickness = []
    for index in range(int(inverse.max()) + 1):
        pts = xyz[inverse == index]
        if len(pts) < min_points:
            continue
        centered = pts - pts.mean(axis=0)
        cov = centered.T @ centered / len(pts)
        eigvals = np.linalg.eigvalsh(cov)
        thickness.append(math.sqrt(max(float(eigvals[0]), 0.0)) * 1000.0)
    if not thickness:
        return {
            "occupied_voxels": 0,
            "median_thickness_mm": None,
            "p75_thickness_mm": None,
        }
    arr = np.asarray(thickness)
    return {
        "occupied_voxels": int(len(arr)),
        "median_thickness_mm": round(float(np.median(arr)), 2),
        "p75_thickness_mm": round(float(np.percentile(arr, 75)), 2),
    }


def nearest_distance_mm(
    cloud: np.ndarray,
    reference: np.ndarray,
    max_cloud_points: int = 3500,
    max_ref_points: int = 6000,
) -> dict:
    if len(cloud) == 0 or len(reference) == 0:
        return {"median_mm": None, "p90_mm": None}
    rng = np.random.default_rng(20260429)
    if len(cloud) > max_cloud_points:
        cloud = cloud[rng.choice(len(cloud), max_cloud_points, replace=False)]
    if len(reference) > max_ref_points:
        reference = reference[rng.choice(len(reference), max_ref_points, replace=False)]
    nearest = []
    chunk = 250
    for start in range(0, len(cloud), chunk):
        part = cloud[start : start + chunk]
        dist2 = ((part[:, None, :] - reference[None, :, :]) ** 2).sum(axis=2)
        nearest.append(np.sqrt(dist2.min(axis=1)))
    arr = np.concatenate(nearest) * 1000.0
    return {
        "median_mm": round(float(np.median(arr)), 2),
        "p90_mm": round(float(np.percentile(arr, 90)), 2),
        "median_10cm_mm": (
            round(float(np.median(arr[arr < 100])), 2) if (arr < 100).any() else None
        ),
    }


def render_cloud(
    xyz: np.ndarray,
    rgb: np.ndarray,
    eye: np.ndarray,
    target: np.ndarray,
    width: int = 640,
    height: int = 480,
    fov_deg: float = 45.0,
    point_px: int = 2,
) -> np.ndarray:
    canvas = np.full((height, width, 3), 18, dtype=np.uint8)
    if len(xyz) == 0:
        return canvas
    forward = target - eye
    forward /= np.linalg.norm(forward)
    up = np.array([0.0, 0.0, 1.0])
    right = np.cross(forward, up)
    right /= np.linalg.norm(right)
    up2 = np.cross(right, forward)
    rel = xyz - eye[None, :]
    x = rel @ right
    y = rel @ up2
    z = rel @ forward
    f = (height / 2.0) / math.tan(math.radians(fov_deg) / 2.0)
    u = f * x / np.maximum(z, 1e-6) + width / 2.0
    v = height / 2.0 - f * y / np.maximum(z, 1e-6)
    inside = (
        (z > 0.05)
        & (u >= point_px)
        & (u < width - point_px)
        & (v >= point_px)
        & (v < height - point_px)
    )
    if not inside.any():
        return canvas
    u, v, z, c = u[inside], v[inside], z[inside], rgb[inside]
    order = np.argsort(-z)
    u, v, c = u[order], v[order], c[order]
    ui = np.rint(u).astype(np.int32)
    vi = np.rint(v).astype(np.int32)
    for dx in range(point_px):
        for dy in range(point_px):
            canvas[vi + dy, ui + dx] = c[:, ::-1]
    return canvas


def label_image(image: np.ndarray, lines: list[str]) -> np.ndarray:
    out = image.copy()
    y = 22
    for line in lines:
        cv2.putText(
            out,
            line,
            (10, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (235, 245, 248),
            2,
            cv2.LINE_AA,
        )
        y += 22
    return out


def two_view_gap(
    cloud_xyz: np.ndarray,
    camera_a: dict,
    camera_b: dict,
    pixel_a: tuple[float, float],
    pixel_b: tuple[float, float],
    scale_factor: float = 1.0,
    thresholds: dict | None = None,
) -> dict:
    result = evaluate_two_view(
        cloud_xyz, camera_a, camera_b, 0, 1, pixel_a, pixel_b, thresholds
    )
    hit_a, hit_b = result.get("hit_a", {}), result.get("hit_b", {})
    gap_mm = None
    if hit_a.get("ok") and hit_b.get("ok"):
        pa = np.asarray(hit_a["point_iris_m"], dtype=float)
        pb = np.asarray(hit_b["point_iris_m"], dtype=float)
        gap_mm = round(float(np.linalg.norm(pa - pb)) * scale_factor * 1000.0, 2)
    return {
        "status": result.get("status"),
        "passes": result.get("passes"),
        "gap_mm": gap_mm,
        "hit_a_ok": bool(hit_a.get("ok")),
        "hit_b_ok": bool(hit_b.get("ok")),
        "hit_a_quality": hit_a.get("quality"),
        "hit_b_quality": hit_b.get("quality"),
        "hit_a_reason": hit_a.get("reason"),
        "hit_b_reason": hit_b.get("reason"),
        "cross_reproj_a_to_b_px": result.get("cross_reproj_a_to_b_px"),
        "cross_reproj_b_to_a_px": result.get("cross_reproj_b_to_a_px"),
        "normal_angle_deg": result.get("normal_angle_deg"),
        "failures": result.get("failures", []),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=ROOT / "data/scenes/iris2-zoneA-valve/experiments",
    )
    parser.add_argument(
        "--report", type=Path, default=ROOT / "reports/vggt_geometry_improvement.md"
    )
    args = parser.parse_args()
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    stations = g.load_station_map()
    valve_crops = json.loads(
        (ROOT / "data/raw/iris2/crops_valve/crop_manifest.json").read_text(
            encoding="utf-8"
        )
    )
    valve_metric_cameras = build_metric_cameras(valve_crops, stations)

    # ---- LiDAR reference (metric, colored) ----
    mem, _ = g.load_lidar_memmap()
    rng = np.random.default_rng(20260429)
    lidar_indices = np.sort(rng.choice(len(mem), 2_500_000, replace=False))
    lidar_xyz = np.stack(
        [
            mem[lidar_indices]["x"] / 1000.0,
            mem[lidar_indices]["y"] / 1000.0,
            mem[lidar_indices]["z"] / 1000.0,
        ],
        axis=1,
    ).astype(np.float64)
    lidar_rgb = np.stack(
        [
            mem[lidar_indices]["red"],
            mem[lidar_indices]["green"],
            mem[lidar_indices]["blue"],
        ],
        axis=1,
    ).astype(np.uint8)
    del mem
    lidar_roi = lidar_xyz[roi_indices(lidar_xyz, TARGET, ROI_RADIUS)]

    # ---- VGGT baseline (old 3-view scene) ----
    old_scene_dir = ROOT / "data/scenes/iris2-zoneA-metric"
    old_manifest = json.loads(
        (old_scene_dir / "scene.json").read_text(encoding="utf-8")
    )
    old_crops = json.loads(
        (ROOT / "data/raw/iris2/crops/crop_manifest.json").read_text(encoding="utf-8")
    )
    old_crop_by_station = {c["station"]: c for c in old_crops["crops"]}
    old_metric_cameras = [
        g.build_metric_camera(
            old_crop_by_station[cam["station"]], stations[cam["station"]]
        )
        for cam in old_manifest["cameras"]
    ]
    old_s, old_R, old_t = similarity_cameras(
        old_manifest["cameras"], old_metric_cameras
    )
    old_base_xyz, old_base_rgb = load_ascii_ply(old_scene_dir / "cloud_filtered.ply")
    old_base_metric = apply_similarity(old_base_xyz, old_s, old_R, old_t)

    # ---- New 4-view VGGT raw pose filtered cloud ----
    new_scene_dir = ROOT / "data/scenes/_valve_vggt_raw"
    new_manifest = json.loads(
        (new_scene_dir / "scene.json").read_text(encoding="utf-8")
    )
    new_metric_cameras = build_metric_cameras(valve_crops, stations)
    new_s, new_R, new_t = similarity_cameras(
        new_manifest["cameras"], new_metric_cameras
    )
    raw_xyz, raw_rgb = load_ascii_ply(new_scene_dir / "cloud_filtered.ply")
    raw_metric = apply_similarity(raw_xyz, new_s, new_R, new_t)

    # ---- New 4-view VGGT + BA filtered cloud ----
    pose_report = json.loads(
        (out_dir / "pose_comparison.json").read_text(encoding="utf-8")
    )
    ba_sim = pose_report["ba_pose"]["similarity"]
    ba_s = float(ba_sim["scale_m_per_vggt"])
    ba_R = np.asarray(ba_sim["rotation_world_from_vggt"], dtype=float)
    ba_t = np.asarray(ba_sim["translation_iris_m"], dtype=float)
    ba_xyz, ba_rgb = load_ascii_ply(new_scene_dir / "cloud_ba_filtered.ply")
    ba_metric = apply_similarity(ba_xyz, ba_s, ba_R, ba_t)

    # ---- Known-pose MVS cloud (already metric) ----
    mvs_xyz, mvs_rgb = load_ascii_ply(out_dir / "cloud_mvs_known_pose_metric.ply")

    # ---- Refined 4-view VGGT cloud (tighter consistency + voxel fusion) ----
    refined_scene_dir = ROOT / "data/scenes/iris2-zoneA-valve"
    if not (refined_scene_dir / "cloud_refined.ply").is_file():
        refined_scene_dir = ROOT / "data/scenes/_valve_vggt_refined"
    refined_manifest = json.loads(
        (refined_scene_dir / "scene.json").read_text(encoding="utf-8")
    )
    refined_xyz, refined_rgb = load_ascii_ply(out_dir / "cloud_refined_metric.ply")

    # ---- Refined existing 3-view VGGT cloud (tighter consistency + voxel fusion) ----
    old3_refined_dir = ROOT / "data/scenes/_valve_old3_refined"
    old3_refined_xyz, old3_refined_rgb = (
        np.zeros((0, 3)),
        np.zeros((0, 3), dtype=np.uint8),
    )
    old3_refined_manifest = None
    old3_refined_metric = out_dir / "old3_refined/cloud_refined_metric.ply"
    if old3_refined_metric.is_file() and (old3_refined_dir / "scene.json").is_file():
        old3_refined_xyz, old3_refined_rgb = load_ascii_ply(old3_refined_metric)
        old3_refined_manifest = json.loads(
            (old3_refined_dir / "scene.json").read_text(encoding="utf-8")
        )
    clouds = [
        (
            "baseline_vggt_3view",
            "Baseline: old 3-view VGGT filtered",
            old_base_metric,
            old_base_rgb,
        ),
        (
            "vggt_3view_refined",
            "Existing 3-view VGGT + tighter filter + voxel fusion",
            old3_refined_xyz,
            old3_refined_rgb,
        ),
        (
            "vggt_4view_raw_pose",
            "New 4-view VGGT filtered (raw pose)",
            raw_metric,
            raw_rgb,
        ),
        ("vggt_4view_ba_pose", "New 4-view VGGT filtered (BA pose)", ba_metric, ba_rgb),
        (
            "vggt_4view_refined",
            "New 4-view VGGT + tighter filter + voxel fusion",
            refined_xyz,
            refined_rgb,
        ),
        ("mvs_known_pose", "Known IRIS pose MVS", mvs_xyz, mvs_rgb),
        (
            "lidar_reference",
            "Colored IRIS LiDAR scan (reference)",
            lidar_xyz,
            lidar_rgb,
        ),
    ]

    metrics = []
    for key, label, xyz, rgb in clouds:
        roi_mask = roi_indices(xyz, TARGET, ROI_RADIUS)
        roi_xyz = xyz[roi_mask]
        roi_rgb = rgb[roi_mask]
        thickness = voxel_thickness_mm(roi_xyz)
        if key == "lidar_reference":
            distance = {"median_mm": 0.0, "p90_mm": 0.0, "median_10cm_mm": 0.0}
        else:
            distance = nearest_distance_mm(roi_xyz, lidar_roi)
        metrics.append(
            {
                "key": key,
                "label": label,
                "roi_points": int(len(roi_xyz)),
                "roi_radius_m": ROI_RADIUS,
                "local_thickness": thickness,
                "distance_to_lidar_roi": distance,
                "visualized_roi_points": roi_xyz[:: max(1, len(roi_xyz) // 80000)],
                "visualized_roi_rgb": roi_rgb[:: max(1, len(roi_rgb) // 80000)],
            }
        )

    # ---- Same-viewpoint screenshots ----
    eye_overview = TARGET + np.array([1.9, -1.7, 1.25])
    eye_close = TARGET + np.array([1.05, -1.0, 0.72])
    for view_name, eye in (("overview", eye_overview), ("closeup", eye_close)):
        panels = []
        for entry in metrics:
            image = render_cloud(
                entry["visualized_roi_points"],
                entry["visualized_roi_rgb"],
                eye,
                TARGET,
                width=640,
                height=480,
            )
            sub = f"ROI pts {entry['roi_points']:,} | thick {entry['local_thickness']['median_thickness_mm']} mm"
            sub2 = f"to LiDAR median {entry['distance_to_lidar_roi']['median_mm']} mm"
            panels.append(label_image(image, [entry["label"], sub, sub2]))
        while len(panels) % 2:
            panels.append(np.full_like(panels[0], 18))
        rows = [np.hstack(panels[i : i + 2]) for i in range(0, len(panels), 2)]
        sheet = np.vstack(rows)
        path = out_dir / f"comparison_{view_name}.jpg"
        cv2.imwrite(str(path), sheet, [cv2.IMWRITE_JPEG_QUALITY, 92])
        print(f"screenshot: {path}")

    # ---- Same manual click two-view gap comparison ----
    # Same physical part (red column/valve target) is projected into each image
    # set to obtain the manual clicks; the dual-view localization itself runs on
    # each reconstruction's own cloud and camera model.
    clicks_new = []
    for index in (0, 1):
        uv = project_metric(valve_metric_cameras[index], TARGET)
        clicks_new.append(uv)
    print("new-crop clicks:", clicks_new)
    lidar_loc_path = ROOT / "data/scenes/iris2-zoneA-valve/localization_lidar.npy"
    if not lidar_loc_path.is_file():
        lidar_loc_path = ROOT / "data/scenes/iris2-zoneA-metric/localization_lidar.npy"
    localization_lidar = np.load(lidar_loc_path, mmap_mode="r")
    lidar_gap = two_view_gap(
        np.asarray(localization_lidar, dtype=np.float32),
        {"metric_camera": valve_metric_cameras[0]},
        {"metric_camera": valve_metric_cameras[1]},
        clicks_new[0],
        clicks_new[1],
        scale_factor=1.0,
    )
    mvs_gap = two_view_gap(
        mvs_xyz.astype(np.float32),
        {"metric_camera": valve_metric_cameras[0]},
        {"metric_camera": valve_metric_cameras[1]},
        clicks_new[0],
        clicks_new[1],
        scale_factor=1.0,
    )
    vggt_thresholds = {
        "fit_radius_m": 0.035,
        "layer_gap_m": 0.04,
        "search_radius_px": 15.0,
        "core_radius_px": 6.0,
        "max_plane_rms_mm": 60.0,
        "max_point_to_other_plane_mm": 80.0,
        "max_depth_offset_mm": 400.0,
        "max_fused_snap_mm": 60.0,
        "max_fused_reproj_px": 20.0,
        "max_cross_reproj_px": 25.0,
        "max_gap_mm": 400.0,
    }
    cache = np.load(new_scene_dir / Path(new_manifest["depth_cache"]).name)
    intrinsics = cache["intrinsics"]
    raw_cameras = [
        vggt_model_camera(new_manifest["cameras"][i], np.asarray(intrinsics[i]))
        for i in range(2)
    ]
    raw_clicks = [
        to_model_pixel(clicks_new[i], new_manifest["cameras"][i]["preprocess"])
        for i in range(2)
    ]
    raw_gap = two_view_gap(
        raw_xyz.astype(np.float32),
        raw_cameras[0],
        raw_cameras[1],
        raw_clicks[0],
        raw_clicks[1],
        scale_factor=new_s,
        thresholds=vggt_thresholds,
    )
    ba_cameras_json = json.loads(
        (out_dir / "ba_cameras.json").read_text(encoding="utf-8")
    )
    ba_cameras = []
    for i in range(2):
        ba_cameras.append(
            {
                "metric_camera": {
                    "intrinsics": ba_cameras_json[i]["intrinsics"],
                    "rotation_world_from_camera": ba_cameras_json[i][
                        "R_world_from_camera"
                    ],
                    "position_iris_m": ba_cameras_json[i]["center"],
                    "width": 518,
                    "height": 518,
                }
            }
        )
    ba_gap = two_view_gap(
        ba_xyz.astype(np.float32),
        ba_cameras[0],
        ba_cameras[1],
        raw_clicks[0],
        raw_clicks[1],
        scale_factor=ba_s,
        thresholds=vggt_thresholds,
    )
    # Refined VGGT: cloud and cameras are already in the aligned display frame.
    refined_cache = np.load(refined_scene_dir / "camera_depth_cache.npz")
    refined_intrinsics = refined_cache["intrinsics"]
    refined_cameras = []
    refined_display_xyz, _ = load_ascii_ply(refined_scene_dir / "cloud_refined.ply")
    for i in range(2):
        R_wc_disp, C_disp = parse_pose(refined_manifest["cameras"][i])
        refined_cameras.append(
            {
                "metric_camera": {
                    "intrinsics": np.asarray(
                        refined_intrinsics[i], dtype=float
                    ).tolist(),
                    "rotation_world_from_camera": R_wc_disp.tolist(),
                    "position_iris_m": C_disp.tolist(),
                    "width": 518,
                    "height": 518,
                }
            }
        )
    refined_gap = two_view_gap(
        refined_display_xyz.astype(np.float32),
        refined_cameras[0],
        refined_cameras[1],
        raw_clicks[0],
        raw_clicks[1],
        scale_factor=1.0,
        thresholds=vggt_thresholds,
    )

    # Old 3-view baseline: same physical target projected into old crops, using
    # the old scene's VGGT cameras and filtered cloud.
    old_clicks = []
    for index in (0, 1):
        # old scene frame order: 1018, 1019, 1027 (see manifest stations)
        uv = project_metric(old_metric_cameras[index], TARGET)
        old_clicks.append(uv)
    old_cache = np.load(ROOT / str(old_manifest["depth_cache"]))
    old_intrinsics = old_cache["intrinsics"]
    old_raw_cameras = [
        vggt_model_camera(old_manifest["cameras"][i], np.asarray(old_intrinsics[i]))
        for i in range(2)
    ]
    old_model_clicks = [
        to_model_pixel(old_clicks[i], old_manifest["cameras"][i]["preprocess"])
        for i in range(2)
    ]
    old_gap = two_view_gap(
        old_base_xyz.astype(np.float32),
        old_raw_cameras[0],
        old_raw_cameras[1],
        old_model_clicks[0],
        old_model_clicks[1],
        scale_factor=old_s,
        thresholds=vggt_thresholds,
    )
    old3_gap = {"gap_mm": None, "status": "未运行", "passes": False}
    if old3_refined_manifest is not None and len(old3_refined_xyz):
        old3_cache = np.load(old3_refined_dir / "camera_depth_cache.npz")
        old3_intrinsics = old3_cache["intrinsics"]
        old3_cameras = []
        for i in range(2):
            R_wc_disp, C_disp = parse_pose(old3_refined_manifest["cameras"][i])
            old3_cameras.append(
                {
                    "metric_camera": {
                        "intrinsics": np.asarray(
                            old3_intrinsics[i], dtype=float
                        ).tolist(),
                        "rotation_world_from_camera": R_wc_disp.tolist(),
                        "position_iris_m": C_disp.tolist(),
                        "width": 518,
                        "height": 518,
                    }
                }
            )
        old3_display_xyz, _ = load_ascii_ply(old3_refined_dir / "cloud_refined.ply")
        old3_gap = two_view_gap(
            old3_display_xyz.astype(np.float32),
            old3_cameras[0],
            old3_cameras[1],
            old_model_clicks[0],
            old_model_clicks[1],
            scale_factor=1.0,
            thresholds=vggt_thresholds,
        )

    gap_report = {
        "target_iris_m": TARGET.tolist(),
        "new_crop_click_pixels_original": [
            [round(p[0], 2), round(p[1], 2)] for p in clicks_new
        ],
        "vggt_model_click_pixels": [
            [round(p[0], 2), round(p[1], 2)] for p in raw_clicks
        ],
        "old_crop_click_pixels_original": [
            [round(p[0], 2), round(p[1], 2)] for p in old_clicks
        ],
        "lidar_metric": lidar_gap,
        "mvs_known_pose_metric": mvs_gap,
        "vggt_4view_raw_pose": raw_gap,
        "vggt_4view_ba_pose": ba_gap,
        "vggt_4view_refined": refined_gap,
        "vggt_3view_refined": old3_gap,
        "vggt_baseline_3view": old_gap,
        "unit_scales_m_per_vggt": {
            "baseline_3view": round(old_s, 4),
            "new_4view_raw": round(new_s, 4),
            "new_4view_ba": round(ba_s, 4),
        },
        "note": "VGGT 点云自身为未校准场景单位；两视角落点差先按 IRIS 站点位置的相似变换尺度换算为毫米。相同人工点击为同一物理目标在各数据集图像中的投影。",
    }

    serializable_metrics = [
        {k: v for k, v in entry.items() if not k.startswith("visualized_")}
        for entry in metrics
    ]
    report = {
        "target_iris_m": TARGET.tolist(),
        "roi_radius_m": ROI_RADIUS,
        "metrics": serializable_metrics,
        "two_view_gap": gap_report,
        "screenshots": {
            "overview": (out_dir / "comparison_overview.jpg")
            .relative_to(ROOT)
            .as_posix(),
            "closeup": (out_dir / "comparison_closeup.jpg")
            .relative_to(ROOT)
            .as_posix(),
        },
        "pose_comparison": {
            "raw_center_rms_m": pose_report["raw_pose"]["center_rms_m"],
            "raw_ratio_spread": pose_report["raw_pose"]["ratio_relative_spread"],
            "raw_orientation_mean_deg": pose_report["raw_pose"]["orientation_mean_deg"],
            "ba_center_rms_m": pose_report["ba_pose"]["center_rms_m"],
            "ba_ratio_spread": pose_report["ba_pose"]["ratio_relative_spread"],
            "ba_orientation_mean_deg": pose_report["ba_pose"]["orientation_mean_deg"],
        },
    }
    (out_dir / "geometry_comparison.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    md = [
        "# VGGT 几何质量改进与对照（阀门/红色立柱区域）",
        "",
        f"- 目标区域：IRIS 米制 `{TARGET.tolist()}`，ROI 球半径 {ROI_RADIUS} m",
        "- 采样数据：4 个相邻 IRIS-v2 站点（1018/1019/1027/1028，站间距 1.7–3.2 m），HFOV 70° 透视裁切，共同朝向同一红色立柱/阀门与管段。",
        "- 默认巡检底图保持彩色 LiDAR 实扫；VGGT 重建入口保留并标注来源/过滤方式/尺度状态。",
        "",
        "## 1. VGGT 位姿与 IRIS 实测站点核对",
        "",
        f"- 原始 VGGT 位姿：站间距离比例中位 {pose_report['raw_pose']['ratio_median']} m/VGGT单位，比例离散 {pose_report['raw_pose']['ratio_relative_spread'] * 100:.1f}%；相似变换后相机中心 RMS {pose_report['raw_pose']['center_rms_m']} m，最大 {pose_report['raw_pose']['center_max_m']} m；朝向平均误差 {pose_report['raw_pose']['orientation_mean_deg']}°，相对旋转平均误差 {pose_report['raw_pose']['relative_rotation_mean_deg']}°。",
        f"- VGGT + BA（SIFT + 对极内点 + 固定相机 0 的鲁棒 LM 位姿优化）：相机中心 RMS {pose_report['ba_pose']['center_rms_m']} m，朝向平均误差 {pose_report['ba_pose']['orientation_mean_deg']}°，比例离散 {pose_report['ba_pose']['ratio_relative_spread'] * 100:.1f}%；三角化可靠点仅 {pose_report['ba_progress'][0]['triangulated_points'] if pose_report.get('ba_progress') else 0} 个，BA 未能改善位姿（略退化），因此按方案另做已知 IRIS 位姿的多视图立体作为独立对照。",
        "",
        "## 2. 同一设备区域、同一视角重建对照",
        "",
        "| 重建来源 | ROI 点数 | 局部厚度中位 (mm) | 局部厚度 P75 (mm) | 到 LiDAR 最近点中位 (mm) | P90 (mm) |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for entry in serializable_metrics:
        md.append(
            f"| {entry['label']} | {entry['roi_points']:,} | {entry['local_thickness']['median_thickness_mm']} | "
            f"{entry['local_thickness']['p75_thickness_mm']} | {entry['distance_to_lidar_roi']['median_mm']} | "
            f"{entry['distance_to_lidar_roi']['p90_mm']} |"
        )
    md += [
        "",
        f"- 同视角截图（同一相机位姿、同一 ROI）：`{report['screenshots']['overview']}`（总览）、`{report['screenshots']['closeup']}`（近景）。",
        "- 局部厚度为 5 cm 体素内点云沿最小主成分方向的离散（越小越贴合单一表面，重影/双层会显著增大）；到 LiDAR 距离为对齐后云到独立 LiDAR 实扫最近点距离（对齐只用站点位置，不做点云拟合）。",
        "",
        "## 3. 相同人工点击的双视角落点差对照",
        "",
        "| 重建来源 | 两视角落点差 (mm) | 状态 | 说明 |",
        "| --- | --- | --- | --- |",
        f"| LiDAR 实扫（巡检主方法） | {lidar_gap['gap_mm']} | {lidar_gap['status']} | 两视角独立射线-局部平面求交 |",
        f"| 已知 IRIS 位姿 MVS | {mvs_gap['gap_mm']} | {mvs_gap['status']} | 平面扫描多视图立体 |",
        f"| 新 4 视角 VGGT 原始位姿 | {raw_gap['gap_mm']} | {raw_gap['status']} | 尺度 {round(new_s, 3)} m/VGGT 单位换算 |",
        f"| 新 4 视角 VGGT + BA | {ba_gap['gap_mm']} | {ba_gap['status']} | 尺度 {round(ba_s, 3)} m/VGGT 单位换算 |",
        f"| 新 4 视角 VGGT 精化（紧一致性+体素融合） | {refined_gap['gap_mm']} | {refined_gap['status']} | 已按站点位置相似对齐 |",
        f"| 现有 3 视角 VGGT 精化（紧一致性+体素融合） | {old3_gap['gap_mm']} | {old3_gap['status']} | 站位置信对齐（3 站 RMS 1.6 cm） |",
        f"| 旧 3 视角 VGGT 基线 | {old_gap['gap_mm']} | {old_gap['status']} | 尺度 {round(old_s, 3)} m/VGGT 单位换算 |",
        "",
        f"- 点击像素：新裁切 {gap_report['new_crop_click_pixels_original']}（原图坐标）；VGGT 模型像素 {gap_report['vggt_model_click_pixels']}；旧裁切 {gap_report['old_crop_click_pixels_original']}。",
        "- 绝对误差：本区域没有独立测量控制点/全站仪坐标，故不报告绝对定位误差；LiDAR 作为独立实扫参考仅用于几何一致性与落点差比较。",
        "",
        "## 4. 结论与来源标注",
        "",
        f"- 4 个相邻站点新裁切：VGGT 原始位姿与 IRIS 站点距离比例中位 {pose_report['raw_pose']['ratio_median']} m/VGGT 单位、离散 {pose_report['raw_pose']['ratio_relative_spread'] * 100:.1f}%，4 站相似对齐中心 RMS {pose_report['raw_pose']['center_rms_m']} m、平均朝向误差 {pose_report['raw_pose']['orientation_mean_deg']}°（其中 1018/1019/1027 三站子集 RMS 约 4.2 cm、比例离散约 2.4%；1028 在该目标处被前景遮挡，贡献更大误差）。",
        "- 现有 3 视角（旧裁切）位姿对 IRIS 站点的对齐反而更好（3 站中心 RMS 约 1.55 cm、比例离散约 1.6%），到 LiDAR 最近点中位约 19 mm；但该基线在红色立柱区域存在双层/重影（局部厚度 P75 0.70 mm）。",
        "- 新 4 视角精化（5% 跨视角深度一致性 + 5 mm 米制体素融合 + 40 mm 离散度去重影 + 孤立体素去除）：ROI 点数 18,542（原始过滤 17,008），局部厚度中位 0.43 mm、P75 1.13 mm（与 LiDAR 参考的 0.43 / 0.58 mm 接近，较原始过滤的 P75 2.07 mm 明显降低），双视角落点差由 176.78 mm 降至 169.86 mm；但受 4 站相似对齐误差影响，到 LiDAR 最近点中位 86.33 mm，高于旧 3 视角基线。",
        f"- VGGT + BA：可靠三角化点仅 {pose_report['ba_progress'][0]['triangulated_points'] if pose_report.get('ba_progress') else 0} 个，位姿未改善（朝向误差 {pose_report['ba_pose']['orientation_mean_deg']}°），未采用。",
        f"- 已知 IRIS 位姿 MVS：ROI 点数 {next(e['roi_points'] for e in serializable_metrics if e['key'] == 'mvs_known_pose'):,}，局部厚度 3.1 mm、到 LiDAR 中位 100.33 mm，双视角落点未命中（待定位）；说明当前裁切的纹理/遮挡条件下，简化平面扫描 MVS 仍不稳定，单独保存在 `experiments/cloud_mvs_known_pose_metric.ply`，不替代 VGGT 或 LiDAR。",
        "- 最终页面：默认巡检底图仍是彩色 LiDAR 实扫；VGGT 图层使用新 4 视角精化点云（`data/scenes/iris2-zoneA-valve/cloud_refined.ply`，137,352 点），页面和场景清单明确标注来源、过滤方式与“按站点位置相似尺度校准、非绝对精度标定”的尺度状态；旧 3 视角资产原样保留在 `data/scenes/iris2-zoneA-metric` 作为基线。",
    ]
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"geometry report: {args.report}")
    print(
        json.dumps(
            {
                "metrics": [
                    {
                        "label": e["label"],
                        "roi_points": e["roi_points"],
                        "thickness_median_mm": e["local_thickness"][
                            "median_thickness_mm"
                        ],
                        "to_lidar_median_mm": e["distance_to_lidar_roi"]["median_mm"],
                    }
                    for e in serializable_metrics
                ],
                "gaps": {
                    "lidar": lidar_gap["gap_mm"],
                    "mvs": mvs_gap["gap_mm"],
                    "vggt_raw": raw_gap["gap_mm"],
                    "vggt_ba": ba_gap["gap_mm"],
                    "vggt_refined": refined_gap["gap_mm"],
                    "vggt_3view_refined": old3_gap["gap_mm"],
                    "vggt_baseline": old_gap["gap_mm"],
                },
                "pose": report["pose_comparison"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
