"""Parse IRIS-v2 RMX station metadata (ZF panoramas + LiDAR stations).

RMX files are UTF-16 text. Positions are expressed in millimetres in the
IRIS world coordinate system; orientations use an axis-angle rotation.
"""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def parse_rmx(path: Path) -> dict:
    text = path.read_text(encoding="utf-16")
    station_match = re.search(r"# Station name\s*:\s*(.+)", text)
    numbers = re.findall(r"([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)", text)
    # The last 7 numbers are: tx ty tz ax ay az angle
    if len(numbers) < 7:
        raise ValueError(f"RMX 数值字段不足: {path}")
    tx, ty, tz, ax, ay, az, angle = map(float, numbers[-7:])
    return {
        "file": path.name,
        "station": station_match.group(1).strip() if station_match else path.stem,
        "translation_mm": [tx, ty, tz],
        "translation_m": [tx / 1000.0, ty / 1000.0, tz / 1000.0],
        "rotation_axis": [ax, ay, az],
        "rotation_angle_rad": angle,
        "rotation_angle_deg": math.degrees(angle),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--zf-dir",
        type=Path,
        default=ROOT / "data/raw/iris2/images_ZF_camera_info/images_ZF_camera_info",
    )
    parser.add_argument(
        "--lidar-dir",
        type=Path,
        default=ROOT
        / "data/raw/iris2/point_cloud_stations_info/point_cloud_stations_info",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "data/raw/iris2/parsed_stations.json",
    )
    args = parser.parse_args()

    result = {"zf": [], "lidar": []}
    for key, folder in (("zf", args.zf_dir), ("lidar", args.lidar_dir)):
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.rmx")):
            result[key].append(parse_rmx(path))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"解析完成：ZF {len(result['zf'])} 站，LiDAR {len(result['lidar'])} 站")
    for item in result["zf"][:14]:
        print(
            item["station"],
            "pos(m)=",
            [round(v, 2) for v in item["translation_m"]],
            "yaw(deg)=",
            round(item["rotation_angle_deg"], 2),
        )


if __name__ == "__main__":
    main()
