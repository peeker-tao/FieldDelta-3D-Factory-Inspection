"""Check VGGT relative camera trajectory against IRIS-v2 station positions and
run a lightweight bundle-adjustment (BA) pose refinement on the same images.

Steps
1. Compare VGGT camera centers with measured IRIS station positions: pairwise
   distance ratios, best similarity alignment (scale + rotation + translation),
   residual and camera orientation angle errors.
2. Extract ORB matches between all image pairs, triangulate points from the
   initial VGGT poses, then alternate (a) LM pose refinement for cameras 1..N-1
   with camera 0 fixed and (b) re-triangulation, minimizing feature reprojection
   error.  Re-evaluate the BA poses against IRIS station positions.
3. Optionally unproject the VGGT depth maps with the BA poses and cross-view
   consistency filtering into `cloud_ba_filtered.ply` (VGGT scene units).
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
sys.path.insert(0, str(ROOT / "scripts"))
import iris2_geometry as g


def umeyama(src: np.ndarray, dst: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
    mu_s = src.mean(axis=0)
    mu_d = dst.mean(axis=0)
    xs = src - mu_s
    xd = dst - mu_d
    cov = xd.T @ xs / max(len(src), 1)
    u, sv, vt = np.linalg.svd(cov)
    d = np.sign(np.linalg.det(u @ vt))
    D = np.diag([1.0, 1.0, d])
    R = u @ D @ vt
    var = float((xs**2).sum() / max(len(src), 1))
    s = float((sv * np.array([1.0, 1.0, d])).sum() / max(var, 1e-12))
    t = mu_d - s * (R @ mu_s)
    return s, R, t


def rotation_angle_deg(R: np.ndarray) -> float:
    value = max(-1.0, min(1.0, (float(np.trace(R)) - 1.0) / 2.0))
    return math.degrees(math.acos(value))


def exp_so3(w: np.ndarray) -> np.ndarray:
    theta = float(np.linalg.norm(w))
    if theta < 1e-12:
        return np.eye(3)
    k = w / theta
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + math.sin(theta) * K + (1 - math.cos(theta)) * (K @ K)


def project_mask(
    points: np.ndarray, R_wc: np.ndarray, C: np.ndarray, K: np.ndarray
) -> np.ndarray:
    x_cam = (points - C[None, :]) @ R_wc
    z = x_cam[:, 2]
    u = K[0, 0] * x_cam[:, 0] / np.maximum(z, 1e-9) + K[0, 2]
    v = K[1, 1] * x_cam[:, 1] / np.maximum(z, 1e-9) + K[1, 2]
    return np.stack([u, v, z], axis=1)


def pose_evaluation(
    vggt_R: list[np.ndarray],
    vggt_C: np.ndarray,
    metric_cameras: list[dict],
) -> dict:
    metric_C = np.array([c["position_iris_m"] for c in metric_cameras], dtype=float)
    metric_R = [
        np.asarray(c["rotation_world_from_camera"], dtype=float) for c in metric_cameras
    ]
    n = len(vggt_C)
    pairs = []
    for i in range(n):
        for j in range(i + 1, n):
            d_v = float(np.linalg.norm(vggt_C[i] - vggt_C[j]))
            d_m = float(np.linalg.norm(metric_C[i] - metric_C[j]))
            pairs.append(
                {
                    "pair": [i, j],
                    "vggt_distance": round(d_v, 5),
                    "iris_distance_m": round(d_m, 4),
                    "ratio_m_per_vggt": round(d_m / d_v, 4) if d_v > 1e-9 else None,
                }
            )
    ratios = [p["ratio_m_per_vggt"] for p in pairs if p["ratio_m_per_vggt"]]
    s, R, t = umeyama(vggt_C, metric_C)
    aligned = (s * (R @ vggt_C.T)).T + t[None, :]
    residuals = np.linalg.norm(aligned - metric_C, axis=1)
    # Orientation is evaluated with an independent Wahba/Kabsch alignment of all
    # camera rotation frames, so it does not depend on the planar-camera-center
    # ambiguity of Umeyama.
    H = sum(metric_R[i] @ vggt_R[i].T for i in range(n))
    U, _, Vt = np.linalg.svd(H)
    D = np.diag([1.0, 1.0, float(np.sign(np.linalg.det(U @ Vt)))])
    R_orient = U @ D @ Vt
    orientation_errors = []
    for i in range(n):
        R_err = metric_R[i].T @ R_orient @ vggt_R[i]
        orientation_errors.append(round(rotation_angle_deg(R_err), 3))
    relative_rotation_errors = []
    for i in range(n):
        for j in range(i + 1, n):
            R_m = metric_R[i].T @ metric_R[j]
            R_v = vggt_R[i].T @ vggt_R[j]
            relative_rotation_errors.append(round(rotation_angle_deg(R_m.T @ R_v), 3))
    return {
        "pairwise_distance_ratios": pairs,
        "ratio_median": round(float(np.median(ratios)), 4) if ratios else None,
        "ratio_min": round(float(min(ratios)), 4) if ratios else None,
        "ratio_max": round(float(max(ratios)), 4) if ratios else None,
        "ratio_relative_spread": (
            round(float((max(ratios) - min(ratios)) / np.median(ratios)), 4)
            if ratios
            else None
        ),
        "similarity": {
            "scale_m_per_vggt": round(float(s), 6),
            "rotation_world_from_vggt": [
                [round(float(v), 6) for v in row] for row in R
            ],
            "translation_iris_m": [round(float(v), 6) for v in t],
        },
        "aligned_camera_centers_iris_m": [
            [round(float(v), 4) for v in row] for row in aligned
        ],
        "center_residual_m": [round(float(v), 4) for v in residuals],
        "center_rms_m": round(float(np.sqrt(np.mean(residuals**2))), 4),
        "center_max_m": round(float(residuals.max()), 4),
        "orientation_alignment_world_from_vggt": [
            [round(float(v), 6) for v in row] for row in R_orient
        ],
        "orientation_error_deg": orientation_errors,
        "orientation_mean_deg": round(float(np.mean(orientation_errors)), 3),
        "orientation_max_deg": round(float(np.max(orientation_errors)), 3),
        "relative_rotation_error_deg": relative_rotation_errors,
        "relative_rotation_mean_deg": round(
            float(np.mean(relative_rotation_errors)), 3
        ),
        "relative_rotation_max_deg": round(float(np.max(relative_rotation_errors)), 3),
    }


def collect_observations(
    poses_R: list[np.ndarray],
    poses_C: np.ndarray,
    intrinsics: list[np.ndarray],
    matches_per_pair: dict[tuple[int, int], list[tuple[np.ndarray, np.ndarray]]],
    min_depth: float = 0.02,
    max_reproj_px: float = 40.0,
    image_size: tuple[int, int] | None = None,
) -> tuple[list[np.ndarray], list[tuple[int, int, float, float]]]:
    points = []
    observations: list[tuple[int, int, float, float]] = []
    for (i, j), matches in matches_per_pair.items():
        if not matches:
            continue
        Pi = intrinsics[i] @ np.hstack(
            [poses_R[i].T, -poses_R[i].T @ poses_C[i][:, None]]
        )
        Pj = intrinsics[j] @ np.hstack(
            [poses_R[j].T, -poses_R[j].T @ poses_C[j][:, None]]
        )
        for pi, pj in matches:
            if image_size is not None:
                w_img, h_img = image_size
                if not (
                    0 <= pi[0] < w_img
                    and 0 <= pi[1] < h_img
                    and 0 <= pj[0] < w_img
                    and 0 <= pj[1] < h_img
                ):
                    continue
            X_h = cv2.triangulatePoints(Pi, Pj, pi.reshape(2, 1), pj.reshape(2, 1))
            X = (X_h[:3, 0] / X_h[3, 0]) if abs(X_h[3, 0]) > 1e-12 else None
            if X is None or not np.all(np.isfinite(X)):
                continue
            ci = poses_R[i].T @ (X - poses_C[i])
            cj = poses_R[j].T @ (X - poses_C[j])
            if ci[2] <= min_depth or cj[2] <= min_depth:
                continue
            ok = True
            errs = []
            for cam_idx, uv, cam_xyz, K in (
                (i, pi, ci, intrinsics[i]),
                (j, pj, cj, intrinsics[j]),
            ):
                proj = K @ cam_xyz
                pu, pv = proj[0] / proj[2], proj[1] / proj[2]
                err = math.hypot(pu - uv[0], pv - uv[1])
                errs.append(err)
                if err > max_reproj_px:
                    ok = False
                    break
            if not ok:
                continue
            idx = len(points)
            points.append(X)
            observations.append((i, idx, float(pi[0]), float(pi[1])))
            observations.append((j, idx, float(pj[0]), float(pj[1])))
    return points, observations


def refine_poses_lm(
    poses_R: list[np.ndarray],
    poses_C: np.ndarray,
    intrinsics: list[np.ndarray],
    points: list[np.ndarray],
    observations: list[tuple[int, int, float, float]],
    iterations: int = 12,
) -> tuple[list[np.ndarray], np.ndarray, dict]:
    n = len(poses_R)
    P = np.asarray(points, dtype=float)
    obs = np.asarray([(c, p, u, v) for (c, p, u, v) in observations], dtype=float)
    obs_cam = obs[:, 0].astype(int)
    obs_pt = obs[:, 1].astype(int)
    obs_uv = obs[:, 2:4]
    use_obs_mask = obs_cam != 0
    K0 = intrinsics[0]

    def residuals_of(R_list: list[np.ndarray], C_arr: np.ndarray) -> np.ndarray:
        out = []
        for cam_idx in range(n):
            sel = obs_cam == cam_idx
            if not sel.any():
                continue
            X = P[obs_pt[sel]]
            x_cam = (X - C_arr[cam_idx][None, :]) @ R_list[cam_idx]
            z = np.maximum(x_cam[:, 2], 1e-9)
            proj = np.stack(
                [
                    intrinsics[cam_idx][0, 0] * x_cam[:, 0] / z
                    + intrinsics[cam_idx][0, 2],
                    intrinsics[cam_idx][1, 1] * x_cam[:, 1] / z
                    + intrinsics[cam_idx][1, 2],
                ],
                axis=1,
            )
            out.append((proj - obs_uv[sel]).reshape(-1))
        return np.concatenate(out) if out else np.zeros(0)

    def apply_params(params: np.ndarray) -> tuple[list[np.ndarray], np.ndarray]:
        R_new = [R.copy() for R in poses_R]
        C_new = poses_C.copy()
        for k in range(n - 1):
            cam = k + 1
            w = params[6 * k : 6 * k + 3]
            tc = params[6 * k + 3 : 6 * k + 6]
            R_new[cam] = exp_so3(w) @ poses_R[cam]
            C_new[cam] = poses_C[cam] + tc
        return R_new, C_new

    huber_delta = 6.0

    def huber_cost(r: np.ndarray) -> float:
        arr = r.reshape(-1, 2)
        norms = np.sqrt((arr**2).sum(axis=1))
        return float(
            np.sum(
                np.where(
                    norms <= huber_delta,
                    0.5 * norms**2,
                    huber_delta * (norms - 0.5 * huber_delta),
                )
            )
        )

    def irls_weights(r: np.ndarray) -> np.ndarray:
        arr = r.reshape(-1, 2)
        norms = np.sqrt((arr**2).sum(axis=1))
        w = np.where(norms <= huber_delta, 1.0, huber_delta / np.maximum(norms, 1e-9))
        return np.repeat(np.sqrt(w), 2)

    params = np.zeros(6 * (n - 1), dtype=float)
    actual_iterations = 0
    for _ in range(iterations):
        R_cur, C_cur = apply_params(params)
        r0 = residuals_of(R_cur, C_cur)
        cost0 = huber_cost(r0)
        J = np.zeros((len(r0), len(params)), dtype=float)
        eps = 1e-6
        for k in range(len(params)):
            p2 = params.copy()
            p2[k] += eps
            R2, C2 = apply_params(p2)
            r2 = residuals_of(R2, C2)
            J[:, k] = (r2 - r0) / eps
        w = irls_weights(r0)
        Jw = J * w[:, None]
        rw = r0 * w
        A = Jw.T @ Jw
        g = Jw.T @ rw
        lam = 1e-3 * max(float(np.trace(A)) / max(len(params), 1), 1e-9)
        updated = False
        for _inner in range(8):
            try:
                delta = np.linalg.solve(A + lam * np.eye(len(params)), -g)
            except np.linalg.LinAlgError:
                lam *= 10
                continue
            p_new = params + delta
            # Trust region: keep per-camera increments bounded so noisy matches
            # cannot flip a camera through the scene.
            for k in range(n - 1):
                rot = p_new[6 * k : 6 * k + 3]
                trans = p_new[6 * k + 3 : 6 * k + 6]
                rot_norm = float(np.linalg.norm(rot))
                if rot_norm > 0.12:
                    p_new[6 * k : 6 * k + 3] = rot * (0.12 / rot_norm)
                trans_norm = float(np.linalg.norm(trans))
                if trans_norm > 0.25:
                    p_new[6 * k + 3 : 6 * k + 6] = trans * (0.25 / trans_norm)
            R_new, C_new = apply_params(p_new)
            r_new = residuals_of(R_new, C_new)
            if huber_cost(r_new) < cost0:
                params = p_new
                updated = True
                actual_iterations += 1
                break
            lam *= 10
        if not updated:
            break
    R_final, C_final = apply_params(params)
    r_final = residuals_of(R_final, C_final)
    squared = r_final.reshape(-1, 2)
    reproj = np.sqrt((squared**2).sum(axis=1))
    return (
        R_final,
        C_final,
        {
            "iterations": actual_iterations,
            "observation_count": int(len(reproj)),
            "mean_reprojection_px": (
                round(float(reproj.mean()), 3) if len(reproj) else None
            ),
            "median_reprojection_px": (
                round(float(np.median(reproj)), 3) if len(reproj) else None
            ),
            "p90_reprojection_px": (
                round(float(np.percentile(reproj, 90)), 3) if len(reproj) else None
            ),
        },
        residuals_of,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--scene-dir", type=Path, default=ROOT / "data/scenes/_valve_vggt_raw"
    )
    parser.add_argument(
        "--crops-dir", type=Path, default=ROOT / "data/raw/iris2/crops_valve"
    )
    parser.add_argument(
        "--report-dir",
        type=Path,
        default=ROOT / "data/scenes/iris2-zoneA-valve/experiments",
    )
    parser.add_argument("--write-cloud", action="store_true")
    parser.add_argument("--max-points", type=int, default=150_000)
    args = parser.parse_args()
    scene_dir = args.scene_dir.resolve()
    manifest = json.loads((scene_dir / "scene.json").read_text(encoding="utf-8"))
    crops = json.loads(
        (args.crops_dir / "crop_manifest.json").read_text(encoding="utf-8")
    )
    stations = g.load_station_map()
    crop_by_station = {c["station"]: c for c in crops["crops"]}
    cameras = manifest["cameras"]
    n = len(cameras)
    metric_cameras = []
    for camera in cameras:
        crop = crop_by_station[camera["station"]]
        metric_cameras.append(g.build_metric_camera(crop, stations[camera["station"]]))
    cache = np.load(scene_dir / Path(manifest["depth_cache"]).name)
    depth = cache["depth"]
    confidence = cache["depth_confidence"]
    extrinsics = cache["extrinsics"]
    intrinsics_model = [np.asarray(K, dtype=float) for K in cache["intrinsics"]]

    # VGGT raw poses in world_from_camera form.
    raw_R = [np.asarray(E[:3, :3], dtype=float).T for E in extrinsics]
    raw_C = np.array(
        [-R @ np.asarray(E[:3, 3], dtype=float) for R, E in zip(raw_R, extrinsics)]
    )
    raw_eval = pose_evaluation(raw_R, raw_C, metric_cameras)
    print("Raw VGGT pose vs IRIS:")
    print(
        f"  distance ratio median={raw_eval['ratio_median']} "
        f"spread={raw_eval['ratio_relative_spread']} "
        f"center RMS={raw_eval['center_rms_m']} m "
        f"orientation mean={raw_eval['orientation_mean_deg']} deg"
    )

    # Original-image intrinsic matrices and ORB matches.
    images = []
    intrinsic_orig = []
    for index, camera in enumerate(cameras):
        pre = camera["preprocess"]
        sx, sy = float(pre["scale_x"]), float(pre["scale_y"])
        pad_l, pad_t = float(pre["pad_left"]), float(pre["pad_top"])
        K = intrinsics_model[index].copy()
        K_orig = K.copy()
        K_orig[0, 0] /= sx
        K_orig[1, 1] /= sy
        K_orig[0, 2] = (K[0, 2] - pad_l) / sx
        K_orig[1, 2] = (K[1, 2] - pad_t) / sy
        intrinsic_orig.append(K_orig)
        image = cv2.imdecode(
            np.fromfile(ROOT / camera["image"], dtype=np.uint8), cv2.IMREAD_COLOR
        )
        if image is None:
            raise SystemExit(f"无法读取关键帧：{camera['image']}")
        images.append(image)
    sift = cv2.SIFT_create(nfeatures=4000)
    features = []
    for image in images:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        features.append(sift.detectAndCompute(gray, None))
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    matches_per_pair: dict[tuple[int, int], list[tuple[np.ndarray, np.ndarray]]] = {}
    for i in range(n):
        for j in range(i + 1, n):
            (kp_i, des_i), (kp_j, des_j) = features[i], features[j]
            if des_i is None or des_j is None:
                matches_per_pair[(i, j)] = []
                continue
            knn = matcher.knnMatch(des_i, des_j, k=2)
            good = []
            for pair in knn:
                if len(pair) < 2:
                    continue
                m, best = pair
                if m.distance < 0.78 * best.distance:
                    good.append((kp_i[m.queryIdx].pt, kp_j[m.trainIdx].pt))
            if len(good) >= 8:
                pts1 = np.float32([a for a, _ in good])
                pts2 = np.float32([b for _, b in good])
                _, inlier_mask = cv2.findFundamentalMat(
                    pts1, pts2, cv2.FM_RANSAC, 3.0, 0.99
                )
                if inlier_mask is not None and int(inlier_mask.sum()) >= 8:
                    good = [g for g, keep in zip(good, inlier_mask.ravel()) if keep]
            matches_per_pair[(i, j)] = [
                (np.array(a, dtype=float), np.array(b, dtype=float)) for a, b in good
            ]
    print(
        "SIFT+F inlier matches:",
        {f"{i}-{j}": len(v) for (i, j), v in matches_per_pair.items()},
    )
    image_hw = (int(images[0].shape[1]), int(images[0].shape[0]))

    poses_R = [R.copy() for R in raw_R]
    poses_C = raw_C.copy()
    progress = []
    for outer in range(5):
        threshold_px = 90.0 if outer == 0 else 25.0
        points, observations = collect_observations(
            poses_R,
            poses_C,
            intrinsic_orig,
            matches_per_pair,
            max_reproj_px=threshold_px,
            image_size=image_hw,
        )
        if len(points) < 20:
            print(f"BA outer {outer}: not enough triangulated points ({len(points)})")
            break
        poses_R, poses_C, info, _ = refine_poses_lm(
            poses_R, poses_C, intrinsic_orig, points, observations, iterations=12
        )
        info["triangulated_points"] = len(points)
        progress.append(info)
        print(
            f"BA outer {outer}: points={len(points)} obs={info['observation_count']} "
            f"mean_reproj={info['mean_reprojection_px']} px median={info['median_reprojection_px']} px"
        )
    ba_eval = pose_evaluation(poses_R, poses_C, metric_cameras)
    print("BA pose vs IRIS:")
    print(
        f"  distance ratio median={ba_eval['ratio_median']} "
        f"spread={ba_eval['ratio_relative_spread']} "
        f"center RMS={ba_eval['center_rms_m']} m "
        f"orientation mean={ba_eval['orientation_mean_deg']} deg"
    )

    # Scale mapping VGGT/BA units to IRIS metric (from camera-center alignment).
    s_raw = raw_eval["similarity"]["scale_m_per_vggt"]
    s_ba = ba_eval["similarity"]["scale_m_per_vggt"]
    report = {
        "scene_dir": scene_dir.relative_to(ROOT).as_posix(),
        "frames": [c.get("station") for c in cameras],
        "metric_station_positions_iris_m": [
            [round(float(v), 4) for v in c["position_iris_m"]] for c in metric_cameras
        ],
        "raw_pose": raw_eval,
        "ba_pose": ba_eval,
        "ba_progress": progress,
        "ba_pose_improvement": {
            "center_rms_before_m": raw_eval["center_rms_m"],
            "center_rms_after_m": ba_eval["center_rms_m"],
            "orientation_mean_before_deg": raw_eval["orientation_mean_deg"],
            "orientation_mean_after_deg": ba_eval["orientation_mean_deg"],
            "ratio_spread_before": raw_eval["ratio_relative_spread"],
            "ratio_spread_after": ba_eval["ratio_relative_spread"],
        },
        "scale_m_per_vggt_raw": s_raw,
        "scale_m_per_vggt_ba": s_ba,
        "method": "ORB 特征匹配 + 初始 VGGT 位姿三角化 + 固定相机0的 LM 位姿优化（交替重三角化，最小化重投影误差）；评估时用 IRIS 站点位置做相似变换对齐，仅用于位姿/尺度核对。",
    }
    args.report_dir.mkdir(parents=True, exist_ok=True)
    report_path = args.report_dir / "pose_comparison.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"pose report: {report_path}")

    # Export BA camera extrinsics (camera_from_world) for downstream cloud building.
    ba_cameras = []
    for index in range(n):
        R_cw = poses_R[index].T
        t_cw = -R_cw @ poses_C[index]
        ba_cameras.append(
            {
                "station": cameras[index].get("station"),
                "R_world_from_camera": poses_R[index].tolist(),
                "center": poses_C[index].tolist(),
                "extrinsics_camera_from_world": [
                    list(map(float, row)) for row in np.hstack([R_cw, t_cw[:, None]])
                ],
                "intrinsics": intrinsics_model[index].tolist(),
            }
        )
    (args.report_dir / "ba_cameras.json").write_text(
        json.dumps(ba_cameras, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    if args.write_cloud:
        threshold = float(manifest.get("confidence_threshold", 1.0))
        count, height, width = depth.shape
        yy, xx = np.indices((height, width))
        rays = np.stack([xx, yy, np.ones_like(xx)], axis=-1).astype(np.float64)
        valid = np.isfinite(depth) & (depth > 0) & np.isfinite(confidence)
        valid &= confidence >= threshold
        colors = []
        for index, camera in enumerate(cameras):
            pre = camera["preprocess"]
            top, left = int(pre["pad_top"]), int(pre["pad_left"])
            rw, rh = int(pre["resized_width"]), int(pre["resized_height"])
            interior = (xx >= left) & (xx < left + rw) & (yy >= top) & (yy < top + rh)
            valid[index] &= interior
            image = cv2.imdecode(
                np.fromfile(ROOT / camera["image"], dtype=np.uint8), cv2.IMREAD_COLOR
            )
            rgb = cv2.resize(image, (rw, rh), interpolation=cv2.INTER_CUBIC)[:, :, ::-1]
            canvas = np.zeros((height, width, 3), dtype=np.uint8)
            canvas[top : top + rh, left : left + rw] = rgb
            colors.append(canvas)
        all_points, all_colors = [], []
        for index in range(n):
            K = intrinsics_model[index]
            invK = np.linalg.inv(K)
            sel = valid[index]
            pixels = rays[sel]
            dep = depth[index][sel].astype(np.float64)
            cam_xyz = (pixels @ invK.T) * dep[:, None]
            world = cam_xyz @ poses_R[index].T + poses_C[index][None, :]
            supported = np.zeros(len(world), dtype=bool)
            for other in range(n):
                if other == index:
                    continue
                x_cam = (world - poses_C[other][None, :]) @ poses_R[other]
                z = x_cam[:, 2]
                front = z > 0
                uvw = x_cam @ intrinsics_model[other].T
                uv = np.rint(uvw[:, :2] / np.maximum(uvw[:, 2:3], 1e-9)).astype(int)
                inside = (
                    front
                    & (uv[:, 0] >= 0)
                    & (uv[:, 0] < width)
                    & (uv[:, 1] >= 0)
                    & (uv[:, 1] < height)
                )
                u, v = uv[inside].T
                zz = z[inside]
                observed = depth[other, v, u]
                agrees = (
                    valid[other, v, u]
                    & np.isfinite(observed)
                    & (np.abs(observed - zz) <= 0.05 * np.maximum(observed, zz))
                )
                idx_in = np.flatnonzero(inside)
                supported[idx_in[agrees]] = True
            all_points.append(world[supported])
            all_colors.append(colors[index][sel][supported])
        points = np.concatenate(all_points) if all_points else np.zeros((0, 3))
        rgb = (
            np.concatenate(all_colors)
            if all_colors
            else np.zeros((0, 3), dtype=np.uint8)
        )
        supported_count = len(points)
        if supported_count > args.max_points:
            sample = np.linspace(
                0, supported_count - 1, args.max_points, dtype=np.int64
            )
            points, rgb = points[sample], rgb[sample]
        output = scene_dir / "cloud_ba_filtered.ply"
        with output.open("w", encoding="ascii") as handle:
            handle.write(
                "ply\nformat ascii 1.0\ncomment VGGT depth + BA pose + cross-view depth consistency filter\n"
                f"element vertex {len(points)}\nproperty float x\nproperty float y\nproperty float z\n"
                "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n"
            )
            np.savetxt(
                handle, np.column_stack((points, rgb)), fmt="%.6f %.6f %.6f %d %d %d"
            )
        report["ba_cloud"] = {
            "path": output.relative_to(ROOT).as_posix(),
            "display_points": int(len(points)),
            "supported_points": int(supported_count),
            "filter_method": "去补边 + 按 BA 位姿投影到其他视角的 5% 相对深度一致性筛选",
        }
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"BA cloud: {output} ({len(points)} pts, supported {supported_count})")


if __name__ == "__main__":
    main()
