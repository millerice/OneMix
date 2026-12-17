"""API 运行时共用工具：阻塞任务线程池、临时上传文件管理与 Provider 工厂。"""

from __future__ import annotations

import asyncio
import gc
import os
import tempfile
import time
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TypeVar

from fastapi import HTTPException, UploadFile

from app.providers.dashscope_provider import DashScopeProvider
from app.security import validate_image_bytes

T = TypeVar("T")

_api_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="onemix_api")


def get_provider() -> DashScopeProvider:
    return DashScopeProvider()


async def run_blocking(call: Callable[[], T]) -> T:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_api_pool, call)


def write_temp_upload(data: bytes, suffix: str) -> Path:
    """写入临时文件并立即关闭句柄，避免 Windows 上 mkstemp 未关闭导致无法删除。"""
    fd, name = tempfile.mkstemp(suffix=suffix)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    return Path(name)


def try_unlink(path: Path) -> None:
    """删除临时文件；若第三方 SDK 仍短暂占用，则重试。"""
    for i in range(12):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            gc.collect()
            time.sleep(0.04 * (i + 1))
        except FileNotFoundError:
            return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


@asynccontextmanager
async def temp_image_uploads(
    files: list[UploadFile],
    *,
    max_bytes: int,
    too_large_msg: str = "单张图片过大",
    skip_empty: bool = False,
) -> AsyncIterator[list[Path]]:
    """批量校验并落盘上传图片，退出上下文时自动清理全部临时文件。"""
    paths: list[Path] = []
    try:
        for uf in files:
            data = await uf.read()
            if not data and skip_empty:
                continue
            if len(data) > max_bytes:
                raise HTTPException(413, too_large_msg)
            suf = validate_image_bytes(data, uf.filename)
            paths.append(write_temp_upload(data, suf))
        yield paths
    finally:
        for p in paths:
            try_unlink(p)
