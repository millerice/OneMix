"""任务持久化存储与后台线程池调度（SQLite + 取消信号）。"""

from __future__ import annotations

import json
import os
import shutil
import threading
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import desc, select

from app._ensure_onemix_path import ensure as _ensure_onemix_path

_ensure_onemix_path()

from onemix.services.slot_batch_gen import run_slot_batch_gen

from app import database
from app.models import Job
from app.ref_paths import count_generation_steps, materialize_slot_jobs
from app.schemas import CreateJobBody

_TERMINAL_STATUSES = {"completed", "failed", "cancelled"}


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _job_workers() -> int:
    raw = (os.environ.get("ONEMIX_JOB_WORKERS") or "").strip()
    if raw:
        try:
            return max(1, min(32, int(raw)))
        except ValueError:
            pass
    return 4


class JobRecord:
    """对外只读/兼容任务视图（与旧内存结构保持字段一致）。"""

    def __init__(
        self,
        job_id: str,
        work_dir: Path,
        *,
        status: str = "pending",
        progress: int = 0,
        total: int = 0,
        error: Optional[str] = None,
        results: Optional[list[dict]] = None,
        export_session: Optional[Path] = None,
    ) -> None:
        self.id = job_id
        self.work_dir = work_dir
        self.status = status
        self.progress = progress
        self.total = total
        self.error = error
        self.results = results
        self.export_session = export_session


def _row_to_record(row: Job) -> JobRecord:
    work = Path(row.work_dir)
    export = work / "export"
    results: Optional[list[dict]] = None
    if row.results_json is not None:
        try:
            parsed = json.loads(row.results_json)
            if isinstance(parsed, list):
                results = parsed
        except json.JSONDecodeError:
            results = []
    return JobRecord(
        row.id,
        work,
        status=row.status,
        progress=int(row.progress or 0),
        total=int(row.total or 0),
        error=row.error,
        results=results,
        export_session=export if export.is_dir() else None,
    )


_lock = threading.Lock()
_executor: Optional[ThreadPoolExecutor] = None
_cancel_events: dict[str, threading.Event] = {}
_futures: dict[str, Future[Any]] = {}


def get_executor() -> ThreadPoolExecutor:
    global _executor
    with _lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(
                max_workers=_job_workers(), thread_name_prefix="onemix_job"
            )
        return _executor


def _update_job(
    job_id: str,
    *,
    status: str | None = None,
    progress: int | None = None,
    total: int | None = None,
    error: str | None = None,
    set_error: bool = False,
    results: list[dict] | None = None,
    finished: bool = False,
) -> Optional[JobRecord]:
    now = _utcnow_naive()
    with database.SessionLocal() as db:
        row = db.get(Job, job_id)
        if row is None:
            return None
        if status is not None:
            row.status = status
        if progress is not None:
            row.progress = int(progress)
        if total is not None:
            row.total = int(total)
        if set_error or error is not None:
            row.error = error
        if results is not None:
            row.results_json = json.dumps(results, ensure_ascii=False)
        row.updated_at = now
        if finished:
            row.finished_at = now
        db.commit()
        db.refresh(row)
        return _row_to_record(row)


def create_job_record(
    *, strategy: str | None = None, fmt: str | None = None, work_dir: Path | None = None
) -> JobRecord:
    job_id = uuid.uuid4().hex
    work = work_dir or (Path.home() / ".cache" / "OneMix" / "jobs" / job_id)
    work.mkdir(parents=True, exist_ok=True)
    now = _utcnow_naive()
    with database.SessionLocal() as db:
        row = Job(
            id=job_id,
            status="pending",
            strategy=strategy,
            fmt=fmt,
            progress=0,
            total=0,
            error=None,
            results_json=None,
            work_dir=str(work),
            created_at=now,
            updated_at=now,
            finished_at=None,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _row_to_record(row)


def get_job(job_id: str) -> Optional[JobRecord]:
    with database.SessionLocal() as db:
        row = db.get(Job, job_id)
        return _row_to_record(row) if row is not None else None


def list_jobs(limit: int = 20) -> list[JobRecord]:
    n = max(1, min(200, int(limit)))
    with database.SessionLocal() as db:
        rows = db.scalars(select(Job).order_by(desc(Job.created_at)).limit(n)).all()
        return [_row_to_record(r) for r in rows]


def recover_interrupted_jobs() -> int:
    """服务启动时将遗留的 pending/running 任务标记为 failed，避免僵尸状态。"""
    now = _utcnow_naive()
    with database.SessionLocal() as db:
        rows = db.scalars(select(Job).where(Job.status.in_(["pending", "running"]))).all()
        for row in rows:
            row.status = "failed"
            if not row.error:
                row.error = "任务因服务重启中断，已完成的槽位（如有）已保留，请重新发起任务。"
            row.updated_at = now
            row.finished_at = now
        db.commit()
        return len(rows)


def cancel_job(job_id: str) -> Optional[JobRecord]:
    """请求取消任务：未开始的立即标记 cancelled，运行中的在当前槽位完成后停止并保留已生成结果。"""
    rec = get_job(job_id)
    if rec is None:
        return None
    if rec.status in _TERMINAL_STATUSES:
        return rec
    with _lock:
        ev = _cancel_events.get(job_id)
        if ev is not None:
            ev.set()
        fut = _futures.get(job_id)
    if fut is not None and fut.cancel():
        with _lock:
            _cancel_events.pop(job_id, None)
            _futures.pop(job_id, None)
        return _update_job(
            job_id,
            status="cancelled",
            error="任务已取消。",
            set_error=True,
            finished=True,
        )
    if rec.status == "pending":
        return _update_job(
            job_id,
            status="cancelled",
            error="任务已取消。",
            set_error=True,
            finished=True,
        )
    return _update_job(job_id, error="正在取消任务，将在当前槽位结束后停止...", set_error=True)


def _run_job_sync(
    dashscope_api_key: str | None,
    ark_api_key: str | None,
    job_id: str,
    white_paths: list[Path],
    body: CreateJobBody,
    cancel_event: Optional[threading.Event] = None,
) -> None:
    try:
        rec = get_job(job_id)
        if rec is None:
            return
        if (cancel_event and cancel_event.is_set()) or rec.status == "cancelled":
            _update_job(
                job_id,
                status="cancelled",
                error="任务已取消。",
                set_error=True,
                finished=True,
            )
            return

        export_session = rec.work_dir / "export"
        export_session.mkdir(parents=True, exist_ok=True)
        materialized = materialize_slot_jobs(list(body.slot_jobs), white_paths)
        only = set(body.only_indices) if body.only_indices is not None else None
        total = count_generation_steps(materialized, only, body.skip_done)
        if total == 0:
            _update_job(
                job_id,
                status="completed",
                progress=0,
                total=0,
                results=[],
                error=None,
                set_error=True,
                finished=True,
            )
            return

        _update_job(job_id, status="running", progress=0, total=total, results=[])

        def on_slot_done(partial: list[dict]) -> None:
            _update_job(job_id, progress=len(partial), results=partial)

        try:
            results = run_slot_batch_gen(
                dashscope_api_key=dashscope_api_key,
                ark_api_key=ark_api_key,
                ref_whites=white_paths,
                export_session=export_session,
                slot_jobs=materialized,
                fmt=body.fmt,
                strategy=body.strategy,
                only_indices=body.only_indices,
                skip_done=body.skip_done,
                cancel_check=cancel_event.is_set if cancel_event else None,
                on_slot_done=on_slot_done,
            )
        except Exception as e:  # noqa: BLE001
            _update_job(job_id, status="failed", error=str(e), set_error=True, finished=True)
            return

        if cancel_event and cancel_event.is_set():
            _update_job(
                job_id,
                status="cancelled",
                progress=len(results),
                results=results,
                error="任务已取消。",
                set_error=True,
                finished=True,
            )
            return

        failed_items = [r for r in results if r.get("status") == "failed" or not r.get("export_path")]
        succeeded_count = len(results) - len(failed_items)
        if failed_items and succeeded_count == 0:
            first_err = failed_items[0].get("error") or "未知错误"
            _update_job(
                job_id,
                status="failed",
                progress=total,
                results=results,
                error=f"全部 {len(failed_items)} 个槽位生成失败：{first_err}",
                set_error=True,
                finished=True,
            )
        elif failed_items:
            summary = "; ".join(
                f"#{it.get('list_index')}: {it.get('error') or '未知错误'}"
                for it in failed_items[:5]
            )
            _update_job(
                job_id,
                status="completed",
                progress=total,
                results=results,
                error=f"部分槽位失败（成功 {succeeded_count}，失败 {len(failed_items)}）：{summary}",
                set_error=True,
                finished=True,
            )
        else:
            _update_job(
                job_id,
                status="completed",
                progress=total,
                results=results,
                error=None,
                set_error=True,
                finished=True,
            )
    finally:
        with _lock:
            _cancel_events.pop(job_id, None)
            _futures.pop(job_id, None)


def start_generate_job(
    *,
    dashscope_api_key: str | None,
    ark_api_key: str | None,
    white_sources: list[Path],
    body: CreateJobBody,
) -> str:
    rec = create_job_record(strategy=body.strategy, fmt=body.fmt)
    whites_dir = rec.work_dir / "whites"
    whites_dir.mkdir(parents=True, exist_ok=True)
    stable_whites: list[Path] = []
    for i, p in enumerate(white_sources):
        dest = whites_dir / f"white_{i:02d}{p.suffix or '.png'}"
        shutil.copy2(p, dest)
        stable_whites.append(dest)

    body_copy = body.model_copy(deep=True)
    cancel_event = threading.Event()
    with _lock:
        _cancel_events[rec.id] = cancel_event

    def task() -> None:
        _run_job_sync(
            dashscope_api_key,
            ark_api_key,
            rec.id,
            stable_whites,
            body_copy,
            cancel_event,
        )

    fut = get_executor().submit(task)
    with _lock:
        _futures[rec.id] = fut
    return rec.id


def delete_job_disk(job_id: str) -> None:
    cancel_job(job_id)
    rec = get_job(job_id)
    if rec and rec.work_dir.is_dir():
        shutil.rmtree(rec.work_dir, ignore_errors=True)
    with database.SessionLocal() as db:
        row = db.get(Job, job_id)
        if row is not None:
            db.delete(row)
            db.commit()
