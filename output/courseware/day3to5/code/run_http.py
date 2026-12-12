"""自动启动独立服务、发送真实HTTP并重启；不连接主项目。"""
import argparse
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parent


@contextmanager
def server():
    import httpx
    with tempfile.TemporaryDirectory(prefix="proc-classroom-") as directory:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        base=f"http://127.0.0.1:{port}"
        env={**os.environ,"CLASSROOM_DB_URL":f"sqlite:///{Path(directory)/'class.sqlite3'}"}
        log=Path(directory)/"server.log"
        processes=[]
        def stop():
            for p in processes:
                if p.poll() is None:
                    p.terminate()
                    try:p.wait(timeout=5)
                    except subprocess.TimeoutExpired:p.kill();p.wait(timeout=5)
        def start():
            with log.open("a") as f:
                p=subprocess.Popen([sys.executable,"-m","uvicorn","classroom_app:app","--host",
                    "127.0.0.1","--port",str(port),"--log-level","warning"],cwd=ROOT,env=env,stdout=f,stderr=f)
            processes.append(p)
            for _ in range(100):
                if p.poll() is not None:break
                try:
                    if httpx.get(base+"/healthz",timeout=.3,trust_env=False).status_code==200:return
                except httpx.HTTPError:pass
                time.sleep(.1)
            raise RuntimeError("启动失败\n"+log.read_text())
        def restart():stop();start()
        try:
            start()
            with httpx.Client(base_url=base,timeout=10,trust_env=False) as client:
                yield client,restart
        except Exception:
            print("子进程stderr/stdout：\n"+log.read_text(),file=sys.stderr);raise
        finally:stop()


def run(day, output):
    records=[]
    with server() as (c,restart):
        auth={}
        for name in ["employee_a","employee_b","manager","finance","buyer"]:
            response=c.post("/login",json={"username":name,"password":"ClassroomOnly2026!"})
            assert response.status_code==200,response.text
            auth[name]={"Authorization":"Bearer "+response.json()["access_token"]}
        def request(name,method,path,actor="employee_a",body=None,status=200,key=None,check=None):
            headers=dict(auth[actor]) if actor else {}
            if key:headers["Idempotency-Key"]=key
            response=c.request(method,path,headers=headers,json=body)
            data=response.json()
            assert response.status_code==status,(name,response.status_code,data)
            assert check is None or check(data),(name,data)
            records.append({"case":name,"method":method,"path":path,"actor":actor,
                            "status":response.status_code,"body":data})
            print(f"PASS {name}: HTTP {status}")
            return data
        body=json.loads((ROOT/"inputs/printer.json").read_text())
        def create(label):return request(label,"POST","/purchases",body=body,status=201)
        if day==3:
            row=create("A创建草稿");pid=row["id"]
            request("缺少登录","GET","/purchases",actor=None,status=401)
            request("B读取A","GET",f"/purchases/{pid}",actor="employee_b",status=403)
            request("经理无申请创建权限","POST","/purchases",actor="manager",body=body,status=403)
            edited=request("草稿编辑CAS","PATCH",f"/purchases/{pid}",body={"version":0,"purchase":{**body,"quantity":12}},
                           check=lambda d:d["total_budget"]=="42000.00" and d["version"]==1)
            request("旧版本编辑","PATCH",f"/purchases/{pid}",body={"version":0,"purchase":body},status=409)
            row=request("草稿取消","POST",f"/purchases/{pid}/cancel",body={"version":1},check=lambda d:d["status"]=="CANCELLED")
            request("取消状态不能直接编辑","PATCH",f"/purchases/{pid}",body={"version":row["version"],"purchase":body},status=409)
            row=request("转回草稿","POST",f"/purchases/{pid}/reopen",body={"version":row["version"]},check=lambda d:d["status"]=="DRAFT")
            other=create("第二条草稿")
            request("批量中含过期版本","POST","/purchases/batch-delete",body={"items":[{"id":pid,"version":0},
                          {"id":other["id"],"version":0}]},status=409)
            request("整批失败后第二条仍存在","GET",f"/purchases/{other['id']}")
            request("合法批量删除","POST","/purchases/batch-delete",body={"items":[{"id":pid,"version":row["version"]},
                          {"id":other["id"],"version":0}]})
            request("删除后详情404","GET",f"/purchases/{pid}",status=404)
            restart()
            request("重启后仍不显示已删除","GET","/purchases",check=lambda d:d["total"]==0)
        else:
            row=create("创建贯穿申请");pid=row["id"]
            report=request("生成固定教学报告","POST",f"/purchases/{pid}/report",body={"version":0})
            payload={"version":0,"report_id":report["id"]}
            row=request("提交两级审批","POST",f"/purchases/{pid}/submit",body=payload,key="submit-001")
            tasks=row["task_ids"]
            request("提交同键重放","POST",f"/purchases/{pid}/submit",body=payload,key="submit-001",check=lambda d:d["task_ids"]==tasks)
            request("同键不同内容","POST",f"/purchases/{pid}/submit",body={**payload,"version":1},key="submit-001",status=409)
            request("审批中不可编辑","PATCH",f"/purchases/{pid}",body={"version":1,"purchase":body},status=409)
            request("审批中不可删除","DELETE",f"/purchases/{pid}?version=1",status=409)
            turn=request("新查询轮次","POST","/progress/turns")
            request("查询确认锁定","POST",f"/progress/turns/{turn['id']}/confirm",body={"purchase_id":pid})
            other=create("另一个目标")
            request("原轮次不允许换选","POST",f"/progress/turns/{turn['id']}/confirm",body={"purchase_id":other["id"]},status=409)
            request("催办预览不发送","POST",f"/progress/turns/{turn['id']}/remind",body={"send":False},check=lambda d:not d["sent"])
            request("预览后经理未读仍为零","GET","/notices",actor="manager",check=lambda d:d["unread"]==0)
            for label in ["明确发送催办","重复发送同轮催办"]:
                request(label,"POST",f"/progress/turns/{turn['id']}/remind",body={"send":True})
            request("催办只生成一条","GET","/notices",actor="manager",check=lambda d:d["unread"]==1)
            request("财务不能提前审批","POST",f"/tasks/{tasks[1]}/decision",actor="finance",
                body={"version":1,"action":"APPROVE"},key="early-finance",status=409)
            request("驳回短理由拒绝","POST",f"/tasks/{tasks[0]}/decision",actor="manager",
                body={"version":1,"action":"REJECT","comment":"不行"},key="short-reject",status=400)
            decision={"version":1,"action":"APPROVE"}
            row=request("经理通过仍待财务","POST",f"/tasks/{tasks[0]}/decision",actor="manager",body=decision,
                key="manager-approve",check=lambda d:d["status"]=="APPROVING")
            request("决定同键重放","POST",f"/tasks/{tasks[0]}/decision",actor="manager",body=decision,key="manager-approve")
            restart()
            request("重启后保留财务待办","GET","/tasks",actor="finance",check=lambda d:any(t["id"]==tasks[1] and t["state"]=="PENDING" for t in d))
            row=request("财务末级通过","POST",f"/tasks/{tasks[1]}/decision",actor="finance",
                body={"version":2,"action":"APPROVE"},key="finance-approve",check=lambda d:d["status"]=="APPROVED")
            request("两次决定产生两条结果","GET","/notices",check=lambda d:d["unread"]==2)
            row=request("申请作废","POST",f"/purchases/{pid}/void",body={"version":3,"reason":"需求变更不再采购"},key="void-001")
            request("作废待审阻止下单","POST",f"/purchases/{pid}/fulfill/order",actor="buyer",body={"version":4},key="order-blocked",status=409)
            row=request("领导同意作废","POST",f"/tasks/{row['task_ids'][0]}/decision",actor="manager",
                body={"version":4,"action":"APPROVE"},key="void-approved",check=lambda d:d["status"]=="VOIDED")
            request("已作废可删除","DELETE",f"/purchases/{pid}?version=5")
            # 第二条走驳回、重开、旧任务失效，第三轮正常闭环。
            pid=other["id"]
            rep=request("第二条分析","POST",f"/purchases/{pid}/report",body={"version":0})
            row=request("第二条报批","POST",f"/purchases/{pid}/submit",body={"version":0,"report_id":rep["id"]},key="second-submit")
            oldtask=row["task_ids"][0]
            row=request("正式驳回","POST",f"/tasks/{oldtask}/decision",actor="manager",
                body={"version":1,"action":"REJECT","comment":"预算依据需要重新核实"},key="second-reject",check=lambda d:d["status"]=="REJECTED")
            row=request("驳回后转草稿","POST",f"/purchases/{pid}/reopen",body={"version":2})
            request("旧报告不可再提交","POST",f"/purchases/{pid}/submit",body={"version":3,"report_id":rep["id"]},key="old-report-001",status=409)
            rep=request("新版本分析","POST",f"/purchases/{pid}/report",body={"version":3})
            row=request("新轮次提交","POST",f"/purchases/{pid}/submit",body={"version":3,"report_id":rep["id"]},key="new-round-001")
            request("旧任务不得批准新轮次","POST",f"/tasks/{oldtask}/decision",actor="manager",
                body={"version":4,"action":"APPROVE"},key="old-task-retry",status=409)
            for i,person in enumerate(["manager","finance"]):
                row=request(f"新轮次{person}通过","POST",f"/tasks/{row['task_ids'][i]}/decision",actor=person,
                    body={"version":4+i,"action":"APPROVE"},key="round2-"+person) if i==0 else request(
                    "新轮次finance通过","POST",f"/tasks/{next_task}/decision",actor=person,
                    body={"version":5,"action":"APPROVE"},key="round2-finance")
                if i==0:
                    next_task=next(t["id"] for t in c.get("/tasks",headers=auth["finance"]).json() if t["purchase_id"]==pid and t["state"]=="PENDING")
            for i,action in enumerate(["order","receive","close"]):
                row=request("模拟"+action,"POST",f"/purchases/{pid}/fulfill/{action}",actor="buyer",
                    body={"version":6+i},key="fulfill-"+action)
            request("关闭后允许删除","DELETE",f"/purchases/{pid}?version=9")
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps({"date":datetime.now().isoformat(timespec="seconds"),"day":day,
        "mode":"real_http_sqlite","passed":len(records),"records":records},ensure_ascii=False,indent=2))
    print("完成",len(records),"项；输出",output)


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--day",type=int,choices=[3,5],required=True)
    p.add_argument("--output",type=Path);args=p.parse_args()
    try:run(args.day,args.output or ROOT/f"results/day{args.day}_last_run.json")
    except Exception as exc:
        print(f"失败：{exc}\n解释器：{sys.executable}\n缺依赖时用同一解释器执行 python -m pip install -r requirements.txt",file=sys.stderr)
        raise SystemExit(1)
