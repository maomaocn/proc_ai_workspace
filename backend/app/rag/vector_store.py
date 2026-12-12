import asyncio
import hashlib
import threading
from functools import lru_cache
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings

from app.core.config import settings
from app.rag.embedding import embedding_profile

# PersistentClient owns an embedded mutable index. Serialize its short local operations,
# while parsing and model requests continue concurrently outside this lock.
_chroma_lock = threading.RLock()


class ChromaVectorStore:
    """Persistent similarity index; PostgreSQL remains authoritative for text and status."""

    def __init__(self, path: str, collection_name: str) -> None:
        with _chroma_lock:
            client = chromadb.PersistentClient(
                path=path,
                settings=ChromaSettings(anonymized_telemetry=False),
            )
            self.collection = client.get_or_create_collection(
                name=collection_name,
                metadata={"hnsw:space": "cosine", "description": "Enterprise knowledge chunks"},
                embedding_function=None,
            )

    @staticmethod
    def _call(operation, **kwargs):
        with _chroma_lock:
            return operation(**kwargs)

    async def upsert(
        self,
        ids: list[str],
        embeddings: list[list[float]],
        documents: list[str],
        metadatas: list[dict[str, str | int]],
    ) -> None:
        await asyncio.to_thread(
            self._call,
            self.collection.upsert,
            ids=ids,
            embeddings=embeddings,
            documents=documents,
            metadatas=metadatas,
        )

    async def delete_document(self, document_id: str) -> None:
        await asyncio.to_thread(
            self._call,
            self.collection.delete,
            where={"document_id": {"$eq": document_id}},
        )

    async def delete_ids(self, ids: list[str]) -> None:
        if ids:
            await asyncio.to_thread(self._call, self.collection.delete, ids=ids)

    async def cached_vectors(self, hashes: list[str]) -> dict[str, list[float]]:
        def read() -> dict[str, list[float]]:
            found = {}
            for start in range(0, len(hashes), 100):
                result = self.collection.get(
                    where={"content_hash": {"$in": hashes[start : start + 100]}},
                    include=["embeddings", "metadatas"],
                )
                for metadata, vector in zip(result["metadatas"], result["embeddings"], strict=True):
                    found[metadata["content_hash"]] = vector.tolist()
            return found

        return await asyncio.to_thread(self._call, read) if hashes else {}

    async def query(
        self,
        collection_id: str | list[str],
        embedding: list[float],
        top_k: int,
    ) -> list[dict[str, Any]]:
        result = await asyncio.to_thread(
            self._call,
            self.collection.query,
            query_embeddings=[embedding],
            n_results=top_k,
            where={
                "collection_id": {"$in": collection_id}
                if isinstance(collection_id, list)
                else {"$eq": collection_id}
            },
            include=["documents", "metadatas", "distances"],
        )
        ids = (result.get("ids") or [[]])[0]
        documents = (result.get("documents") or [[]])[0]
        metadatas = (result.get("metadatas") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        return [
            {
                "vector_id": vector_id,
                "document": document,
                "metadata": metadata,
                "score": max(0.0, min(1.0, 1.0 - float(distance))),
            }
            for vector_id, document, metadata, distance in zip(
                ids, documents, metadatas, distances, strict=True
            )
        ]


@lru_cache
def get_vector_store(profile: str | None = None) -> ChromaVectorStore:
    profile = profile or embedding_profile()
    suffix = hashlib.sha256(profile.encode()).hexdigest()[:16]
    name = settings.chroma_collection_name
    if profile != "legacy":
        name = f"{name}-{suffix}"
    return ChromaVectorStore(settings.chroma_path, name)
