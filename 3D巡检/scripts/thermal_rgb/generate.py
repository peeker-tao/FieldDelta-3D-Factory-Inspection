from math import cos, sin

import cv2
import numpy as np
from scene import H, W, raster, tri, unit, video

norm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
norm /= np.maximum(1e-8, np.linalg.norm(norm, axis=1)[:, None])
mats = []
for x, y, z in tri.mean(1):
    col = "8094a4"
    if z <= 0.01:
        col = "818e94" if z >= 0 else "384955"
    elif y > 3.4:
        col = "b1bfc5" if y > 4.04 else "546679"
    elif z > 3.3 and y > 2 and abs(x) < 8.8:
        col = "168691" if z < 3.85 else "c89b50" if z < 4.3 else "9eb7c5"
        if abs(x - round(x / 2) * 2) < 0.17:
            col = "354453"
    elif x < -3.35 and y < 1.6:
        col = "566b76" if y > 0.08 else "d5dfe1"
        if y < -0.036:
            col = (
                "304055"
                if z < 1 or z > 2.45
                else "bd632e"
                if z < 2
                else "2bce89"
                if x % 1.29 < 0.95
                else "e43d30"
            )
            if z > 2.45 and y < -0.11:
                col = "157480"
    elif x > 5.99:
        col = (
            "22597a"
            if min(abs(z - a) for a in [0.26, 1.5, 3.54, 3.85]) < 0.09
            else "abbac0"
        )
    elif y > 1.4:
        col = "3a8f9a"
    elif z < 0.42:
        col = "526174"
    elif z > 1.96 and y < -0.39:
        col = "da3720"
    elif (
        z > 1.75
        and abs(x - min([-0.0 - 1.09, 2.15, 5.4], key=lambda a: abs(x - a))) < 0.34
    ):
        col = (
            "0f918b"
            if min(abs(z - a) for a in [1.76, 2.04, 2.39, 3.24]) > 0.08
            else "3c4c55"
        )
    elif min(abs(x - a) for a in [-2.49, 0.75, 4]) < 0.79:
        col = "166aa8" if abs(y) < 0.51 else "268bd1"
    elif min(abs(x - a) for a in [-1.57, 1.67, 4.92]) < 0.22:
        col = "f6a522"
    else:
        col = "347e93" if y > -0.6 else "b1babe" if y < -0.68 else "2d4854"
    mats.append(list(bytes.fromhex(col))[::-1])
mats = np.array(mats)
yy, xx = np.indices((H, W), dtype="f")


def render(i):
    a = (i / 119 - 0.5) * 0.94
    eye = np.array([11 * sin(a), -11 * cos(a), 3.55 + 0.75 * cos(5 * a + 0.8)])
    f = unit(np.array([0, 0.5, 1.85]) - eye)
    right = unit(np.cross(f, [0, 0, 1]))
    down = np.cross(f, right)
    p = (tri - eye) @ np.array([right, down, f]).T
    p[:, :, :2] = p[:, :, :2] / p[:, :, 2:] * 690 + [W / 2, H / 2]
    v = np.column_stack([p.reshape(-1, 9), np.arange(len(p))]).astype("f")
    im = np.full((H, W), -1, "f")
    z = np.full_like(im, 100)
    raster(v.ctypes.data, len(v), im.ctypes.data, z.ctypes.data, W, H)
    n = norm * np.sign(((eye - tri.mean(1)) * norm).sum(1))[:, None]
    bright = (
        0.54
        + 0.52 * np.maximum(0, n @ unit(np.array([-0.34, -0.6, 0.78])))
        + 0.14 * np.maximum(0, n @ unit(np.array([1, -0.5, 0.1])))
    )
    colors = (
        mats * bright[:, None]
        + 45 * np.maximum(0, n @ unit(np.array([-0.23, -0.9, 0.54])))[:, None] ** 14
    )
    out = np.vstack([colors, [55, 48, 44]]).astype("f")[im.astype(int)]
    X, Y, Z = [
        float(eye[j])
        + z
        * (
            float(f[j])
            + (xx - W / 2) * float(right[j]) / 690
            + (yy - H / 2) * float(down[j]) / 690
        )
        for j in range(3)
    ]
    floor = Z < 0.01
    out[floor & (abs(Y + 1.6) < 0.041)] = [34, 179, 240]
    out[floor & (abs(Y + 1.8) < 0.05)] = [27, 39, 46]
    out[floor & (abs(Y + 1.8) < 0.05) & ((X + Y) % 1 < 0.42)] = [40, 189, 243]
    out[(Y > 4.04) & (Z < 1.2)] = [118, 94, 71]
    out[(Y > 4.04) & (abs(Z - 1.21) < 0.04)] = [20, 173, 223]
    out[(Y > 4.04) & (abs(X % 1) < 0.025)] *= 0.74
    out[(Z > 0.23) & (Z < 0.28) & (Y < -0.99) & (Y > -1.01)] = [30, 185, 232]
    for j, x in enumerate([-6.65, -5.36, -4.07]):
        u = X - x
        out[(abs(u) < 0.37) & (Z > 2.99) & (Z < 3.17) & (abs(Y + 0.025) < 0.002)] = [
            42,
            58,
            65,
        ]
        for k in range(j + 1):
            out[
                (abs(u + 0.24 - 0.12 * k) < 0.035)
                & (abs(Z - 3.08) < 0.052)
                & (abs(Y + 0.025) < 0.002)
            ] = [90, 219, 244]
    occ = np.clip(
        (cv2.GaussianBlur(np.minimum(z, 19), (23, 23), 6) - z) * 1.9, -0.38, 0
    )
    out *= (
        1
        + occ
        - 0.46 * floor * np.exp(-(np.maximum(0, abs(Y) - 0.75) ** 2) * 2)
        + 0.028 * np.sin(X * 128 + np.cos(Y * 73) + Z * 89)
    )[:, :, None]
    return cv2.GaussianBlur(out.clip(0, 255).astype("uint8"), (3, 3), 0.49)


if __name__ == "__main__":
    video("pump_RGB.mp4", "rgb", render)
