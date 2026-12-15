"""Crop overlapping perspective keyframes from IRIS-v2 ZF equirectangular panoramas.

The config JSON lists each crop: station, original panorama filename, yaw, pitch,
horizontal FOV and output size. Original panoramas stay untouched; the generated
crops and crop_manifest.json keep provenance (source filename, station, angles,
panorama pixel bounds) for VGGT scene manifests.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def lonlat_to_pano_pixel(lon: np.ndarray, lat: np.ndarray, width: int, height: int):
    x = (lon / (2.0 * math.pi) + 0.5) * width
    y = (0.5 - lat / math.pi) * height
    return x, y


def pano_ray_to_lonlat(direction: np.ndarray) -> tuple[float, float]:
    lon = math.atan2(float(direction[0]), float(direction[2]))
    lat = math.asin(max(-1.0, min(1.0, float(direction[1]))))
    return lon, lat


def render_perspective(
    panorama: np.ndarray,
    yaw_deg: float,
    pitch_deg: float,
    hfov_deg: float,
    output_width: int,
    output_height: int,
) -> tuple[np.ndarray, dict]:
    pano_height, pano_width = panorama.shape[:2]
    yaw = math.radians(yaw_deg)
    pitch = math.radians(pitch_deg)
    forward = np.array(
        [
            math.sin(yaw) * math.cos(pitch),
            math.sin(pitch),
            math.cos(yaw) * math.cos(pitch),
        ]
    )
    right = np.array([math.cos(yaw), 0.0, -math.sin(yaw)])
    up = np.cross(forward, right)
    up /= np.linalg.norm(up)
    tan_h = math.tan(math.radians(hfov_deg) / 2.0)
    vfov_deg = math.degrees(2.0 * math.atan2(tan_h * output_height, output_width))
    tan_v = math.tan(math.radians(vfov_deg) / 2.0)

    u = (np.arange(output_width, dtype=np.float32) + 0.5) / output_width * 2.0 - 1.0
    v = 1.0 - (np.arange(output_height, dtype=np.float32) + 0.5) / output_height * 2.0
    uu, vv = np.meshgrid(u, v)
    ray_x = forward[0] + uu * tan_h * right[0] + vv * tan_v * up[0]
    ray_y = forward[1] + uu * tan_h * right[1] + vv * tan_v * up[1]
    ray_z = forward[2] + uu * tan_h * right[2] + vv * tan_v * up[2]
    norm = np.sqrt(ray_x**2 + ray_y**2 + ray_z**2)
    ray_x /= norm
    ray_y /= norm
    ray_z /= norm

    lon = np.arctan2(ray_x, ray_z)
    lat = np.arcsin(np.clip(ray_y, -1.0, 1.0))
    map_x, map_y = lonlat_to_pano_pixel(lon, lat, pano_width, pano_height)
    map_x = np.mod(map_x, pano_width).astype(np.float32)
    map_y = np.clip(map_y, 0, pano_height - 1).astype(np.float32)
    output = cv2.remap(
        panorama,
        map_x,
        map_y,
        interpolation=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_WRAP,
    )
    # Compute the panorama bounding box from the four image corners.
    corners = []
    for sign_u, sign_v in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        corner = forward + sign_u * tan_h * right + sign_v * tan_v * up
        corner /= np.linalg.norm(corner)
        corners.append(pano_ray_to_lonlat(corner))
    center_lon, _ = pano_ray_to_lonlat(forward)
    lons = []
    for lon_value, _ in corners:
        delta = (lon_value - center_lon + math.pi) % (2 * math.pi) - math.pi
        lons.append(center_lon + delta)
    lats = [lat_value for _, lat_value in corners]
    lon_min, lon_max = min(lons), max(lons)
    lat_min, lat_max = min(lats), max(lats)
    x0 = int(round((lon_min / (2 * math.pi) + 0.5) * pano_width)) % pano_width
    x1 = int(round((lon_max / (2 * math.pi) + 0.5) * pano_width)) % pano_width
    y0 = max(0, int(round((0.5 - lat_max / math.pi) * pano_height)))
    y1 = min(pano_height, int(round((0.5 - lat_min / math.pi) * pano_height)))
    wrap = lon_max - lon_min > 2 * math.pi
    crop_rect = [0, y0, pano_width, y1] if wrap or x1 < x0 else [x0, y0, x1, y1]
    metadata = {
        "crop_direction": {
            "yaw_deg": round(yaw_deg, 2),
            "pitch_deg": round(pitch_deg, 2),
            "hfov_deg": round(hfov_deg, 2),
            "vfov_deg": round(vfov_deg, 2),
            "convention": "pano center(yaw=0)=+Z; yaw rotates toward +X; Y up; equirectangular 10000x5000",
        },
        "crop_rect_panorama": crop_rect,
        "panorama_pixel_bounds": {
            "x0": int(round((lon_min / (2 * math.pi) + 0.5) * pano_width)),
            "y0": y0,
            "x1": int(round((lon_max / (2 * math.pi) + 0.5) * pano_width)),
            "y1": y1,
            "wraps": bool(wrap or x1 < x0),
        },
    }
    return output, metadata


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--config",
        type=Path,
        default=ROOT / "configs" / "iris2_zoneA_crops.json",
    )
    parser.add_argument(
        "--panorama-dir",
        type=Path,
        default=ROOT / "data/raw/iris2/images_ZF",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "data/raw/iris2/crops",
    )
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source_dataset": config.get("source_dataset", "IRIS-v2"),
        "source_license": config.get("source_license", "CC-BY-NC-ND-4.0"),
        "note": config.get("note", ""),
        "crops": [],
    }
    cache: dict[Path, np.ndarray] = {}
    for item in config["crops"]:
        panorama_name = item["original_panorama"]
        panorama_path = args.panorama_dir / panorama_name
        if not panorama_path.is_file():
            raise SystemExit(f"全景图不存在：{panorama_path}")
        panorama = cache.get(panorama_path)
        if panorama is None:
            panorama = cv2.imread(str(panorama_path), cv2.IMREAD_COLOR)
            if panorama is None:
                raise SystemExit(f"无法读取全景图：{panorama_path}")
            cache[panorama_path] = panorama
        output_width = int(item.get("output_width", 1024))
        output_height = int(item.get("output_height", 768))
        image, metadata = render_perspective(
            panorama,
            float(item["yaw_deg"]),
            float(item.get("pitch_deg", 0.0)),
            float(item.get("hfov_deg", 75.0)),
            output_width,
            output_height,
        )
        yaw_token = f"{float(item['yaw_deg']):+07.1f}".replace("+", "p").replace(
            "-", "m"
        )
        pitch_token = f"{float(item.get('pitch_deg', 0.0)):+.1f}".replace(
            "+", "p"
        ).replace("-", "m")
        file_name = (
            f"{panorama_path.stem.lower()}_yaw{yaw_token}_pitch{pitch_token}"
            f"_hfov{float(item.get('hfov_deg', 75.0)):.0f}.jpg"
        )
        output_path = args.output_dir / file_name
        if not cv2.imwrite(str(output_path), image, [cv2.IMWRITE_JPEG_QUALITY, 94]):
            raise SystemExit(f"无法写出裁切图：{output_path}")
        record = {
            "file": file_name,
            "station": panorama_path.stem,
            "original_panorama": f"images_ZF/{panorama_name}",
            "panorama_size": [
                int(panorama.shape[1]),
                int(panorama.shape[0]),
            ],
            "output_size": [output_width, output_height],
            **metadata,
        }
        manifest["crops"].append(record)
        print(
            f"已裁切：{file_name} <- {panorama_name} "
            f"(yaw={item['yaw_deg']}, pitch={item.get('pitch_deg', 0)}, "
            f"hfov={item.get('hfov_deg', 75)})"
        )
    manifest_path = args.output_dir / "crop_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"裁切清单：{manifest_path}")


if __name__ == "__main__":
    main()
