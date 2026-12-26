"""服务层组织业务对象与权限；创建时不接受外部指定申请人或批准状态。"""
from decimal import Decimal
from uuid import uuid4

from sqlalchemy.orm import Session

from models import Purchase
from schemas import PurchaseCreate, PurchaseRead


class BusinessError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        self.status_code, self.code, self.message = status_code, code, message


def new_draft(user: str, body: PurchaseCreate) -> Purchase:
    # 本课只实现创建草稿。批准、撤销等动作不在这个函数内发生。
    return Purchase(
        id=str(uuid4()), requester_id=user,
        title=body.title, category=body.category,
        item_description=body.item_description, quantity=body.quantity,
        unit_price_cents=int(body.unit_price_limit * 100),
        total_budget_cents=int(body.total_budget * 100),
        purpose=body.purpose, status="DRAFT", version=0,
    )


def read_owned(session: Session, purchase_id: str, user: str) -> Purchase:
    purchase = session.get(Purchase, purchase_id)
    if purchase is None:
        raise BusinessError(404, "NOT_FOUND", "采购申请不存在")
    if purchase.requester_id != user:
        raise BusinessError(403, "FORBIDDEN", "只能查看自己的课堂申请")
    return purchase


def to_read(row: Purchase) -> PurchaseRead:
    # 数据库以分保存，API 仍以十进制的元返回。主项目 PostgreSQL 用 NUMERIC。
    return PurchaseRead(
        id=row.id, requester_id=row.requester_id, title=row.title,
        category=row.category, item_description=row.item_description,
        quantity=row.quantity, purpose=row.purpose, status=row.status, version=row.version,
        unit_price_limit=(Decimal(row.unit_price_cents) / 100).quantize(Decimal("0.01")),
        total_budget=(Decimal(row.total_budget_cents) / 100).quantize(Decimal("0.01")),
    )
