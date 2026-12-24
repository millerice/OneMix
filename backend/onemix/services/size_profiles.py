"""各模型官方 size 能力表与尺寸解析（与 frontend/src/constants/modelImageSizes.ts 对齐）。"""

from __future__ import annotations

from onemix.services.strategies import is_doubao_strategy, is_qwen_image_strategy

_SizeChoice = tuple[str, int, int]  # aspect, width, height


def _choices(*items: tuple[str, int, int]) -> list[_SizeChoice]:
    return list(items)


# Seedream 5.0 pro / flash / 5.5：官方分辨率映射（图片生成教程）
_SEEDREAM_5_PRO_1K = _choices(
    ("1:1", 1024, 1024),
    ("4:3", 1152, 864),
    ("3:4", 864, 1152),
    ("16:9", 1424, 800),
    ("9:16", 800, 1424),
    ("3:2", 1248, 832),
    ("2:3", 832, 1248),
    ("21:9", 1568, 672),
)
_SEEDREAM_5_PRO_2K = _choices(
    ("1:1", 2048, 2048),
    ("4:3", 2368, 1776),
    ("3:4", 1776, 2368),
    ("16:9", 2816, 1584),
    ("9:16", 1584, 2816),
    ("3:2", 2496, 1664),
    ("2:3", 1664, 2496),
    ("21:9", 3136, 1344),
)
# Seedream 4.0（doubao-seedream-4-0-20260415）官方分辨率映射
_SEEDREAM_4_1K = _choices(
    ("1:1", 1024, 1024),
    ("4:3", 1152, 864),
    ("3:4", 864, 1152),
    ("16:9", 1280, 720),
    ("9:16", 720, 1280),
    ("3:2", 1248, 832),
    ("2:3", 832, 1248),
    ("21:9", 1512, 648),
)
_SEEDREAM_4_2K = _choices(
    ("1:1", 2048, 2048),
    ("4:3", 2304, 1728),
    ("3:4", 1728, 2304),
    ("16:9", 2848, 1600),
    ("9:16", 1600, 2848),
    ("3:2", 2496, 1664),
    ("2:3", 1664, 2496),
    ("21:9", 3136, 1344),
)
_SEEDREAM_4_4K = _choices(
    ("1:1", 4096, 4096),
    ("4:3", 4704, 3520),
    ("3:4", 3520, 4704),
    ("16:9", 5504, 3040),
    ("9:16", 3040, 5504),
    ("3:2", 4992, 3328),
    ("2:3", 3328, 4992),
    ("21:9", 6240, 2656),
)
_QWEN_IMAGE_2_REC = _choices(
    ("1:1", 2048, 2048),
    ("16:9", 2688, 1536),
    ("9:16", 1536, 2688),
    ("4:3", 2368, 1728),
    ("3:4", 1728, 2368),
)

# strategy -> (size_format, default_res, default_aspect, sizes_by_res)
# size_format: "x" | "*"
_STRATEGY_SIZE_PROFILES: dict[str, tuple[str, str, str, dict[str, list[_SizeChoice]]]] = {
    # lite / 4.5 接入点已关闭，尺寸表与实际调用的 pro 对齐
    "doubao_seedream_5": ("x", "2K", "1:1", {"1K": _SEEDREAM_5_PRO_1K, "2K": _SEEDREAM_5_PRO_2K}),
    "doubao_seedream_5_lite": ("x", "2K", "1:1", {"1K": _SEEDREAM_5_PRO_1K, "2K": _SEEDREAM_5_PRO_2K}),
    "doubao_seedream_5_pro": ("x", "2K", "1:1", {"1K": _SEEDREAM_5_PRO_1K, "2K": _SEEDREAM_5_PRO_2K}),
    "doubao_seedream_4_5": ("x", "2K", "1:1", {"1K": _SEEDREAM_5_PRO_1K, "2K": _SEEDREAM_5_PRO_2K}),
    "doubao_seedream_4_0": ("x", "2K", "1:1", {"1K": _SEEDREAM_4_1K, "2K": _SEEDREAM_4_2K, "4K": _SEEDREAM_4_4K}),
    "qwen_image_2_0_pro": ("*", "rec", "1:1", {"rec": _QWEN_IMAGE_2_REC}),
    "qwen_image_2_0_pro_2026_06_22": ("*", "rec", "1:1", {"rec": _QWEN_IMAGE_2_REC}),
    "qwen_image_2_0": ("*", "rec", "1:1", {"rec": _QWEN_IMAGE_2_REC}),
}


def _profile_for_strategy(strategy: str) -> tuple[str, str, str, dict[str, list[_SizeChoice]]]:
    return _STRATEGY_SIZE_PROFILES.get(
        strategy,
        _STRATEGY_SIZE_PROFILES["doubao_seedream_5_pro"],
    )


def resolve_pixel_wh(
    strategy: str | None = None,
    resolution: str | None = None,
    aspect_ratio: str | None = None,
) -> tuple[int, int]:
    """按当前策略官方推荐表解析宽高；缺省回退到该策略默认项。"""
    sep, default_res, default_aspect, by_res = _profile_for_strategy(strategy or "")
    _ = sep
    res = (resolution or default_res).strip() or default_res
    aspect = (aspect_ratio or default_aspect).strip() or default_aspect
    choices = by_res.get(res) or by_res.get(default_res) or []
    for a, w, h in choices:
        if a == aspect:
            return w, h
    if aspect in ("9:16", "2:3", "3:4"):
        by_aspect = {a: (w, h) for a, w, h in choices}
        for prefer in ("9:16", "2:3", "3:4"):
            if prefer in by_aspect:
                return by_aspect[prefer]
    if choices:
        return choices[0][1], choices[0][2]
    return 2048, 2048


def format_model_size(
    *,
    strategy: str | None = None,
    resolution: str | None = None,
    aspect_ratio: str | None = None,
) -> str:
    sep, _, _, _ = _profile_for_strategy(strategy or "")
    w, h = resolve_pixel_wh(strategy, resolution, aspect_ratio)
    return f"{w}{sep}{h}"


def resolve_generation_size_for_strategy(
    strategy: str,
    *,
    resolution: str | None = None,
    aspect_ratio: str | None = None,
) -> str:
    """按策略返回可直接传给模型的官方 size。"""
    if (
        strategy in _STRATEGY_SIZE_PROFILES
        or is_doubao_strategy(strategy)
        or is_qwen_image_strategy(strategy)
    ):
        return format_model_size(
            strategy=strategy, resolution=resolution, aspect_ratio=aspect_ratio
        )
    return format_model_size(
        strategy="qwen_image_2_0", resolution=resolution, aspect_ratio=aspect_ratio
    )
