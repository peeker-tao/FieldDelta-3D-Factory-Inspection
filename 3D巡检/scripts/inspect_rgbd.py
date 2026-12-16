"""Run a calibrated RGB-D pair from a local JSON acquisition manifest."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.app.rgbd_inspection import run_manifest

if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    if args.out.exists() and any(args.out.iterdir()):
        parser.error("结果目录非空，请为本次巡检指定新的目录")
    result=run_manifest(args.manifest,args.out)
    print("候选区域",len(result["candidates"]),"疑似平移",len(result["movement_hints"]))
    print((args.out/"index.html").resolve())
