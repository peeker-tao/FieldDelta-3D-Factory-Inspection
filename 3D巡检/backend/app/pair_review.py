"""Standalone before/after review using only measured points in the comparison ROI."""
import base64
import json
from pathlib import Path

import numpy as np


def _encode(points, colors, origin, limit, seed):
    if len(points) > limit:
        take = np.random.default_rng(seed).choice(len(points), size=limit, replace=False)
        points = points[take]
        if colors is not None:
            colors = colors[take]
    data = np.empty(len(points), dtype=[("xyz", "<f4", 3), ("rgb", "u1", 3)])
    data["xyz"] = points - origin
    data["rgb"] = colors if colors is not None else 0
    return base64.b64encode(data.tobytes()).decode("ascii")


def write_review(target, report, before, after, components):
    roi = np.array(report["roi_m"])
    origin = (roi[:3] + roi[3:]) / 2
    meta = {k: report[k] for k in ("station_name", "comparison_label", "run_id",
            "generated_at", "movement_hints", "voxel_mm", "tolerance_mm", "min_voxels")}
    registration = report["registration"]
    meta.update(origin=origin.tolist(), span=float(np.max(roi[3:] - roi[:3])),
                quality="failed" if (report.get("occupancy") or {}).get("need_rescan") else registration["quality"], p90=registration["residuals"]["p90_m"],
                regions=[], scans=[])
    for points, colors in (before, after):
        keep = ((points >= roi[:3]) & (points <= roi[3:])).all(axis=1)
        meta["scans"].append(_encode(points[keep], colors[keep], origin, 240000, 117))
    for item in report["candidates"]:
        region = {k: item[k] for k in ("id", "type", "label", "center_m",
                  "voxel_count", "observed_extent_m", "pending_reason")}
        region["points"] = _encode(components[item["id"]], None, origin, 30000, 118)
        meta["regions"].append(region)
    template = Path(__file__).with_name("pair_review.html").read_text(encoding="utf8")
    payload = json.dumps(meta, ensure_ascii=True, allow_nan=False).replace("<", r"\u003c")
    target.write_text(template.replace("__INSPECTION__", payload), encoding="utf8")
