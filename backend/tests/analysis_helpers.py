import uuid
from contextlib import asynccontextmanager

from langgraph.checkpoint.memory import InMemorySaver

from app.analysis.runtime import analysis_runtime
from app.db.session import get_session
from app.main import app


async def complete_analysis(client, token, draft):
    headers = {"Authorization": f"Bearer {token}"}
    response = await client.post(
        f"/api/v1/procurements/{draft['id']}/analyses",
        headers=headers,
        json={"version": draft["version"]},
    )
    assert response.status_code == 202, response.text

    @asynccontextmanager
    async def factory():
        async for session in app.dependency_overrides.get(get_session, get_session)():
            yield session

    await analysis_runtime.process(
        uuid.UUID(response.json()["id"]), factory=factory, saver=InMemorySaver()
    )
    latest = await client.get(
        f"/api/v1/procurements/{draft['id']}/analyses/latest", headers=headers
    )
    assert latest.status_code == 200
    assert latest.json()["status"] == "READY", latest.text
    return latest.json()
