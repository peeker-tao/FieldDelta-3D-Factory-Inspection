from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from prepare_iris2_crops import render_perspective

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


def load_sample(max_points=2_000_000):
    path = ROOT / "data/raw/iris2/zoneA_lidar_density_10pct.ply"
    with path.open("rb") as f:
        while True:
            line = f.readline()
            if line.strip() == b"end_header":
                break
        offset = f.tell()
    mem = np.memmap(path, dtype=PLY_DTYPE, mode="r", offset=offset)
    total = len(mem)
    rng = np.random.default_rng(7)
    idx = np.sort(rng.choice(total, size=min(max_points, total), replace=False))
    s = mem[idx]
    xyz = np.stack([s["x"], s["y"], s["z"]], axis=1).astype(np.float64) / 1000.0
    return xyz


def crop_basis(yaw_deg, pitch_deg):
    yaw = math.radians(yaw_deg)
    pitch = math.radians(pitch_deg)
    f_l = np.array(
        [
            math.sin(yaw) * math.cos(pitch),
            math.sin(pitch),
            math.cos(yaw) * math.cos(pitch),
        ]
    )
    r_l = np.array([math.cos(yaw), 0.0, -math.sin(yaw)])
    u_l = np.cross(f_l, r_l)
    u_l /= np.linalg.norm(u_l)
    return np.stack([r_l, u_l, f_l], axis=1)


def main():
    station_id = sys.argv[1] if len(sys.argv) > 1 else "1019"
    name = f"PANO_CHOP_{station_id}"
    stations = json.loads(
        (ROOT / "data/raw/iris2/parsed_stations.json").read_text(encoding="utf-8")
    )
    st_map = {item["station"].split("(")[0]: item for item in stations["zf"]}
    st = st_map[name]
    pano = cv2.imread(
        str(ROOT / "data/raw/iris2/images_ZF" / f"{name}.jpg"), cv2.IMREAD_COLOR
    )
    yaw_deg, pitch_deg, hfov_deg = 0.0, 0.0, 90.0
    crop, _ = render_perspective(pano, yaw_deg, pitch_deg, hfov_deg, 640, 480)
    W = H = None
    H, W = crop.shape[:2]
    fx = (W / 2) / math.tan(math.radians(hfov_deg) / 2)
    cx, cy = W / 2, H / 2
    L = crop_basis(yaw_deg, pitch_deg)
    pos = np.array(st["translation_m"], dtype=np.float64)
    theta = st["rotation_angle_deg"] * (1 if st["rotation_axis"][2] >= 0 else -1)
    xyz = load_sample()
    rel = xyz - pos[None, :]
    dist = np.linalg.norm(rel, axis=1)
    keep = (dist > 0.5) & (dist < 18.0)
    rel = rel[keep]
    print("points", len(rel))
    tiles = []
    candidates = []
    for sign_theta in (1, -1):
        for offset in (0, 90, 180, 270):
            candidates.append((sign_theta, offset))
    for sign_theta, offset in candidates:
        phi = math.radians(sign_theta * theta + offset)
        r_w = np.array([-math.sin(phi), math.cos(phi), 0.0])
        u_w = np.array([0.0, 0.0, 1.0])
        f_w = np.array([math.cos(phi), math.sin(phi), 0.0])
        M = np.stack([r_w, u_w, f_w], axis=1)
        C = M @ L  # columns right/up/forward world
        x = rel @ C[:, 0]
        y = rel @ C[:, 1]
        z = rel @ C[:, 2]
        m = z > 0.3
        # project
        u = fx * x[m] / z[m] + cx
        v = -fx * y[m] / z[m] + cy
        dz = z[m]
        inside = (u >= 0) & (u < W) & (v >= 0) & (v < H)
        u, v, dz = u[inside], v[inside], dz[inside]
        if len(u) == 0:
            tile = crop.copy()
        else:
            order = np.argsort(-dz)
            u, v, dz = u[order].astype(np.int32), v[order].astype(np.int32), dz[order]
            lin = v * W + u
            zbuf = np.full(W * H, 1e9, dtype=np.float32)
            zbuf[lin] = dz
            mask = np.zeros(W * H, dtype=bool)
            mask[lin] = True
            depth_img = zbuf.reshape(H, W)
            valid = mask.reshape(H, W)
            # Fill small holes so depth gradients are clean.
            filled = depth_img.copy()
            filled[~valid] = np.nan
            filled = cv2.inpaint(
                np.nan_to_num(filled, nan=0.0).astype(np.float32),
                (~valid).astype(np.uint8) * 255,
                3,
                cv2.INPAINT_TELEA,
            )
            gx = cv2.Sobel(filled, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(filled, cv2.CV_32F, 0, 1, ksize=3)
            grad = np.sqrt(gx * gx + gy * gy)
            depth_edges = (grad > 0.18).astype(np.uint8) * 255
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            image_edges = cv2.Canny(gray, 60, 140)
            tile = (crop.astype(np.float32) * 0.55).astype(np.uint8)
            tile[image_edges > 0] = (255, 255, 0)  # cyan in BGR
            tile = cv2.dilate(tile, np.ones((1, 1), np.uint8))
            tile[depth_edges > 0] = (0, 0, 255)  # red LiDAR depth edges
        cv2.putText(
            tile,
            f"{'theta' if sign_theta > 0 else '-theta'}{offset:+d} hs=+1",
            (8, 24),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (0, 255, 255),
            2,
        )
        tiles.append(tile)
    rows = [np.hstack(tiles[i : i + 4]) for i in range(0, len(tiles), 4)]
    grid = np.vstack(rows)
    out = ROOT / "data/raw/iris2/previews" / f"_candidate_overlay_{station_id}.jpg"
    cv2.imwrite(str(out), grid, [cv2.IMWRITE_JPEG_QUALITY, 90])
    print(out)


if __name__ == "__main__":
    main()
