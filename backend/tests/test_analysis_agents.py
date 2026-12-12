import json

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_ollama import ChatOllama
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import PrivateAttr, ValidationError

from app.analysis.graph import build_analysis_graph
from app.analysis.specialists import AnalysisOutputError, MockSpecialistModel, run_specialist
from app.schemas.analysis import AGENTS


@pytest.mark.asyncio
async def test_five_specialists_execute_real_langchain_tool_loops_with_upstream_results():
    outputs = {}
    reads = []
    for name in AGENTS:

        async def read(agent=name):
            reads.append(agent)
            return {
                "agent": agent,
                "facts": {"candidates": [], "warnings": ["背景资料待核验"]},
                "sources": {"request:1": {"kind": "REQUIREMENT"}},
                "upstream": dict(outputs),
            }

        output = await run_specialist(name, read, model=MockSpecialistModel())
        assert output.evidence_ids == ["request:1"]
        assert "背景资料待核验" in output.concerns
        outputs[name] = output.model_dump()
    assert reads == list(AGENTS)


class FabricatingModel(MockSpecialistModel):
    def _generate(self, *args, **kwargs):
        result = super()._generate(*args, **kwargs)
        call = result.generations[0].message.tool_calls[0]
        if call["name"] == "AgentAssessment":
            call["args"]["evidence_ids"] = ["fabricated-source"]
        return result


class PlainFirstModel(MockSpecialistModel):
    _plain_returned: bool = PrivateAttr(default=False)

    def _generate(self, messages, *args, **kwargs):
        if any(isinstance(m, ToolMessage) for m in messages) and not self._plain_returned:
            self._plain_returned = True
            return ChatResult(
                generations=[ChatGeneration(message=AIMessage(content="普通文本分析"))]
            )
        return super()._generate(messages, *args, **kwargs)


class SamplePurposeModel(MockSpecialistModel):
    def _generate(self, *args, **kwargs):
        result = super()._generate(*args, **kwargs)
        call = result.generations[0].message.tool_calls[0]
        if call["name"] == "AgentAssessment":
            call["args"]["summary"] = "采购8台用于新门店合同扫描，总预算100元。"
        return result


class CrossSupplierClaimModel(MockSpecialistModel):
    def _generate(self, *args, **kwargs):
        result = super()._generate(*args, **kwargs)
        call = result.generations[0].message.tool_calls[0]
        if call["name"] == "AgentAssessment":
            call["args"]["findings"] = ["DEMO017 交期4个工作日，DEMO004 超预算200元。"]
            call["args"]["concerns"] = ["DEMO004 超预算200元"]
            call["args"]["summary"] = "DEMO017 交期4个工作日"
            call["args"]["evidence_ids"] = ["E1"]
        return result


@pytest.mark.asyncio
@pytest.mark.parametrize("agent", ["supplier_agent", "price_agent"])
async def test_valid_citation_does_not_allow_a_model_to_change_supplier_facts(agent):
    async def read():
        return {
            "agent": agent,
            "evidence_reporting": True,
            "sources": {"request:1": {}, "knowledge:017": {}, "quote:004": {}},
            "upstream": {},
            "facts": {
                "warnings": [],
                "blockers": [],
                "research_mode": "OFFLINE_DEMO",
                "eligible_quote_count": 1,
                "supplier_review": {
                    "document_count": 1,
                    "chunk_count": 1,
                    "supplier_count": 2,
                    "shortlisted_count": 0,
                    "ranking": [
                        {
                            "name": "DEMO017",
                            "shortlisted": False,
                            "document_facts": {
                                "delivery": {"value": "18", "source_id": "knowledge:017"},
                            },
                        }
                    ],
                },
                "candidates": [
                    {
                        "id": "candidate004",
                        "eligible": True,
                        "supplier": "DEMO004",
                        "unit_price": "2790.00",
                        "total_price": "5580.00",
                        "budget_difference": "1420.00",
                        "delivery_workdays": 3,
                        "source": "quote:004",
                    }
                ],
            },
        }

    result = await run_specialist(agent, read, model=CrossSupplierClaimModel())
    whole = result.model_dump_json()
    assert "4个工作日" not in whole and "超预算200元" not in whole
    if agent == "supplier_agent":
        assert "交期 18 个工作日" in whole and "可供数量 原文待核对" in whole
        assert result.evidence_ids == ["request:1", "knowledge:017"]
    else:
        assert "预算余量 1420.00 元" in whole
        assert result.evidence_ids == ["request:1", "quote:004"]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["requirements_agent", "report_agent"])
async def test_confirmed_requirement_summary_survives_model_copying_a_document_example(name):
    async def read():
        return {
            "agent": name,
            "facts": {
                "requirement": {
                    "quantity": 10,
                    "category": "打印机",
                    "item_description": "TEST打印机",
                    "unit_price_limit": "3500.00",
                    "total_budget": "35000.00",
                    "purpose": "公司扩建,办公地址更新",
                },
                "candidates": [],
                "blockers": ["缺少报价"],
            },
            "sources": {"request:1": {}, "policy:example": {"purpose": "新门店合同扫描"}},
            "upstream": {},
        }

    result = await run_specialist(name, read, model=SamplePurposeModel())
    assert "公司扩建,办公地址更新" in result.summary
    assert "35000.00" in result.summary and "10 件打印机" in result.summary
    assert "新门店合同扫描" not in result.summary
    if name == "report_agent":
        assert "0 个候选" in result.summary and "存在阻断项" in result.summary


@pytest.mark.asyncio
async def test_unstructured_model_reply_is_repaired_within_bounded_agent_loop():
    async def read():
        return {"agent": AGENTS[0], "facts": {}, "sources": {"request:1": {}}, "upstream": {}}

    result = await run_specialist(AGENTS[0], read, model=PlainFirstModel())
    assert result.evidence_ids == ["request:1"]
    assert result._validation_retries == 1


@pytest.mark.parametrize(
    ("malformed", "has_eligible", "recommendation", "valid"),
    [
        (False, False, None, True),
        (False, False, "ineligible", True),
        (False, True, "eligible", True),
        (False, True, "ineligible", False),
        (True, False, None, False),
    ],
)
@pytest.mark.asyncio
async def test_ollama_reads_once_and_streams_structured_output(
    monkeypatch, malformed, has_eligible, recommendation, valid
):
    reads = 0
    reply_formats = []
    progress = []

    async def generate(_, messages, stop=None, **kwargs):
        schema = kwargs["format"]
        reply_formats.append(schema)
        props = schema["properties"]
        assert reads == 1 and not kwargs.get("tools")
        assert props["evidence_ids"]["items"]["enum"] == ["E1", "E2"]
        if has_eligible:
            assert props["recommended_candidate_id"]["enum"] == [None, "eligible"]
        else:
            assert "recommended_candidate_id" not in props
        assert "3200.00" in messages[-1].content
        payload = json.dumps(
            {
                "summary": "已比较登记报价",
                "findings": ["登记单价 3200.00 元"],
                "concerns": ["报价待核验"],
                "evidence_ids": ["E2"],
                "risk_level": "MEDIUM",
                "recommended_candidate_id": recommendation,
            },
            ensure_ascii=False,
        )
        if malformed:
            payload = "普通文本。"
        for start in range(0, len(payload), 40):
            yield ChatGenerationChunk(message=AIMessageChunk(content=payload[start : start + 40]))

    async def read():
        nonlocal reads
        reads += 1
        return {
            "agent": "price_agent",
            "facts": {
                "candidates": [
                    {"id": "ineligible", "eligible": False, "unit_price": "3200.00"},
                    *([{"id": "eligible", "eligible": True}] if has_eligible else []),
                ],
            },
            "sources": {"request:1": {}, "quote:1": {}},
            "upstream": {},
        }

    async def publish(event):
        progress.append(event)

    monkeypatch.setattr(ChatOllama, "_astream", generate)
    model = ChatOllama(model="fake-ollama")
    if valid:
        result = await run_specialist("price_agent", read, model=model, on_progress=publish)
        assert result.evidence_ids == ["quote:1"]
        assert result.recommended_candidate_id == (recommendation if has_eligible else None)
        assert result._validation_retries == 0
        assert progress[-1]["phase"] == "VALIDATING"
        assert "登记单价 3200.00 元" in progress[-1]["preview"]
        assert all("普通文本" not in event["preview"] for event in progress)
    else:
        with pytest.raises(AnalysisOutputError) as error:
            await run_specialist("price_agent", read, model=model)
        assert isinstance(error.value.__cause__, ValidationError)
    assert reads == 1
    assert len(reply_formats) == 1


@pytest.mark.asyncio
async def test_unknown_citation_is_rejected_after_model_output_validation():
    async def read():
        return {"agent": AGENTS[0], "facts": {}, "sources": {"request:1": {}}, "upstream": {}}

    with pytest.raises(ValueError, match="evidence validation"):
        await run_specialist(AGENTS[0], read, model=FabricatingModel())


@pytest.mark.asyncio
async def test_langgraph_checkpoint_resumes_at_failed_node_without_replaying_completed_agents():
    calls = []

    async def execute(_, name):
        calls.append(name)
        if name == AGENTS[2] and calls.count(name) == 1:
            raise RuntimeError("simulated restart")

    graph = build_analysis_graph(execute, InMemorySaver())
    config = {"configurable": {"thread_id": "test-analysis-resume"}}
    with pytest.raises(RuntimeError, match="simulated restart"):
        await graph.ainvoke({"analysis_id": "test", "completed_agents": []}, config)
    result = await graph.ainvoke(None, config)
    assert result["completed_agents"] == list(AGENTS)
    assert calls == [*AGENTS[:3], *AGENTS[2:]]
