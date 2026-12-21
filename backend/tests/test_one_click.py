"""一键开书：建书 → 材料落盘 → 第 1 章生成/质检/自动写入。"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path


def test_one_click_book_reaches_first_chapter(client, auth, monkeypatch):
    from server.routers import production as P
    from server.services import gate_service as G
    from server.services import llm_service as L
    from server.services import quota_service as Q
    from server.services import task_worker as W

    async def fake_ready(user_id, role="writer"):
        return {"ready": True}

    async def fake_resolve(user_id, role):
        return "fake-model"

    async def fake_quota(session, user):
        return None

    package = {
        "title": "测试一键书",
        "logline": "一个抄书吏被迫替必死的人抄供词。",
        "themes": ["活命", "代价"],
        "setting": "古代县城，公堂与书铺。",
        "protagonist": {
            "name": "沈砚",
            "identity": "书铺抄手",
            "want": "活过这一夜",
            "flaw": "太相信纸上的字",
            "voice": "短句，少形容词，急了才多说",
        },
        "characters": [
            {"name": "沈砚", "role": "主角", "description": "抄书吏", "voice": "短句", "syntax_ban": "不要长篇大论"},
            {"name": "吴掌柜", "role": "对手", "description": "书铺东家", "voice": "绕，先撇清自己", "syntax_ban": "不要直接认错"},
        ],
        "worldview_md": (
            "# 世界观\n\n"
            + "\n".join([
                "## 一、力量体系", "抄书吏分三等，凭考绩升档，写错流三千里。" * 20,
                "## 二、势力版图", "县衙、书铺、漕帮三方，各占一条街。" * 20,
                "## 三、地理与交通", "书铺到公堂步行一刻，绕河要多半个时辰。" * 20,
                "## 四、资源与经济", "一卷供词十文，书铺抽三成，纸另算。" * 20,
                "## 五、规则与代价", "私改供词杖二十，再犯革役籍。" * 20,
                "## 六、禁忌与恐惧", "夜里不许开书铺后门，开了要报官。" * 20,
                "## 七、开篇切入点", "沈砚被叫去抄一份缺页供词。" * 20,
            ])
        ),
        "canon_md": (
            "| 类别 | 口径 | 说明 |\n|---|---|---|\n"
            + "".join(f"| 硬{i} | 三月初三，公堂卯时开门，书铺辰时开张 | 违反即前后矛盾，逐章沿用 |\n"
                      for i in range(1, 13))
        ),
        "outline_md": (
            "# 总纲\n\n"
            + "\n".join([
                "## 一、一句话卖点", "抄书吏用缺页供词翻案。" * 20,
                "## 二、核心冲突引擎", "沈砚要活，吴掌柜要灭口，县衙要结案。" * 20,
                "## 三、主角弧", "从信纸到信人到信自己。" * 20,
                "## 四、卷结构", "三卷：抄供、查案、立规。" * 20,
                "## 五、语言方案", "短句，少形容词。" * 20,
                "## 六、群像落位", "沈砚查，吴掌柜挡，县令判。" * 20,
                "## 七、写作硬约束", "每章一次代价。" * 20,
            ])
        ),
        "volume_md": (
            "\n".join([
                "# 第 1 卷卷纲", "## 卷目标", "卷末旧案翻过来。" * 20,
                "## 弧表", "弧1｜抄供｜第1–14章｜失去靠山", "弧2｜查案｜第15–28章｜失去退路",
                "弧3｜立规｜第29–40章｜失去名字", "## 卷末变化", "沈砚升一等，却被通缉。" * 20,
            ])
        ),
        "arc_md": (
            "\n".join([
                "# 第 1 卷卷弧",
                "### 弧1：抄供（第1–14章）", "- 弧内节拍：抄供；缺页；被警告；交底",
                "- 时间带：三月初三到初五", "- 必须回收：缺页供词", "- 弧末钩子：吴掌柜失踪",
                "### 弧2：查案（第15–28章）", "- 弧内节拍：查案；被栽赃；反查；烧档",
                "- 时间带：三月中旬", "- 必须回收：漕帮账", "- 弧末钩子：县衙封铺",
                "### 弧3：立规（第29–40章）", "- 弧内节拍：立规；试探；摊牌；代价",
                "- 时间带：三月末", "- 必须回收：供词原卷", "- 弧末钩子：新规反噬",
                "（弧内节拍必须落在章界内，跨弧即返修；时间带写清季节与时点。）" * 5,
            ])
        ),
        "clock_md": (
            "# 时间线与信息差\n\n"
            + "\n".join([
                "## 故事起点", "大晟三月初三，戌时开审。" * 12,
                "## 章内时间推进", "第 1 章从戌时到亥时末。" * 12,
                "## 已知信息边界", "已公开：案卷缺一页。" * 12,
                "必须扣留：缺的那页在谁手里，第 6 章才揭。" * 12,
                "## 季节与天候", "初春，夜里还冷，公堂烧炭。" * 12,
            ])
        ),
        "chapter_card_md": (
            "# 章纲卡 · 第01章《抄供》\n\n"
            "## 一、本章必发生的 3 件事\n\n1. 沈砚被带进公堂，听见吴掌柜撇清。（来源：第1卷卷纲第1章章位表）\n2. 案卷被摊开，沈砚看见缺页。（来源：故事线·悬疑线节点）\n3. 罪名压下来，沈砚记住缺页茬口。（来源：第1章种子）\n\n"
            "## 二、必须扣留（信息边界）\n\n- 只说缺一页，不许说撕页人是谁。\n- 沈砚还不知道缺的那页在谁手里。\n- 不许出现“刑部回文”四个字。\n\n"
            "## 三、章末停点\n\n他盯着缺页的茬口，听见上头说“明日再审”。\n\n"
            "## 四、视角与 POV 不知道什么\n\n- POV：沈砚\n- POV 本章不知道：1. 谁撕了那页；2. 那页现在在谁手里。\n\n"
            "## 五、给写手的口气与拍感\n\n念给写手听：沈砚嘴硬，跪着也不肯先服软，手指却一直抠着案卷边；吴掌柜说话带公堂油滑气。节奏从被按跪的憋闷起，到看见缺页那一拍收紧。"
        ),
        "chapter_cast": [{"name": "沈砚", "level": "A", "purpose": "POV"}],
        "foreshadows": [],
    }

    WORLD_TEXT = (
        "<<<世界观设定>>>\n" + "\n".join([
            "## 一、力量体系", "抄书吏分三等，凭考绩升档。" * 20,
            "## 二、势力版图", "县衙、书铺、漕帮三方。" * 20,
            "## 三、地理与交通", "书铺到公堂步行一刻。" * 20,
            "## 四、资源与经济", "一卷供词十文，书铺抽三成。" * 20,
            "## 五、规则与代价", "私改供词杖二十。" * 20,
            "## 六、禁忌与恐惧", "夜里不许开书铺后门。" * 20,
            "## 七、开篇切入点", "沈砚被叫去抄一份缺页供词。" * 20,
        ])
        + "\n<<<口径表>>>\n| 类别 | 口径 | 说明 |\n|---|---|---|\n"
        + "".join(f"| 硬{i} | 三月初三，公堂卯时开门，书铺辰时开张 | 违反即前后矛盾，逐章沿用 |\n"
                  for i in range(1, 13))
        + "\n<<<总纲>>>\n" + "\n".join([
            "## 一、一句话卖点", "抄书吏用缺页供词翻案。" * 20,
            "## 二、核心冲突引擎", "沈砚要活，吴掌柜要灭口，县衙要结案。" * 20,
            "## 三、主角弧", "从信纸到信人到信自己。" * 20,
            "## 四、卷结构", "三卷：抄供、查案、立规。" * 20,
            "## 五、语言方案", "短句，少形容词。" * 20,
            "## 六、群像落位", "沈砚查，吴掌柜挡，县令判。" * 20,
            "## 七、写作硬约束", "每章一次代价。" * 20,
        ])
        + "\n<<<卷纲>>>\n" + "\n".join([
            "# 第 1 卷卷纲", "## 卷目标", "卷末旧案翻过来。" * 20,
            "## 弧表", "弧1｜抄供｜第1–14章｜失去靠山", "弧2｜查案｜第15–28章｜失去退路",
            "弧3｜立规｜第29–40章｜失去名字", "## 卷末变化", "沈砚升一等，却被通缉。" * 20,
        ])
        + "\n<<<卷弧>>>\n" + "\n".join([
            "# 第 1 卷卷弧", "### 弧1：抄供（第1–14章）", "- 弧内节拍：抄供；缺页；被警告；交底",
            "- 时间带：三月初三到初五", "- 必须回收：缺页供词", "- 弧末钩子：吴掌柜失踪",
            "### 弧2：查案（第15–28章）", "- 弧内节拍：查案；被栽赃；反查；烧档",
            "- 时间带：三月中旬", "- 必须回收：漕帮账", "- 弧末钩子：县衙封铺",
            "### 弧3：立规（第29–40章）", "- 弧内节拍：立规；试探；摊牌；代价",
            "- 时间带：三月末", "- 必须回收：供词原卷", "- 弧末钩子：新规反噬",
            "（弧内节拍必须落在章界内，跨弧即返修；时间带写清季节与时点。）" * 5,
        ])
        # 2026-12-09 新增：第 6 块「时间线」，一键开书必须产出 canon/clock.md
        + "\n<<<时间线>>>\n" + "\n".join([
            "# 时间线与信息差",
            "## 故事起点", "大晟三月初三，戌时开审。" * 12,
            "## 章内时间推进", "第 1 章从戌时到亥时末。" * 12,
            "## 已知信息边界", "已公开：案卷缺一页。" * 12,
            "必须扣留：缺的那页在谁手里，第 6 章才揭。" * 12,
            "## 季节与天候", "初春，夜里还冷，公堂烧炭。" * 12,
        ])
        + "\n<<<END>>>"
    )

    GRAPH = {
        "power": {"system": "抄书吏三等", "realms": [
            {"name": f"等{i}", "rank": i, "breakthrough": "考绩", "cost": "熬年限",
             "lifespan": "六十", "combat": "抄写"} for i in range(1, 6)],
            "rules": [{"name": f"规{i}", "cost": "杖二十", "boundary": "县内", "enforcement": "县衙"}
                      for i in range(1, 4)]},
        "factions": [{"name": n, "position": "收税", "doctrine": "守序", "goal": "结案",
                      "resources": "人手"} for n in ("县衙", "书铺", "漕帮")],
        "forces": [{"name": f"力量{i}", "type": "官署", "faction": "县衙", "resources": "案卷",
                    "base": "公堂", "objective": "结案", "pressure": "缺页",
                    "narrative_role": "对手"} for i in range(1, 5)],
        "locations": [{"name": f"地点{i}", "type": "城", "region": "县内", "terrain": "平地",
                       "risk_level": "中", "entry_constraint": "文书", "exit_cost": "一刻",
                       "controlling_force": "力量1"} for i in range(1, 6)],
        "relations": [{"source": "力量1", "target": "力量2", "relation": "敌对", "tension": "争案"}
                      for _ in range(4)],
        "resources": [{"name": f"资源{i}", "unit": "卷", "price": "十文", "scarcity": "纸贵",
                       "controller": "力量1"} for i in range(1, 5)],
        "entries": [{"title": "缺页", "setup": "抄供", "first_conflict": "被按跪", "stakes": "丢命"},
                    {"title": "封铺", "setup": "查案", "first_conflict": "被栽赃", "stakes": "丢铺"}],
    }

    def fake_chat(role, messages, max_tokens=8000, timeout=300, model="", allow_web=True,
                  temperature=None, cancel_check=None):
        prompt = messages[0]["content"] if messages else ""
        if "世界图谱" in prompt or "机器可校验的结构化图谱" in prompt:
            return {"ok": True, "text": json.dumps(GRAPH, ensure_ascii=False), "model": "fake-bootstrap",
                    "tier_used": "fake", "degraded": False}
        if "五份书级材料" in prompt:
            return {"ok": True, "text": WORLD_TEXT, "model": "fake-bootstrap",
                    "tier_used": "fake", "degraded": False}
        return {"ok": True, "text": json.dumps(package, ensure_ascii=False), "model": "fake-bootstrap",
                "tier_used": "fake", "degraded": False}

    def fake_generate(ctx, instruction="", model="", cancel_check=None):
        return {"ok": True, "text": "第1章正文。沈砚跪在公堂上，案卷缺了一页。", "model": "fake-writer",
                "tier": "fake", "degraded": False}

    def fake_expand(ctx, text, target_words=2200, model="", cancel_check=None):
        # 2026-12-11：扩写必须落在 2200–2800 窗口内（超上限的扩写会被拒收），
        # 这里原来 *300 会顶到 3600 字，本身就是 bug2 那种越扩越长。
        return {"ok": True, "text": text + "他抬头看见堂上的人，心里一沉。" * 180}

    def fake_check(ctx, draft_text, model="", cancel_check=None):
        return {"ok": True, "pass": True, "p1_count": 0, "p2_count": 0,
                "issues": [], "summary": "通过"}

    def fake_gates(text, task, book_dir, book_slug, baseline="", **kw):
        return {"ok": True, "problems": [], "results": {}, "all_available": True,
                "checks": {}, "passed": [], "failed": []}

    monkeypatch.setattr(L, "generation_readiness", fake_ready)
    monkeypatch.setattr(L, "resolve_model_for_role", fake_resolve)
    monkeypatch.setattr(L, "_chat", fake_chat)
    # 2026-12-13：一键开书默认走 scene_sim（MiroFish 路线），测试不再走单写手。
    from server.services import scene_sim_service as S

    def fake_scene(ctx, root, number, instruction="", model="", hooks=None, **_kw):
        return {"ok": True, "text": fake_generate(ctx, instruction)["text"],
                "model": "fake-scene", "tier": "fake", "degraded": False,
                "scene_sim": {"scene_count": 1, "turn_count": 2, "pov": "沈砚"}}

    monkeypatch.setattr(S, "run_scene_sim", fake_scene)
    monkeypatch.setattr(L, "expand_chapter", fake_expand)
    monkeypatch.setattr(L, "check_chapter", fake_check)
    monkeypatch.setattr(G, "run_all", fake_gates)
    monkeypatch.setattr(Q, "assert_quota", fake_quota)
    P.ensure_generation_worker()

    name = "一键书-" + os.urandom(4).hex()
    r = client.post("/api/books/one-click", json={
        "name": name,
        "genre": "测试",
        "style": "冷峻",
        "premise": "抄书吏替人抄供词，发现案卷缺页。",
        "target_words": 100000,
    "structure": "full",
    }, headers=auth)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ok"] is True
    assert data["task_id"]
    bid = data["book"]["id"]

    final = None
    for _ in range(60):
        time.sleep(0.5)
        task = client.get(f"/api/tasks/{data['task_id']}", headers=auth).json()["task"]
        if task["status"] in ("succeeded", "failed", "cancelled"):
            final = task
            break
    assert final is not None, "一键开书任务没有结束"
    assert final["status"] == "succeeded", json.dumps(final, ensure_ascii=False)

    info = client.get(f"/api/books/{bid}", headers=auth).json()
    book = info.get("book") or info
    root = Path(book["content_root"])
    assert (root / "outlines" / "02_章纲卡" / "第01章.md").is_file()
    assert (root / "canon" / "characters.json").is_file()
    chapter = root / "chapters" / "第01章.md"
    assert chapter.is_file(), "第1章没有自动写入正文"
    assert "沈砚跪在公堂上" in chapter.read_text(encoding="utf-8")
    assert "心里一沉" in chapter.read_text(encoding="utf-8"), "短稿没有走扩写"
    assert "第1章正文" in final.get("result", "")

    client.delete(f"/api/books/{bid}", headers=auth)


def test_one_click_without_model_does_not_leave_empty_book(client, auth, monkeypatch):
    """没配模型就点开书：必须直接报错，不能留下 0 字空书（状态一致性）。"""
    from server.services import llm_service as L
    from server.services import quota_service as Q

    async def fake_quota(session, user):
        return None

    async def fake_not_ready(user_id, role="writer"):
        return {"ready": False, "hint": "还没有可用的模型通道，请先在设置里配置模型"}

    monkeypatch.setattr(L, "generation_readiness", fake_not_ready)
    monkeypatch.setattr(Q, "assert_quota", fake_quota)

    name = "无模型空书-" + os.urandom(4).hex()
    before = client.get("/api/books", headers=auth).json()["books"]
    r = client.post("/api/books/one-click", json={
        "name": name,
        "premise": "不该建出一本空书。",
    }, headers=auth)
    assert r.status_code == 400, r.text
    after = client.get("/api/books", headers=auth).json()["books"]
    assert len(after) == len(before)
    assert all(b["name"] != name for b in after)
