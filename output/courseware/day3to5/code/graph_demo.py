"""真实 LangGraph 暂停/恢复；InMemorySaver 仅同进程，不证明重启恢复。"""
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command, interrupt


class State(TypedDict):
    stage: str
    approved: bool


def wait_manager(state):
    action=interrupt({"task":"经理审批","stage":state["stage"]})
    if action not in {"APPROVE","REJECT"}:raise ValueError("无效决定")
    return {"stage":"FINISHED","approved":action=="APPROVE"}


def main():
    builder=StateGraph(State);builder.add_node("wait_manager",wait_manager)
    builder.add_edge(START,"wait_manager");builder.add_edge("wait_manager",END)
    graph=builder.compile(checkpointer=InMemorySaver())
    config={"configurable":{"thread_id":"classroom-only-001"}}
    first=graph.invoke({"stage":"MANAGER","approved":False},config)
    assert "__interrupt__" in first
    print("暂停：",first["__interrupt__"][0].value)
    result=graph.invoke(Command(resume="APPROVE"),config)
    assert result["approved"] is True
    print("恢复：",result)
    print("验证范围：同进程图状态恢复。身份、分配和版本须由受保护接口先校验。")


if __name__=="__main__":main()
