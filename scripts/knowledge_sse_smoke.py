"""Verify incremental SSE during real local-Ollama ingestion in a new test collection."""

import argparse
import asyncio
import json
import time
from pathlib import Path

import httpx


async def run(args):
    async with httpx.AsyncClient(
        base_url=args.api, timeout=180, trust_env=False
    ) as client:
        response = await client.post(
            "/api/v1/auth/login", json={"username": "admin", "password": "DemoPass123!"}
        )
        response.raise_for_status()
        client.headers["Authorization"] = "Bearer " + response.json()["access_token"]
        response = await client.post(
            "/api/v1/knowledge/collections",
            json={
                "name": f"SSE进度验收-{time.time_ns()}",
                "readable_by_roles": ["EMPLOYEE"],
            },
        )
        response.raise_for_status()
        collection_id = response.json()["id"]
        path = Path(args.source).expanduser().resolve()
        start = time.perf_counter()
        with path.open("rb") as stream:
            response = await client.post(
                "/api/v1/knowledge/documents/batch",
                data={"collection_id": collection_id},
                files=[
                    ("files", (path.name, stream, "application/pdf")),
                    (
                        "files",
                        (
                            "SSE短文档.md",
                            "采购预算超过一万元须财务审批，申请人不得自审。".encode(),
                            "text/markdown",
                        ),
                    ),
                ],
            )
        response.raise_for_status()
        receipt = response.json()
        assert receipt["accepted"] == 2 and receipt["rejected"] == 0
        ids = {item["document"]["id"] for item in receipt["items"]}
        report = {
            "collection_id": collection_id,
            "upload_response_s": round(time.perf_counter() - start, 4),
            "events": [],
        }
        url = f"/api/v1/knowledge/collections/{collection_id}/events"

        async def collect(first_only=False):
            async with client.stream("GET", url) as response:
                response.raise_for_status()
                assert "text/event-stream" in response.headers["content-type"]
                assert response.headers["x-accel-buffering"] == "no"
                async for line in response.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    snapshot = json.loads(line[6:])
                    docs = [doc for doc in snapshot["documents"] if doc["id"] in ids]
                    record = {
                        "arrival_s": round(time.perf_counter() - start, 4),
                        "documents": [
                            {
                                "id": doc["id"],
                                "status": doc["status"],
                                "stage": doc["index_stage"],
                                "progress": doc["index_progress"],
                                "completed": doc["index_stats"].get(
                                    "completed_chunks", 0
                                ),
                                "total": doc["index_stats"].get("total_chunks", 0),
                            }
                            for doc in docs
                        ],
                    }
                    report["events"].append(record)
                    print(json.dumps(record, ensure_ascii=False), flush=True)
                    assert not any(doc["status"] == "FAILED" for doc in docs)
                    if first_only:
                        assert any(
                            doc["status"] in ["PENDING", "INDEXING"] for doc in docs
                        )
                        return
                    if len(docs) == 2 and all(doc["status"] == "READY" for doc in docs):
                        return

        # Deliberately disconnect a reader. The background job must continue independently.
        await collect(first_only=True)
        await collect()
        report["disconnect_resume_verified"] = True
        report["final"] = []
        for document_id in ids:
            response = await client.get(f"/api/v1/knowledge/documents/{document_id}")
            response.raise_for_status()
            doc = response.json()
            assert doc["status"] == "READY"
            assert doc["index_stats"]["completed_chunks"] == doc["chunk_count"]
            report["final"].append(
                {
                    key: doc[key]
                    for key in [
                        "id",
                        "filename",
                        "status",
                        "chunk_count",
                        "index_stats",
                    ]
                }
            )
        assert any(
            0 < doc["completed"] < doc["total"]
            for event in report["events"]
            for doc in event["documents"]
        )
        report["incremental_before_completion"] = (
            report["events"][0]["arrival_s"] < report["events"][-1]["arrival_s"]
        )
        report["total_s"] = round(time.perf_counter() - start, 4)
        Path(args.output).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print("SSE incremental delivery and disconnect recovery passed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)
    asyncio.run(run(parser.parse_args()))
