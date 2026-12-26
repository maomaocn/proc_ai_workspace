from collections.abc import Awaitable, Callable

from langgraph.graph import END, START, StateGraph
from typing_extensions import TypedDict

from app.schemas.analysis import AGENTS


class AnalysisState(TypedDict):
    analysis_id: str
    completed_agents: list[str]


def build_analysis_graph(execute: Callable[[str, str], Awaitable[None]], checkpointer):
    builder = StateGraph(AnalysisState)
    for agent_name in AGENTS:

        async def node(state: AnalysisState, name=agent_name):
            await execute(state["analysis_id"], name)
            return {"completed_agents": [*state.get("completed_agents", []), name]}

        builder.add_node(agent_name, node)
    builder.add_edge(START, AGENTS[0])
    for left, right in zip(AGENTS, AGENTS[1:], strict=False):
        builder.add_edge(left, right)
    builder.add_edge(AGENTS[-1], END)
    return builder.compile(checkpointer=checkpointer)
