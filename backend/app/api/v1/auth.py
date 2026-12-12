from fastapi import APIRouter, Request, Response

from app.api.deps import CurrentUser, DatabaseSession
from app.core.errors import AppError
from app.core.security import verify_password_or_dummy
from app.schemas.auth import (
    LoginRequest,
    PasswordRecoveryRequest,
    PasswordResetInput,
    TokenResponse,
    UserRead,
)
from app.services.account_security import (
    RECOVERY_MESSAGE,
    clear_remember_cookie,
    find_user,
    remember_login,
    request_recovery,
    reset_password,
    restore_login,
    revoke_cookie_session,
    token_response,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest, request: Request, response: Response, session: DatabaseSession
) -> TokenResponse:
    response.headers["Cache-Control"] = "no-store"
    user = await find_user(session, body.username.strip())
    password_valid = verify_password_or_dummy(
        body.password, user.password_hash if user is not None else None
    )
    if (
        user is None
        or not password_valid
        or not user.is_active
        or user.is_delete
        or user.deleted_at
    ):
        raise AppError(401, "UNAUTHORIZED", "用户名或密码错误")

    await remember_login(session, user, body.remember, request, response)
    return token_response(user)


@router.post("/refresh", response_model=TokenResponse | None)
async def refresh(request: Request, response: Response, session: DatabaseSession):
    response.headers["Cache-Control"] = "no-store"
    return await restore_login(session, request, response)


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response, session: DatabaseSession):
    await revoke_cookie_session(session, request)
    await session.commit()
    clear_remember_cookie(response)


@router.post("/forgot-password")
async def forgot_password(body: PasswordRecoveryRequest, session: DatabaseSession):
    await request_recovery(session, body.username)
    return {"message": RECOVERY_MESSAGE}


@router.post("/reset-password")
async def finish_reset(
    body: PasswordResetInput, request: Request, response: Response, session: DatabaseSession
):
    await reset_password(session, body, request.state.request_id)
    clear_remember_cookie(response)
    response.headers["Cache-Control"] = "no-store"
    return {"message": "密码已重置，请使用新密码重新登录。"}


@router.get("/me", response_model=UserRead)
async def me(user: CurrentUser) -> UserRead:
    return UserRead.model_validate(user)
