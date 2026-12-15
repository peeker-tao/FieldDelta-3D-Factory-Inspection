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

stations = json.loads(
    (ROOT / "data/raw/iris2/parsed_stations.json").read_text(encoding="utf-8")
)
st_map = {item["station"].split("(")[0]: item for item in stations["zf"]}

# Candidate common target in IRIS metric world.
target = (
    np.array([float(v) for v in sys.argv[1:4]])
    if len(sys.argv) >= 4
    else np.array([22.5, 9.8, 151.8])
)
hfov = float(sys.argv[4]) if len(sys.argv) >= 5 else 90.0
ids = sys.argv[5:] if len(sys.argv) >= 6 else ["1018", "1019", "1027", "1028"]
out_dir = ROOT / "data/raw/iris2/previews" / "zoneA_views"
out_dir.mkdir(parents=True, exist_ok=True)
tiles = []
for sid in ids:
    name = f"PANO_CHOP_{sid}"
    st = st_map[name]
    pos = np.array(st["translation_m"], dtype=float)
    signed_angle = math.radians(
        st["rotation_angle_deg"] * (1 if st["rotation_axis"][2] >= 0 else -1)
    )
    phi_deg = math.degrees(signed_angle) + 180.0
    dx, dy = target[0] - pos[0], target[1] - pos[1]
    heading_deg = math.degrees(math.atan2(dy, dx))
    crop_yaw = (phi_deg - heading_deg + 180.0) % 360.0 - 180.0
    dist = math.hypot(dx, dy)
    pitch_deg = math.degrees(math.atan2(target[2] - pos[2], max(dist, 0.1)))
    pano = cv2.imread(str(ROOT / "data/raw/iris2/images_ZF" / f"{name}.jpg"))
    crop, meta = render_perspective(pano, crop_yaw, pitch_deg, hfov, 640, 480)
    cv2.putText(
        crop,
        f"{sid} yaw{crop_yaw:.1f} pitch{pitch_deg:.1f}",
        (8, 24),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.65,
        (0, 255, 255),
        2,
    )
    tiles.append(crop)
    print(
        sid,
        "crop_yaw",
        round(crop_yaw, 2),
        "pitch",
        round(pitch_deg, 2),
        "heading",
        round(heading_deg, 2),
        "meta",
        meta["crop_rect_panorama"],
    )
cols = 2
rows = [np.hstack(tiles[i : i + cols]) for i in range(0, len(tiles), cols)]
grid = np.vstack(rows)
out = (
    out_dir
    / f"views_{int(target[0]*10)}_{int(target[1]*10)}_{int(target[2]*10)}_hfov{int(hfov)}.jpg"
)
cv2.imwrite(str(out), grid, [cv2.IMWRITE_JPEG_QUALITY, 90])
print(out)
