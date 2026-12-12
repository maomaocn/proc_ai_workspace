"""第三至五天课堂服务；仅绑定本机；真实登录、真实本地数据写入。"""
import os
from pathlib import Path
from typing import Literal
from uuid import uuid4
from fastapi import Depends, FastAPI, Header, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from core import (Error, Notice, Purchase, Task, Turn, authenticate, create_purchase,
                  database, delete_batch, edit_purchase, lifecycle, login, once, require, view)
from schemas import PurchaseCreate
import workflow


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(Body):
    username: str
    password: str


class Version(Body):
    version: int = Field(ge=0, strict=True)


class Edit(Version):
    purchase: PurchaseCreate


class DeleteItem(Version):
    id: str


class Batch(Body):
    items: list[DeleteItem] = Field(min_length=1, max_length=100)


class Submission(Version):
    report_id: str


class Void(Version):
    reason: str = Field(min_length=5, max_length=500)


class Decision(Version):
    action: Literal["APPROVE", "REJECT"]
    comment: str = Field(default="", max_length=500)


class Selection(Body):
    purchase_id: str


class Reminder(Body):
    send: bool = Field(strict=True)


def create_app(url=None):
    engine, factory = database(url or os.environ.get("CLASSROOM_DB_URL") or
                              f"sqlite:///{Path(__file__).with_name('classroom_v3.sqlite3')}")
    app = FastAPI(title="第三至五天：后端递进课堂版")
    app.state.factory = factory

    def session():
        # yield 退出时统一提交；任一业务异常都回滚整笔请求。
        with factory() as s:
            try:
                yield s
                s.commit()
            except Exception:
                s.rollback(); raise

    def current(authorization: str | None = Header(None), s=Depends(session)):
        if not authorization or not authorization.startswith("Bearer "):
            raise Error(401, "UNAUTHORIZED", "需要登录")
        return authenticate(s, authorization[7:])

    def key(idempotency_key: str = Header(min_length=8, max_length=100)):
        return idempotency_key

    @app.exception_handler(Error)
    async def business(request, exc):
        return JSONResponse(status_code=exc.status, content={"error": {"code": exc.code, "message": exc.message}})

    @app.exception_handler(RequestValidationError)
    async def validation(request, exc):
        return JSONResponse(status_code=400, content={"error": {"code": "VALIDATION_ERROR",
            "message": "输入未通过校验", "fields": [list(x["loc"]) for x in exc.errors()]}})

    @app.get("/healthz")
    def health(): return {"status": "ok", "mode": "local_classroom"}

    @app.post("/login")
    def sign_in(body: Credentials, s=Depends(session)): return login(s, body.username, body.password)

    @app.get("/me")
    def me(user=Depends(current)): return {"id": user.id, "permissions": user.permissions}

    @app.post("/purchases", status_code=201)
    def create(body: PurchaseCreate, user=Depends(current), s=Depends(session)):
        return create_purchase(s, user, body)

    @app.get("/purchases")
    def listing(user=Depends(current), s=Depends(session), page: int = Query(1, ge=1)):
        require(user, "purchase:use")
        scope = (Purchase.owner == user.id) & Purchase.deleted.is_(False)
        rows = s.scalars(select(Purchase).where(scope).order_by(Purchase.id).offset((page-1)*10).limit(10))
        return {"items": [view(r) for r in rows], "total": s.scalar(select(func.count()).select_from(Purchase).where(scope))}

    @app.get("/purchases/{identifier}")
    def detail(identifier: str, user=Depends(current), s=Depends(session)):
        from core import owned
        require(user, "purchase:use"); return view(owned(s, identifier, user))

    @app.patch("/purchases/{identifier}")
    def edit(identifier: str, body: Edit, user=Depends(current), s=Depends(session)):
        return edit_purchase(s, user, identifier, body.version, body.purchase)

    @app.post("/purchases/batch-delete")
    def batch(body: Batch, user=Depends(current), s=Depends(session)):
        return delete_batch(s, user, body.items)

    @app.delete("/purchases/{identifier}")
    def delete(identifier: str, version: int = Query(ge=0), user=Depends(current), s=Depends(session)):
        return delete_batch(s, user, [DeleteItem(id=identifier, version=version)])

    for action in ["cancel", "reopen"]:
        def register(action):
            @app.post(f"/purchases/{{identifier}}/{action}", name=action)
            def perform(identifier: str, body: Version, user=Depends(current), s=Depends(session)):
                return lifecycle(s, user, identifier, body.version, action)
        register(action)

    @app.post("/purchases/{identifier}/report")
    def report(identifier: str, body: Version, user=Depends(current), s=Depends(session)):
        return workflow.make_report(s, user, identifier, body.version)

    @app.post("/purchases/{identifier}/submit")
    def submit(identifier: str, body: Submission, k=Depends(key), user=Depends(current), s=Depends(session)):
        return once(s, user, "submit:"+identifier, k, body.model_dump(),
                    lambda: workflow.submit(s, user, identifier, body.version, body.report_id))

    @app.post("/purchases/{identifier}/void")
    def void(identifier: str, body: Void, k=Depends(key), user=Depends(current), s=Depends(session)):
        return once(s, user, "void:"+identifier, k, body.model_dump(), lambda:
                    workflow.submit(s, user, identifier, body.version, "", "VOID", body.reason))

    @app.get("/tasks")
    def tasks(user=Depends(current), s=Depends(session)):
        require(user, "approval:decide")
        return [{"id": t.id, "purchase_id": t.purchase_id, "state": t.state, "stage": t.stage,
                 "round": t.round, "kind": t.kind} for t in s.scalars(select(Task).where(Task.assignee == user.id))]

    @app.post("/tasks/{identifier}/decision")
    def decide(identifier: str, body: Decision, k=Depends(key), user=Depends(current), s=Depends(session)):
        return once(s, user, "decide:"+identifier, k, body.model_dump(), lambda:
                    workflow.decide(s, user, identifier, body.version, body.action, body.comment))

    @app.post("/purchases/{identifier}/fulfill/{action}")
    def fulfill(identifier: str, action: Literal["order", "receive", "close"], body: Version,
                k=Depends(key), user=Depends(current), s=Depends(session)):
        return once(s, user, "fulfill:"+identifier+":"+action, k, body.model_dump(),
                    lambda: workflow.fulfill(s, user, identifier, body.version, action))

    @app.get("/notices")
    def notices(user=Depends(current), s=Depends(session)):
        rows = s.scalars(select(Notice).where(Notice.recipient == user.id)).all()
        return {"unread": sum(not n.read for n in rows), "items": [
            {"event": n.event, "content": n.content, "read": n.read} for n in rows]}

    @app.post("/notices/{event}/read")
    def read_notice(event: str, user=Depends(current), s=Depends(session)):
        n = s.get(Notice, event)
        if not n or n.recipient != user.id: raise Error(403, "FORBIDDEN", "不是本人消息")
        n.read = True; return {"read": True}

    @app.post("/progress/turns")
    def turn(user=Depends(current), s=Depends(session)):
        require(user, "purchase:use")
        t = Turn(id=str(uuid4()), owner=user.id); s.add(t)
        return {"id": t.id, "instruction": "本轮确认后锁定；再次要求查询时创建新轮次"}

    @app.post("/progress/turns/{identifier}/confirm")
    def confirm(identifier: str, body: Selection, user=Depends(current), s=Depends(session)):
        return workflow.confirm_turn(s, user, identifier, body.purchase_id)

    @app.post("/progress/turns/{identifier}/remind")
    def remind(identifier: str, body: Reminder, user=Depends(current), s=Depends(session)):
        return workflow.remind(s, user, identifier, body.send)

    return app


app = create_app()
