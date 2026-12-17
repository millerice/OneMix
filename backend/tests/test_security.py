"""P0 安全模块单元测试（鉴权、CORS 解析、限流、路径穿越防护、图片内容校验）。"""

from __future__ import annotations

import io
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from PIL import Image

from app import security


def _make_png_bytes(size: tuple[int, int] = (4, 4)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


def _build_test_app(*, rate_limit: int = 180, heavy_limit: int = 30) -> FastAPI:
    app = FastAPI()
    app.add_middleware(
        security.SecurityMiddleware,
        rate_limit_per_min=rate_limit,
        heavy_rate_limit_per_min=heavy_limit,
    )
    origins, creds = security.parse_cors_config()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=creds,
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
    def health():
        return {"status": "ok"}

    @app.get("/api/auth/status")
    def auth_status():
        return {"auth_required": security.is_auth_enabled()}

    @app.get("/api/ping")
    def ping():
        return {"pong": True}

    @app.post("/api/jobs")
    def create_job():
        return {"ok": True}

    @app.put("/api/settings/dashscope-key")
    def save_key():
        return {"ok": True}

    return app


class TestCorsConfig(unittest.TestCase):
    def test_default_origins_are_localhost(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ONEMIX_CORS_ORIGINS", None)
            origins, creds = security.parse_cors_config()
            self.assertTrue(creds)
            self.assertIn("http://localhost:5173", origins)
            self.assertNotIn("*", origins)

    def test_wildcard_disables_credentials(self) -> None:
        with patch.dict(os.environ, {"ONEMIX_CORS_ORIGINS": "*"}):
            origins, creds = security.parse_cors_config()
            self.assertEqual(origins, ["*"])
            self.assertFalse(creds)

    def test_custom_origins_list(self) -> None:
        with patch.dict(
            os.environ,
            {"ONEMIX_CORS_ORIGINS": "https://a.example.com, https://b.example.com"},
        ):
            origins, creds = security.parse_cors_config()
            self.assertEqual(origins, ["https://a.example.com", "https://b.example.com"])
            self.assertTrue(creds)


class TestAuthMiddleware(unittest.TestCase):
    def test_open_when_token_not_configured(self) -> None:
        with patch.dict(os.environ, {"ONEMIX_ACCESS_TOKEN": ""}):
            client = TestClient(_build_test_app())
            self.assertEqual(client.get("/api/ping").status_code, 200)
            self.assertEqual(client.put("/api/settings/dashscope-key").status_code, 200)

    def test_blocks_without_token_and_allows_with_header(self) -> None:
        with patch.dict(os.environ, {"ONEMIX_ACCESS_TOKEN": "secret-123,secret-456"}):
            client = TestClient(_build_test_app())
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertEqual(client.get("/api/auth/status").status_code, 200)
            self.assertEqual(client.get("/api/ping").status_code, 401)
            self.assertEqual(
                client.get("/api/ping", headers={"X-OneMix-Token": "wrong"}).status_code,
                401,
            )

            # 正确 header 放行并写入 HttpOnly cookie
            r = client.get("/api/ping", headers={"X-OneMix-Token": "secret-123"})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(client.cookies.get(security.ACCESS_TOKEN_COOKIE), "secret-123")

            # GET 允许通过 cookie（供 <img>/<video> 标签使用）
            self.assertEqual(client.get("/api/ping").status_code, 200)

            # 写操作仍必须携带 X-OneMix-Token header（防 CSRF）
            self.assertEqual(client.put("/api/settings/dashscope-key").status_code, 401)
            self.assertEqual(
                client.put(
                    "/api/settings/dashscope-key",
                    headers={"X-OneMix-Token": "secret-456"},
                ).status_code,
                200,
            )

    def test_401_still_includes_cors_header_for_allowed_origin(self) -> None:
        with patch.dict(
            os.environ,
            {
                "ONEMIX_ACCESS_TOKEN": "secret-123",
                "ONEMIX_CORS_ORIGINS": "https://app.example.com",
            },
        ):
            client = TestClient(_build_test_app())
            r = client.get("/api/ping", headers={"Origin": "https://app.example.com"})
            self.assertEqual(r.status_code, 401)
            self.assertEqual(
                r.headers.get("access-control-allow-origin"), "https://app.example.com"
            )


class TestRateLimiter(unittest.TestCase):
    def test_sliding_window_unit(self) -> None:
        lim = security.SlidingWindowRateLimiter(limit=2, window_seconds=10.0)
        self.assertEqual(lim.allow("ip1", now=0.0)[0], True)
        self.assertEqual(lim.allow("ip1", now=1.0)[0], True)
        allowed, retry = lim.allow("ip1", now=2.0)
        self.assertFalse(allowed)
        self.assertGreaterEqual(retry, 1)
        # 滑出窗口后恢复
        self.assertEqual(lim.allow("ip1", now=11.0)[0], True)

    def test_heavy_endpoint_rate_limit(self) -> None:
        with patch.dict(os.environ, {"ONEMIX_ACCESS_TOKEN": ""}):
            client = TestClient(_build_test_app(rate_limit=100, heavy_limit=2))
            self.assertEqual(client.post("/api/jobs").status_code, 200)
            self.assertEqual(client.post("/api/jobs").status_code, 200)
            r = client.post("/api/jobs")
            self.assertEqual(r.status_code, 429)
            self.assertIn("retry-after", r.headers)


class TestValidationHelpers(unittest.TestCase):
    def test_validate_job_id_rejects_traversal(self) -> None:
        self.assertEqual(security.validate_job_id("abcdef1234567890"), "abcdef1234567890")
        for bad in ("../etc/passwd", "a/b/c", "short", "has space123", "..\\win\\path"):
            with self.assertRaises(HTTPException) as ctx:
                security.safe_job_export_dir(bad)
            self.assertEqual(ctx.exception.status_code, 400)

    def test_validate_image_bytes(self) -> None:
        png = _make_png_bytes()
        self.assertEqual(security.validate_image_bytes(png, "a.png"), ".png")
        self.assertEqual(security.validate_image_bytes(png, "evil.exe"), ".png")
        with self.assertRaises(HTTPException) as ctx:
            security.validate_image_bytes(b"not an image at all", "fake.png")
        self.assertEqual(ctx.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
