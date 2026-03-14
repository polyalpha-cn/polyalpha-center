"""
routers/report.py — Node report ingestion endpoint.

Routes:
  POST /api/v1/node/report — receive event data from PolyAlpha Node instances
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Header, HTTPException, status

from database import get_db
from models import NodeReportPayload, _build_row

logger = logging.getLogger("center.report")

router = APIRouter(prefix="/api/v1", tags=["Node Report"])


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/v1/node/report
# ─────────────────────────────────────────────────────────────────────────────

def node_report(
    payload: NodeReportPayload,
    x_node_api_key: Optional[str] = Header(default=None, alias="X-Node-API-Key"),
) -> dict[str, Any]:
    """
    Accept an event report from a PolyAlpha Node.

    Authentication via Node API key:
    - Prefers X-Node-API-Key header over payload.node_api_key field.
    - Resolves the key to a user_id via node_api_keys table (indexed lookup).
    - Writes the report row to node_reports with user_id attached.
    - Updates node_api_keys.last_used_at (best-effort, non-fatal).
    """
    db = get_db()

    # ── 1. Resolve API key ────────────────────────────────────────────────────
    api_key = (x_node_api_key or "").strip() or payload.node_api_key.strip()

    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="node_api_key 不能为空",
        )

    # ── 2. Look up user_id from node_api_keys (uses unique index) ─────────────
    try:
        key_result = (
            db.table("node_api_keys")
            .select("user_id")
            .eq("api_key", api_key)
            .single()
            .execute()
        )
        key_row = key_result.data
    except Exception as e:
        logger.warning(f"[report] API Key 查询异常: {type(e).__name__}: {e}")
        key_row = None

    if not key_row or not key_row.get("user_id"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API Key 无效",
        )

    user_id = str(key_row["user_id"])

    # ── 3. Update last_used_at (best-effort) ──────────────────────────────────
    try:
        db.table("node_api_keys").update(
            {"last_used_at": datetime.now(timezone.utc).isoformat()}
        ).eq("api_key", api_key).execute()
    except Exception as e:
        logger.debug(f"[report] 更新 last_used_at 失败（已忽略）: {e}")

    # ── 4. Build row and insert ───────────────────────────────────────────────
    row = _build_row(payload)
    row["user_id"] = user_id   # add user_id that _build_row intentionally omits

    try:
        result = (
            db.table("node_reports")
            .insert(row)
            .execute()
        )
        inserted_id = result.data[0].get("id") if result.data else None
    except Exception as e:
        logger.error(f"[report] Supabase 写入失败: {type(e).__name__}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"数据写入失败: {type(e).__name__}: {e}",
        )

    logger.info(
        f"[report] OK event={payload.event_type} "
        f"node={payload.node_id} user={user_id} "
        f"db_id={inserted_id}"
    )

    return {"status": "success", "id": inserted_id}


# ── Register route handler ────────────────────────────────────────────────────

router.add_api_route(
    "/node/report",
    node_report,
    methods=["POST"],
    summary="节点上报接口",
    status_code=status.HTTP_200_OK,
)
