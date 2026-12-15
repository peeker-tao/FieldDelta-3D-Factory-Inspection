from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import iris2_geometry as g

mem, offset = g.load_lidar_memmap()
rng = np.random.default_rng(1)
idx = np.sort(rng.choice(len(mem), size=900_000, replace=False))
s = mem[idx]
xyz = np.stack([s["x"], s["y"], s["z"]], axis=1).astype(float) / 1000.0
rgb = np.stack([s["red"], s["green"], s["blue"]], axis=1)
st = g.load_station_map()
names = ["1018", "1019", "1027", "1028"]
pts = [(n, np.array(st[f"PANO_CHOP_{n}"]["translation_m"])) for n in names]
allp = np.vstack([xyz] + [p[None] for _, p in pts])
mn = allp[:, :2].min(0) - 0.5
mx = allp[:, :2].max(0) + 0.5
W = H = 1200
sc = min((W - 40) / (mx[0] - mn[0]), (H - 40) / (mx[1] - mn[1]))
img = np.zeros((H, W, 3), np.uint8)
uv = ((xyz[:, :2] - mn) * sc + np.array([20, 20])).astype(int)
ok = (uv[:, 0] >= 0) & (uv[:, 0] < W) & (uv[:, 1] >= 0) & (uv[:, 1] < H)
uv = uv[ok]
col = rgb[ok]
# sort by height so high points are drawn later? keep RGB
img[uv[:, 1], uv[:, 0]] = col[:, ::-1]
for n, p in pts:
    center = (int((p[0] - mn[0]) * sc + 20), int((p[1] - mn[1]) * sc + 20))
    cv2.circle(img, center, 9, (255, 255, 255), -1)
    cv2.putText(
        img,
        n,
        (center[0] + 12, center[1] + 6),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.8,
        (255, 255, 255),
        2,
    )
# grid ticks every 1m
for x in range(int(np.ceil(mn[0])), int(np.floor(mx[0])) + 1):
    px = int((x - mn[0]) * sc + 20)
    cv2.line(img, (px, 20), (px, H - 20), (60, 60, 60), 1)
    cv2.putText(
        img, str(x), (px + 2, H - 24), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (200, 200, 200), 1
    )
for y in range(int(np.ceil(mn[1])), int(np.floor(mx[1])) + 1):
    py = int((y - mn[1]) * sc + 20)
    cv2.line(img, (20, py), (W - 20, py), (60, 60, 60), 1)
    cv2.putText(
        img, str(y), (22, py - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (200, 200, 200), 1
    )
out = ROOT / "data/raw/iris2/previews/_topdown_zoneA.png"
cv2.imwrite(str(out), img)
print(out, mn, mx)
