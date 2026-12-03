import http from "node:http";

const USER = { id: "1", username: "admin", display_name: "管理员", is_admin: true };
const BOOK_ID = "testbook";

const chapterText = "这是一个用于验证超字数提示条的测试章节正文，".repeat(700); // >3000 字

const board = {
  ok: true,
  global_card: { title: "全局大纲", summary: "", empty: true },
  volumes: [
    {
      volume_no: 1,
      name: "第一卷",
      summary: "主角穿越到古代县衙，从一桩诈冒案开始步步为营，卷入朝堂与市籍之争。",
      meta: { chapters: 28, target_words: 84000, target_chapters: 28, cards: 2 },
      expand_content: "本卷聚焦主角立足：诈冒案立身、东家压迫、市籍制度对抗，最终在县城站稳脚跟。",
      cards: [
        {
          no: 1,
          title: "诈冒",
          summary: "太清元年冬，建康县衙审一桩市籍诈冒案，主角附身原身当堂自辩，反将一军。",
          tags: [
            { label: "悬念", value: "中" },
            { label: "转折", value: "中等" },
          ],
          foreshadow_count: 3,
        },
        {
          no: 2,
          title: "东家咬他",
          summary: "孙茂在堂上发难，主角以记忆中的律条化解，反让东家自曝其短。",
          tags: [{ label: "爽点", value: "强" }],
          foreshadow_count: 0,
        },
      ],
    },
    {
      volume_no: 2,
      name: "第二卷",
      summary: "主角入府城，周旋于士族与商会之间。",
      meta: { chapters: 30, target_words: 90000, target_chapters: 30, cards: 1 },
      expand_content: "府城线展开：结交新势力、遭遇旧敌，埋下朝堂主线伏笔。",
      cards: [
        {
          no: 30,
          title: "府城初入",
          summary: "初到府城，见识士族门第，立下新的目标。",
          tags: [],
          foreshadow_count: 1,
        },
      ],
    },
  ],
  loaded_count: 3,
  total: "3",
};

function json(res, obj) {
  res.writeHead(200, { "Content-Type": "application/json" });
  res.end(JSON.stringify(obj));
}

const server = http.createServer((req, res) => {
  const u = new URL(req.url, "http://127.0.0.1:8770");
  const p = u.pathname;
  console.log(req.method, p);

  if (p === "/api/auth/login" || p === "/api/auth/register")
    return json(res, { ok: true, access_token: "mocktoken", user: USER });
  if (p === "/api/auth/me") return json(res, { ok: true, user: USER });
  if (p === `/api/books/${BOOK_ID}`)
    return json(res, {
      ok: true,
      book: {
        id: BOOK_ID,
        slug: "test",
        name: "测试作品",
        genre: "历史",
        phase: "draft",
        flow: "",
        content_root: "",
        created_at: null,
        updated_at: null,
      },
    });
  if (p === `/api/books/${BOOK_ID}/chapters`)
    return json(res, {
      ok: true,
      chapters: [
        { id: "c1", number: 1, title: "诈冒", rel_path: "", md5: "", word_count: 3200, status: "ok", updated_at: null },
        { id: "c2", number: 2, title: "东家咬他", rel_path: "", md5: "", word_count: 2800, status: "ok", updated_at: null },
      ],
    });
  if (p.startsWith(`/api/books/${BOOK_ID}/chapters/`) && p.endsWith("/gate-status")) {
    const n = Number(p.split("/").slice(-2, -1)[0]);
    return json(res, {
      ok: true,
      chapter: n,
      p0: 0,
      p1: 0,
      p2: 0,
      verdict: n === 1 ? "pass" : "warn",
      checked_at: "2026-11-30T00:00:00Z",
      percent: n === 1 ? 100 : 60,
    });
  }
  if (p === `/api/books/${BOOK_ID}/chapters/1`)
    return json(res, { ok: true, text: chapterText, chapter: {} });
  if (p === `/api/books/${BOOK_ID}/chapters/2`)
    return json(res, { ok: true, text: "短章节内容。", chapter: {} });
  if (p === `/api/books/${BOOK_ID}/assets`)
    return json(res, { ok: true, assets: [], counts: {} });
  if (p === `/api/books/${BOOK_ID}/outlines/board`) return json(res, board);
  if (p === `/api/books/${BOOK_ID}/outlines`)
    return json(res, { ok: true, items: [], counts: {} });
  if (p.startsWith(`/api/books/${BOOK_ID}/archive/chapter/`))
    return json(res, {
      ok: true,
      chapter: 1,
      title: "第1章 诈冒 · 档案",
      subject: "第1章 诈冒",
      sections: [
        { tag: "时间", text: "太清元年冬", source: "canon/timeline.json" },
        { tag: "数值与物品", text: "沈砚身上只剩三百七十钱，一把旧铜钥匙。", source: "canon/items.json" },
        { tag: "数值与物品", text: "孙茂欠东家五十两银子，期限三日。", source: "canon/items.json" },
      ],
      sources: ["canon/timeline.json", "canon/items.json"],
      empty: false,
    });
  return json(res, { ok: true });
});

server.listen(8770, "127.0.0.1", () => console.log("mock api on 8770"));
