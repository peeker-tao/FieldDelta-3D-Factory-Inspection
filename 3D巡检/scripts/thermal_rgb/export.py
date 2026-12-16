import numpy as np

p = np.load("vggt_cloud.npy")
assert np.isfinite(p).all()
fields = [
    "x",
    "y",
    "z",
    "red",
    "green",
    "blue",
    "temperature",
    "baseline",
    "delta_t",
    "frame",
]
dtype = list(zip(fields, ["<f4"] * 3 + ["u1"] * 3 + ["<f4"] * 3 + ["u1"]))
v = np.empty(len(p), dtype=dtype)
for key, j in zip(fields[:8], [0, 1, 2, 5, 6, 7, 8, 9]):
    v[key] = p[:, j]
v["delta_t"] = p[:, 8] - p[:, 9]
v["frame"] = np.load("camera_depth_cache.npz")["frames"][p[:, 4].astype(int)]
with open("pump_RGB_T.ply", "wb") as f:
    head = (
        "ply\nformat binary_little_endian 1.0\ncomment simulation RGB VGGT relative units\nelement vertex %d\n"
        % len(v)
    )
    for k, t in dtype:
        head += "property " + ("uchar" if t == "u1" else "float") + " " + k + "\n"
    f.write((head + "end_header\n").encode())
    v.tofile(f)
print(len(v))
