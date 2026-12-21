"""Cuts document text into chunks (small pieces) so we can search them.

Why: a whole document is too long to hand to the model, and a search works best on short
pieces. We measure length in tokens (roughly three quarters of a word). Neighbouring chunks
overlap a little, so a sentence at the edge is not cut off from its context.

A chunk never crosses a page, slide or section boundary. So every chunk has exactly one page
number, which is what we cite."""

from functools import lru_cache

import tiktoken

from app.schemas import Chunk, Segment


@lru_cache
def _encoding() -> tiktoken.Encoding:
    """The tokenizer, loaded once and reused."""
    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    """How many tokens a text has."""
    return len(_encoding().encode(text))


def chunk_segments(segments: list[Segment], chunk_tokens: int, overlap: int) -> list[Chunk]:
    """Cut each page/slide/section into chunks of at most `chunk_tokens` tokens.

    `overlap` is how many tokens each chunk shares with the one before it.
    """
    if not 0 <= overlap < chunk_tokens:
        raise ValueError("overlap must satisfy 0 <= overlap < chunk_tokens")
    enc = _encoding()
    step = chunk_tokens - overlap  # how far we move forward for each new chunk
    chunks: list[Chunk] = []
    for seg in segments:
        tokens = enc.encode(seg.text)
        start = 0
        while tokens:
            end = min(start + chunk_tokens, len(tokens))
            text = enc.decode(tokens[start:end]).strip()
            if text:
                chunks.append(
                    Chunk(
                        text=text,
                        page_or_slide=seg.page_or_slide,
                        section=seg.section,
                        chunk_index=len(chunks),
                    )
                )
            if end == len(tokens):  # reached the end of this page, stop
                break
            start += step
    return chunks
