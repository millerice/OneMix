"""提示词规划路由（批量槽位规划 / 单槽位重构）。"""

from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.deps import resolve_api_key
from app.providers.dashscope_provider import DashScopeProvider
from app.ref_paths import default_ref_white_index
from app.runtime import get_provider, run_blocking, temp_image_uploads
from app.schemas import PlanSingleBody, PlanSlotsBody, PlanSlotsRow

router = APIRouter(prefix="/plan", tags=["plan"])


@router.post("/slots")
async def api_plan_slots(
    api_key: Annotated[str, Depends(resolve_api_key)],
    provider: Annotated[DashScopeProvider, Depends(get_provider)],
    plan: str = Form(...),
    whites: list[UploadFile] = File(default=[]),
) -> dict[str, object]:
    try:
        body = PlanSlotsBody.model_validate(json.loads(plan))
    except (json.JSONDecodeError, ValueError) as e:
        raise HTTPException(400, f"plan 字段 JSON 无效: {e}") from e

    async with temp_image_uploads(
        whites,
        max_bytes=40 * 1024 * 1024,
        too_large_msg="单张白底图过大",
        skip_empty=True,
    ) as tmp_paths:
        if not tmp_paths:
            raise HTTPException(400, "请至少上传一张白底参考图，以便结合参考图生成提示词")
        n_whites = max(1, len(tmp_paths))
        rows_raw = await run_blocking(
            lambda: provider.plan_background_prompts_for_slots(
                api_key=api_key,
                product_name=body.product_name,
                product_desc=body.product_desc,
                competitor_summary=body.competitor_summary,
                n_main=body.n_main,
                n_detail=body.n_detail,
                n_video=body.n_video,
                strategy=body.strategy,
                custom_template=body.custom_template,
                user_requirements=body.user_requirements,
                ref_image_paths=tmp_paths,
            )
        )

    rows = [
        PlanSlotsRow(
            list_index=li,
            kind=kind,
            index=idx,
            prompt=prompt,
            ref_white_index=default_ref_white_index(n_whites, kind, int(idx)),
        )
        for li, (kind, idx, prompt) in enumerate(rows_raw)
    ]
    return {"slots": [r.model_dump() for r in rows]}


@router.post("/single")
async def api_plan_single(
    api_key: Annotated[str, Depends(resolve_api_key)],
    provider: Annotated[DashScopeProvider, Depends(get_provider)],
    plan: str = Form(...),
    whites: list[UploadFile] = File(default=[]),
) -> dict[str, str]:
    try:
        body = PlanSingleBody.model_validate(json.loads(plan))
    except (json.JSONDecodeError, ValueError) as e:
        raise HTTPException(400, f"plan 字段 JSON 无效: {e}") from e

    async with temp_image_uploads(
        whites,
        max_bytes=40 * 1024 * 1024,
        too_large_msg="单张白底图过大",
        skip_empty=True,
    ) as tmp_paths:
        if not tmp_paths:
            raise HTTPException(400, "请至少上传一张白底参考图，以便结合参考图重构提示词")
        text = await run_blocking(
            lambda: provider.plan_single_slot_prompt(
                api_key=api_key,
                product_name=body.product_name,
                product_desc=body.product_desc,
                competitor_summary=body.competitor_summary,
                kind=body.kind,
                index=body.index,
                strategy=body.strategy,
                old_prompt=body.old_prompt,
                ref_image_paths=tmp_paths,
                primary_ref_index=body.ref_white_index,
            )
        )

    return {"prompt": text}
