from __future__ import annotations

import asyncio
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from fastapi import HTTPException, UploadFile
from starlette.datastructures import Headers

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from app import main


def upload(filename: str, content_type: str, payload: bytes) -> UploadFile:
    return UploadFile(
        filename=filename,
        file=io.BytesIO(payload),
        headers=Headers({"content-type": content_type}),
    )


class UploadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.previous = main.EVIDENCE_DIR
        main.EVIDENCE_DIR = Path(self.temp.name)

    def tearDown(self) -> None:
        main.EVIDENCE_DIR = self.previous
        self.temp.cleanup()

    def test_image_upload_decodes_and_stores_as_jpeg(self) -> None:
        ok, encoded = cv2.imencode(".png", np.zeros((12, 14, 3), dtype=np.uint8))
        self.assertTrue(ok)
        result = asyncio.run(
            main.upload_image(upload("test.png", "image/png", encoded.tobytes()))
        )
        self.assertTrue(result["path"].endswith(".jpg"))
        self.assertIsNotNone(
            cv2.imread(str(Path(self.temp.name) / Path(result["path"]).name))
        )

    def test_image_upload_rejects_non_image_payload(self) -> None:
        with self.assertRaises(HTTPException) as error:
            asyncio.run(
                main.upload_image(upload("wrong.jpg", "image/jpeg", b"not an image"))
            )
        self.assertEqual(error.exception.status_code, 400)

    def test_temperature_matrix_upload_normalizes_float32(self) -> None:
        stream = io.BytesIO()
        np.save(stream, np.ones((8, 9), dtype=np.float64), allow_pickle=False)
        result = asyncio.run(
            main.upload_temperature_matrix(
                upload(
                    "temperatures.npy", "application/octet-stream", stream.getvalue()
                )
            )
        )
        saved = np.load(
            Path(self.temp.name) / Path(result["path"]).name, allow_pickle=False
        )
        self.assertEqual(saved.dtype, np.float32)
        self.assertEqual(result["shape"], "9×8")


if __name__ == "__main__":
    unittest.main()
