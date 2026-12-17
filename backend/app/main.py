"""OneMix FastAPI 入口：应用生命周期、中间件、健康检查与路由注册。"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.database import init_db
from app.jobs_store import recover_interrupted_jobs
from app.routers import jobs as jobs_routes
from app.routers import ocr as ocr_routes
from app.routers import plan as plan_routes
from app.routers import settings as settings_routes
from app.security import (
    ACCESS_TOKEN_COOKIE,
    SecurityMiddleware,
    is_auth_enabled,
    is_request_authenticated,
    parse_cors_config,
)

logger = logging.getLogger("onemix.api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    recovered = recover_interrupted_jobs()
    if recovered:
        logger.warning("检测到 %d 个上次服务重启时中断的任务，已标记为 failed。", recovered)
    if not is_auth_enabled():
        logger.warning(
            "ONEMIX_ACCESS_TOKEN 未设置，API 当前处于无鉴权模式（仅建议本机使用）。"
            "公网或团队部署请务必设置环境变量 ONEMIX_ACCESS_TOKEN。"
        )
    yield


app = FastAPI(title="OneMix API", version="0.1.0", lifespan=lifespan)
app.include_router(settings_routes.router, prefix="/api")
app.include_router(ocr_routes.router, prefix="/api")
app.include_router(plan_routes.router, prefix="/api")
app.include_router(jobs_routes.router, prefix="/api")

# Starlette 后注册的中间件位于外层：CORS 包裹 Security，确保 401/429 及 OPTIONS 预检均带 CORS 头
app.add_middleware(SecurityMiddleware)
_cors_origins, _cors_credentials = parse_cors_config()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=_cors_credentials,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=[
        "Content-Type",
        "Authorization",
        "X-OneMix-Token",
        "X-DashScope-Key",
        "X-Ark-Key",
        "X-OpenAI-Key",
    ],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/auth/status")
def api_auth_status(request: Request) -> dict[str, bool]:
    required = is_auth_enabled()
    authed, _ = is_request_authenticated(request)
    return {"auth_required": required, "authenticated": authed}


@app.post("/api/auth/logout")
def api_auth_logout() -> JSONResponse:
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(key=ACCESS_TOKEN_COOKIE, path="/api")
    return resp
