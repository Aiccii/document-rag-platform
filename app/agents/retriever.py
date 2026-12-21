"""The Retriever finds the chunks that might contain the answer. It does not use a chat model.

It turns each search query into numbers (an embedding), asks the database for the closest
chunks, and merges the results. Then it throws away chunks that are not similar enough
(MIN_SIMILARITY). If nothing is left, the system refuses to answer. This is the first
guard against made-up answers."""

import time
from typing import Callable

from app.config import Settings
from app.schemas import RetrievalResult, RetrievalTrace, RetrievedChunk
from app.store.vectorstore import VectorStore


class Retriever:
    """Searches the stored chunks for the ones closest to the question."""

    def __init__(
        self,
        settings: Settings,
        store: VectorStore,
        embed_fn: Callable[[list[str]], list[list[float]]],
    ) -> None:
        self.settings = settings
        self.store = store
        self.embed_fn = embed_fn

    def retrieve(self, sub_queries: list[str], doc_ids: list[str] | None = None) -> RetrievalResult:
        """Search for every query. `doc_ids` limits the search to those documents, if given."""
        start = time.perf_counter()
        queries = [q for q in (q.strip() for q in sub_queries) if q]
        # If a chunk is found by several queries, keep only its best score.
        best: dict[str, RetrievedChunk] = {}
        if queries:
            for emb in self.embed_fn(queries):
                for chunk in self.store.query(emb, self.settings.top_k, doc_ids):
                    prev = best.get(chunk.chunk_id)
                    if prev is None or chunk.similarity > prev.similarity:
                        best[chunk.chunk_id] = chunk

        # Drop weak matches and put the best ones first.
        threshold = self.settings.min_similarity
        kept = sorted(
            (c for c in best.values() if c.similarity >= threshold),
            key=lambda c: c.similarity,
            reverse=True,
        )
        trace = RetrievalTrace(
            sub_queries=queries,
            candidates=len(best),
            dropped_below_threshold=len(best) - len(kept),
            kept=len(kept),
            min_similarity=threshold,
            latency_ms=round((time.perf_counter() - start) * 1000, 1),
        )
        return RetrievalResult(chunks=kept, trace=trace)
