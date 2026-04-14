from __future__ import annotations

import unittest
from pathlib import Path

from pdd_cs_assistant.rag import KnowledgeBase


class KnowledgeBaseSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        project_root = Path(__file__).resolve().parents[1]
        cls.kb = KnowledgeBase(project_root / "knowledge_base", chunk_size=260, chunk_overlap=50)

    def test_search_filters_zero_score_hits(self) -> None:
        hits = self.kb.search("\u600e\u4e48\u5403", top_k=5)

        self.assertGreaterEqual(len(hits), 1)
        self.assertEqual(hits[0].chunk.chunk_id, "food_faq_draft.md#1")
        self.assertTrue(all(hit.score > 0.0 for hit in hits))

    def test_search_returns_empty_when_nothing_matches(self) -> None:
        hits = self.kb.search("abcxyz123", top_k=5)

        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
