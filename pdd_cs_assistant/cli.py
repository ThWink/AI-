from __future__ import annotations

import argparse
import json
import time

from .config import AppConfig
from .rag import KnowledgeBase
from .region_picker import pick_region
from .utils import enable_dpi_awareness
from .workflow import CustomerServiceAssistant


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="拼多多客服 OCR + RAG 助手。"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--config",
        default="config.example.yaml",
        help="配置文件路径，默认值: config.example.yaml",
    )

    run_once = subparsers.add_parser(
        "run-once",
        parents=[common],
        help="执行一次截图 -> OCR -> RAG -> 生成回复。",
    )
    run_once.add_argument(
        "--skip-model",
        action="store_true",
        help="只做截图、OCR 和检索，不调用模型。",
    )
    run_once.add_argument(
        "--paste",
        action="store_true",
        help="生成后自动粘贴到输入框。",
    )
    run_once.add_argument(
        "--delay",
        type=float,
        default=None,
        help="截图前等待几秒，方便你切回拼多多窗口。",
    )

    watch = subparsers.add_parser(
        "watch",
        parents=[common],
        help="轮询识别最新消息，发现变化后自动生成建议回复。",
    )
    watch.add_argument(
        "--interval",
        type=float,
        default=4.0,
        help="轮询间隔秒数，默认值: 4.0",
    )
    watch.add_argument(
        "--paste",
        action="store_true",
        help="生成后自动粘贴到输入框。",
    )
    watch.add_argument(
        "--delay",
        type=float,
        default=None,
        help="每轮截图前等待几秒，方便你切回拼多多窗口。",
    )

    subparsers.add_parser(
        "show-mouse",
        help="实时显示鼠标坐标，用来手工标定区域。",
    )

    pick = subparsers.add_parser(
        "pick-region",
        help="拖拽选择一个屏幕区域，并输出坐标 JSON。",
    )
    pick.add_argument(
        "--name",
        default="region",
        help="区域名称，仅用于提示。",
    )
    pick.add_argument(
        "--no-copy",
        action="store_true",
        help="不要把结果复制到剪贴板。",
    )

    search_kb = subparsers.add_parser(
        "search-kb",
        parents=[common],
        help="\u79bb\u7ebf\u6d4b\u8bd5\u77e5\u8bc6\u5e93\u68c0\u7d22\u6548\u679c\u3002",
    )
    search_kb.add_argument(
        "query",
        help="\u8981\u6d4b\u8bd5\u7684\u7528\u6237\u95ee\u9898\u3002",
    )
    search_kb.add_argument(
        "--top-k",
        type=int,
        default=5,
        help="\u8fd4\u56de\u7684\u6700\u5927\u547d\u4e2d\u6570\u91cf\u3002",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "show-mouse":
        return _show_mouse()

    if args.command == "pick-region":
        pick_region(name=args.name, copy_to_clipboard=not args.no_copy)
        return 0

    config = AppConfig.load(args.config)

    if args.command == "search-kb":
        kb = KnowledgeBase(
            knowledge_dir=config.rag.knowledge_dir,
            chunk_size=config.rag.chunk_size,
            chunk_overlap=config.rag.chunk_overlap,
        )
        _print_kb_search_result(kb, args.query, top_k=args.top_k)
        return 0

    assistant = CustomerServiceAssistant(config)

    if args.command == "run-once":
        try:
            result = assistant.run_once(
                skip_model=args.skip_model,
                paste_override=args.paste,
                pre_capture_delay=args.delay,
            )
        except RuntimeError as exc:
            print(str(exc))
            return 2
        _print_run_result(result)
        if result.model_error or result.paste_error:
            return 2
        return 0

    if args.command == "watch":
        last_message = ""
        print("开始轮询。按 Ctrl+C 停止。")
        try:
            while True:
                result = assistant.run_once(
                    skip_model=False,
                    paste_override=args.paste,
                    previous_latest_message=last_message or None,
                    pre_capture_delay=args.delay,
                )
                if result.latest_message:
                    if result.skipped_duplicate:
                        print(f"消息未变化: {result.latest_message}")
                    else:
                        if not result.model_error and not result.paste_error:
                            last_message = result.latest_message
                        _print_run_result(result)
                else:
                    print("当前未识别到客户消息。")
                time.sleep(max(args.interval, 1.0))
        except KeyboardInterrupt:
            print("\n已停止轮询。")
            return 0

    return 0


def _show_mouse() -> int:
    enable_dpi_awareness()
    import pyautogui

    print("实时坐标已开启，按 Ctrl+C 停止。")
    try:
        while True:
            position = pyautogui.position()
            print(f"\rX={position.x} Y={position.y}", end="", flush=True)
            time.sleep(0.08)
    except KeyboardInterrupt:
        print()
        return 0


def _print_run_result(result: object) -> None:
    from .workflow import RunResult

    if not isinstance(result, RunResult):
        return

    print(f"最新客户消息: {result.latest_message or '未识别到'}")
    print(f"调试目录: {result.artifact_dir}")

    if result.retrieval_hits:
        print("命中知识片段:")
        for hit in result.retrieval_hits:
            print(f"- {hit.chunk.chunk_id} score={hit.score:.3f}")

    if result.draft:
        payload = {
            "reply": result.draft.reply,
            "need_human": result.draft.need_human,
            "reason": result.draft.reason,
            "used_sources": result.draft.used_sources,
            "pasted": result.pasted,
        }
        print("建议回复:")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    if result.paste_error:
        print(f"自动粘贴失败: {result.paste_error}")
    elif result.model_error:
        print(f"模型调用失败: {result.model_error}")
    elif not result.draft and result.skipped_duplicate:
        print("本轮跳过：最新客户消息与上一轮相同。")
    elif not result.draft:
        print("本轮没有生成建议回复。")


def _print_kb_search_result(kb: KnowledgeBase, query: str, top_k: int) -> None:
    hits = kb.search(query, top_k=top_k)
    if not hits:
        print("\u672a\u547d\u4e2d\u5230\u6709\u6548\u77e5\u8bc6\u7247\u6bb5\u3002")
        return

    print(f"\u68c0\u7d22\u95ee\u9898: {query}")
    print("\u547d\u4e2d\u77e5\u8bc6\u7247\u6bb5:")
    for hit in hits:
        preview = hit.chunk.text.replace("\n", " ").strip()
        if len(preview) > 90:
            preview = f"{preview[:87]}..."
        print(f"- {hit.chunk.chunk_id} score={hit.score:.3f}")
        print(f"  source={hit.chunk.source_path}")
        print(f"  preview={preview}")

