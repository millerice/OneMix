"""安全防护：访问令牌鉴权、CORS 配置解析、滑动窗口限流、路径与上传校验。"""

from __future__ import annotations

import hmac
import io
import os
import re
import threading
import time
from collections import deque
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response
from PIL import Image, UnidentifiedImageError
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

ACCESS_TOKEN_HEADER = "X-OneMix-Token"
ACCESS_TOKEN_COOKIE = "onemix_token"

DEFAULT_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8767",
    "http://127.0.0.1:8767",
]

ALLOWED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
_PIL_FORMAT_TO_SUFFIX = {
    "PNG": ".png",
    "JPEG": ".jpg",
    "WEBP": ".webp",
    "BMP": ".bmp",
    "GIF": ".gif",
}
_JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_SAFE_METHODS = {"GET", "HEAD"}
_PUBLIC_API_PATHS = {"/api/auth/status", "/api/auth/logout"}
_HEAVY_POST_PATHS = {
    "/api/jobs",
    "/api/jobs/bundle-all",
    "/api/ocr",
    "/api/extract/key-info",
    "/api/competitor",
    "/api/plan/slots",
    "/api/plan/single",
}


def _env_int(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
        return max(0, val)
    except ValueError:
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def get_configured_access_tokens() -> tuple[str, ...]:
    """从环境变量 ONEMIX_ACCESS_TOKEN 读取允许的访问令牌（支持逗号分隔多个）。"""
    raw = os.environ.get("ONEMIX_ACCESS_TOKEN") or ""
    tokens = tuple(t.strip() for t in raw.split(",") if t.strip())
    return tokens


def is_auth_enabled() -> bool:
    return bool(get_configured_access_tokens())


def verify_access_token(candidate: str | None) -> bool:
    if not candidate:
        return False
    cand = candidate.strip()
    if not cand:
        return False
    tokens = get_configured_access_tokens()
    if not tokens:
        return True
    matched = False
    for expected in tokens:
        if hmac.compare_digest(cand, expected):
            matched = True
    return matched


def parse_cors_config() -> tuple[list[str], bool]:
    """解析 CORS 配置；若使用通配符 ``*``，强制关闭 ``allow_credentials``。"""
    raw = (os.environ.get("ONEMIX_CORS_ORIGINS") or "").strip()
    if not raw:
        return list(DEFAULT_CORS_ORIGINS), True
    origins = [o.strip() for o in raw.split(",") if o.strip()]
    if not origins:
        return list(DEFAULT_CORS_ORIGINS), True
    if "*" in origins:
        return ["*"], False
    return origins, True


def extract_client_ip(request: Request) -> str:
    if _env_bool("ONEMIX_TRUST_PROXY", False):
        xff = request.headers.get("x-forwarded-for") or ""
        if xff:
            first = xff.split(",")[0].strip()
            if first:
                return first
        real_ip = (request.headers.get("x-real-ip") or "").strip()
        if real_ip:
            return real_ip
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


class SlidingWindowRateLimiter:
    """线程安全的内存滑动窗口限流器。"""

    def __init__(self, limit: int, window_seconds: float = 60.0, max_keys: int = 4096) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def allow(self, key: str, now: float | None = None) -> tuple[bool, int]:
        if self.limit <= 0:
            return True, 0
        ts = time.monotonic() if now is None else now
        cutoff = ts - self.window_seconds
        with self._lock:
            if len(self._buckets) > self.max_keys:
                self._prune_locked(cutoff)
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = deque()
                self._buckets[key] = bucket
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.limit:
                retry_after = max(1, int(self.window_seconds - (ts - bucket[0])) + 1)
                return False, retry_after
            bucket.append(ts)
            return True, 0

    def _prune_locked(self, cutoff: float) -> None:
        stale = [k for k, dq in self._buckets.items() if not dq or dq[-1] <= cutoff]
        for k in stale:
            self._buckets.pop(k, None)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


def _is_https_request(request: Request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if proto:
        return proto == "https"
    return request.url.scheme == "https"


def is_request_authenticated(request: Request) -> tuple[bool, str | None]:
    """检查请求是否通过鉴权，返回 (是否通过, 通过校验的 header token)。"""
    if not is_auth_enabled():
        return True, None
    header_token = (request.headers.get(ACCESS_TOKEN_HEADER) or "").strip()
    if header_token and verify_access_token(header_token):
        return True, header_token
    if request.method.upper() in _SAFE_METHODS:
        cookie_token = (request.cookies.get(ACCESS_TOKEN_COOKIE) or "").strip()
        if cookie_token and verify_access_token(cookie_token):
            return True, None
    return False, None


class SecurityMiddleware(BaseHTTPMiddleware):
    """统一处理 API 限流与访问令牌鉴权。"""

    def __init__(
        self,
        app,
        *,
        rate_limit_per_min: int | None = None,
        heavy_rate_limit_per_min: int | None = None,
    ) -> None:
        super().__init__(app)
        self.global_limiter = SlidingWindowRateLimiter(
            limit=_env_int("ONEMIX_RATE_LIMIT_PER_MIN", 180)
            if rate_limit_per_min is None
            else rate_limit_per_min,
            window_seconds=60.0,
        )
        self.heavy_limiter = SlidingWindowRateLimiter(
            limit=_env_int("ONEMIX_HEAVY_RATE_LIMIT_PER_MIN", 30)
            if heavy_rate_limit_per_min is None
            else heavy_rate_limit_per_min,
            window_seconds=60.0,
        )

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        method = request.method.upper()
        path = request.url.path

        if method == "OPTIONS" or not (path == "/api" or path.startswith("/api/")):
            return await call_next(request)

        # 限流（按客户端 IP）
        client_ip = extract_client_ip(request)
        ok, retry_after = self.global_limiter.allow(client_ip)
        if not ok:
            return JSONResponse(
                status_code=429,
                content={"detail": "请求过于频繁，请稍后再试。"},
                headers={"Retry-After": str(retry_after)},
            )
        if method == "POST" and path in _HEAVY_POST_PATHS:
            ok_h, retry_h = self.heavy_limiter.allow(client_ip)
            if not ok_h:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "生成/解析请求过于频繁，请稍后再试。"},
                    headers={"Retry-After": str(retry_h)},
                )

        # 鉴权（公开认证状态/登出接口放行）
        verified_header_token: str | None = None
        if path not in _PUBLIC_API_PATHS and is_auth_enabled():
            authed, verified_header_token = is_request_authenticated(request)
            if not authed:
                return JSONResponse(
                    status_code=401,
                    content={
                        "detail": (
                            f"未授权：服务端已启用访问鉴权，请在请求头 {ACCESS_TOKEN_HEADER} "
                            "中提供有效的访问令牌。"
                        )
                    },
                )

        response = await call_next(request)

        # 当通过 header token 校验时，写入 HttpOnly Cookie 供同源 <img>/<video> 标签自动携带
        if (
            verified_header_token
            and path != "/api/auth/logout"
            and request.cookies.get(ACCESS_TOKEN_COOKIE) != verified_header_token
        ):
            response.set_cookie(
                key=ACCESS_TOKEN_COOKIE,
                value=verified_header_token,
                httponly=True,
                samesite="lax",
                secure=_is_https_request(request),
                path="/api",
            )
        return response


def get_jobs_root() -> Path:
    return (Path.home() / ".cache" / "OneMix" / "jobs").resolve()


def validate_job_id(job_id: str) -> str:
    if not _JOB_ID_RE.fullmatch(job_id or ""):
        raise HTTPException(400, "无效的任务 ID")
    return job_id


def safe_job_export_dir(job_id: str) -> Path:
    """校验 job_id 并返回位于任务缓存根目录内的 export 路径，防止路径穿越。"""
    clean_id = validate_job_id(job_id)
    root = get_jobs_root()
    candidate = (root / clean_id / "export").resolve()
    if not candidate.is_relative_to(root):
        raise HTTPException(400, "无效的任务 ID")
    return candidate


def validate_image_bytes(data: bytes, filename: str | None = None) -> str:
    """校验上传字节确实为受支持的图片格式，并返回安全扩展名。"""
    if not data:
        raise HTTPException(400, "图片文件为空")
    try:
        with Image.open(io.BytesIO(data)) as img:
            fmt = (img.format or "").upper()
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError) as e:
        raise HTTPException(400, f"不支持或已损坏的图片文件: {filename or 'image'}") from e

    if fmt not in _PIL_FORMAT_TO_SUFFIX:
        raise HTTPException(400, f"不支持的图片格式（{fmt or 'unknown'}）: {filename or 'image'}")

    raw_suffix = Path(filename or "").suffix.lower()
    if raw_suffix in ALLOWED_IMAGE_SUFFIXES:
        return raw_suffix
    return _PIL_FORMAT_TO_SUFFIX[fmt]
