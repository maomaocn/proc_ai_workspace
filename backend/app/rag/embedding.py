import asyncio
import hashlib
import math
import re
from functools import lru_cache
from typing import Protocol

import httpx

from app.core.config import Settings, settings
from app.core.errors import AppError


class EmbeddingProvider(Protocol):
    source: str

    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


class MockHashEmbeddingProvider:
    """Deterministic lexical vectors for local tests, not a semantic language model."""

    source = "MOCK"

    def __init__(self, dimensions: int = 256) -> None:
        self.dimensions = dimensions

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        for token in tokenize(text):
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            index = int.from_bytes(digest[:4], "big") % self.dimensions
            vector[index] += 1.0
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0:
            return vector
        return [value / norm for value in vector]


class OllamaEmbeddingProvider:
    source = "OLLAMA"

    def __init__(self, config: Settings, client: httpx.AsyncClient | None = None) -> None:
        self.config = config
        self.client = client
        # A cached provider shares one limit across all documents and semantic splitting.
        self.limit = asyncio.Semaphore(config.embedding_concurrency)

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await self._embed(texts, query=False)

    async def embed_query(self, text: str) -> list[float]:
        return (await self._embed([text], query=True))[0]

    async def _embed(self, texts: list[str], *, query: bool) -> list[list[float]]:
        if not texts:
            return []
        owns_client = self.client is None
        client = self.client or httpx.AsyncClient(
            timeout=self.config.embedding_request_timeout_seconds, trust_env=False
        )
        # Fixed worker count bounds tasks and queued inputs, even for a large PDF.
        size = self.config.embedding_batch_size
        batches = [texts[i : i + size] for i in range(0, len(texts), size)]
        results: list[list[list[float]] | None] = [None] * len(batches)
        cursor = iter(enumerate(batches))

        async def worker() -> None:
            for index, batch in cursor:
                async with self.limit:
                    response = await client.post(
                        f"{self.config.ollama_base_url.rstrip('/')}/api/embed",
                        json={
                            "model": self.config.ollama_embedding_model,
                            "input": [self._format(text, query) for text in batch],
                            "truncate": False,
                            "keep_alive": self.config.ollama_keep_alive,
                        },
                    )
                    response.raise_for_status()
                    vectors = response.json()["embeddings"]
                    _validate_vectors(vectors, len(batch))
                    results[index] = vectors

        try:
            async with asyncio.TaskGroup() as group:
                for _ in range(min(self.config.embedding_concurrency, len(batches))):
                    group.create_task(worker())
            vectors = [vector for batch in results if batch is not None for vector in batch]
            _validate_vectors(vectors, len(texts))
            return vectors
        except Exception as exc:
            raise AppError(
                503, "MODEL_UNAVAILABLE", "本地 Ollama 向量化失败，请检查模型、上下文长度和服务状态"
            ) from exc
        finally:
            if owns_client:
                await client.aclose()

    def _format(self, text: str, query: bool) -> str:
        model = self.config.ollama_embedding_model.lower()
        if "qwen3-embedding" in model and query:
            return (
                f"Instruct: Given a question, retrieve relevant enterprise documents\nQuery: {text}"
            )
        if "nomic-embed-text" in model:
            return f"{'search_query' if query else 'search_document'}: {text}"
        return text


def _validate_vectors(vectors: object, expected: int) -> None:
    if not isinstance(vectors, list) or len(vectors) != expected:
        raise ValueError("Embedding count mismatch")
    dimension = len(vectors[0]) if vectors and isinstance(vectors[0], list) else 0
    if not dimension:
        raise ValueError("Empty embedding")
    for vector in vectors:
        if not isinstance(vector, list) or len(vector) != dimension:
            raise ValueError("Embedding dimension mismatch")
        if not all(isinstance(x, int | float) and math.isfinite(x) for x in vector):
            raise ValueError("Invalid embedding value")
        if not any(vector):
            raise ValueError("Zero embedding")


def embedding_profile() -> str:
    if settings.embedding_provider == "mock":
        return f"mock:hash-v1:{settings.embedding_dimensions}"
    return f"ollama:{settings.ollama_embedding_model}:query-profile-v1"


@lru_cache
def _ollama_provider(
    base_url: str, model: str, batch: int, concurrency: int
) -> OllamaEmbeddingProvider:
    return OllamaEmbeddingProvider(settings)


def get_embedding_provider() -> EmbeddingProvider:
    if settings.embedding_provider == "ollama":
        return _ollama_provider(
            settings.ollama_base_url,
            settings.ollama_embedding_model,
            settings.embedding_batch_size,
            settings.embedding_concurrency,
        )
    return MockHashEmbeddingProvider(settings.embedding_dimensions)


def tokenize(text: str) -> list[str]:
    normalized = text.lower()
    latin = re.findall(r"[a-z0-9]+", normalized)
    chinese = re.findall(r"[\u4e00-\u9fff]", normalized)
    bigrams = ["".join(chinese[index : index + 2]) for index in range(len(chinese) - 1)]
    return latin + (bigrams or chinese)
