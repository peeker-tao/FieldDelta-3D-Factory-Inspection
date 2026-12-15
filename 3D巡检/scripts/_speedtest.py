import concurrent.futures
import time
import urllib.request

URL = "https://zenodo.org/api/records/18671364/files/images_ZF.zip/content"
SIZE = 2 * 1024 * 1024


def fetch(index: int):
    start = index * SIZE
    end = start + SIZE - 1
    t0 = time.time()
    try:
        req = urllib.request.Request(URL, headers={"Range": f"bytes={start}-{end}"})
        with urllib.request.urlopen(req, timeout=25) as response:
            data = response.read()
        return index, len(data), round(time.time() - t0, 2)
    except Exception as exc:  # noqa: BLE001
        return index, f"ERR {exc}", round(time.time() - t0, 2)


with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
    futures = [pool.submit(fetch, i) for i in range(8)]
    t0 = time.time()
    for future in concurrent.futures.as_completed(futures):
        print(future.result(), flush=True)
    print("elapsed", round(time.time() - t0, 2), flush=True)
