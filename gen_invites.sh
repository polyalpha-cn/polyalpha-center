#!/bin/bash
unset ALL_PROXY http_proxy https_proxy HTTP_PROXY HTTPS_PROXY

curl -i -X POST https://api.polyalpha.cn/api/admin/invites/generate \
  -H "Authorization: Bearer Lxygwqfqsgct14" \
  -H "Content-Type: application/json" \
  -d '{"count": 5, "max_uses": 1, "expires_days": 30}'
