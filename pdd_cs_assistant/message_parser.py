from __future__ import annotations

import re
from typing import Iterable

from .ocr_engine import OCRLine


DEFAULT_NOISE_KEYWORDS = [
    "发送",
    "输入内容",
    "表情",
    "图片",
    "视频",
    "订单详情",
    "常用语",
]


def clean_ocr_lines(
    lines: Iterable[OCRLine | str],
    noise_keywords: list[str] | None = None,
    dedupe: bool = True,
) -> list[str]:
    keywords = tuple((noise_keywords or DEFAULT_NOISE_KEYWORDS))
    cleaned: list[str] = []
    seen: set[str] = set()

    for item in lines:
        text = item.text if isinstance(item, OCRLine) else str(item)
        normalized = _normalize_text(text)
        if not normalized:
            continue
        if any(keyword and keyword in normalized for keyword in keywords):
            continue
        if dedupe and normalized in seen:
            continue

        cleaned.append(normalized)
        seen.add(normalized)

    return cleaned


def extract_latest_customer_message(
    latest_lines: list[OCRLine],
    context_lines: list[OCRLine],
    noise_keywords: list[str] | None = None,
) -> str:
    latest_customer_from_context = _extract_latest_customer_from_context(
        context_lines,
        noise_keywords=noise_keywords,
    )
    if latest_customer_from_context:
        return latest_customer_from_context

    latest_clean = clean_ocr_lines(
        latest_lines,
        noise_keywords=noise_keywords,
        dedupe=False,
    )
    if latest_clean:
        return " ".join(latest_clean[-2:])

    context_clean = clean_ocr_lines(
        context_lines,
        noise_keywords=noise_keywords,
        dedupe=False,
    )
    if context_clean:
        return context_clean[-1]
    return ""


def build_context_text(
    context_lines: list[OCRLine],
    noise_keywords: list[str] | None = None,
    max_lines: int = 14,
) -> str:
    cleaned = clean_ocr_lines(context_lines, noise_keywords=noise_keywords)
    if not cleaned:
        return ""
    return "\n".join(cleaned[-max_lines:])


def _normalize_text(text: str) -> str:
    value = text.replace("\r", " ").replace("\n", " ").strip()
    return " ".join(value.split())


def _extract_latest_customer_from_context(
    context_lines: list[OCRLine],
    noise_keywords: list[str] | None = None,
) -> str:
    if not context_lines:
        return ""

    customer_entries = _extract_customer_lines(
        context_lines,
        noise_keywords=noise_keywords,
    )
    if not customer_entries:
        return ""

    latest_index, latest = customer_entries[-1]
    parts = [latest.text]
    max_x = _max_x(context_lines)

    for candidate_index, candidate in reversed(customer_entries[:-1]):
        if len(parts) >= 3:
            break
        if latest_index - candidate_index != 1:
            break
        if _vertical_gap(candidate, latest) > 90:
            break
        if abs(_center_x(candidate.box) - _center_x(latest.box)) > max(120.0, max_x * 0.12):
            break
        parts.append(candidate.text)
        latest = candidate
        latest_index = candidate_index

    return " ".join(reversed(parts))


def _extract_customer_lines(
    lines: list[OCRLine],
    noise_keywords: list[str] | None = None,
) -> list[tuple[int, OCRLine]]:
    keywords = tuple((noise_keywords or DEFAULT_NOISE_KEYWORDS))
    seen: set[tuple[str, int, int]] = set()
    max_x = _max_x(lines)
    threshold = max_x * 0.45 if max_x else 0.0
    customer_lines: list[tuple[int, OCRLine]] = []

    for index, line in enumerate(lines):
        normalized = _normalize_text(line.text)
        if not normalized:
            continue
        if any(keyword and keyword in normalized for keyword in keywords):
            continue
        if _looks_like_timestamp(normalized):
            continue
        if threshold and _center_x(line.box) > threshold:
            continue

        key = (normalized, int(_top(line.box)), int(_center_x(line.box)))
        if key in seen:
            continue
        seen.add(key)
        customer_lines.append(
            (
                index,
                OCRLine(
                    text=normalized,
                    score=line.score,
                    box=line.box,
                ),
            )
        )

    return customer_lines


def _looks_like_timestamp(text: str) -> bool:
    if re.fullmatch(r"[\d\s:/\-]+", text):
        return True
    if sum(char.isdigit() for char in text) >= 6 and any(token in text for token in ("年", "月", "日", ":")):
        return True
    return False


def _max_x(lines: list[OCRLine]) -> float:
    points = [point[0] for line in lines for point in line.box if len(point) >= 2]
    return max(points, default=0.0)


def _center_x(box: list[list[float]]) -> float:
    xs = [point[0] for point in box if len(point) >= 2]
    if not xs:
        return 0.0
    return sum(xs) / len(xs)


def _top(box: list[list[float]]) -> float:
    ys = [point[1] for point in box if len(point) >= 2]
    return min(ys, default=0.0)


def _bottom(box: list[list[float]]) -> float:
    ys = [point[1] for point in box if len(point) >= 2]
    return max(ys, default=0.0)


def _vertical_gap(upper: OCRLine, lower: OCRLine) -> float:
    return _top(lower.box) - _bottom(upper.box)
