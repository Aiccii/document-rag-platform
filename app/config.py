"""All the settings of the app, read from environment variables or a .env file.

Nothing is written directly in the code: keys, model names, URLs and tuning numbers all come
from here. To change something, edit .env, not the code. See .env.example for every setting."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Every setting, with its type. The program stops at start-up if a required one is missing."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # The chat model: who provides it, where it is, the key, and one model per agent.
    llm_provider: Literal["ollama", "openai", "azure"]
    llm_base_url: str
    llm_api_key: str
    planner_model: str
    answer_model: str
    verifier_model: str

    # The embedding model (turns text into numbers for searching).
    embed_provider: Literal["ollama", "openai"]
    embed_base_url: str
    embed_api_key: str
    embed_model: str

    # How documents are cut up and searched (see .env.example for what to change).
    chunk_tokens: int = 600  # size of a chunk, in tokens
    chunk_overlap: int = 80  # how many tokens neighbouring chunks share
    top_k: int = 6  # how many chunks to fetch per search
    min_similarity: float = 0.35  # chunks scoring below this are ignored (higher = stricter)
    chroma_dir: str = "./data/chroma"  # where the database is saved on disk

    # Only needed when using Azure.
    azure_endpoint: str = ""
    azure_api_version: str = ""

    # How we ask the model to reply in JSON. Different servers support different ways:
    #   json_object : the usual way (OpenAI, Ollama, Gemini)
    #   json_schema : we send the exact expected shape (needed for LM Studio)
    #   off         : just ask in the prompt
    llm_json_mode: Literal["json_object", "json_schema", "off"] = "json_object"

    frontend_dir: str = "frontend/dist"  # the built chat page, shown at "/" when this folder exists

    # Optional. Some models "think" for a long time before answering. Setting this to "none" turns
    # that off, which is much faster. Leave it empty if your model does not support the option.
    llm_reasoning_effort: str = ""

    llm_timeout_s: float = 60.0  # give up on one model call after this many seconds

    # Request budget, for services with limits (like a free API tier). 0 means no limit.
    # Calls are spread out evenly: 10 means at most one call every 6 seconds.
    # Chat and embedding calls are counted separately, because services usually count them per model.
    llm_max_rpm: int = Field(default=0, ge=0)
    embed_max_rpm: int = Field(default=0, ge=0)
    # If the service says "too many requests" (error 429) or has a server error (5xx), try again
    # this many times, waiting as long as the service asks.
    llm_max_retries: int = Field(default=3, ge=0)
    embed_cache_size: int = Field(default=512, ge=0)  # remember this many embedded texts, so repeats cost nothing; 0 = off
    health_timeout_s: float = 5.0  # the /health check waits only this long for each model

    @model_validator(mode="after")
    def _check_azure(self) -> "Settings":
        """Stop at start-up, with a clear message, if two settings do not make sense together."""
        if self.llm_provider == "azure" and not (self.azure_endpoint and self.azure_api_version):
            raise ValueError("AZURE_ENDPOINT and AZURE_API_VERSION are required when LLM_PROVIDER=azure")
        if not 0 <= self.chunk_overlap < self.chunk_tokens:
            raise ValueError("CHUNK_OVERLAP must be >= 0 and < CHUNK_TOKENS")
        return self

    @property
    def collection_name(self) -> str:
        """The database collection name for the current embedding model, like docs__bge-m3."""
        safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in self.embed_model)
        return f"docs__{safe}"


@lru_cache
def get_settings() -> Settings:
    """The settings, read once and reused everywhere."""
    return Settings()  # type: ignore[call-arg]
