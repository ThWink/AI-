from __future__ import annotations

import unittest

from pdd_cs_assistant.message_parser import extract_latest_customer_message
from pdd_cs_assistant.ocr_engine import OCRLine


def make_line(text: str, left: float, top: float, right: float, bottom: float) -> OCRLine:
    return OCRLine(
        text=text,
        score=0.99,
        box=[
            [left, top],
            [right, top],
            [right, bottom],
            [left, bottom],
        ],
    )


class MessageParserTests(unittest.TestCase):
    def test_extract_latest_customer_message_prefers_context_over_latest_region(self) -> None:
        latest_lines = [
            make_line("old_region_msg", 0, 0, 120, 30),
        ]
        context_lines = [
            make_line("older_context_msg", 100, 220, 260, 250),
            make_line("merchant_side_msg", 900, 260, 1080, 290),
            make_line("new_context_msg", 100, 360, 260, 390),
        ]

        latest = extract_latest_customer_message(latest_lines, context_lines)

        self.assertEqual(latest, "new_context_msg")

    def test_extract_latest_customer_message_prefers_left_side_context(self) -> None:
        context_lines = [
            make_line("ship_by_which_carrier", 100, 100, 280, 130),
            make_line("merchant_reply", 900, 140, 1030, 170),
            make_line("how_to_cook", 110, 220, 250, 250),
            make_line("merchant_reply_2", 910, 260, 1050, 290),
        ]

        latest = extract_latest_customer_message([], context_lines)

        self.assertEqual(latest, "how_to_cook")

    def test_extract_latest_customer_message_joins_multiline_customer_bubble(self) -> None:
        context_lines = [
            make_line("this_product", 110, 220, 260, 250),
            make_line("how_to_cook", 110, 255, 250, 285),
            make_line("merchant_reply", 910, 320, 1050, 350),
        ]

        latest = extract_latest_customer_message([], context_lines)

        self.assertEqual(latest, "this_product how_to_cook")


if __name__ == "__main__":
    unittest.main()
