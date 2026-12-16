"""Controlled IRIS-v2 sampling robustness check. Never classify as a real rescan."""
from pathlib import Path
import sys
import json
import argparse
from datetime import datetime, timezone

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app import change_inspection as ci
from backend.app.movement import assign_components, suggest_moves
from backend.app.pair_review import write_review


def run(out, trials):
    out.mkdir(parents=True, exist_ok=True)
    scene, rgb = ci.load_ply(ROOT / "data/scenes/iris2-zoneA-metric/lidar_reference.ply")
    obj, col = ci.load_ply(ROOT / "data/changes/stations/toolbox-station-01/T0_baseline_toolbox_A.ply")
    mask = (abs(obj[:, 0]+.6)<.27) & (abs(obj[:, 2]-.25)<.18) & (obj[:, 1]>.03)
    obj, col = obj[mask]-[-.6,0,.25], col[mask]
    lo, hi = np.array([-1.8,0.,-1.8]), np.array([1.8,2.5,1.8])
    keep = ((scene>=lo-.08)&(scene<=hi+.08)).all(axis=1)
    scene, rgb = scene[keep], rgb[keep]
    csc, _ = ci._compare_module()
    params = dict(voxel_mm=20, tolerance_mm=60, min_voxels=8)
    start, end = np.array([-1.32,.398,1.45]), np.array([-.51,.398,1.45])
    truth = float(np.linalg.norm(end-start))
    records = []
    for seed in range(trials):
        rng = np.random.default_rng(seed)
        a, b = np.array_split(rng.permutation(len(scene)), 2)
        def scan(indices, center):
            p = scene[indices]+rng.normal(0,.003,(len(indices),3))
            c = rgb[indices]
            if center is not None:
                subset = rng.random(len(obj)) < .8
                p = np.vstack((p,obj[subset]+center+rng.normal(0,.002,(subset.sum(),3))))
                c = np.vstack((c,col[subset]))
            return p, c

        for kind, old, new in [('static',None,None),('added',None,start),
                               ('removed',start,None),('moved',start,end)]:
            before, after = scan(a,old), scan(b,new)
            origin, _, plus, minus, added, removed = csc.compare(
                before[0],after[0],(lo,hi),.02,.06,8)
            regions = []
            for tag, groups in [('added',added),('removed',removed)]:
                for i, group in enumerate(groups,1):
                    item = ci._region_payload(group,origin,f"{tag[0].upper()}{i:02d}",tag,i,params)
                    # Synthetic injection: assume both objects unobstructed for shape test only.
                    item["visibility"] = dict(status="visible",baseline_visible=True,rescan_visible=True,
                                              method="合成注入假定双期可见，未对相机可见性做实测")
                    regions.append(item)
            components = assign_components(regions,plus+origin,minus+origin)
            hints = suggest_moves(regions,components,.02)
            error = abs(hints[0]["displacement_m"]-truth) if kind=="moved" and len(hints)==1 else None
            record = dict(seed=seed,kind=kind,added=len(added),removed=len(removed),moves=len(hints),
                          error_mm=None if error is None else round(1000*error,2))
            records.append(record)
            if seed == 0:
                report = dict(**params,station_name="IRIS-v2 设备间 · 受控变化测试",
                              comparison_label="真实单期 LiDAR 拆分采样 + 合成工具箱对照 · 非现场复扫",
                              synthetic=True,independent_rescan=False,run_id=f"IRIS-{kind}-{seed}",
                              registration=dict(quality="ok",residuals=dict(p90_m=None),
                                                method="同源坐标，未做独立配准验收"),
                              generated_at=datetime.now(timezone.utc).isoformat(),
                              roi_m=[*lo,*hi],candidates=regions,movement_hints=hints)
                for item in regions:
                    item["type"]=item["kind"]
                write_review(out/f"{kind}.html",report,before,after,components)
                csc.write_change_ply(out/f"{kind}.ply",origin,plus,minus)
                (out/f"{kind}.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    result=dict(synthetic=True,independent_rescan=False,source="IRIS-v2 Zone A + synthetic toolbox",
                expected_translation_m=truth,records=records)
    (out/"benchmark.json").write_text(json.dumps(result,indent=2),encoding="utf8")
    expected = dict(static=(0,0,0),added=(1,0,0),removed=(0,1,0),moved=(1,1,1))
    for record in records:
        observed = (record["added"],record["removed"],record["moves"])
        if expected[record["kind"]] != observed:
            raise AssertionError(record)
        if record["kind"] == "moved" and record["error_mm"] > params["voxel_mm"]:
            raise AssertionError(record)
    for kind in ("static","added","removed","moved"):
        rows=[r for r in records if r["kind"]==kind]
        print(kind, sorted(set((r['added'],r['removed'],r['moves']) for r in rows)),[r['error_mm'] for r in rows])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=ROOT/"data/verification/iris_shift")
    args=parser.parse_args()
    run(args.out,10)
