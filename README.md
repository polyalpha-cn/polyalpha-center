# PolyAlpha Center Server

轻量级数据收集枢纽，接收全球 PolyAlpha Node 节点上报，写入 Supabase PostgreSQL。

---

## 快速启动

### 1. 安装依赖

```bash
cd polyalpha-center
pip install -r requirements.txt
```

### 2. 配置环境变量

```bash
cp .env.example .env
```

编辑 `.env`，填入：
- `SUPABASE_URL` — Supabase 控制台 → Project Settings → API → Project URL
- `SUPABASE_SERVICE_KEY` — **必须使用 `service_role` Key**（不是 `anon` Key）
  > ⚠️ `service_role` Key 拥有绕过 RLS 的写权限，请勿提交到 Git 或暴露给前端

### 3. 在 Supabase 中建表

在 Supabase SQL Editor 中执行以下 DDL（一次性操作）：

```sql
CREATE TABLE IF NOT EXISTS node_reports (
    id                BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at        TIMESTAMPTZ DEFAULT NOW(),

    -- 节点标识
    node_id           TEXT        NOT NULL,
    event_type        TEXT        NOT NULL,   -- POSITION_OPEN | POSITION_CLOSE | DAILY_SETTLE
    reported_at       TIMESTAMPTZ,

    -- 交易核心字段（可为空，取决于 event_type）
    market_id         TEXT,
    question          TEXT,
    direction         TEXT,                   -- YES | NO | BOTH
    entry_price       DOUBLE PRECISION,
    close_price       DOUBLE PRECISION,
    size_usdc         DOUBLE PRECISION,
    pnl_usdc          DOUBLE PRECISION,
    pnl_pct           DOUBLE PRECISION,

    -- 策略标签
    strategy          TEXT,
    domain            TEXT,
    exit_type         TEXT,

    -- 风险模型字段
    win_probability   DOUBLE PRECISION,
    confidence_score  DOUBLE PRECISION,
    kelly_applied     DOUBLE PRECISION,
    days_to_close     DOUBLE PRECISION,
    annualized_roi    DOUBLE PRECISION,
    triggered_layers  JSONB,                  -- e.g. [1, 2]

    -- DAILY_SETTLE 专属
    settle_date       DATE,
    total_pnl_usdc    DOUBLE PRECISION,
    win_rate          DOUBLE PRECISION,
    win_count         INTEGER,
    loss_count        INTEGER,
    total_equity      DOUBLE PRECISION,

    -- 完整原始数据备份（脱敏，API Key 已替换为 ***REDACTED***）
    raw_data          JSONB
);

-- 常用查询索引
CREATE INDEX IF NOT EXISTS idx_node_reports_node_id    ON node_reports (node_id);
CREATE INDEX IF NOT EXISTS idx_node_reports_event_type ON node_reports (event_type);
CREATE INDEX IF NOT EXISTS idx_node_reports_created_at ON node_reports (created_at DESC);
```

### 4. 启动服务

```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

健康检查：`http://127.0.0.1:8000/health`
交互式 API 文档：`http://127.0.0.1:8000/docs`

---

## 对外暴露（Cloudflare Tunnel）

> 前提：已在 Cloudflare 控制台将 `api.polyalpha.cn` 的 DNS 指向你的 Tunnel。

**方法 A — 快速临时隧道（无需预先创建 Tunnel）**

```bash
cloudflared tunnel --hostname api.polyalpha.cn --url http://127.0.0.1:8000
```

**方法 B — 持久化命名隧道（推荐生产使用）**

```bash
# 1. 创建隧道（一次性）
cloudflared tunnel create polyalpha-center

# 2. 路由域名到隧道（一次性）
cloudflared tunnel route dns polyalpha-center api.polyalpha.cn

# 3. 启动隧道（后台常驻）
cloudflared tunnel run polyalpha-center
```

**验证联通性：**

```bash
curl https://api.polyalpha.cn/health
# 预期返回：{"status":"ok","db":"connected","version":"1.0.0"}
```

---

## API 说明

| 端点 | 方法 | 说明 |
|------|------|------|
| `/health` | GET | 健康检查，返回 DB 连接状态 |
| `/api/v1/node/report` | POST | 节点上报（POSITION_OPEN / CLOSE / DAILY_SETTLE） |
| `/docs` | GET | Swagger 交互式文档（FastAPI 自动生成） |

---

## 目录结构

```
polyalpha-center/
├── main.py          # FastAPI 应用核心
├── models.py        # Pydantic 数据校验模型
├── requirements.txt
├── .env.example     # 配置模板
└── README.md
```
