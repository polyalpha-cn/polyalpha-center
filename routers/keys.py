"""
routers/keys.py — User profile and API key management endpoints.

Routes:
  GET  /api/user/me           — fetch own profile + stats
  POST /api/keys/reset        — regenerate node API key
  GET  /api/user/equity-curve — equity curve data points
  GET  /api/user/positions    — recent closed positions
"""
from __future__ import annotations

import logging
import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status

from database import get_db
from dependencies import get_current_profile
from models import PositionNoteRequest, UserProfileUpdateRequest

logger = logging.getLogger("center.keys")

router = APIRouter(prefix="/api", tags=["User"])


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/user/me
# ─────────────────────────────────────────────────────────────────────────────

def get_me(ctx: dict[str, Any] = Depends(get_current_profile)) -> dict[str, Any]:
    """
    Return the current user's full profile, API key, and trading stats.

    Stats are computed from POSITION_CLOSE events:
      - total_pnl_usdc, win_count, loss_count, total_trades, win_rate
    """
    db      = get_db()
    user    = ctx["user"]
    profile = ctx["profile"] or {}
    user_id = str(user.id)

    # ── Fetch node API key (auto-generate if missing) ────────────────────────
    api_key: Optional[str] = None
    try:
        key_result = (
            db.table("node_api_keys")
            .select("api_key")
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        if key_result.data:
            api_key = key_result.data[0].get("api_key")
    except Exception as e:
        logger.warning(f"[me] 获取 api_key 失败 user_id={user_id}: {e}")

    # If no key exists (registration race or old account), auto-generate one
    if not api_key:
        try:
            new_key = str(uuid.uuid4())
            db.table("node_api_keys").insert(
                {"user_id": user_id, "api_key": new_key}
            ).execute()
            api_key = new_key
            logger.info(f"[me] 自动补生成 api_key user_id={user_id}")
        except Exception as e:
            logger.warning(f"[me] 自动生成 api_key 失败 user_id={user_id}: {e}")

    # ── Fetch POSITION_CLOSE reports for stats ────────────────────────────────
    total_pnl_usdc = 0.0
    win_count      = 0
    loss_count     = 0

    try:
        reports_result = (
            db.table("node_reports")
            .select("pnl_usdc, exit_type")
            .eq("user_id", user_id)
            .eq("event_type", "POSITION_CLOSE")
            .execute()
        )
        rows = reports_result.data or []
        for row in rows:
            pnl = row.get("pnl_usdc") or 0.0
            total_pnl_usdc += pnl
            if pnl > 0:
                win_count += 1
            else:
                loss_count += 1
    except Exception as e:
        logger.warning(f"[me] 获取交易统计失败 user_id={user_id}: {e}")
        rows = []

    total_trades = win_count + loss_count
    win_rate     = (win_count / total_trades) if total_trades > 0 else 0.0

    return {
        "user_id":         user_id,
        "email":           user.email,
        "username":        profile.get("username", ""),
        "tier":            profile.get("tier", 0),
        "public_strategy": profile.get("public_strategy"),
        "api_key":         api_key,
        "stats": {
            "total_pnl_usdc": round(total_pnl_usdc, 4),
            "win_count":      win_count,
            "loss_count":     loss_count,
            "total_trades":   total_trades,
            "win_rate":       round(win_rate, 4),
        },
    }


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/keys/reset
# ─────────────────────────────────────────────────────────────────────────────

def reset_key(ctx: dict[str, Any] = Depends(get_current_profile)) -> dict[str, Any]:
    """
    Generate a new Node API key for the current user.

    Uses upsert (on_conflict=user_id) so this works whether or not the user
    already has a key row. The old key is immediately invalidated.
    """
    db      = get_db()
    user    = ctx["user"]
    user_id = str(user.id)

    new_key = str(uuid.uuid4())

    try:
        db.table("node_api_keys").upsert(
            {"user_id": user_id, "api_key": new_key},
            on_conflict="user_id",
        ).execute()
    except Exception as e:
        logger.error(f"[reset_key] 重置 api_key 失败 user_id={user_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="API Key 重置失败，请稍后重试",
        )

    logger.info(f"[reset_key] user_id={user_id} 已重置 API Key")

    return {
        "api_key": new_key,
        "message": "Key 已重置，请更新 .env 中的 NODE_API_KEY",
    }


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/user/equity-curve
# ─────────────────────────────────────────────────────────────────────────────

def get_equity_curve(
    ctx: dict[str, Any] = Depends(get_current_profile),
) -> dict[str, Any]:
    """
    Return daily equity curve data points from DAILY_SETTLE events.

    Each point: {"date": "YYYY-MM-DD", "equity": float, "daily_pnl": float}
    Ordered ascending by reported_at.
    """
    db      = get_db()
    user    = ctx["user"]
    user_id = str(user.id)

    try:
        result = (
            db.table("node_reports")
            .select("settle_date, reported_at, total_equity, total_pnl_usdc")
            .eq("user_id", user_id)
            .eq("event_type", "DAILY_SETTLE")
            .order("reported_at", desc=False)
            .execute()
        )
        rows = result.data or []
    except Exception as e:
        logger.error(f"[equity_curve] 查询失败 user_id={user_id}: {e}")
        rows = []

    points = []
    for row in rows:
        date = row.get("settle_date") or (
            row["reported_at"][:10] if row.get("reported_at") else None
        )
        if date is None:
            continue
        points.append(
            {
                "date":       date,
                "equity":     row.get("total_equity") or 0.0,
                "daily_pnl":  row.get("total_pnl_usdc") or 0.0,
            }
        )

    return {"data": points, "count": len(points)}


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/user/positions
# ─────────────────────────────────────────────────────────────────────────────

def get_positions(
    ctx: dict[str, Any] = Depends(get_current_profile),
) -> dict[str, Any]:
    """
    Return the 50 most recent POSITION_CLOSE records for the current user.
    """
    db      = get_db()
    user    = ctx["user"]
    user_id = str(user.id)

    try:
        result = (
            db.table("node_reports")
            .select(
                "id, reported_at, market_id, question, direction, "
                "entry_price, close_price, size_usdc, pnl_usdc, pnl_pct, "
                "strategy, domain, exit_type, note"
            )
            .eq("user_id", user_id)
            .eq("event_type", "POSITION_CLOSE")
            .order("reported_at", desc=True)
            .limit(50)
            .execute()
        )
        rows = result.data or []
    except Exception as e:
        logger.error(f"[positions] 查询失败 user_id={user_id}: {e}")
        rows = []

    return {"data": rows, "count": len(rows)}


# ── Register route handlers ───────────────────────────────────────────────────

router.add_api_route(
    "/user/me",
    get_me,
    methods=["GET"],
    summary="获取当前用户资料与统计",
)

router.add_api_route(
    "/keys/reset",
    reset_key,
    methods=["POST"],
    summary="重置 Node API Key",
)

router.add_api_route(
    "/user/equity-curve",
    get_equity_curve,
    methods=["GET"],
    summary="获取资产曲线数据",
)

router.add_api_route(
    "/user/positions",
    get_positions,
    methods=["GET"],
    summary="获取最近持仓记录",
)


# ─────────────────────────────────────────────────────────────────────────────
# PATCH /api/user/positions/{report_id}/note
# ─────────────────────────────────────────────────────────────────────────────

def update_position_note(
    report_id: str,
    body: PositionNoteRequest,
    ctx: dict = Depends(get_current_profile),
) -> dict:
    """PATCH /api/user/positions/{report_id}/note — save review note for a trade."""
    db = get_db()
    user = ctx["user"]
    user_id = str(user.id)

    try:
        result = (
            db.table("node_reports")
            .update({"note": body.note})
            .eq("id", report_id)
            .eq("user_id", user_id)
            .execute()
        )
    except Exception as e:
        logger.error(f"[note] 更新备注失败: {e}")
        raise HTTPException(status_code=500, detail="备注保存失败")

    return {"status": "ok"}


router.add_api_route(
    "/user/positions/{report_id}/note",
    update_position_note,
    methods=["PATCH"],
    summary="更新交易备注",
)


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/user/positions/open
# ─────────────────────────────────────────────────────────────────────────────

def get_open_positions(
    ctx: dict[str, Any] = Depends(get_current_profile),
) -> dict[str, Any]:
    """
    Return the 100 most recent POSITION_OPEN records for the current user.
    These represent currently open/active positions.
    """
    db      = get_db()
    user    = ctx["user"]
    user_id = str(user.id)

    try:
        result = (
            db.table("node_reports")
            .select(
                "id, reported_at, market_id, question, direction, "
                "entry_price, size_usdc, win_probability, confidence_score, "
                "kelly_applied, days_to_close, annualized_roi, "
                "triggered_layers, strategy, domain"
            )
            .eq("user_id", user_id)
            .eq("event_type", "POSITION_OPEN")
            .order("reported_at", desc=True)
            .limit(100)
            .execute()
        )
        rows = result.data or []
    except Exception as e:
        logger.error(f"[open_positions] 查询失败 user_id={user_id}: {e}")
        rows = []

    return {"data": rows, "count": len(rows)}


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/user/history-dates
# ─────────────────────────────────────────────────────────────────────────────

def get_history_dates(
    ctx: dict[str, Any] = Depends(get_current_profile),
) -> dict[str, Any]:
    """
    Return distinct dates (YYYY-MM-DD) that have POSITION_CLOSE records,
    ordered descending.
    """
    db      = get_db()
    user    = ctx["user"]
    user_id = str(user.id)

    try:
        result = (
            db.table("node_reports")
            .select("reported_at")
            .eq("user_id", user_id)
            .eq("event_type", "POSITION_CLOSE")
            .order("reported_at", desc=True)
            .execute()
        )
        rows = result.data or []
    except Exception as e:
        logger.error(f"[history_dates] 查询失败 user_id={user_id}: {e}")
        rows = []

    seen: set = set()
    dates = []
    for row in rows:
        ts = row.get("reported_at", "")
        d = ts[:10] if ts else None
        if d and d not in seen:
            seen.add(d)
            dates.append(d)

    return {"data": dates}


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/user/daily-pnl
# ─────────────────────────────────────────────────────────────────────────────

def get_daily_pnl(
    ctx: dict[str, Any] = Depends(get_current_profile),
) -> dict[str, Any]:
    """
    Return daily PnL from DAILY_SETTLE events ordered ascending.
    Each point: {date, daily_pnl, equity, win_count, loss_count}
    """
    db      = get_db()
    user    = ctx["user"]
    user_id = str(user.id)

    try:
        result = (
            db.table("node_reports")
            .select("settle_date, reported_at, total_pnl_usdc, total_equity, win_count, loss_count")
            .eq("user_id", user_id)
            .eq("event_type", "DAILY_SETTLE")
            .order("reported_at", desc=False)
            .execute()
        )
        rows = result.data or []
    except Exception as e:
        logger.error(f"[daily_pnl] 查询失败 user_id={user_id}: {e}")
        rows = []

    points = []
    for row in rows:
        date = row.get("settle_date") or (row["reported_at"][:10] if row.get("reported_at") else None)
        if not date:
            continue
        points.append({
            "date":       date,
            "daily_pnl":  row.get("total_pnl_usdc") or 0.0,
            "equity":     row.get("total_equity") or 0.0,
            "win_count":  row.get("win_count") or 0,
            "loss_count": row.get("loss_count") or 0,
        })

    return {"data": points}


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/user/layer-stats
# ─────────────────────────────────────────────────────────────────────────────

def get_layer_stats(
    ctx: dict[str, Any] = Depends(get_current_profile),
) -> dict[str, Any]:
    """
    Compute per-strategy and per-layer-combination stats from POSITION_CLOSE records.
    Returns list of {key, count, wins, losses, win_rate, total_pnl, roi_pct, avg_size}.
    """
    db      = get_db()
    user    = ctx["user"]
    user_id = str(user.id)

    try:
        result = (
            db.table("node_reports")
            .select("pnl_usdc, pnl_pct, size_usdc, strategy, triggered_layers, exit_type")
            .eq("user_id", user_id)
            .eq("event_type", "POSITION_CLOSE")
            .execute()
        )
        rows = result.data or []
    except Exception as e:
        logger.error(f"[layer_stats] 查询失败 user_id={user_id}: {e}")
        rows = []

    from collections import defaultdict

    buckets: dict = defaultdict(lambda: {"count": 0, "wins": 0, "losses": 0, "total_pnl": 0.0, "total_size": 0.0})

    for row in rows:
        strategy = row.get("strategy") or "Unknown"
        layers   = row.get("triggered_layers") or []
        pnl      = row.get("pnl_usdc") or 0.0
        size     = row.get("size_usdc") or 0.0

        # Group by strategy
        b = buckets[strategy]
        b["count"] += 1
        b["total_pnl"] += pnl
        b["total_size"] += size
        if pnl > 0:
            b["wins"] += 1
        else:
            b["losses"] += 1

        # Group by layer combination
        if layers:
            layer_key = "L" + "+L".join(str(l) for l in sorted(layers))
            lb = buckets[layer_key]
            lb["count"] += 1
            lb["total_pnl"] += pnl
            lb["total_size"] += size
            if pnl > 0:
                lb["wins"] += 1
            else:
                lb["losses"] += 1

    stats = []
    for key, b in buckets.items():
        count = b["count"]
        wins  = b["wins"]
        total_pnl  = b["total_pnl"]
        total_size = b["total_size"]
        win_rate   = round(wins / count * 100, 1) if count > 0 else 0.0
        roi_pct    = round(total_pnl / total_size * 100, 2) if total_size > 0 else 0.0
        avg_size   = round(total_size / count, 2) if count > 0 else 0.0
        stats.append({
            "key":       key,
            "count":     count,
            "wins":      wins,
            "losses":    b["losses"],
            "win_rate":  win_rate,
            "total_pnl": round(total_pnl, 4),
            "roi_pct":   roi_pct,
            "avg_size":  avg_size,
        })

    stats.sort(key=lambda x: x["count"], reverse=True)
    return {"data": stats}


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/user/positions?date=YYYY-MM-DD  (enhanced with date filter)
# ─────────────────────────────────────────────────────────────────────────────

def get_positions_filtered(
    date: Optional[str] = None,
    ctx: dict[str, Any] = Depends(get_current_profile),
) -> dict[str, Any]:
    """
    Return POSITION_CLOSE records, optionally filtered by date (YYYY-MM-DD).
    Returns up to 200 records ordered by reported_at desc.
    """
    db      = get_db()
    user    = ctx["user"]
    user_id = str(user.id)

    try:
        q = (
            db.table("node_reports")
            .select(
                "id, reported_at, market_id, question, direction, "
                "entry_price, close_price, size_usdc, pnl_usdc, pnl_pct, "
                "strategy, domain, exit_type, triggered_layers, note"
            )
            .eq("user_id", user_id)
            .eq("event_type", "POSITION_CLOSE")
        )
        if date:
            q = q.gte("reported_at", date + "T00:00:00+00:00").lte("reported_at", date + "T23:59:59+00:00")
        result = q.order("reported_at", desc=True).limit(200).execute()
        rows = result.data or []
    except Exception as e:
        logger.error(f"[positions_filtered] 查询失败 user_id={user_id}: {e}")
        rows = []

    return {"data": rows, "count": len(rows)}


# ─── Register new route handlers ─────────────────────────────────────────────

router.add_api_route(
    "/user/positions/open",
    get_open_positions,
    methods=["GET"],
    summary="获取当前持仓（POSITION_OPEN）",
)

router.add_api_route(
    "/user/history-dates",
    get_history_dates,
    methods=["GET"],
    summary="获取有记录的历史日期列表",
)

router.add_api_route(
    "/user/daily-pnl",
    get_daily_pnl,
    methods=["GET"],
    summary="获取每日盈亏数据",
)

router.add_api_route(
    "/user/layer-stats",
    get_layer_stats,
    methods=["GET"],
    summary="获取策略/分层统计",
)

router.add_api_route(
    "/user/history",
    get_positions_filtered,
    methods=["GET"],
    summary="获取历史平仓记录（支持日期筛选）",
)


# ─────────────────────────────────────────────────────────────────────────────
# PATCH /api/user/profile  — update public profile fields
# ─────────────────────────────────────────────────────────────────────────────

def update_profile(
    body: UserProfileUpdateRequest,
    ctx: dict[str, Any] = Depends(get_current_profile),
) -> dict[str, Any]:
    """
    Update mutable user profile fields.
    Currently supports: public_strategy (set to None/empty to hide from leaderboard).
    """
    db      = get_db()
    user    = ctx["user"]
    user_id = str(user.id)

    updates: dict[str, Any] = {}

    # public_strategy: strip whitespace; store None if empty
    if body.public_strategy is not None:
        val = body.public_strategy.strip()
        updates["public_strategy"] = val if val else None

    if not updates:
        return {"status": "ok", "message": "无需更新"}

    try:
        db.table("user_profiles").update(updates).eq("id", user_id).execute()
    except Exception as e:
        logger.error(f"[update_profile] 更新失败 user_id={user_id}: {e}")
        raise HTTPException(status_code=500, detail="资料更新失败")

    logger.info(f"[update_profile] user_id={user_id} 更新字段: {list(updates.keys())}")
    return {"status": "ok", "updated": list(updates.keys())}


router.add_api_route(
    "/user/profile",
    update_profile,
    methods=["PATCH"],
    summary="更新用户公开资料（公开策略等）",
)
