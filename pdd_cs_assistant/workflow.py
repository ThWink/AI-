from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from PIL import Image

from .automator import paste_reply
from .capture import (
    CaptureBlackFrameError,
    ScreenCapture,
    save_capture_diagnostics,
    save_image,
)
from .config import AppConfig
from .llm_client import DraftReply, OpenAICompatibleClient
from .message_parser import build_context_text, extract_latest_customer_message
from .ocr_engine import OCRLine, RapidOCREngine
from .prompting import build_messages
from .rag import KnowledgeBase, RetrievalHit
from .utils import get_foreground_window_info, timestamp_slug

RECENT_CUSTOMER_CROP_TOP_RATIO = 0.55
RECENT_CUSTOMER_CROP_RIGHT_RATIO = 0.35
RECENT_SHORT_MESSAGE_MAX_LEN = 4


@dataclass(slots=True)
class RunResult:
    latest_message: str
    context_text: str
    retrieval_hits: list[RetrievalHit]
    draft: DraftReply | None
    model_error: str | None
    paste_error: str | None
    artifact_dir: Path
    pasted: bool
    skipped_duplicate: bool = False


class CustomerServiceAssistant:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.capture = ScreenCapture()
        self.ocr = RapidOCREngine(
            min_confidence=config.ocr.min_confidence,
            scale=config.capture.ocr_scale,
        )
        self.kb = KnowledgeBase(
            knowledge_dir=config.rag.knowledge_dir,
            chunk_size=config.rag.chunk_size,
            chunk_overlap=config.rag.chunk_overlap,
        )
        self.client = OpenAICompatibleClient(config.model, config.prompt)

    def run_once(
        self,
        skip_model: bool = False,
        paste_override: bool | None = None,
        previous_latest_message: str | None = None,
        pre_capture_delay: float | None = None,
    ) -> RunResult:
        run_dir = self._create_run_dir()
        delay_seconds = (
            self.config.capture.pre_capture_delay_seconds
            if pre_capture_delay is None
            else pre_capture_delay
        )
        if delay_seconds > 0:
            print(f"将在 {delay_seconds:g} 秒后截图，请立刻切回拼多多客服窗口。")
            time.sleep(delay_seconds)

        self._ensure_expected_foreground_window()

        try:
            latest_image = self.capture.grab(self.config.capture.latest_customer_region)
            latest_capture_diagnostics = self.capture.last_diagnostics
            context_image = self.capture.grab(self.config.capture.chat_context_region)
            context_capture_diagnostics = self.capture.last_diagnostics
        except CaptureBlackFrameError as exc:
            save_capture_diagnostics(
                exc.diagnostics,
                run_dir / "capture_diagnostics.json",
            )
            raise RuntimeError(
                f"{exc}\n调试目录: {run_dir}\n已写入 capture_diagnostics.json。"
            ) from exc

        if self.config.capture.save_debug_images:
            save_image(latest_image, run_dir / "latest_customer.png")
            save_image(context_image, run_dir / "chat_context.png")
        if latest_capture_diagnostics is not None:
            save_capture_diagnostics(
                latest_capture_diagnostics,
                run_dir / "latest_customer_capture.json",
            )
        if context_capture_diagnostics is not None:
            save_capture_diagnostics(
                context_capture_diagnostics,
                run_dir / "chat_context_capture.json",
            )

        latest_lines = self.ocr.recognize(latest_image)
        context_lines = self.ocr.recognize(context_image)
        recent_short_message = self._extract_recent_short_customer_message(context_image)

        latest_message = extract_latest_customer_message(
            latest_lines,
            context_lines,
            noise_keywords=self.config.ocr.noise_keywords,
        )
        if _should_override_with_recent_short_message(
            base_message=latest_message,
            recent_short_message=recent_short_message,
        ):
            latest_message = recent_short_message
        context_text = build_context_text(
            context_lines,
            noise_keywords=self.config.ocr.noise_keywords,
        )

        if previous_latest_message and latest_message == previous_latest_message:
            self._save_run_payload(
                run_dir=run_dir,
                latest_lines=latest_lines,
                context_lines=context_lines,
                latest_message=latest_message,
                context_text=context_text,
                hits=[],
                draft=None,
                pasted=False,
            )
            return RunResult(
                latest_message=latest_message,
                context_text=context_text,
                retrieval_hits=[],
                draft=None,
                model_error=None,
                paste_error=None,
                artifact_dir=run_dir,
                pasted=False,
                skipped_duplicate=True,
            )

        draft: DraftReply | None = None
        model_error: str | None = None
        paste_error: str | None = None
        pasted = False
        should_paste = (
            paste_override
            if paste_override is not None
            else self.config.automation.paste_reply
        )
        if _should_use_clarification_reply(latest_message):
            draft = _build_clarification_draft()
            if draft.reply and should_paste:
                try:
                    paste_reply(draft.reply, self.config.automation, self.config.capture)
                    pasted = True
                except Exception as exc:
                    paste_error = str(exc)
            hits: list[RetrievalHit] = []
        else:
            hits = self.kb.search(
                latest_message or context_text,
                top_k=self.config.rag.top_k,
            )

        if not skip_model and latest_message and draft is None:
            try:
                messages = build_messages(
                    self.config,
                    latest_message=latest_message,
                    conversation_context=context_text,
                    hits=hits,
                )
                draft = self.client.generate(messages)

                if draft.reply and should_paste:
                    try:
                        paste_reply(draft.reply, self.config.automation, self.config.capture)
                        pasted = True
                    except Exception as exc:
                        paste_error = str(exc)
            except Exception as exc:
                model_error = str(exc)

        self._save_run_payload(
            run_dir=run_dir,
            latest_lines=latest_lines,
            context_lines=context_lines,
            latest_message=latest_message,
            context_text=context_text,
            hits=hits,
            draft=draft,
            model_error=model_error,
            paste_error=paste_error,
            pasted=pasted,
        )
        return RunResult(
            latest_message=latest_message,
            context_text=context_text,
            retrieval_hits=hits,
            draft=draft,
            model_error=model_error,
            paste_error=paste_error,
            artifact_dir=run_dir,
            pasted=pasted,
        )

    def _create_run_dir(self) -> Path:
        run_dir = self.config.artifacts_dir / timestamp_slug()
        run_dir.mkdir(parents=True, exist_ok=True)
        return run_dir

    def _save_run_payload(
        self,
        run_dir: Path,
        latest_lines: list[OCRLine],
        context_lines: list[OCRLine],
        latest_message: str,
        context_text: str,
        hits: list[RetrievalHit],
        draft: DraftReply | None,
        model_error: str | None,
        paste_error: str | None,
        pasted: bool,
    ) -> None:
        payload = {
            "config_path": str(self.config.config_path),
            "latest_message": latest_message,
            "context_text": context_text,
            "ocr_latest_lines": [asdict(item) for item in latest_lines],
            "ocr_context_lines": [asdict(item) for item in context_lines],
            "retrieval_hits": [
                {
                    "chunk_id": hit.chunk.chunk_id,
                    "source_path": str(hit.chunk.source_path),
                    "score": hit.score,
                    "text": hit.chunk.text,
                }
                for hit in hits
            ],
            "draft": asdict(draft) if draft else None,
            "model_error": model_error,
            "paste_error": paste_error,
            "pasted": pasted,
        }
        (run_dir / "result.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _ensure_expected_foreground_window(self) -> None:
        keywords = [
            item.strip()
            for item in self.config.capture.expected_foreground_titles
            if str(item).strip()
        ]
        if not keywords:
            return

        info = get_foreground_window_info()
        title = str(info.get("title") or "")
        if any(keyword in title for keyword in keywords):
            return

        expected = " / ".join(keywords)
        actual = title or "<unknown>"
        raise RuntimeError(
            f"当前前台窗口不是预期的拼多多工作台。\n"
            f"期望标题包含: {expected}\n"
            f"当前窗口标题: {actual}\n"
            "请先把拼多多客服窗口切到最前台，再重新执行命令。"
        )

    def _extract_recent_short_customer_message(self, context_image: Image.Image) -> str:
        width, height = context_image.size
        crop_left = 0
        crop_top = int(height * RECENT_CUSTOMER_CROP_TOP_RATIO)
        crop_right = max(crop_left + 1, int(width * RECENT_CUSTOMER_CROP_RIGHT_RATIO))
        crop_bottom = height
        crop = context_image.crop((crop_left, crop_top, crop_right, crop_bottom))
        crop_lines = self.ocr.recognize(crop)
        return _pick_recent_short_customer_message(
            crop_lines,
            noise_keywords=self.config.ocr.noise_keywords,
        )


def _pick_recent_short_customer_message(
    lines: list[OCRLine],
    noise_keywords: list[str] | None = None,
) -> str:
    if not lines:
        return ""

    keywords = tuple(item for item in (noise_keywords or []) if str(item).strip())
    max_x = max(
        (point[0] for line in lines for point in line.box if len(point) >= 2),
        default=0.0,
    )
    min_center_x = max_x * 0.08 if max_x else 0.0
    candidates: list[tuple[float, str]] = []

    for line in lines:
        normalized = " ".join(line.text.replace("\r", " ").replace("\n", " ").split())
        if not normalized or len(normalized) > RECENT_SHORT_MESSAGE_MAX_LEN:
            continue
        if any(keyword in normalized for keyword in keywords):
            continue
        if re.fullmatch(r"[A-Za-z]", normalized):
            continue

        xs = [point[0] for point in line.box if len(point) >= 2]
        ys = [point[1] for point in line.box if len(point) >= 2]
        center_x = sum(xs) / len(xs) if xs else 0.0
        bottom_y = max(ys, default=0.0)
        if center_x < min_center_x:
            continue

        candidates.append((bottom_y, normalized))

    if not candidates:
        return ""
    return max(candidates, key=lambda item: item[0])[1]


def _should_override_with_recent_short_message(
    base_message: str,
    recent_short_message: str,
) -> bool:
    short = " ".join(recent_short_message.strip().split())
    if not short:
        return False

    base = " ".join(base_message.strip().split())
    if not base:
        return True
    if base == short:
        return False
    return len(base) <= RECENT_SHORT_MESSAGE_MAX_LEN


def _should_use_clarification_reply(message: str) -> bool:
    normalized = " ".join(message.strip().split())
    if not normalized:
        return False
    if re.fullmatch(r"[0-9０-９]+", normalized):
        return True
    if re.fullmatch(r"[\W_？?!.。]+", normalized):
        return True
    return normalized in {
        "你好",
        "您好",
        "哈喽",
        "在吗",
        "有人吗",
        "1",
        "2",
        "3",
    }


def _build_clarification_draft() -> DraftReply:
    return DraftReply(
        reply="您好，请问您是想咨询商品吃法、配料、发货还是售后呢？我这边帮您看。",
        need_human=False,
        reason="客户消息信息不足，先引导补充具体问题。",
        used_sources=[],
        raw_content="local_clarification",
    )
