"""P2 路由拆分 & P3 SQLite 任务持久化、恢复与取消单元测试。"""

from __future__ import annotations

import io
import os
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import database, jobs_store, models
from app.main import app
from app.schemas import CreateJobBody, SlotJobIn
from onemix.services import dashscope_svc, plan_parsing, postprocess, size_profiles, strategies


class TestJobsStorePersistence(unittest.TestCase):
    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        db_path = self.root / "test_onemix.db"
        self.engine = create_engine(
            "sqlite:///" + db_path.as_posix(),
            connect_args={"check_same_thread": False},
        )
        models.Base.metadata.create_all(bind=self.engine)
        self.session_factory = sessionmaker(
            autocommit=False, autoflush=False, bind=self.engine
        )
        self.patcher = patch.object(database, "SessionLocal", self.session_factory)
        self.patcher.start()

    def tearDown(self) -> None:
        self.patcher.stop()
        self.engine.dispose()
        self.td.cleanup()

    def test_crud_and_list_order(self) -> None:
        r1 = jobs_store.create_job_record(strategy="t2i_turbo", fmt="JPG", work_dir=self.root / "j1")
        r2 = jobs_store.create_job_record(strategy="background_v2", fmt="JPG", work_dir=self.root / "j2")
        self.assertEqual(r1.status, "pending")

        got = jobs_store.get_job(r1.id)
        self.assertIsNotNone(got)
        assert got is not None
        self.assertEqual(got.id, r1.id)

        items = jobs_store.list_jobs(limit=10)
        self.assertEqual([x.id for x in items], [r2.id, r1.id])

        jobs_store.delete_job_disk(r1.id)
        self.assertIsNone(jobs_store.get_job(r1.id))
        self.assertFalse((self.root / "j1").exists())

    def test_recover_interrupted_jobs(self) -> None:
        j_pending = jobs_store.create_job_record(work_dir=self.root / "jp")
        j_running = jobs_store.create_job_record(work_dir=self.root / "jr")
        j_done = jobs_store.create_job_record(work_dir=self.root / "jd")
        jobs_store._update_job(j_running.id, status="running", progress=1, total=3)
        jobs_store._update_job(j_done.id, status="completed", progress=2, total=2, results=[])

        recovered = jobs_store.recover_interrupted_jobs()
        self.assertEqual(recovered, 2)
        self.assertEqual(jobs_store.get_job(j_pending.id).status, "failed")  # type: ignore[union-attr]
        self.assertEqual(jobs_store.get_job(j_running.id).status, "failed")  # type: ignore[union-attr]
        self.assertEqual(jobs_store.get_job(j_done.id).status, "completed")  # type: ignore[union-attr]

    def test_cancel_pending_and_terminal(self) -> None:
        jp = jobs_store.create_job_record(work_dir=self.root / "cp")
        res = jobs_store.cancel_job(jp.id)
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res.status, "cancelled")

        jd = jobs_store.create_job_record(work_dir=self.root / "cd")
        jobs_store._update_job(jd.id, status="completed", progress=1, total=1)
        res2 = jobs_store.cancel_job(jd.id)
        assert res2 is not None
        self.assertEqual(res2.status, "completed")

    def test_run_job_sync_cancels_mid_batch_and_keeps_completed_slots(self) -> None:
        white = self.root / "w.png"
        Image.new("RGB", (8, 8), (255, 255, 255)).save(white)
        rec = jobs_store.create_job_record(work_dir=self.root / "job_cancel")
        body = CreateJobBody(
            strategy="t2i_turbo",
            slot_jobs=[
                SlotJobIn(list_index=0, kind="main", index=1, prompt="p0"),
                SlotJobIn(list_index=1, kind="main", index=2, prompt="p1"),
            ],
        )
        cancel_ev = threading.Event()
        calls = 0

        def fake_t2i(*, api_key, prompt, size):
            nonlocal calls
            calls += 1
            return f"https://example.com/{prompt}.png"

        def fake_download(url, dest, **kwargs):
            Image.new("RGB", (8, 8), (1, 2, 3)).save(dest)

        def fake_postprocess(src, dest, *, is_white_slot=False):
            dest.write_bytes(b"ok")
            # 第 1 个槽位完成后触发取消
            cancel_ev.set()

        with (
            patch.object(dashscope_svc, "prompt_for_image_model", side_effect=lambda **kw: kw["prompt"]),
            patch.object(dashscope_svc, "text_to_image_first_url", side_effect=fake_t2i),
            patch.object(dashscope_svc, "download_image", side_effect=fake_download),
            patch.object(dashscope_svc, "postprocess_main_image", side_effect=fake_postprocess),
        ):
            jobs_store._run_job_sync("k", None, rec.id, [white], body, cancel_event=cancel_ev)

        self.assertEqual(calls, 1)
        final = jobs_store.get_job(rec.id)
        assert final is not None
        self.assertEqual(final.status, "cancelled")
        self.assertEqual(final.progress, 1)
        self.assertEqual(len(final.results or []), 1)
        self.assertEqual((final.results or [])[0]["status"], "completed")

    def test_routers_list_cancel_bundle(self) -> None:
        rec = jobs_store.create_job_record(work_dir=self.root / "job_http")
        exp = rec.work_dir / "export" / "主图"
        exp.mkdir(parents=True)
        img = exp / "main_01.jpg"
        img.write_bytes(b"jpeg-bytes")
        jobs_store._update_job(
            rec.id,
            status="completed",
            progress=1,
            total=1,
            results=[{"list_index": 0, "export_path": str(img), "status": "completed"}],
        )

        with patch.dict(os.environ, {"ONEMIX_ACCESS_TOKEN": ""}):
            client = TestClient(app)
            r_list = client.get("/api/jobs")
            self.assertEqual(r_list.status_code, 200)
            self.assertEqual(r_list.json()[0]["id"], rec.id)

            r_bundle = client.get(f"/api/jobs/{rec.id}/bundle")
            self.assertEqual(r_bundle.status_code, 200)
            with zipfile.ZipFile(io.BytesIO(r_bundle.content)) as zf:
                info = zf.getinfo("主图/main_01.jpg")
                self.assertEqual(info.compress_type, zipfile.ZIP_STORED)

            r_all = client.post(
                "/api/jobs/bundle-all",
                json={
                    "product_name": "测试商品",
                    "items": [{"job_id": rec.id, "list_index": 0, "kind": "main", "index": 1}],
                },
            )
            self.assertEqual(r_all.status_code, 200)

            r_404 = client.post("/api/jobs/nonexistent123/cancel")
            self.assertEqual(r_404.status_code, 404)


class TestDashscopeFacadeExports(unittest.TestCase):
    def test_facade_reexports_match_submodules(self) -> None:
        self.assertIs(dashscope_svc.is_doubao_strategy, strategies.is_doubao_strategy)
        self.assertIs(dashscope_svc.format_model_size, size_profiles.format_model_size)
        self.assertIs(dashscope_svc._parse_slot_plan_lines, plan_parsing._parse_slot_plan_lines)
        self.assertIs(
            dashscope_svc.rgba_base_from_white_product_image,
            postprocess.rgba_base_from_white_product_image,
        )
        self.assertIs(dashscope_svc.download_image, postprocess.download_image)


if __name__ == "__main__":
    unittest.main()
