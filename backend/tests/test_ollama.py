import asyncio
import json

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.llm.ollama import OllamaLLMProvider
from app.rag.embedding import OllamaEmbeddingProvider


@pytest.mark.asyncio
async def test_ollama_batches_are_concurrent_bounded_ordered_and_use_native_api() -> None:
    active = 0
    maximum = 0
    calls = []

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active, maximum
        data = json.loads(request.content)
        calls.append(data)
        assert request.url.path == "/api/embed"
        active += 1
        maximum = max(maximum, active)
        await asyncio.sleep(0.01)
        active -= 1
        return httpx.Response(
            200, json={"embeddings": [[float(text) + 1, 1.0] for text in data["input"]]}
        )

    config = Settings(_env_file=None, embedding_batch_size=2, embedding_concurrency=2)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OllamaEmbeddingProvider(config, client)
        vectors = await provider.embed_documents([str(i) for i in range(7)])
    assert [vector[0] for vector in vectors] == [float(i) + 1 for i in range(7)]
    assert len(calls) == 4 and maximum == 2
    assert all(len(call["input"]) <= 2 and call["truncate"] is False for call in calls)


@pytest.mark.asyncio
async def test_ollama_query_profile_is_distinct_from_document_profile() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={"embeddings": [[1.0, 2.0]]})

    config = Settings(_env_file=None, ollama_embedding_model="qwen3-embedding:0.6b")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OllamaEmbeddingProvider(config, client)
        await provider.embed_documents(["采购审批"])
        await provider.embed_query("采购审批")
    assert calls[0]["input"] == ["采购审批"]
    assert calls[1]["input"][0].startswith("Instruct:")


@pytest.mark.parametrize("vectors", [[], [[float("nan")]], [[0.0, 0.0]], [[1.0], [1.0, 2.0]]])
@pytest.mark.asyncio
async def test_invalid_embeddings_fail_without_partial_results(vectors: list) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        # JSON cannot encode NaN; supply the raw invalid response deliberately.
        return httpx.Response(200, content=json.dumps({"embeddings": vectors}))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(AppError) as exc:
            await OllamaEmbeddingProvider(Settings(_env_file=None), client).embed_documents(
                ["a", "b"]
            )
    assert exc.value.code == "MODEL_UNAVAILABLE"


@pytest.mark.asyncio
async def test_local_chat_uses_json_schema_and_deterministic_business_validation() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        data = json.loads(request.content)
        calls.append(data)
        assert request.url.path == "/api/chat"
        assert isinstance(data["format"], dict)
        assert data["stream"] is False
        content = (
            "invalid"
            if len(calls) == 1
            else json.dumps(
                {
                    "category": "笔记本电脑",
                    "quantity": 10,
                    "unit_price_limit": "6000",
                    "purpose": "研发办公",
                    "total_budget": "10",
                }
            )
        )
        return httpx.Response(200, json={"message": {"content": content}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await OllamaLLMProvider(Settings(_env_file=None), client).extract_purchase_intent(
            "采购电脑"
        )
    assert result.source == "OLLAMA"
    assert str(result.intent.total_budget) == "60000.00"
    assert len(calls) == 2
