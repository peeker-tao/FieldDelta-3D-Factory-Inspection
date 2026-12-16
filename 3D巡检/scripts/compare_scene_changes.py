"""Compare two pre-registered metric point clouds in a common observed ROI."""

from __future__ import annotations

import argparse
from collections import deque
from itertools import product
import json
from pathlib import Path

import cv2
import numpy as np

from compare_reconstructions import load_ascii_ply


def voxel_sample(points: np.ndarray, voxel: float) -> np.ndarray:
    keys = np.floor(points / voxel).astype(np.int64)
    _, representative = np.unique(keys, axis=0, return_index=True)
    return np.ascontiguousarray(points[representative], dtype=np.float32)


def unmatched(source: np.ndarray, reference: np.ndarray, tolerance: float) -> np.ndarray:
    index = cv2.flann_Index(reference, {"algorithm": 1, "trees": 1})
    _, squared_distance = index.knnSearch(source, 1, params={"checks": -1})
    return squared_distance[:, 0] > tolerance**2


def regions(points: np.ndarray, voxel: float, minimum: int) -> tuple[np.ndarray, list[dict]]:
    if not len(points):
        return points, []
    keys = np.floor(points / voxel).astype(np.int64)
    pending = {tuple(key): index for index, key in enumerate(keys)}
    offsets = list(product((-1, 0, 1), repeat=3))
    accepted = []
    summaries = []
    while pending:
        key, index = pending.popitem()
        queue = deque([key])
        group = [index]
        while queue:
            x, y, z = queue.popleft()
            for dx, dy, dz in offsets:
                adjacent = (x + dx, y + dy, z + dz)
                index = pending.pop(adjacent, None)
                if index is not None:
                    group.append(index)
                    queue.append(adjacent)
        if len(group) >= minimum:
            xyz = points[group]
            accepted.append(xyz)
            summaries.append({
                "voxel_count": len(group),
                "center_m": xyz.mean(axis=0, dtype=np.float64).round(4).tolist(),
                "min_m": xyz.min(axis=0).astype(float).round(4).tolist(),
                "max_m": xyz.max(axis=0).astype(float).round(4).tolist(),
            })
    # Keep component membership and PLY offsets aligned with size-ranked report IDs.
    order = sorted(range(len(accepted)), key=lambda i: -len(accepted[i]))
    ordered = np.concatenate([accepted[i] for i in order]) if order else points[:0]
    return ordered, [summaries[i] for i in order]


def compare(before, after, bounds, voxel, tolerance, minimum):
    lo, hi = bounds
    origin = (lo + hi) * 0.5
    # Keep a margin while comparing so the ROI edge does not erase valid neighbours.
    cropped = []
    for points in (before, after):
        keep = ((points >= lo - tolerance) & (points <= hi + tolerance)).all(axis=1)
        cloud = voxel_sample(points[keep] - origin, voxel)
        if not len(cloud):
            raise ValueError("两期点云都必须覆盖所选比较范围")
        cropped.append(cloud)
    base, current = cropped

    def candidates(source, reference):
        inside = ((source >= lo - origin) & (source <= hi - origin)).all(axis=1)
        result = source[inside & unmatched(source, reference, tolerance)]
        return regions(result, voxel, minimum)

    removed, removed_regions = candidates(base, current)
    added, added_regions = candidates(current, base)
    stable = current[((current >= lo - origin) & (current <= hi - origin)).all(axis=1)]
    return origin, stable, added, removed, added_regions, removed_regions


def sample_for_view(points, limit):
    if len(points) > limit:
        rng = np.random.default_rng(15)
        points = points[rng.choice(len(points), limit, replace=False)]
    return points.round(4).tolist()


def preview(path, stable, added, removed, summary):
    data = json.dumps([sample_for_view(stable, 28000), sample_for_view(added, 10000),
                       sample_for_view(removed, 10000)], separators=(",", ":"))
    path.write_text("""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>点云变化检测</title>
<style>
body{background:#0c1821;color:#e6f0f1;font:15px system-ui;margin:0;padding:20px}
header{max-width:980px;margin:auto}h1{font-size:24px;margin:0 0 10px}p{color:#b2c3cb}
canvas{display:block;background:#071119;border:1px solid #2b414e;border-radius:10px;width:100%;height:min(68vh,720px);touch-action:none;cursor:grab}
label{margin-right:18px}button{background:#152e3b;color:#fff;border:1px solid #3b5c68;padding:5px 10px;border-radius:4px}
</style><header><h1>点云变化检测</h1>
<p>拖动旋转，滚轮缩放。橙红色表示后一期新增候选，青色表示前一期消失候选。</p>
<p>扫描盲区、遮挡和配准偏差都可能产生候选变化，请用现场证据复核。</p>
<p><label><input type="checkbox" checked>后期点云</label><label><input type="checkbox" checked>新增候选</label><label><input type="checkbox" checked>消失候选</label><button>重置视角</button></p>
<canvas aria-label="可旋转的前后两期点云变化预览"></canvas><p id="stats"></p></header>
<script>
const groups=__DATA__, counts=__COUNTS__;
const canvas=document.querySelector('canvas'), ctx=canvas.getContext('2d');
const checks=[...document.querySelectorAll('input')];
let yaw=.45, pitch=-.35, zoom=1, drag=null;
let radius=.01;
for(const group of groups) for(const p of group) radius=Math.max(radius,Math.hypot(...p));
function draw(){
 const w=canvas.clientWidth,h=canvas.clientHeight,d=Math.min(devicePixelRatio,2);
 canvas.width=w*d;canvas.height=h*d;ctx.setTransform(d,0,0,d,0,0);
 const cy=Math.cos(yaw),sy=Math.sin(yaw),cp=Math.cos(pitch),sp=Math.sin(pitch);
 const scale=Math.min(w,h)*.44*zoom/radius;
 const colors=['#708893','#ff7658','#52d8e5'];
 groups.forEach((points,i)=>{
  if(!checks[i].checked)return;
  ctx.fillStyle=colors[i];ctx.globalAlpha=i===0?.42:.92;
  for(const [x,y,z] of points){
   const depth=-sy*x+cy*z;
   ctx.fillRect(w/2+(cy*x+sy*z)*scale,h/2-(cp*y-sp*depth)*scale,i===0?1.2:2,i===0?1.2:2);
  }
 });
}
canvas.onpointerdown=e=>{drag=[e.clientX,e.clientY];canvas.setPointerCapture(e.pointerId)};
canvas.onpointermove=e=>{if(!drag)return;yaw+=(e.clientX-drag[0])*.01;pitch+=(e.clientY-drag[1])*.01;drag=[e.clientX,e.clientY];draw()};
canvas.onpointerup=canvas.onpointercancel=()=>{drag=null};
canvas.addEventListener('wheel',e=>{e.preventDefault();zoom=Math.min(12,Math.max(.25,zoom*Math.exp(-e.deltaY*.001)));draw()},{passive:false});
document.querySelector('button').onclick=()=>{yaw=.45;pitch=-.35;zoom=1;draw()};
checks.forEach(el=>el.onchange=draw);new ResizeObserver(draw).observe(canvas);
document.querySelector('#stats').textContent='新增候选区域 '+counts[0]+' 处；消失候选区域 '+counts[1]+' 处。区域坐标见 change_report.json。';
draw();
</script></html>
""".replace("__DATA__", data).replace("__COUNTS__", json.dumps(summary)), encoding="utf-8")


def write_change_ply(path, origin, added, removed):
    records = np.empty(len(added) + len(removed), dtype=[
        ("x", "<f4"), ("y", "<f4"), ("z", "<f4"),
        ("red", "u1"), ("green", "u1"), ("blue", "u1"),
    ])
    for block, points, color in (
        (records[:len(added)], added, (255, 118, 88)),
        (records[len(added):], removed, (82, 216, 229)),
    ):
        block["x"], block["y"], block["z"] = (points + origin).T
        block["red"], block["green"], block["blue"] = color
    with path.open("wb") as output:
        output.write((
            "ply\nformat binary_little_endian 1.0\n"
            "comment orange-red added candidate; cyan removed candidate; units meters\n"
            f"element vertex {len(records)}\nproperty float x\nproperty float y\nproperty float z\n"
            "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n"
        ).encode("ascii"))
        output.write(records.tobytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", required=True, type=Path)
    parser.add_argument("--after", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--roi", required=True, type=float, nargs=6,
                        help="共同可观测区域: xmin ymin zmin xmax ymax zmax，单位米")
    parser.add_argument("--voxel-mm", type=float, default=20)
    parser.add_argument("--tolerance-mm", type=float, default=60)
    parser.add_argument("--min-voxels", type=int, default=8)
    args = parser.parse_args()
    bounds = np.asarray(args.roi).reshape(2, 3)
    if not np.isfinite(bounds).all() or not (bounds[1] > bounds[0]).all():
        parser.error("ROI 边界必须有限且最大值大于最小值")
    if (not np.isfinite([args.voxel_mm, args.tolerance_mm]).all()
        or not 0 < args.voxel_mm <= args.tolerance_mm or args.min_voxels < 1):
        parser.error("参数需满足 0 < voxel-mm <= tolerance-mm，且 min-voxels >= 1")
    before, _ = load_ascii_ply(args.before)
    after, _ = load_ascii_ply(args.after)
    origin, stable, added, removed, added_regions, removed_regions = compare(
        before, after, bounds, args.voxel_mm / 1000, args.tolerance_mm / 1000, args.min_voxels
    )
    for group in (added_regions, removed_regions):
        for region in group:
            for key in ("center_m", "min_m", "max_m"):
                region[key] = (np.asarray(region[key]) + origin).round(4).tolist()
    args.out.mkdir(parents=True, exist_ok=True)
    summary = {
        "before": str(args.before), "after": str(args.after), "roi_m": args.roi,
        "voxel_mm": args.voxel_mm, "tolerance_mm": args.tolerance_mm,
        "min_voxels": args.min_voxels, "added_candidates": added_regions,
        "removed_candidates": removed_regions,
        "limits": "两期输入须已配准到同一米制坐标。遮挡或视角变化可导致假候选。",
    }
    (args.out / "change_report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    write_change_ply(args.out / "changes.ply", origin, added, removed)
    preview(args.out / "index.html", stable, added, removed, [len(added_regions), len(removed_regions)])
    print(f"新增候选 {len(added_regions)} 处，消失候选 {len(removed_regions)} 处。{args.out / 'index.html'}")


if __name__ == "__main__":
    main()
