"""
models.py - PolyAlpha Center Server 数据模型

严格对应 Node 端 strategy/cloud_sync.py 发送的 JSON Payload：

  {
    "node_api_key": "...",
    "node_id":      "sha256[:16]",
    "event_type":   "POSITION_OPEN" | "POSITION_CLOSE" | "DAILY_SETTLE",
    "timestamp":    "ISO8601 UTC",
    "data":         { ... }   # 因 event_type 而异
  }
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field


# ─────────────────────────────────────────────
# data 子模型（按 event_type 分类）
# ─────────────────────────────────────────────

class PositionOpenData(BaseModel):
    """POSITION_OPEN 事件的 data 字段"""
    position_id:      Optional[int]   = None
    market_id:        str             = ""
    question:         str             = ""
    direction:        str             = ""       # "YES" | "NO" | "BOTH"
    entry_price:      float           = 0.0
    size_usdc:        float           = 0.0
    win_probability:  float           = 0.0      # LLM 折扣后的胜率
    confidence_score: float           = 0.0      # 引擎综合置信度
    kelly_full:       float           = 0.0      # 满 Kelly 比例
    kelly_applied:    float           = 0.0      # 实际应用比例
    days_to_close:    Optional[float] = None
    annualized_roi:   Optional[float] = None
    triggered_layers: list[int]       = Field(default_factory=list)
    strategy:         str             = ""       # "L1+L2" | "SPREAD" | "TAIL" 等
    domain:           str             = ""       # "AI" | "Crypto" | "Science" | "Tech"


class PositionCloseData(BaseModel):
    """POSITION_CLOSE 事件的 data 字段"""
    position_id:  Optional[int]   = None
    market_id:    str             = ""
    question:     str             = ""
    direction:    str             = ""
    entry_price:  float           = 0.0
    close_price:  float           = 0.0
    size_usdc:    float           = 0.0
    pnl_usdc:     float           = 0.0
    pnl_pct:      float           = 0.0
    strategy:     str             = ""
    domain:       str             = ""
    exit_type:    str             = ""   # "WON"|"LOST"|"TAKE_PROFIT"|"STOP_LOSS"|"REBALANCE"


class DailySettleData(BaseModel):
    """DAILY_SETTLE 事件的 data 字段"""
    date:           str             = ""   # "YYYY-MM-DD"
    win_count:      Optional[int]   = None
    loss_count:     Optional[int]   = None
    total_pnl_usdc: Optional[float] = None
    win_rate:       Optional[float] = None
    open_count:     Optional[int]   = None
    total_equity:   Optional[float] = None
    # 允许额外字段扩展（日后 daily_settle.py 增加新统计无需改此处）
    model_config = {"extra": "allow"}


# ─────────────────────────────────────────────
# 顶层 Payload 模型（Node 上报的完整请求体）
# ─────────────────────────────────────────────

class NodeReportPayload(BaseModel):
    """
    Node 上报的完整 Payload。

    data 字段保持 Any 类型，在接口层按 event_type 做二次解析，
    同时将原始 data 原封不动存入 raw_data (JSONB) 作为备份。
    """
    node_api_key: str
    node_id:      str
    event_type:   str        # "POSITION_OPEN" | "POSITION_CLOSE" | "DAILY_SETTLE"
    timestamp:    datetime
    data:         dict[str, Any] = Field(default_factory=dict)

    @property
    def parsed_open(self) -> PositionOpenData:
        return PositionOpenData(**self.data)

    @property
    def parsed_close(self) -> PositionCloseData:
        return PositionCloseData(**self.data)

    @property
    def parsed_settle(self) -> DailySettleData:
        return DailySettleData(**self.data)


# ─────────────────────────────────────────────
# Auth request models
# ─────────────────────────────────────────────

class RegisterRequest(BaseModel):
    """Request body for POST /api/auth/register"""
    email:       str
    password:    str
    username:    str
    invite_code: Optional[str] = None


class LoginRequest(BaseModel):
    """Request body for POST /api/auth/login"""
    email:    str
    password: str


# ─────────────────────────────────────────────
# Row builder (moved from old main.py)
# ─────────────────────────────────────────────

def _build_row(payload: NodeReportPayload) -> dict[str, Any]:
    """
    Map a NodeReportPayload to a node_reports table row dict.

    Extracts all known fields from payload.data; unknown fields are
    preserved only in raw_data (JSONB). None values are stripped so
    Supabase omits those columns (uses DB defaults / NULL).

    NOTE: user_id is NOT included here — the caller must add it after
    resolving the api_key to a user_id via node_api_keys lookup.
    """
    d = payload.data
    et = payload.event_type

    row: dict[str, Any] = {
        # ── Identity / meta ───────────────────────────────────────
        "node_id":    payload.node_id,
        "event_type": et,
        "reported_at": payload.timestamp.astimezone(timezone.utc).isoformat(),

        # ── Full payload backup (JSONB) — api_key redacted ────────
        "raw_data": {
            "node_api_key": "***REDACTED***",
            "node_id":      payload.node_id,
            "event_type":   et,
            "timestamp":    payload.timestamp.isoformat(),
            "data":         d,
        },

        # ── Common trade fields ───────────────────────────────────
        "market_id":        d.get("market_id"),
        "question":         d.get("question"),
        "direction":        d.get("direction"),
        "entry_price":      d.get("entry_price"),
        "close_price":      d.get("close_price"),
        "size_usdc":        d.get("size_usdc"),
        "pnl_usdc":         d.get("pnl_usdc"),
        "pnl_pct":          d.get("pnl_pct"),
        "strategy":         d.get("strategy"),
        "domain":           d.get("domain"),
        "exit_type":        d.get("exit_type"),

        # ── Signal / sizing fields ────────────────────────────────
        "win_probability":  d.get("win_probability"),
        "confidence_score": d.get("confidence_score"),
        "kelly_applied":    d.get("kelly_applied"),
        "days_to_close":    d.get("days_to_close"),
        "annualized_roi":   d.get("annualized_roi"),
        "triggered_layers": d.get("triggered_layers"),   # stored as JSONB array

        # ── DAILY_SETTLE specific fields ──────────────────────────
        "settle_date":    d.get("date"),          # "YYYY-MM-DD" string
        "total_pnl_usdc": d.get("total_pnl_usdc"),
        "win_rate":       d.get("win_rate"),
        "win_count":      d.get("win_count"),
        "loss_count":     d.get("loss_count"),
        "total_equity":   d.get("total_equity"),
    }

    # Strip None values — Supabase treats missing keys as NULL automatically
    return {k: v for k, v in row.items() if v is not None}


class PositionNoteRequest(BaseModel):
    """Request body for PATCH /api/user/positions/{report_id}/note"""
    note: str


class UserProfileUpdateRequest(BaseModel):
    """Request body for PATCH /api/user/profile"""
    public_strategy: Optional[str] = None   # None or "" = private; str = strategy name
