"""OCR、关键信息提取与竞品图分析路由。"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.deps import resolve_api_key
from app.providers.dashscope_provider import DashScopeProvider
from app.runtime import (
    get_provider,
    run_blocking,
    temp_image_uploads,
    try_unlink,
    write_temp_upload,
)
from app.schemas import ExtractInfoOut
from app.security import validate_image_bytes
from onemix.services import dashscope_svc

router = APIRouter(tags=["ocr"])


def _decode_text_bytes(data: bytes) -> str:
    for enc in ("utf-8", "utf-8-sig", "gb18030", "gbk"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _parse_text_file(name: str, data: bytes) -> str:
    suffix = Path(name).suffix.lower()
    txt = _decode_text_bytes(data)
    if suffix == ".csv":
        rows = list(csv.reader(txt.splitlines()))
        return "\n".join(["\t".join(r) for r in rows if r])
    return txt


def _is_image_upload(name: str, content_type: str | None) -> bool:
    suf = Path(name).suffix.lower()
    if content_type and content_type.startswith("image/"):
        return True
    return suf in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}


@router.post("/ocr")
async def api_ocr(
    api_key: Annotated[str, Depends(resolve_api_key)],
    provider: Annotated[DashScopeProvider, Depends(get_provider)],
    image: UploadFile = File(...),
) -> dict[str, str]:
    async with temp_image_uploads(
        [image], max_bytes=25 * 1024 * 1024, too_large_msg="图片过大"
    ) as paths:
        tmp_path = paths[0]
        text = await run_blocking(
            lambda: provider.ocr_from_image(api_key=api_key, image_path=tmp_path)
        )
    return {"text": text}


@router.post("/extract/key-info", response_model=ExtractInfoOut)
async def api_extract_key_info(
    api_key: Annotated[str, Depends(resolve_api_key)],
    files: list[UploadFile] = File(...),
) -> ExtractInfoOut:
    if not files:
        raise HTTPException(400, "请至少上传一个文件")

    merged_parts: list[str] = []
    image_count = 0
    text_count = 0
    temp_images: list[Path] = []
    try:
        for f in files:
            name = f.filename or "unknown"
            data = await f.read()
            if not data:
                continue
            if len(data) > 30 * 1024 * 1024:
                raise HTTPException(413, f"文件过大: {name}")
            if _is_image_upload(name, f.content_type):
                img_suffix = validate_image_bytes(data, name)
                image_count += 1
                p = write_temp_upload(data, img_suffix)
                temp_images.append(p)
                text = await run_blocking(
                    lambda _p=p: dashscope_svc.ocr_from_image(api_key=api_key, image_path=_p)
                )
                merged_parts.append(f"## 文件: {name}\n{text.strip()}")
            else:
                text_count += 1
                parsed = _parse_text_file(name, data).strip()
                if parsed:
                    merged_parts.append(f"## 文件: {name}\n{parsed}")
        merged_text = "\n\n".join([x for x in merged_parts if x.strip()]).strip()
        if not merged_text:
            raise HTTPException(400, "未解析出有效文本，请检查上传内容")

        extracted = await run_blocking(
            lambda: dashscope_svc.extract_key_info_from_text(
                api_key=api_key, text=merged_text
            )
        )
        return ExtractInfoOut(
            merged_text=merged_text,
            extracted_json=extracted,
            source_stats={
                "file_count": len(files),
                "image_count": image_count,
                "text_count": text_count,
            },
        )
    finally:
        for p in temp_images:
            try_unlink(p)


@router.post("/competitor")
async def api_competitor(
    api_key: Annotated[str, Depends(resolve_api_key)],
    provider: Annotated[DashScopeProvider, Depends(get_provider)],
    images: list[UploadFile] = File(...),
) -> dict[str, str]:
    async with temp_image_uploads(
        images, max_bytes=25 * 1024 * 1024, too_large_msg="单张图片过大"
    ) as paths:
        text = await run_blocking(
            lambda: provider.competitor_to_prompt(api_key=api_key, image_paths=paths)
        )
    return {"text": text}
