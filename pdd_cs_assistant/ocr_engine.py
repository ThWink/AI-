from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter
from rapidocr_onnxruntime import RapidOCR


@dataclass(slots=True)
class OCRLine:
    text: str
    score: float
    box: list[list[float]]


class RapidOCREngine:
    def __init__(self, min_confidence: float = 0.45, scale: float = 1.5) -> None:
        self.min_confidence = min_confidence
        self.scale = scale
        self._engine = RapidOCR()

    def recognize(self, image: Image.Image) -> list[OCRLine]:
        prepared = self._prepare(image)
        result, _ = self._engine(np.array(prepared))
        lines: list[OCRLine] = []

        for item in result or []:
            if not isinstance(item, (list, tuple)) or len(item) < 3:
                continue

            box, text, score = item[0], str(item[1]).strip(), float(item[2])
            if not text or score < self.min_confidence:
                continue

            lines.append(
                OCRLine(
                    text=text,
                    score=score,
                    box=_normalize_box(box),
                )
            )

        return lines

    def _prepare(self, image: Image.Image) -> Image.Image:
        width, height = image.size
        scaled = image.resize(
            (max(1, int(width * self.scale)), max(1, int(height * self.scale))),
            Image.Resampling.LANCZOS,
        )
        grayscale = scaled.convert("L")
        enhanced = ImageEnhance.Contrast(grayscale).enhance(1.4)
        sharpened = enhanced.filter(ImageFilter.SHARPEN)
        return sharpened.convert("RGB")


def _normalize_box(value: Any) -> list[list[float]]:
    if not isinstance(value, (list, tuple)):
        return []

    points: list[list[float]] = []
    for point in value:
        if isinstance(point, (list, tuple)) and len(point) >= 2:
            points.append([float(point[0]), float(point[1])])
    return points
