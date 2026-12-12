"""真实模型、跨进程加载、改参、更新与失败保留旧索引的课堂证据。"""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import rag_lab


def main():
    records=[]
    def record(name,data):
        records.append({"case":name,"data":data});print("PASS",name)
    with tempfile.TemporaryDirectory(prefix="rag-course-") as folder:
        root=Path(folder);inputs=root/"inputs";shutil.copytree(rag_lab.ROOT/"inputs",inputs)
        index=root/"index.json"
        record("真实向量入库",rag_lab.build(inputs,index))
        before=hashlib.sha256(index.read_bytes()).hexdigest()
        cmd=[sys.executable,"rag_lab.py","query","--index",str(index),"--question","采购申请需要说明用途吗？"]
        process=subprocess.run(cmd,cwd=rag_lab.ROOT,capture_output=True,text=True,timeout=150)
        if process.returncode:
            raise RuntimeError(f"子程序失败\n{process.stderr}\n解释器：{sys.executable}\n同环境安装requirements.txt")
        data=json.loads(process.stdout);hits=data["result"]["hits"]
        assert hits and any("用途" in h["text"] for h in hits)
        assert before==hashlib.sha256(index.read_bytes()).hexdigest()
        record("独立进程加载并查询且索引未改",data)
        record("真实生成与原始输出",rag_lab.answer("采购申请需要说明用途吗？",hits))
        for name,question,user,selected in [
            ("空选择不兜底","采购用途","employee_a",[]),
            ("他人私有库被隔离","私人项目预算","employee_a",["PRIVATE_B"]),
            ("无答案问题","海王星探测器发射轨道参数是多少？","employee_a",["POLICY"])]:
            found=rag_lab.search(index,question,user,selected)
            assert not found,(name,found)
            record(name,{"hits":found,"generation":rag_lab.answer(question,found)})
        own=rag_lab.search(index,"私人项目预算是多少？","employee_b",["PRIVATE_B"],threshold=0)
        assert own and all(h["source"]=="PRIVATE_B" for h in own)
        record("B读取本人私有资料",own)
        reuse=rag_lab.build(inputs,index);assert reuse["reused"];record("相同指纹复用",reuse)
        record("改参重建64与16",rag_lab.build(inputs,index,64,16))
        text=(inputs/"policy.txt").read_text()+"\n新增教学条款：供应商报价有效期为30天。\n"
        (inputs/"policy.txt").write_text(text)
        record("原文更新后重建",rag_lab.build(inputs,index))
        updated=rag_lab.search(index,"供应商报价有效期是多少天？","employee_a",["POLICY"])
        assert any("30天" in h["text"] for h in updated)
        record("更新事实检索",updated)
        old=index.read_bytes();(inputs/"documents.json").write_text('[{"file":"missing.txt"}]')
        try:rag_lab.build(inputs,index)
        except (FileNotFoundError,KeyError):pass
        else:raise AssertionError("故障未被发现")
        assert index.read_bytes()==old
        record("失败构建保留有效索引",{"preserved":True})
    output=rag_lab.ROOT/"results/rag_last_run.json"
    output.write_text(json.dumps({"date":datetime.now().isoformat(timespec="seconds"),
        "models":{"embedding":rag_lab.EMBED,"chat":rag_lab.CHAT},"mode":"live_ollama",
        "passed":len(records),"records":records},ensure_ascii=False,indent=2))
    print("结果",output)


if __name__=="__main__":
    try:main()
    except Exception as exc:
        print(f"真实RAG验证失败：{exc}\n解释器：{sys.executable}",file=sys.stderr);raise SystemExit(1)
