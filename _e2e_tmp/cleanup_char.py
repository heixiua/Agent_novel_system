import httpx
BASE = "http://127.0.0.1:8770/api"
BID = "aa7bae98325e482a87723c29f1887986"
c = httpx.Client(base_url=BASE, timeout=30)
login = c.post("/auth/login", json={"username": "admin", "password": "admin"}).json()
c.headers["Authorization"] = "Bearer " + login["access_token"]
before = c.get(f"/books/{BID}/assets").json()["assets"]
tests = [a for a in before if a["kind"] == "character" and a.get("summary") == "测试用角色"]
print("FOUND=" + str([(a["id"], a["name"]) for a in tests]))
for a in tests:
    r = c.delete(f"/books/{BID}/assets/{a['id']}")
    print("DEL " + a["id"] + " status=" + str(r.status_code))
after = c.get(f"/books/{BID}/assets").json()["assets"]
print("TOTAL=" + str(len(after)) + " CHARS=" + str(len([a for a in after if a["kind"] == "character"])))
