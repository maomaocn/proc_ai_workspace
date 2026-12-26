import json

import pytest
from langchain_core.messages import AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk

from app.analysis.specialists import MockSpecialistModel, run_specialist
from app.analysis.streaming import AssessmentStream


@pytest.mark.asyncio
async def test_preview_exposes_only_bounded_assessment_fields_and_never_reasoning_or_raw_tools():
    events = []

    async def emit(value):
        events.append(value)

    stream = AssessmentStream(emit)
    await stream.chunk(
        AIMessageChunk(
            id="first",
            content="private intermediate text",
            additional_kwargs={"reasoning_content": "hidden reasoning"},
            tool_call_chunks=[
                {
                    "name": "get_stage_evidence",
                    "args": '{"private":"raw facts"}',
                    "id": "read",
                    "index": 0,
                }
            ],
        )
    )
    assert events[-1]["preview"] == ""
    await stream.chunk(
        AIMessageChunk(
            id="assessment",
            content="",
            tool_call_chunks=[
                {"name": "AgentAssessment", "args": '{"summary":"正在比较官', "id": "a", "index": 0}
            ],
        )
    )
    assert stream.preview == "正在比较官"
    await stream.chunk(
        AIMessageChunk(
            id="assessment",
            content="",
            tool_call_chunks=[
                {
                    "name": None,
                    "args": '网报价","findings":["同型号价格已核实"]}',
                    "id": None,
                    "index": 0,
                }
            ],
        )
    )
    await stream.finish()
    assert events[-1]["phase"] == "VALIDATING"
    assert events[-1]["preview"] == "正在比较官网报价\n同型号价格已核实"
    assert not any(
        word in json.dumps(events) for word in ("reasoning", "raw facts", "private intermediate")
    )


class StreamingSpecialist(MockSpecialistModel):
    async def _astream(self, messages, stop=None, run_manager=None, **kwargs):
        call = self._generate(messages).generations[0].message.tool_calls[0]
        args = json.dumps(call["args"], ensure_ascii=False)
        for i in range(0, len(args), 40):
            yield ChatGenerationChunk(
                message=AIMessageChunk(
                    content="",
                    id=call["name"],
                    tool_call_chunks=[
                        {
                            "name": call["name"] if i == 0 else None,
                            "args": args[i : i + 40],
                            "id": call["id"] if i == 0 else None,
                            "index": 0,
                        }
                    ],
                )
            )


@pytest.mark.asyncio
async def test_real_langchain_stream_emits_preview_then_preserves_validated_canonical_citations():
    events = []

    async def read():
        return {
            "agent": "requirements_agent",
            "facts": {},
            "sources": {"request:canonical": {}},
            "upstream": {},
        }

    async def emit(value):
        events.append(value)

    result = await run_specialist(
        "requirements_agent", read, model=StreamingSpecialist(), on_progress=emit
    )
    assert any(event["preview"] for event in events)
    assert events[-1]["phase"] == "VALIDATING"
    assert result.evidence_ids == ["request:canonical"]
    assert result.summary
