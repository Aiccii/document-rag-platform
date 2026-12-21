"""The database that holds every chunk and its embedding (ChromaDB, saved on disk).

The vectors (lists of numbers) are what we search by meaning. Next to each vector we keep the
chunk text and where it came from: file name, page or slide, and section."""

import chromadb

from app.config import Settings
from app.schemas import Chunk, DocumentInfo, RetrievedChunk


class VectorStore:
    """Saves chunks and finds the ones closest to a question.

    Each embedding model gets its own collection (a table), named docs__<model>. Vectors from
    different models cannot be compared, so they must never be mixed in one place.
    """

    def __init__(self, settings: Settings) -> None:
        self._client = chromadb.PersistentClient(path=settings.chroma_dir)
        self._col = self._client.get_or_create_collection(
            name=settings.collection_name,
            metadata={"hnsw:space": "cosine"},
            embedding_function=None,  # we make the vectors ourselves, Chroma must not make its own
        )

    def add(self, doc_id: str, filename: str, chunks: list[Chunk], embeddings: list[list[float]]) -> None:
        """Save the chunks of one document, each with its vector and its source details."""
        if len(chunks) != len(embeddings):
            raise ValueError("chunks and embeddings must have the same length")
        self._col.add(
            ids=[f"{doc_id}:{c.chunk_index}" for c in chunks],
            documents=[c.text for c in chunks],
            embeddings=embeddings,
            metadatas=[
                {
                    "doc_id": doc_id,
                    "filename": filename,
                    "page_or_slide": c.page_or_slide,
                    "section": c.section,
                    "chunk_index": c.chunk_index,
                }
                for c in chunks
            ],
        )

    def delete(self, doc_id: str) -> int:
        """Remove every chunk of a document. Returns how many were removed (0 if it was not there)."""
        existing = self._col.get(where={"doc_id": doc_id}, include=[])["ids"]
        if existing:
            self._col.delete(ids=existing)
        return len(existing)

    def list_documents(self) -> list[DocumentInfo]:
        """One entry per uploaded document, with its number of chunks and pages, sorted by name."""
        metas = self._col.get(include=["metadatas"])["metadatas"] or []
        # The database stores chunks, so we count them up per document here.
        docs: dict[str, dict] = {}
        for m in metas:
            d = docs.setdefault(
                str(m["doc_id"]), {"filename": str(m["filename"]), "chunks": 0, "pages": set()}
            )
            d["chunks"] += 1
            d["pages"].add(m["page_or_slide"])
        return sorted(
            (
                DocumentInfo(doc_id=i, filename=d["filename"], chunks=d["chunks"], pages=len(d["pages"]))
                for i, d in docs.items()
            ),
            key=lambda d: d.filename,
        )

    def query(
        self, embedding: list[float], top_k: int, doc_ids: list[str] | None = None
    ) -> list[RetrievedChunk]:
        """Find the `top_k` chunks closest in meaning to the vector, best first.

        similarity is 1 means identical and 0 means unrelated. If `doc_ids` is given, only those
        documents are searched.
        """
        where = {"doc_id": {"$in": doc_ids}} if doc_ids else None
        res = self._col.query(
            query_embeddings=[embedding],
            n_results=top_k,
            where=where,
            include=["documents", "metadatas", "distances"],
        )
        out: list[RetrievedChunk] = []
        for cid, text, meta, dist in zip(
            res["ids"][0], res["documents"][0], res["metadatas"][0], res["distances"][0]  # type: ignore[index]
        ):
            out.append(
                RetrievedChunk(
                    chunk_id=cid,
                    doc_id=str(meta["doc_id"]),
                    filename=str(meta["filename"]),
                    page_or_slide=int(meta["page_or_slide"]),  # type: ignore[arg-type]
                    section=str(meta["section"]),
                    text=text,
                    similarity=round(1.0 - dist, 4),
                )
            )
        return out
