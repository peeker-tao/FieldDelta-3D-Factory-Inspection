from __future__ import annotations

import json
import math
from pathlib import Path

import cv2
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

lidar_path = ROOT / "data/raw/iris2/zoneA_lidar_density_10pct.ply"
with lidar_path.open("rb") as f:
    header_bytes = []
    while True:
        line = f.readline()
        header_bytes.append(line)
        if line.strip() == b"end_header":
            break
    offset = f.tell()
header = b"".join(header_bytes).decode("ascii")
print(header[:300])
mem = np.memmap(lidar_path, dtype=PLY_DTYPE, mode="r", offset=offset)
total = len(mem)
rng = np.random.default_rng(42)
sample_idx = np.sort(rng.choice(total, size=1_500_000, replace=False))
sample = mem[sample_idx]
xyz = (
    np.stack([sample["x"], sample["y"], sample["z"]], axis=1).astype(np.float64)
    / 1000.0
)
rgb = (
    np.stack([sample["red"], sample["green"], sample["blue"]], axis=1).astype(
        np.float32
    )
    / 255.0
)

stations = json.loads(
    (ROOT / "data/raw/iris2/parsed_stations.json").read_text(encoding="utf-8")
)
st_map = {item["station"].split("(")[0]: item for item in stations["zf"]}
crops = json.loads(
    (ROOT / "data/raw/iris2/crops/crop_manifest.json").read_text(encoding="utf-8")
)["crops"]
print([c["file"] for c in crops])

frames = []
for crop in crops:
    station_name = crop["station"]
    st = st_map[station_name]
    img_path = ROOT / "data/raw/iris2/crops" / crop["file"]
    img = cv2.cvtColor(cv2.imread(str(img_path)), cv2.COLOR_BGR2RGB)
    direction = crop["crop_direction"]
    W, H = img.shape[1], img.shape[0]
    hfov = math.radians(direction["hfov_deg"])
    yaw = math.radians(direction["yaw_deg"])
    pitch = math.radians(direction["pitch_deg"])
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
    L = np.stack([r_l, u_l, f_l], axis=1)
    theta = st["rotation_angle_deg"]
    pos = np.array(st["translation_m"], dtype=np.float64)
    frames.append(
        {
            "crop": crop,
            "station": station_name,
            "theta": theta,
            "pos": pos,
            "L": L,
            "img": img,
            "W": W,
            "H": H,
            "fx": (W / 2) / math.tan(hfov / 2),
            "cx": W / 2,
            "cy": H / 2,
            "crop_yaw": direction["yaw_deg"],
        }
    )


def evaluate(phi_deg: float, s: float, vflip: float, use_mask=True):
    corrs = []
    for fr in frames:
        phi = math.radians(phi_deg)
        r_w = s * np.array([-math.sin(phi), math.cos(phi), 0.0])
        u_w = np.array([0.0, 0.0, vflip])
        f_w = np.array([math.cos(phi), math.sin(phi), 0.0])
        M = np.stack([r_w, u_w, f_w], axis=1)
        C = M @ fr["L"]
        rel = xyz - fr["pos"][None, :]
        # local camera coords along right, up, forward
        x_c = rel @ C[:, 0]
        y_c = rel @ C[:, 1]
        z_c = rel @ C[:, 2]
        dist = np.linalg.norm(rel, axis=1)
        mask = (z_c > 0.5) & (z_c < 25.0) & (dist > 0.5)
        if mask.sum() < 5000:
            continue
        u = fr["fx"] * x_c[mask] / z_c[mask] + fr["cx"]
        v = -fr["fx"] * y_c[mask] / z_c[mask] + fr["cy"]
        inside = (u >= 5) & (u < fr["W"] - 5) & (v >= 5) & (v < fr["H"] - 5)
        if inside.sum() < 2000:
            continue
        u = u[inside].astype(np.int32)
        v = v[inside].astype(np.int32)
        z = z_c[mask][inside]
        c = rgb[mask][inside]
        order = np.argsort(-z)
        u, v, z, c = u[order], v[order], z[order], c[order]
        lin = v * fr["W"] + u
        buf_c = np.zeros((fr["W"] * fr["H"], 3), dtype=np.float32)
        buf_valid = np.zeros(fr["W"] * fr["H"], dtype=bool)
        buf_c[lin] = c
        buf_valid[lin] = True
        img_flat = fr["img"].reshape(-1, 3).astype(np.float32) / 255.0
        idx = np.flatnonzero(buf_valid)
        if len(idx) < 1000:
            continue
        # correlation over pixels
        a = buf_c[idx].reshape(-1)
        b = img_flat[idx].reshape(-1)
        a = a - a.mean()
        b = b - b.mean()
        denom = np.linalg.norm(a) * np.linalg.norm(b)
        corr = float(np.dot(a, b) / denom) if denom > 1e-9 else 0.0
        corrs.append(corr)
    return float(np.mean(corrs)) if corrs else -1.0, corrs


results = []
for sign_theta in (1, -1):
    for offset in range(0, 360, 15):
        for s in (1, -1):
            for vflip in (1, -1):
                # theta varies per station, so evaluate per station with phi = sign_theta*theta + offset
                corrs = []
                for fr in frames:
                    phi_deg = sign_theta * fr["theta"] + offset
                    phi = math.radians(phi_deg)
                    r_w = s * np.array([-math.sin(phi), math.cos(phi), 0.0])
                    u_w = np.array([0.0, 0.0, vflip])
                    f_w = np.array([math.cos(phi), math.sin(phi), 0.0])
                    M = np.stack([r_w, u_w, f_w], axis=1)
                    C = M @ fr["L"]
                    rel = xyz - fr["pos"][None, :]
                    x_c = rel @ C[:, 0]
                    y_c = rel @ C[:, 1]
                    z_c = rel @ C[:, 2]
                    dist = np.linalg.norm(rel, axis=1)
                    mask = (z_c > 0.5) & (z_c < 25.0) & (dist > 0.5)
                    if mask.sum() < 5000:
                        continue
                    u = fr["fx"] * x_c[mask] / z_c[mask] + fr["cx"]
                    v = -fr["fx"] * y_c[mask] / z_c[mask] + fr["cy"]
                    inside = (u >= 5) & (u < fr["W"] - 5) & (v >= 5) & (v < fr["H"] - 5)
                    if inside.sum() < 2000:
                        continue
                    u = u[inside].astype(np.int32)
                    v = v[inside].astype(np.int32)
                    z = z_c[mask][inside]
                    c = rgb[mask][inside]
                    order = np.argsort(-z)
                    u, v, c = u[order], v[order], c[order]
                    lin = v * fr["W"] + u
                    buf_c = np.zeros((fr["W"] * fr["H"], 3), dtype=np.float32)
                    buf_valid = np.zeros(fr["W"] * fr["H"], dtype=bool)
                    buf_c[lin] = c
                    buf_valid[lin] = True
                    img_flat = fr["img"].reshape(-1, 3).astype(np.float32) / 255.0
                    idx = np.flatnonzero(buf_valid)
                    if len(idx) < 1000:
                        continue
                    a = buf_c[idx].reshape(-1)
                    b = img_flat[idx].reshape(-1)
                    a = a - a.mean()
                    b = b - b.mean()
                    denom = np.linalg.norm(a) * np.linalg.norm(b)
                    corrs.append(float(np.dot(a, b) / denom) if denom > 1e-9 else 0.0)
                if corrs:
                    results.append(
                        (float(np.mean(corrs)), sign_theta, offset, s, vflip, corrs)
                    )
results.sort(reverse=True, key=lambda item: item[0])
for item in results[:20]:
    print(
        f"corr={item[0]:.4f} sign={item[1]} offset={item[2]} s={item[3]} vflip={item[4]} per={[round(x,3) for x in item[5]]}"
    )
