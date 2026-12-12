"""递进课堂版：同步 ORM + SQLite。演示账号与数据不可用于生产。"""
import hashlib
import hmac
import json
import secrets
import time
from uuid import uuid4

from sqlalchemy import JSON, Boolean, Integer, String, create_engine, select, update
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from schemas import PurchaseCreate


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    password_hash: Mapped[str] = mapped_column(String)
    permissions: Mapped[list] = mapped_column(JSON)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class LoginToken(Base):
    __tablename__ = "login_tokens"
    digest: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String)
    expires: Mapped[int] = mapped_column(Integer)


class Purchase(Base):
    __tablename__ = "purchases_v3"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    owner: Mapped[str] = mapped_column(String, index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String, default="DRAFT")
    version: Mapped[int] = mapped_column(Integer, default=0)
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    round: Mapped[int] = mapped_column(Integer, default=0)


class Task(Base):
    __tablename__ = "tasks"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    purchase_id: Mapped[str] = mapped_column(String, index=True)
    round: Mapped[int] = mapped_column(Integer)
    stage: Mapped[int] = mapped_column(Integer)
    assignee: Mapped[str] = mapped_column(String)
    kind: Mapped[str] = mapped_column(String, default="NORMAL")
    state: Mapped[str] = mapped_column(String)
    comment: Mapped[str] = mapped_column(String, default="")


class Report(Base):
    __tablename__ = "reports"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    purchase_id: Mapped[str] = mapped_column(String, index=True)
    version: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSON)


class Audit(Base):
    __tablename__ = "audit"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid4()))
    actor: Mapped[str] = mapped_column(String)
    action: Mapped[str] = mapped_column(String)
    resource: Mapped[str] = mapped_column(String)


class Notice(Base):
    __tablename__ = "notices"
    event: Mapped[str] = mapped_column(String, primary_key=True)
    recipient: Mapped[str] = mapped_column(String, index=True)
    purchase_id: Mapped[str] = mapped_column(String)
    content: Mapped[str] = mapped_column(String)
    read: Mapped[bool] = mapped_column(Boolean, default=False)


class Replay(Base):
    __tablename__ = "replays"
    identity: Mapped[str] = mapped_column(String, primary_key=True)
    digest: Mapped[str] = mapped_column(String)
    result: Mapped[dict] = mapped_column(JSON)


class Turn(Base):
    __tablename__ = "query_turns"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    owner: Mapped[str] = mapped_column(String)
    selected: Mapped[list] = mapped_column(JSON, default=list)
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)


class Error(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message


def password_hash(password, salt=None):
    # 课堂展示加盐与慢哈希；正式项目使用 pwdlib/Argon2，不复用演示密码。
    salt = salt or secrets.token_hex(16)
    value = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100000).hex()
    return salt + ":" + value


def database(url):
    engine = create_engine(url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory.begin() as s:
        for name, permissions in {
            "employee_a": ["purchase:use"], "employee_b": ["purchase:use"],
            "manager": ["approval:decide"], "finance": ["approval:decide"],
            "buyer": ["fulfillment:write"],
        }.items():
            if not s.get(User, name):
                s.add(User(id=name, password_hash=password_hash("ClassroomOnly2026!"),
                           permissions=permissions))
    return engine, factory


def login(s, username, password):
    user = s.get(User, username)
    if not user or not user.active:
        raise Error(401, "LOGIN_FAILED", "账号或密码不正确")
    salt = user.password_hash.split(":")[0]
    if not hmac.compare_digest(user.password_hash, password_hash(password, salt)):
        raise Error(401, "LOGIN_FAILED", "账号或密码不正确")
    raw = secrets.token_urlsafe(32)
    s.add(LoginToken(digest=hashlib.sha256(raw.encode()).hexdigest(), user_id=user.id,
                     expires=int(time.time()) + 3600))
    return {"access_token": raw, "token_type": "bearer"}


def authenticate(s, raw):
    token = s.get(LoginToken, hashlib.sha256(raw.encode()).hexdigest())
    if not token or token.expires <= time.time():
        raise Error(401, "UNAUTHORIZED", "需要有效登录")
    user = s.get(User, token.user_id)
    if not user or not user.active:
        raise Error(401, "UNAUTHORIZED", "账号不可用")
    return user


def require(user, permission):
    if permission not in user.permissions:
        raise Error(403, "FORBIDDEN", "缺少操作权限")


def owned(s, identifier, user):
    row = s.get(Purchase, identifier)
    if not row or row.deleted:
        raise Error(404, "NOT_FOUND", "申请不存在")
    if row.owner != user.id:
        raise Error(403, "FORBIDDEN", "只能操作本人申请")
    return row


def view(row):
    return {"id": row.id, "owner": row.owner, **row.payload,
            "status": row.status, "version": row.version, "round": row.round}


def audit(s, user, action, identifier):
    s.add(Audit(actor=user.id, action=action, resource=identifier))


def cas(s, row, version, **changes):
    # 条件更新把版本比较与写入放在同一 SQL 中，防止先读后写的竞争。
    result = s.execute(update(Purchase).where(Purchase.id == row.id,
        Purchase.version == version, Purchase.deleted.is_(False)).values(
            **changes, version=version + 1).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        raise Error(409, "STATE_CONFLICT", "版本已变化，请刷新后重试")
    s.expire(row)


def check_version(row, version):
    if row.version != version:
        raise Error(409, "STATE_CONFLICT", "版本已变化，请刷新后重试")


def create_purchase(s, user, body):
    require(user, "purchase:use")
    # 延续第二天的 Schema，金额始终由后端重新计算。
    payload = body.model_dump(mode="json")
    from decimal import Decimal
    payload["total_budget"] = str((Decimal(payload["unit_price_limit"]) * body.quantity).quantize(Decimal("0.01")))
    row = Purchase(id=str(uuid4()), owner=user.id, payload=payload)
    s.add(row); s.flush(); audit(s, user, "CREATE", row.id)
    return view(row)


def edit_purchase(s, user, identifier, version, body):
    require(user, "purchase:use"); row = owned(s, identifier, user)
    check_version(row, version)
    if row.status != "DRAFT":
        raise Error(409, "STATE_CONFLICT", "仅草稿可编辑，审批中先撤销")
    from decimal import Decimal
    payload = body.model_dump(mode="json")
    payload["total_budget"] = str((Decimal(payload["unit_price_limit"]) * body.quantity).quantize(Decimal("0.01")))
    cas(s, row, version, payload=payload)
    audit(s, user, "EDIT", row.id)
    return view(row)


DELETABLE = {"DRAFT", "CLOSED", "CANCELLED", "REJECTED", "VOIDED"}


def delete_batch(s, user, items):
    require(user, "purchase:use")
    if not items or len(items) > 100 or len({x.id for x in items}) != len(items):
        raise Error(400, "INVALID_BATCH", "选择1至100条不同记录")
    rows = []
    # 全部校验后再更新；调用方事务确保中途冲突也整批回滚。
    for item in items:
        row = owned(s, item.id, user); check_version(row, item.version)
        if row.status not in DELETABLE:
            raise Error(409, "STATE_CONFLICT", "含不可删除记录，整批未执行")
        rows.append((row, item.version))
    for row, version in rows:
        cas(s, row, version, deleted=True); audit(s, user, "DELETE", row.id)
    return {"deleted_ids": [row.id for row, _ in rows]}


def lifecycle(s, user, identifier, version, action):
    require(user, "purchase:use"); row = owned(s, identifier, user); check_version(row, version)
    allowed = {"cancel": ({"DRAFT", "APPROVING"}, "CANCELLED"),
               "reopen": ({"CANCELLED", "REJECTED"}, "DRAFT")}
    states, target = allowed[action]
    if row.status not in states:
        raise Error(409, "STATE_CONFLICT", "当前状态不允许此动作")
    cas(s, row, version, status=target)
    if action == "cancel":
        for task in s.scalars(select(Task).where(Task.purchase_id == row.id,
                         Task.state.in_(["PENDING", "WAITING"]))):
            task.state = "CANCELLED"
    audit(s, user, action.upper(), row.id)
    return view(row)


def once(s, user, operation, key, payload, perform):
    # 键按用户和动作隔离；同键不同载荷必须冲突，先查重放再检查旧版本。
    identity = json.dumps([user.id, operation, key], ensure_ascii=False)
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    old = s.get(Replay, identity)
    if old:
        if old.digest != digest:
            raise Error(409, "IDEMPOTENCY_CONFLICT", "同一幂等键对应不同内容")
        return old.result
    result = perform()
    s.add(Replay(identity=identity, digest=digest, result=result))
    return result
