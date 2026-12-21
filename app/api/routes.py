"""The web API: every URL the app answers on (upload, list, delete, ask, health)."""

import json
import logging
import queue
import threading
from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from app.config import get_settings
from app.agents.answerer import Answerer
from app.agents.base import AgentOutputError
from app.agents.orchestrator import Orchestrator
from app.agents.planner import Planner
from app.agents.retriever import Retriever
from app.agents.verifier import Verifier
from app.ingestion.parsers import SUPPORTED_EXTENSIONS, ParseError, UnsupportedFormatError
from app.ingestion.pipeline import IngestionPipeline
from app.llm.client import LLMBackendError, LLMClient, get_client
from app.schemas import AskRequest, AskResponse, DocumentInfo, HealthResponse, UploadResponse
from app.store.vectorstore import VectorStore

router = APIRouter()
logger = logging.getLogger("app.api")


@lru_cache
def get_store() -> VectorStore:
    """The one shared database connection. It is created the first time it is needed."""
    return VectorStore(get_settings())


def get_pipeline(
    store: VectorStore = Depends(get_store), client: LLMClient = Depends(get_client)
) -> IngestionPipeline:
    """Builds the upload process. FastAPI calls this for us when a route asks for it."""
    return IngestionPipeline(get_settings(), store, client.embed)


def get_orchestrator(
    store: VectorStore = Depends(get_store), client: LLMClient = Depends(get_client)
) -> Orchestrator:
    """Builds the question-answering flow with all four steps wired together."""
    settings = get_settings()
    return Orchestrator(
        Planner(settings, client.chat),
        Retriever(settings, store, client.embed),
        Answerer(settings, client.chat),
        Verifier(settings, client.chat),
    )


@router.get("/health", response_model=HealthResponse)
def health(client: LLMClient = Depends(get_client)) -> HealthResponse:
    """Is the app running, and can it reach the chat and embedding models?"""
    backends = [client.check_chat(), client.check_embedding()]
    ok = all(b.reachable for b in backends)
    return HealthResponse(status="ok" if ok else "degraded", backends=backends)


@router.post("/documents", response_model=UploadResponse)
def upload_document(file: UploadFile, pipeline: IngestionPipeline = Depends(get_pipeline)) -> UploadResponse:
    """Upload a PDF, DOCX, PPTX or HTML file. It is read, cut up and stored so we can search it."""
    filename = file.filename or ""
    try:
        return pipeline.ingest(filename, file.file.read())
    # Each kind of problem gets its own error code, so the caller knows what went wrong.
    except UnsupportedFormatError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    except ParseError as exc:  # includes ScannedPdfError
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except LLMBackendError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/documents", response_model=list[DocumentInfo])
def list_documents(store: VectorStore = Depends(get_store)) -> list[DocumentInfo]:
    """List the uploaded documents."""
    return store.list_documents()


@router.delete("/documents/{doc_id}")
def delete_document(doc_id: str, store: VectorStore = Depends(get_store)) -> dict[str, int | str]:
    """Delete one document and all its chunks."""
    removed = store.delete(doc_id)
    if removed == 0:
        raise HTTPException(status_code=404, detail=f"Document '{doc_id}' not found")
    return {"doc_id": doc_id, "chunks_removed": removed}


@router.post("/ask", response_model=AskResponse)
def ask(req: AskRequest, orchestrator: Orchestrator = Depends(get_orchestrator)) -> AskResponse:
    """Ask a question. You get the answer once it is completely ready."""
    try:
        return orchestrator.ask(req)
    except (LLMBackendError, AgentOutputError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/ask/stream")
def ask_stream(req: AskRequest, orchestrator: Orchestrator = Depends(get_orchestrator)) -> StreamingResponse:
    """Same as POST /ask, but you get progress while it works.

    It sends "server-sent events" (a stream of small messages): one `stage` message as each step
    starts, then one `result` message with the answer, or one `error` message if something failed.
    """
    events: queue.Queue[tuple[str, dict] | None] = queue.Queue()

    # The question runs in a separate thread and drops messages in this queue.
    # The stream below reads the queue and sends each message to the browser.
    def work() -> None:
        try:
            resp = orchestrator.ask(req, on_stage=lambda name: events.put(("stage", {"stage": name})))
            events.put(("result", resp.model_dump(mode="json")))
        except (LLMBackendError, AgentOutputError) as exc:
            events.put(("error", {"detail": str(exc)}))
        except Exception:  # noqa: BLE001 - never leave the client hanging
            logger.exception("ask/stream failed")
            events.put(("error", {"detail": "Internal error while answering. See the server log."}))
        finally:
            events.put(None)  # None means "no more messages", so the stream can end

    threading.Thread(target=work, daemon=True).start()

    def stream():
        while (item := events.get()) is not None:
            name, data = item
            yield f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        stream(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
