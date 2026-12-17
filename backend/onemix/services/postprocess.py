"""图像后处理、白底抠图、Data URL 编码与流式下载。"""

from __future__ import annotations

import base64
import io
import mimetypes
import os
import time
from pathlib import Path

import requests
from PIL import Image, ImageChops

from onemix.services.strategies import TAOBAO_MAIN_RECOMMENDED


def rgba_base_from_white_product_image(src: Path, dest: Path, threshold: int = 238) -> None:
    """
    将常见白底商品图转为 RGBA：高亮近白像素设为透明，供 wanx-background-generation-v2 的 base_image_url。
    使用 Pillow C 层通道运算替代 Python 双层像素循环，在大图（如 4096x4096）上显著提速且逐像素等价。
    """
    t = max(0, min(256, int(threshold)))
    with Image.open(src) as opened:
        im = opened.convert("RGB")
        r, g, b = im.split()
        min_ch = ImageChops.darker(ImageChops.darker(r, g), b)
        alpha = min_ch.point(lambda v, _t=t: 0 if v >= _t else 255)
        white_mask = min_ch.point(lambda v, _t=t: 255 if v >= _t else 0)
        rgba = Image.merge(
            "RGBA",
            (
                ImageChops.lighter(r, white_mask),
                ImageChops.lighter(g, white_mask),
                ImageChops.lighter(b, white_mask),
                alpha,
            ),
        )
        dest.parent.mkdir(parents=True, exist_ok=True)
        rgba.save(dest, "PNG")


def local_image_to_data_url(path: Path) -> str:
    """将本地图片转为 data URL，供即梦 image 字段传参。"""
    p = path.resolve()
    if not p.is_file():
        raise FileNotFoundError(str(p))
    mime, _ = mimetypes.guess_type(str(p))
    if not mime or not mime.startswith("image/"):
        mime = "image/png"
    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def download_image(
    url: str,
    dest: Path,
    *,
    timeout: int = 120,
    max_retries: int = 3,
    backoff_sec: float = 1.5,
) -> None:
    """流式下载远程图片/视频到本地（临时文件原子替换），对网络抖动与 429/5xx 做指数退避重试。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.part")
    attempts = max(1, int(max_retries))
    last_exc: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            with requests.get(url, timeout=timeout, stream=True) as r:
                status = r.status_code
                if status in (429, 500, 502, 503, 504):
                    raise requests.HTTPError(f"HTTP {status}", response=r)
                r.raise_for_status()
                with tmp.open("wb") as f:
                    for chunk in r.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            f.write(chunk)
            os.replace(tmp, dest)
            return
        except requests.HTTPError as e:
            tmp.unlink(missing_ok=True)
            code = e.response.status_code if e.response is not None else None
            if code is not None and 400 <= code < 500 and code != 429:
                raise
            last_exc = e
        except requests.RequestException as e:
            tmp.unlink(missing_ok=True)
            last_exc = e
        if attempt < attempts:
            time.sleep(backoff_sec * (2 ** (attempt - 1)))
    if last_exc is not None:
        raise last_exc


def postprocess_to_size(src: Path, dest: Path, width: int, height: int, fmt: str = "PNG") -> None:
    im = Image.open(src).convert("RGBA" if fmt.upper() == "PNG" else "RGB")
    src_w, src_h = im.size
    if src_w <= 0 or src_h <= 0:
        raise RuntimeError("无效源图片尺寸")

    scale = max(width / float(src_w), height / float(src_h))
    resized_w = max(1, int(round(src_w * scale)))
    resized_h = max(1, int(round(src_h * scale)))
    im = im.resize((resized_w, resized_h), Image.Resampling.LANCZOS)

    left = max(0, (resized_w - width) // 2)
    top = max(0, (resized_h - height) // 2)
    im = im.crop((left, top, left + width, top + height))

    canvas = Image.new("RGB" if fmt.upper() == "JPG" else "RGBA", (width, height), (255, 255, 255))
    if im.mode == "RGBA":
        canvas.paste(im, (0, 0), im)
    else:
        canvas.paste(im, (0, 0))
    dest.parent.mkdir(parents=True, exist_ok=True)
    if fmt.upper() == "JPG":
        canvas.convert("RGB").save(dest, "JPEG", quality=90, optimize=True)
    else:
        canvas.save(dest, "PNG", optimize=True)


def postprocess_main_image(src: Path, dest: Path, *, is_white_slot: bool = False) -> None:
    """主图后处理：默认 1440x1440；第 5 张白底图强制纯白底并压缩范围。"""
    w, h = TAOBAO_MAIN_RECOMMENDED
    if is_white_slot:
        ensure_pure_white_background(src, dest, width=w, height=h, fmt="JPG")
        enforce_file_size_jpg(dest, min_kb=38, max_kb=300)
        return
    postprocess_to_size(src, dest, w, h, fmt="JPG")
    enforce_file_size_jpg(dest, min_kb=0, max_kb=3072)


def ensure_pure_white_background(
    src: Path, dest: Path, *, width: int, height: int, fmt: str = "JPG"
) -> None:
    """将图片居中贴到纯白画布，确保背景像素为 (255,255,255)。"""
    im = Image.open(src).convert("RGBA")
    im.thumbnail((width, height), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (width, height), (255, 255, 255))
    x = (width - im.width) // 2
    y = (height - im.height) // 2
    canvas.paste(im, (x, y), im)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if fmt.upper() == "JPG":
        canvas.save(dest, "JPEG", quality=92, optimize=True)
    else:
        canvas.save(dest, "PNG", optimize=True)


def check_pure_white_background(path: Path, sample_step: int = 5) -> bool:
    """抽样检查背景是否纯白；用于第 5 张主图质检。"""
    im = Image.open(path).convert("RGB")
    w, h = im.size
    pix = im.load()
    corners = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    for x, y in corners:
        if pix[x, y] != (255, 255, 255):
            return False
    total = 0
    white = 0
    for y in range(0, h, max(1, sample_step)):
        for x in range(0, w, max(1, sample_step)):
            total += 1
            if pix[x, y] == (255, 255, 255):
                white += 1
    return total > 0 and (white / total) >= 0.95


def enforce_file_size_jpg(path: Path, *, min_kb: int = 0, max_kb: int = 1024) -> None:
    """通过质量迭代将 JPG 大小收敛到给定范围。"""
    data = path.read_bytes()
    size_kb = len(data) / 1024
    if min_kb <= size_kb <= max_kb:
        return
    im = Image.open(path).convert("RGB")
    low, high = 30, 95
    best = None
    for _ in range(12):
        q = (low + high) // 2
        bio = io.BytesIO()
        im.save(bio, "JPEG", quality=q, optimize=True)
        b = bio.getvalue()
        kb = len(b) / 1024
        if kb > max_kb:
            high = q - 1
        elif kb < min_kb:
            low = q + 1
            best = b
        else:
            best = b
            break
    if best is None:
        bio = io.BytesIO()
        im.save(bio, "JPEG", quality=max(30, min(95, high)), optimize=True)
        best = bio.getvalue()
    path.write_bytes(best)


def export_image_as_jpg(src: Path, dest: Path, *, quality: int = 92) -> None:
    """按原尺寸导出 JPG，不做缩放 / 裁切 / 切片。"""
    im = Image.open(src).convert("RGB")
    dest.parent.mkdir(parents=True, exist_ok=True)
    im.save(dest, "JPEG", quality=quality, optimize=True)
