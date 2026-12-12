import asyncio
import logging
import time
import uuid
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime, timedelta

import httpx
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from ollama import ResponseError
from sqlalchemy import select

from app.analysis.evidence import make_report, stage_evidence
from app.analysis.graph import build_analysis_graph
from app.analysis.service import active_actor, append_event, prepare_analysis, require_report_acl
from app.analysis.specialists import AnalysisOutputError, run_specialist
from app.core.config import settings
from app.core.errors import AppError
from app.db.session import SessionFactory
from app.db.soft_delete import get_live
from app.models.analysis import ProcurementAnalysis
from app.models.approval import AgentRun, AgentStep
from app.schemas.analysis import AGENTS, ANALYSIS_MAX_AUTO_RETRIES

logger = logging.getLogger(__name__)

TRANSIENT_STATUSES = {408, 429, 500, 502, 503, 504}


def _analysis_error(error: Exception) -> tuple[str, bool]:
    if isinstance(error, AnalysisOutputError):
        return "ANALYSIS_INVALID_OUTPUT", True
    if isinstance(error, TimeoutError | httpx.TimeoutException):
        return "ANALYSIS_TIMEOUT", True
    if isinstance(error, AppError):
        return error.code, error.status_code in TRANSIENT_STATUSES
    if isinstance(error, ConnectionError | httpx.NetworkError | httpx.RemoteProtocolError):
        return "ANALYSIS_PROVIDER_UNAVAILABLE", True
    if isinstance(error, ResponseError) and error.status_code in TRANSIENT_STATUSES:
        return "ANALYSIS_PROVIDER_UNAVAILABLE", True
    if (
        isinstance(error, httpx.HTTPStatusError)
        and error.response.status_code in TRANSIENT_STATUSES
    ):
        return "ANALYSIS_PROVIDER_UNAVAILABLE", True
    return "ANALYSIS_AGENT_FAILED", False


class AnalysisRuntime:
    def __init__(self):
        self._lock = asyncio.Lock()
        self._context: AbstractAsyncContextManager | None = None
        self.saver = None

    async def start(self):
        async with self._lock:
            if self.saver is None:
                self._context = AsyncPostgresSaver.from_conn_string(
                    settings.effective_checkpoint_database_url
                )
                self.saver = await self._context.__aenter__()
                await self.saver.setup()

    async def close(self):
        async with self._lock:
            if self._context:
                await self._context.__aexit__(None, None, None)
            self._context = self.saver = None

    async def execute_stage(self, analysis_id: str, name: str, factory=SessionFactory):
        identifier = uuid.UUID(analysis_id)
        index = AGENTS.index(name)
        async with factory() as session:
            analysis = await get_live(session, ProcurementAnalysis, identifier)
            if name in analysis.outputs:
                return  # A committed node result is reusable after a crash before checkpoint save.
            if any(previous not in analysis.outputs for previous in AGENTS[:index]):
                raise RuntimeError("Upstream specialist output is missing")
            run = await get_live(session, AgentRun, analysis.run_id)
            analysis.current_agent = name
            analysis.live_progress = {
                "agent": name,
                "phase": "READING_EVIDENCE",
                "preview": "",
                "received_chars": 0,
                "updated_at": datetime.now(UTC).isoformat(),
            }
            step = await session.scalar(
                select(AgentStep).where(AgentStep.run_id == run.id, AgentStep.step_index == index)
            )
            repair_output = step is not None and step.error_code == "ANALYSIS_INVALID_OUTPUT"
            if step is None:
                step = AgentStep(
                    run_id=run.id,
                    step_index=index,
                    node_name=name,
                    status="RUNNING",
                    started_at=datetime.now(UTC),
                )
                session.add(step)
            else:
                step.status = "RUNNING"
                step.started_at = datetime.now(UTC)
                step.finished_at = None
                step.error_code = None
            await append_event(session, run, "node.started", {"node": name})
            await session.commit()

        async def read_evidence():
            from app.web_research.integration import enrich_stage

            await enrich_stage(analysis_id, name, factory)
            async with factory() as session:
                analysis = await get_live(session, ProcurementAnalysis, identifier)
                run = await get_live(session, AgentRun, analysis.run_id)
                actor = await active_actor(session, run.user_id)
                await require_report_acl(session, actor, {"facts": analysis.snapshot})
                await append_event(
                    session, run, "tool.started", {"node": name, "tool_name": "get_stage_evidence"}
                )
                result = stage_evidence(name, analysis.snapshot, analysis.outputs)
                run.tool_call_count += 1
                await append_event(
                    session,
                    run,
                    "tool.completed",
                    {"node": name, "tool_name": "get_stage_evidence"},
                )
                await session.commit()
                return result

        async def publish(progress):
            async with factory() as session:
                current = await get_live(session, ProcurementAnalysis, identifier)
                if current.status != "RUNNING" or current.current_agent != name:
                    return
                # The private preview follows the same report ACL; never copy it to AgentEvent.
                current.live_progress = {
                    "agent": name,
                    **progress,
                    # Model prose has not been checked against the saved source fields.
                    **({"preview": ""} if "supplier_review" in current.snapshot else {}),
                    "updated_at": datetime.now(UTC).isoformat(),
                }
                await session.commit()

        started = time.perf_counter()
        assessment = await run_specialist(
            name, read_evidence, on_progress=publish, repair_output=repair_output
        )
        async with factory() as session:
            analysis = await get_live(session, ProcurementAnalysis, identifier)
            analysis.outputs = {**analysis.outputs, name: assessment.model_dump(mode="json")}
            analysis.live_progress = {
                "agent": name,
                "phase": "COMPLETED",
                "preview": "",
                "received_chars": 0,
                "updated_at": datetime.now(UTC).isoformat(),
            }
            step = await session.scalar(
                select(AgentStep).where(
                    AgentStep.run_id == analysis.run_id, AgentStep.step_index == index
                )
            )
            step.status = "SUCCEEDED"
            step.duration_ms = round((time.perf_counter() - started) * 1000)
            step.finished_at = datetime.now(UTC)
            # Technical traces contain counts and provenance only, never raw private documents.
            step.output_summary = (
                f"validated assessment; citations={len(assessment.evidence_ids)}; "
                f"provider={settings.model_provider}"
            )
            run = await get_live(session, AgentRun, analysis.run_id)
            run.step_count = len(analysis.outputs)
            run.retry_count += assessment._validation_retries
            await append_event(
                session, run, "node.completed", {"node": name, "status": "SUCCEEDED"}
            )
            await session.commit()

    async def process(self, identifier: uuid.UUID, *, factory=SessionFactory, saver=None):
        if saver is None:
            await self.start()
            saver = self.saver
        async with factory() as session:
            analysis = await get_live(session, ProcurementAnalysis, identifier)
            if (
                analysis is None
                or analysis.status not in {"PENDING", "RUNNING"}
                or (analysis.retry_at and analysis.retry_at > datetime.now(UTC))
            ):
                return
            run = await get_live(session, AgentRun, analysis.run_id)
            thread_id = run.graph_thread_id
        try:
            async with asyncio.timeout(settings.analysis_timeout_seconds):
                async with factory() as session:
                    analysis = await get_live(session, ProcurementAnalysis, identifier)
                    await prepare_analysis(session, analysis)

                from app.analysis.supplier_review import review_supplier_knowledge

                await review_supplier_knowledge(identifier, factory)

                async def execute(analysis_id, name):
                    await self.execute_stage(analysis_id, name, factory)

                graph = build_analysis_graph(execute, saver)
                config = {"configurable": {"thread_id": thread_id}}
                checkpoint = await graph.aget_state(config)
                if checkpoint.values:
                    if checkpoint.next:
                        await graph.ainvoke(None, config, durability="sync")
                else:
                    await graph.ainvoke(
                        {"analysis_id": str(identifier), "completed_agents": []},
                        config,
                        durability="sync",
                    )
                async with factory() as session:
                    analysis = await get_live(session, ProcurementAnalysis, identifier)
                    if set(analysis.outputs) != set(AGENTS):
                        raise RuntimeError("Analysis graph finished without all specialists")
                    run = await get_live(session, AgentRun, analysis.run_id)
                    actor = await active_actor(session, run.user_id)
                    await require_report_acl(session, actor, {"facts": analysis.snapshot})
                    analysis.report = make_report(
                        analysis,
                        settings.model_provider,
                        settings.ollama_chat_model
                        if settings.model_provider == "ollama"
                        else "mock-specialist",
                    )
                    analysis.status = "READY"
                    analysis.current_agent = "COMPLETED"
                    analysis.finished_at = run.finished_at = datetime.now(UTC)
                    run.status = "SUCCEEDED"
                    await append_event(session, run, "run.completed", {"status": "SUCCEEDED"})
                    await session.commit()
        except asyncio.CancelledError:
            async with factory() as session:
                analysis = await get_live(session, ProcurementAnalysis, identifier)
                if analysis is not None and analysis.status == "RUNNING":
                    analysis.status = "PENDING"
                    await session.commit()
            raise
        except Exception as error:
            await self._record_failure(identifier, error, factory)

    async def _record_failure(self, identifier: uuid.UUID, error: Exception, factory):
        code, retryable = _analysis_error(error)
        async with factory() as session:
            analysis = await get_live(session, ProcurementAnalysis, identifier)
            if analysis is None or analysis.status not in {"PENDING", "RUNNING"}:
                return
            run = await get_live(session, AgentRun, analysis.run_id)
            step = await session.scalar(
                select(AgentStep).where(AgentStep.run_id == run.id, AgentStep.status == "RUNNING")
            )
            retry = retryable and analysis.recovery_attempts < ANALYSIS_MAX_AUTO_RETRIES
            now = datetime.now(UTC)
            event_data = {"node": analysis.current_agent, "error_code": code}
            if step is not None:
                step.status = "WAITING" if retry else "FAILED"
                step.error_code = code
                step.finished_at = now
            if retry:
                analysis.recovery_attempts += 1
                analysis.retry_at = now + timedelta(seconds=2**analysis.recovery_attempts)
                analysis.status = "PENDING"
                analysis.error_code = code
                analysis.live_progress = {
                    "agent": analysis.current_agent,
                    "phase": "WAITING_RETRY",
                    "preview": "",
                    "received_chars": 0,
                    "updated_at": now.isoformat(),
                }
                run.retry_count += 1
                event_type = "run.retry_scheduled"
                event_data.update(
                    retry_attempt=analysis.recovery_attempts, retry_at=analysis.retry_at.isoformat()
                )
            else:
                analysis.status = "FAILED"
                analysis.retry_at = None
                analysis.live_progress = {}
                analysis.error_code = run.error_code = code
                analysis.finished_at = run.finished_at = now
                run.status = "FAILED"
                event_type = "run.failed"
            await append_event(session, run, event_type, event_data)
            await session.commit()
            logger.warning(
                "analysis." + event_type.removeprefix("run."),
                extra={
                    "event_data": {
                        **event_data,
                        "analysis_id": str(identifier),
                        "error_type": type(error).__name__,
                    }
                },
            )


analysis_runtime = AnalysisRuntime()
