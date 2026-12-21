"""What happens when you upload a document.

1. parse:  read the file and get the text, page by page
2. clean:  tidy up odd spaces and blank lines
3. chunk:  cut the text into small pieces
4. embed:  turn each piece into numbers, so we can search by meaning
5. store:  save the pieces and their numbers in the database (ChromaDB)

No chat model is used here, only the embedding model."""

import hashlib
import re
import unicodedata
from typing import Callable

from app.config import Settings
from app.ingestion.chunker import chunk_segments
from app.ingestion.parsers import ParseError, parse
from app.schemas import Segment, UploadResponse
from app.store.vectorstore import VectorStore

EMBED_BATCH = 64  # how many chunks we send to the embedding model in one request


def clean_text(text: str) -> str:
    """Tidy text: fix odd characters, squeeze repeated spaces, and limit blank lines to one."""
    text = unicodedata.normalize("NFC", text).replace("\x00", "")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def make_doc_id(data: bytes) -> str:
    """Make an id from the file's contents.

    The same file always gets the same id, so uploading it twice replaces it instead of
    creating a duplicate.
    """
    return hashlib.sha256(data).hexdigest()[:16]


class IngestionPipeline:
    """Takes an uploaded file and stores its searchable chunks."""

    def __init__(
        self,
        settings: Settings,
        store: VectorStore,
        embed_fn: Callable[[list[str]], list[list[float]]],
    ) -> None:
        self.settings = settings
        self.store = store
        self.embed_fn = embed_fn

    def ingest(self, filename: str, data: bytes) -> UploadResponse:
        """Run the whole upload process for one file and report how many chunks were stored."""
        segments = [
            Segment(page_or_slide=s.page_or_slide, section=clean_text(s.section), text=clean_text(s.text))
            for s in parse(filename, data)
        ]
        segments = [s for s in segments if s.text]
        chunks = chunk_segments(segments, self.settings.chunk_tokens, self.settings.chunk_overlap)
        if not chunks:
            raise ParseError("The document contains no extractable text.")

        # Embed in batches, so a big document does not become one huge request.
        embeddings: list[list[float]] = []
        for i in range(0, len(chunks), EMBED_BATCH):
            embeddings.extend(self.embed_fn([c.text for c in chunks[i : i + EMBED_BATCH]]))

        doc_id = make_doc_id(data)
        self.store.delete(doc_id)  # replace on re-upload
        self.store.add(doc_id, filename, chunks, embeddings)
        return UploadResponse(
            doc_id=doc_id,
            filename=filename,
            chunks=len(chunks),
            pages=len({c.page_or_slide for c in chunks}),
        )
