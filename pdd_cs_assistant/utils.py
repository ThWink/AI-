from __future__ import annotations

import ctypes
import platform
from datetime import datetime
from typing import Optional


PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008
TOKEN_ELEVATION_CLASS = 20


class TOKEN_ELEVATION(ctypes.Structure):
    _fields_ = [("TokenIsElevated", ctypes.c_ulong)]


def enable_dpi_awareness() -> None:
    if platform.system() != "Windows":
        return

    user32 = ctypes.windll.user32
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass

    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


def timestamp_slug() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def is_windows() -> bool:
    return platform.system() == "Windows"


def is_current_process_elevated() -> Optional[bool]:
    if not is_windows():
        return None
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return is_process_elevated(None)


def is_process_elevated(pid: int | None) -> Optional[bool]:
    if not is_windows():
        return None

    kernel32 = ctypes.windll.kernel32
    advapi32 = ctypes.windll.advapi32

    process_handle = None
    token_handle = ctypes.c_void_p()
    try:
        if pid is None:
            process_handle = kernel32.GetCurrentProcess()
        else:
            process_handle = kernel32.OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION,
                False,
                pid,
            )
            if not process_handle:
                return None

        if not advapi32.OpenProcessToken(
            process_handle,
            TOKEN_QUERY,
            ctypes.byref(token_handle),
        ):
            return None

        token_info = TOKEN_ELEVATION()
        size = ctypes.c_ulong(ctypes.sizeof(token_info))
        if not advapi32.GetTokenInformation(
            token_handle,
            TOKEN_ELEVATION_CLASS,
            ctypes.byref(token_info),
            ctypes.sizeof(token_info),
            ctypes.byref(size),
        ):
            return None

        return bool(token_info.TokenIsElevated)
    finally:
        if token_handle:
            kernel32.CloseHandle(token_handle)
        if pid is not None and process_handle:
            kernel32.CloseHandle(process_handle)


def get_foreground_window_info() -> dict[str, int | str | bool | None]:
    info: dict[str, int | str | bool | None] = {
        "hwnd": None,
        "pid": None,
        "title": None,
        "elevated": None,
    }
    if not is_windows():
        return info

    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return info

    title_buffer = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, title_buffer, len(title_buffer))

    pid = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))

    info["hwnd"] = int(hwnd)
    info["pid"] = int(pid.value)
    info["title"] = title_buffer.value
    info["elevated"] = is_process_elevated(int(pid.value)) if pid.value else None
    return info
