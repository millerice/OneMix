"""模型常量、策略识别与模型 ID 解析。"""

from __future__ import annotations

# qwen-vl-plus 已于 2026-10-10 下线；OCR、竞品归纳和带参考图的提示词规划改用仍可用的视觉理解模型
VL_MODEL_DEFAULT = "qwen3-vl-plus"
# 关键信息提取：轻量快模型
EXTRACT_TEXT_MODEL = "qwen-flash"
# 纯文本改写/翻译仍用 qwen-max；提示词规划改为 VL，可结合参考图
PLANNER_TEXT_MODEL = "qwen-max"
PLANNER_VL_MODEL = VL_MODEL_DEFAULT
# 规划时最多送入 VL 的白底参考图张数（控制成本与上下文）
PLANNER_MAX_REF_IMAGES = 8
# 万相-图像背景生成（需 RGBA 主体图 + HTTP 异步任务）
BG_GENERATION_MODEL = "wanx-background-generation-v2"
T2I_MODEL_DEFAULT = "wanx2.1-t2i-turbo"

DOUBAO_SEEDREAM_MODEL = "doubao-seedream-5-0-pro-260628"
DOUBAO_SEEDREAM_4_0_MODEL = "doubao-seedream-4-0-20260415"
# 已关闭的推理接入点 → 当前可调用的同系列模型
CLOSED_SEEDREAM_MODEL_REMAP: dict[str, str] = {
    "doubao-seedream-5-0-260128": DOUBAO_SEEDREAM_MODEL,
    "doubao-seedream-4-5-251128": DOUBAO_SEEDREAM_MODEL,
    "doubao-seedream-4-0-250828": DOUBAO_SEEDREAM_4_0_MODEL,
}
DOUBAO_SEEDREAM_MODELS: dict[str, str] = {
    # 历史别名：原 5.0 lite / 4.5 接入点已关闭，改走当前默认 pro
    "doubao_seedream_5": DOUBAO_SEEDREAM_MODEL,
    "doubao_seedream_5_lite": DOUBAO_SEEDREAM_MODEL,
    "doubao_seedream_5_pro": DOUBAO_SEEDREAM_MODEL,
    "doubao_seedream_4_5": DOUBAO_SEEDREAM_MODEL,
    "doubao_seedream_4_0": DOUBAO_SEEDREAM_4_0_MODEL,
}

DOUBAO_SEEDANCE_MODEL = "doubao-seedance-2-0-mini-260615"
DOUBAO_SEEDANCE_MODELS: dict[str, str] = {
    "doubao_seedance_2_mini": "doubao-seedance-2-0-mini-260615",
    "doubao_seedance_2_fast": "doubao-seedance-2-0-fast-260128",
    "doubao_seedance_2": "doubao-seedance-2-0-260128",
}

QWEN_IMAGE_MODELS: dict[str, str] = {
    "qwen_image_2_0_pro": "qwen-image-2.0-pro",
    "qwen_image_2_0_pro_2026_06_22": "qwen-image-2.0-pro-2026-06-22",
    "qwen_image_2_0": "qwen-image-2.0",
    # 历史策略（前端已下线，保留后端兼容）
    "qwen_z_image_turbo": "z-image-turbo",
    "qwen_wan27_image_pro": "wan2.7-image-pro",
}

ARK_BASE_URL = "https://ark.cn-beijing.volces.com/api/v3"
BG_CREATE_URL = (
    "https://dashscope.aliyuncs.com/api/v1/services/aigc/background-generation/generation/"
)
BG_TASK_URL = "https://dashscope.aliyuncs.com/api/v1/tasks/{task_id}"
CN_STRONG_IMAGE_MODELS = {BG_GENERATION_MODEL, T2I_MODEL_DEFAULT}
TAOBAO_MAIN_RECOMMENDED = (1440, 1440)


def seedream_supports_image_to_image(model_id: str) -> bool:
    """是否支持图生图（image 参考图）。纯 T2I / Seedream 3.x 等排除。"""
    mid = (model_id or "").lower()
    if "seedream" not in mid:
        return False
    if "-t2i" in mid or "_t2i" in mid or ".t2i" in mid:
        return False
    if "seedream-3" in mid or "seedream_3" in mid:
        return False
    return (
        "seedream-4" in mid
        or "seedream_4" in mid
        or "seedream-5" in mid
        or "seedream_5" in mid
    )


def qwen_family_supports_image_to_image(model_id: str) -> bool:
    """千问/万相侧是否支持图生图或图像编辑入参。"""
    mid = (model_id or "").lower()
    if mid.startswith("qwen-image"):
        return True
    if mid.startswith("wan") and "t2i" not in mid:
        return True
    return False


def is_doubao_strategy(strategy: str) -> bool:
    if strategy in DOUBAO_SEEDREAM_MODELS:
        return True
    if strategy.startswith("ark:"):
        mid = strategy[4:].strip()
        return seedream_supports_image_to_image(mid)
    return False


def is_seedance_strategy(strategy: str) -> bool:
    if strategy in DOUBAO_SEEDANCE_MODELS:
        return True
    if strategy.startswith("ark:"):
        mid = strategy[4:].strip().lower()
        return "seedance" in mid
    return False


def resolve_seedance_model(strategy: str) -> str:
    if strategy.startswith("ark:"):
        mid = strategy[4:].strip()
        if not mid:
            raise RuntimeError("动态 Seedance 策略缺少 model id")
        return mid
    return DOUBAO_SEEDANCE_MODELS.get(strategy) or DOUBAO_SEEDANCE_MODEL


def is_qwen_image_strategy(strategy: str) -> bool:
    if strategy in QWEN_IMAGE_MODELS:
        return True
    if strategy.startswith("ds:"):
        mid = strategy[3:].strip()
        return qwen_family_supports_image_to_image(mid)
    return False


def resolve_doubao_model(strategy: str) -> str:
    if strategy.startswith("ark:"):
        mid = strategy[4:].strip()
        if not mid:
            raise RuntimeError("动态豆包策略缺少 model id")
        return CLOSED_SEEDREAM_MODEL_REMAP.get(mid, mid)
    mid = DOUBAO_SEEDREAM_MODELS.get(strategy) or DOUBAO_SEEDREAM_MODEL
    return CLOSED_SEEDREAM_MODEL_REMAP.get(mid, mid)


def resolve_qwen_image_model(strategy: str) -> str:
    if strategy.startswith("ds:"):
        mid = strategy[3:].strip()
        if not mid:
            raise RuntimeError("动态千问策略缺少 model id")
        return mid
    mid = QWEN_IMAGE_MODELS.get(strategy)
    if not mid:
        raise RuntimeError(f"未知千问生图策略: {strategy}")
    return mid


def strategy_requires_ark(strategy: str) -> bool:
    return is_doubao_strategy(strategy) or is_seedance_strategy(strategy)


def strategy_requires_dashscope_for_gen(strategy: str) -> bool:
    """生图阶段是否需要 DashScope Key（规划阶段通常仍需要）。"""
    return strategy in ("background_v2", "mixed_auto", "t2i_turbo") or is_qwen_image_strategy(
        strategy
    )
