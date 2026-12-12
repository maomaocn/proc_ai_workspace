"""第六天预备：固定题集比较两个切片配置；结果只代表此小样本。"""
from datetime import datetime
import json
from pathlib import Path
import tempfile
import time
import rag_lab

CASES=[
    {"q":"采购申请必须填写什么用途？","sources":["POLICY"],"phrase":"采购用途"},
    {"q":"经理同意后是不是全部审批通过？","sources":["POLICY"],"phrase":"财务同意后"},
    {"q":"员工B私人项目预算是多少？","sources":["PRIVATE_B"],"empty":True},
    {"q":"采购用途是什么？","sources":[],"empty":True},
]


def main():
    runs=[]
    with tempfile.TemporaryDirectory(prefix="tune-rag-") as folder:
        for size,overlap in [(96,24),(64,16)]:
            index=Path(folder)/f"{size}.json";build=rag_lab.build(rag_lab.ROOT/"inputs",index,size,overlap)
            outcomes=[]
            for case in CASES:
                start=time.perf_counter()
                hits=rag_lab.search(index,case["q"],"employee_a",case["sources"],k=2)
                elapsed=time.perf_counter()-start
                ok=not hits if case.get("empty") else any(case["phrase"] in h["text"] for h in hits)
                outcomes.append({"question":case["q"],"passed":ok,"elapsed_s":round(elapsed,4),"hits":hits})
            runs.append({"size":size,"overlap":overlap,"top_k":2,"threshold":.45,
                         "passed":sum(o["passed"] for o in outcomes),"total":len(outcomes),"cases":outcomes})
    out=rag_lab.ROOT/"results/tuning_last_run.json"
    out.write_text(json.dumps({"date":datetime.now().isoformat(timespec="seconds"),"model":rag_lab.EMBED,
        "scope":"四题检索与授权规则，不测生成质量、不代表普遍优劣；空范围耗时不等于模型延迟", "runs":runs},ensure_ascii=False,indent=2))
    for run in runs:print(f"size={run['size']} overlap={run['overlap']}：{run['passed']}/{run['total']}")
    print(out)


if __name__=="__main__":main()
