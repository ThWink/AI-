from __future__ import annotations

import unittest
from unittest.mock import patch

from pdd_cs_assistant.automator import _ensure_input_injection_allowed


class AutomatorTests(unittest.TestCase):
    def test_rejects_paste_into_elevated_foreground_window(self) -> None:
        with (
            patch(
                "pdd_cs_assistant.automator.is_current_process_elevated",
                return_value=False,
            ),
            patch(
                "pdd_cs_assistant.automator.get_foreground_window_info",
                return_value={
                    "title": "拼多多工作台",
                    "elevated": True,
                },
            ),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                _ensure_input_injection_allowed()

        self.assertIn("自动粘贴失败", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
