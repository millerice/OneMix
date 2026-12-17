"""提示词规划与 JSON 输出解析（纯函数）。"""

from __future__ import annotations

import json
import re
from typing import Any, Optional


def _has_chinese(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))


def _normalize_prompt_len_zh(text: str) -> str:
    """仅清理多余空白，不做长度截断或补齐。"""
    return " ".join((text or "").strip().split())


def optimize_ref_prompt_for_bg_v3(text: str) -> str:
    """针对 wanx-background-generation-v2(v3) 优化背景提示词：仅清理空白，不做截断。"""
    return " ".join((text or "").strip().split())


def _extract_json_from_text(raw: str) -> Any:
    """从纯 JSON、Markdown 代码块或带前后缀的文本中提取 JSON。"""
    txt = (raw or "").strip()
    if not txt:
        return None
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        pass

    m = re.search(r"```(?:json)?\s*(\{[\s\S]*\})\s*```", txt, flags=re.IGNORECASE)
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            pass

    s = txt.find("{")
    e = txt.rfind("}")
    if s >= 0 and e > s:
        try:
            return json.loads(txt[s : e + 1])
        except json.JSONDecodeError:
            return None
    return None


def _extract_json_object(raw: str) -> dict[str, Any]:
    txt = (raw or "").strip()
    if not txt:
        raise RuntimeError("模型未返回内容")
    obj = _extract_json_from_text(txt)
    if isinstance(obj, dict):
        return obj
    raise RuntimeError("无法解析关键信息提取 JSON")


def _parse_slot_plan_lines(
    raw: str, n_main: int, n_detail: int, n_video: int = 0
) -> Optional[list[tuple[str, int, str]]]:
    rows: list[tuple[str, int, str]] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            parts = line.split("|", 2)
        if len(parts) < 3:
            continue
        kind = parts[0].strip().upper()
        try:
            idx = int(parts[1].strip())
        except ValueError:
            continue
        text = parts[2].strip()
        if kind not in ("MAIN", "DETAIL", "VIDEO") or not text:
            continue
        if kind == "MAIN":
            k = "main"
        elif kind == "VIDEO":
            k = "video"
        else:
            k = "detail"
        rows.append((k, idx, text))
    mains = [(k, i, t) for k, i, t in rows if k == "main"]
    dets = [(k, i, t) for k, i, t in rows if k == "detail"]
    vids = [(k, i, t) for k, i, t in rows if k == "video"]
    if len(mains) != n_main or len(dets) != n_detail or len(vids) != n_video:
        return None
    mains.sort(key=lambda x: x[1])
    dets.sort(key=lambda x: x[1])
    vids.sort(key=lambda x: x[1])
    if [i for _, i, _ in mains] != list(range(1, n_main + 1)):
        return None
    if [i for _, i, _ in dets] != list(range(1, n_detail + 1)):
        return None
    if [i for _, i, _ in vids] != list(range(1, n_video + 1)):
        return None
    return mains + dets + vids


def _extract_rows_from_scheme_list(
    items: Any, *, kind: str
) -> Optional[list[tuple[str, int, str]]]:
    if not isinstance(items, list):
        return None
    rows: list[tuple[str, int, str]] = []
    for it in items:
        if not isinstance(it, dict):
            return None
        try:
            idx = int(it.get("方案编号"))
        except (TypeError, ValueError):
            return None

        positive = str(it.get("wanx正向提示词") or "").strip()
        if kind == "detail":
            detail_fields = [
                "创意主题",
                "场景描述",
                "使用情境",
                "情感诉求",
                "视觉叙事",
                "光影氛围",
                "色调氛围",
                "构图细节",
            ]
            extra = [str(it.get(k) or "").strip() for k in detail_fields]
        else:
            main_fields = [
                "创意主题",
                "背景风格",
                "核心视觉元素",
                "色彩策略",
                "光影策略",
                "构图逻辑",
            ]
            extra = [str(it.get(k) or "").strip() for k in main_fields]
        extra_text = " ".join(x for x in extra if x)
        text = " ".join(x for x in (positive, extra_text) if x).strip()
        if not text:
            return None
        rows.append((kind, idx, text))
    rows.sort(key=lambda x: x[1])
    return rows


def _parse_slot_plan_json(
    raw: str, n_main: int, n_detail: int, n_video: int = 0
) -> Optional[list[tuple[str, int, str]]]:
    obj = _extract_json_from_text(raw)
    if not isinstance(obj, dict):
        return None

    out: list[tuple[str, int, str]] = []
    specs = (
        ("main", n_main, "主图背景创意方案"),
        ("detail", n_detail, "详情页背景创意方案"),
        ("video", n_video, "视频创意方案"),
    )
    for kind, count, key in specs:
        if count <= 0:
            continue
        rows = _extract_rows_from_scheme_list(obj.get(key), kind=kind)
        if rows is None or len(rows) != count:
            return None
        out.extend(rows)

    for kind, count, _ in specs:
        if count > 0:
            idxs = sorted(i for k, i, _ in out if k == kind)
            if idxs != list(range(1, count + 1)):
                return None
    return out


def _fallback_slot_prompts(
    product_name: str, n_main: int, n_detail: int, n_video: int = 0
) -> list[tuple[str, int, str]]:
    out: list[tuple[str, int, str]] = []
    main_defaults = [
        f"{product_name} 首图冲击构图，核心卖点前置，背景干净有质感，中心构图，商业质感高清。",
        f"{product_name} 45度侧视场景图，生活化道具点缀，柔和自然光，层次分明，细节清晰。",
        f"{product_name} 功能或赠品展示图，主体与配件整齐陈列，背景简洁，画面锐利，重点突出。",
        f"{product_name} 包装与品质感展示，极简高端背景，柔和投影，材质细节明确，提升信任感。",
        f"{product_name} 纯白底标准图，白底无阴影，主体居中，边缘清晰，仅保留商品主体。",
    ]
    for i in range(1, n_main + 1):
        out.append(("main", i, main_defaults[(i - 1) % len(main_defaults)]))
    detail_defaults = [
        f"{product_name} 详情首屏海报场景，主体居中，氛围光塑形，画面通透，质感真实。",
        f"{product_name} 详情痛点转卖点场景，形成前后对比，背景简洁，主体突出，便于表达卖点。",
        f"{product_name} 材质工艺微距特写，纹理细节清晰，局部高光干净，突出做工品质。",
        f"{product_name} 参数规格展示场景，信息层次清晰，排布理性，视觉秩序明确。",
        f"{product_name} 品牌背书与服务保障场景，专业可信，整洁留白，增强购买信心。",
    ]
    for j in range(1, n_detail + 1):
        out.append(("detail", j, detail_defaults[(j - 1) % len(detail_defaults)]))
    video_defaults = [
        f"{product_name} 电商短视频，缓慢推进镜头展示商品全貌，柔和灯光，主体居中，质感清晰。",
        f"{product_name} 环绕运镜展示商品细节，轻柔光影变化，节奏舒缓，适合详情页视频。",
        f"{product_name} 场景化使用镜头，从环境拉近到商品特写，氛围自然，商业质感。",
        f"{product_name} 卖点特写短视频，微距缓慢平移，突出材质与工艺，背景干净。",
    ]
    for k in range(1, n_video + 1):
        out.append(("video", k, video_defaults[(k - 1) % len(video_defaults)]))
    return out
