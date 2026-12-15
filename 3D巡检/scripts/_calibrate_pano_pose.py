from __future__ import annotations

import json
import math
import sys
import time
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


def load_local_lidar(radius_m: float = 12.0, max_points: int = 180_000):
    path = ROOT / "data/raw/iris2/zoneA_lidar_density_10pct.ply"
    with path.open("rb") as f:
        while True:
            line = f.readline()
            if line.strip() == b"end_header":
                break
        offset = f.tell()
    mem = np.memmap(path, dtype=PLY_DTYPE, mode="r", offset=offset)
    total = len(mem)
    # load all coordinates in chunks to filter around stations without huge random IO
    rng = np.random.default_rng(2026)
    indices = np.sort(rng.choice(total, size=min(2_500_000, total), replace=False))
    sample = mem[indices]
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
    return xyz, rgb


def main() -> None:
    stations = json.loads(
        (ROOT / "data/raw/iris2/parsed_stations.json").read_text(encoding="utf-8")
    )
    st_map = {item["station"].split("(")[0]: item for item in stations["zf"]}
    requested = sys.argv[1:] or ["1018", "1019", "1027"]
    xyz, rgb = load_local_lidar()
    frames = []
    for station_id in requested:
        name = f"PANO_CHOP_{station_id}"
        pano_path = ROOT / "data/raw/iris2/images_ZF" / f"{name}.jpg"
        if not pano_path.is_file():
            print("missing pano", pano_path)
            continue
        pano = cv2.imread(str(pano_path), cv2.IMREAD_COLOR)
        pano_rgb = cv2.cvtColor(pano, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        st = st_map[name]
        pos = np.array(st["translation_m"], dtype=np.float64)
        rel = xyz - pos[None, :]
        dist = np.linalg.norm(rel, axis=1)
        keep = (dist > 0.6) & (dist < 16.0)
        # Keep a deterministic subset around the station for speed.
        idx = np.flatnonzero(keep)
        if len(idx) > 160_000:
            idx = idx[np.linspace(0, len(idx) - 1, 160_000).astype(np.int64)]
        # RMX stores rotation as axis-angle; 1019 uses axis -Z, so the signed
        # rotation about +Z is angle * sign(axis_z) (axis is nearly vertical).
        axis_z = st["rotation_axis"][2]
        signed_angle = st["rotation_angle_deg"] * (1 if axis_z >= 0 else -1)
        frames.append(
            {
                "station": name,
                "pos": pos,
                "theta": signed_angle,
                "rel": rel[idx],
                "rgb": rgb[idx],
                "pano": pano_rgb,
                "W": pano.shape[1],
                "H": pano.shape[0],
            }
        )
        print("ready", name, "points", len(idx), "pano", pano.shape[1], pano.shape[0])
        del pano_rgb

    def score(sign_theta: int, offset: float, horizontal_sign: int, vertical_sign: int):
        correlations = []
        for fr in frames:
            phi = math.radians(sign_theta * fr["theta"] + offset)
            # local pano direction (x=right,y=up,z=forward) -> IRIS world (Z up)
            r_w = horizontal_sign * np.array([-math.sin(phi), math.cos(phi), 0.0])
            u_w = np.array([0.0, 0.0, vertical_sign])
            f_w = np.array([math.cos(phi), math.sin(phi), 0.0])
            # world -> pano local
            x = fr["rel"] @ r_w
            y = fr["rel"] @ u_w
            z = fr["rel"] @ f_w
            # normalize
            n = np.sqrt(x * x + y * y + z * z) + 1e-12
            x, y, z = x / n, y / n, z / n
            lon = np.arctan2(x, z)
            lat = np.arcsin(np.clip(y, -1.0, 1.0))
            u = ((lon / (2 * math.pi) + 0.5) * fr["W"]).astype(np.int32) % fr["W"]
            v = np.clip(
                ((0.5 - lat / math.pi) * fr["H"]).astype(np.int32), 0, fr["H"] - 1
            )
            img_c = fr["pano"][v, u]
            a = fr["rgb"].reshape(-1)
            b = img_c.reshape(-1)
            a = a - a.mean()
            b = b - b.mean()
            denom = np.linalg.norm(a) * np.linalg.norm(b)
            correlations.append(float(np.dot(a, b) / denom) if denom > 1e-9 else 0.0)
        return float(np.mean(correlations)), correlations

    results = []
    started = time.time()
    for sign_theta in (1, -1):
        for offset in range(0, 360, 15):
            for horizontal_sign in (1, -1):
                for vertical_sign in (1, -1):
                    mean, corrs = score(
                        sign_theta, offset, horizontal_sign, vertical_sign
                    )
                    results.append(
                        (
                            mean,
                            sign_theta,
                            offset,
                            horizontal_sign,
                            vertical_sign,
                            corrs,
                        )
                    )
    results.sort(reverse=True, key=lambda item: item[0])
    print(f"elapsed {time.time() - started:.1f}s")
    for item in results[:15]:
        print(
            f"corr={item[0]:.4f} sign={item[1]} offset={item[2]} hs={item[3]} vs={item[4]} per={[round(x, 3) for x in item[5]]}"
        )


if __name__ == "__main__":
    main()
