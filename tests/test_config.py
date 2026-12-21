import pytest
from pydantic import ValidationError


def test_collection_name_per_embed_model(make_settings):
    assert make_settings(EMBED_MODEL="bge-m3").collection_name == "docs__bge-m3"
    assert make_settings(EMBED_MODEL="nomic:latest").collection_name == "docs__nomic_latest"


def test_defaults(make_settings):
    s = make_settings()
    assert (s.chunk_tokens, s.chunk_overlap, s.top_k, s.min_similarity) == (600, 80, 6, 0.35)


def test_azure_requires_endpoint(make_settings):
    with pytest.raises(ValidationError):
        make_settings(LLM_PROVIDER="azure")


def test_invalid_provider_rejected(make_settings):
    with pytest.raises(ValidationError):
        make_settings(LLM_PROVIDER="bogus")
