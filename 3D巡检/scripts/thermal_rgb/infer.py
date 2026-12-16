"""Frozen VGGT, RGB frames only. Pass the official model.pt as the first argument."""

import hashlib
import sys
import time
from pathlib import Path

import numpy as np
import torch
from vggt.models.vggt import VGGT
from vggt.utils.load_fn import load_and_preprocess_images
from vggt.utils.pose_enc import pose_encoding_to_extri_intri

train = [60, 40, 80, 20, 100, 0, 119]
torch.set_num_threads(10)
checkpoint = Path(sys.argv[1])
with checkpoint.open("rb") as f:
    assert (
        hashlib.file_digest(f, "sha256").hexdigest()
        == "d15bf50a8615c8225ed48b51ea5cac673d82442ec0309036df555a053253afe0"
    )
weights = torch.load(checkpoint, map_location="cpu", weights_only=True, mmap=True)
model = VGGT(enable_point=False, enable_track=False)
model.load_state_dict(
    {
        k: v
        for k, v in weights.items()
        if not k.startswith(("track_head.", "point_head."))
    },
    strict=True,
)
del weights
model.eval()
dest = Path(".")
files = ["rgb%d.png" % i for i in train]
tensor = load_and_preprocess_images(files, mode="crop")
print("running", "RGB", tensor.shape, flush=True)
start = time.perf_counter()
with torch.inference_mode():
    pred = model(tensor)
    E, K = pose_encoding_to_extri_intri(pred["pose_enc"], tensor.shape[-2:])
seconds = time.perf_counter() - start
np.savez_compressed(
    dest / "camera_depth_cache.npz",
    extrinsics=E[0].numpy(),
    intrinsics=K[0].numpy(),
    depth=pred["depth"][0, ..., 0].numpy(),
    depth_confidence=pred["depth_conf"][0].numpy(),
    frames=[p for p in train],
    seconds=seconds,
)
print("RGB", seconds, flush=True)
del pred
