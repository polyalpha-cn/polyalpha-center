import urllib.request, urllib.error, json, os

os.environ.pop("ALL_PROXY", None)
os.environ.pop("all_proxy", None)
os.environ.pop("http_proxy", None)
os.environ.pop("https_proxy", None)

# 把登录返回的 access_token 粘贴到这里
ACCESS_TOKEN = "eyJhbGciOiJFUzI1NiIsImtpZCI6IjE3OTFiNjYwLWUxODMtNGE1Yy05NGFjLTFkYTJlMWVmMjZlOSIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJodHRwczovL2txcml5cW54dHNkaXloaGNtc2d2LnN1cGFiYXNlLmNvL2F1dGgvdjEiLCJzdWIiOiI1MWYyMmVjNy0yNjBmLTRhMzQtYWViOS00YjUyOGY4MTBhZTMiLCJhdWQiOiJhdXRoZW50aWNhdGVkIiwiZXhwIjoxNzczNDg3MzEwLCJpYXQiOjE3NzM0ODM3MTAsImVtYWlsIjoiZ2FvcmFuMTExM0BxcS5jb20iLCJwaG9uZSI6IiIsImFwcF9tZXRhZGF0YSI6eyJwcm92aWRlciI6ImVtYWlsIiwicHJvdmlkZXJzIjpbImVtYWlsIl19LCJ1c2VyX21ldGFkYXRhIjp7ImVtYWlsIjoiZ2FvcmFuMTExM0BxcS5jb20iLCJlbWFpbF92ZXJpZmllZCI6dHJ1ZSwicGhvbmVfdmVyaWZpZWQiOmZhbHNlLCJzdWIiOiI1MWYyMmVjNy0yNjBmLTRhMzQtYWViOS00YjUyOGY4MTBhZTMifSwicm9sZSI6ImF1dGhlbnRpY2F0ZWQiLCJhYWwiOiJhYWwxIiwiYW1yIjpbeyJtZXRob2QiOiJwYXNzd29yZCIsInRpbWVzdGFtcCI6MTc3MzQ4MzcxMH1dLCJzZXNzaW9uX2lkIjoiZDYzZjZkZjItNGM5OS00ZDk4LThhNTQtMjhiNzA0ZTg4YWI5IiwiaXNfYW5vbnltb3VzIjpmYWxzZX0.sk7jAYiqR0sEBWedU32WjwrvL74PhOYe8Qo84N4PmD7l9FhXWkMTrV2lzWROWALvp0PpOrGxfFZ0t7UrWMD1RQ"

url = "http://127.0.0.1:8000/api/user/me"
req = urllib.request.Request(url,
      headers={"Authorization": "Bearer " + ACCESS_TOKEN}, method="GET")
try:
    with urllib.request.urlopen(req) as r:
        data = json.loads(r.read())
        print("username :", data["username"])
        print("tier     :", data["tier_label"] if "tier_label" in data else data["tier"])
        print("api_key  :", data["api_key"])
        print("stats    :", data["stats"])
except urllib.error.HTTPError as e:
    print(e.code, e.read().decode(errors="replace"))
