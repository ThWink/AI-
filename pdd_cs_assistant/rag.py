from __future__ import annotations

import json
import logging
import warnings
from dataclasses import dataclass
from pathlib import Path

warnings.filterwarnings(
    "ignore",
    message="pkg_resources is deprecated as an API.*",
    category=UserWarning,
)

import jieba
from rank_bm25 import BM25Okapi


SUPPORTED_SUFFIXES = {".md", ".txt", ".json"}
jieba.setLogLevel(logging.ERROR)


@dataclass(slots=True)
class KnowledgeChunk:
    chunk_id: str
    source_path: Path
    text: str


@dataclass(slots=True)
class RetrievalHit:
    chunk: KnowledgeChunk
    score: float


class KnowledgeBase:
    def __init__(
        self,
        knowledge_dir: Path,
        chunk_size: int = 260,
        chunk_overlap: int = 50,
    ) -> None:
        self.knowledge_dir = knowledge_dir
        self.chunk_size = chunk_size
        self.chunk_overlap = max(0, chunk_overlap)
        self.chunks = self._load_chunks()
        self._tokenized_chunks = [_tokenize(chunk.text) for chunk in self.chunks]
        self._bm25 = BM25Okapi(self._tokenized_chunks) if self.chunks else None

    def search(
        self,
        query: str,
        top_k: int = 4,
        min_score: float = 0.0,
    ) -> list[RetrievalHit]:
        if not query.strip() or not self.chunks or self._bm25 is None:
            return []

        query_tokens = _tokenize(query)
        if not query_tokens:
            return []

        scores = self._bm25.get_scores(query_tokens)
        ranked = sorted(
            enumerate(scores),
            key=lambda item: item[1],
            reverse=True,
        )

        hits: list[RetrievalHit] = []
        for index, score in ranked[: max(top_k, 1)]:
            score_value = float(score)
            if score_value <= min_score:
                continue
            hits.append(RetrievalHit(chunk=self.chunks[index], score=score_value))
        return hits

    def _load_chunks(self) -> list[KnowledgeChunk]:
        chunks: list[KnowledgeChunk] = []
        for path in sorted(self.knowledge_dir.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in SUPPORTED_SUFFIXES:
                continue

            text = _read_text(path)
            if not text.strip():
                continue

            for index, chunk_text in enumerate(
                _chunk_text(text, self.chunk_size, self.chunk_overlap),
                start=1,
            ):
                chunk_id = f"{path.name}#{index}"
                chunks.append(
                    KnowledgeChunk(
                        chunk_id=chunk_id,
                        source_path=path,
                        text=chunk_text,
                    )
                )
        return chunks


def _read_text(path: Path) -> str:
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return path.read_text(encoding="utf-8", errors="ignore")
        return json.dumps(data, ensure_ascii=False, indent=2)
    return path.read_text(encoding="utf-8", errors="ignore")


def _chunk_text(text: str, chunk_size: int, overlap: int) -> list[str]:
    normalized = "\n".join(line.rstrip() for line in text.splitlines()).strip()
    if not normalized:
        return []
    if len(normalized) <= chunk_size:
        return [normalized]

    step = max(1, chunk_size - overlap)
    output: list[str] = []
    for start in range(0, len(normalized), step):
        chunk = normalized[start : start + chunk_size].strip()
        if chunk:
            output.append(chunk)
        if start + chunk_size >= len(normalized):
            break
    return output


def _tokenize(text: str) -> list[str]:
    return [token.strip() for token in jieba.lcut(text.lower()) if token.strip()]
