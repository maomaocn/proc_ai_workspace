"""真实本地 HTTP + SQLite 教学接口；X-Demo-User 是身份模拟，不是正式认证。"""
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Header, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from database import Base, make_database
from models import Purchase
from schemas import PurchaseCreate, PurchasePage, PurchaseRead
from services import BusinessError, new_draft, read_owned, to_read


def create_app(database_url: str | None = None):
    engine, session_factory = make_database(database_url)

    @asynccontextmanager
    async def lifespan(app):
        # create_all 只用于课堂新库，不是数据库迁移工具。
        Base.metadata.create_all(engine)
        yield
        engine.dispose()

    app = FastAPI(title="第二天：采购草稿课堂接口", lifespan=lifespan)

    def database_session():
        with session_factory() as session:
            try:
                yield session
            except Exception:
                session.rollback()
                raise

    def current_user(x_demo_user: Annotated[str | None, Header()] = None):
        # 只用两个人造身份验证归属规则；任何人都能切换，不能部署作正式鉴权。
        if x_demo_user not in {"employee_a", "employee_b"}:
            raise BusinessError(401, "DEMO_IDENTITY_REQUIRED", "请使用 employee_a 或 employee_b 课堂身份")
        return x_demo_user

    @app.exception_handler(BusinessError)
    async def business_error_handler(request, exc):
        return JSONResponse(status_code=exc.status_code, content={
            "error": {"code": exc.code, "message": exc.message}
        })

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request, exc):
        # 与主项目课堂说明一致，显式映射为 400；不依赖 FastAPI 默认的 422。
        details = [{"field": ".".join(map(str, e["loc"])), "message": e["msg"]}
                   for e in exc.errors()]
        return JSONResponse(status_code=400, content={"error": {
            "code": "VALIDATION_ERROR", "message": "输入字段未通过校验", "details": details
        }})

    @app.get("/healthz")
    def health():
        return {"status": "ok", "mode": "classroom", "identity": "simulated"}

    @app.post("/api/v1/procurements", response_model=PurchaseRead, status_code=201)
    def create_procurement(
        body: PurchaseCreate,
        user: str = Depends(current_user),
        session: Session = Depends(database_session),
    ):
        purchase = new_draft(user, body)
        session.add(purchase)
        session.commit()
        session.refresh(purchase)
        return to_read(purchase)

    @app.get("/api/v1/procurements", response_model=PurchasePage)
    def list_procurements(
        user: str = Depends(current_user),
        session: Session = Depends(database_session),
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=100),
    ):
        # 先按身份过滤，再统计、分页；不能查全部记录后让调用方挑选。
        scope = Purchase.requester_id == user
        total = session.scalar(select(func.count()).select_from(Purchase).where(scope)) or 0
        rows = session.scalars(select(Purchase).where(scope).order_by(Purchase.id)
                               .offset((page - 1) * page_size).limit(page_size)).all()
        return PurchasePage(items=[to_read(row) for row in rows], total=total,
                            page=page, page_size=page_size)

    @app.get("/api/v1/procurements/{purchase_id}", response_model=PurchaseRead)
    def get_procurement(
        purchase_id: UUID,
        user: str = Depends(current_user),
        session: Session = Depends(database_session),
    ):
        return to_read(read_owned(session, str(purchase_id), user))

    return app


app = create_app()
