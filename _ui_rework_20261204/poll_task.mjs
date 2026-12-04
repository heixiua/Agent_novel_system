const BASE = "http://127.0.0.1:8770";
const id = process.argv[2];
const r = await fetch(`${BASE}/api/auth/login`, {
  method: "POST", headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ username: "admin", password: "Review#20261204" }),
});
const { access_token } = await r.json();
for (let i = 0; i < 60; i++) {
  const t = await fetch(`${BASE}/api/tasks/${id}`, { headers: { Authorization: `Bearer ${access_token}` } });
  const j = await t.json();
  console.log(i, t.status, JSON.stringify(j).slice(0, 400));
  if (j.status === "succeeded" || j.status === "failed" || j.status === "cancelled") break;
  await new Promise((s) => setTimeout(s, 3000));
}
