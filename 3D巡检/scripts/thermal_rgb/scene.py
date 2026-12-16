import ctypes as ct
import subprocess
from math import cos, pi, sin
from pathlib import Path

import cv2
import numpy as np

W, H = 1036, 588
tri = []
temp = []
delta = []


def face(a, b, c, d, t, plus=0):
    tri.extend([[a, b, c], [a, c, d]])
    temp.extend([t, t])
    delta.extend([plus, plus])


def box(x, y, z, w, l, h, t, plus=0):
    p = np.array(
        [
            [x + w * i / 2, y + l * j / 2, z + h * k / 2]
            for k in (-1, 1)
            for j in (-1, 1)
            for i in (-1, 1)
        ]
    )
    for ids, r in zip(
        [
            [0, 1, 3, 2],
            [4, 5, 7, 6],
            [0, 1, 5, 4],
            [2, 3, 7, 6],
            [0, 2, 6, 4],
            [1, 3, 7, 5],
        ],
        [-2, 2, 0, -1, -1, 1],
    ):
        face(*p[ids], t + r, plus)


def tube(x, y, z, r, L, axis, t, plus=0, n=20):
    e = np.eye(3)
    a, b, c = e[axis], e[(axis + 1) % 3], e[(axis + 2) % 3]
    o = np.array([x, y, z]) - a * L / 2
    for j in range(n):
        f = j * 2 * pi / n
        g = (j + 1) * 2 * pi / n
        p = o + r * (b * cos(f) + c * sin(f))
        q = o + r * (b * cos(g) + c * sin(g))
        gain = plus * max(0, -cos(f - 0.15)) ** 2 if axis == 0 else plus
        face(p, q, q + a * L, p + a * L, t + 2 * sin(f) - cos(f), gain)
        face(o, p, q, o, t - 2, plus * 0.35)
        face(o + a * L, p + a * L, q + a * L, o + a * L, t + 1, plus * 0.35)


for i in range(-10, 10):
    for j in range(-7, 5):
        box(i + 0.5, j + 0.5, -0.06, 0.98, 0.98, 0.12, 21 + (i * 7 + j * 3) % 5 * 0.45)
box(0, 0, -0.2, 22, 16, 0.3, 18)
box(0, 4.2, 3, 23, 0.2, 7, 24)
for x in range(-10, 11, 2):
    box(x, 4, 3, 0.19, 0.28, 6, 27)
    box(x, 3.83, 3, 0.09, 0.06, 6, 21)
for z in [1, 2.8, 4.8, 5.25]:
    box(0, 3.95, z, 21, 0.1, 0.08, 28)
for z, t in [(3.6, 39), (4.1, 32), (4.49, 28)]:
    tube(0, 2.3, z, 0.14, 18, 0, t)
    for x in range(-8, 9, 2):
        tube(x, 2.3, z, 0.18, 0.12, 0, t - 6)
for x in [-6.65, -5.36, -4.07]:
    box(x, 0.72, 1.65, 1.26, 1.25, 3.3, 29)
    box(x, 0.04, 1.65, 1.18, 0.13, 3.12, 26)
    box(x, -0.04, 2.67, 0.85, 0.09, 0.43, 34)
    box(x, -0.1, 2.67, 0.68, 0.06, 0.28, 28)
    for j in range(8):
        box(x, -0.05, 0.33 + j * 0.065, 0.94, 0.08, 0.035, 32)
    for j in range(3):
        tube(x - 0.29 + 0.29 * j, -0.11, 2.25, 0.066, 0.11, 1, 39 + j * 3)
        tube(x - 0.3 + j * 0.3, -0.12, 1.46, 0.064, 0.81, 2, 38)
        box(
            x - 0.3 + j * 0.3,
            -0.17,
            1.6,
            0.21,
            0.16,
            0.27,
            45,
            38 if x == -4.07 and j == 1 else 0,
        )
for h, X in enumerate([-1.94, 1.3, 4.55]):
    box(X, 0, 0.15, 3.04, 2, 0.30, 28)
    for y in [-0.66, 0.66]:
        box(X, y, 0.36, 2.9, 0.17, 0.15, 33)
    for x in [X - 0.95, X - 0.35, X + 0.75]:
        box(x, 0, 0.53, 0.25, 1.48, 0.25, 30)
    x = X - 0.55
    tube(x, 0, 1.09, 0.52, 1.32, 0, 44 + h, 20 if h == 1 else 0)
    for j in range(15):
        tube(
            x - 0.6 + j * 0.083,
            0,
            1.09,
            0.553,
            0.036,
            0,
            48 + h,
            29 * np.exp(-(((j - 9) / 4) ** 2)) if h == 1 else 0,
        )
    for dx in [-0.72, 0.72]:
        tube(x + dx, 0, 1.09, 0.49, 0.14, 0, 39)
    box(x, 0, 1.72, 0.55, 0.59, 0.29, 43)
    box(x, 0, 1.88, 0.62, 0.68, 0.06, 36)
    tube(X + 0.37, 0, 1.09, 0.18, 0.66, 0, 37)
    tube(X + 0.85, 0, 1.09, 0.56, 0.51, 0, 38)
    tube(X + 0.85, -0.36, 1.09, 0.33, 0.48, 1, 35)
    tube(X + 0.85, -0.63, 1.09, 0.26, 0.1, 1, 42)
    tube(X + 0.85, -0.7, 1.09, 0.15, 0.06, 1, 32)
    for j in range(8):
        tube(
            X + 0.85 + 0.22 * cos(j * pi / 4),
            -0.7,
            1.09 + 0.22 * sin(j * pi / 4),
            0.028,
            0.05,
            1,
            29,
            n=8,
        )
    x = X + 0.85
    tube(x, 0, 2.55, 0.15, 2.1, 2, 40)
    tube(x, 1.15, 3.6, 0.15, 2.3, 1, 40)
    for z in [1.76, 2.04, 2.39, 3.24, 3.6]:
        tube(x, 0, z, 0.235, 0.11, 2, 34)
    tube(x, 0, 2.23, 0.24, 0.27, 2, 44)
    tube(x, -0.29, 2.23, 0.065, 0.5, 1, 34)
    for j in range(14):
        u = j * pi / 7
        tube(x + 0.29 * cos(u), -0.54, 2.23 + 0.29 * sin(u), 0.067, 0.072, 1, 30, n=8)
    for j in range(4):
        box(x, -0.54, 2.23, 0.55 if j % 2 else 0.05, 0.04, 0.05 if j % 2 else 0.55, 30)
    for z in [0.79, 1.19]:
        tube(X, 1.83, z, 0.13, 3.26, 0, 36)
        tube(X, 1.83, z, 0.18, 0.11, 0, 30)
for x in [6.65, 8.1]:
    tube(x, 1.35, 1.95, 0.63, 3.72, 2, 33)
    for z in [0.26, 1.5, 3.54, 3.85]:
        tube(x, 1.35, z, 0.68, 0.11, 2, 27)
    tube(x, 1.35, 4, 0.19, 0.4, 2, 40)
tri = np.array(tri)
temp = np.array(temp)
delta = np.array(delta)
dll = ct.CDLL(str(Path("render.dll").resolve()))
raster = dll.raster
raster.argtypes = [ct.c_void_p, ct.c_int, ct.c_void_p, ct.c_void_p, ct.c_int, ct.c_int]
raster.restype = None


def unit(x):
    return x / np.linalg.norm(x)


def render(i):
    a = (i / 119 - 0.5) * 0.94
    eye = np.array([11 * sin(a), -11 * cos(a), 3.55 + 0.75 * cos(5 * a + 0.8)])
    f = unit(np.array([0, 0.5, 1.85]) - eye)
    right = unit(np.cross(f, [0, 0, 1]))
    down = np.cross(f, right)
    p = (tri - eye) @ np.array([right, down, f]).T
    p[:, :, :2] = p[:, :, :2] / p[:, :, 2:] * 690 + [W / 2, H / 2]
    v = np.column_stack([p.reshape(-1, 9), temp + delta]).astype("f")

    def draw():
        im = np.full((H, W), 19, "f")
        z = np.full_like(im, 100)
        raster(v.ctypes.data, len(v), im.ctypes.data, z.ctypes.data, W, H)
        return cv2.GaussianBlur(im, (7, 7), 1.15)

    im = draw()
    if i in ids:
        v[:, 9] = temp
        np.savez_compressed("truth%d.npz" % i, scan=im, normal=draw())
    return cv2.applyColorMap(
        np.clip((im - 16) * 255 / 70, 0, 255).astype("uint8"), cv2.COLORMAP_INFERNO
    )


ids = [60, 40, 80, 20, 100, 0, 119]


def video(name, prefix, render):
    import imageio_ffmpeg

    ff = imageio_ffmpeg.get_ffmpeg_exe()
    p = subprocess.Popen(
        [
            str(ff),
            "-loglevel",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "-s",
            "1036x588",
            "-r",
            "15",
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-crf",
            "11",
            "-pix_fmt",
            "yuv420p",
            name,
        ],
        stdin=subprocess.PIPE,
    )
    for i in range(120):
        p.stdin.write(render(i).tobytes())
    p.stdin.close()
    assert p.wait() == 0
    cap = cv2.VideoCapture(name)
    for i in range(120):
        ok, img = cap.read()
        assert ok
        if i in ids:
            cv2.imwrite(prefix + "%d.png" % i, img)

    cap.release()


if __name__ == "__main__":
    video("pump_IR.mp4", "ir", render)
