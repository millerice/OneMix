"""P1 性能与可靠性单元测试：Pillow 向量化抠图、OSS URL 缓存、流式重试下载、单槽容错与重试。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import requests
from PIL import Image

from onemix.services import dashscope_svc, slot_batch_gen


def _reference_rgba_pixel(r: int, g: int, b: int, t: int) -> tuple[int, int, int, int]:
    if r >= t and g >= t and b >= t:
        return (255, 255, 255, 0)
    return (r, g, b, 255)


class TestRgbaMatting(unittest.TestCase):
    def test_bit_exact_with_reference_loop(self) -> None:
        pixels = [
            (255, 255, 255),
            (238, 238, 238),
            (237, 238, 238),
            (238, 237, 238),
            (238, 238, 237),
            (240, 245, 250),
            (0, 0, 0),
            (120, 200, 255),
            (255, 255, 237),
        ]
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src.png"
            dest = Path(td) / "dest.png"
            im = Image.new("RGB", (3, 3))
            im.putdata(pixels)
            im.save(src)

            dashscope_svc.rgba_base_from_white_product_image(src, dest, threshold=238)
            out = Image.open(dest)
            self.assertEqual(out.mode, "RGBA")
            self.assertEqual(
                list(out.get_flattened_data()),
                [_reference_rgba_pixel(*p, 238) for p in pixels],
            )


class TestOssUploadCache(unittest.TestCase):
    def setUp(self) -> None:
        dashscope_svc.clear_oss_upload_cache()

    def tearDown(self) -> None:
        dashscope_svc.clear_oss_upload_cache()

    def test_cache_by_content_hash_and_api_key(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p1 = Path(td) / "a.png"
            p2 = Path(td) / "b_same_content.png"
            p3 = Path(td) / "c_diff.png"
            p1.write_bytes(b"same-image-bytes")
            p2.write_bytes(b"same-image-bytes")
            p3.write_bytes(b"different-bytes")

            with patch.object(
                dashscope_svc.OssUtils,
                "upload",
                side_effect=[
                    ("oss://bucket/1.png", None),
                    ("oss://bucket/2.png", None),
                    ("oss://bucket/3.png", None),
                ],
            ) as mock_upload:
                u1 = dashscope_svc.upload_local_image_for_background(api_key="k1", local_path=p1)
                u2 = dashscope_svc.upload_local_image_for_background(api_key="k1", local_path=p2)
                self.assertEqual(u1, "oss://bucket/1.png")
                self.assertEqual(u2, "oss://bucket/1.png")
                self.assertEqual(mock_upload.call_count, 1)

                # 不同 api_key 不共享缓存
                u3 = dashscope_svc.upload_local_image_for_background(api_key="k2", local_path=p1)
                self.assertEqual(u3, "oss://bucket/2.png")
                self.assertEqual(mock_upload.call_count, 2)

                # 不同内容重新上传
                u4 = dashscope_svc.upload_local_image_for_background(api_key="k1", local_path=p3)
                self.assertEqual(u4, "oss://bucket/3.png")
                self.assertEqual(mock_upload.call_count, 3)


class TestDownloadImage(unittest.TestCase):
    def _mock_resp(self, status_code: int, chunks: list[bytes] | None = None) -> MagicMock:
        resp = MagicMock()
        resp.status_code = status_code
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = False
        resp.iter_content.return_value = iter(chunks or [])
        if status_code >= 400:
            err = requests.HTTPError(f"HTTP {status_code}", response=resp)
            resp.raise_for_status.side_effect = err
        return resp

    def test_streams_and_retries_on_503(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "out.bin"
            r503 = self._mock_resp(503)
            r200 = self._mock_resp(200, [b"hello ", b"world"])
            with patch.object(dashscope_svc.requests, "get", side_effect=[r503, r200]) as m:
                dashscope_svc.download_image(
                    "https://example.com/a.jpg", dest, max_retries=3, backoff_sec=0.0
                )
            self.assertEqual(m.call_count, 2)
            self.assertEqual(dest.read_bytes(), b"hello world")
            self.assertFalse(dest.with_name(".out.bin.part").exists())

    def test_does_not_retry_on_404(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "missing.bin"
            r404 = self._mock_resp(404)
            with patch.object(dashscope_svc.requests, "get", return_value=r404) as m:
                with self.assertRaises(requests.HTTPError):
                    dashscope_svc.download_image(
                        "https://example.com/404.jpg", dest, max_retries=3, backoff_sec=0.0
                    )
            self.assertEqual(m.call_count, 1)


class TestSlotBatchGenResilience(unittest.TestCase):
    def test_partial_failure_and_retry(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            white = td_path / "white.png"
            Image.new("RGB", (8, 8), (255, 255, 255)).save(white)
            export_dir = td_path / "export"

            slot_jobs = [
                {"list_index": 0, "kind": "main", "index": 1, "prompt": "p0"},
                {"list_index": 1, "kind": "main", "index": 2, "prompt": "p1"},
                {"list_index": 2, "kind": "main", "index": 3, "prompt": "p2"},
            ]
            attempts = {"p0": 0, "p1": 0, "p2": 0}

            def fake_t2i(*, api_key, prompt, size):
                attempts[prompt] += 1
                if prompt == "p0" and attempts[prompt] == 1:
                    raise RuntimeError("temporary network glitch")
                if prompt == "p1":
                    raise RuntimeError("persistent upstream failure")
                return f"https://example.com/{prompt}.png"

            def fake_download(url, dest, **kwargs):
                Image.new("RGB", (16, 16), (10, 20, 30)).save(dest)

            def fake_postprocess(src, dest, *, is_white_slot=False):
                dest.write_bytes(b"jpg-bytes")

            progress_events: list[int] = []
            with (
                patch.object(dashscope_svc, "prompt_for_image_model", side_effect=lambda **kw: kw["prompt"]),
                patch.object(dashscope_svc, "text_to_image_first_url", side_effect=fake_t2i),
                patch.object(dashscope_svc, "download_image", side_effect=fake_download),
                patch.object(dashscope_svc, "postprocess_main_image", side_effect=fake_postprocess),
            ):
                results = slot_batch_gen.run_slot_batch_gen(
                    dashscope_api_key="k",
                    ark_api_key=None,
                    ref_whites=[white],
                    export_session=export_dir,
                    slot_jobs=slot_jobs,
                    strategy="t2i_turbo",
                    progress_cb=progress_events.append,
                    slot_retries=1,
                    retry_delay_sec=0.0,
                )

            self.assertEqual(progress_events, [1, 2, 3])
            self.assertEqual(attempts, {"p0": 2, "p1": 2, "p2": 1})
            by_idx = {r["list_index"]: r for r in results}
            self.assertEqual(by_idx[0]["status"], "completed")
            self.assertTrue(by_idx[0]["export_path"])
            self.assertEqual(by_idx[1]["status"], "failed")
            self.assertIsNone(by_idx[1]["export_path"])
            self.assertIn("persistent", by_idx[1]["error"])
            self.assertEqual(by_idx[2]["status"], "completed")

    def test_non_retryable_error_skips_retry(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            white = td_path / "white.png"
            Image.new("RGB", (8, 8), (255, 255, 255)).save(white)
            calls = 0

            def fake_t2i(*, api_key, prompt, size):
                nonlocal calls
                calls += 1
                raise RuntimeError("ModelNotOpen: please enable model")

            with (
                patch.object(dashscope_svc, "prompt_for_image_model", side_effect=lambda **kw: kw["prompt"]),
                patch.object(dashscope_svc, "text_to_image_first_url", side_effect=fake_t2i),
            ):
                results = slot_batch_gen.run_slot_batch_gen(
                    dashscope_api_key="k",
                    ark_api_key=None,
                    ref_whites=[white],
                    export_session=td_path / "export",
                    slot_jobs=[{"list_index": 0, "kind": "main", "index": 1, "prompt": "p0"}],
                    strategy="t2i_turbo",
                    slot_retries=2,
                    retry_delay_sec=0.0,
                )

            self.assertEqual(calls, 1)
            self.assertEqual(results[0]["status"], "failed")


if __name__ == "__main__":
    unittest.main()
