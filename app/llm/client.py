"""The one place where the app talks to a model.

Every chat request and every embedding request in the project goes through this file, and
nowhere else. That is why switching from a local model to OpenAI, Azure or Gemini only needs a
setting change. This file also logs each call, spaces calls out to respect a request limit,
retries when the service says "too many requests", and remembers embeddings it has already made."""

import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from functools import lru_cache
from typing import TypeVar

import httpx
from openai import APIStatusError, AzureOpenAI, OpenAI, OpenAIError, RateLimitError

from app.config import Settings, get_settings
from app.schemas import BackendStatus, ChatMessage, ChatResult

logger = logging.getLogger("app.llm")


class LLMBackendError(RuntimeError):
    """The model service failed: it cannot be reached, the key is wrong, the model is missing, and so on."""


T = TypeVar("T")
MAX_RETRY_WAIT_S = 65.0  # never wait longer than this: a per-minute limit resets within a minute


class RateLimiter:
    """Makes sure we do not send more than `rpm` requests per minute.

    It spaces the calls evenly: with rpm=12, one call may start every 5 seconds. A call that
    comes too early waits. It is safe to use from several threads. rpm=0 means no limit.
    """

    def __init__(
        self, rpm: int, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep
    ) -> None:
        self._interval = 60.0 / rpm if rpm > 0 else 0.0
        self._clock, self._sleep = clock, sleep
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        """Pause, if needed, until it is this call's turn. Call it right before sending a request."""
        if not self._interval:
            return
        with self._lock:
            now = self._clock()
            start = max(now, self._next)
            self._next = start + self._interval
        if start > now:
            self._sleep(start - now)


def _retry_after_s(exc: APIStatusError, attempt: int) -> float:
    """How many seconds to wait before trying again.

    If the service told us how long (the Retry-After header), use that. If not, wait 5, then 10,
    then 20 seconds, and so on.
    """
    header = exc.response.headers.get("retry-after") if exc.response is not None else None
    try:
        wait = float(header) if header else 5.0 * 2 ** attempt
    except ValueError:
        wait = 5.0 * 2 ** attempt
    return min(max(wait, 1.0), MAX_RETRY_WAIT_S)


class LLMClient:
    """Sends chat and embedding requests to whichever model service the settings point to."""

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        self._sleep = sleep
        self._chat_limiter = RateLimiter(settings.llm_max_rpm, sleep=sleep)
        self._embed_limiter = RateLimiter(settings.embed_max_rpm, sleep=sleep)
        self._embed_cache: OrderedDict[str, list[float]] = OrderedDict()
        self._cache_lock = threading.Lock()
        self._chat = self._build_chat_client(settings, http_client)
        self._embed = OpenAI(
            base_url=settings.embed_base_url,
            api_key=settings.embed_api_key,
            timeout=settings.llm_timeout_s,
            max_retries=0,
            http_client=http_client,
        )

    @staticmethod
    def _build_chat_client(s: Settings, http_client: httpx.Client | None) -> OpenAI:
        if s.llm_provider == "azure":
            return AzureOpenAI(
                azure_endpoint=s.azure_endpoint,
                api_version=s.azure_api_version,
                api_key=s.llm_api_key,
                timeout=s.llm_timeout_s,
                max_retries=0,
                http_client=http_client,
            )
        # Ollama, LM Studio, OpenAI and Gemini all understand the same OpenAI-style requests.
        # Only the address (base_url) and the key are different, so one client type covers them all.
        return OpenAI(
            base_url=s.llm_base_url,
            api_key=s.llm_api_key,
            timeout=s.llm_timeout_s,
            max_retries=0,
            http_client=http_client,
        )

    def _call(self, limiter: RateLimiter, fn: Callable[[], T]) -> T:
        """Send one request, respecting the rate limit.

        If the service answers "too many requests" (429) or has a server error (5xx), wait and try
        again. Each retry also passes the rate limiter, so retries cannot overspend the limit.
        Any other error is raised straight away, because trying again would not help.
        """
        for attempt in range(self.settings.llm_max_retries + 1):
            limiter.wait()
            try:
                return fn()
            except APIStatusError as exc:
                retryable = isinstance(exc, RateLimitError) or exc.status_code >= 500
                if not retryable or attempt == self.settings.llm_max_retries:
                    raise
                wait = _retry_after_s(exc, attempt)
                logger.warning("llm_retry status=%d attempt=%d wait_s=%.1f", exc.status_code, attempt + 1, wait)
                self._sleep(wait)
        raise AssertionError("unreachable")  # the loop above always returns or raises  # pragma: no cover

    def chat(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        agent: str,
        json_mode: bool = False,
        json_schema: dict | None = None,
        schema_name: str = "output",
        temperature: float = 0.0,
    ) -> ChatResult:
        """Send a chat request and return the reply with token counts and timing.

        `agent` is only a label for the log (planner, answerer, verifier). With json_mode the
        model is asked to reply in JSON. Temperature 0 means it should give the same answer every time.
        """
        # Extra options, added only when they are needed.
        kwargs: dict = {}
        if json_mode:
            fmt = self._response_format(json_schema, schema_name)
            if fmt:
                kwargs["response_format"] = fmt
        if self.settings.llm_reasoning_effort:
            kwargs["extra_body"] = {"reasoning_effort": self.settings.llm_reasoning_effort}
        start = time.perf_counter()
        try:
            resp = self._call(self._chat_limiter, lambda: self._chat.chat.completions.create(
                model=model,
                messages=[m.model_dump() for m in messages],
                temperature=temperature,
                **kwargs,
            ))
        except OpenAIError as exc:
            raise LLMBackendError(f"chat call failed ({model}): {exc}") from exc
        latency_ms = (time.perf_counter() - start) * 1000
        usage = resp.usage
        result = ChatResult(
            text=resp.choices[0].message.content or "",
            model=model,
            prompt_tokens=usage.prompt_tokens if usage else 0,
            completion_tokens=usage.completion_tokens if usage else 0,
            latency_ms=round(latency_ms, 1),
        )
        logger.info(
            "llm_call agent=%s model=%s prompt_tokens=%d completion_tokens=%d latency_ms=%.1f",
            agent, model, result.prompt_tokens, result.completion_tokens, result.latency_ms,
        )
        return result

    def _response_format(self, json_schema: dict | None, schema_name: str) -> dict | None:
        """Work out how to ask for JSON, based on the LLM_JSON_MODE setting. None means "just ask in the prompt"."""
        mode = self.settings.llm_json_mode
        if mode == "json_object":
            return {"type": "json_object"}
        if mode == "json_schema" and json_schema is not None:
            return {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "strict": True, "schema": json_schema},
            }
        return None  # "off", or no schema given: rely on the prompt, then check and retry

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Turn texts into embeddings (lists of numbers), one per text, in the same order.

        Texts we have embedded before come from a small memory cache, and a text that appears
        twice is sent once. So repeated questions and re-uploads cost no requests.
        """
        model = self.settings.embed_model
        vectors: dict[str, list[float]] = {}
        with self._cache_lock:
            for t in set(texts):
                hit = self._embed_cache.get(f"{model}\0{t}")
                if hit is not None:
                    self._embed_cache.move_to_end(f"{model}\0{t}")
                    vectors[t] = hit
        missing = [t for t in dict.fromkeys(texts) if t not in vectors]
        if missing:
            start = time.perf_counter()
            try:
                resp = self._call(self._embed_limiter, lambda: self._embed.embeddings.create(model=model, input=missing))
            except OpenAIError as exc:
                raise LLMBackendError(f"embedding call failed ({model}): {exc}") from exc
            latency_ms = (time.perf_counter() - start) * 1000
            tokens = resp.usage.prompt_tokens if resp.usage else 0
            logger.info(
                "llm_call agent=embed model=%s prompt_tokens=%d completion_tokens=0 latency_ms=%.1f",
                model, tokens, latency_ms,
            )
            # Gemini leaves `index` empty on some items (the first one); fall back to the position in the reply.
            ordered = [d.embedding for _, d in sorted(enumerate(resp.data), key=lambda p: p[1].index if p[1].index is not None else p[0])]
            with self._cache_lock:
                for t, vec in zip(missing, ordered, strict=True):
                    vectors[t] = vec
                    if self.settings.embed_cache_size:
                        self._embed_cache[f"{model}\0{t}"] = vec
                while len(self._embed_cache) > self.settings.embed_cache_size:
                    self._embed_cache.popitem(last=False)
        return [vectors[t] for t in texts]

    # ---- health checks, used by /health ----

    def check_chat(self) -> BackendStatus:
        """Can we reach the chat service, and does it have the models we asked for?"""
        s = self.settings
        models = sorted({s.planner_model, s.answer_model, s.verifier_model})
        status = BackendStatus(
            role="chat", provider=s.llm_provider, base_url=s.azure_endpoint or s.llm_base_url,
            models=models, reachable=False,
        )
        probe = self._chat.with_options(timeout=s.health_timeout_s, max_retries=0)
        try:
            if s.llm_provider == "azure":
                # Azure has no reliable model listing; send a 1-token completion instead.
                probe.chat.completions.create(
                    model=s.answer_model, messages=[{"role": "user", "content": "ping"}], max_tokens=1
                )
            else:
                # Gemini lists models as "models/<name>"; accept both spellings.
                available = {m.id.removeprefix("models/") for m in probe.models.list().data}
                missing = [m for m in models if m not in available]
                if missing:
                    status.error = f"models not available on backend: {', '.join(missing)}"
                    return status
            status.reachable = True
        except Exception as exc:  # noqa: BLE001 - report any failure to the caller
            status.error = f"{type(exc).__name__}: {exc}"
        return status

    def check_embedding(self) -> BackendStatus:
        """Can we reach the embedding service? (We embed one word to find out.)"""
        s = self.settings
        status = BackendStatus(
            role="embedding", provider=s.embed_provider, base_url=s.embed_base_url,
            models=[s.embed_model], reachable=False,
        )
        probe = self._embed.with_options(timeout=s.health_timeout_s, max_retries=0)
        try:
            probe.embeddings.create(model=s.embed_model, input=["ping"])
            status.reachable = True
        except Exception as exc:  # noqa: BLE001
            status.error = f"{type(exc).__name__}: {exc}"
        return status


@lru_cache
def get_client() -> LLMClient:
    """The one shared client, built from the settings the first time it is needed."""
    return LLMClient(get_settings())


def chat(messages: list[ChatMessage], *, model: str, agent: str, json_mode: bool = False, **kwargs) -> ChatResult:
    """Shortcut for get_client().chat(...)."""
    return get_client().chat(messages, model=model, agent=agent, json_mode=json_mode, **kwargs)


def embed(texts: list[str]) -> list[list[float]]:
    """Shortcut for get_client().embed(...)."""
    return get_client().embed(texts)
