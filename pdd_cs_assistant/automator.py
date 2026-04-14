from __future__ import annotations

import time

from .config import AutomationConfig, CaptureConfig, Point
from .utils import get_foreground_window_info, is_current_process_elevated


def paste_reply(
    reply: str,
    automation: AutomationConfig,
    capture: CaptureConfig,
) -> None:
    _ensure_input_injection_allowed()

    import pyautogui
    import pyperclip

    point = automation.input_click_point or _point_from_input_region(capture)
    if point is None:
        raise ValueError("没有可用的输入框点击坐标。请配置 automation.input_click_point。")

    pyautogui.FAILSAFE = True
    pyperclip.copy(reply)
    pyautogui.click(point.x, point.y)
    time.sleep(0.15)

    if automation.replace_existing_text:
        pyautogui.hotkey("ctrl", "a")
        time.sleep(0.05)

    pyautogui.hotkey("ctrl", "v")
    time.sleep(0.05)

    if automation.send_after_paste:
        pyautogui.press("enter")


def _point_from_input_region(capture: CaptureConfig) -> Point | None:
    if capture.input_region is None:
        return None
    return capture.input_region.center


def _ensure_input_injection_allowed() -> None:
    current_elevated = is_current_process_elevated()
    foreground = get_foreground_window_info()
    foreground_elevated = foreground.get("elevated")
    foreground_title = str(foreground.get("title") or "<unknown>")

    if current_elevated is False and foreground_elevated is True:
        raise RuntimeError(
            "自动粘贴失败：当前 Python/终端不是管理员权限，但前台窗口是管理员权限。\n"
            f"当前前台窗口: {foreground_title}\n"
            "Windows UIPI 会阻止低权限进程向高权限窗口注入点击和键盘输入。\n"
            "请用管理员权限启动终端/VS Code/Python 后再重试自动粘贴。"
        )
