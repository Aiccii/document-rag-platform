"""The shapes of all the data in the app: what goes in and out of the API, and what the
agents return. Each class below is a Pydantic model. It checks the data has the right fields
and types, and rejects it if not.

Note: the five classes that the agents fill in (Claim, AnswerOutput, PlannerOutput,
ClaimVerdict, VerifierOutput) are sent to the model as a template to follow. They are
described with comments, not docstrings, so that this explanation is not sent along.
"""

from typing import Literal

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    """One message in a chat with the model. role is "system", "user" or "assistant"."""

    role: str
    content: str


class ChatResult(BaseModel):
    """What the model sent back, plus how many tokens it used and how long it took."""

    text: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: float


class BackendStatus(BaseModel):
    """Whether one model service (chat or embedding) can be reached."""

    role: str  # "chat" | "embedding"
    provider: str
    base_url: str
    models: list[str]
    reachable: bool
    error: str | None = None


class HealthResponse(BaseModel):
    """The reply of the /health check."""

    status: str  # "ok" | "degraded"
    backends: list[BackendStatus]


class Segment(BaseModel):
    """One page, slide or section of a document, with its text.

    page_or_slide is the page number (PDF), slide number (PPTX) or section number (DOCX, HTML).
    """

    page_or_slide: int
    section: str = ""
    text: str


class Chunk(BaseModel):
    """A small piece of a document, ready to be embedded and stored."""

    text: str
    page_or_slide: int
    section: str = ""
    chunk_index: int


class DocumentInfo(BaseModel):
    """A stored document: its id, file name, and how many chunks and pages it has."""

    doc_id: str
    filename: str
    chunks: int
    pages: int


class UploadResponse(DocumentInfo):
    """The reply after an upload. Same details as DocumentInfo."""

    pass


class RetrievedChunk(BaseModel):
    """A chunk found by a search. similarity says how close it is to the question (1 = identical)."""

    chunk_id: str
    doc_id: str
    filename: str
    page_or_slide: int
    section: str = ""
    text: str
    similarity: float


class RetrievalTrace(BaseModel):
    """Numbers about one search, for debugging and the details panel."""

    sub_queries: list[str]
    candidates: int  # different chunks found, before weak ones were thrown away
    dropped_below_threshold: int
    kept: int
    min_similarity: float
    latency_ms: float


class RetrievalResult(BaseModel):
    """The chunks that passed the similarity check, plus the numbers about the search."""

    chunks: list[RetrievedChunk]
    trace: RetrievalTrace

    @property
    def refused(self) -> bool:
        """True when nothing similar enough was found, so there is nothing to answer from."""
        return not self.chunks


class AskRequest(BaseModel):
    """A question. doc_ids can limit the search to some documents."""

    question: str = Field(min_length=1)
    doc_ids: list[str] | None = None  # leave empty to search all documents


# One statement of the answer, with the ids of the chunks that support it.
class Claim(BaseModel):
    text: str
    chunk_ids: list[str] = Field(default_factory=list)


class AnswerOutput(BaseModel):
    """Answerer output. Empty claims means 'cannot answer from these chunks'."""

    answer: str = ""
    claims: list[Claim] = Field(default_factory=list)


# What the Planner returns: the question's language and the searches to run.
class PlannerOutput(BaseModel):
    language: Literal["nl", "en"]
    sub_queries: list[str] = Field(min_length=1)


# The Verifier's decision on one claim (claim_index is its position in the list).
class ClaimVerdict(BaseModel):
    claim_index: int
    supported: bool
    reason: str = ""


# What the Verifier returns: one verdict per claim.
class VerifierOutput(BaseModel):
    verdicts: list[ClaimVerdict]


class Citation(BaseModel):
    """A source shown to the user: file, page, section and a short preview of the text."""

    filename: str
    page: int  # page (PDF), slide (PPTX), or section number (DOCX, HTML)
    section: str = ""
    snippet: str


class CitedClaim(BaseModel):
    """One verified statement of the answer, with the sources that back it up."""

    text: str
    citations: list[Citation]


class LLMUsage(BaseModel):
    """The cost of one model call: which agent, which model, tokens used, and time taken."""

    agent: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: float


class AskTrace(BaseModel):
    """What happened while answering: what was found, which calls were made, what was dropped."""

    retrieval: RetrievalTrace
    retrieved_chunks: list[RetrievedChunk]
    llm_calls: list[LLMUsage]
    language: str | None = None  # detected by the Planner; empty if the Planner failed
    planner_fallback: bool = False  # the Planner failed, so we searched with the question as typed
    dropped_claims: int = 0  # claims removed because they cited a chunk we never retrieved
    verifier_dropped: int = 0  # claims removed because the Verifier said the sources do not support them
    verifier_failed: bool = False  # the Verifier gave an unusable reply, so we refused to be safe
    latency_ms: float


class AskResponse(BaseModel):
    """The full reply to a question.

    answer is the text to show. claims are the same answer split into verified statements.
    refused is True when we could not answer from the documents.
    """

    answer: str
    claims: list[CitedClaim]
    citations: list[Citation]
    refused: bool
    trace: AskTrace
