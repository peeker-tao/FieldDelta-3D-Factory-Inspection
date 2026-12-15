"""Parallel HTTP range downloader for large Zenodo assets.

Usage:
  python scripts/download_parallel.py --url <url> --output <path> --workers 8
"""

from __future__ import annotations

import argparse
import concurrent.futures
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

CHUNK_SIZE = 4 * 1024 * 1024


def fetch_size(url: str) -> int:
    request = urllib.request.Request(url, method="HEAD")
    with urllib.request.urlopen(request, timeout=60) as response:
        size = response.headers.get("Content-Length")
        if not size:
            raise RuntimeError("服务器未提供 Content-Length")
        return int(size)


def download_chunk(
    url: str,
    start: int,
    end: int,
    target: Path,
    index: int,
    stop_event: threading.Event,
) -> int:
    expected = end - start + 1
    if target.exists() and target.stat().st_size == expected:
        return expected
    attempt = 0
    while not stop_event.is_set():
        attempt += 1
        try:
            request = urllib.request.Request(
                url,
                headers={
                    "Range": f"bytes={start}-{end}",
                    "User-Agent": "iris2-parallel-downloader/1.0",
                },
            )
            with urllib.request.urlopen(request, timeout=120) as response:
                if response.status != 206:
                    raise RuntimeError(f"服务器返回 {response.status}，不支持分段")
                total = expected
                written = 0
                with target.open("wb") as handle:
                    while written < total:
                        block = response.read(min(1024 * 1024, total - written))
                        if not block:
                            break
                        handle.write(block)
                        written += len(block)
            if target.stat().st_size != expected:
                raise RuntimeError(
                    f"分片 {index} 大小不匹配：{target.stat().st_size}/{expected}"
                )
            print(f"分片 {index} 完成（{expected / 1048576:.1f} MiB）", flush=True)
            return expected
        except Exception as exc:  # noqa: BLE001 - retry network failures
            if attempt >= 8:
                stop_event.set()
                raise RuntimeError(f"分片 {index} 下载失败：{exc}") from exc
            delay = min(60, 4 * attempt)
            print(
                f"分片 {index} 重试 {attempt}/8（{delay}s）：{exc}",
                flush=True,
            )
            time.sleep(delay)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()

    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    size = fetch_size(args.url)
    print(f"目标大小：{size / 1048576:.1f} MiB，分片数等待计算", flush=True)
    if output.exists() and output.stat().st_size == size:
        print("目标文件已完整，跳过下载")
        return
    chunks_dir = output.parent / f"_{output.stem}_chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)
    ranges = []
    cursor = 0
    index = 0
    while cursor < size:
        end = min(size - 1, cursor + CHUNK_SIZE - 1)
        ranges.append((index, cursor, end, chunks_dir / f"{index:04d}.part"))
        cursor = end + 1
        index += 1
    print(f"共 {len(ranges)} 个分片，并发 {args.workers}", flush=True)
    stop_event = threading.Event()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [
            pool.submit(download_chunk, args.url, start, end, path, index, stop_event)
            for index, start, end, path in ranges
        ]
        for future in concurrent.futures.as_completed(futures):
            future.result()
    tmp_output = output.with_suffix(output.suffix + ".assembling")
    with tmp_output.open("wb") as out:
        for _, _, _, path in ranges:
            with path.open("rb") as part:
                while block := part.read(8 * 1024 * 1024):
                    out.write(block)
    if tmp_output.stat().st_size != size:
        raise SystemExit("合并后文件大小不匹配")
    os.replace(tmp_output, output)
    print(f"下载完成：{output}（{size} bytes）", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        print(f"下载失败：{exc}", file=sys.stderr, flush=True)
        raise SystemExit(1) from exc
