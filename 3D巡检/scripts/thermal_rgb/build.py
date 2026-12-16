import base64
import json
from pathlib import Path

import cv2
import numpy as np


def enc(b):
    return base64.b64encode(b).decode()


a = np.load("camera_depth_cache.npz")
lut = cv2.applyColorMap(np.arange(256, dtype="uint8"), cv2.COLORMAP_INFERNO)[:, 0]
frames = []
points = []
check = []
for i, id in enumerate(a["frames"]):
    im = cv2.imread("ir%d.png" % id)
    img = cv2.resize(im, (518, 294), interpolation=cv2.INTER_AREA)
    rgb = cv2.resize(
        cv2.imread("rgb%d.png" % id), (518, 294), interpolation=cv2.INTER_AREA
    )
    # Synthetic cameras share the same pixels and shutter time.
    matrices = np.load("truth%d.npz" % id)
    heat, normal = [
        cv2.resize(matrices[name], (518, 294), interpolation=cv2.INTER_AREA)
        for name in ("scan", "normal")
    ]
    idx = np.rint((heat - 16) * 255 / 70).clip(0, 255).astype("uint8")
    E = a["extrinsics"][i]
    K = a["intrinsics"][i]
    z = a["depth"][i]
    conf = a["depth_confidence"][i]
    y, x = np.indices(z.shape)
    keep = (z > 0) & np.isfinite(z) & (conf >= np.percentile(conf, 10))
    y, x = np.where(keep)
    xyz = (
        np.column_stack([x, y, np.ones(len(x))]) @ np.linalg.inv(K).T * z[y, x, None]
        - E[:, 3]
    ) @ E[:, :3]
    # Crop in a tilted frame for this pump room. Keep the RGB camera axes for export.
    X, Y, Z = xyz.T
    Y1 = 0.979 * Y - 0.204 * (Z - 1)
    Z1 = 0.204 * Y + 0.979 * (Z - 1)
    xyz = np.column_stack([X, Y, Z - 1])
    keep = (abs(X) < 0.68) & (Y1 > -0.253) & (Y1 < 0.212) & (Z1 > -0.20) & (Z1 < 0.238)
    xyz, x, y = xyz[keep], x[keep], y[keep]
    rows = {}
    for t in range(54, 87):
        mask = np.uint8(heat >= t)
        n, l, s, c = cv2.connectedComponentsWithStats(
            cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), "uint8"))
        )
        regs = []
        for j in range(1, n):
            region = (l == j) & (mask > 0)
            if region.sum() < 16:
                continue
            cand = np.where(region[y, x])[0]
            if not len(cand):
                continue
            pick = cand[np.argmin((x[cand] - c[j, 0]) ** 2 + (y[cand] - c[j, 1]) ** 2)]
            regs.append(
                dict(
                    box=s[j, :4].tolist(),
                    rise=round(float((heat - normal)[region].max()), 1),
                    area=int(region.sum()),
                    peak=round(float(heat[region].max()), 1),
                    avg=round(float(heat[region].mean()), 1),
                    idx=sum(map(len, points)) + int(pick),
                )
            )
        rows[t] = sorted(regs, key=lambda r: r["box"][0])
    points.append(
        np.column_stack(
            [
                xyz,
                idx.reshape(z.shape)[y, x],
                np.full(len(x), i),
                rgb[y, x, ::-1],
                heat[y, x],
                normal[y, x],
            ]
        )
    )
    frames.append(
        dict(
            id=int(id),
            rgb="data:image/jpeg;base64," + enc(cv2.imencode(".jpg", rgb)[1]),
            url="data:image/png;base64," + enc(cv2.imencode(".png", img)[1]),
            rows=rows,
        )
    )
    check.append(dict(frame=int(id), regions=rows[58]))
    print(id, check[-1])
p = np.vstack(points)
o = np.array([0, 0, 0])
scale = 1.54
print(len(p), o, scale, np.percentile(p[:, :3], [0, 1, 99, 100], axis=0))
np.save("vggt_cloud.npy", p)
p[:, :3] = np.clip(np.round((p[:, :3] - o) * 10000 / scale), -32000, 32000)
d = dict(
    frames=frames,
    pts=enc(p[:, :5].astype("<i2")),
    rgb=enc(p[:, 5:8].astype("uint8")),
    sec=round(float(a["seconds"]), 1),
    colors=["#%02x%02x%02x" % tuple(row[::-1]) for row in lut],
)
Path("check.json").write_text(json.dumps(check, indent=2))
Path("data.js").write_text("const data=" + json.dumps(d, separators=(",", ":")) + ";")
