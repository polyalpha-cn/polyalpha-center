"""
routers/leaderboard.py — Public leaderboard endpoint with 24-hour cache.

Routes:
  GET /api/leaderboard — fetch sorted leaderboard of tier-1 users

Cache strategy:
  - Check leaderboard_cache for the most recent snapshot.
  - If age < 24 h → serve from cache (cache_status="fresh").
  - If age >= 24 h → serve stale data, trigger background rebuild (cache_status="rebuilding").
  - If no cache exists → compute synchronously, save, and return.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, BackgroundTasks

from database import get_db

logger = logging.getLogger("center.leaderboard")

router = APIRouter(prefix="/api", tags=["Leaderboard"])

_CACHE_TTL_HOURS = 24


# ─────────────────────────────────────────────────────────────────────────────
# Helper: compute leaderboard
# ─────────────────────────────────────────────────────────────────────────────

def _compute_leaderboard() -> list[dict[str, Any]]:
    """
    Compute a fresh leaderboard snapshot.

    Algorithm:
    1. Fetch all tier=1 (verified) user_profiles.
    2. Batch-query POSITION_CLOSE reports for those user_ids.
    3. Aggregate per user: total_pnl, win_count, loss_count, last_active.
    4. Sort by total_pnl DESC, assign rank.
    5. Return list of dicts — user_id is NOT included for privacy.
    """
    db = get_db()

    # Step 1: get verified users (with public_strategy, fallback if column missing)
    try:
        profiles_result = (
            db.table("user_profiles")
            .select("id, username, public_strategy")
            .eq("tier", 1)
            .execute()
        )
        profiles = profiles_result.data or []
    except Exception:
        # Fallback: public_strategy column may not exist yet
        try:
            profiles_result = (
                db.table("user_profiles")
                .select("id, username")
                .eq("tier", 1)
                .execute()
            )
            profiles = profiles_result.data or []
        except Exception as e:
            logger.error(f"[leaderboard] 获取认证用户失败: {e}")
            return []

    if not profiles:
        return []

    user_ids       = [p["id"] for p in profiles]
    username_by    = {p["id"]: p["username"] for p in profiles}
    strategy_by    = {p["id"]: (p.get("public_strategy") or None) for p in profiles}

    # Step 2: batch query POSITION_CLOSE reports
    try:
        reports_result = (
            db.table("node_reports")
            .select("user_id, pnl_usdc, exit_type, reported_at")
            .in_("user_id", user_ids)
            .eq("event_type", "POSITION_CLOSE")
            .execute()
        )
        reports = reports_result.data or []
    except Exception as e:
        logger.error(f"[leaderboard] 获取交易记录失败: {e}")
        reports = []

    # Step 3: aggregate per user
    aggregates: dict[str, dict[str, Any]] = {}
    for uid in user_ids:
        aggregates[uid] = {
            "total_pnl_usdc": 0.0,
            "win_count":      0,
            "loss_count":     0,
            "last_active":    None,
        }

    for row in reports:
        uid = row.get("user_id")
        if uid not in aggregates:
            continue
        pnl = row.get("pnl_usdc") or 0.0
        aggregates[uid]["total_pnl_usdc"] += pnl
        if pnl > 0:
            aggregates[uid]["win_count"] += 1
        else:
            aggregates[uid]["loss_count"] += 1

        reported_at = row.get("reported_at")
        if reported_at:
            current_last = aggregates[uid]["last_active"]
            if current_last is None or reported_at > current_last:
                aggregates[uid]["last_active"] = reported_at

    # Step 4: build and sort entries
    entries = []
    for uid, agg in aggregates.items():
        total   = agg["win_count"] + agg["loss_count"]
        win_rate = (agg["win_count"] / total) if total > 0 else 0.0
        strategy = strategy_by.get(uid)
        entries.append(
            {
                "username":        username_by.get(uid, "unknown"),
                "total_pnl_usdc":  round(agg["total_pnl_usdc"], 4),
                "win_rate":        round(win_rate, 4),
                "win_count":       agg["win_count"],
                "loss_count":      agg["loss_count"],
                "total_trades":    total,
                "last_active":     agg["last_active"],
                "public_strategy": strategy,   # None = private; str = strategy name
            }
        )

    entries.sort(key=lambda e: e["total_pnl_usdc"], reverse=True)

    # Step 5: assign rank
    for i, entry in enumerate(entries, start=1):
        entry["rank"] = i

    return entries


def _save_leaderboard(snapshot: list[dict[str, Any]]) -> None:
    """Persist a computed leaderboard snapshot to leaderboard_cache."""
    db = get_db()
    try:
        db.table("leaderboard_cache").insert(
            {
                "computed_at": datetime.now(timezone.utc).isoformat(),
                "snapshot":    snapshot,
            }
        ).execute()
        logger.info(f"[leaderboard] 缓存已保存，共 {len(snapshot)} 条")
    except Exception as e:
        logger.error(f"[leaderboard] 保存缓存失败: {e}")


def _rebuild_leaderboard() -> None:
    """Background task: recompute and save leaderboard."""
    logger.info("[leaderboard] 后台重建排行榜...")
    try:
        snapshot = _compute_leaderboard()
        _save_leaderboard(snapshot)
        logger.info(f"[leaderboard] 后台重建完成，{len(snapshot)} 条")
    except Exception as e:
        logger.error(f"[leaderboard] 后台重建失败: {e}")


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/leaderboard
# ─────────────────────────────────────────────────────────────────────────────

def get_leaderboard(
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    """
    Return the current leaderboard, served from cache when fresh.

    cache_status values:
      "fresh"       — cache is < 24 h old, returned as-is
      "rebuilding"  — cache is stale, returned but background rebuild is queued
      "computed"    — no cache existed; freshly computed and saved
    """
    db  = get_db()
    now = datetime.now(timezone.utc)

    # ── Check cache ───────────────────────────────────────────────────────────
    cache_row: dict | None = None
    try:
        cache_result = (
            db.table("leaderboard_cache")
            .select("id, computed_at, snapshot")
            .order("computed_at", desc=True)
            .limit(1)
            .execute()
        )
        if cache_result.data:
            cache_row = cache_result.data[0]
    except Exception as e:
        logger.warning(f"[leaderboard] 读取缓存失败: {e}")

    if cache_row:
        computed_at_str = cache_row.get("computed_at", "")
        try:
            computed_at = datetime.fromisoformat(
                computed_at_str.replace("Z", "+00:00")
            )
        except Exception:
            computed_at = now - timedelta(hours=_CACHE_TTL_HOURS + 1)

        age = now - computed_at
        snapshot = cache_row.get("snapshot") or []

        if age < timedelta(hours=_CACHE_TTL_HOURS):
            # Cache is fresh
            return {
                "data":         snapshot,
                "computed_at":  computed_at_str,
                "cache_status": "fresh",
            }
        else:
            # Cache is stale — return it but trigger background rebuild
            background_tasks.add_task(_rebuild_leaderboard)
            return {
                "data":         snapshot,
                "computed_at":  computed_at_str,
                "cache_status": "rebuilding",
            }

    # ── No cache — compute now ────────────────────────────────────────────────
    logger.info("[leaderboard] 无缓存，立即计算...")
    snapshot = _compute_leaderboard()
    _save_leaderboard(snapshot)

    return {
        "data":         snapshot,
        "computed_at":  now.isoformat(),
        "cache_status": "computed",
    }


# ── Register route handler ────────────────────────────────────────────────────

router.add_api_route(
    "/leaderboard",
    get_leaderboard,
    methods=["GET"],
    summary="全网排行榜（24h 缓存）",
)
