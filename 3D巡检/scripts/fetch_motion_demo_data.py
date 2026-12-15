"""Fetch the REAL public footage used by the 3D motion annotation demo.

The repository does not commit videos (``3D巡检/data/`` is git-ignored).  Run
this script once before ``scripts/prepare_motion_demo_data.py`` to populate
``data/motion/source/`` together with ``sources.json`` (URL, provider, author,
license, page, sha256).

Sources (all real camera footage, not synthetic):
- Mixkit free stock video 30674 "Old Clock Gears Rotating"
  https://mixkit.co/free-stock-video/old-clock-gears-rotating-30674/
  License: Mixkit Stock Video Free License (https://mixkit.co/license/#videoFree)
- Mixkit free stock video 2244 "Worker operating an industrial lathe"
  https://mixkit.co/free-stock-video/worker-operating-an-industrial-lathe-2244/
- Mixkit free stock video 20770 "Parcels on a Conveyor Belt"
  https://mixkit.co/free-stock-video/parcels-on-a-conveyor-belt-20770/
- Mixkit free stock video 46965 "Machine Placing Components on a Circuit Board"
  https://mixkit.co/free-stock-video/machine-placing-components-on-a-circuit-board-46965/
- Mixkit free stock video 21797 "Conveyor Inside a Factory"
  https://mixkit.co/free-stock-video/conveyor-inside-a-factory-21797/
- Wikimedia Commons "Hanfreibe Hettlingen.webm" (real working wooden gear
  mill, author ChristophRoser, CC BY-SA 4.0)
  https://commons.wikimedia.org/wiki/File:Hanfreibe_Hettlingen.webm
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data" / "motion" / "source"
CACHE_DIR = ROOT / "data" / "raw" / "external" / "source"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 FieldDeltaMotionDemo/1.0"
)

SOURCES: dict[str, dict] = {
    "mixkit_30674": {
        "file": "mixkit_30674.mp4",
        "title": "Old Clock Gears Rotating",
        "provider": "Mixkit",
        "author": "Mixkit contributor (see page)",
        "license": "Mixkit Stock Video Free License",
        "license_url": "https://mixkit.co/license/#videoFree",
        "page_url": "https://mixkit.co/free-stock-video/old-clock-gears-rotating-30674/",
        "url": "https://assets.mixkit.co/videos/30674/30674-360.mp4",
        "media_type": "video/mp4",
        "notes": "真实拍摄的旧时钟黄铜齿轮转动特写（非程序化合成）；用于‘齿轮转动 3D 标注’演示。",
    },
    "mixkit_2244": {
        "file": "mixkit_2244.mp4",
        "title": "Worker operating an industrial lathe",
        "provider": "Mixkit",
        "author": "Mixkit contributor (see page)",
        "license": "Mixkit Stock Video Free License",
        "license_url": "https://mixkit.co/license/#videoFree",
        "page_url": "https://mixkit.co/free-stock-video/worker-operating-an-industrial-lathe-2244/",
        "url": "https://assets.mixkit.co/videos/2244/2244-360.mp4",
        "media_type": "video/mp4",
        "notes": "真实拍摄的车床操作面板：工人手部在按钮/旋钮区操作；用于‘手部/物体进入设备操作区 3D 标注’演示。",
    },
    "mixkit_20770": {
        "file": "mixkit_20770.mp4",
        "title": "Parcels on a Conveyor Belt",
        "provider": "Mixkit",
        "author": "Mixkit contributor (see page)",
        "license": "Mixkit Stock Video Free License",
        "license_url": "https://mixkit.co/license/#videoFree",
        "page_url": "https://mixkit.co/free-stock-video/parcels-on-a-conveyor-belt-20770/",
        "url": "https://assets.mixkit.co/videos/20770/20770-360.mp4",
        "media_type": "video/mp4",
        "notes": "真实仓库传送带上的包裹移动（固定机位）；用于‘物体移动 3D 标注’演示。",
    },
    "mixkit_46965": {
        "file": "mixkit_46965.mp4",
        "title": "Machine Placing Components on a Circuit Board",
        "provider": "Mixkit",
        "author": "Mixkit contributor (see page)",
        "license": "Mixkit Stock Video Free License",
        "license_url": "https://mixkit.co/license/#videoFree",
        "page_url": "https://mixkit.co/free-stock-video/machine-placing-components-on-a-circuit-board-46965/",
        "url": "https://assets.mixkit.co/videos/46965/46965-360.mp4",
        "media_type": "video/mp4",
        "notes": "真实贴装设备工作画面，作业头在电路板上方间歇移动；用于‘物体移动 3D 标注’演示。",
    },
    "mixkit_21797": {
        "file": "mixkit_21797.mp4",
        "title": "Conveyor Inside a Factory",
        "provider": "Mixkit",
        "author": "Mixkit contributor (see page)",
        "license": "Mixkit Stock Video Free License",
        "license_url": "https://mixkit.co/license/#videoFree",
        "page_url": "https://mixkit.co/free-stock-video/conveyor-inside-a-factory-21797/",
        "url": "https://assets.mixkit.co/videos/21797/21797-360.mp4",
        "media_type": "video/mp4",
        "notes": "真实工厂控制柜与传送线实拍（固定机位）：物料沿传送线移动、背景有人工作；用于‘场景点云 + 物料移动 3D 变化标注’演示。",
    },
    "hanfreibe_hettlingen": {
        "file": "hanfreibe_hettlingen.webm",
        "title": "Hanfreibe Hettlingen (working wooden gear water mill)",
        "provider": "Wikimedia Commons",
        "author": "ChristophRoser",
        "license": "CC BY-SA 4.0",
        "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
        "page_url": "https://commons.wikimedia.org/wiki/File:Hanfreibe_Hettlingen.webm",
        "url": "https://upload.wikimedia.org/wikipedia/commons/3/3e/Hanfreibe_Hettlingen.webm",
        "media_type": "video/webm",
        "notes": "真实运行中的木齿轮水磨（瑞士 Hettlingen 麻纺水磨）；用于‘真实机械齿轮转动 3D 标注’演示。",
    },
}


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, dst: Path) -> None:
    tmp = dst.with_suffix(dst.suffix + ".part")
    if shutil.which("curl") or (Path("C:/Windows/System32/curl.exe").exists()):
        exe = shutil.which("curl") or "C:/Windows/System32/curl.exe"
        proc = subprocess.run(
            [
                exe,
                "-sS",
                "-L",
                "--max-time",
                "300",
                "-A",
                USER_AGENT,
                "-o",
                str(tmp),
                url,
            ],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0 and tmp.exists() and tmp.stat().st_size > 10_000:
            tmp.replace(dst)
            return
        if tmp.exists():
            tmp.unlink()
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as f:
        shutil.copyfileobj(resp, f)
    tmp.replace(dst)


def main() -> int:
    parser = argparse.ArgumentParser(description="下载真实公开视频用于运动 3D 标注演示")
    parser.add_argument("--only", default="", help="仅下载指定 source_key（逗号分隔）")
    args = parser.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    records: dict[str, dict] = {}
    for key, spec in SOURCES.items():
        if only and key not in only:
            continue
        dst = OUT_DIR / spec["file"]
        cached = CACHE_DIR / spec["file"]
        if not dst.exists() or dst.stat().st_size < 10_000:
            if cached.exists() and cached.stat().st_size > 10_000:
                shutil.copy2(cached, dst)
                print(
                    f"[cache] {key}: {dst.name} ({dst.stat().st_size} bytes)",
                    flush=True,
                )
            else:
                try:
                    download(spec["url"], dst)
                    print(
                        f"[download] {key}: {dst.name} ({dst.stat().st_size} bytes)",
                        flush=True,
                    )
                except Exception as exc:  # noqa: BLE001
                    print(f"[error] {key}: {exc}", flush=True)
                    continue
        else:
            print(f"[have] {key}: {dst.name} ({dst.stat().st_size} bytes)", flush=True)
        records[key] = {
            **spec,
            "local_file": dst.relative_to(ROOT).as_posix(),
            "bytes": dst.stat().st_size,
            "sha256": sha256_of(dst),
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "synthetic": False,
            "is_real_footage": True,
        }
    manifest = OUT_DIR / "sources.json"
    existing = {}
    if manifest.exists():
        try:
            existing = json.loads(manifest.read_text(encoding="utf-8")).get(
                "sources", {}
            )
        except ValueError:
            existing = {}
    existing.update(records)
    manifest.write_text(
        json.dumps(
            {
                "note": "真实公开素材来源与许可记录；原始视频不随 Git 提交（data/ 已忽略），通过本脚本重新获取。",
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "sources": existing,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"已写入 {manifest.relative_to(ROOT)}：{len(records)} 条来源记录", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
