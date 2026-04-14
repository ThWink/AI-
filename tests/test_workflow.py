from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pdd_cs_assistant.config import (
    AppConfig,
    AutomationConfig,
    CaptureConfig,
    ModelConfig,
    OCRConfig,
    PromptConfig,
    RAGConfig,
    Rect,
)
from pdd_cs_assistant.ocr_engine import OCRLine
from pdd_cs_assistant.workflow import (
    CustomerServiceAssistant,
    _pick_recent_short_customer_message,
    _should_override_with_recent_short_message,
    _should_use_clarification_reply,
)


class WorkflowTests(unittest.TestCase):
    def test_rejects_unexpected_foreground_window(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            knowledge_dir = base / "knowledge_base"
            knowledge_dir.mkdir()
            (knowledge_dir / "sample.md").write_text("sample", encoding="utf-8")

            config = AppConfig(
                capture=CaptureConfig(
                    latest_customer_region=Rect(0, 0, 10, 10),
                    chat_context_region=Rect(0, 0, 10, 10),
                    expected_foreground_titles=["拼多多工作台", "PddWorkbench"],
                ),
                ocr=OCRConfig(),
                rag=RAGConfig(knowledge_dir=knowledge_dir),
                model=ModelConfig(base_url="https://example.com", model="glm-test"),
                automation=AutomationConfig(),
                prompt=PromptConfig(),
                artifacts_dir=base / "runs",
                config_path=base / "config.local.yaml",
            )

            assistant = CustomerServiceAssistant(config)
            with patch(
                "pdd_cs_assistant.workflow.get_foreground_window_info",
                return_value={"title": "Visual Studio Code"},
            ):
                with self.assertRaises(RuntimeError) as ctx:
                    assistant._ensure_expected_foreground_window()

        self.assertIn("当前前台窗口不是预期的拼多多工作台", str(ctx.exception))

    def test_pick_recent_short_customer_message_prefers_bottom_short_bubble(self) -> None:
        lines = [
            OCRLine(
                text="1",
                score=0.99,
                box=[[123, 106], [135, 106], [135, 122], [123, 122]],
            ),
            OCRLine(
                text="O",
                score=0.99,
                box=[[25, 331], [90, 331], [90, 394], [25, 394]],
            ),
            OCRLine(
                text="闻米香赣兴米粉",
                score=0.99,
                box=[[343, 326], [516, 247], [531, 281], [358, 359]],
            ),
            OCRLine(
                text="1",
                score=0.99,
                box=[[123, 356], [134, 356], [134, 371], [123, 371]],
            ),
        ]

        latest = _pick_recent_short_customer_message(lines)

        self.assertEqual(latest, "1")

    def test_recent_short_override_does_not_replace_longer_new_message(self) -> None:
        self.assertFalse(
            _should_override_with_recent_short_message(
                base_message="发什么快递",
                recent_short_message="1",
            )
        )

    def test_recent_short_override_replaces_short_or_empty_message(self) -> None:
        self.assertTrue(
            _should_override_with_recent_short_message(
                base_message="你好",
                recent_short_message="1",
            )
        )
        self.assertTrue(
            _should_override_with_recent_short_message(
                base_message="",
                recent_short_message="1",
            )
        )

    def test_should_use_clarification_reply_for_low_information_message(self) -> None:
        self.assertTrue(_should_use_clarification_reply("1"))
        self.assertTrue(_should_use_clarification_reply("你好"))
        self.assertFalse(_should_use_clarification_reply("怎么吃"))


if __name__ == "__main__":
    unittest.main()
