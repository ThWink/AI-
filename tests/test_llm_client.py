from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from pdd_cs_assistant.config import ModelConfig, PromptConfig
from pdd_cs_assistant.llm_client import OpenAICompatibleClient
from pdd_cs_assistant.llm_client import (
    JSON_PARSE_FALLBACK_REASON,
    _extract_model_content,
    _coerce_message_content,
    _parse_reply,
    _trim_error_text,
)


class LLMClientTests(unittest.TestCase):
    def test_parse_reply_from_json(self) -> None:
        result = _parse_reply(
            '{"reply":"您好，可以煮汤粉或炒粉哦。","need_human":false,"reason":"命中知识库","used_sources":["food_faq_draft.md#1"]}',
            "这边需要帮您转人工进一步核实，请您稍等一下。",
        )

        self.assertEqual(result.reply, "您好，可以煮汤粉或炒粉哦。")
        self.assertFalse(result.need_human)
        self.assertEqual(result.used_sources, ["food_faq_draft.md#1"])

    def test_parse_reply_falls_back_for_plain_text(self) -> None:
        result = _parse_reply(
            "这边需要转人工进一步核实，请您稍等一下。",
            "这边需要帮您转人工进一步核实，请您稍等一下。",
        )

        self.assertTrue(result.need_human)
        self.assertIn("转人工", result.reply)

    def test_coerce_message_content_supports_segment_list(self) -> None:
        content = _coerce_message_content(
            [
                {"type": "text", "text": "第一段"},
                {"type": "text", "text": "第二段"},
            ]
        )

        self.assertEqual(content, "第一段\n第二段")

    def test_trim_error_text_limits_length(self) -> None:
        text = _trim_error_text("x" * 400, limit=30)

        self.assertEqual(len(text), 30)
        self.assertTrue(text.endswith("..."))

    def test_extract_model_content_supports_multiple_fields(self) -> None:
        payload = {
            "choices": [
                {
                    "message": {
                        "content": "",
                        "text": "",
                        "reasoning_content": "",
                    },
                    "text": "fallback from choice text",
                }
            ]
        }

        self.assertEqual(_extract_model_content(payload), "fallback from choice text")

    def test_generate_requests_json_object_response_format(self) -> None:
        client = OpenAICompatibleClient(
            ModelConfig(
                base_url="https://open.bigmodel.cn/api/paas/v4",
                model="glm-4.5-air",
                api_key="test-key",
            ),
            PromptConfig(fallback_reply="转人工"),
        )
        response = MagicMock()
        response.json.return_value = {
            "choices": [
                {
                    "message": {
                        "content": '{"reply":"您好","need_human":false,"reason":"ok","used_sources":[]}'
                    }
                }
            ]
        }
        response.raise_for_status.return_value = None

        with patch("pdd_cs_assistant.llm_client.httpx.post", return_value=response) as post:
            result = client.generate([{"role": "user", "content": "怎么吃"}])

        self.assertEqual(result.reply, "您好")
        self.assertEqual(
            post.call_args.kwargs["json"]["response_format"],
            {"type": "json_object"},
        )

    def test_generate_retries_when_first_output_not_json(self) -> None:
        client = OpenAICompatibleClient(
            ModelConfig(
                base_url="https://open.bigmodel.cn/api/paas/v4",
                model="glm-4.5-air",
                api_key="test-key",
            ),
            PromptConfig(fallback_reply="转人工"),
        )

        first = MagicMock()
        first.raise_for_status.return_value = None
        first.json.return_value = {"choices": [{"message": {"content": ""}}]}

        second = MagicMock()
        second.raise_for_status.return_value = None
        second.json.return_value = {
            "choices": [
                {
                    "message": {
                        "content": (
                            '{"reply":"您好","need_human":false,'
                            '"reason":"ok","used_sources":[]}'
                        )
                    }
                }
            ]
        }

        with patch(
            "pdd_cs_assistant.llm_client.httpx.post",
            side_effect=[first, second],
        ) as post:
            result = client.generate([{"role": "user", "content": "配料表"}])

        self.assertEqual(result.reply, "您好")
        self.assertEqual(result.reason, "ok")
        self.assertEqual(post.call_count, 2)

    def test_parse_reply_plain_text_uses_fallback_reason(self) -> None:
        result = _parse_reply("plain text response", "转人工")
        self.assertEqual(result.reason, JSON_PARSE_FALLBACK_REASON)


if __name__ == "__main__":
    unittest.main()
