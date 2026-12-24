"""DashScope 调用封装：多模态（OCR/竞品）、文本规划、万相背景生成 HTTP API。"""

from __future__ import annotations

import json
import time
import hashlib
import logging
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, Optional

import dashscope
import requests
from dashscope import Generation, ImageSynthesis, MultiModalConversation
from dashscope.aigc.image_generation import ImageGeneration
from dashscope.api_entities.dashscope_response import Message
from dashscope.utils.oss_utils import OssUtils
from onemix.services import prompt_templates as prompts
from onemix.services.plan_parsing import (  # noqa: F401
    _extract_json_from_text,
    _extract_json_object,
    _extract_rows_from_scheme_list,
    _fallback_slot_prompts,
    _has_chinese,
    _normalize_prompt_len_zh,
    _parse_slot_plan_json,
    _parse_slot_plan_lines,
    optimize_ref_prompt_for_bg_v3,
)
from onemix.services.postprocess import (  # noqa: F401
    check_pure_white_background,
    download_image,
    enforce_file_size_jpg,
    ensure_pure_white_background,
    export_image_as_jpg,
    local_image_to_data_url,
    postprocess_main_image,
    postprocess_to_size,
    rgba_base_from_white_product_image,
)
from onemix.services.size_profiles import (  # noqa: F401
    _STRATEGY_SIZE_PROFILES,
    _SizeChoice,
    _profile_for_strategy,
    format_model_size,
    resolve_generation_size_for_strategy,
    resolve_pixel_wh,
)
from onemix.services.strategies import (  # noqa: F401
    ARK_BASE_URL,
    BG_CREATE_URL,
    BG_GENERATION_MODEL,
    BG_TASK_URL,
    CN_STRONG_IMAGE_MODELS,
    DOUBAO_SEEDANCE_MODEL,
    DOUBAO_SEEDANCE_MODELS,
    DOUBAO_SEEDREAM_MODEL,
    DOUBAO_SEEDREAM_MODELS,
    EXTRACT_TEXT_MODEL,
    PLANNER_MAX_REF_IMAGES,
    PLANNER_TEXT_MODEL,
    PLANNER_VL_MODEL,
    QWEN_IMAGE_MODELS,
    T2I_MODEL_DEFAULT,
    TAOBAO_MAIN_RECOMMENDED,
    VL_MODEL_DEFAULT,
    is_doubao_strategy,
    is_qwen_image_strategy,
    is_seedance_strategy,
    qwen_family_supports_image_to_image,
    resolve_doubao_model,
    resolve_qwen_image_model,
    resolve_seedance_model,
    seedream_supports_image_to_image,
    strategy_requires_ark,
    strategy_requires_dashscope_for_gen,
)

logger = logging.getLogger(__name__)


# model_id → 精选策略值（不含历史别名，避免一对多冲突）
_DOUBAO_MODEL_TO_STRATEGY: dict[str, str] = {
    "doubao-seedream-5-0-pro-260628": "doubao_seedream_5_pro",
    "doubao-seedream-4-0-20260415": "doubao_seedream_4_0",
}

_DOUBAO_STRATEGY_LABELS: dict[str, str] = {
    "doubao_seedream_5_pro": "Doubao Seedream 5.0 pro",
    "doubao_seedream_4_0": "Doubao Seedream 4.0",
}


def _seedream_display_label(model_id: str, strategy: str) -> str:
    if strategy in _DOUBAO_STRATEGY_LABELS:
        return _DOUBAO_STRATEGY_LABELS[strategy]
    s = model_id
    if s.startswith("doubao-"):
        s = s[len("doubao-") :]
    parts = s.split("-")
    if parts and parts[-1].isdigit() and len(parts[-1]) >= 6:
        parts = parts[:-1]
    merged: list[str] = []
    i = 0
    while i < len(parts):
        # 5-0 → 5.0
        if (
            i + 1 < len(parts)
            and parts[i].isdigit()
            and parts[i + 1].isdigit()
            and len(parts[i]) <= 2
            and len(parts[i + 1]) <= 2
        ):
            merged.append(f"{parts[i]}.{parts[i + 1]}")
            i += 2
            continue
        p = parts[i]
        if p.lower() in ("pro", "lite"):
            merged.append(p.lower())
        elif p.isdigit():
            merged.append(p)
        else:
            merged.append(p.capitalize())
        i += 1
    label = " ".join(merged).strip()
    return f"Doubao {label}" if label else model_id


def _ark_error_code(resp_text: str, status_code: int) -> str:
    try:
        j = json.loads(resp_text or "{}")
        err = j.get("error") if isinstance(j, dict) else None
        if isinstance(err, dict):
            return str(err.get("code") or "").strip()
    except Exception:
        pass
    if "ModelNotOpen" in (resp_text or ""):
        return "ModelNotOpen"
    return ""


def _ark_seedream_inference_open(*, api_key: str, model_id: str) -> bool | None:
    """
    用不合法 size 探测模型是否已开通推理，避免真实出图计费。

    Returns:
        True  — 已开通（请求到达参数校验）
        False — 未开通（ModelNotOpen 等）
        None  — 无法判断（鉴权失败、网络错误等）
    """
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    payload: dict[str, Any] = {
        "model": model_id,
        "prompt": "probe",
        # 故意非法，期望 InvalidParameter；若未开通会先返回 ModelNotOpen
        "size": "__onemix_probe__",
        "response_format": "url",
        "stream": False,
        "watermark": True,
    }
    try:
        r = requests.post(
            f"{ARK_BASE_URL}/images/generations",
            headers=headers,
            data=json.dumps(payload),
            timeout=20,
        )
    except requests.RequestException as e:
        logger.warning("ARK probe network error model=%s: %s", model_id, e)
        return None

    code = _ark_error_code(r.text, r.status_code)
    text = r.text or ""
    if (
        code == "ModelNotOpen"
        or "ModelNotOpen" in text
        or "has not activated the model" in text
    ):
        return False
    if r.status_code == 200:
        return True
    if (
        code == "InvalidEndpoint.ClosedEndpoint"
        or "ClosedEndpoint" in text
        or "currently closed" in text
    ):
        return False
    if code in ("InvalidParameter", "MissingParameter", "InvalidArgument"):
        return True
    if r.status_code == 400:
        # 其它 400 通常也说明请求已打到模型侧参数校验
        return True
    if r.status_code in (401, 403):
        return None
    if r.status_code == 404:
        return False
    logger.info(
        "ARK probe inconclusive model=%s status=%s code=%s body=%s",
        model_id,
        r.status_code,
        code,
        text[:200],
    )
    return None


def list_ark_seedream_models(*, api_key: str) -> list[dict[str, Any]]:
    """
    列出 Seedream 候选并探测真实开通状态。

    1) GET /api/v3/models 过滤 seedream
    2) 并入精选目录 model id
    3) 对每个 id 做免出图开通探测（并行）

    返回 [{strategy, label, model_id, owned, status}]
    status: open | closed | unknown
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    r = requests.get(f"{ARK_BASE_URL}/models", headers=headers, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"拉取 ARK 模型列表失败: HTTP {r.status_code} {r.text[:500]}")
    j = r.json()
    raw = j.get("data") if isinstance(j, dict) else None
    if not isinstance(raw, list):
        raise RuntimeError(f"ARK 模型列表格式异常: {j}")

    listed: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or "").strip()
        if not mid or not seedream_supports_image_to_image(mid):
            continue
        if mid in seen:
            continue
        seen.add(mid)
        listed.append(mid)

    # 精选目录优先，再追加列表中的其它 Seedream
    ordered: list[str] = []
    for mid in _DOUBAO_MODEL_TO_STRATEGY:
        if mid not in ordered:
            ordered.append(mid)
    for mid in listed:
        if mid not in ordered:
            ordered.append(mid)

    opened_map: dict[str, bool | None] = {}
    workers = min(6, max(1, len(ordered)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {
            pool.submit(_ark_seedream_inference_open, api_key=api_key, model_id=mid): mid
            for mid in ordered
        }
        for fut in as_completed(futs):
            mid = futs[fut]
            try:
                opened_map[mid] = fut.result()
            except Exception as e:
                logger.warning("ARK probe failed model=%s: %s", mid, e)
                opened_map[mid] = None

    out: list[dict[str, Any]] = []
    for mid in ordered:
        opened = opened_map.get(mid)
        if opened is True:
            status, owned = "open", True
        elif opened is False:
            status, owned = "closed", False
        else:
            status, owned = "unknown", False
        strategy = _DOUBAO_MODEL_TO_STRATEGY.get(mid) or f"ark:{mid}"
        out.append(
            {
                "strategy": strategy,
                "label": _seedream_display_label(mid, strategy),
                "model_id": mid,
                "owned": owned,
                "status": status,
            }
        )

    rank = {s: i for i, s in enumerate(_DOUBAO_STRATEGY_LABELS)}
    out.sort(key=lambda x: (rank.get(x["strategy"], 1000), x["model_id"]))
    return out


# model_id → 精选策略值（前端千问目录）
_QWEN_MODEL_TO_STRATEGY: dict[str, str] = {
    "qwen-image-2.0-pro": "qwen_image_2_0_pro",
    "qwen-image-2.0-pro-2026-06-22": "qwen_image_2_0_pro_2026_06_22",
    "qwen-image-2.0": "qwen_image_2_0",
}

_QWEN_STRATEGY_LABELS: dict[str, str] = {
    "qwen_image_2_0_pro": "qwen-image-2.0-pro",
    "qwen_image_2_0_pro_2026_06_22": "qwen-image-2.0-pro-2026-06-22",
    "qwen_image_2_0": "qwen-image-2.0",
}


def _qwen_image_display_label(model_id: str, strategy: str) -> str:
    if strategy in _QWEN_STRATEGY_LABELS:
        return _QWEN_STRATEGY_LABELS[strategy]
    return model_id


def _extract_dashscope_model_name(item: Any) -> str:
    if isinstance(item, str):
        return item.strip()
    if not isinstance(item, dict):
        return ""
    for key in ("model", "name", "id", "model_name"):
        v = item.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def _dashscope_models_page(*, api_key: str, page_no: int, page_size: int) -> tuple[list[Any], int | None]:
    """调用 DashScope GET /api/v1/models 分页。返回 (items, total_or_None)。"""
    from dashscope.models import Models

    # Models.list 形参名为 page（不是 page_no）；若传 page_no= 会落入 **kwargs，
    # 再经 super().list(page, page_size, page_no=...) 触发「page_no 重复传参」。
    resp = Models.list(page=page_no, page_size=page_size, api_key=api_key)
    status = getattr(resp, "status_code", None)
    if status != 200:
        raise RuntimeError(
            getattr(resp, "message", None) or f"拉取百炼模型列表失败: status={status}"
        )
    out = getattr(resp, "output", None)
    if out is None:
        return [], 0
    if isinstance(out, dict):
        items = out.get("models") or out.get("data") or []
        total = out.get("total")
        if not isinstance(items, list):
            items = []
        return items, int(total) if isinstance(total, int) else None
    if isinstance(out, list):
        return out, None
    return [], 0


def _dashscope_model_exists(*, api_key: str, model_id: str) -> bool:
    """用 Models.get 探测账号是否可见该模型。"""
    from dashscope.models import Models

    try:
        resp = Models.get(name=model_id, api_key=api_key)
    except Exception:
        return False
    status = getattr(resp, "status_code", None)
    return status == 200 and getattr(resp, "output", None) is not None


def list_dashscope_qwen_image_models(*, api_key: str) -> list[dict[str, Any]]:
    """
    通过百炼 Models.list（并补充 Models.get 探测精选项）同步 Qwen-Image 系列。
    返回 [{strategy, label, model_id, owned}]。
    """
    seen: set[str] = set()
    out: list[dict[str, Any]] = []

    def _add(mid: str) -> None:
        mid = (mid or "").strip()
        if not mid or not qwen_family_supports_image_to_image(mid):
            return
        if mid in seen:
            return
        seen.add(mid)
        strategy = _QWEN_MODEL_TO_STRATEGY.get(mid) or f"ds:{mid}"
        out.append(
            {
                "strategy": strategy,
                "label": _qwen_image_display_label(mid, strategy),
                "model_id": mid,
                "owned": True,
            }
        )

    page_no = 1
    page_size = 100
    while page_no <= 20:
        items, total = _dashscope_models_page(
            api_key=api_key, page_no=page_no, page_size=page_size
        )
        if not items:
            break
        for item in items:
            _add(_extract_dashscope_model_name(item))
        if total is not None and page_no * page_size >= total:
            break
        if len(items) < page_size:
            break
        page_no += 1

    # 列表接口未必覆盖全部图像模型：对精选目录再做 get 探测
    for mid in _QWEN_MODEL_TO_STRATEGY:
        if mid in seen:
            continue
        if _dashscope_model_exists(api_key=api_key, model_id=mid):
            _add(mid)

    rank = {s: i for i, s in enumerate(_QWEN_STRATEGY_LABELS)}
    out.sort(key=lambda x: (rank.get(x["strategy"], 1000), x["model_id"]))
    return out


TAOBAO_MAIN_MIN = (800, 800)


def _set_key(api_key: Optional[str]) -> None:
    if api_key:
        dashscope.api_key = api_key


def _local_image_path_for_multimodal(path: Path) -> str:
    """MultiModalConversation 本地图片：传绝对路径以便 SDK 上传 OSS。"""
    return str(path.resolve())


def multimodal_text(
    *,
    api_key: str,
    image_paths: list[Path],
    user_prompt: str,
    model: str = VL_MODEL_DEFAULT,
) -> str:
    """传入本地图片 + 文本，返回模型文本回复。"""
    _set_key(api_key)
    content: list[dict] = []
    for p in image_paths:
        if not p.is_file():
            raise FileNotFoundError(str(p))
        content.append({"image": _local_image_path_for_multimodal(p)})
    content.append({"text": user_prompt})
    messages = [{"role": "user", "content": content}]
    resp = MultiModalConversation.call(model=model, messages=messages, api_key=api_key)
    if resp.status_code != 200:
        raise RuntimeError(getattr(resp, "message", None) or str(resp))
    out = resp.output
    if not out or not getattr(out, "choices", None):
        raise RuntimeError("模型无有效输出")
    choice0 = out.choices[0]
    msg = choice0.message
    raw = msg.content if msg else None
    if isinstance(raw, list):
        parts = []
        for block in raw:
            if isinstance(block, dict) and "text" in block:
                parts.append(block["text"])
        return "\n".join(parts).strip()
    if isinstance(raw, str):
        return raw.strip()
    return str(raw).strip()


def ocr_from_image(*, api_key: str, image_path: Path) -> str:
    return multimodal_text(
        api_key=api_key,
        image_paths=[image_path],
        user_prompt=prompts.OCR_TEXT_PROMPT,
    )


def competitor_to_prompt(*, api_key: str, image_paths: list[Path]) -> str:
    return multimodal_text(
        api_key=api_key,
        image_paths=image_paths,
        user_prompt=prompts.COMPETITOR_SUMMARY_PROMPT,
    )


def extract_key_info_from_text(*, api_key: str, text: str) -> dict[str, Any]:
    content = (text or "").strip()
    if not content:
        raise RuntimeError("商品文本为空，无法提取关键信息")
    # 过长文本先截断，降低 flash/turbo 延迟与超时风险（约 12k 汉字量级）
    max_chars = 12000
    if len(content) > max_chars:
        content = content[:max_chars] + "\n\n【系统】文本过长，已截断后提取。"
    prompt = prompts.build_key_info_extraction_prompt(content)
    raw = _generation_text(
        api_key=api_key,
        prompt=prompt,
        model=EXTRACT_TEXT_MODEL,
        json_object=True,
    )
    return _extract_json_object(raw)


def _generation_text(
    *,
    api_key: str,
    prompt: str,
    model: str = PLANNER_TEXT_MODEL,
    json_object: bool = False,
) -> str:
    _set_key(api_key)
    if "qwen-max" in (model or "").lower():
        prompt = f"【System Prompt】{prompts.QWEN_MAX_PROMPT_SYSTEM_CONSTRAINT}\n\n{prompt}"

    call_kwargs: dict[str, Any] = {
        "model": model,
        "api_key": api_key,
    }
    if json_object:
        # 结构化提取：messages + json_object，利于 flash/turbo 稳定出 JSON
        call_kwargs["messages"] = [{"role": "user", "content": prompt}]
        call_kwargs["result_format"] = "message"
        call_kwargs["response_format"] = {"type": "json_object"}
    else:
        call_kwargs["prompt"] = prompt

    resp = Generation.call(**call_kwargs)
    if resp.status_code != 200:
        raise RuntimeError(getattr(resp, "message", None) or str(resp))
    out = resp.output
    if not out:
        raise RuntimeError("规划模型无输出")
    if getattr(out, "text", None):
        return str(out.text).strip()
    if getattr(out, "choices", None) and out.choices:
        msg = out.choices[0].message
        c = getattr(msg, "content", None) if msg is not None else None
        if isinstance(c, str):
            return c.strip()
    raise RuntimeError("无法解析规划模型输出")


def prompt_for_image_model(
    *,
    api_key: str,
    prompt: str,
    target_model: str,
    auto_translate: bool = True,
) -> str:
    """
    前端展示可保持中文；真正调用生图模型前按模型能力决定是否转英文。
    - 强中文能力模型：直接返回原提示词。
    - 其它模型：若检测到中文且开启 auto_translate，则用 qwen-max 转为英文短语提示词。
    """
    src = (prompt or "").strip()
    if not src:
        return src
    if not auto_translate:
        return src
    if target_model in CN_STRONG_IMAGE_MODELS:
        return src
    if not _has_chinese(src):
        return src
    translate_prompt = prompts.build_translate_prompt(src)
    out = _generation_text(api_key=api_key, prompt=translate_prompt, model="qwen-max")
    line = (out or "").strip().splitlines()[0].strip()
    return line or src


def plan_background_prompts_for_slots(
    *,
    api_key: str,
    product_name: str,
    product_desc: str,
    competitor_summary: str,
    n_main: int,
    n_detail: int,
    n_video: int = 0,
    strategy: str = "background_v2",
    custom_template: str = "",
    user_requirements: str = "",
    ref_image_paths: list[Path] | None = None,
) -> list[tuple[str, int, str]]:
    """
    为每张待生成图产出「背景」向 ref_prompt（主体仍以上传主图为依据，勿在文案中替换商品本体）。

    返回 [(kind, index, prompt), ...]，kind 为 'main' / 'detail' / 'video'，index 从 1 开始。
    若提供 ref_image_paths，则用 VL（qwen3-vl-plus）结合参考图规划；否则回退纯文本 qwen-max。
    """
    strategy_notes = {
        "background_v2": (
            "当前生成策略：背景融合（wanx-background-generation-v2）。\n"
            "主图与详情图都要偏“背景/光影/场景氛围”描述，避免要求改变主体几何形态。"
        ),
        "t2i_turbo": (
            "当前生成策略：多角度想象（wanx2.1-t2i-turbo）。\n"
            "主图需强视角指令（side view / isometric / top view / close-up）；"
            "详情图可保留卖点叙事和场景信息，但整体偏文生图可执行语句。"
        ),
        "mixed_auto": (
            "当前生成策略：混合策略（主图=t2i_turbo，详情=background_v2）。\n"
            "因此 MAIN 行强调多角度视角词与商品结构描述；DETAIL 行强调背景融合友好的环境/氛围词。"
        ),
        "doubao_seedream_5": (
            "当前生成策略：豆包 Seedream 5.0 pro。\n"
            "提示词可更精细（材质、光影、文字排版）；强调主体一致性与电商主图专业感。"
        ),
        "doubao_seedream_5_lite": (
            "当前生成策略：豆包 Seedream 5.0 pro。\n"
            "提示词可更精细（材质、光影、文字排版）；强调主体一致性与电商主图专业感。"
        ),
        "doubao_seedream_5_pro": (
            "当前生成策略：豆包 Seedream 5.0 pro。\n"
            "提示词可更精细（材质、光影、文字排版）；强调主体一致性与电商主图专业感。"
        ),
        "doubao_seedream_4_5": (
            "当前生成策略：豆包 Seedream 5.0 pro。\n"
            "提示词可更精细（材质、光影、文字排版）；强调主体一致性与电商主图专业感。"
        ),
        "doubao_seedream_4_0": (
            "当前生成策略：豆包 Seedream 4.0。\n"
            "提示词简洁可执行，关注构图与光影，保持商品主体一致。"
        ),
        "doubao_seedance_2_mini": (
            "当前生成策略：即梦 Seedance 2.0 mini（视频）。\n"
            "提示词描述镜头运动、时长内的画面变化、商品展示节奏；保持商品主体与参考图一致。"
        ),
        "doubao_seedance_2_fast": (
            "当前生成策略：即梦 Seedance 2.0 fast（视频）。\n"
            "提示词简洁，强调运镜与商品动态展示。"
        ),
        "doubao_seedance_2": (
            "当前生成策略：即梦 Seedance 2.0（视频）。\n"
            "提示词可更精细（运镜、光影、节奏）；保持商品主体与参考图一致。"
        ),
        "qwen_image_2_0_pro": (
            "当前生成策略：千问 qwen-image-2.0-pro（Pro 稳定版）。\n"
            "强调文字渲染、真实质感与语义遵循；如有文字请写清内容与排版位置。"
        ),
        "qwen_image_2_0_pro_2026_06_22": (
            "当前生成策略：千问 qwen-image-2.0-pro-2026-06-22（Pro 快照）。\n"
            "与 Pro 同系，提示词同样强调文字、质感与主体一致。"
        ),
        "qwen_image_2_0": (
            "当前生成策略：千问 qwen-image-2.0（加速版）。\n"
            "兼顾效果与速度；提示词简洁可执行，保持商品主体一致。"
        ),
        "qwen_z_image_turbo": (
            "当前生成策略：千问 z-image-turbo（速度与性价比）。\n"
            "提示词偏写实人像/产品图，语句短而具体。"
        ),
        "qwen_wan27_image_pro": (
            "当前生成策略：万相 wan2.7-image-pro。\n"
            "可强调五官/色彩/超长文字与高分辨率场景；保持商品主体一致。"
        ),
    }.get(strategy, "当前生成策略：未知，按通用电商出图提示词规划。")

    refs = [p for p in (ref_image_paths or []) if p.is_file()][:PLANNER_MAX_REF_IMAGES]
    prompt = prompts.build_plan_background_prompt(
        product_name=product_name,
        product_desc=product_desc,
        competitor_summary=competitor_summary,
        n_main=n_main,
        n_detail=n_detail,
        n_video=n_video,
        strategy_notes=strategy_notes,
        custom_template=custom_template,
        user_requirements=user_requirements,
        ref_image_count=len(refs),
    )
    logger.info(
        "\n[PLAN_PROMPT_BEGIN]\n"
        "strategy=%s n_main=%s n_detail=%s n_video=%s custom_template=%s ref_images=%s model=%s\n"
        "product_name=%s\n"
        "%s\n"
        "[PLAN_PROMPT_END]",
        strategy,
        n_main,
        n_detail,
        n_video,
        bool((custom_template or "").strip()),
        len(refs),
        PLANNER_VL_MODEL if refs else PLANNER_TEXT_MODEL,
        product_name,
        prompt,
    )
    if refs:
        raw = multimodal_text(
            api_key=api_key,
            image_paths=refs,
            user_prompt=prompt,
            model=PLANNER_VL_MODEL,
        )
    else:
        raw = _generation_text(api_key=api_key, prompt=prompt, model=PLANNER_TEXT_MODEL)
    parsed_json = _parse_slot_plan_json(raw, n_main, n_detail, n_video)
    if parsed_json is not None:
        return _normalize_slot_prompts_to_chinese(api_key=api_key, rows=parsed_json)
    parsed = _parse_slot_plan_lines(raw, n_main, n_detail, n_video)
    if parsed is not None:
        return _normalize_slot_prompts_to_chinese(api_key=api_key, rows=parsed)
    fb = _fallback_slot_prompts(product_name, n_main, n_detail, n_video)
    return _normalize_slot_prompts_to_chinese(api_key=api_key, rows=fb)


def _normalize_slot_prompts_to_chinese(
    *, api_key: str, rows: list[tuple[str, int, str]]
) -> list[tuple[str, int, str]]:
    out: list[tuple[str, int, str]] = []
    for k, i, t in rows:
        out.append((k, i, _normalize_prompt_to_chinese(api_key=api_key, text=t)))
    return out


def _normalize_prompt_to_chinese(*, api_key: str, text: str) -> str:
    src = _normalize_prompt_len_zh(text)
    if not src:
        return src
    rewrite_prompt = f"""请将下面这条电商生图提示词，重写为“全中文、短语化、单行、可直接用于生图”的版本。
要求：
1) 只输出一行中文提示词，不要解释，不要 Markdown。
2) 去掉重复语义，避免中英混写；统一中文表达。
3) 保留关键信息：场景、光影、构图、风格、材质/质感。
4) 若出现英文摄影术语，请改写为等价中文术语。

原提示词：
{src}
"""
    try:
        out = _generation_text(api_key=api_key, prompt=rewrite_prompt, model=PLANNER_TEXT_MODEL)
        line = (out or "").strip().splitlines()[0].strip()
        return _normalize_prompt_len_zh(line or src)
    except Exception:  # noqa: BLE001
        return src


def plan_single_slot_prompt(
    *,
    api_key: str,
    product_name: str,
    product_desc: str,
    competitor_summary: str,
    kind: str,
    index: int,
    strategy: str,
    old_prompt: str = "",
    ref_image_paths: list[Path] | None = None,
    primary_ref_index: int | None = None,
) -> str:
    """重构单张提示词：结合基础描述、参考图与场景想象，返回单行可直接出图/出视频提示词。"""
    if kind == "main":
        slot_name = "主图"
        slot_rule = (
            "主图请重点体现多角度展示与点击吸引力，尽量匹配对应序号策略（1首图、2场景细节、3营销功能、4信任包装、5白底标准）。"
        )
    elif kind == "video":
        slot_name = "视频"
        slot_rule = (
            "视频提示词请描述运镜、节奏、商品动态展示与场景氛围；保持参考图中商品主体一致，适合短视频图生视频。"
        )
    else:
        slot_name = "详情图"
        slot_rule = (
            "详情图请重点结合基础描述，补充卖点叙事、场景想象与信息层次（海报/卖点/细节/参数/背书）。"
        )
    refs = [p for p in (ref_image_paths or []) if p.is_file()][:PLANNER_MAX_REF_IMAGES]
    primary_label = ""
    if refs:
        pi = 0
        if primary_ref_index is not None and refs:
            pi = int(primary_ref_index) % len(refs)
            # 将主参考图放到列表首位，便于模型优先关注
            if pi > 0:
                refs = [refs[pi], *[r for i, r in enumerate(refs) if i != pi]]
                pi = 0
        primary_label = f"图{pi + 1}"
    prompt = prompts.build_plan_single_prompt(
        index=index,
        slot_name=slot_name,
        product_name=product_name,
        product_desc=product_desc,
        competitor_summary=competitor_summary,
        strategy=strategy,
        old_prompt=old_prompt,
        slot_rule=slot_rule,
        ref_image_count=len(refs),
        primary_ref_label=primary_label,
    )
    if refs:
        out = multimodal_text(
            api_key=api_key,
            image_paths=refs,
            user_prompt=prompt,
            model=PLANNER_VL_MODEL,
        )
    else:
        out = _generation_text(api_key=api_key, prompt=prompt, model=PLANNER_TEXT_MODEL)
    line = (out or "").strip().splitlines()[0].strip()
    line = line or (old_prompt.strip() if old_prompt.strip() else f"{product_name} 电商棚拍，背景简洁，光影干净，主体突出")
    return _normalize_prompt_len_zh(line)


_OSS_CACHE_LOCK = threading.Lock()
_OSS_URL_CACHE: OrderedDict[tuple[str, str, str], tuple[str, float]] = OrderedDict()
_OSS_CACHE_MAX_SIZE = 512
_OSS_CACHE_DEFAULT_TTL_SEC = 12 * 3600


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def clear_oss_upload_cache() -> None:
    """清空本地 OSS 上传 URL 缓存（主要用于测试或强制刷新）。"""
    with _OSS_CACHE_LOCK:
        _OSS_URL_CACHE.clear()


def upload_local_image_for_background(
    *, api_key: str, local_path: Path, cache_ttl_sec: float = _OSS_CACHE_DEFAULT_TTL_SEC
) -> str:
    """
    上传本地 PNG 至百炼临时 OSS，返回 **oss://** 前缀地址（与上传时 model 一致）。
    按 (api_key 摘要, model, 文件内容 SHA-256) 在内存 TTL 缓存，避免跨任务重复上传同一张图。
    公网拼接的 bucket HTTPS 链接往往无匿名读权限，会导致巡检报错
    「Don't have authorization to access the media resource」；
    后续 HTTP 调用必须带请求头 X-DashScope-OssResourceResolve: enable（见 background_generation_v2_first_url）。
    """
    resolved = local_path.resolve()
    use_cache = cache_ttl_sec > 0
    cache_key: tuple[str, str, str] | None = None
    if use_cache:
        key_hash = hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]
        file_hash = _sha256_file(resolved)
        cache_key = (key_hash, BG_GENERATION_MODEL, file_hash)
        now = time.monotonic()
        with _OSS_CACHE_LOCK:
            hit = _OSS_URL_CACHE.get(cache_key)
            if hit is not None:
                cached_url, expires_at = hit
                if expires_at > now:
                    _OSS_URL_CACHE.move_to_end(cache_key)
                    return cached_url
                _OSS_URL_CACHE.pop(cache_key, None)

    oss_url, _cert = OssUtils.upload(
        model=BG_GENERATION_MODEL,
        file_path=str(resolved),
        api_key=api_key,
    )
    if not oss_url:
        raise RuntimeError("上传主体图失败，未返回 URL")
    s = str(oss_url).strip()
    if not s.startswith("oss://"):
        raise RuntimeError(f"主体图地址格式异常（应为 oss:// 前缀）: {s!r}")

    if cache_key is not None:
        with _OSS_CACHE_LOCK:
            _OSS_URL_CACHE[cache_key] = (s, time.monotonic() + cache_ttl_sec)
            _OSS_URL_CACHE.move_to_end(cache_key)
            while len(_OSS_URL_CACHE) > _OSS_CACHE_MAX_SIZE:
                _OSS_URL_CACHE.popitem(last=False)
    return s


def background_generation_v2_first_url(
    *,
    api_key: str,
    base_image_url: str,
    ref_prompt: str,
    ref_image_url: str | None = None,
    neg_ref_prompt: str | None = None,
    reference_edge: dict | None = None,
    ref_prompt_weight: float = 0.55,
    model_version: str = "v3",
    timeout_sec: int = 3600,
) -> str:
    """
    调用万相 wanx-background-generation-v2（HTTP 异步），返回首张结果图 URL。
    ref_prompt 为「背景」侧引导；主体以 base_image_url（RGBA 抠图）为准。
    """
    headers = {
        "Authorization": f"Bearer {api_key}",
        "X-DashScope-Async": "enable",
        "Content-Type": "application/json",
        # 与 SDK 一致：便于服务端解析 DashScope OSS 资源（若仍传 oss:// 或需内网解析）
        "X-DashScope-OssResourceResolve": "enable",
    }
    body = {
        "model": BG_GENERATION_MODEL,
        "input": {
            "base_image_url": base_image_url,
            "ref_prompt": ref_prompt,
        },
        "parameters": {
            "n": 1,
            "ref_prompt_weight": max(0.0, min(1.0, float(ref_prompt_weight))),
            "model_version": model_version,
        },
    }
    if ref_image_url:
        body["input"]["ref_image_url"] = ref_image_url
    if neg_ref_prompt:
        body["input"]["neg_ref_prompt"] = neg_ref_prompt
    if reference_edge:
        body["input"]["reference_edge"] = reference_edge
    r = requests.post(BG_CREATE_URL, headers=headers, data=json.dumps(body), timeout=120)
    if r.status_code != 200:
        raise RuntimeError(f"创建背景生成任务失败: HTTP {r.status_code} {r.text[:500]}")
    data = r.json()
    if data.get("code"):
        raise RuntimeError(data.get("message") or str(data))
    out = data.get("output") or {}
    task_id = out.get("task_id")
    if not task_id:
        raise RuntimeError(f"无 task_id: {data}")

    deadline = time.time() + max(60, int(timeout_sec))
    while time.time() < deadline:
        time.sleep(2.0)
        r2 = requests.get(
            BG_TASK_URL.format(task_id=task_id),
            headers={
                "Authorization": f"Bearer {api_key}",
                "X-DashScope-OssResourceResolve": "enable",
            },
            timeout=120,
        )
        if r2.status_code != 200:
            raise RuntimeError(f"查询任务失败: HTTP {r2.status_code} {r2.text[:500]}")
        j = r2.json()
        o = j.get("output") or {}
        status = (o.get("task_status") or "").upper()
        if status in ("SUCCEEDED", "SUCCESS"):
            results = o.get("results") or []
            if not results:
                raise RuntimeError(f"任务成功但无 results: {j}")
            url = results[0].get("url")
            if not url:
                raise RuntimeError(f"无 url: {results[0]}")
            return url
        if status in ("FAILED", "CANCELED"):
            raise RuntimeError(o.get("message") or o.get("code") or str(o))
    raise RuntimeError(f"背景生成任务超时（>{max(60, int(timeout_sec))}s）")


def text_to_image_first_url(
    *,
    api_key: str,
    prompt: str,
    model: str = T2I_MODEL_DEFAULT,
    size: str = "1024*1024",
) -> str:
    """
    文生图首图 URL（用于多角度“想象”策略）。
    注意：该策略不保证主体细节与参考图完全一致，更适合补全角度与场景创意。
    """
    _set_key(api_key)
    rsp = ImageSynthesis.call(
        model=model,
        prompt=prompt[:1200],
        size=size,
        n=1,
        api_key=api_key,
    )
    if rsp.status_code != 200:
        raise RuntimeError(getattr(rsp, "message", None) or str(rsp))
    out = rsp.output
    if out is None:
        raise RuntimeError("文生图无 output")
    results = getattr(out, "results", None)
    if not results:
        raise RuntimeError(f"文生图无图片结果: {out}")
    first = results[0]
    url = getattr(first, "url", None) if not isinstance(first, dict) else first.get("url")
    if not url:
        raise RuntimeError(f"文生图结果缺少 url 字段: {first}")
    return str(url)


def _seedream_supports_sequential_image_generation(model_id: str) -> bool:
    """组图参数仅部分 Seedream 支持（4.0 / 4.5 / 5.0 lite）；pro / 更早版本会 400。"""
    mid = (model_id or "").lower()
    if "seedream-5-0-pro" in mid or "seedream-5.0-pro" in mid:
        return False
    if "seedream-3" in mid:
        return False
    # 4.0 / 4.5 / 5.0 lite（非 pro）
    if "seedream-4" in mid or "seedream-5-0" in mid or "seedream-5.0" in mid:
        return True
    return False


def doubao_seedream_generate_first_url(
    *,
    api_key: str,
    prompt: str,
    image: str | None = None,
    size: str = "2K",
    watermark: bool = False,
    model: str | None = None,
) -> str:
    """调用豆包 Seedream（火山 ARK）REST API 生图，返回首图 URL。"""
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    use_model = model or DOUBAO_SEEDREAM_MODEL
    use_prompt = prompts.apply_seedream_packaging_preserve(prompt, has_reference=bool(image))
    payload: dict[str, Any] = {
        "model": use_model,
        "prompt": use_prompt[:2000],
        "response_format": "url",
        "size": size,
        "stream": False,
        "watermark": bool(watermark),
    }
    # 仅部分模型支持；不支持时传参会 InvalidParameter
    if _seedream_supports_sequential_image_generation(use_model):
        payload["sequential_image_generation"] = "disabled"
    if image:
        payload["image"] = image
    r = requests.post(
        f"{ARK_BASE_URL}/images/generations",
        headers=headers,
        data=json.dumps(payload),
        timeout=180,
    )
    if r.status_code != 200:
        raise RuntimeError(f"豆包生图失败: HTTP {r.status_code} {r.text[:500]}")
    j = r.json()
    data = j.get("data") or []
    if not data:
        raise RuntimeError("豆包生图无结果")
    first = data[0]
    url = first.get("url") if isinstance(first, dict) else None
    if not url:
        raise RuntimeError(f"豆包生图结果缺少 url 字段: {first}")
    return str(url)


def doubao_seedance_generate_to_path(
    *,
    api_key: str,
    prompt: str,
    dest: Path,
    image: str | None = None,
    model: str | None = None,
    resolution: str = "720p",
    ratio: str = "16:9",
    duration: int = 5,
    generate_audio: bool = False,
    watermark: bool = False,
    poll_interval_sec: float = 10.0,
    timeout_sec: float = 900.0,
) -> Path:
    """调用豆包 Seedance（火山 ARK）异步视频任务，下载 mp4 到 dest。"""
    import time

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
        "Accept-Encoding": "identity",
    }
    use_model = model or DOUBAO_SEEDANCE_MODEL
    res = (resolution or "720p").strip().lower()
    if res not in ("480p", "720p", "1080p"):
        res = "720p"
    # mini / fast 最高 720p
    mid = use_model.lower()
    if ("mini" in mid or "fast" in mid) and res == "1080p":
        res = "720p"
    ratio_v = (ratio or "16:9").strip() or "16:9"
    try:
        dur = int(duration)
    except (TypeError, ValueError):
        dur = 5
    if dur != -1:
        dur = max(4, min(15, dur))

    content: list[dict[str, Any]] = [
        {"type": "text", "text": (prompt or "")[:2000]},
    ]
    if image:
        # 图生视频：详情图作为首帧，针对性生成短视频
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": image},
                "role": "first_frame",
            }
        )

    payload: dict[str, Any] = {
        "model": use_model,
        "content": content,
        "resolution": res,
        "ratio": ratio_v if image else ratio_v,
        "duration": dur,
        "generate_audio": bool(generate_audio),
        "watermark": bool(watermark),
    }
    create_url = f"{ARK_BASE_URL}/contents/generations/tasks"
    r = requests.post(
        create_url,
        headers=headers,
        data=json.dumps(payload),
        timeout=60,
    )
    if r.status_code != 200:
        text = r.text[:800]
        if "ModelNotOpen" in text:
            raise RuntimeError(
                f"Seedance 模型未开通：账号尚未开通 {use_model}。"
                "请到火山方舟控制台「模型广场」申请/开通 Seedance 2.0（mini），"
                "审核通过后再用同一 ARK API Key 重试。"
                f" 原始响应：{text[:300]}"
            )
        raise RuntimeError(f"Seedance 创建任务失败: HTTP {r.status_code} {text[:500]}")
    created = r.json()
    task_id = created.get("id")
    if not task_id:
        raise RuntimeError(f"Seedance 创建任务无 id: {created}")

    deadline = time.time() + max(60.0, float(timeout_sec))
    last: dict[str, Any] = {}
    while time.time() < deadline:
        time.sleep(max(3.0, float(poll_interval_sec)))
        qr = requests.get(f"{create_url}/{task_id}", headers=headers, timeout=60)
        if qr.status_code != 200:
            raise RuntimeError(
                f"Seedance 查询任务失败: HTTP {qr.status_code} {qr.text[:500]}"
            )
        last = qr.json()
        status = str(last.get("status") or "").lower()
        if status == "succeeded":
            break
        if status in ("failed", "expired", "cancelled"):
            err = last.get("error") or last.get("message") or last
            raise RuntimeError(f"Seedance 任务失败: {err}")
    else:
        raise RuntimeError(f"Seedance 任务超时（>{timeout_sec}s）: {task_id}")

    content_out = last.get("content") if isinstance(last.get("content"), dict) else {}
    video_url = (content_out or {}).get("video_url") or last.get("video_url")
    if not video_url:
        raise RuntimeError(f"Seedance 成功但无 video_url: {last}")

    dest.parent.mkdir(parents=True, exist_ok=True)
    download_image(str(video_url), dest)  # 复用二进制下载
    return dest


def _extract_image_url_from_mmc_output(out: Any) -> str:
    choices = getattr(out, "choices", None) or []
    if not choices:
        raise RuntimeError(f"千问生图无 choices: {out}")
    choice0 = choices[0]
    msg = getattr(choice0, "message", None)
    content = getattr(msg, "content", None) if msg else None
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get("image"):
                return str(item["image"])
            if isinstance(item, dict) and item.get("url"):
                return str(item["url"])
    raise RuntimeError(f"千问生图结果缺少 image: {content}")


def qwen_multimodal_image_first_url(
    *,
    api_key: str,
    model: str,
    prompt: str,
    image_path: Path | None = None,
    size: str = "2048*2048",
) -> str:
    """qwen-image / z-image 等：MultiModalConversation 同步生图。"""
    _set_key(api_key)
    content: list[dict[str, Any]] = []
    if image_path is not None and image_path.is_file():
        content.append({"image": _local_image_path_for_multimodal(image_path)})
    content.append({"text": (prompt or "")[:2000]})
    messages = [{"role": "user", "content": content}]
    resp = MultiModalConversation.call(
        api_key=api_key,
        model=model,
        messages=messages,
        result_format="message",
        stream=False,
        watermark=False,
        prompt_extend=True,
        size=size,
    )
    if getattr(resp, "status_code", None) != 200:
        raise RuntimeError(getattr(resp, "message", None) or str(resp))
    return _extract_image_url_from_mmc_output(resp.output)


def wan_image_generation_first_url(
    *,
    api_key: str,
    model: str,
    prompt: str,
    image_path: Path | None = None,
    size: str = "2K",
) -> str:
    """wan2.7-image-pro 等：ImageGeneration 异步任务生图。"""
    _set_key(api_key)
    content: list[dict[str, Any]] = []
    if image_path is not None and image_path.is_file():
        content.append({"image": _local_image_path_for_multimodal(image_path)})
    content.append({"text": (prompt or "")[:2000]})
    message = Message(role="user", content=content)
    response = ImageGeneration.async_call(
        model=model,
        api_key=api_key,
        messages=[message],
        enable_sequential=False,
        n=1,
        size=size,
        watermark=False,
        thinking_mode=True,
    )
    if getattr(response, "status_code", None) != 200:
        raise RuntimeError(getattr(response, "message", None) or str(response))
    status = ImageGeneration.wait(task=response, api_key=api_key)
    out = getattr(status, "output", None)
    if out is None:
        raise RuntimeError("万相生图无 output")
    task_status = (getattr(out, "task_status", None) or "").upper()
    if task_status not in ("SUCCEEDED", "SUCCESS"):
        raise RuntimeError(
            getattr(out, "message", None)
            or getattr(status, "message", None)
            or f"万相生图失败: {task_status}"
        )
    choices = getattr(out, "choices", None) or []
    if not choices:
        raise RuntimeError(f"万相生图无 choices: {out}")
    msg = getattr(choices[0], "message", None)
    content_out = getattr(msg, "content", None) if msg else None
    if isinstance(content_out, list):
        for item in content_out:
            if isinstance(item, dict) and item.get("image"):
                return str(item["image"])
            if isinstance(item, dict) and item.get("url"):
                return str(item["url"])
    raise RuntimeError(f"万相生图结果缺少 image: {content_out}")


def qwen_family_generate_first_url(
    *,
    api_key: str,
    strategy: str,
    prompt: str,
    image_path: Path | None = None,
    size: str | None = None,
    resolution: str | None = None,
    aspect_ratio: str | None = None,
) -> str:
    """按千问策略路由到对应文生图/图生图 API（见百炼 Qwen-Image 文档）。"""
    model = resolve_qwen_image_model(strategy)
    if size is None:
        size = resolve_generation_size_for_strategy(
            strategy, resolution=resolution, aspect_ratio=aspect_ratio
        )
    if model.startswith("wan"):
        return wan_image_generation_first_url(
            api_key=api_key,
            model=model,
            prompt=prompt,
            image_path=image_path,
            size=size,
        )
    # qwen-image-2.0 系列 / z-image：同步 MultiModalConversation
    if not size:
        size = "1024*1024" if model == "z-image-turbo" else "2048*2048"
    return qwen_multimodal_image_first_url(
        api_key=api_key,
        model=model,
        prompt=prompt,
        image_path=image_path,
        size=size,
    )


# 兼容旧引用（若仍有代码 import ImageSynthesis）
def text_to_image_with_ref(
    *,
    api_key: str,
    prompt: str,
    ref_image: Path,
    size: str = "1024*1024",
    model: str = "wanx-v1",
) -> str:
    """旧万相文生图接口；新流程请使用 background_generation_v2_first_url。"""
    _set_key(api_key)
    rsp = ImageSynthesis.call(
        model=model,
        prompt=prompt,
        ref_img=str(ref_image.resolve()),
        size=size,
        n=1,
        api_key=api_key,
    )
    if rsp.status_code != 200:
        raise RuntimeError(getattr(rsp, "message", None) or str(rsp))
    out = rsp.output
    if out is None:
        raise RuntimeError("生图无 output")
    results = getattr(out, "results", None)
    if not results:
        raise RuntimeError(f"无图片结果: {out}")
    url = results[0].url
    if not url:
        raise RuntimeError(f"无 url 字段: {results[0]}")
    return url
