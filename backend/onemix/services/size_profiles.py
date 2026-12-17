"""各模型官方 size 能力表与尺寸解析（与 frontend/src/constants/modelImageSizes.ts 对齐）。"""

from __future__ import annotations

from onemix.services.strategies import is_doubao_strategy, is_qwen_image_strategy

_SizeChoice = tuple[str, int, int]  # aspect, width, height


def _choices(*items: tuple[str, int, int]) -> list[_SizeChoice]:
    return list(items)


_SEEDREAM_5_LITE_2K = _choices(
    ("1:1", 2048, 2048),
    ("4:3", 2304, 1728),
    ("3:4", 1728, 2304),
    ("16:9", 2848, 1600),
    ("9:16", 1600, 2848),
    ("3:2", 2496, 1664),
    ("2:3", 1664, 2496),
    ("21:9", 3136, 1344),
)
_SEEDREAM_5_LITE_3K = _choices(
    ("1:1", 3072, 3072),
    ("4:3", 3456, 2592),
    ("3:4", 2592, 3456),
    ("16:9", 4096, 2304),
    ("9:16", 2304, 4096),
    ("3:2", 3744, 2496),
    ("2:3", 2496, 3744),
    ("21:9", 4704, 2016),
)
_SEEDREAM_4_5_2K = _choices(
    ("1:1", 2048, 2048),
    ("4:3", 2304, 1728),
    ("3:4", 1728, 2304),
    ("16:9", 2560, 1440),
    ("9:16", 1440, 2560),
    ("3:2", 2496, 1664),
    ("2:3", 1664, 2496),
    ("21:9", 3024, 1296),
)
_SEEDREAM_4_4K = _choices(
    ("1:1", 4096, 4096),
    ("4:3", 4694, 3520),
    ("3:2", 4992, 3328),
    ("16:9", 5404, 3040),
    ("21:9", 6198, 2656),
)
_SEEDREAM_4_1K = _choices(("1:1", 1024, 1024))
_SEEDREAM_4_2K = _choices(
    ("1:1", 2048, 2048),
    ("4:3", 2304, 1728),
    ("3:2", 2496, 1664),
    ("16:9", 2560, 1440),
    ("21:9", 3024, 1296),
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
    "doubao_seedream_5": ("x", "2K", "1:1", {"2K": _SEEDREAM_5_LITE_2K, "3K": _SEEDREAM_5_LITE_3K}),
    "doubao_seedream_5_lite": ("x", "2K", "1:1", {"2K": _SEEDREAM_5_LITE_2K, "3K": _SEEDREAM_5_LITE_3K}),
    "doubao_seedream_5_pro": ("x", "2K", "1:1", {"1K": _SEEDREAM_4_1K, "2K": _SEEDREAM_4_2K}),
    "doubao_seedream_4_5": ("x", "2K", "1:1", {"2K": _SEEDREAM_4_5_2K, "4K": _SEEDREAM_4_4K}),
    "doubao_seedream_4_0": ("x", "2K", "1:1", {"1K": _SEEDREAM_4_1K, "2K": _SEEDREAM_4_2K, "4K": _SEEDREAM_4_4K}),
    "qwen_image_2_0_pro": ("*", "rec", "1:1", {"rec": _QWEN_IMAGE_2_REC}),
    "qwen_image_2_0_pro_2026_06_22": ("*", "rec", "1:1", {"rec": _QWEN_IMAGE_2_REC}),
    "qwen_image_2_0": ("*", "rec", "1:1", {"rec": _QWEN_IMAGE_2_REC}),
}


def _profile_for_strategy(strategy: str) -> tuple[str, str, str, dict[str, list[_SizeChoice]]]:
    return _STRATEGY_SIZE_PROFILES.get(
        strategy,
        _STRATEGY_SIZE_PROFILES["doubao_seedream_5_lite"],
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
