from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import mss
from PIL import Image, ImageGrab

from .config import Rect
from .utils import (
    enable_dpi_awareness,
    get_foreground_window_info,
    is_current_process_elevated,
)


@dataclass(slots=True)
class CaptureAttempt:
    backend: str
    success: bool
    black_frame: bool
    error: str | None = None


@dataclass(slots=True)
class CaptureDiagnostics:
    rect: dict[str, int]
    attempts: list[CaptureAttempt]
    current_process_elevated: bool | None
    foreground_window: dict[str, int | str | bool | None]

    def to_dict(self) -> dict[str, object]:
        return {
            "rect": self.rect,
            "attempts": [asdict(item) for item in self.attempts],
            "current_process_elevated": self.current_process_elevated,
            "foreground_window": self.foreground_window,
        }


class CaptureBlackFrameError(RuntimeError):
    def __init__(self, diagnostics: CaptureDiagnostics) -> None:
        self.diagnostics = diagnostics
        super().__init__(self._build_message())

    def _build_message(self) -> str:
        fg = self.diagnostics.foreground_window
        current_elevated = self.diagnostics.current_process_elevated
        fg_elevated = fg.get("elevated")

        backend_summary = ", ".join(
            f"{item.backend}:{'black' if item.black_frame else 'error'}"
            for item in self.diagnostics.attempts
        )
        lines = [
            "截图失败：所有截图后端都返回纯黑图或不可用。",
            f"尝试结果: {backend_summary}",
        ]

        if current_elevated is False and fg_elevated is True:
            title = fg.get("title") or "<unknown>"
            lines.extend(
                [
                    "检测到权限不一致：当前 Python/终端不是管理员，但前台窗口是管理员权限。",
                    f"前台窗口: {title}",
                    "这通常会触发 Windows UIPI，导致截图结果是黑图。",
                    "处理方式：请用管理员权限启动终端/VS Code/Python，再重新执行命令。",
                ]
            )
        else:
            lines.extend(
                [
                    "没有明确检测到管理员权限不一致。",
                    "请确认拼多多工作台在最前台、截图区域坐标准确、且没有被其他窗口遮挡。",
                ]
            )

        return "\n".join(lines)


class ScreenCapture:
    def __init__(self) -> None:
        enable_dpi_awareness()
        self.last_diagnostics: CaptureDiagnostics | None = None

    def grab(self, rect: Rect) -> Image.Image:
        attempts: list[CaptureAttempt] = []
        for backend_name, getter in (
            ("mss", self._grab_with_mss),
            ("image_grab", self._grab_with_image_grab),
            ("pyautogui", self._grab_with_pyautogui),
        ):
            try:
                image = getter(rect)
            except Exception as exc:
                attempts.append(
                    CaptureAttempt(
                        backend=backend_name,
                        success=False,
                        black_frame=False,
                        error=str(exc),
                    )
                )
                continue

            if image is None:
                attempts.append(
                    CaptureAttempt(
                        backend=backend_name,
                        success=False,
                        black_frame=False,
                        error="backend returned no image",
                    )
                )
                continue

            is_black = _looks_like_black_frame(image)
            attempts.append(
                CaptureAttempt(
                    backend=backend_name,
                    success=True,
                    black_frame=is_black,
                )
            )
            if not is_black:
                self.last_diagnostics = CaptureDiagnostics(
                    rect=rect.as_monitor(),
                    attempts=attempts,
                    current_process_elevated=is_current_process_elevated(),
                    foreground_window=get_foreground_window_info(),
                )
                return image

        diagnostics = CaptureDiagnostics(
            rect=rect.as_monitor(),
            attempts=attempts,
            current_process_elevated=is_current_process_elevated(),
            foreground_window=get_foreground_window_info(),
        )
        self.last_diagnostics = diagnostics
        raise CaptureBlackFrameError(diagnostics)

    def _grab_with_mss(self, rect: Rect) -> Image.Image:
        with mss.mss() as sct:
            shot = sct.grab(rect.as_monitor())
        return Image.frombytes("RGB", shot.size, shot.rgb)

    def _grab_with_image_grab(self, rect: Rect) -> Image.Image:
        bbox = (
            rect.left,
            rect.top,
            rect.left + rect.width,
            rect.top + rect.height,
        )
        try:
            return ImageGrab.grab(bbox=bbox, all_screens=True).convert("RGB")
        except OSError:
            return None

    def _grab_with_pyautogui(self, rect: Rect) -> Image.Image:
        try:
            import pyautogui

            image = pyautogui.screenshot(
                region=(rect.left, rect.top, rect.width, rect.height)
            )
            return image.convert("RGB")
        except Exception:
            return None


def save_image(image: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)


def save_capture_diagnostics(diagnostics: CaptureDiagnostics, path: Path) -> None:
    import json

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(diagnostics.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _looks_like_black_frame(image: Image.Image) -> bool:
    extrema = image.convert("RGB").getextrema()
    return all(channel_max <= 2 for _, channel_max in extrema)
