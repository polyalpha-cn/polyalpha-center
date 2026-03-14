#!/bin/bash
unset ALL_PROXY http_proxy https_proxy HTTP_PROXY HTTPS_PROXY

curl -i -X POST https://api.polyalpha.cn/api/auth/register \
  -H "Content-Type: application/json" \
  -d '{“email”:”gaoran1113@qq.com”,”password”:”qazqazqaz”,”username”:”rr”,”invite_code”:”35WTSLEB”}'
