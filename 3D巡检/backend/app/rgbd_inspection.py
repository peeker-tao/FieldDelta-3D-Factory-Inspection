"""Registered RGB-D pairs. Depth is axial Z, poses map OpenCV camera to station meters."""
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

from . import change_inspection as ci
from .movement import assign_components, suggest_moves
from .pair_review import write_review


@dataclass
class Scan:
    xyz: np.ndarray
    colors: np.ndarray
    z: np.ndarray
    intrinsics: np.ndarray
    pose: np.ndarray
    digest: str


def reconstruct(raw, rgb, intrinsics, pose, units_per_m, limits):
    if raw.ndim != 2 or raw.dtype != np.uint16 or rgb.shape != (*raw.shape,3):
        raise ValueError("必须使用同像素对齐的 16 位单通道深度图和 RGB 图")
    k = np.asarray(intrinsics, float)
    T = np.asarray(pose, float)
    if k.shape != (4,) or not np.isfinite(k).all() or min(k[:2]) <= 0:
        raise ValueError("无效相机内参")
    if (T.shape != (4,4) or not np.isfinite(T).all() or not np.allclose(T[3], [0,0,0,1])
            or not np.allclose(T[:3,:3].T @ T[:3,:3], np.eye(3), atol=1e-4)
            or abs(np.linalg.det(T[:3,:3])-1) > 1e-4):
        raise ValueError("相机位姿必须为米制刚体变换")
    near, far = limits
    if not np.isfinite([units_per_m,near,far]).all() or units_per_m <= 0 or not 0 < near < far:
        raise ValueError("请检查深度单位和近远裁剪范围")
    z = raw.astype(np.float32)/units_per_m
    z[(z < near) | (z > far) | (raw == 65535)] = 0
    # Do not bridge holes. Reject isolated returns at silhouette edges.
    median = cv2.medianBlur(z,3)
    valid = (z>0) & (median>0) & (np.abs(median-z) <= np.maximum(.012,.012*z))
    z = np.where(valid, median, 0)
    v,u = np.nonzero(valid)
    if not len(v):
        raise ValueError("没有有效深度，请核对缩放系数和采集范围")
    fx,fy,cx,cy = k
    d = z[v,u]
    local = np.column_stack(((u-cx)*d/fx,(v-cy)*d/fy,d))
    return Scan(local @ T[:3,:3].T + T[:3,3], rgb[v,u], z, k, T,
                hashlib.sha256(raw.tobytes()).hexdigest())


def compare_rays(xyz, other, tol):
    """Only report a nearer surface if the opposite camera saw free space there."""
    cam = (xyz-other.pose[:3,3]) @ other.pose[:3,:3]
    fx,fy,cx,cy = other.intrinsics
    h,w = other.z.shape
    z = cam[:,2]
    uv = cam[:,:2] / np.maximum(z[:,None],1e-7) * [fx,fy] + [cx,cy]
    inside = (z>0) & (uv>=2).all(axis=1) & (uv<[w-3,h-3]).all(axis=1)
    idx = np.flatnonzero(inside)
    u,v = np.rint(uv[idx]).astype(int).T
    # A 5x5 window must have depth support; closest sample vetoes occlusion.
    valid = (other.z>0).astype(np.float32)
    support = cv2.boxFilter(valid,-1,(5,5))[v,u]
    nearest = cv2.erode(np.where(valid>0,other.z,np.float32(1e6)),np.ones((5,5),np.uint8))[v,u]
    usable = (support>=.8) & (other.z[v,u]>0)
    observed = np.zeros(len(xyz),bool)
    observed[idx[usable]] = True
    change = observed.copy()
    change[idx] &= nearest > z[idx]+tol
    occluded = int(np.count_nonzero(usable & (nearest<z[idx]-tol)))
    return change, dict(input_points=len(xyz),unobserved=int((~observed).sum()),
                        foreground_veto=occluded,free_space_votes=int(change.sum()))


def _inside(p, bounds):
    return ((p>=bounds[:3]) & (p<=bounds[3:])).all(axis=1)


def _write_rgb(path, scan):
    header = ("ply\nformat binary_little_endian 1.0\ncomment station coordinates in meters\n"
              f"element vertex {len(scan.xyz)}\nproperty float x\nproperty float y\nproperty float z\n"
              "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n")
    records = np.empty(len(scan.xyz),dtype=[("p","<f4",3),("c","u1",3)])
    records["p"],records["c"] = scan.xyz,scan.colors
    with path.open("wb") as f:
        f.write(header.encode("ascii"))
        records.tofile(f)


def analyze(a,b,config,out):
    out=Path(out)
    if a.digest==b.digest:
        raise ValueError("深度帧完全相同，无法证明独立采集")
    roi,ref=[np.asarray(config[key],float) for key in ("roi_m","reference_m")]
    for bounds in (roi,ref):
        if bounds.shape!=(6,) or not np.isfinite(bounds).all() or not (bounds[:3]<bounds[3:]).all():
            raise ValueError("范围应为 XYZ 下限和上限")
    voxel,tol,gate=[float(config[k])/1000 for k in ("voxel_mm","tolerance_mm","reference_p90_mm")]
    minimum=int(config["min_voxels"])
    if not 0 < voxel <= tol or not 0 < gate <= tol or minimum < 1 or not np.isfinite(tol):
        raise ValueError("请核对体素、容差、固定区配准阈值和最小体素数")
    refs=[s.xyz[_inside(s.xyz,ref)] for s in (a,b)]
    if min(map(len,refs))<100:
        raise ValueError("固定参考区有效点不足 100，请重新取景或检查坐标")
    p90=max(float(np.percentile(ci._nearest_distances(x,y)[0],90)) for x,y in (refs,refs[::-1]))
    if p90 > gate:
        raise ValueError(f"固定参考区残差 P90 为 {p90*1000:.1f} mm，超过 {gate*1000:.1f} mm，请重新配准")
    origin=(roi[:3]+roi[3:])/2
    csc,_=ci._compare_module()
    regions,blocks,coverage=[],[],{}
    for kind,source,other in [('added',b,a),('removed',a,b)]:
        pts=source.xyz[_inside(source.xyz,roi)]
        if len(pts)<100:
            raise ValueError("比较范围点数不足")
        mask,coverage[kind]=compare_rays(pts,other,tol)
        raw=pts[mask]
        if len(raw):
            distances,_=ci._nearest_distances(raw,other.xyz)
            raw=raw[distances>tol]
        vox=csc.voxel_sample(raw-origin,voxel)
        block,groups=csc.regions(vox,voxel,minimum)
        blocks.append(block)
        for i,g in enumerate(groups,1):
            item=ci._region_payload(g,origin,f"{kind[0].upper()}{i:02d}",kind,i,config)
            item.update(type=kind,visibility=dict(status='visible',baseline_visible=True,
                        rescan_visible=True,method="对侧深度可见空域 + 三维近邻距离"))
            regions.append(item)
    components=assign_components(regions,blocks[0]+origin,blocks[1]+origin)
    hints=suggest_moves(regions,components,voxel)
    report=dict(config,generated_at=datetime.now(timezone.utc).isoformat(),
                registration=dict(quality='ok',residuals=dict(p90_m=round(p90,6))),
                coverage=coverage,candidates=regions,movement_hints=hints,
                depth_sha256=[a.digest,b.digest],
                note="相机坐标经过给定位姿转换。深度缺失和被遮挡区域不作变化结论，区域数量不等于物体数量。")
    out.mkdir(parents=True,exist_ok=True)
    _write_rgb(out/'before.ply',a)
    _write_rgb(out/'after.ply',b)
    csc.write_change_ply(out/'changes.ply',origin,*blocks)
    write_review(out/'index.html',report,(a.xyz,a.colors),(b.xyz,b.colors),components)
    (out/'change_report.json').write_text(json.dumps(report,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf8')
    return report


def run_manifest(manifest,out):
    path=Path(manifest)
    config=json.loads(path.read_text(encoding="utf-8-sig"))
    scans=[]
    for period in ("before","after"):
        spec=config[period]
        def image(key,flag):
            file=path.parent/spec[key]
            data=cv2.imdecode(np.fromfile(file,np.uint8),flag)
            if data is None:
                raise ValueError("图像解码失败 "+file.name)
            return data
        scans.append(reconstruct(image('depth',-1),image('rgb',1)[:,:,::-1],spec["intrinsics"],
                                 spec["station_from_camera"],spec["units_per_m"],config["depth_range_m"]))
    return analyze(*scans,config,out)
