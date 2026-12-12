"""Verify batch ingestion against real local Ollama models, without modifying existing documents."""

import argparse
import asyncio
import json
import time
from pathlib import Path

import httpx


async def run(args: argparse.Namespace) -> dict:
    async with httpx.AsyncClient(
        base_url=args.api, timeout=180, trust_env=False
    ) as client:
        response = await client.post(
            "/api/v1/auth/login", json={"username": "admin", "password": "DemoPass123!"}
        )
        response.raise_for_status()
        client.headers["Authorization"] = f"Bearer {response.json()['access_token']}"
        configuration = (await client.get("/api/v1/knowledge/configuration")).json()
        response = await client.post(
            "/api/v1/knowledge/collections",
            json={
                "name": f"Ollama批量入库验证-{time.time_ns()}",
                "readable_by_roles": ["EMPLOYEE"],
            },
        )
        response.raise_for_status()
        collection_id = response.json()["id"]
        source = Path(args.source).expanduser().resolve()
        started = time.perf_counter()
        with source.open("rb") as stream:
            response = await client.post(
                "/api/v1/knowledge/documents/batch",
                data={
                    "collection_id": collection_id,
                    "index_settings": json.dumps(
                        {
                            "split_mode": "recursive",
                            "chunk_size": 700,
                            "chunk_overlap": 100,
                        }
                    ),
                },
                files=[
                    ("files", (source.name, stream, "application/pdf")),
                    (
                        "files",
                        (
                            "验证采购制度.md",
                            "采购总金额超过一万元，需要依次完成部门与财务审批。\n\n申请人不得自审。".encode(),
                            "text/markdown",
                        ),
                    ),
                ],
            )
        response.raise_for_status()
        receipt = response.json()
        report = {
            "configuration": configuration,
            "collection_id": collection_id,
            "upload_response_s": round(time.perf_counter() - started, 4),
            "accepted": receipt["accepted"],
            "initial_statuses": [
                item["document"]["status"] for item in receipt["items"]
            ],
        }
        ids = [item["document"]["id"] for item in receipt["items"]]

        async def wait_ready():
            deadline = time.monotonic() + 900
            health_times = []
            while time.monotonic() < deadline:
                documents = []
                for document_id in ids:
                    response = await client.get(
                        f"/api/v1/knowledge/documents/{document_id}"
                    )
                    response.raise_for_status()
                    documents.append(response.json())
                tick = time.perf_counter()
                health = await client.get("/healthz")
                health.raise_for_status()
                health_times.append(time.perf_counter() - tick)
                if all(doc["status"] == "READY" for doc in documents):
                    return documents, round(max(health_times) * 1000, 2)
                if any(doc["status"] == "FAILED" for doc in documents):
                    raise RuntimeError(
                        [(doc["filename"], doc["error_code"]) for doc in documents]
                    )
                await asyncio.sleep(0.5)
            raise TimeoutError("ingestion timed out")

        first, max_health = await wait_ready()
        report["first_index"] = [
            {
                k: doc[k]
                for k in ["filename", "chunk_count", "index_stats", "embedding_profile"]
            }
            for doc in first
        ]
        report["first_end_to_end_s"] = round(time.perf_counter() - started, 4)
        report["max_health_ms_during_index"] = max_health
        tick = time.perf_counter()
        for document_id in ids:
            response = await client.post(
                f"/api/v1/knowledge/documents/{document_id}/reindex?background=true"
            )
            response.raise_for_status()
        again, _ = await wait_ready()
        report["cached_reindex"] = [
            {k: doc[k] for k in ["filename", "chunk_count", "index_stats"]}
            for doc in again
        ]
        report["cached_reindex_end_to_end_s"] = round(time.perf_counter() - tick, 4)
        response = await client.post(
            "/api/v1/knowledge/search",
            json={
                "collection_id": collection_id,
                "query": "采购超过一万元需要谁审批",
                "top_k": 3,
            },
        )
        response.raise_for_status()
        report["search"] = {
            k: response.json()[k] for k in ["source", "has_sufficient_evidence"]
        }
        response = await client.post(
            f"/api/v1/knowledge/documents/{ids[-1]}/reindex?background=true",
            json={
                "split_mode": "semantic",
                "chunk_size": 700,
                "chunk_overlap": 0,
                "semantic_threshold": 0.65,
            },
        )
        response.raise_for_status()
        semantic, _ = await wait_ready()
        report["semantic"] = {
            k: semantic[-1][k] for k in ["status", "index_settings", "chunk_count"]
        }
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8008")
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    result = asyncio.run(run(args))
    Path(args.output).write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
