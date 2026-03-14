"""
dependencies.py — FastAPI dependency functions for PolyAlpha Center.

Provides:
  - get_current_user: validate Supabase Bearer token
  - get_current_profile: fetch user_profiles row for authenticated user
  - require_admin: validate CENTER_MASTER_SECRET for admin-only endpoints
"""
from __future__ import annotations

import os
import logging
from typing import Any, Optional

from fastapi import Depends, Header, HTTPException, status

from database import get_db

logger = logging.getLogger("center.deps")

CENTER_MASTER_SECRET = os.environ.get("CENTER_MASTER_SECRET", "")


def get_current_user(authorization: Optional[str] = Header(default=None)) -> Any:
    """
    Extract and validate a Supabase Bearer token from the Authorization header.

    Raises 401 if the header is missing, malformed, or the token is invalid.
    Returns the Supabase User object on success.
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="缺少或无效的 Authorization header",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token 不能为空",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        db = get_db()
        response = db.auth.get_user(token)
        if not response or not response.user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token 无效或已过期",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return response.user
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(f"[auth] Token 验证失败: {type(e).__name__}: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token 验证失败",
            headers={"WWW-Authenticate": "Bearer"},
        )


def get_current_profile(
    user: Any = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Fetch the user_profiles row for the currently authenticated user.

    Returns a dict with keys:
      - "user": Supabase User object
      - "profile": dict with username, tier, etc. (or None if not found)
    """
    try:
        db = get_db()
        result = (
            db.table("user_profiles")
            .select("*")
            .eq("id", str(user.id))
            .single()
            .execute()
        )
        profile = result.data if result.data else None
    except Exception as e:
        logger.warning(f"[profile] 查询用户资料失败: {type(e).__name__}: {e}")
        profile = None

    return {"user": user, "profile": profile}


def require_admin(authorization: Optional[str] = Header(default=None)) -> None:
    """
    Validate that the request carries the CENTER_MASTER_SECRET as a Bearer token.

    This is a simple secret-based gate for admin endpoints — not tied to Supabase
    auth. Raises 403 if the secret doesn't match.
    """
    if not CENTER_MASTER_SECRET:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="管理员功能未配置（CENTER_MASTER_SECRET 未设置）",
        )

    expected = f"Bearer {CENTER_MASTER_SECRET}"
    if authorization != expected:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="无效的管理员凭证",
        )
