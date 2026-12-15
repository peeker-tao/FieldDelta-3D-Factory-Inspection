from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import iris2_geometry as g
from backend.app import metric_localization as ml

crop_manifest = json.loads(
    (ROOT / "data/raw/iris2/crops/crop_manifest.json").read_text(encoding="utf-8")
)
stations = g.load_station_map()
cameras = [
    g.build_metric_camera(crop, stations[crop["station"]])
    for crop in crop_manifest["crops"]
]
# Load a 2M LiDAR sample for quick probing.
mem, _ = g.load_lidar_memmap()
rng = np.random.default_rng(20260429)
idx = np.sort(rng.choice(len(mem), size=2_000_000, replace=False))
sample = mem[idx]
lidar = (
    np.stack([sample["x"], sample["y"], sample["z"]], axis=1).astype(np.float64)
    / 1000.0
)

pairs = []
args = sys.argv[1:]
if args:
    # args: frame u v [frame u v ...]
    for i in range(0, len(args), 3):
        frame = int(args[i])
        u, v = float(args[i + 1]), float(args[i + 2])
        hit = ml.localize_pixel(lidar, {"metric_camera": cameras[frame]}, frame, u, v)
        print(
            f"frame {frame} pixel {u},{v}: ok={hit.ok} reason={hit.reason} point={hit.hit.get('point_iris_m')} quality={hit.quality}"
        )
        print(json.dumps(hit.public(), ensure_ascii=False))
else:
    for frame in range(len(cameras)):
        crop = crop_manifest["crops"][frame]
        print("frame", frame, crop["station"], "crop", crop["file"])
