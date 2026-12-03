"""验证网页通道 API 全链路（不依赖真实登录）。"""
import json
import sys
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")
B = "http://127.0.0.1:8770"


def call(path, data=None, tok=None, method=None):
    h = {"Content-Type": "application/json"}
    if tok:
        h["Authorization"] = "Bearer " + tok
    body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
    try:
        r = urllib.request.urlopen(urllib.request.Request(B + path, data=body, headers=h, method=method), timeout=60)
        return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"_err": e.code, "_body": e.read().decode()[:300]}
    except Exception as e:
        return {"_err": "exc", "_body": str(e)[:200]}


fails = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'} {name} {detail}")
    if not cond:
        fails.append(name)


tok = call("/api/auth/login", {"username": "admin", "password": "admin"})["access_token"]
check("登录", bool(tok))

# 1) 站点列表
r = call("/api/web-ai/sites", tok=tok)
check("sites 200", "sites" in r, str(r)[:120])
if "sites" in r:
    ids = [s["id"] for s in r["sites"]]
    check("5 个站点", len(ids) == 5, str(ids))
    check("含 doubao", "doubao" in ids, str(ids))
    check("含 pending", "pending" in r, str(list(r.keys())))

# 2) pending
r = call("/api/web-ai/pending?site=doubao", tok=tok)
check("pending 200", r.get("ok") is True, str(r)[:100])
check("pending 说明不重发", "不会自动重发" in str(r.get("note", "")), str(r.get("note"))[:60])

# 3) 未登录时 check 应返回 ok:False 但不崩
r = call("/api/web-ai/check?site=doubao", tok=tok)
check("check 返回结构", "logged_in" in r, str(r)[:120])
print("   check 详情:", {k: r.get(k) for k in ("ok", "logged_in", "note")})

# 4) 未登录时 ask 应明确报错
r = call("/api/web-ai/ask", {"site": "doubao", "prompt": "测试", "timeout": 30}, tok)
is_err = ("_err" in r) or (r.get("ok") is False)
check("未登录 ask 明确失败", is_err, str(r)[:160])

# 5) 未知站点应 400
r = call("/api/web-ai/ask", {"site": "nope", "prompt": "x", "timeout": 30}, tok)
check("未知站点报错", "_err" in r or r.get("ok") is False, str(r)[:100])

# 6) probe 诊断端点
r = call("/api/web-ai/probe?site=doubao&headless=true", tok=tok)
check("probe 200", r.get("ok") is True, str(r)[:100])
check("probe 有 selector_hits", isinstance(r.get("selector_hits"), dict), str(r.get("selector_hits"))[:80])
check("probe 有 contenteditables", isinstance(r.get("contenteditables"), list), str(r.get("contenteditables"))[:60])
check("probe 有 buttons", isinstance(r.get("buttons"), list), f"{len(r.get('buttons') or [])} buttons")
check("probe 有登录判定", "logged_in" in r, str(r.get("logged_in")))
print("   probe logged_in:", r.get("logged_in"), "| why:", r.get("why"))

# 7) probe 未知站点应报错
r = call("/api/web-ai/probe?site=nope", tok=tok)
check("probe 未知站点报错", "_err" in r or r.get("ok") is False, str(r)[:80])

print(f"\n=== {13 - len(fails)}/13 PASS ===")
sys.exit(1 if fails else 0)
