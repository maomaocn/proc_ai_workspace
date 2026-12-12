"""第五天：确定性教学报告、两级审批、通知与一次选择。没有调用模型。"""
from uuid import uuid4
from sqlalchemy import select, update
from core import (Error, Notice, Purchase, Report, Task, Turn, audit, cas,
                  check_version, owned, require, view)


def make_report(s, user, identifier, version):
    require(user, "purchase:use"); row = owned(s, identifier, user); check_version(row, version)
    if row.status != "DRAFT":
        raise Error(409, "STATE_CONFLICT", "只分析草稿")
    report = Report(id=str(uuid4()), purchase_id=row.id, version=row.version,
        snapshot={"purchase": view(row), "mode": "TEACHING_RULE_REPORT",
                  "stages": ["需求", "供应商背景", "价格", "风险", "报告"],
                  "warning": "固定教学报告，不是真实供应商调查；正式项目需有效候选和证据"})
    s.add(report); audit(s, user, "REPORT", row.id)
    return {"id": report.id, "version": report.version, "snapshot": report.snapshot}


def submit(s, user, identifier, version, report_id, kind="NORMAL", reason=""):
    require(user, "purchase:use"); row = owned(s, identifier, user); check_version(row, version)
    if kind == "NORMAL":
        report = s.get(Report, report_id)
        if row.status != "DRAFT" or not report or report.purchase_id != row.id or report.version != version:
            raise Error(409, "STALE_REPORT", "需要当前草稿版本的已核对报告")
        people, target = ["manager", "finance"], "APPROVING"
    else:
        if row.status != "APPROVED" or not 5 <= len(reason.strip()) <= 500:
            raise Error(409, "VOID_INVALID", "已批准未下单且原因5至500字符才可申请作废")
        people, target = ["manager"], "VOID_PENDING"
    cas(s, row, version, status=target, round=row.round + 1)
    tasks = []
    for i, person in enumerate(people):
        task = Task(id=str(uuid4()), purchase_id=row.id, round=row.round,
            stage=i + 1, assignee=person, kind=kind, state="PENDING" if i == 0 else "WAITING")
        s.add(task); tasks.append(task.id)
    audit(s, user, "SUBMIT_" + kind, row.id)
    return {**view(row), "task_ids": tasks}


def decide(s, user, identifier, version, action, comment):
    require(user, "approval:decide")
    task = s.get(Task, identifier)
    if not task:
        raise Error(404, "NOT_FOUND", "任务不存在")
    row = s.get(Purchase, task.purchase_id); check_version(row, version)
    if task.assignee != user.id or row.owner == user.id:
        raise Error(403, "FORBIDDEN", "不是指定审批人或发生自审")
    expected = "VOID_PENDING" if task.kind == "VOID" else "APPROVING"
    if row.status != expected or task.state != "PENDING" or task.round != row.round:
        raise Error(409, "STATE_CONFLICT", "不是当前有效待办")
    if action == "REJECT" and not 5 <= len(comment.strip()) <= 500:
        raise Error(400, "REASON_TOO_SHORT", "驳回理由需要5至500个字符")
    siblings = list(s.scalars(select(Task).where(Task.purchase_id == row.id,
        Task.round == row.round).order_by(Task.stage)))
    next_task = next((t for t in siblings if t.state == "WAITING"), None)
    if task.kind == "VOID":
        target = "VOIDED" if action == "APPROVE" else "APPROVED"
    elif action == "REJECT":
        target = "REJECTED"
    else:
        target = "APPROVING" if next_task else "APPROVED"
    cas(s, row, version, status=target)
    task.state, task.comment = action, comment.strip()
    if action == "REJECT":
        for t in siblings:
            if t.state == "WAITING": t.state = "SKIPPED"
    elif next_task:
        next_task.state = "PENDING"
    # 与状态和决定共用事务；task.id 唯一标识本次结果事件。
    s.add(Notice(event="result:" + task.id, recipient=row.owner, purchase_id=row.id,
                 content=f"第{task.stage}级{action}，当前状态{target}，意见：{comment.strip()}"))
    audit(s, user, "DECIDE_" + action, row.id)
    return view(row)


def fulfill(s, user, identifier, version, action):
    require(user, "fulfillment:write")
    row = s.get(Purchase, identifier)
    if not row or row.deleted: raise Error(404, "NOT_FOUND", "申请不存在")
    check_version(row, version)
    rules = {"order": ("APPROVED", "ORDERED"), "receive": ("ORDERED", "RECEIVED"),
             "close": ("RECEIVED", "CLOSED")}
    before, after = rules[action]
    if row.status != before: raise Error(409, "STATE_CONFLICT", "不可跳级或在作废待审时履约")
    cas(s, row, version, status=after); audit(s, user, "SIMULATED_" + action.upper(), row.id)
    return view(row)


def confirm_turn(s, user, identifier, purchase_id):
    turn = s.get(Turn, identifier)
    if not turn or turn.owner != user.id: raise Error(403, "FORBIDDEN", "不是本人查询轮次")
    if turn.confirmed:
        if turn.selected != [purchase_id]: raise Error(409, "SELECTION_LOCKED", "本轮已经确认，请重新发起查询")
        return {"id": turn.id, "selected": turn.selected, "readonly": True}
    owned(s, purchase_id, user)
    result = s.execute(update(Turn).where(Turn.id == identifier, Turn.confirmed.is_(False))
        .values(selected=[purchase_id], confirmed=True).execution_options(synchronize_session=False))
    if result.rowcount != 1: raise Error(409, "SELECTION_LOCKED", "本轮已经确认")
    return {"id": identifier, "selected": [purchase_id], "readonly": True}


def remind(s, user, identifier, send):
    turn = s.get(Turn, identifier)
    if not turn or turn.owner != user.id or not turn.confirmed:
        raise Error(409, "SELECT_FIRST", "请先确认本人目标申请")
    row = owned(s, turn.selected[0], user)
    task = s.scalar(select(Task).where(Task.purchase_id == row.id, Task.round == row.round,
                                      Task.state == "PENDING"))
    if not task or row.status not in {"APPROVING", "VOID_PENDING"}:
        raise Error(409, "NO_PENDING_TASK", "当前无待审批任务")
    event = f"remind:{turn.id}:{task.id}"
    preview = {"recipient": task.assignee, "content": f"请处理申请 {row.id}", "sent": False}
    if send:
        if not s.get(Notice, event):
            s.add(Notice(event=event, recipient=task.assignee, purchase_id=row.id,
                         content=preview["content"]))
        preview["sent"] = True
    return preview
