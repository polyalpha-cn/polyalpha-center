import urllib.request, urllib.error, json, os

os.environ.pop("ALL_PROXY", None)
os.environ.pop("all_proxy", None)
os.environ.pop("http_proxy", None)
os.environ.pop("https_proxy", None)

url  = "http://127.0.0.1:8000/api/auth/login"
body = json.dumps({
    "email":    "gaoran1113@qq.com",
    "password": "qazqazqaz",
}).encode()

req = urllib.request.Request(url, data=body,
      headers={"Content-Type": "application/json"}, method="POST")
try:
    with urllib.request.urlopen(req) as r:
        data = json.loads(r.read())
        print("登录成功！")
        print("access_token:", data["access_token"])
        print("username:", data["username"], "| tier:", data["tier_label"])
except urllib.error.HTTPError as e:
    print(e.code, e.read().decode(errors="replace"))
