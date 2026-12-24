"""P2 核心纯函数单元测试：提示词解析、JSON 提取、尺寸映射、策略识别与参考图下标。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import ref_paths
from app.schemas import SlotJobIn
from onemix.services import dashscope_svc


class TestSlotPlanParsing(unittest.TestCase):
    def test_parse_lines_tab_and_pipe(self) -> None:
        raw = "\n".join(
            [
                "# comment",
                "MAIN\t2\t第二张主图提示词",
                "MAIN | 1 | 第一张主图 | 带竖线",
                "DETAIL\t1\t详情图提示词",
                "VIDEO|1|视频提示词",
                "INVALID_LINE",
            ]
        )
        rows = dashscope_svc._parse_slot_plan_lines(raw, n_main=2, n_detail=1, n_video=1)
        self.assertEqual(
            rows,
            [
                ("main", 1, "第一张主图 | 带竖线"),
                ("main", 2, "第二张主图提示词"),
                ("detail", 1, "详情图提示词"),
                ("video", 1, "视频提示词"),
            ],
        )

    def test_parse_lines_rejects_missing_or_gap_index(self) -> None:
        self.assertIsNone(dashscope_svc._parse_slot_plan_lines("MAIN\t1\ta", 2, 0))
        self.assertIsNone(dashscope_svc._parse_slot_plan_lines("MAIN\t1\ta\nMAIN\t3\tb", 2, 0))
        self.assertIsNone(dashscope_svc._parse_slot_plan_lines("MAIN\t1\t   ", 1, 0))

    def test_extract_json_from_text_variants(self) -> None:
        self.assertEqual(dashscope_svc._extract_json_from_text('{"a": 1}'), {"a": 1})
        fenced = "说明文字\n```json\n{\"b\": [1, 2]}\n```\n尾注"
        self.assertEqual(dashscope_svc._extract_json_from_text(fenced), {"b": [1, 2]})
        noisy = '前缀 {"ok": true} 后缀'
        self.assertEqual(dashscope_svc._extract_json_from_text(noisy), {"ok": True})
        self.assertIsNone(dashscope_svc._extract_json_from_text("no json here"))

    def test_parse_slot_plan_json(self) -> None:
        payload = {
            "主图背景创意方案": [
                {"方案编号": 2, "wanx正向提示词": "暖光木桌", "创意主题": "居家"},
                {"方案编号": 1, "wanx正向提示词": "极简棚拍", "背景风格": "浅灰"},
            ],
            "详情页背景创意方案": [
                {"方案编号": 1, "wanx正向提示词": "细节特写", "光影氛围": "柔和"},
            ],
        }
        rows = dashscope_svc._parse_slot_plan_json(
            f"```json\n{json.dumps(payload, ensure_ascii=False)}\n```",
            n_main=2,
            n_detail=1,
        )
        self.assertIsNotNone(rows)
        assert rows is not None
        self.assertEqual([(k, i) for k, i, _ in rows], [("main", 1), ("main", 2), ("detail", 1)])
        self.assertIn("极简棚拍", rows[0][2])
        self.assertIn("浅灰", rows[0][2])
        self.assertIn("细节特写", rows[2][2])


class TestSizeAndStrategyHelpers(unittest.TestCase):
    def test_format_model_size_separators(self) -> None:
        doubao = dashscope_svc.format_model_size(
            strategy="doubao_seedream_5_lite", resolution="2K", aspect_ratio="1:1"
        )
        self.assertIn("x", doubao)
        self.assertEqual(doubao, "2048x2048")

        qwen = dashscope_svc.format_model_size(
            strategy="qwen_image_2_0_pro", resolution="rec", aspect_ratio="1:1"
        )
        self.assertIn("*", qwen)

    def test_unknown_resolution_falls_back_to_default(self) -> None:
        w, h = dashscope_svc.resolve_pixel_wh("doubao_seedream_5_lite", "99K", "1:1")
        self.assertEqual((w, h), (2048, 2048))

    def test_strategy_predicates(self) -> None:
        self.assertTrue(dashscope_svc.is_doubao_strategy("doubao_seedream_5_lite"))
        self.assertTrue(dashscope_svc.strategy_requires_ark("doubao_seedream_5_lite"))
        self.assertTrue(dashscope_svc.is_seedance_strategy("doubao_seedance_2_mini"))
        self.assertTrue(dashscope_svc.strategy_requires_ark("doubao_seedance_2_mini"))
        self.assertTrue(dashscope_svc.is_qwen_image_strategy("qwen_image_2_0_pro"))
        self.assertTrue(dashscope_svc.strategy_requires_dashscope_for_gen("qwen_image_2_0_pro"))
        self.assertFalse(dashscope_svc.strategy_requires_ark("background_v2"))

    def test_fallback_slot_prompts_counts(self) -> None:
        rows = dashscope_svc._fallback_slot_prompts("蓝牙耳机", n_main=2, n_detail=3, n_video=1)
        self.assertEqual(len(rows), 6)
        self.assertEqual(sum(1 for k, _, _ in rows if k == "main"), 2)
        self.assertEqual(sum(1 for k, _, _ in rows if k == "detail"), 3)
        self.assertEqual(sum(1 for k, _, _ in rows if k == "video"), 1)


class TestRefPaths(unittest.TestCase):
    def test_default_ref_white_index_wraps(self) -> None:
        self.assertEqual(ref_paths.default_ref_white_index(0, "main", 1), 0)
        self.assertEqual(ref_paths.default_ref_white_index(3, "main", 1), 0)
        self.assertEqual(ref_paths.default_ref_white_index(3, "main", 4), 0)
        self.assertEqual(ref_paths.default_ref_white_index(3, "detail", 5), 1)

    def test_materialize_slot_jobs_wraps_ref_index(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            w0 = Path(td) / "w0.png"
            w1 = Path(td) / "w1.png"
            w0.write_bytes(b"0")
            w1.write_bytes(b"1")
            jobs = [
                SlotJobIn(list_index=0, kind="main", index=1, prompt="a", ref_white_index=3),
                SlotJobIn(list_index=1, kind="detail", index=2, prompt="b"),
            ]
            out = ref_paths.materialize_slot_jobs(jobs, [w0, w1])
            self.assertEqual(out[0]["ref_image_path"], str(w1.resolve()))
            self.assertEqual(out[1]["ref_image_path"], str(w1.resolve()))

    def test_vl_default_uses_live_qwen3_model(self) -> None:
        from onemix.services.strategies import PLANNER_VL_MODEL, VL_MODEL_DEFAULT

        self.assertEqual(VL_MODEL_DEFAULT, "qwen3-vl-plus")
        self.assertEqual(PLANNER_VL_MODEL, VL_MODEL_DEFAULT)
        self.assertNotEqual(VL_MODEL_DEFAULT, "qwen-vl-plus")

    def test_seedream_watermark_defaults_off(self) -> None:
        import inspect

        sig = inspect.signature(dashscope_svc.doubao_seedream_generate_first_url)
        self.assertIs(sig.parameters["watermark"].default, False)

    def test_closed_seedream_models_remap_to_live_endpoints(self) -> None:
        self.assertEqual(
            dashscope_svc.resolve_doubao_model("doubao_seedream_5_lite"),
            "doubao-seedream-5-0-pro-260628",
        )
        self.assertEqual(
            dashscope_svc.resolve_doubao_model("doubao_seedream_5_pro"),
            "doubao-seedream-5-0-pro-260628",
        )
        self.assertEqual(
            dashscope_svc.resolve_doubao_model("doubao_seedream_4_5"),
            "doubao-seedream-5-0-pro-260628",
        )
        self.assertEqual(
            dashscope_svc.resolve_doubao_model("doubao_seedream_4_0"),
            "doubao-seedream-4-0-20260415",
        )
        self.assertEqual(
            dashscope_svc.resolve_doubao_model("ark:doubao-seedream-5-0-260128"),
            "doubao-seedream-5-0-pro-260628",
        )
        self.assertEqual(
            dashscope_svc.resolve_doubao_model("unknown"),
            "doubao-seedream-5-0-pro-260628",
        )

    def test_seedream_pro_detail_keeps_portrait_size(self) -> None:
        self.assertEqual(
            dashscope_svc.format_model_size(
                strategy="doubao_seedream_5_pro",
                resolution="2K",
                aspect_ratio="9:16",
            ),
            "1584x2816",
        )

    def test_seedream_packaging_preserve_prefixes_reference_prompt(self) -> None:
        from onemix.services.prompt_templates import (
            SEEDREAM_PACKAGING_PRESERVE_PREFIX,
            apply_seedream_packaging_preserve,
        )

        scene = "清晨阳光洒在浅色石板上，猫粮包装袋居中放置。"
        out = apply_seedream_packaging_preserve(scene, has_reference=True)
        self.assertTrue(out.startswith(SEEDREAM_PACKAGING_PRESERVE_PREFIX))
        self.assertTrue(out.endswith(scene))
        self.assertEqual(
            apply_seedream_packaging_preserve(out, has_reference=True),
            out,
        )
        self.assertEqual(
            apply_seedream_packaging_preserve(scene, has_reference=False),
            scene,
        )
        long_scene = "场景" * 1200
        clipped = apply_seedream_packaging_preserve(long_scene, has_reference=True)[:2000]
        self.assertTrue(clipped.startswith(SEEDREAM_PACKAGING_PRESERVE_PREFIX))
        self.assertEqual(len(clipped), 2000)

    def test_count_generation_steps(self) -> None:
        jobs = [
            {"list_index": 0, "export_path": "/tmp/a.jpg"},
            {"list_index": 1, "export_path": None},
            {"list_index": 2, "export_path": None},
        ]
        self.assertEqual(ref_paths.count_generation_steps(jobs, None, skip_done=True), 2)
        self.assertEqual(ref_paths.count_generation_steps(jobs, None, skip_done=False), 3)
        self.assertEqual(ref_paths.count_generation_steps(jobs, {0, 1}, skip_done=True), 1)


if __name__ == "__main__":
    unittest.main()
