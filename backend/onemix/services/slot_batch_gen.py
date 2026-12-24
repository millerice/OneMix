"""槽位批量生图核心逻辑（供 Web API 异步任务调用）。"""

from __future__ import annotations

import logging
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional

from onemix.services import dashscope_svc

logger = logging.getLogger(__name__)

_NON_RETRYABLE_MARKERS = (
    "缺少 API Key",
    "需要 DashScope API Key",
    "需要 ARK API Key",
    "InvalidApiKey",
    "ModelNotOpen",
    "未知生成策略",
    "视频槽位必须使用 Seedance 策略",
    "HTTP 401",
    "HTTP 403",
)


def _is_non_retryable_error(exc: Exception) -> bool:
    msg = str(exc)
    return any(marker in msg for marker in _NON_RETRYABLE_MARKERS)


def _pick_ref_white(slot_ref_path: str, ref_whites: list[Path], idx: int) -> Path:
    if slot_ref_path:
        p = Path(slot_ref_path)
        if p.is_file():
            return p.resolve()
    return ref_whites[(idx - 1) % len(ref_whites)].resolve()


def run_slot_batch_gen(
    *,
    dashscope_api_key: str | None,
    ark_api_key: str | None,
    ref_whites: list[Path],
    export_session: Path,
    slot_jobs: list[dict],
    fmt: str = "JPG",
    strategy: str,
    only_indices: Optional[list[int]] = None,
    skip_done: bool = True,
    progress_cb: Optional[Callable[[int], None]] = None,
    slot_retries: int = 1,
    retry_delay_sec: float = 2.0,
    cancel_check: Optional[Callable[[], bool]] = None,
    on_slot_done: Optional[Callable[[list[dict]], None]] = None,
) -> list[dict]:
    """
    执行批量槽位生图，返回每槽结果列表：
      - 成功：{"list_index": int, "export_path": str, "status": "completed"}
      - 失败：{"list_index": int, "export_path": None, "status": "failed", "error": str}
    单槽在重试耗尽后失败不会中止整批任务，已成功的槽位会被保留。
    progress_cb 可选，签名为 (done_count: int) -> None。
    详情图按模型 size 原样导出 JPG，不做 750 规格后处理。
    """
    if not ref_whites:
        raise RuntimeError("缺少白底商品图，无法出图。")

    _ = fmt  # 保留参数兼容；当前主图/详情均导出 JPG

    if strategy in ("background_v2", "mixed_auto") and not dashscope_api_key:
        raise RuntimeError("当前策略需要 DashScope API Key")

    main_dir = export_session / "主图"
    det_dir = export_session / "详情"
    video_dir = export_session / "视频"
    main_dir.mkdir(parents=True, exist_ok=True)
    det_dir.mkdir(parents=True, exist_ok=True)
    video_dir.mkdir(parents=True, exist_ok=True)

    resolved_whites = [wp.resolve() for wp in ref_whites]
    results: list[dict] = []
    done = 0
    only_set = set(only_indices) if only_indices is not None else None
    max_attempts = max(1, int(slot_retries) + 1)

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        # 按规范化路径按需抠图与上传（底层 upload_local_image_for_background 还带有跨任务内容哈希缓存）
        base_urls: dict[str, str] = {}
        ref_urls: dict[str, str] = {}
        rgba_seq = 0

        def get_base_url(img_path: Path) -> str:
            nonlocal rgba_seq
            key = str(img_path.resolve())
            cached = base_urls.get(key)
            if cached:
                return cached
            rgba_seq += 1
            rgba_path = td_path / f"base_rgba_{rgba_seq:03d}.png"
            dashscope_svc.rgba_base_from_white_product_image(img_path, rgba_path)
            url = dashscope_svc.upload_local_image_for_background(
                api_key=dashscope_api_key or "", local_path=rgba_path
            )
            base_urls[key] = url
            return url

        def get_ref_url(img_path: Path) -> str:
            key = str(img_path.resolve())
            cached = ref_urls.get(key)
            if cached:
                return cached
            url = dashscope_svc.upload_local_image_for_background(
                api_key=dashscope_api_key or "", local_path=img_path
            )
            ref_urls[key] = url
            return url

        def run_one_slot(job: dict) -> Path:
            li = job["list_index"]
            kind = job["kind"]
            idx = job["index"]
            prompt = job["prompt"]
            slot_ref_path = str(job.get("ref_image_path") or "").strip()
            slot_resolution = str(job.get("resolution") or "2K").strip() or "2K"
            # 详情默认竖图 9:16；视频默认 9:16；主图默认 1:1
            default_aspect = "9:16" if kind in ("detail", "video") else "1:1"
            slot_aspect = str(job.get("aspect_ratio") or default_aspect).strip() or default_aspect
            slot_duration = job.get("duration")
            try:
                slot_duration_i = int(slot_duration) if slot_duration is not None else 5
            except (TypeError, ValueError):
                slot_duration_i = 5

            eff_strategy = strategy
            if strategy == "mixed_auto":
                eff_strategy = "t2i_turbo" if kind == "main" else "background_v2"
            model_size = dashscope_svc.resolve_generation_size_for_strategy(
                eff_strategy,
                resolution=slot_resolution,
                aspect_ratio=slot_aspect,
            )

            if eff_strategy == "background_v2":
                if not dashscope_api_key:
                    raise RuntimeError("当前策略需要 DashScope API Key")
                use_white = _pick_ref_white(slot_ref_path, resolved_whites, idx)
                use_base_url = get_base_url(use_white)
                model_prompt = dashscope_svc.prompt_for_image_model(
                    api_key=dashscope_api_key,
                    prompt=prompt,
                    target_model=dashscope_svc.BG_GENERATION_MODEL,
                    auto_translate=True,
                )
                model_prompt = dashscope_svc.optimize_ref_prompt_for_bg_v3(model_prompt)
                # 仅当参考图与主体白底图不是同一张时，才传 ref_image_url
                ref_img_url = None
                if slot_ref_path:
                    p = Path(slot_ref_path)
                    if p.is_file() and p.resolve() != use_white:
                        ref_img_url = get_ref_url(p.resolve())
                try:
                    url = dashscope_svc.background_generation_v2_first_url(
                        api_key=dashscope_api_key,
                        base_image_url=use_base_url,
                        ref_image_url=ref_img_url,
                        ref_prompt=model_prompt,
                        neg_ref_prompt="低质量，模糊，重影，畸变，商品变形，比例错误，错位文字，水印",
                        ref_prompt_weight=0.8,
                        model_version="v3",
                        timeout_sec=3600,
                    )
                except RuntimeError as e:
                    # 背景融合任务超时时，回退到文生图，避免整批任务失败。
                    if "背景生成任务超时" not in str(e):
                        raise
                    logger.warning(
                        "background_v2 timeout, fallback to t2i_turbo: kind=%s idx=%s list_index=%s",
                        kind,
                        idx,
                        li,
                    )
                    fallback_prompt = dashscope_svc.prompt_for_image_model(
                        api_key=dashscope_api_key,
                        prompt=prompt,
                        target_model=dashscope_svc.T2I_MODEL_DEFAULT,
                        auto_translate=True,
                    )
                    url = dashscope_svc.text_to_image_first_url(
                        api_key=dashscope_api_key,
                        prompt=fallback_prompt,
                        size=model_size,
                    )
            elif eff_strategy == "t2i_turbo":
                if not dashscope_api_key:
                    raise RuntimeError("当前策略需要 DashScope API Key")
                model_prompt = dashscope_svc.prompt_for_image_model(
                    api_key=dashscope_api_key,
                    prompt=prompt,
                    target_model=dashscope_svc.T2I_MODEL_DEFAULT,
                    auto_translate=True,
                )
                url = dashscope_svc.text_to_image_first_url(
                    api_key=dashscope_api_key,
                    prompt=model_prompt,
                    size=model_size,
                )
            elif dashscope_svc.is_doubao_strategy(eff_strategy):
                if not ark_api_key:
                    raise RuntimeError("当前策略需要 ARK API Key")
                use_white = _pick_ref_white(slot_ref_path, resolved_whites, idx)
                image_data_url = dashscope_svc.local_image_to_data_url(use_white)
                url = dashscope_svc.doubao_seedream_generate_first_url(
                    api_key=ark_api_key,
                    prompt=prompt,
                    image=image_data_url,
                    model=dashscope_svc.resolve_doubao_model(eff_strategy),
                    size=model_size,
                    watermark=False,
                )
            elif dashscope_svc.is_seedance_strategy(eff_strategy):
                if not ark_api_key:
                    raise RuntimeError("当前策略需要 ARK API Key")
                use_white = _pick_ref_white(slot_ref_path, resolved_whites, idx)
                image_data_url = dashscope_svc.local_image_to_data_url(use_white)
                out = video_dir / f"video_{idx:02d}.mp4"
                dashscope_svc.doubao_seedance_generate_to_path(
                    api_key=ark_api_key,
                    prompt=prompt,
                    dest=out,
                    image=image_data_url,
                    model=dashscope_svc.resolve_seedance_model(eff_strategy),
                    resolution=slot_resolution if slot_resolution.lower().endswith("p") else "720p",
                    ratio=slot_aspect,
                    duration=slot_duration_i,
                    generate_audio=False,
                )
                return out
            elif dashscope_svc.is_qwen_image_strategy(eff_strategy):
                if not dashscope_api_key:
                    raise RuntimeError("当前策略需要 DashScope API Key")
                use_white = _pick_ref_white(slot_ref_path, resolved_whites, idx)
                url = dashscope_svc.qwen_family_generate_first_url(
                    api_key=dashscope_api_key,
                    strategy=eff_strategy,
                    prompt=prompt,
                    image_path=use_white,
                    size=model_size,
                )
            else:
                raise RuntimeError(f"未知生成策略: {eff_strategy}")

            raw = td_path / f"raw_{kind}_{idx}_{li}.png"
            if kind == "main":
                out = main_dir / f"main_{idx:02d}.jpg"
                dashscope_svc.download_image(url, raw)
                dashscope_svc.postprocess_main_image(raw, out, is_white_slot=False)
                return out
            if kind == "video":
                raise RuntimeError("视频槽位必须使用 Seedance 策略")
            out = det_dir / f"detail_{idx:02d}.jpg"
            dashscope_svc.download_image(url, raw)
            dashscope_svc.export_image_as_jpg(raw, out)
            return out

        for job in slot_jobs:
            if cancel_check and cancel_check():
                logger.info("slot batch generation cancelled after %d slot(s)", done)
                break
            li = job["list_index"]
            if only_set is not None and li not in only_set:
                continue
            if skip_done and job.get("export_path"):
                continue

            last_err: Exception | None = None
            out_path: Path | None = None
            for attempt in range(1, max_attempts + 1):
                if cancel_check and cancel_check():
                    break
                try:
                    out_path = run_one_slot(job)
                    last_err = None
                    break
                except Exception as e:  # noqa: BLE001
                    last_err = e
                    logger.warning(
                        "slot generation failed (attempt %d/%d): list_index=%s kind=%s idx=%s err=%s",
                        attempt,
                        max_attempts,
                        li,
                        job.get("kind"),
                        job.get("index"),
                        e,
                    )
                    if _is_non_retryable_error(e) or attempt >= max_attempts:
                        break
                    if cancel_check and cancel_check():
                        break
                    if retry_delay_sec > 0:
                        time.sleep(retry_delay_sec * attempt)

            if cancel_check and cancel_check() and out_path is None:
                break

            if out_path is not None:
                results.append(
                    {"list_index": li, "export_path": str(out_path), "status": "completed"}
                )
            else:
                results.append(
                    {
                        "list_index": li,
                        "export_path": None,
                        "status": "failed",
                        "error": str(last_err) if last_err else "未知错误",
                    }
                )
            done += 1
            if on_slot_done:
                on_slot_done(list(results))
            if progress_cb:
                progress_cb(done)

    return results
