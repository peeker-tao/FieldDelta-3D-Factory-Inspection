"""Render the same viewpoint for VGGT filter presets and write a comparison report.

Panels:
1. Before: existing fixed cloud_refined.ply (previous optimization result)
2. Balanced preset (5% cross-view tolerance, >=1 supporting view, density >=20)
3. Complete preset (15% tolerance, min support 0; single-view points low opacity,
   conflicting points tinted orange)

Uses the exported candidate planes (xyz/rgb/density/errs/frames) and exactly the
same filter rules as the front-end.  Outputs same-viewpoint overview/close-up
sheets and individual images under data/scenes/iris2-zoneA-valve/experiments/.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SCENE_DIR = ROOT / "data/scenes/iris2-zoneA-valve"
OUT_DIR = SCENE_DIR / "experiments"
TARGET_IRIS = np.array([22.6695, 9.8683, 151.8018])
ORIGIN = np.array([23.1589825, 12.29081165, 150.38855])
BG = 18


def iris_to_display(point: np.ndarray) -> np.ndarray:
    return np.array(
        [point[0] - ORIGIN[0], point[2] - ORIGIN[2], -(point[1] - ORIGIN[1])]
    )


def load_binary_ply(path: Path) -> tuple[np.ndarray, np.ndarray]:
    with path.open("rb") as handle:
        header_lines = []
        while True:
            line = handle.readline()
            if not line:
                raise ValueError(f"PLY 缺少 end_header: {path}")
            header_lines.append(line.decode("ascii", errors="replace").strip())
            if header_lines[-1] == "end_header":
                break
        header = "\n".join(header_lines)
        vertex_count = 0
        props: list[tuple[str, str]] = []
        in_vertex = False
        for line in header_lines:
            parts = line.split()
            if not parts:
                continue
            if parts[0] == "element":
                in_vertex = parts[1] == "vertex"
                if in_vertex:
                    vertex_count = int(parts[2])
            elif in_vertex and parts[0] == "property" and len(parts) >= 3:
                props.append((parts[2], parts[1]))
        if "binary_little_endian" not in header:
            raise ValueError("仅支持二进制 PLY")
        type_map = {
            "float": "<f4",
            "double": "<f8",
            "uchar": "u1",
            "uint8": "u1",
            "int": "<i4",
        }
        dtype = np.dtype([(name, type_map.get(kind, "<f4")) for name, kind in props])
        data = np.frombuffer(
            handle.read(vertex_count * dtype.itemsize), dtype=dtype, count=vertex_count
        )
        xyz = np.stack([data["x"], data["y"], data["z"]], axis=1).astype(np.float64)
        if all(name in data.dtype.names for name in ("red", "green", "blue")):
            rgb = np.stack([data["red"], data["green"], data["blue"]], axis=1).astype(
                np.uint8
            )
        else:
            rgb = np.full((len(xyz), 3), 190, dtype=np.uint8)
        return xyz, rgb


def load_candidates():
    meta = json.loads(
        (SCENE_DIR / "vggt_candidates_meta.json").read_text(encoding="utf-8")
    )
    raw = (SCENE_DIR / "vggt_candidates.bin").read_bytes()
    count = meta["count"]
    planes = {}
    for item in meta["arrays"]:
        components = int(item["components"])
        arr = np.frombuffer(
            raw,
            dtype=np.dtype(item["dtype"]),
            count=count * components,
            offset=int(item["offset"]),
        )
        planes[item["name"]] = arr.reshape(count, components) if components > 1 else arr
    return meta, planes


def filter_points(
    meta: dict, planes: dict, tolerance: float, min_support: int, min_neighbors: int
):
    count = int(meta["count"])
    errs = planes["errs"].astype(np.int32)
    density = planes["density"].astype(np.int32)
    tol_code = int(round(max(0.0, min(1.0, tolerance)) * 65534.0))
    valid = errs != 65535
    observed = valid.sum(axis=1)
    support = (valid & (errs <= tol_code)).sum(axis=1)
    isolated = density < int(min_neighbors)
    allowed = (
        support >= max(int(min_support), 1)
        if int(min_support) >= 1
        else np.ones(count, dtype=bool)
    )
    visible = allowed & ~isolated
    supported = visible & (support >= 1)
    conflict = visible & (support == 0) & (observed > 0)
    single = visible & (support == 0) & (observed == 0)
    return {
        "visible": visible,
        "supported": supported,
        "single": single,
        "conflict": conflict,
        "stats": {
            "visible": int(visible.sum()),
            "supported": int(supported.sum()),
            "single_view": int(single.sum()),
            "conflict": int(conflict.sum()),
            "isolated_dropped": int(isolated.sum()),
        },
    }


def render_points(
    xyz: np.ndarray,
    rgb: np.ndarray,
    alpha: np.ndarray | None,
    eye: np.ndarray,
    target: np.ndarray,
    width: int = 720,
    height: int = 540,
    fov_deg: float = 42.0,
    point_px: int = 2,
) -> np.ndarray:
    canvas = np.full((height, width, 3), BG, dtype=np.uint8)
    if len(xyz) == 0:
        return canvas
    forward = target - eye
    forward /= np.linalg.norm(forward)
    up = np.array([0.0, 1.0, 0.0])
    right = np.cross(forward, up)
    right /= np.linalg.norm(right)
    up2 = np.cross(right, forward)
    rel = xyz - eye[None, :]
    x = rel @ right
    y = rel @ up2
    z = rel @ forward
    f = (height / 2.0) / math.tan(math.radians(fov_deg) / 2.0)
    u = f * x / np.maximum(z, 1e-6) + width / 2.0
    v = height / 2.0 - f * y / np.maximum(z, 1e-6)
    inside = (
        (z > 0.05)
        & (u >= point_px)
        & (u < width - point_px)
        & (v >= point_px)
        & (v < height - point_px)
    )
    if not inside.any():
        return canvas
    u, v, z, c = u[inside], v[inside], z[inside], rgb[inside].astype(np.float32)
    if alpha is not None:
        a = alpha[inside].astype(np.float32)[:, None]
        c = c * a + BG * (1.0 - a)
    c = np.clip(c, 0, 255).astype(np.uint8)
    order = np.argsort(-z)
    u, v, c = u[order], v[order], c[order]
    ui = np.rint(u).astype(np.int32)
    vi = np.rint(v).astype(np.int32)
    for dx in range(point_px):
        for dy in range(point_px):
            canvas[vi + dy, ui + dx] = c[:, ::-1]
    return canvas


def label(image: np.ndarray, lines: list[str]) -> np.ndarray:
    out = image.copy()
    y = 26
    for line in lines:
        cv2.putText(
            out,
            line,
            (12, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (235, 245, 248),
            2,
            cv2.LINE_AA,
        )
        y += 24
    return out


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    meta, planes = load_candidates()
    xyz = planes["xyz"].astype(np.float64)
    rgb = planes["rgb"]
    presets = {p["id"]: p for p in meta["presets"]}
    # Existing fixed cloud (before this tunable filter UI).
    before_xyz, before_rgb = load_binary_ply(SCENE_DIR / "cloud_refined.ply")
    # Preset point selections.
    balanced = filter_points(
        meta,
        planes,
        presets["balanced"]["cross_view_tolerance"],
        presets["balanced"]["min_support"],
        presets["balanced"]["min_neighbors"],
    )
    complete = filter_points(
        meta,
        planes,
        presets["complete"]["cross_view_tolerance"],
        presets["complete"]["min_support"],
        presets["complete"]["min_neighbors"],
    )
    target = iris_to_display(TARGET_IRIS)
    views = {
        "overview": target + np.array([1.9, 1.25, 1.7]),
        "closeup": target + np.array([1.05, 0.72, 1.0]),
    }

    def build_balanced_panel(eye: np.ndarray) -> np.ndarray:
        mask = balanced["supported"]
        return render_points(xyz[mask], rgb[mask], None, eye, target)

    def build_complete_panel(eye: np.ndarray) -> np.ndarray:
        parts_xyz, parts_rgb, parts_alpha = [], [], []
        for mask, tint, opacity in (
            (complete["supported"], None, 1.0),
            (complete["single"], None, 0.30),
            (complete["conflict"], np.array([255, 132, 64]), 0.55),
        ):
            if not mask.any():
                continue
            pts = xyz[mask]
            cols = rgb[mask].astype(np.float32)
            if tint is not None:
                cols = cols * 0.30 + tint[None, :] * 0.70
            parts_xyz.append(pts)
            parts_rgb.append(np.clip(cols, 0, 255).astype(np.uint8))
            parts_alpha.append(np.full(len(pts), opacity, dtype=np.float32))
        if not parts_xyz:
            return render_points(
                np.zeros((0, 3)), np.zeros((0, 3), dtype=np.uint8), None, eye, target
            )
        return render_points(
            np.concatenate(parts_xyz),
            np.concatenate(parts_rgb),
            np.concatenate(parts_alpha),
            eye,
            target,
        )

    def build_before_panel(eye: np.ndarray) -> np.ndarray:
        return render_points(before_xyz, before_rgb, None, eye, target)

    stats = {
        "before": {"points": int(len(before_xyz))},
        "balanced": balanced["stats"],
        "complete": complete["stats"],
    }
    for view_name, eye in views.items():
        panels = [
            label(
                build_before_panel(eye),
                [
                    "Before: existing fixed filtered cloud",
                    f"points {len(before_xyz):,}",
                ],
            ),
            label(
                build_balanced_panel(eye),
                [
                    "Balanced preset (tol 5%, support >=1, density >=20)",
                    f"visible {balanced['stats']['visible']:,}",
                ],
            ),
            label(
                build_complete_panel(eye),
                [
                    "Complete preset (tol 15%, support 0, density 0)",
                    f"visible {complete['stats']['visible']:,} | single {complete['stats']['single_view']:,} | conflict {complete['stats']['conflict']:,}",
                    "grey=single-view low alpha, orange=conflict",
                ],
            ),
        ]
        sheet = np.hstack(panels)
        path = OUT_DIR / f"vggt_presets_{view_name}.jpg"
        cv2.imwrite(str(path), sheet, [cv2.IMWRITE_JPEG_QUALITY, 92])
        # Individual images
        for name, panel in zip(("before", "balanced", "complete"), panels):
            cv2.imwrite(
                str(OUT_DIR / f"vggt_preset_{view_name}_{name}.jpg"),
                panel,
                [cv2.IMWRITE_JPEG_QUALITY, 92],
            )
        # Detail crop around the valve target (image centre) upscaled 2x.
        w, h = panels[0].shape[1], panels[0].shape[0]
        cw, ch = 300, 240
        x0, y0 = (w - cw) // 2, (h - ch) // 2
        crops = [
            cv2.resize(
                panel[y0 : y0 + ch, x0 : x0 + cw],
                (cw * 2, ch * 2),
                interpolation=cv2.INTER_NEAREST,
            )
            for panel in panels
        ]
        detail_path = OUT_DIR / f"vggt_presets_{view_name}_detail.jpg"
        cv2.imwrite(str(detail_path), np.hstack(crops), [cv2.IMWRITE_JPEG_QUALITY, 92])
        print(f"wrote {path} and detail {detail_path}")

    # ROI count around valve target (0.85 m) for each panel.
    def roi_count(points: np.ndarray) -> int:
        d = points - target[None, :]
        return int(((d * d).sum(axis=1) <= 0.85 * 0.85).sum())

    roi_stats = {
        "before": roi_count(before_xyz),
        "balanced_supported": roi_count(xyz[balanced["supported"]]),
        "complete_supported": roi_count(xyz[complete["supported"]]),
        "complete_single": roi_count(xyz[complete["single"]]),
        "complete_conflict": roi_count(xyz[complete["conflict"]]),
        "complete_visible": roi_count(xyz[complete["visible"]]),
    }
    report = {
        "target_iris_m": TARGET_IRIS.tolist(),
        "target_display_m": [round(float(v), 4) for v in target],
        "stats": stats,
        "roi_0_85m_counts": roi_stats,
        "images": {
            "overview_sheet": (OUT_DIR / "vggt_presets_overview.jpg")
            .relative_to(ROOT)
            .as_posix(),
            "closeup_sheet": (OUT_DIR / "vggt_presets_closeup.jpg")
            .relative_to(ROOT)
            .as_posix(),
            "overview_detail": (OUT_DIR / "vggt_presets_overview_detail.jpg")
            .relative_to(ROOT)
            .as_posix(),
            "closeup_detail": (OUT_DIR / "vggt_presets_closeup_detail.jpg")
            .relative_to(ROOT)
            .as_posix(),
        },
        "preset_definitions": meta["presets"],
    }
    (OUT_DIR / "vggt_presets_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({"stats": stats, "roi": roi_stats}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
