import urllib.request, urllib.error, json, os

os.environ.pop("ALL_PROXY", None)
os.environ.pop("all_proxy", None)
os.environ.pop("http_proxy", None)
os.environ.pop("https_proxy", None)

url  = "http://127.0.0.1:8000/api/auth/register"
body = json.dumps({
    "email":       "gaoran1113@qq.com",
    "password":    "qazqazqaz",
    "username":    "rr2",
    "invite_code": "O55UZ8RL",
}).encode()

req = urllib.request.Request(url, data=body,
      headers={"Content-Type": "application/json"}, method="POST")
try:
    with urllib.request.urlopen(req) as r:
        print(r.status, json.loads(r.read()))
except urllib.error.HTTPError as e:
    raw = e.read()
    print(e.code, raw.decode(errors="replace"))
