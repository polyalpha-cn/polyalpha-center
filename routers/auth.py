"""
routers/auth.py — Authentication endpoints for PolyAlpha Center.

Routes:
  POST /api/auth/register — register a new user (optional invite code)
  POST /api/auth/login    — sign in, receive access token
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, status

from database import get_db
from pydantic import BaseModel
from models import LoginRequest, RegisterRequest


class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str

logger = logging.getLogger("center.auth")

router = APIRouter(prefix="/api/auth", tags=["Auth"])

# ── Tier label mapping ────────────────────────────────────────────────────────

_TIER_LABELS = {
    0: "普通用户",
    1: "认证用户",
    9: "管理员",
}


def _tier_label(tier: int) -> str:
    return _TIER_LABELS.get(tier, f"tier{tier}")


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/auth/register
# ─────────────────────────────────────────────────────────────────────────────

def register(body: RegisterRequest) -> dict[str, Any]:
    """
    Register a new user.

    Steps:
    1. Validate username uniqueness.
    2. If invite_code provided: validate the code (exists, not expired, has uses left).
       Tier = 1 if valid code used, else tier = 0.
    3. Create Supabase auth user (sign_up).
    4. Insert user_profiles row.
    5. Generate and insert a node_api_key for the new user.
    6. If invite_code was used: increment use_count, record used_by + used_at.
    """
    db = get_db()
    email    = body.email.strip().lower()
    username = body.username.strip()
    password = body.password

    # ── 1. Check username uniqueness ──────────────────────────────────────────
    try:
        existing = (
            db.table("user_profiles")
            .select("id")
            .eq("username", username)
            .execute()
        )
        if existing.data:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"用户名 '{username}' 已被占用",
            )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[register] 查询用户名失败: {e}")
        raise HTTPException(status_code=500, detail="数据库查询失败")

    # ── 2. Validate invite code (optional) ────────────────────────────────────
    tier = 0
    invite_code = body.invite_code.strip() if body.invite_code else None
    code_row: dict | None = None

    if invite_code:
        try:
            code_result = (
                db.table("invite_codes")
                .select("*")
                .eq("code", invite_code)
                .single()
                .execute()
            )
            code_row = code_result.data if code_result.data else None
        except Exception:
            code_row = None

        if code_row is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="邀请码不存在",
            )

        # Check expiry
        expires_at = code_row.get("expires_at")
        if expires_at:
            try:
                exp_dt = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
                if datetime.now(timezone.utc) > exp_dt:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="邀请码已过期",
                    )
            except HTTPException:
                raise
            except Exception:
                pass

        # Check use count
        use_count = code_row.get("use_count", 0)
        max_uses  = code_row.get("max_uses", 1)
        if use_count >= max_uses:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="邀请码已达到最大使用次数",
            )

        tier = 1

    # ── 3. Create Supabase auth user ──────────────────────────────────────────
    try:
        sign_up_result = db.auth.sign_up({"email": email, "password": password})
        if not sign_up_result or not sign_up_result.user:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="注册失败，请检查邮箱格式或密码强度",
            )
        new_user = sign_up_result.user
        user_id  = str(new_user.id)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[register] auth.sign_up 失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"注册失败: {e}",
        )

    # ── 4. Insert user_profiles ───────────────────────────────────────────────
    try:
        profile_row: dict[str, Any] = {
            "id":       user_id,
            "username": username,
            "tier":     tier,
        }
        if invite_code:
            profile_row["invite_code_used"] = invite_code

        db.table("user_profiles").insert(profile_row).execute()
    except Exception as e:
        logger.error(f"[register] 插入 user_profiles 失败: {e}")
        # Auth user was created but profile failed — log but don't expose details
        raise HTTPException(status_code=500, detail="用户资料创建失败，请联系管理员")

    # ── 5. Generate and insert node_api_key ───────────────────────────────────
    try:
        new_api_key = str(uuid.uuid4())
        db.table("node_api_keys").insert(
            {"user_id": user_id, "api_key": new_api_key}
        ).execute()
    except Exception as e:
        logger.error(f"[register] 插入 node_api_keys 失败: {e}")
        # Non-fatal: user can reset key later; don't fail the registration

    # ── 6. Update invite code usage ───────────────────────────────────────────
    if invite_code and code_row is not None:
        try:
            db.table("invite_codes").update(
                {
                    "use_count": (code_row.get("use_count", 0) + 1),
                    "used_by":   user_id,
                    "used_at":   datetime.now(timezone.utc).isoformat(),
                }
            ).eq("code", invite_code).execute()
        except Exception as e:
            logger.warning(f"[register] 更新邀请码使用次数失败: {e}")

    logger.info(f"[register] 新用户注册 user_id={user_id} username={username} tier={tier}")

    return {
        "message":    "注册成功！请查收验证邮件",
        "tier":       tier,
        "tier_label": _tier_label(tier),
    }


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/auth/login
# ─────────────────────────────────────────────────────────────────────────────

def login(body: LoginRequest) -> dict[str, Any]:
    """
    Sign in with email + password.

    Returns access_token, username, and tier on success.
    Returns 401 if credentials are wrong or email is not verified.
    """
    db = get_db()
    email    = body.email.strip().lower()
    password = body.password

    try:
        sign_in_result = db.auth.sign_in_with_password(
            {"email": email, "password": password}
        )
    except Exception as e:
        logger.warning(f"[login] sign_in_with_password 失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="邮箱或密码错误",
        )

    if not sign_in_result or not sign_in_result.session:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="请先完成邮箱验证",
        )

    session = sign_in_result.session
    user    = sign_in_result.user
    user_id = str(user.id)

    # Fetch profile for username and tier
    username = email  # fallback
    tier     = 0

    try:
        profile_result = (
            db.table("user_profiles")
            .select("username, tier")
            .eq("id", user_id)
            .single()
            .execute()
        )
        if profile_result.data:
            username = profile_result.data.get("username", username)
            tier     = profile_result.data.get("tier", 0)
    except Exception as e:
        logger.warning(f"[login] 获取用户资料失败: {e}")

    logger.info(f"[login] 登录成功 user_id={user_id} username={username}")

    return {
        "access_token": session.access_token,
        "token_type":   "bearer",
        "username":     username,
        "tier":         tier,
        "tier_label":   _tier_label(tier),
    }


# ── Register route handlers ───────────────────────────────────────────────────

router.add_api_route(
    "/register",
    register,
    methods=["POST"],
    summary="用户注册",
    status_code=status.HTTP_201_CREATED,
)

router.add_api_route(
    "/login",
    login,
    methods=["POST"],
    summary="用户登录",
)


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/auth/forgot-password
# ─────────────────────────────────────────────────────────────────────────────

def forgot_password(body: ForgotPasswordRequest) -> dict[str, Any]:
    """
    Send a password reset email via Supabase Auth.
    Always returns success to avoid leaking whether an email is registered.
    """
    db = get_db()
    try:
        db.auth.reset_password_for_email(
            body.email.strip().lower(),
            options={"redirect_to": "https://polyalpha.cn"},
        )
        logger.info(f"[forgot-password] 重置邮件已发送: {body.email[:4]}***")
    except Exception as e:
        logger.warning(f"[forgot-password] 发送失败: {e}")
    return {"message": "如果该邮箱已注册，重置链接已发送至您的邮箱"}


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/auth/reset-password
# ─────────────────────────────────────────────────────────────────────────────

def reset_password(body: ResetPasswordRequest) -> dict[str, Any]:
    """
    Verify recovery token and update password.
    Token comes from the URL hash #access_token=...&type=recovery.
    """
    db = get_db()
    if len(body.new_password) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="密码长度至少 8 位",
        )
    try:
        user_resp = db.auth.get_user(body.token)
        if not user_resp or not user_resp.user:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="重置链接无效或已过期",
            )
        user_id = str(user_resp.user.id)
        db.auth.admin.update_user_by_id(user_id, {"password": body.new_password})
        logger.info(f"[reset-password] 密码已重置 user_id={user_id}")
        return {"message": "密码已重置，请重新登录"}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[reset-password] 失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="密码重置失败，链接可能已过期，请重新申请",
        )


router.add_api_route(
    "/forgot-password",
    forgot_password,
    methods=["POST"],
    summary="发送密码重置邮件",
)

router.add_api_route(
    "/reset-password",
    reset_password,
    methods=["POST"],
    summary="重置密码",
)
