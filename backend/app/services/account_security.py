import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.errors import AppError
from app.core.security import hash_password
from app.db.soft_delete import get_live
from app.models.account_security import PasswordResetRequest, RememberSession
from app.models.approval import AuditEvent
from app.models.identity import User
from app.schemas.auth import PasswordResetIssued, PasswordResetRead, TokenResponse, UserRead

REMEMBER_COOKIE = settings.auth_cookie_name
REMEMBER_DAYS = 30
RECOVERY_MESSAGE = "若账号存在且已启用，申请已提交。请联系管理员核验身份并领取一次性重置码。"


def secret_hash(value):
    return hashlib.sha256(value.encode()).hexdigest()


def security_audit(session, actor_id, action, user_id, request_id, details=None):
    session.add(
        AuditEvent(
            actor_id=actor_id,
            action=action,
            resource_type="user",
            resource_id=user_id,
            request_id=request_id,
            after_json=details,
        )
    )


async def find_user(session, username):
    user = await session.scalar(
        select(User)
        .where(User.username == username)
        .options(
            selectinload(User.role_assignments),
            selectinload(User.department),
        )
        .execution_options(populate_existing=True)
    )

    if user:
        from app.services.access import load_access

        await load_access(session, user)
    return user


def token_response(user):
    from app.core.security import create_access_token

    token, expires = create_access_token(user.id, user.roles, user.auth_version)
    return TokenResponse(access_token=token, expires_at=expires, user=UserRead.model_validate(user))


def clear_remember_cookie(response):
    response.delete_cookie(
        REMEMBER_COOKIE,
        path="/",
        httponly=True,
        samesite="strict",
        secure=settings.app_env == "production",
    )


async def revoke_cookie_session(session, request):
    token = request.cookies.get(REMEMBER_COOKIE)
    if token and len(token) <= 128:
        await session.execute(
            update(RememberSession)
            .where(
                RememberSession.token_hash == secret_hash(token),
                RememberSession.revoked_at.is_(None),
            )
            .values(revoked_at=datetime.now(UTC))
        )


async def remember_login(session, user, remember, request, response):
    await revoke_cookie_session(session, request)
    if remember:
        raw = secrets.token_urlsafe(32)
        expires = datetime.now(UTC) + timedelta(days=REMEMBER_DAYS)
        session.add(
            RememberSession(
                user_id=user.id,
                token_hash=secret_hash(raw),
                auth_version=user.auth_version,
                expires_at=expires,
            )
        )
        response.set_cookie(
            REMEMBER_COOKIE,
            raw,
            max_age=REMEMBER_DAYS * 86400,
            expires=expires,
            path="/",
            httponly=True,
            samesite="strict",
            secure=settings.app_env == "production",
        )
    else:
        clear_remember_cookie(response)
    await session.commit()


async def restore_login(session, request, response):
    raw = request.cookies.get(REMEMBER_COOKIE)
    if not raw or len(raw) > 128:
        return None
    row = await session.scalar(
        select(RememberSession)
        .where(
            RememberSession.token_hash == secret_hash(raw),
        )
        .execution_options(populate_existing=True)
    )
    now = datetime.now(UTC)
    if row is None or row.revoked_at or row.expires_at <= now:
        clear_remember_cookie(response)
        return None
    user = await session.scalar(
        select(User)
        .where(User.id == row.user_id)
        .options(
            selectinload(User.role_assignments),
            selectinload(User.department),
        )
        .execution_options(populate_existing=True)
    )
    if (
        user is None
        or not user.is_active
        or user.is_delete
        or user.deleted_at
        or user.auth_version != row.auth_version
    ):
        clear_remember_cookie(response)
        return None
    from app.services.access import load_access

    await load_access(session, user)
    return token_response(user)


async def request_recovery(session, username):
    username = username.strip()
    if not username:
        raise AppError(422, "VALIDATION_ERROR", "请输入用户名")
    # Serialize per account, including unknown usernames, without revealing account existence.
    digest = hmac.new(settings.jwt_secret_key.encode(), username.encode(), hashlib.sha256).digest()
    key = int.from_bytes(digest[:8], "big", signed=True)
    await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})
    now = datetime.now(UTC)
    recent = await session.scalar(
        select(func.count())
        .select_from(PasswordResetRequest)
        .where(
            PasswordResetRequest.username == username,
            PasswordResetRequest.created_at > now - timedelta(minutes=15),
        )
    )
    if recent >= 3:
        return
    user = await find_user(session, username)
    existing = await session.scalar(
        select(PasswordResetRequest)
        .where(
            PasswordResetRequest.username == username,
            PasswordResetRequest.status.in_(["PENDING", "ISSUED"]),
        )
        .order_by(PasswordResetRequest.created_at.desc())
        .limit(1)
    )
    if existing and existing.expires_at > now:
        if existing.user_id is None and user and user.is_active:
            existing.user_id = user.id
            await session.commit()
        return
    if existing:
        existing.status = "EXPIRED"
        existing.code_hash = None
    session.add(
        PasswordResetRequest(
            username=username,
            user_id=user.id if user and user.is_active else None,
            expires_at=now + timedelta(hours=24),
            created_at=now,
        )
    )
    await session.commit()


async def decide_recovery(session, identifier, actor, body, request_id):
    row = await get_live(session, PasswordResetRequest, identifier)
    if not row or row.user_id is None:
        raise AppError(404, "NOT_FOUND", "密码找回申请不存在")
    user = await session.scalar(select(User).where(User.id == row.user_id).with_for_update())
    row = await session.scalar(
        select(PasswordResetRequest)
        .where(
            PasswordResetRequest.id == identifier,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user.id == actor.id:
        raise AppError(403, "SELF_APPROVAL_FORBIDDEN", "自己的找回申请需由另一位管理员核验")
    if user.account_type == "super_admin" or (
        actor.account_type != "super_admin" and user.account_type != "employee"
    ):
        raise AppError(403, "FORBIDDEN", "密码找回目标不在当前管理范围内")
    if (
        not user.is_active
        or user.is_delete
        or user.deleted_at
        or row.status != "PENDING"
        or row.expires_at <= datetime.now(UTC)
    ):
        raise AppError(409, "STATE_CONFLICT", "申请已处理、已过期或账号已停用")
    comment = body.comment.strip()
    if len(comment) < 2:
        raise AppError(422, "VALIDATION_ERROR", "请输入核验意见")
    raw = None
    if body.action == "ISSUE":
        if not body.identity_verified:
            raise AppError(422, "IDENTITY_VERIFICATION_REQUIRED", "请先通过独立渠道核验申请人身份")
        raw = secrets.token_urlsafe(32)
        row.status = "ISSUED"
        row.code_hash = secret_hash(raw)
        row.expires_at = datetime.now(UTC) + timedelta(minutes=15)
    else:
        row.status = "REJECTED"
    row.reviewer_id = actor.id
    row.review_comment = comment
    row.reviewed_at = datetime.now(UTC)
    security_audit(
        session,
        actor.id,
        "auth.recovery_reviewed",
        user.id,
        request_id,
        {"recovery_id": str(row.id), "status": row.status},
    )
    await session.commit()
    await session.refresh(row)
    return PasswordResetIssued(request=PasswordResetRead.model_validate(row), reset_code=raw)


async def reset_password(session, body, request_id):
    invalid = AppError(400, "INVALID_RESET_CODE", "重置码无效或已过期，请联系管理员重新申请")
    user = await session.scalar(
        select(User)
        .where(User.username == body.username.strip())
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None or not user.is_active:
        raise invalid
    row = await session.scalar(
        select(PasswordResetRequest)
        .where(
            PasswordResetRequest.user_id == user.id,
            PasswordResetRequest.status == "ISSUED",
        )
        .order_by(PasswordResetRequest.created_at.desc())
        .with_for_update()
        .limit(1)
        .execution_options(populate_existing=True)
    )
    if row is None or row.expires_at <= datetime.now(UTC) or row.failed_attempts >= 5:
        raise invalid
    if not row.code_hash or not secrets.compare_digest(
        row.code_hash, secret_hash(body.reset_code.strip())
    ):
        row.failed_attempts += 1
        if row.failed_attempts >= 5:
            row.status = "LOCKED"
            row.code_hash = None
        await session.commit()
        raise invalid
    user.password_hash = hash_password(body.new_password)
    user.auth_version += 1
    row.status = "USED"
    row.code_hash = None
    await session.execute(
        update(RememberSession)
        .where(RememberSession.user_id == user.id, RememberSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    await session.execute(
        update(PasswordResetRequest)
        .where(
            PasswordResetRequest.user_id == user.id,
            PasswordResetRequest.id != row.id,
            PasswordResetRequest.status.in_(["PENDING", "ISSUED"]),
        )
        .values(status="CANCELLED", code_hash=None)
    )
    security_audit(
        session, user.id, "auth.password_reset", user.id, request_id, {"recovery_id": str(row.id)}
    )
    await session.commit()
