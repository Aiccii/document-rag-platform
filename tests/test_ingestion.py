import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import get_pipeline, get_store, router
from app.ingestion.chunker import chunk_segments, count_tokens
from app.ingestion.parsers import ParseError, ScannedPdfError, UnsupportedFormatError, parse
from app.ingestion.pipeline import IngestionPipeline
from app.schemas import Segment
from app.store.vectorstore import VectorStore
from tests import samples


def loc(segments):
    return [(s.page_or_slide, s.section) for s in segments]


# ---- parsers: correct page/slide metadata per type ----


def test_pdf_pages():
    segs = parse("a.pdf", samples.make_pdf(["First page text", "Second page text", "Third"]))
    assert [(s.page_or_slide, s.text) for s in segs] == [
        (1, "First page text"), (2, "Second page text"), (3, "Third"),
    ]


def test_pdf_scanned_raises_clear_error():
    with pytest.raises(ScannedPdfError, match="OCR"):
        parse("scan.pdf", samples.make_blank_pdf())


def test_pdf_corrupt():
    with pytest.raises(ParseError):
        parse("bad.pdf", b"not a pdf")


def test_docx_sections():
    segs = parse("a.docx", samples.make_docx())
    assert loc(segs) == [(1, ""), (2, "Introduction"), (3, "Pricing")]
    assert "42 euros" in segs[2].text and "Basic | 42" in segs[2].text


def test_pptx_slides_with_notes_and_title():
    segs = parse("a.pptx", samples.make_pptx())
    assert loc(segs) == [(1, "Roadmap"), (2, "Team")]
    assert "Launch planned for Q3." in segs[0].text
    assert "Three engineers" in segs[1].text and "Mention hiring plans." in segs[1].text


def test_html_sections_skip_script_and_nav():
    segs = parse("a.html", samples.HTML)
    assert loc(segs) == [(1, ""), (2, "Installation"), (3, "Configuration")]
    joined = "\n".join(s.text for s in segs)
    assert "secret" not in joined and "Home | About" not in joined
    assert "Intro paragraph with bold text." in segs[0].text
    assert "Step one" in segs[1].text and "Step two" in segs[1].text
    assert "Set the API_KEY variable." in segs[2].text


def test_unsupported_extension():
    with pytest.raises(UnsupportedFormatError):
        parse("a.txt", b"hello")


# ---- chunker ----


def test_chunker_size_overlap_and_boundaries():
    words = " ".join(f"word{i}" for i in range(300))
    segs = [Segment(page_or_slide=1, text=words), Segment(page_or_slide=2, text="short page")]
    chunks = chunk_segments(segs, chunk_tokens=100, overlap=20)
    p1 = [c for c in chunks if c.page_or_slide == 1]
    assert len(p1) > 2
    assert all(count_tokens(c.text) <= 100 for c in chunks)
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    # a short segment stays a single chunk on its own page
    assert [c.text for c in chunks if c.page_or_slide == 2] == ["short page"]
    # overlap: consecutive chunks of the same page share text
    assert set(p1[0].text.split()[-5:]) & set(p1[1].text.split())


def test_chunker_rejects_bad_overlap():
    with pytest.raises(ValueError):
        chunk_segments([Segment(page_or_slide=1, text="x")], 10, 10)


# ---- pipeline + API (fake embeddings, real Chroma in tmp dir) ----


def fake_embed(texts):
    return [[float(len(t) % 7), 1.0, 0.5] for t in texts]


@pytest.fixture
def api(make_settings, tmp_path):
    settings = make_settings(CHROMA_DIR=str(tmp_path / "chroma"))
    store = VectorStore(settings)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_pipeline] = lambda: IngestionPipeline(settings, store, fake_embed)
    return TestClient(app), store


def upload(client, name, data):
    return client.post("/documents", files={"file": (name, data)})


def test_upload_list_delete(api):
    client, store = api
    r = upload(client, "deck.pptx", samples.make_pptx())
    assert r.status_code == 200
    body = r.json()
    assert body["chunks"] == 2 and body["pages"] == 2 and body["filename"] == "deck.pptx"

    docs = client.get("/documents").json()
    assert docs == [body]

    # stored metadata carries the citation fields
    metas = store._col.get(include=["metadatas"])["metadatas"]
    assert {m["page_or_slide"] for m in metas} == {1, 2}
    assert all(set(m) == {"doc_id", "filename", "page_or_slide", "section", "chunk_index"} for m in metas)

    assert client.delete(f"/documents/{body['doc_id']}").status_code == 200
    assert client.get("/documents").json() == []
    assert client.delete(f"/documents/{body['doc_id']}").status_code == 404


def test_reupload_replaces_instead_of_duplicating(api):
    client, _ = api
    data = samples.make_docx()
    a = upload(client, "a.docx", data).json()
    b = upload(client, "a.docx", data).json()
    assert a["doc_id"] == b["doc_id"]
    assert len(client.get("/documents").json()) == 1


@pytest.mark.parametrize(
    "name,data",
    [
        ("a.pdf", samples.make_pdf(["p1", "p2"])),
        ("a.docx", samples.make_docx()),
        ("a.pptx", samples.make_pptx()),
        ("a.html", samples.HTML),
    ],
)
def test_all_types_through_api(api, name, data):
    client, _ = api
    r = upload(client, name, data)
    assert r.status_code == 200 and r.json()["chunks"] >= 2


def test_api_errors(api):
    client, _ = api
    assert upload(client, "a.txt", b"hi").status_code == 415
    r = upload(client, "scan.pdf", samples.make_blank_pdf())
    assert r.status_code == 422 and "OCR" in r.json()["detail"]
