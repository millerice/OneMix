"""生成任务路由：创建、查询、取消、结果预览与 ZIP 打包。"""

from __future__ import annotations

import json
import os
import tempfile
import zipfile
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app import jobs_store
from app.database import get_db
from app.deps import get_ark_api_key_optional, get_dashscope_api_key_optional
from app.runtime import temp_image_uploads, try_unlink
from app.schemas import BundleAllBody, CreateJobBody, JobStatusOut
from app.security import safe_job_export_dir, validate_job_id
from onemix.services import dashscope_svc

router = APIRouter(prefix="/jobs", tags=["jobs"])

_ALREADY_COMPRESSED_SUFFIXES = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".gif",
    ".mp4",
    ".mov",
    ".zip",
}


def _zip_compression_for(path: Path) -> int:
    return (
        zipfile.ZIP_STORED
        if path.suffix.lower() in _ALREADY_COMPRESSED_SUFFIXES
        else zipfile.ZIP_DEFLATED
    )


def _create_temp_zip_path() -> Path:
    fd, name = tempfile.mkstemp(prefix="onemix_bundle_", suffix=".zip")
    os.close(fd)
    return Path(name)


def _record_to_out(rec: jobs_store.JobRecord) -> JobStatusOut:
    session_rel = "export" if rec.export_session and rec.export_session.is_dir() else None
    return JobStatusOut(
        id=rec.id,
        status=rec.status,  # type: ignore[arg-type]
        progress=rec.progress,
        total=rec.total,
        error=rec.error,
        results=rec.results,
        session_rel=session_rel,
    )


def _resolve_result_file(
    job_id: str,
    list_index: int,
    *,
    kind: str | None = None,
    index: int | None = None,
) -> Path | None:
    """定位任务中某槽位的导出文件（记录结果优先，磁盘回退）。"""
    job_id = validate_job_id(job_id)
    rec = jobs_store.get_job(job_id)
    if rec is not None and rec.results:
        target = next(
            (x for x in rec.results if int(x.get("list_index", -1)) == list_index),
            None,
        )
        if target and target.get("export_path"):
            p = Path(str(target.get("export_path", ""))).expanduser().resolve()
            if p.is_file() and p.is_relative_to(rec.work_dir.resolve()):
                return p
    exp = safe_job_export_dir(job_id)
    if rec is not None and rec.export_session and rec.export_session.is_dir():
        exp = rec.export_session
    if not exp.is_dir():
        return None
    if kind and index is not None and index >= 1:
        prefix = {"main": "main", "detail": "detail", "video": "video"}.get(kind)
        folder = {"main": "主图", "detail": "详情", "video": "视频"}.get(kind)
        if prefix and folder:
            for cand in (
                exp / folder / f"{prefix}_{index:02d}.jpg",
                exp / folder / f"{prefix}_{index:02d}.jpeg",
                exp / folder / f"{prefix}_{index:02d}.png",
                exp / folder / f"{prefix}_{index:02d}.mp4",
            ):
                if cand.is_file():
                    return cand
            hits = (
                sorted((exp / folder).glob(f"{prefix}_{index:02d}.*"))
                if (exp / folder).is_dir()
                else []
            )
            if hits:
                return hits[0]
    candidates = (
        sorted(exp.rglob("*.jpg"))
        + sorted(exp.rglob("*.jpeg"))
        + sorted(exp.rglob("*.png"))
        + sorted(exp.rglob("*.mp4"))
    )
    if 0 <= list_index < len(candidates):
        return candidates[list_index]
    return None


@router.get("", response_model=list[JobStatusOut])
def api_list_jobs(limit: int = Query(default=20, ge=1, le=200)) -> list[JobStatusOut]:
    return [_record_to_out(rec) for rec in jobs_store.list_jobs(limit=limit)]


@router.post("", response_model=JobStatusOut)
async def api_create_job(
    db: Annotated[Session, Depends(get_db)],
    x_dashscope_key: Annotated[str | None, Header(alias="X-DashScope-Key")] = None,
    x_ark_key: Annotated[str | None, Header(alias="X-Ark-Key")] = None,
    authorization: Annotated[str | None, Header()] = None,
    whites: list[UploadFile] = File(...),
    job: str = Form(...),
) -> JobStatusOut:
    if not whites:
        raise HTTPException(400, "请至少上传一张白底商品图")
    try:
        body = CreateJobBody.model_validate(json.loads(job))
    except (json.JSONDecodeError, ValueError) as e:
        raise HTTPException(400, f"job 字段 JSON 无效: {e}") from e

    dashscope_key = get_dashscope_api_key_optional(
        db=db, x_dashscope_key=x_dashscope_key, authorization=authorization
    )
    ark_key = get_ark_api_key_optional(db=db, x_ark_key=x_ark_key)
    if dashscope_svc.strategy_requires_ark(body.strategy):
        if not ark_key:
            raise HTTPException(
                401,
                "缺少 ARK API Key：请在前端保存豆包/即梦 Key，或通过请求头 X-Ark-Key / 环境变量 ARK_API_KEY 提供。",
            )
    elif not dashscope_key:
        raise HTTPException(
            401,
            "缺少 DashScope API Key：请在前端保存阿里百炼 Key，或通过请求头 X-DashScope-Key / Authorization 提供。",
        )

    async with temp_image_uploads(
        whites, max_bytes=40 * 1024 * 1024, too_large_msg="单张白底图过大"
    ) as tmp_paths:
        job_id = jobs_store.start_generate_job(
            dashscope_api_key=dashscope_key,
            ark_api_key=ark_key,
            white_sources=tmp_paths,
            body=body,
        )

    return JobStatusOut(id=job_id, status="pending", progress=0, total=0)


@router.post("/bundle-all")
def api_jobs_bundle_all(body: BundleAllBody) -> FileResponse:
    """将主图 / 详情图 / 视频按分类打包为一个 ZIP（落临时文件流式返回，避免大文件占满内存）。"""
    folder_by_kind = {"main": "主图", "detail": "详情", "video": "视频"}
    prefix_by_kind = {"main": "main", "detail": "detail", "video": "video"}
    default_ext = {"main": ".jpg", "detail": ".jpg", "video": ".mp4"}

    tmp_zip = _create_temp_zip_path()
    packed = 0
    used_names: set[str] = set()
    try:
        with zipfile.ZipFile(tmp_zip, "w", allowZip64=True) as zf:
            for item in body.items:
                src = _resolve_result_file(
                    item.job_id,
                    item.list_index,
                    kind=item.kind,
                    index=item.index,
                )
                if src is None or not src.is_file():
                    continue
                folder = folder_by_kind[item.kind]
                prefix = prefix_by_kind[item.kind]
                ext = src.suffix.lower() or default_ext[item.kind]
                arc = f"{folder}/{prefix}_{item.index:02d}{ext}"
                if arc in used_names:
                    stem = f"{prefix}_{item.index:02d}"
                    n = 2
                    while f"{folder}/{stem}_{n}{ext}" in used_names:
                        n += 1
                    arc = f"{folder}/{stem}_{n}{ext}"
                used_names.add(arc)
                zf.write(src, arcname=arc, compress_type=_zip_compression_for(src))
                packed += 1

        if packed == 0:
            raise HTTPException(400, "没有可打包的生成结果，请先完成主图/详情图/视频生成")
    except Exception:
        try_unlink(tmp_zip)
        raise

    safe_name = "".join(
        c if (c.isascii() and (c.isalnum() or c in "-_")) else "_"
        for c in (body.product_name or "onemix").strip()
    ).strip("_") or "onemix"
    filename = f"{safe_name}_all_assets.zip"
    return FileResponse(
        path=str(tmp_zip),
        media_type="application/zip",
        filename=filename,
        background=BackgroundTask(try_unlink, tmp_zip),
    )


@router.get("/{job_id}", response_model=JobStatusOut)
def api_get_job(job_id: str) -> JobStatusOut:
    job_id = validate_job_id(job_id)
    rec = jobs_store.get_job(job_id)
    if rec is None:
        exp = safe_job_export_dir(job_id)
        if exp.is_dir():
            return JobStatusOut(
                id=job_id,
                status="completed",
                progress=0,
                total=0,
                error=None,
                results=[],
                session_rel="export",
            )
        return JobStatusOut(
            id=job_id,
            status="failed",
            progress=0,
            total=0,
            error="任务不存在或已被清理。",
            results=[],
            session_rel=None,
        )
    return _record_to_out(rec)


@router.post("/{job_id}/cancel", response_model=JobStatusOut)
def api_cancel_job(job_id: str) -> JobStatusOut:
    job_id = validate_job_id(job_id)
    rec = jobs_store.cancel_job(job_id)
    if rec is None:
        raise HTTPException(404, "任务不存在")
    return _record_to_out(rec)


@router.get("/{job_id}/bundle")
def api_job_bundle(job_id: str) -> FileResponse:
    job_id = validate_job_id(job_id)
    rec = jobs_store.get_job(job_id)
    exp = rec.work_dir / "export" if rec is not None else safe_job_export_dir(job_id)
    if not exp.is_dir():
        raise HTTPException(400, "导出目录不存在")
    tmp_zip = _create_temp_zip_path()
    try:
        with zipfile.ZipFile(tmp_zip, "w", allowZip64=True) as zf:
            for p in sorted(exp.rglob("*")):
                if p.is_file():
                    arc = p.relative_to(exp).as_posix()
                    zf.write(p, arcname=arc, compress_type=_zip_compression_for(p))
    except Exception:
        try_unlink(tmp_zip)
        raise
    return FileResponse(
        path=str(tmp_zip),
        media_type="application/zip",
        filename=f"onemix_{job_id}.zip",
        background=BackgroundTask(try_unlink, tmp_zip),
    )


@router.get("/{job_id}/result/{list_index}")
def api_job_result_preview(job_id: str, list_index: int) -> FileResponse:
    job_id = validate_job_id(job_id)
    rec = jobs_store.get_job(job_id)
    if rec is None:
        exp = safe_job_export_dir(job_id)
        if not exp.is_dir():
            raise HTTPException(404, "任务不存在")
        candidates = (
            sorted(exp.rglob("*.jpg"))
            + sorted(exp.rglob("*.jpeg"))
            + sorted(exp.rglob("*.png"))
            + sorted(exp.rglob("*.mp4"))
        )
        if list_index < 0 or list_index >= len(candidates):
            raise HTTPException(404, "槽位结果不存在")
        p = candidates[list_index]
        media = "video/mp4" if p.suffix.lower() == ".mp4" else None
        return FileResponse(path=str(p), media_type=media) if media else FileResponse(path=str(p))
    if not rec.results:
        raise HTTPException(404, "任务结果不存在")

    target = next((x for x in rec.results if int(x.get("list_index", -1)) == list_index), None)
    if not target or not target.get("export_path"):
        raise HTTPException(404, "槽位结果不存在")

    p = Path(str(target.get("export_path", ""))).expanduser().resolve()
    if not p.is_file() or not p.is_relative_to(rec.work_dir.resolve()):
        raise HTTPException(404, "结果文件不存在")
    if p.suffix.lower() == ".mp4":
        return FileResponse(path=str(p), media_type="video/mp4")
    return FileResponse(path=str(p))
