import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agents.answerer import Answerer
from app.agents.orchestrator import REFUSAL, Orchestrator
from app.agents.planner import Planner
from app.agents.retriever import Retriever
from app.agents.verifier import Verifier
from app.api.frontend import mount_frontend
from app.api.routes import get_orchestrator, get_store, router
from app.ingestion.pipeline import IngestionPipeline
from app.store.vectorstore import VectorStore
from tests import samples
from tests.fakes import ScriptedChat
from tests.test_retrieval import fake_embed


def parse_sse(text: str) -> list[tuple[str, dict]]:
    out = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        out.append((lines["event"], json.loads(lines["data"])))
    return out


@pytest.fixture
def api(make_settings, tmp_path):
    settings = make_settings(CHROMA_DIR=str(tmp_path / "chroma"))
    store = VectorStore(settings)
    doc = IngestionPipeline(settings, store, fake_embed).ingest("handbook.docx", samples.make_docx())
    retriever = Retriever(settings, store, fake_embed)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_store] = lambda: store

    def use(chat: ScriptedChat) -> TestClient:
        app.dependency_overrides[get_orchestrator] = lambda: Orchestrator(
            Planner(settings, chat), retriever, Answerer(settings, chat), Verifier(settings, chat)
        )
        return TestClient(app)

    return use, doc


def claim_reply(doc_id: str) -> str:
    return json.dumps({"answer": "42 euros.", "claims": [{"text": "It costs 42 euros.", "chunk_ids": [f"{doc_id}:2"]}]})


def test_stream_sends_stages_then_result(api):
    use, doc = api
    r = use(ScriptedChat(claim_reply(doc.doc_id))).post("/ask/stream", json={"question": "What does the subscription cost?"})
    assert r.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(r.text)
    assert [e for e, _ in events] == ["stage"] * 4 + ["result"]
    assert [d["stage"] for e, d in events if e == "stage"] == ["planning", "retrieving", "answering", "verifying"]
    result = events[-1][1]
    assert result["refused"] is False and result["claims"][0]["citations"][0]["filename"] == "handbook.docx"


def test_stream_refusal_skips_answer_and_verify_stages(api):
    use, _ = api
    events = parse_sse(use(ScriptedChat()).post("/ask/stream", json={"question": "weather in Paris"}).text)
    assert [d["stage"] for e, d in events if e == "stage"] == ["planning", "retrieving"]
    assert events[-1][0] == "result" and events[-1][1]["refused"] is True and events[-1][1]["answer"] == REFUSAL


def test_stream_reports_agent_failure_as_error_event(api):
    use, _ = api
    events = parse_sse(use(ScriptedChat("bad", "bad")).post("/ask/stream", json={"question": "What does the subscription cost?"}).text)
    assert events[-1][0] == "error" and "invalid JSON" in events[-1][1]["detail"]


def test_stream_rejects_empty_question(api):
    use, _ = api
    assert use(ScriptedChat()).post("/ask/stream", json={"question": ""}).status_code == 422


def test_frontend_is_served_but_api_and_docs_keep_priority(tmp_path):
    (tmp_path / "index.html").write_text("<html><body>chat ui</body></html>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    app = FastAPI()
    app.include_router(router)
    assert mount_frontend(app, tmp_path) is True
    app.dependency_overrides[get_store] = lambda: type("S", (), {"list_documents": lambda self: []})()
    c = TestClient(app)
    assert "chat ui" in c.get("/").text
    assert c.get("/assets/app.js").status_code == 200
    assert c.get("/documents").json() == []  # API route, not the UI
    assert c.get("/docs").status_code == 200


def test_missing_frontend_dir_is_not_an_error(tmp_path):
    app = FastAPI()
    assert mount_frontend(app, tmp_path / "nope") is False
