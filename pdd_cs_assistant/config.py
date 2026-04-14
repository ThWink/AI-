from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(slots=True)
class Point:
    x: int
    y: int


@dataclass(slots=True)
class Rect:
    left: int
    top: int
    width: int
    height: int

    @property
    def center(self) -> Point:
        return Point(
            x=self.left + self.width // 2,
            y=self.top + self.height // 2,
        )

    def as_monitor(self) -> dict[str, int]:
        return {
            "left": self.left,
            "top": self.top,
            "width": self.width,
            "height": self.height,
        }


@dataclass(slots=True)
class CaptureConfig:
    latest_customer_region: Rect
    chat_context_region: Rect
    input_region: Rect | None = None
    save_debug_images: bool = True
    ocr_scale: float = 1.5
    pre_capture_delay_seconds: float = 0.0
    expected_foreground_titles: list[str] = field(
        default_factory=lambda: ["拼多多工作台", "PddWorkbench"]
    )


@dataclass(slots=True)
class OCRConfig:
    min_confidence: float = 0.45
    noise_keywords: list[str] = field(default_factory=list)


@dataclass(slots=True)
class RAGConfig:
    knowledge_dir: Path
    top_k: int = 4
    chunk_size: int = 260
    chunk_overlap: int = 50


@dataclass(slots=True)
class ModelConfig:
    base_url: str
    model: str
    api_key: str = ""
    api_key_env: str = "PDD_CS_API_KEY"
    temperature: float = 0.2
    max_tokens: int = 320
    timeout_seconds: float = 60.0

    def resolved_api_key(self) -> str:
        if self.api_key:
            return self.api_key
        return os.environ.get(self.api_key_env, "")


@dataclass(slots=True)
class AutomationConfig:
    paste_reply: bool = False
    replace_existing_text: bool = True
    send_after_paste: bool = False
    input_click_point: Point | None = None


@dataclass(slots=True)
class PromptConfig:
    store_name: str = "拼多多店铺"
    assistant_name: str = "店铺客服助手"
    fallback_reply: str = "这边需要帮您转人工进一步核实，请您稍等一下。"
    hard_rules: list[str] = field(default_factory=list)


@dataclass(slots=True)
class AppConfig:
    capture: CaptureConfig
    ocr: OCRConfig
    rag: RAGConfig
    model: ModelConfig
    automation: AutomationConfig
    prompt: PromptConfig
    artifacts_dir: Path
    config_path: Path

    @classmethod
    def load(cls, path: str | Path) -> "AppConfig":
        config_path = Path(path).resolve()
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}

        capture = raw.get("capture", {})
        ocr = raw.get("ocr", {})
        rag = raw.get("rag", {})
        model = raw.get("model", {})
        automation = raw.get("automation", {})
        prompt = raw.get("prompt", {})
        base_dir = config_path.parent

        app = cls(
            capture=CaptureConfig(
                latest_customer_region=_parse_rect(
                    "capture.latest_customer_region",
                    capture.get("latest_customer_region"),
                ),
                chat_context_region=_parse_rect(
                    "capture.chat_context_region",
                    capture.get("chat_context_region"),
                ),
                input_region=_parse_optional_rect(
                    "capture.input_region",
                    capture.get("input_region"),
                ),
                save_debug_images=bool(capture.get("save_debug_images", True)),
                ocr_scale=float(capture.get("ocr_scale", 1.5)),
                pre_capture_delay_seconds=float(
                    capture.get("pre_capture_delay_seconds", 0.0)
                ),
                expected_foreground_titles=list(
                    capture.get(
                        "expected_foreground_titles",
                        ["拼多多工作台", "PddWorkbench"],
                    )
                ),
            ),
            ocr=OCRConfig(
                min_confidence=float(ocr.get("min_confidence", 0.45)),
                noise_keywords=list(ocr.get("noise_keywords", [])),
            ),
            rag=RAGConfig(
                knowledge_dir=_resolve_path(
                    base_dir,
                    rag.get("knowledge_dir", "knowledge_base"),
                ),
                top_k=int(rag.get("top_k", 4)),
                chunk_size=int(rag.get("chunk_size", 260)),
                chunk_overlap=int(rag.get("chunk_overlap", 50)),
            ),
            model=ModelConfig(
                base_url=str(model.get("base_url", "")).rstrip("/"),
                model=str(model.get("model", "")),
                api_key=str(model.get("api_key", "")),
                api_key_env=str(model.get("api_key_env", "PDD_CS_API_KEY")),
                temperature=float(model.get("temperature", 0.2)),
                max_tokens=int(model.get("max_tokens", 320)),
                timeout_seconds=float(model.get("timeout_seconds", 60.0)),
            ),
            automation=AutomationConfig(
                paste_reply=bool(automation.get("paste_reply", False)),
                replace_existing_text=bool(
                    automation.get("replace_existing_text", True)
                ),
                send_after_paste=bool(automation.get("send_after_paste", False)),
                input_click_point=_parse_optional_point(
                    "automation.input_click_point",
                    automation.get("input_click_point"),
                ),
            ),
            prompt=PromptConfig(
                store_name=str(prompt.get("store_name", "拼多多店铺")),
                assistant_name=str(prompt.get("assistant_name", "店铺客服助手")),
                fallback_reply=str(
                    prompt.get(
                        "fallback_reply",
                        "这边需要帮您转人工进一步核实，请您稍等一下。",
                    )
                ),
                hard_rules=list(prompt.get("hard_rules", [])),
            ),
            artifacts_dir=_resolve_path(base_dir, raw.get("artifacts_dir", "runs")),
            config_path=config_path,
        )

        if not app.rag.knowledge_dir.exists():
            raise FileNotFoundError(
                f"知识库目录不存在: {app.rag.knowledge_dir}"
            )

        return app


def _resolve_path(base_dir: Path, value: str | Path) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    return (base_dir / path).resolve()


def _require_mapping(name: str, value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{name} 必须是对象，例如 left/top/width/height。")
    return value


def _parse_rect(name: str, value: Any) -> Rect:
    data = _require_mapping(name, value)
    return Rect(
        left=int(data["left"]),
        top=int(data["top"]),
        width=int(data["width"]),
        height=int(data["height"]),
    )


def _parse_optional_rect(name: str, value: Any) -> Rect | None:
    if value in (None, ""):
        return None
    return _parse_rect(name, value)


def _parse_optional_point(name: str, value: Any) -> Point | None:
    if value in (None, ""):
        return None
    data = _require_mapping(name, value)
    return Point(x=int(data["x"]), y=int(data["y"]))
