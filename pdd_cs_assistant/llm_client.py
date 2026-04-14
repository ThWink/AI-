from __future__ import annotations

import json
from dataclasses import dataclass, field

import httpx

from .config import ModelConfig, PromptConfig

JSON_PARSE_FALLBACK_REASON = "模型未严格返回 JSON，已退化为纯文本解析。"


@dataclass(slots=True)
class DraftReply:
    reply: str
    need_human: bool
    reason: str
    used_sources: list[str] = field(default_factory=list)
    raw_content: str = ""


class OpenAICompatibleClient:
    def __init__(self, config: ModelConfig, prompt: PromptConfig) -> None:
        self.config = config
        self.prompt = prompt

    def generate(self, messages: list[dict[str, str]]) -> DraftReply:
        data = self._request_chat_completions(messages)
        content = _extract_model_content(data)
        parsed = _try_parse_reply_from_json(content, self.prompt.fallback_reply)
        if parsed is not None:
            return parsed

        retry_messages = messages + [
            {
                "role": "user",
                "content": (
                    "请严格只输出 JSON 对象，必须包含 reply、need_human、reason、used_sources。"
                    "不要 markdown、不要代码块、不要额外解释。"
                ),
            }
        ]
        retry_data = self._request_chat_completions(retry_messages)
        retry_content = _extract_model_content(retry_data)
        retry_parsed = _try_parse_reply_from_json(
            retry_content,
            self.prompt.fallback_reply,
        )
        if retry_parsed is not None:
            return retry_parsed

        merged = retry_content.strip() or content.strip()
        return _parse_plain_text_fallback(merged, self.prompt.fallback_reply)

    def _request_chat_completions(self, messages: list[dict[str, str]]) -> dict:
        api_key = self.config.resolved_api_key()
        if not self.config.base_url or not self.config.model:
            raise ValueError("model.base_url 和 model.model 还没配置。")
        if not api_key:
            raise ValueError(
                f"没有拿到 API Key。请在配置里填写 model.api_key，或设置环境变量 {self.config.api_key_env}。"
            )

        endpoint = f"{self.config.base_url.rstrip('/')}/chat/completions"
        payload = {
            "model": self.config.model,
            "messages": messages,
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
            "response_format": {"type": "json_object"},
        }
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        try:
            response = httpx.post(
                endpoint,
                json=payload,
                headers=headers,
                timeout=self.config.timeout_seconds,
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            details = _trim_error_text(exc.response.text)
            raise RuntimeError(
                f"模型接口返回 HTTP {exc.response.status_code}。{details}"
            ) from exc
        except httpx.HTTPError as exc:
            raise RuntimeError(f"模型接口请求失败: {exc}") from exc

        return response.json()


def _parse_reply(content: str, fallback_reply: str) -> DraftReply:
    parsed = _try_parse_reply_from_json(content, fallback_reply)
    if parsed is not None:
        return parsed
    return _parse_plain_text_fallback(content, fallback_reply)


def _try_parse_reply_from_json(content: str, fallback_reply: str) -> DraftReply | None:
    raw = content.strip()
    json_text = _extract_json_object(raw)
    if json_text:
        try:
            payload = json.loads(json_text)
            reply = str(payload.get("reply", "")).strip()
            need_human = bool(payload.get("need_human", False))
            reason = str(payload.get("reason", "")).strip()
            used_sources = [
                str(item) for item in payload.get("used_sources", []) if str(item).strip()
            ]
            if need_human and not reply:
                reply = fallback_reply
            return DraftReply(
                reply=reply or fallback_reply,
                need_human=need_human,
                reason=reason,
                used_sources=used_sources,
                raw_content=raw,
            )
        except json.JSONDecodeError:
            return None
    return None


def _parse_plain_text_fallback(content: str, fallback_reply: str) -> DraftReply:
    raw = content.strip()
    fallback = raw or fallback_reply
    need_human = "转人工" in fallback or "人工" in fallback
    return DraftReply(
        reply=fallback,
        need_human=need_human,
        reason=JSON_PARSE_FALLBACK_REASON,
        used_sources=[],
        raw_content=raw,
    )


def _extract_json_object(text: str) -> str:
    start = text.find("{")
    if start < 0:
        return ""

    depth = 0
    in_string = False
    escape = False

    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]

    return ""


def _coerce_message_content(content: object) -> str:
    if isinstance(content, str):
        return content

    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
                continue
            if isinstance(item, dict):
                text = item.get("text")
                if not isinstance(text, str):
                    text = item.get("content")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(part for part in parts if part.strip())

    return str(content or "")


def _extract_model_content(data: dict) -> str:
    choice = (data.get("choices") or [{}])[0]
    message = choice.get("message") or {}

    candidates = [
        message.get("content"),
        message.get("text"),
        message.get("reasoning_content"),
        choice.get("text"),
        data.get("output_text"),
    ]
    for candidate in candidates:
        content = _coerce_message_content(candidate)
        if content.strip():
            return content
    return ""


def _trim_error_text(text: str, limit: int = 300) -> str:
    normalized = " ".join(text.split())
    if not normalized:
        return ""
    if len(normalized) <= limit:
        return normalized
    return f"{normalized[: limit - 3]}..."
