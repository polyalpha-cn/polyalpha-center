"""
手动发一条假的 POSITION_CLOSE 上报，验证写入链路。
"""
import urllib.request, urllib.error, json, os, datetime

os.environ.pop("ALL_PROXY", None)
os.environ.pop("all_proxy", None)
os.environ.pop("http_proxy", None)
os.environ.pop("https_proxy", None)

NODE_API_KEY = "3846e82d-f086-4330-9529-b7d8bec13929"

url  = "http://127.0.0.1:8000/api/v1/node/report"
body = json.dumps({
    "node_api_key": NODE_API_KEY,
    "node_id":      "testnode0001",
    "event_type":   "POSITION_CLOSE",
    "timestamp":    datetime.datetime.utcnow().isoformat() + "Z",
    "data": {
        "market_id":   "test-market-001",
        "question":    "Will this test succeed?",
        "direction":   "YES",
        "entry_price": 0.55,
        "close_price": 1.0,
        "size_usdc":   10.0,
        "pnl_usdc":    4.09,
        "pnl_pct":     0.745,
        "strategy":    "L1+L2",
        "domain":      "Tech",
        "exit_type":   "WON",
    }
}).encode()

req = urllib.request.Request(url, data=body,
      headers={"Content-Type": "application/json"}, method="POST")
try:
    with urllib.request.urlopen(req) as r:
        print("上报成功:", json.loads(r.read()))
except urllib.error.HTTPError as e:
    print("失败:", e.code, e.read().decode(errors="replace"))
