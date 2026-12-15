from __future__ import annotations

import json
import math
import sys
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
    rng = np.random.default_rng(2026)
    idx = np.sort(rng.choice(total, size=min(max_points, total), replace=False))
    s = mem[idx]
    xyz = np.stack([s["x"], s["y"], s["z"]], axis=1).astype(np.float64) / 1000.0
    rgb = np.stack([s["red"], s["green"], s["blue"]], axis=1).astype(np.uint8)
    return xyz, rgb


def render_grid(
    station_id: str, horizontal_sign: int = 1, theta_center_offset: float = 0.0
):
    name = f"PANO_CHOP_{station_id}"
    stations = json.loads(
        (ROOT / "data/raw/iris2/parsed_stations.json").read_text(encoding="utf-8")
    )
    st_map = {item["station"].split("(")[0]: item for item in stations["zf"]}
    st = st_map[name]
    pos = np.array(st["translation_m"], dtype=np.float64)
    signed_theta = st["rotation_angle_deg"] * (1 if st["rotation_axis"][2] >= 0 else -1)
    xyz, rgb = load_sample()
    rel = xyz - pos[None, :]
    dist = np.linalg.norm(rel, axis=1)
    keep = (dist > 0.5) & (dist < 18.0)
    rel = rel[keep]
    rgb = rgb[keep]
    W, H = 640, 320
    actual = cv2.imread(
        str(ROOT / "data/raw/iris2/images_ZF" / f"{name}.jpg"), cv2.IMREAD_COLOR
    )
    actual = cv2.resize(actual, (W, H))
    actual = cv2.cvtColor(actual, cv2.COLOR_BGR2RGB)
    tiles = [(actual, "ACTUAL")]
    for sign_theta in (1, -1):
        for offset in (0, 90, 180, 270):
            phi = math.radians(sign_theta * signed_theta + offset + theta_center_offset)
            r_w = horizontal_sign * np.array([-math.sin(phi), math.cos(phi), 0.0])
            u_w = np.array([0.0, 0.0, 1.0])
            f_w = np.array([math.cos(phi), math.sin(phi), 0.0])
            # world -> pano local
            x = rel @ r_w
            y = rel @ u_w
            z = rel @ f_w
            norm = np.sqrt(x * x + y * y + z * z) + 1e-12
            x, y, z = x / norm, y / norm, z / norm
            lon = np.arctan2(x, z)
            lat = np.arcsin(np.clip(y, -1.0, 1.0))
            u = ((lon / (2 * math.pi) + 0.5) * W).astype(np.int32) % W
            v = np.clip(((0.5 - lat / math.pi) * H).astype(np.int32), 0, H - 1)
            # z-buffer: nearest distance wins
            order = np.argsort(-dist[keep])
            u, v, d = u[order], v[order], dist[keep][order]
            tile = np.zeros((H, W, 3), dtype=np.uint8)
            tile[v, u] = rgb[order]
            cv2.putText(
                tile,
                f"{'th' if sign_theta > 0 else '-th'}{offset:+d} hs={horizontal_sign}",
                (8, 22),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                (255, 255, 0),
                2,
            )
            tiles.append((tile, f"{sign_theta}:{offset}"))
    # 3x3 grid
    rows = []
    for i in range(0, 9, 3):
        rows.append(np.hstack([tile for tile, _ in tiles[i : i + 3]]))
    grid = np.vstack(rows)
    out = (
        ROOT
        / "data/raw/iris2/previews"
        / f"_lidar_pano_grid_{station_id}_hs{horizontal_sign}.jpg"
    )
    cv2.imwrite(
        str(out), cv2.cvtColor(grid, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90]
    )
    print(out)


if __name__ == "__main__":
    sid = sys.argv[1] if len(sys.argv) > 1 else "1019"
    hs = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    render_grid(sid, hs)
