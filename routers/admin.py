"""
routers/admin.py — Admin-only management endpoints.

All routes require CENTER_MASTER_SECRET via Bearer token (require_admin dependency).

Routes:
  POST /api/admin/invites          — bulk-create invite codes from explicit list
  POST /api/admin/invites/generate — auto-generate random invite codes
  POST /api/admin/leaderboard/rebuild — force-rebuild leaderboard cache
"""
from __future__ import annotations

import logging
import random
import string
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from database import get_db
from dependencies import require_admin
from routers.leaderboard import _compute_leaderboard, _save_leaderboard

logger = logging.getLogger("center.admin")

router = APIRouter(prefix="/api/admin", tags=["Admin"])


# ─────────────────────────────────────────────────────────────────────────────
# Request models
# ─────────────────────────────────────────────────────────────────────────────

class CreateInvitesRequest(BaseModel):
    codes:        list[str]
    max_uses:     int = 1
    expires_days: int = 30


class GenerateInvitesRequest(BaseModel):
    count:        int = 5
    max_uses:     int = 1
    expires_days: int = 30


# ─────────────────────────────────────────────────────────────────────────────
# Helper
# ─────────────────────────────────────────────────────────────────────────────

def _random_code(length: int = 8) -> str:
    """Generate an uppercase alphanumeric code of given length."""
    alphabet = string.ascii_uppercase + string.digits
    return "".join(random.choices(alphabet, k=length))


def _build_invite_rows(
    codes: list[str],
    max_uses: int,
    expires_days: int,
) -> list[dict[str, Any]]:
    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=expires_days)
    ).isoformat()

    return [
        {
            "code":       code.strip().upper(),
            "max_uses":   max_uses,
            "use_count":  0,
            "expires_at": expires_at,
        }
        for code in codes
        if code.strip()
    ]


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/admin/invites
# ─────────────────────────────────────────────────────────────────────────────

def create_invites(
    body: CreateInvitesRequest,
    _: None = Depends(require_admin),
) -> dict[str, Any]:
    """
    Bulk-create invite codes from an explicit list.

    Codes are upper-cased and trimmed. Duplicate codes in the DB will cause
    a constraint error (code is PK); handle by returning what was inserted.
    """
    db = get_db()

    if not body.codes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="codes 不能为空",
        )

    rows = _build_invite_rows(body.codes, body.max_uses, body.expires_days)
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="所有 codes 均为空字符串",
        )

    try:
        result = db.table("invite_codes").insert(rows).execute()
        created_codes = [r["code"] for r in (result.data or [])]
    except Exception as e:
        logger.error(f"[admin] 插入邀请码失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"创建邀请码失败: {e}",
        )

    logger.info(f"[admin] 创建了 {len(created_codes)} 个邀请码")

    return {
        "created": len(created_codes),
        "codes":   created_codes,
    }


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/admin/invites/generate
# ─────────────────────────────────────────────────────────────────────────────

def generate_invites(
    body: GenerateInvitesRequest,
    _: None = Depends(require_admin),
) -> dict[str, Any]:
    """
    Auto-generate `count` random 8-character uppercase alphanumeric invite codes.
    """
    db = get_db()

    if body.count < 1 or body.count > 500:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="count 必须在 1–500 之间",
        )

    # Generate unique codes (retry on collision up to 3x per slot)
    codes: list[str] = []
    attempts = 0
    while len(codes) < body.count and attempts < body.count * 3:
        candidate = _random_code(8)
        if candidate not in codes:
            codes.append(candidate)
        attempts += 1

    rows = _build_invite_rows(codes, body.max_uses, body.expires_days)

    try:
        result = db.table("invite_codes").insert(rows).execute()
        inserted_codes = [r["code"] for r in (result.data or [])]
    except Exception as e:
        logger.error(f"[admin] 自动生成邀请码失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"生成邀请码失败: {e}",
        )

    logger.info(f"[admin] 自动生成了 {len(inserted_codes)} 个邀请码")

    return {"codes": inserted_codes}


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/admin/leaderboard/rebuild
# ─────────────────────────────────────────────────────────────────────────────

def rebuild_leaderboard(
    _: None = Depends(require_admin),
) -> dict[str, Any]:
    """
    Force a synchronous leaderboard rebuild and cache save.
    Use this to manually refresh the leaderboard without waiting for the 24 h TTL.
    """
    logger.info("[admin] 强制重建排行榜...")
    try:
        snapshot = _compute_leaderboard()
        _save_leaderboard(snapshot)
    except Exception as e:
        logger.error(f"[admin] 排行榜重建失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"排行榜重建失败: {e}",
        )

    logger.info(f"[admin] 排行榜重建完成，{len(snapshot)} 条记录")

    return {
        "status":  "ok",
        "entries": len(snapshot),
    }


# ── Register route handlers ───────────────────────────────────────────────────

router.add_api_route(
    "/invites",
    create_invites,
    methods=["POST"],
    summary="批量创建邀请码",
    status_code=status.HTTP_201_CREATED,
)

router.add_api_route(
    "/invites/generate",
    generate_invites,
    methods=["POST"],
    summary="自动生成随机邀请码",
    status_code=status.HTTP_201_CREATED,
)

router.add_api_route(
    "/leaderboard/rebuild",
    rebuild_leaderboard,
    methods=["POST"],
    summary="强制重建排行榜缓存",
)
