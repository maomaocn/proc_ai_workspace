import json
import uuid

import pytest

from app.core.errors import AppError
from app.rag import progress


def payload(frame: str) -> dict:
    return json.loads(next(line[6:] for line in frame.splitlines() if line.startswith("data: ")))


@pytest.mark.asyncio
async def test_progress_stream_emits_changes_and_finishes_without_replaying_work(monkeypatch):
    states = iter(
        [
            [{"id": "doc", "status": "INDEXING", "index_stage": "PARSING"}],
            [
                {
                    "id": "doc",
                    "status": "INDEXING",
                    "index_stage": "EMBEDDING",
                    "completed_chunks": 64,
                }
            ],
            [{"id": "doc", "status": "READY", "index_stage": "READY"}],
        ]
    )

    async def read(*_):
        return next(states)

    monkeypatch.setattr(progress, "read_progress", read)
    frames = [
        frame
        async for frame in progress.progress_events(uuid.uuid4(), uuid.uuid4(), poll_seconds=0)
    ]
    assert len(frames) == 3
    assert payload(frames[1])["documents"][0]["completed_chunks"] == 64
    assert payload(frames[-1])["documents"][0]["status"] == "READY"
    assert len({frame.splitlines()[0] for frame in frames}) == 3


@pytest.mark.asyncio
async def test_unchanged_state_sends_comment_heartbeat_without_fake_progress(monkeypatch):
    calls = 0

    async def read(*_):
        nonlocal calls
        calls += 1
        return [
            {
                "status": "INDEXING" if calls < 3 else "READY",
                "index_progress": 30 if calls < 3 else 100,
            }
        ]

    monkeypatch.setattr(progress, "read_progress", read)
    frames = [
        frame
        async for frame in progress.progress_events(
            uuid.uuid4(), uuid.uuid4(), poll_seconds=0, heartbeat_seconds=0
        )
    ]
    assert frames[1] == ": keep-alive\n\n"
    assert payload(frames[0])["documents"][0]["index_progress"] == 30
    assert payload(frames[2])["documents"][0]["index_progress"] == 100


@pytest.mark.asyncio
async def test_revoked_access_closes_stream_without_more_document_data(monkeypatch):
    calls = 0

    async def read(*_):
        nonlocal calls
        calls += 1
        if calls > 1:
            raise AppError(403, "FORBIDDEN", "access revoked")
        return [{"status": "INDEXING"}]

    monkeypatch.setattr(progress, "read_progress", read)
    frames = [
        frame
        async for frame in progress.progress_events(uuid.uuid4(), uuid.uuid4(), poll_seconds=0)
    ]
    assert len(frames) == 2
    assert "event: access_denied" in frames[1]
    assert "documents" not in payload(frames[1])


@pytest.mark.asyncio
async def test_reconnect_starts_with_latest_snapshot_even_when_task_already_finished(monkeypatch):
    async def read(*_):
        return [{"status": "READY", "index_progress": 100}]

    monkeypatch.setattr(progress, "read_progress", read)
    first = [frame async for frame in progress.progress_events(uuid.uuid4(), uuid.uuid4())]
    second = [frame async for frame in progress.progress_events(uuid.uuid4(), uuid.uuid4())]
    assert len(first) == len(second) == 1
    assert payload(second[0])["documents"][0]["status"] == "READY"
