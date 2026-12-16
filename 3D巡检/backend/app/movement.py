"""Conservative translation hypotheses on accepted connected components."""
import cv2
import numpy as np


def assign_components(regions, added, removed):
    """Match exact PLY slices to region IDs. Added vertices precede removed ones."""
    clouds = {}
    offset = 0
    for kind, points in (("added", added), ("removed", removed)):
        pos = 0
        for item in regions:
            if item["kind"] != kind:
                continue
            count = item["voxel_count"]
            cloud = points[pos:pos + count]
            if len(cloud) != count or not np.allclose(
                cloud.mean(axis=0, dtype=np.float64), item["center_m"], atol=1.1e-4, rtol=0
            ):
                raise ValueError("变化点与候选区域不一致")
            clouds[item["id"]] = cloud
            item["ply_offset"] = offset + pos
            item["observed_extent_m"] = np.ptp(cloud, axis=0).round(4).tolist()
            pos += count
        if pos != len(points):
            raise ValueError("变化点未完整分配")
        offset += len(points)
    return clouds


def _shape(cloud):
    points = cloud - cloud.mean(axis=0, dtype=np.float64)
    centered = np.ascontiguousarray(points, dtype=np.float32)
    return centered, cv2.flann_Index(centered, {"algorithm": 1, "trees": 1})


def _coverage(source, index, radius):
    _, squared = index.knnSearch(source, 1, params={"checks": -1})
    return float(np.mean(squared[:, 0] <= radius ** 2))


def suggest_moves(regions, clouds, voxel_m, *, enabled=True):
    """Pair only mutually unique, similarly sampled shapes. Never confirm identity."""
    if not enabled:
        return []
    candidates = []
    for r in regions:
        visibility = r.get("visibility") or {}
        if (r.get("pending_review") or visibility.get("status") != "visible"
                or visibility.get("baseline_visible") is not True
                or visibility.get("rescan_visible") is not True
                or r["voxel_count"] < 32):
            continue
        extent = np.asarray(r["observed_extent_m"])
        if np.count_nonzero(extent >= 3 * voxel_m) >= 2:
            candidates.append(r)
    if len(candidates) > 100:
        return []
    shapes = {}
    edges = []
    radius = 1.75 * voxel_m
    for old in (r for r in candidates if r["kind"] == "removed"):
        for new in (r for r in candidates if r["kind"] == "added"):
            counts = old["voxel_count"], new["voxel_count"]
            if min(counts) < 0.65 * max(counts):
                continue
            a, b = (np.asarray(r["observed_extent_m"]) for r in (old, new))
            if np.any(abs(a - b) > 2 * voxel_m + 0.12 * np.maximum(a, b)):
                continue
            for item in (old, new):
                key = item["id"]
                if key not in shapes:
                    shapes[key] = _shape(clouds[key])
            x, xi = shapes[old["id"]]
            y, yi = shapes[new["id"]]
            score = min(_coverage(x, yi, radius), _coverage(y, xi, radius))
            if score >= 0.65:
                edges.append((score, old, new))
    moves = []
    for score, old, new in edges:
        if score < 0.85 or any(
            (other_old is old or other_new is new) and (other_old is not old or other_new is not new)
            and other_score >= score - 0.12
            for other_score, other_old, other_new in edges
        ):
            continue
        delta = np.asarray(new["center_m"]) - old["center_m"]
        moves.append({
            "removed_region_id": old["id"], "added_region_id": new["id"],
            "delta_m": delta.round(4).tolist(),
            "displacement_m": round(float(np.linalg.norm(delta)), 4),
            "shape_overlap": round(score, 4), "match_radius_m": round(radius, 6),
            "status": "疑似平移，待人工核对物体身份",
        })
    return moves
