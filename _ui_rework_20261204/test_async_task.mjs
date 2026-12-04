const BASE = "http://127.0.0.1:8770";
const BOOK = "444467f261844d1d813d25e9b101c52b";
const r = await fetch(`${BASE}/api/auth/login`, {
  method: "POST", headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ username: "admin", password: "Review#20261204" }),
});
const { access_token } = await r.json();
const H = { "Content-Type": "application/json", Authorization: `Bearer ${access_token}` };
const gen = await fetch(`${BASE}/api/books/${BOOK}/chapters/1/generate-async`, {
  method: "POST", headers: H,
  body: JSON.stringify({ instruction: "只写 120 字左右的片段，用于『运行记录』页面验收，不要写长。", force: true }),
});
console.log("submit", gen.status, await gen.text());
