from __future__ import annotations

from .config import AppConfig
from .rag import RetrievalHit


def build_messages(
    config: AppConfig,
    latest_message: str,
    conversation_context: str,
    hits: list[RetrievalHit],
) -> list[dict[str, str]]:
    rules = config.prompt.hard_rules or [
        "只能依据给定的聊天内容和知识库回复，不能编造。",
        "回复要简短、礼貌。",
        "知识不足时必须转人工。",
    ]
    rules_text = "\n".join(f"{index}. {rule}" for index, rule in enumerate(rules, start=1))

    source_lines = []
    for hit in hits:
        source_lines.append(f"[{hit.chunk.chunk_id}] {hit.chunk.text}")
    knowledge_text = "\n\n".join(source_lines) if source_lines else "无匹配知识。"

    system_prompt = (
        f"你是{config.prompt.assistant_name}，服务于 {config.prompt.store_name} 的拼多多客服场景。\n"
        "你不会直接发送消息，只负责产出建议回复。\n"
        "请严格遵守下面规则：\n"
        f"{rules_text}\n"
        "只输出 JSON 对象，不要输出 markdown 代码块。\n"
        "JSON 字段必须包含: reply, need_human, reason, used_sources。\n"
        f"如果需要转人工，reply 使用这句或同等意思的话: {config.prompt.fallback_reply}"
    )

    user_prompt = (
        f"客户最新消息:\n{latest_message or '未识别到'}\n\n"
        f"最近聊天 OCR 文本:\n{conversation_context or '未识别到'}\n\n"
        f"知识库检索结果:\n{knowledge_text}\n\n"
        "输出示例:\n"
        '{\n'
        '  "reply": "亲，这边看到...",\n'
        '  "need_human": false,\n'
        '  "reason": "命中了发货规则",\n'
        '  "used_sources": ["shipping.md#1"]\n'
        '}'
    )

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
