"""Restore the packaged sample motion data into ``data/motion``.

Usage (from 3D巡检/):
    python scripts/restore_motion_sample.py
    python scripts/restore_motion_sample.py --zip samples/motion-sample-data.zip --force

The sample archive is produced by ``scripts/pack_motion_sample.py`` and contains
only what the web UI needs to display a few representative cases (no VGGT cache
or per-keyframe clouds).  Existing files are kept unless ``--force`` is given;
the registry entries are merged by id so cases built locally are preserved.
"""

from __future__ import annotations

import argparse
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ZIP = ROOT / "samples" / "motion-sample-data.zip"
DEFAULT_MOTION_DIR = ROOT / "data" / "motion"


class SampleDataError(RuntimeError):
    """Raised when the sample archive is invalid."""


def _validate_member(name: str) -> str:
    clean = name.replace("\\", "/")
    if not clean or clean.startswith("/") or ".." in Path(clean).parts:
        raise SampleDataError(f"示例数据包包含非法路径：{name}")
    return clean


def restore_sample_data(
    zip_path: Path = DEFAULT_ZIP,
    motion_dir: Path = DEFAULT_MOTION_DIR,
    force: bool = False,
) -> dict:
    """Extract sample cases and merge their registry entries into ``motion_dir``."""
    zip_path = Path(zip_path)
    motion_dir = Path(motion_dir)
    if not zip_path.is_file():
        raise SampleDataError(f"找不到示例数据包：{zip_path}")
    cases_root = motion_dir / "cases"
    cases_root.mkdir(parents=True, exist_ok=True)

    written: list[str] = []
    skipped: list[str] = []
    case_ids: list[str] = []
    sample_registry: dict | None = None

    with zipfile.ZipFile(zip_path) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = _validate_member(info.filename)
            if name == "registry.json":
                sample_registry = json.loads(archive.read(info).decode("utf-8"))
                continue
            if name in ("README.txt",) or not name.startswith("cases/"):
                continue
            parts = name.split("/")
            if len(parts) < 3:
                raise SampleDataError(f"示例数据包文件路径不完整：{name}")
            case_id = parts[1]
            rel = "/".join(parts[2:])
            target_dir = (cases_root / case_id).resolve()
            if not target_dir.is_relative_to(cases_root.resolve()):
                raise SampleDataError(f"示例数据包用例路径非法：{name}")
            target = (target_dir / rel).resolve()
            if not target.is_relative_to(target_dir):
                raise SampleDataError(f"示例数据包用例文件路径非法：{name}")
            if case_id not in case_ids:
                case_ids.append(case_id)
            if target.exists() and not force:
                skipped.append(name)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, target.open("wb") as sink:
                sink.write(source.read())
            written.append(name)

    if sample_registry is None or not isinstance(sample_registry.get("cases"), list):
        raise SampleDataError("示例数据包缺少 registry.json")

    registry_path = motion_dir / "registry.json"
    existing = None
    if registry_path.is_file():
        try:
            existing = json.loads(registry_path.read_text(encoding="utf-8"))
        except ValueError:
            existing = None
    prev_cases = [
        e
        for e in (existing or {}).get("cases", [])
        if isinstance(e, dict) and e.get("id")
    ]
    by_id = {e["id"]: e for e in prev_cases}
    order = [e["id"] for e in prev_cases]
    for entry in sample_registry["cases"]:
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        eid = entry["id"]
        if eid not in by_id:
            order.append(eid)
        by_id[eid] = entry
    merged_cases = [by_id[i] for i in order if i in by_id]
    merged_registry = {
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "note": "运动演示注册表（示例数据包还原 + 本地已有用例合并）；完整数据可用 scripts/prepare_motion_demo_data.py 重建",
        "scale_status": (existing or {}).get("scale_status")
        or sample_registry.get("scale_status")
        or "相对尺度（VGGT 未标定）",
        "cases": merged_cases,
    }
    registry_path.write_text(
        json.dumps(merged_registry, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    return {
        "zip": str(zip_path),
        "motion_dir": str(motion_dir),
        "cases": case_ids,
        "written": len(written),
        "skipped": len(skipped),
        "registry_cases": len(merged_cases),
        "force": force,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="还原运动演示示例数据到 data/motion")
    parser.add_argument("--zip", default=str(DEFAULT_ZIP), help="示例数据包路径")
    parser.add_argument(
        "--motion-dir", default=str(DEFAULT_MOTION_DIR), help="目标 data/motion 目录"
    )
    parser.add_argument(
        "--force", action="store_true", help="覆盖已存在的同名文件（默认跳过）"
    )
    args = parser.parse_args()
    try:
        summary = restore_sample_data(Path(args.zip), Path(args.motion_dir), args.force)
    except SampleDataError as exc:
        raise SystemExit(f"还原示例数据失败：{exc}") from exc
    print(
        f"已还原示例数据：{summary['cases']}（写入 {summary['written']} 个文件，跳过 {summary['skipped']} 个已存在文件）"
    )
    print(
        f"注册表：{Path(summary['motion_dir']) / 'registry.json'}（共 {summary['registry_cases']} 个用例）"
    )
    print("下一步：")
    print(
        "  1) 启动服务：.\\scripts\\run_cached.ps1 （或 .\\.venv\\Scripts\\python.exe -m uvicorn backend.app.main:app --app-dir . --host 127.0.0.1 --port 8000）"
    )
    print("  2) 打开 http://127.0.0.1:8000/?mode=motion 或顶部「真实运动 3D 标注」")
    print(
        "  如需恢复全部 5 个用例：运行 scripts/fetch_motion_demo_data.py 与 scripts/prepare_motion_demo_data.py（需要 VGGT 权重）"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
