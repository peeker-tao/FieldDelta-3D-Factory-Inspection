"""List / fetch individual IRIS-v2 ZF panorama entries via HTTP Range.

The full images_ZF.zip is ~809 MiB. For a first small-batch experiment we only
need a handful of panoramas, so this tool reads the ZIP central directory from
the tail and downloads only the selected entries, then inflates them with zlib.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import struct
import sys
import time
import urllib.request
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
URL = "https://zenodo.org/api/records/18671364/files/images_ZF.zip/content"
TOTAL_SIZE = 848_310_550
TAIL_SIZE = 131_072
CHUNK_SIZE = 1024 * 1024


def range_bytes(start: int, end: int, attempts: int = 8) -> bytes:
    expected = end - start + 1
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            request = urllib.request.Request(
                URL,
                headers={
                    "Range": f"bytes={start}-{end}",
                    "User-Agent": "iris2-range-extractor/2.0",
                },
            )
            with urllib.request.urlopen(request, timeout=45) as response:
                if response.status != 206:
                    raise RuntimeError(f"服务器返回 {response.status}")
                data = response.read()
            if len(data) != expected:
                raise RuntimeError(f"分段大小不符：{len(data)}/{expected}")
            return data
        except Exception as exc:  # noqa: BLE001 - retry transient network failures
            last_error = exc
            time.sleep(min(12, attempt * 2))
    raise RuntimeError(f"Range 请求失败 {start}-{end}：{last_error}")


def parse_entries(tail: bytes) -> list[dict]:
    eocd = tail.rfind(b"PK\x05\x06")
    if eocd < 0:
        raise RuntimeError("未找到 ZIP EOCD")
    count, cd_size, cd_offset = struct.unpack_from("<HII", tail, eocd + 10)
    cd_start = cd_offset - (TOTAL_SIZE - len(tail))
    if cd_start < 0:
        raise RuntimeError("中央目录不在尾部缓存中")
    cursor = cd_start
    entries = []
    for _ in range(count):
        fields = struct.unpack_from("<IHHHHHHIIIHHHHHII", tail, cursor)
        (
            signature,
            _ver_made,
            _ver_needed,
            flags,
            method,
            _mtime,
            _mdate,
            crc,
            csize,
            usize,
            fnl,
            exl,
            cml,
            _disk,
            _iattr,
            _eattr,
            lho,
        ) = fields
        if signature != 0x02014B50:
            raise RuntimeError("中央目录签名错误")
        name = tail[cursor + 46 : cursor + 46 + fnl].decode("utf-8")
        entries.append(
            {
                "name": name,
                "flags": flags,
                "method": method,
                "crc": crc,
                "csize": csize,
                "usize": usize,
                "lho": lho,
            }
        )
        cursor += 46 + fnl + exl + cml
    return entries


def load_entries(work_dir: Path, force: bool = False) -> list[dict]:
    tail_path = work_dir / "_zf_tail.bin"
    if force or not tail_path.is_file() or tail_path.stat().st_size != TAIL_SIZE:
        tail_path.write_bytes(range_bytes(TOTAL_SIZE - TAIL_SIZE, TOTAL_SIZE - 1))
    return parse_entries(tail_path.read_bytes())


def fetch_entry(entry: dict, output: Path, work_dir: Path, workers: int = 10) -> None:
    if output.is_file() and output.stat().st_size == entry["usize"]:
        print(f"已存在：{output.name}", flush=True)
        return
    name_slug = Path(entry["name"]).stem
    header_path = work_dir / f"_{name_slug}.localheader"
    header = range_bytes(
        entry["lho"], entry["lho"] + 30 + len(entry["name"].encode()) + 256 - 1
    )
    header_path.write_bytes(header)
    if header[:4] != b"PK\x03\x04":
        raise RuntimeError(f"本地文件头签名错误：{entry['name']}")
    fnl, exl = struct.unpack_from("<HH", header, 26)
    data_start = entry["lho"] + 30 + fnl + exl
    csize = entry["csize"]
    ranges = []
    cursor = data_start
    end_limit = data_start + csize
    while cursor < end_limit:
        chunk_end = min(end_limit, cursor + CHUNK_SIZE)
        ranges.append((cursor, chunk_end - 1))
        cursor = chunk_end
    parts: list[bytes | None] = [None] * len(ranges)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(range_bytes, start, end): index
            for index, (start, end) in enumerate(ranges)
        }
        done = 0
        for future in concurrent.futures.as_completed(futures):
            parts[futures[future]] = future.result()
            done += 1
            if done % 3 == 0 or done == len(ranges):
                print(f"{name_slug}: {done}/{len(ranges)} 分片", flush=True)
    compressed = b"".join(part for part in parts if part is not None)
    if len(compressed) != csize:
        raise RuntimeError(f"压缩数据大小不符：{len(compressed)}/{csize}")
    if entry["method"] == 0:
        data = compressed
    elif entry["method"] == 8:
        data = zlib.decompress(compressed, -zlib.MAX_WBITS)
    else:
        raise RuntimeError(f"不支持的 ZIP 压缩方法：{entry['method']}")
    if len(data) != entry["usize"]:
        raise RuntimeError(
            f"解压大小不符：{entry['name']} {len(data)}/{entry['usize']}"
        )
    if zlib.crc32(data) & 0xFFFFFFFF != entry["crc"]:
        raise RuntimeError(f"CRC 校验失败：{entry['name']}")
    output.write_bytes(data)
    header_path.unlink(missing_ok=True)
    print(f"完成：{entry['name']} -> {output}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work-dir", type=Path, default=ROOT / "data/raw/iris2")
    parser.add_argument(
        "--output-dir", type=Path, default=ROOT / "data/raw/iris2/images_ZF"
    )
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--refresh-tail", action="store_true")
    parser.add_argument(
        "--stations",
        nargs="*",
        default=[],
        help="要提取的站点编号，例如 0001 0002；留空表示不提取",
    )
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--chunk-workers", type=int, default=10)
    args = parser.parse_args()
    args.work_dir.mkdir(parents=True, exist_ok=True)
    entries = load_entries(args.work_dir, force=args.refresh_tail)
    if args.list:
        for entry in entries:
            print(
                f"{entry['name']}\tmethod={entry['method']}\t"
                f"compressed={entry['csize'] / 1048576:.2f}MiB\t"
                f"raw={entry['usize'] / 1048576:.2f}MiB\tlho={entry['lho']}"
            )
        return
    selected = []
    for station in args.stations:
        stem = f"PANO_CHOP_{station}"
        match = [e for e in entries if Path(e["name"]).stem == stem]
        if not match:
            raise SystemExit(f"未找到条目：{stem}；可用 --list 查看")
        selected.append(match[0])
    if not selected:
        print("未指定 --stations 或 --list")
        return
    args.output_dir.mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [
            pool.submit(
                fetch_entry,
                entry,
                args.output_dir / Path(entry["name"]).name,
                args.work_dir,
                args.chunk_workers,
            )
            for entry in selected
        ]
        for future in concurrent.futures.as_completed(futures):
            future.result()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        print(f"失败：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc
