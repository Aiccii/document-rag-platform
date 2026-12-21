import json

import pytest

from app.agents.answerer import Answerer
from app.agents.orchestrator import REFUSALS, Orchestrator
from app.agents.planner import MAX_SUB_QUERIES, Planner
from app.agents.retriever import Retriever
from app.agents.verifier import Verifier
from app.ingestion.pipeline import IngestionPipeline
from app.schemas import AskRequest
from app.store.vectorstore import VectorStore
from tests import samples
from tests.fakes import ScriptedChat
from tests.test_retrieval import fake_embed


def plan(language: str, *subs: str) -> str:
    return json.dumps({"language": language, "sub_queries": list(subs)})


def answer(*claims: tuple[str, list[str]]) -> str:
    return json.dumps(
        {"answer": " ".join(t for t, _ in claims), "claims": [{"text": t, "chunk_ids": ids} for t, ids in claims]}
    )


def verdicts(*flags: bool) -> str:
    return json.dumps({"verdicts": [{"claim_index": i, "supported": f, "reason": "r"} for i, f in enumerate(flags)]})


@pytest.fixture
def env(make_settings, tmp_path):
    settings = make_settings(CHROMA_DIR=str(tmp_path / "chroma"))
    store = VectorStore(settings)
    pipeline = IngestionPipeline(settings, store, fake_embed)
    docx = pipeline.ingest("handbook.docx", samples.make_docx())
    pptx = pipeline.ingest("deck.pptx", samples.make_pptx())
    retriever = Retriever(settings, store, fake_embed)

    def build(chat: ScriptedChat) -> Orchestrator:
        return Orchestrator(Planner(settings, chat), retriever, Answerer(settings, chat), Verifier(settings, chat))

    return build, docx.doc_id, pptx.doc_id


ASK = AskRequest(question="What does the subscription cost?")


def test_multipart_question_is_split_and_all_sub_queries_retrieved(env):
    build, docx, pptx = env
    chat = ScriptedChat(
        answer(("It costs 42 euros.", [f"{docx}:2"]), ("The team has three engineers.", [f"{pptx}:1"])),
        planner=[plan("en", "subscription cost", "who is on the team")],
    )
    res = build(chat).ask(AskRequest(question="What does it cost and who is on the team?"))
    assert res.trace.retrieval.sub_queries == ["subscription cost", "who is on the team"]
    assert {c.filename for c in res.claims[0].citations} | {c.filename for c in res.claims[1].citations} == {
        "handbook.docx", "deck.pptx",
    }
    assert not res.refused and res.trace.language == "en"


def test_planner_caps_sub_queries_and_drops_blanks(make_settings):
    chat = ScriptedChat(planner=[plan("en", "a", " ", "b", "c", "d", "e", "f")])
    out, _ = Planner(make_settings(), chat).plan("q")
    assert out.sub_queries == ["a", "b", "c", "d"] and len(out.sub_queries) == MAX_SUB_QUERIES


def test_unsupported_language_goes_through_retry(make_settings):
    chat = ScriptedChat(planner=[plan("fr", "x"), plan("nl", "x")])
    out, usage = Planner(make_settings(), chat).plan("q")
    assert out.language == "nl" and len(usage) == 2


def test_dutch_question_gets_dutch_language_and_refusal(env):
    build, _, _ = env
    chat = ScriptedChat(planner=[plan("nl", "weather in Paris")])
    res = build(chat).ask(AskRequest(question="Wat is het weer in Parijs?"))
    assert res.refused and res.answer == REFUSALS["nl"] and res.trace.language == "nl"


def test_language_is_passed_to_answerer(env):
    build, docx, _ = env
    chat = ScriptedChat(answer(("Het kost 42 euro.", [f"{docx}:2"])), planner=[plan("nl", "subscription cost")])
    build(chat).ask(AskRequest(question="Wat kost het abonnement?"))
    assert "Answer in Dutch" in chat.calls_for("answerer")[0]["messages"][1].content


def test_off_topic_question_is_refused_without_answerer_or_verifier(env):
    build, _, _ = env
    chat = ScriptedChat(planner=[plan("en", "weather in Paris")])
    res = build(chat).ask(AskRequest(question="What is the weather in Paris?"))
    assert res.refused and res.answer == REFUSALS["en"] and res.claims == []
    assert chat.calls_for("answerer") == [] and chat.calls_for("verifier") == []


def test_unsupported_claim_removed_by_verifier(env):
    build, docx, _ = env
    chat = ScriptedChat(
        answer(("It costs 42 euros.", [f"{docx}:2"]), ("It costs 10 euros.", [f"{docx}:2"])),
        verifier=[verdicts(True, False)],
    )
    res = build(chat).ask(ASK)
    assert [c.text for c in res.claims] == ["It costs 42 euros."]
    assert res.answer == "It costs 42 euros." and res.trace.verifier_dropped == 1


def test_all_claims_unsupported_means_refusal(env):
    build, docx, _ = env
    chat = ScriptedChat(answer(("It costs 10 euros.", [f"{docx}:2"])), verifier=[verdicts(False)])
    res = build(chat).ask(ASK)
    assert res.refused and res.answer == REFUSALS["en"] and res.citations == []


def test_claim_without_verdict_counts_as_unsupported(env):
    build, docx, _ = env
    chat = ScriptedChat(
        answer(("It costs 42 euros.", [f"{docx}:2"]), ("Extra claim.", [f"{docx}:2"])),
        verifier=[verdicts(True)],  # no verdict for claim 1
    )
    res = build(chat).ask(ASK)
    assert [c.text for c in res.claims] == ["It costs 42 euros."]


def test_verifier_receives_cited_chunk_text(env):
    build, docx, _ = env
    chat = ScriptedChat(answer(("It costs 42 euros.", [f"{docx}:2"])))
    build(chat).ask(ASK)
    msg = chat.calls_for("verifier")[0]["messages"][-1].content
    assert "Claim 0: It costs 42 euros." in msg and "subscription costs 42 euros" in msg
    assert chat.calls_for("verifier")[0]["model"] == "m-ver"


def test_verifier_failure_fails_closed(env):
    build, docx, _ = env
    chat = ScriptedChat(answer(("It costs 42 euros.", [f"{docx}:2"])), verifier=["garbage", "still garbage"])
    res = build(chat).ask(ASK)
    assert res.refused and res.claims == [] and res.trace.verifier_failed


def test_invalid_citation_never_reaches_verifier(env):
    build, _, _ = env
    chat = ScriptedChat(answer(("Made up.", ["nope:1"])))
    res = build(chat).ask(ASK)
    assert res.refused and chat.calls_for("verifier") == []


def test_planner_failure_falls_back_to_raw_question(env):
    build, docx, _ = env
    chat = ScriptedChat(answer(("It costs 42 euros.", [f"{docx}:2"])), planner=["bad", "bad"])
    res = build(chat).ask(ASK)
    assert not res.refused and res.trace.planner_fallback and res.trace.language is None
    assert res.trace.retrieval.sub_queries == [ASK.question]


def test_verifier_sees_source_label_with_each_chunk() -> None:
    """Context that lives only in metadata (the year in a filename) must reach the Verifier."""
    from app.agents.verifier import format_claims
    from app.schemas import Claim, RetrievedChunk

    chunk = RetrievedChunk(
        chunk_id="d1:0", doc_id="d1", filename="travel_policy_2025.pdf", page_or_slide=2,
        section="Expenses", text="Reports are due within 30 days.", similarity=0.9,
    )
    text = format_claims([Claim(text="In 2025 reports are due in 30 days.", chunk_ids=["d1:0"])], [chunk])
    assert "travel_policy_2025.pdf" in text and "page/slide 2" in text and "Expenses" in text
