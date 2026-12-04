const BASE = "http://127.0.0.1:8770";
const r = await fetch(`${BASE}/api/auth/login`, {
  method: "POST", headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ username: "admin", password: "Review#20261204" }),
});
const j = await r.json();
console.log("login", r.status, Object.keys(j));
const token = j.access_token;
if (!token) process.exit(1);
const t0 = Date.now();
const c = await fetch(`${BASE}/api/books/444467f261844d1d813d25e9b101c52b/chapters/1/continue`, {
  method: "POST",
  headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
  body: JSON.stringify({ intent: "continue", cursor: 120, before: "第一章正文占位。", after: "（后文）", count: 2, instruction: "只写一句，用于验收" }),
});
console.log("status", c.status, "ms", Date.now() - t0);
const text = await c.text();
console.log(text.slice(0, 1200));

