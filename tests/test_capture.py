from __future__ import annotations

import unittest
from unittest.mock import patch

from PIL import Image

from pdd_cs_assistant.capture import (
    CaptureBlackFrameError,
    ScreenCapture,
    _looks_like_black_frame,
)
from pdd_cs_assistant.config import Rect


class CaptureTests(unittest.TestCase):
    def test_detects_black_frame(self) -> None:
        image = Image.new("RGB", (20, 20), color=(0, 0, 0))

        self.assertTrue(_looks_like_black_frame(image))

    def test_non_black_frame_is_not_flagged(self) -> None:
        image = Image.new("RGB", (20, 20), color=(255, 255, 255))

        self.assertFalse(_looks_like_black_frame(image))

    def test_raises_with_elevation_hint_when_all_backends_black(self) -> None:
        black = Image.new("RGB", (20, 20), color=(0, 0, 0))
        capture = ScreenCapture()

        with (
            patch.object(capture, "_grab_with_mss", return_value=black),
            patch.object(capture, "_grab_with_image_grab", return_value=black),
            patch.object(capture, "_grab_with_pyautogui", return_value=black),
            patch(
                "pdd_cs_assistant.capture.is_current_process_elevated",
                return_value=False,
            ),
            patch(
                "pdd_cs_assistant.capture.get_foreground_window_info",
                return_value={
                    "hwnd": 1,
                    "pid": 2,
                    "title": "PddWorkbench",
                    "elevated": True,
                },
            ),
        ):
            with self.assertRaises(CaptureBlackFrameError) as ctx:
                capture.grab(Rect(left=0, top=0, width=20, height=20))

        self.assertIn("权限不一致", str(ctx.exception))

    def test_uses_first_non_black_backend(self) -> None:
        black = Image.new("RGB", (20, 20), color=(0, 0, 0))
        white = Image.new("RGB", (20, 20), color=(255, 255, 255))
        capture = ScreenCapture()

        with (
            patch.object(capture, "_grab_with_mss", return_value=black),
            patch.object(capture, "_grab_with_image_grab", return_value=white),
            patch.object(capture, "_grab_with_pyautogui", return_value=None),
            patch(
                "pdd_cs_assistant.capture.is_current_process_elevated",
                return_value=False,
            ),
            patch(
                "pdd_cs_assistant.capture.get_foreground_window_info",
                return_value={
                    "hwnd": 1,
                    "pid": 2,
                    "title": "PddWorkbench",
                    "elevated": True,
                },
            ),
        ):
            result = capture.grab(Rect(left=0, top=0, width=20, height=20))

        self.assertFalse(_looks_like_black_frame(result))


if __name__ == "__main__":
    unittest.main()
