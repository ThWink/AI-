from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

TEXT_LIKE_TYPES = {
    "TextControl",
    "EditControl",
    "DocumentControl",
    "ListItemControl",
    "TreeItemControl",
    "DataItemControl",
    "HyperlinkControl",
}


@dataclass
class WindowSummary:
    index: int
    name: str
    class_name: str
    control_type: str
    handle: int
    rect: str


@dataclass
class ControlSnapshot:
    path: str
    depth: int
    control_type: str
    name: str
    class_name: str
    automation_id: str
    handle: int
    rect: str
    text_preview: str


def load_uiautomation() -> Any:
    cache_dir = Path.cwd() / ".tmp" / "comtypes_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    original_temp = os.environ.get("TEMP")
    original_tmp = os.environ.get("TMP")
    os.environ["TEMP"] = str(cache_dir)
    os.environ["TMP"] = str(cache_dir)
    tempfile.tempdir = str(cache_dir)

    had_frozen = hasattr(sys, "frozen")
    original_frozen = getattr(sys, "frozen", None)
    if not had_frozen:
        # Force comtypes to use TEMP instead of APPDATA for generated wrappers.
        sys.frozen = "console_exe"

    try:
        import uiautomation as auto
    except ModuleNotFoundError:
        print(
            "缺少依赖 `uiautomation`。\n"
            "先执行: pip install -r requirements.txt\n"
            "再重新运行本脚本。"
        )
        raise SystemExit(2)
    finally:
        if had_frozen:
            sys.frozen = original_frozen
        elif hasattr(sys, "frozen"):
            delattr(sys, "frozen")

        if original_temp is None:
            os.environ.pop("TEMP", None)
        else:
            os.environ["TEMP"] = original_temp

        if original_tmp is None:
            os.environ.pop("TMP", None)
        else:
            os.environ["TMP"] = original_tmp

        tempfile.tempdir = None
    return auto


def safe_get(callable_obj: Any, default: Any = "") -> Any:
    try:
        return callable_obj()
    except Exception:
        return default


def normalize_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).replace("\r", " ").replace("\n", " ").strip()
    return " ".join(text.split())


def unique_join(values: list[str]) -> str:
    seen: set[str] = set()
    output: list[str] = []
    for value in values:
        cleaned = normalize_text(value)
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            output.append(cleaned)
    return " | ".join(output)


def rect_to_string(control: Any) -> str:
    rect = safe_get(lambda: control.BoundingRectangle, None)
    if not rect:
        return ""

    left = getattr(rect, "left", None)
    top = getattr(rect, "top", None)
    right = getattr(rect, "right", None)
    bottom = getattr(rect, "bottom", None)
    if None not in (left, top, right, bottom):
        return f"{left},{top},{right},{bottom}"
    return normalize_text(rect)


def read_text_preview(control: Any) -> str:
    parts: list[str] = []

    parts.append(safe_get(lambda: control.Name, ""))

    value_text = safe_get(lambda: control.GetValuePattern().Value, "")
    parts.append(value_text)

    legacy_name = safe_get(lambda: control.GetLegacyIAccessiblePattern().Name, "")
    legacy_value = safe_get(lambda: control.GetLegacyIAccessiblePattern().Value, "")
    parts.extend([legacy_name, legacy_value])

    text_pattern = safe_get(lambda: control.GetTextPattern(), None)
    if text_pattern:
        text_value = safe_get(lambda: text_pattern.DocumentRange.GetText(200), "")
        parts.append(text_value)

    return unique_join(parts)


def build_snapshot(control: Any, path: str, depth: int) -> ControlSnapshot:
    return ControlSnapshot(
        path=path,
        depth=depth,
        control_type=normalize_text(safe_get(lambda: control.ControlTypeName, "")),
        name=normalize_text(safe_get(lambda: control.Name, "")),
        class_name=normalize_text(safe_get(lambda: control.ClassName, "")),
        automation_id=normalize_text(safe_get(lambda: control.AutomationId, "")),
        handle=int(safe_get(lambda: control.NativeWindowHandle, 0) or 0),
        rect=rect_to_string(control),
        text_preview=read_text_preview(control),
    )


def is_candidate(snapshot: ControlSnapshot) -> bool:
    if snapshot.control_type in TEXT_LIKE_TYPES and snapshot.text_preview:
        return True
    if snapshot.control_type in {"EditControl", "DocumentControl"}:
        return True
    if len(snapshot.text_preview) >= 8:
        return True
    return False


def list_top_windows(auto: Any) -> list[WindowSummary]:
    root = auto.GetRootControl()
    windows: list[WindowSummary] = []

    for idx, child in enumerate(root.GetChildren()):
        summary = WindowSummary(
            index=idx,
            name=normalize_text(safe_get(lambda: child.Name, "")),
            class_name=normalize_text(safe_get(lambda: child.ClassName, "")),
            control_type=normalize_text(safe_get(lambda: child.ControlTypeName, "")),
            handle=int(safe_get(lambda: child.NativeWindowHandle, 0) or 0),
            rect=rect_to_string(child),
        )
        windows.append(summary)

    return windows


def select_window(windows: list[WindowSummary], keyword: str) -> WindowSummary | None:
    keyword_lower = keyword.lower()
    for window in windows:
        haystack = " ".join(
            [window.name.lower(), window.class_name.lower(), str(window.handle)]
        )
        if keyword_lower in haystack:
            return window
    return None


def resolve_control_by_handle(auto: Any, handle: int) -> Any | None:
    if handle <= 0:
        return None
    return safe_get(lambda: auto.ControlFromHandle(handle), None)


def walk_controls(
    control: Any,
    max_depth: int,
    max_nodes: int,
) -> list[ControlSnapshot]:
    snapshots: list[ControlSnapshot] = []

    def visit(node: Any, depth: int, path: str) -> None:
        if len(snapshots) >= max_nodes:
            return

        snapshot = build_snapshot(node, path, depth)
        snapshots.append(snapshot)

        if depth >= max_depth:
            return

        children = safe_get(lambda: node.GetChildren(), [])
        for child_index, child in enumerate(children):
            child_path = f"{path}.{child_index}"
            visit(child, depth + 1, child_path)
            if len(snapshots) >= max_nodes:
                return

    visit(control, 0, "0")
    return snapshots


def render_text_report(
    window: WindowSummary,
    snapshots: list[ControlSnapshot],
    candidates: list[ControlSnapshot],
) -> str:
    lines = [
        "=== Window Summary ===",
        json.dumps(asdict(window), ensure_ascii=False, indent=2),
        "",
        "=== Candidate Controls ===",
    ]

    if not candidates:
        lines.append("未发现明显可读文本控件或输入控件。")
    else:
        for item in candidates:
            lines.append(
                f"[{item.path}] depth={item.depth} type={item.control_type} "
                f"name={item.name!r} class={item.class_name!r} "
                f"auto_id={item.automation_id!r} handle={item.handle} "
                f"text={item.text_preview!r}"
            )

    lines.extend(["", "=== Full Tree ==="])
    for item in snapshots:
        indent = "  " * item.depth
        lines.append(
            f"{indent}- [{item.path}] {item.control_type} "
            f"name={item.name!r} class={item.class_name!r} "
            f"auto_id={item.automation_id!r} handle={item.handle} "
            f"text={item.text_preview!r}"
        )

    return "\n".join(lines)


def save_report(
    output_dir: Path,
    window: WindowSummary,
    snapshots: list[ControlSnapshot],
    candidates: list[ControlSnapshot],
) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = normalize_text(window.name) or f"window_{window.handle}"
    safe_slug = "".join(ch if ch.isalnum() else "_" for ch in slug)[:40].strip("_")
    if not safe_slug:
        safe_slug = f"window_{window.handle}"

    base_name = f"{timestamp}_{safe_slug}"
    json_path = output_dir / f"{base_name}.json"
    txt_path = output_dir / f"{base_name}.txt"

    payload = {
        "window": asdict(window),
        "stats": {
            "total_nodes": len(snapshots),
            "candidate_nodes": len(candidates),
        },
        "candidate_controls": [asdict(item) for item in candidates],
        "all_controls": [asdict(item) for item in snapshots],
    }

    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    txt_path.write_text(
        render_text_report(window, snapshots, candidates),
        encoding="utf-8",
    )
    return json_path, txt_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Windows UI Automation 探测脚本，用来判断桌面应用是否能直接读取聊天文本。"
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="列出当前顶层窗口。",
    )
    parser.add_argument(
        "--keyword",
        default="拼多多",
        help="按标题或类名模糊匹配目标窗口，默认值: 拼多多",
    )
    parser.add_argument(
        "--handle",
        type=int,
        help="直接指定目标窗口句柄。",
    )
    parser.add_argument(
        "--depth",
        type=int,
        default=4,
        help="扫描控件树深度，默认值: 4",
    )
    parser.add_argument(
        "--max-nodes",
        type=int,
        default=400,
        help="最多扫描多少个控件，默认值: 400",
    )
    parser.add_argument(
        "--output-dir",
        default="artifacts",
        help="报告输出目录，默认值: artifacts",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    auto = load_uiautomation()
    windows = list_top_windows(auto)

    if args.list:
        if not windows:
            print("当前没有枚举到顶层窗口。")
            return 0

        print("当前顶层窗口:")
        for window in windows:
            print(
                f"[{window.index}] name={window.name!r} class={window.class_name!r} "
                f"type={window.control_type!r} handle={window.handle} rect={window.rect}"
            )
        return 0

    target_window: WindowSummary | None = None
    target_handle = args.handle

    if target_handle:
        target_control = resolve_control_by_handle(auto, target_handle)
        if target_control is None:
            print(f"无法通过句柄 {target_handle} 附加到 UIA 控件。")
            return 1

        target_window = WindowSummary(
            index=-1,
            name=normalize_text(safe_get(lambda: target_control.Name, "")),
            class_name=normalize_text(safe_get(lambda: target_control.ClassName, "")),
            control_type=normalize_text(
                safe_get(lambda: target_control.ControlTypeName, "")
            ),
            handle=target_handle,
            rect=rect_to_string(target_control),
        )
    else:
        target_window = select_window(windows, args.keyword)
        if not target_window:
            print(
                f"没有找到匹配关键字 {args.keyword!r} 的窗口。\n"
                "先运行: python probe_uia.py --list\n"
                "确认窗口标题后，再通过 --keyword 指定，或者直接传 --handle。"
            )
            return 1

        target_control = resolve_control_by_handle(auto, target_window.handle)
    if target_control is None:
        print(f"找到窗口 {target_window.name!r}，但无法通过句柄附加到 UIA 控件。")
        return 1

    snapshots = walk_controls(
        target_control,
        max_depth=max(args.depth, 1),
        max_nodes=max(args.max_nodes, 50),
    )
    candidates = [item for item in snapshots if is_candidate(item)]

    json_path, txt_path = save_report(
        Path(args.output_dir),
        target_window,
        snapshots,
        candidates,
    )

    print(f"目标窗口: {target_window.name!r}")
    print(f"扫描控件数: {len(snapshots)}")
    print(f"候选文本/输入控件: {len(candidates)}")
    print(f"JSON 报告: {json_path}")
    print(f"文本报告: {txt_path}")
    print("如果候选控件里能看到聊天内容或输入框，说明优先走 UI 自动化，不必先做 OCR。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
