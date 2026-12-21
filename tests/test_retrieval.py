import pytest
from app.agents.retriever import Retriever
from app.ingestion.pipeline import IngestionPipeline
from app.store.vectorstore import VectorStore
from tests import samples

# Keyword-axis embedder: deterministic, no model needed. A tiny constant on the last
# axis keeps every vector non-zero; keyword-free chunks only match keyword-free queries.
TOPICS = [
    ("cost", "price", "pricing", "euro", "subscription"),
    ("launch", "roadmap", "q3"),
    ("engineer", "designer", "team", "hiring"),
    ("weather", "paris"),  # topic absent from every document
]


def fake_embed(texts: list[str]) -> list[list[float]]:
    out = []
    for t in texts:
        low = t.lower()
        out.append([float(sum(low.count(w) for w in ws)) for ws in TOPICS] + [0.01])
    return out


@pytest.fixture
def env(make_settings, tmp_path):
    settings = make_settings(CHROMA_DIR=str(tmp_path / "chroma"), MIN_SIMILARITY="0.35")
    store = VectorStore(settings)
    pipeline = IngestionPipeline(settings, store, fake_embed)
    retriever = Retriever(settings, store, fake_embed)
    return settings, store, pipeline, retriever


def test_known_question_finds_right_chunk(env):
    _, _, pipeline, retriever = env
    docx = pipeline.ingest("handbook.docx", samples.make_docx())
    pptx = pipeline.ingest("deck.pptx", samples.make_pptx())

    res = retriever.retrieve(["How much does the subscription cost?"])
    top = res.chunks[0]
    assert top.filename == "handbook.docx" and top.doc_id == docx.doc_id
    assert top.page_or_slide == 3 and top.section == "Pricing"
    assert "42 euros" in top.text and top.similarity > 0.9

    res = retriever.retrieve(["When is the launch?"])
    assert (res.chunks[0].filename, res.chunks[0].page_or_slide) == ("deck.pptx", 1)
    assert res.chunks[0].doc_id == pptx.doc_id


def test_off_topic_is_dropped_and_refused(env):
    _, _, pipeline, retriever = env
    pipeline.ingest("handbook.docx", samples.make_docx())
    res = retriever.retrieve(["What is the weather in Paris?"])
    assert res.chunks == [] and res.refused
    assert res.trace.candidates > 0 and res.trace.dropped_below_threshold == res.trace.candidates


def test_merge_and_dedupe_across_sub_queries(env):
    _, _, pipeline, retriever = env
    pipeline.ingest("handbook.docx", samples.make_docx())
    pipeline.ingest("deck.pptx", samples.make_pptx())
    res = retriever.retrieve(["subscription cost", "monthly price", "who is on the team?"])
    ids = [c.chunk_id for c in res.chunks]
    assert len(ids) == len(set(ids))  # each chunk once even though two queries hit it
    assert {(c.filename, c.page_or_slide) for c in res.chunks} == {("handbook.docx", 3), ("deck.pptx", 2)}
    assert [c.similarity for c in res.chunks] == sorted((c.similarity for c in res.chunks), reverse=True)


def test_doc_ids_filter(env):
    _, _, pipeline, retriever = env
    a = pipeline.ingest("handbook.docx", samples.make_docx())
    b = pipeline.ingest("deck.pptx", samples.make_pptx())
    q = ["subscription cost and team size"]
    assert {c.doc_id for c in retriever.retrieve(q).chunks} == {a.doc_id, b.doc_id}
    assert {c.doc_id for c in retriever.retrieve(q, [b.doc_id]).chunks} == {b.doc_id}


def test_empty_store_refuses_cleanly(env):
    _, _, _, retriever = env
    res = retriever.retrieve(["anything"])
    assert res.refused and res.trace.candidates == 0
    assert retriever.retrieve([]).refused
