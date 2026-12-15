from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import _render_lidar_pano as rp

stations = json.loads(
    (ROOT / "data/raw/iris2/parsed_stations.json").read_text(encoding="utf-8")
)
st_map = {item["station"].split("(")[0]: item for item in stations["zf"]}
xyz, rgb = rp.load_sample(350_000)
W, H = 1000, 500
requested = sys.argv[1:] or ["1018", "1019", "1027", "1028"]
frames = []
for sid in requested:
    name = f"PANO_CHOP_{sid}"
    actual = cv2.cvtColor(
        cv2.imread(str(ROOT / "data/raw/iris2/images_ZF" / f"{name}.jpg")),
        cv2.COLOR_BGR2RGB,
    )
    actual = cv2.resize(actual, (W, H)).astype(np.float32) / 255.0
    st = st_map[name]
    pos = np.array(st["translation_m"], dtype=np.float64)
    signed_theta = st["rotation_angle_deg"] * (1 if st["rotation_axis"][2] >= 0 else -1)
    rel = xyz - pos[None, :]
    dist = np.linalg.norm(rel, axis=1)
    keep = (dist > 0.5) & (dist < 16.0)
    frames.append(
        {
            "name": name,
            "actual": actual,
            "rel": rel[keep],
            "rgb": rgb[keep],
            "dist": dist[keep],
            "theta": signed_theta,
        }
    )
    print("ready", name, len(frames[-1]["rel"]))


def score(offset: float, sign_theta: int, hs: int, vs: int):
    vals = []
    for fr in frames:
        phi = math.radians(sign_theta * fr["theta"] + offset)
        r_w = hs * np.array([-math.sin(phi), math.cos(phi), 0.0])
        u_w = vs * np.array([0.0, 0.0, 1.0])
        f_w = np.array([math.cos(phi), math.sin(phi), 0.0])
        x = fr["rel"] @ r_w
        y = fr["rel"] @ u_w
        z = fr["rel"] @ f_w
        n = np.sqrt(x * x + y * y + z * z) + 1e-12
        lon = np.arctan2(x / n, z / n)
        lat = np.arcsin(np.clip(y / n, -1.0, 1.0))
        u = ((lon / (2 * math.pi) + 0.5) * W).astype(np.int32) % W
        v = np.clip(((0.5 - lat / math.pi) * H).astype(np.int32), 0, H - 1)
        order = np.argsort(-fr["dist"])
        u, v, c = u[order], v[order], fr["rgb"][order]
        tile = np.zeros((H, W, 3), dtype=np.float32)
        mask = np.zeros((H, W), dtype=bool)
        tile[v, u] = c / 255.0
        mask[v, u] = True
        # ignore poles where equirectangular distortion is extreme
        mask[: int(H * 0.12)] = False
        mask[int(H * 0.88) :] = False
        a = tile[mask].reshape(-1)
        b = fr["actual"][mask].reshape(-1)
        a = a - a.mean()
        b = b - b.mean()
        denom = np.linalg.norm(a) * np.linalg.norm(b)
        vals.append(float(np.dot(a, b) / denom) if denom > 1e-9 else 0.0)
    return float(np.mean(vals)), vals


results = []
for sign_theta in (1, -1):
    for hs in (1, -1):
        for vs in (1,):
            for offset in range(0, 360, 5):
                mean, vals = score(offset, sign_theta, hs, vs)
                results.append((mean, sign_theta, hs, vs, offset, vals))
results.sort(reverse=True, key=lambda x: x[0])
for item in results[:20]:
    print(
        f"score={item[0]:.4f} sign={item[1]} hs={item[2]} vs={item[3]} offset={item[4]} per={[round(v,3) for v in item[5]]}"
    )
