from __future__ import annotations

import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
for rel in sys.argv[1:]:
    path = ROOT / rel
    image = cv2.imread(str(path))
    h, w = image.shape[:2]
    out = image.copy()
    for x in range(0, w, 64):
        cv2.line(out, (x, 0), (x, h), (0, 180, 180), 1)
        cv2.putText(
            out, str(x), (x + 2, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1
        )
    for y in range(0, h, 64):
        cv2.line(out, (0, y), (w, y), (0, 180, 180), 1)
        cv2.putText(
            out, str(y), (4, y + 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1
        )
    target = ROOT / "data/raw/iris2/previews" / f"_grid_{path.stem}.jpg"
    cv2.imwrite(str(target), out, [cv2.IMWRITE_JPEG_QUALITY, 90])
    print(target)
