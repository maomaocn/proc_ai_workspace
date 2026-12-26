import pytest

from app.core.config import Settings


def test_ollama_providers_are_the_local_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in (
        "MODEL_PROVIDER",
        "EMBEDDING_PROVIDER",
        "OPENAI_COMPATIBLE_API_KEY",
        "REMOTE_EMBEDDING_API_KEY",
    ):
        monkeypatch.delenv(variable, raising=False)

    settings = Settings(_env_file=None)

    assert settings.model_provider == "ollama"
    assert settings.embedding_provider == "ollama"
    assert settings.openai_compatible_api_key == ""
    assert settings.remote_embedding_api_key == ""
