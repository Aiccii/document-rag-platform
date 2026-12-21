import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agents.answerer import Answerer
from app.agents.base import AgentOutputError
from app.agents.orchestrator import REFUSAL, Orchestrator
from app.agents.planner import Planner
from app.agents.retriever import Retriever
from app.agents.verifier import Verifier
from app.api.routes import get_orchestrator, get_pipeline, get_store, router
from app.ingestion.pipeline import IngestionPipeline
from app.schemas import AskRequest
from app.store.vectorstore import VectorStore
from tests import samples
from tests.fakes import ScriptedChat
from tests.test_retrieval import fake_embed


def reply(answer: str, claims: list[tuple[str, list[str]]]) -> str:
    return json.dumps({"answer": answer, "claims": [{"text": t, "chunk_ids": ids} for t, ids in claims]})


@pytest.fixture
def env(make_settings, tmp_path):
    settings = make_settings(CHROMA_DIR=str(tmp_path / "chroma"))
    store = VectorStore(settings)
    pipeline = IngestionPipeline(settings, store, fake_embed)
    doc = pipeline.ingest("handbook.docx", samples.make_docx())
    retriever = Retriever(settings, store, fake_embed)

    def build(chat: ScriptedChat) -> Orchestrator:
        return Orchestrator(Planner(settings, chat), retriever, Answerer(settings, chat), Verifier(settings, chat))

    return settings, store, pipeline, build, doc


PRICE_ID = lambda doc: f"{doc.doc_id}:2"  # noqa: E731  (third section = "Pricing")


def test_every_claim_cites_a_retrieved_chunk(env):
    _, _, _, build, doc = env
    chat = ScriptedChat(reply("It costs 42 euros per month.", [("It costs 42 euros per month.", [PRICE_ID(doc)])]))
    res = build(chat).ask(AskRequest(question="What does the subscription cost?"))

    retrieved = {c.chunk_id for c in res.trace.retrieved_chunks}
    assert not res.refused and res.claims
    for claim in res.claims:
        assert claim.citations
    assert PRICE_ID(doc) in retrieved
    cit = res.citations[0]
    assert (cit.filename, cit.page, cit.section) == ("handbook.docx", 3, "Pricing")
    assert "42 euros" in cit.snippet
    assert res.answer == "It costs 42 euros per month."
    # LLM call is traced and uses the answer model with JSON mode
    assert [u.agent for u in res.trace.llm_calls] == ["planner", "answerer", "verifier"]
    call = chat.calls_for("answerer")[0]
    assert call["model"] == "m-ans" and call["json_mode"]
    assert PRICE_ID(doc) in call["messages"][1].content


def test_claim_citing_unretrieved_chunk_is_dropped_and_answer_rebuilt(env):
    _, _, _, build, doc = env
    chat = ScriptedChat(
        reply(
            "It costs 42 euros. Support is free.",
            [("It costs 42 euros.", [PRICE_ID(doc)]), ("Support is free.", ["deadbeef:99"])],
        )
    )
    res = build(chat).ask(AskRequest(question="What does the subscription cost?"))
    assert res.answer == "It costs 42 euros."
    assert [c.text for c in res.claims] == ["It costs 42 euros."]
    assert res.trace.dropped_claims == 1


def test_claim_without_citation_is_dropped_and_all_invalid_means_refusal(env):
    _, _, _, build, _ = env
    chat = ScriptedChat(reply("Made up.", [("Made up.", []), ("Also made up.", ["nope:1"])]))
    res = build(chat).ask(AskRequest(question="What does the subscription cost?"))
    assert res.refused and res.answer == REFUSAL and res.claims == [] and res.citations == []
    assert res.trace.dropped_claims == 2


def test_model_says_it_cannot_answer(env):
    _, _, _, build, _ = env
    res = build(ScriptedChat(reply("", []))).ask(AskRequest(question="What does the subscription cost?"))
    assert res.refused and res.answer == REFUSAL


def test_empty_retrieval_never_calls_the_llm(env):
    _, _, _, build, _ = env
    chat = ScriptedChat()
    res = build(chat).ask(AskRequest(question="weather in Paris"))
    assert res.refused and res.answer == REFUSAL
    assert chat.calls_for("answerer") == [] and chat.calls_for("verifier") == []
    assert [u.agent for u in res.trace.llm_calls] == ["planner"]


def test_invalid_json_is_retried_once(env):
    _, _, _, build, doc = env
    good = reply("42 euros.", [("42 euros.", [PRICE_ID(doc)])])
    chat = ScriptedChat("not json at all", good)
    res = build(chat).ask(AskRequest(question="What does the subscription cost?"))
    calls = chat.calls_for("answerer")
    assert not res.refused and len(calls) == 2
    assert [u.agent for u in res.trace.llm_calls].count("answerer") == 2
    assert "not valid JSON" in calls[1]["messages"][-1].content


def test_json_in_code_fence_is_accepted(env):
    _, _, _, build, doc = env
    chat = ScriptedChat("```json\n" + reply("42.", [("42.", [PRICE_ID(doc)])]) + "\n```")
    assert not build(chat).ask(AskRequest(question="What does the subscription cost?")).refused


def test_invalid_json_twice_fails_cleanly(env):
    _, _, _, build, _ = env
    with pytest.raises(AgentOutputError):
        build(ScriptedChat("nope", '{"answer": 5, "claims": "x"}')).ask(
            AskRequest(question="What does the subscription cost?")
        )


def test_ask_endpoint(env):
    _, store, pipeline, build, doc = env
    good = reply("42 euros.", [("42 euros.", [PRICE_ID(doc)])])
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    chats = iter([ScriptedChat(good), ScriptedChat("bad", "bad"), ScriptedChat(), ScriptedChat()])
    app.dependency_overrides[get_orchestrator] = lambda: build(next(chats))
    client = TestClient(app)

    body = client.post("/ask", json={"question": "What does the subscription cost?"}).json()
    assert body["refused"] is False and body["citations"][0]["filename"] == "handbook.docx"
    assert body["claims"][0]["citations"][0]["page"] == 3

    r = client.post("/ask", json={"question": "What does the subscription cost?"})
    assert r.status_code == 502 and "invalid JSON" in r.json()["detail"]

    body = client.post("/ask", json={"question": "weather in Paris"}).json()
    assert body["refused"] is True and body["answer"] == REFUSAL
    assert client.post("/ask", json={"question": ""}).status_code == 422
