"""阶段K（G-01）：降级但不静默——4 个节点校验失败时 degraded[] 必须回传，全绿时为空。

覆盖：world_graph / storyline / suspense / foreshadow 四个 except 场景；
既验证「降级不阻断开书」，也验证「不再静默」：node 正确、reason 非空、raw_path 文件真实存在。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest


STORY_TEXT = """<<<主线>>>
读者主问题: 沈砚能把缺页案翻过来吗？
### 主线/01｜缺页
- planned_chapter: 1
- role: 预告
- pays_off: 
- origin: 沈砚誊供词时摸到案卷茬口，发现缺了第十七页
- expected_payoff: 第2章·小兑现
- reader_waiting: 他能不能把缺页补上？
- choice_and_cost: 他没声张，把缺页藏进袖里，犯了册子不出房的规矩
- before_after: 从只求熬过这一季，到手握缺页把柄
- scene: 他拨亮灯芯，指腹在茬口上一抹，纸毛扎手
- touches: 主线,悬疑线
### 主线/02｜对底卷
- planned_chapter: 2
- role: 铺垫
- pays_off: 
- origin: 沈砚借来库房钥匙，偷偷比对缺页底卷
- expected_payoff: 第3章·小兑现
- reader_waiting: 底卷上会不会有答案？
- choice_and_cost: 他冒险开柜，欠下库房老吏一个人情
- before_after: 从藏缺页到主动查缺页
- scene: 他在库里举着灯，一页页对纸毛
- touches: 主线,关系线A
### 主线/03｜被警告
- planned_chapter: 3
- role: 铺垫
- pays_off: 
- origin: 吴掌柜察觉库房被动过，当面敲打沈砚
- expected_payoff: 第4章·小兑现
- reader_waiting: 他会不会被赶出书铺？
- choice_and_cost: 他咬死不认，丢了半月的工钱
- before_after: 从暗中查到被盯上
- scene: 吴掌柜把茶盏推到他面前，笑里带刺
- touches: 主线,关系线B
### 主线/04｜换线索
- planned_chapter: 4
- role: 铺垫
- pays_off: 
- origin: 沈砚在纸铺问到缺页纸的来路，牵出漕帮
- expected_payoff: 第5章·大兑现
- reader_waiting: 漕帮为什么要撕那一页？
- choice_and_cost: 他拿半个月工钱换消息，生活更紧
- before_after: 从书铺内查到牵出漕幫
- scene: 纸铺后堂，伙计把纸样推到他眼前
- touches: 主线,悬疑线
### 主线/05｜夜探
- planned_chapter: 5
- role: 小兑现
- pays_off: 第1章缺页
- origin: 沈砚顺着纸样夜探书铺后门，撞见有人翻库
- expected_payoff: 第6章·小兑现
- reader_waiting: 他能不能活着出来？
- choice_and_cost: 他躲进柜底，错过回家报信
- before_after: 从查案的人变成被追杀的人
- scene: 后门开了一条缝，他贴墙屏住呼吸
- touches: 主线,关系线A
<<<关系线A>>>
读者主问题: 老吏会不会帮沈砚？
### 关系线A/01｜人情
- planned_chapter: 2
- role: 铺垫
- pays_off: 
- origin: 库房老吏收下沈砚的抄件，答应替他留门
- expected_payoff: 第8章·小兑现
- reader_waiting: 这点人情够不够换一次开柜？
- choice_and_cost: 沈砚拿工钱请酒，老吏才松口
- before_after: 从陌生到互相欠账
- scene: 老吏把钥匙串拍在桌上，压低声
- touches: 关系线A,主线
<<<关系线B>>>
读者主问题: 吴掌柜会不会先动手？
### 关系线B/01｜灭口
- planned_chapter: 3
- role: 预告
- pays_off: 
- origin: 吴掌柜托人去纸铺打听谁在问缺页纸
- expected_payoff: 第10章·小兑现
- reader_waiting: 他什么时候会对沈砚下狠手？
- choice_and_cost: 他先付了定钱，也留下了把柄
- before_after: 从守铺子到主动灭口
- scene: 他在账房拨算盘，手指停在缺页数上
- touches: 关系线B,主线
<<<悬疑线>>>
读者主问题: 第十七页到底是谁撕的？
### 悬疑线/01｜纸样
- planned_chapter: 4
- role: 铺垫
- pays_off: 
- origin: 纸铺伙计认出租纸样来自县衙内部用纸
- expected_payoff: 第12章·大兑现
- reader_waiting: 纸样背后会不会是县衙的人？
- choice_and_cost: 沈砚花光积蓄买下纸样，没钱打点
- before_after: 从疑心书铺到指向县衙
- scene: 他把纸样对着光，看见夹层里的暗纹
- touches: 悬疑线,主线
<<<END>>>"""

SUSPENSE_TEXT = """<<<信息表>>>
| id | info | holders | reader_gap | truth_chapter | forces_action | stakes |
|---|---|---|---|---|---|---|
| I01 | 案卷缺了第十七页 | 沈砚 | 读者知道缺页，不知道谁撕的 | 5 | 沈砚决定夜探书铺后门 | 丢命 |
| I02 | 库房钥匙能开旧档柜 | 沈砚 | 读者知道钥匙来源，不知柜里有什么 | 6 | 沈砚借钥匙比对缺页底卷 | 欠人情 |
| I03 | 吴掌柜托人打听纸样 | 吴掌柜 | 读者知道他在查，不知查到谁 | 8 | 吴掌柜决定先下手灭口 | 铺子 |
| I04 | 纸样来自县衙内部用纸 | 纸铺伙计 | 读者知道纸样来路，不知使用者 | 10 | 沈砚拿工钱买下纸样 | 花光积蓄 |
| I05 | 老吏答应替沈砚留门 | 老吏 | 读者知道人情，不知老吏底细 | 11 | 老吏把钥匙串交给沈砚 | 丢差事 |
| I06 | 缺页藏于账册夹层 | 吴掌柜 | 读者不知道缺页下落，只知道账册可疑 | 20 | 沈砚决定冒险查账册 | 被通缉 |
<<<倒叙用法>>>
开篇不写缺页如何被撕，先把沈砚摸到茬口的当夜写实。
<<<读者的钟>>>
读者从第 1 章开始就在等：缺页在哪、谁撕的、沈砚什么时候被灭口。
<<<阶段扣留清单>>>
第 1–5 章只写缺页，不写谁撕；第 6–10 章只写纸样，不写县衙中谁用纸；第 11–20 章再揭账册夹层。
<<<END>>>"""

FORESHADOW_TEXT = """<<<伏笔列表>>>
### F001｜缺页
- plant: 第1章 沈砚誊供词时摸到案卷茬口，发现缺了第十七页
- use: 第5章 沈砚对照底卷发现浆糊未干｜第10章 公堂上被质问缺页去向
- recover: 第20章 吴掌柜账册夹层搜出被撕走的那一页原稿
- reader_feel: 读者回头想起第1章他指腹在茬口上一抹的慌乱
- discipline: 不许在第5章之前让任何人说出缺页在谁手里
<<<不许埋伏>>>
不许提前写官府内部谁下令抽页。
<<<END>>>"""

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


def _package():
    return {
        "title": "降级实测书",
        "logline": "一个抄书吏被迫替必死的人抄供词。",
        "themes": ["活命", "代价"],
        "setting": "古代县城，公堂与书铺。",
        "protagonist": {
            "name": "沈砚", "identity": "书铺抄手", "want": "活过这一夜",
            "flaw": "太相信纸上的字", "voice": "短句，少形容词，急了才多说",
        },
        "characters": [
            {"name": "沈砚", "role": "主角", "description": "抄书吏", "voice": "短句", "syntax_ban": "不要长篇大论"},
            {"name": "吴掌柜", "role": "对手", "description": "书铺东家", "voice": "绕，先撇清自己", "syntax_ban": "不要直接认错"},
        ],
        "worldview_md": "# 世界观\n\n" + "\n".join([
            "## 一、力量体系", "抄书吏分三等，凭考绩升档，写错流三千里。" * 20,
            "## 二、势力版图", "县衙、书铺、漕帮三方，各占一条街。" * 20,
            "## 三、地理与交通", "书铺到公堂步行一刻，绕河要多半个时辰。" * 20,
            "## 四、资源与经济", "一卷供词十文，书铺抽三成，纸另算。" * 20,
            "## 五、规则与代价", "私改供词杖二十，再犯革役籍。" * 20,
            "## 六、禁忌与恐惧", "夜里不许开书铺后门，开了要报官。" * 20,
            "## 七、开篇切入点", "沈砚被叫去抄一份缺页供词。" * 20,
        ]),
        "canon_md": ("| 类别 | 口径 | 说明 |\n|---|---|---|\n"
                     + "".join(f"| 硬{i} | 三月初三，公堂卯时开门，书铺辰时开张 | 违反即前后矛盾，逐章沿用 |\n"
                               for i in range(1, 13))),
        "outline_md": "# 总纲\n\n" + "\n".join([
            "## 一、一句话卖点", "抄书吏用缺页供词翻案。" * 20,
            "## 二、核心冲突引擎", "沈砚要活，吴掌柜要灭口，县衙要结案。" * 20,
            "## 三、主角弧", "从信纸到信人到信自己。" * 20,
            "## 四、卷结构", "三卷：抄供、查案、立规。" * 20,
            "## 五、语言方案", "短句，少形容词。" * 20,
            "## 六、群像落位", "沈砚查，吴掌柜挡，县令判。" * 20,
            "## 七、写作硬约束", "每章一次代价。" * 20,
        ]),
        "volume_md": "\n".join([
            "# 第 1 卷卷纲", "## 卷目标", "卷末旧案翻过来。" * 20,
            "## 弧表", "弧1｜抄供｜第1–14章｜失去靠山", "弧2｜查案｜第15–28章｜失去退路",
            "弧3｜立规｜第29–40章｜失去名字", "## 卷末变化", "沈砚升一等，却被通缉。" * 20,
        ]),
        "arc_md": "\n".join([
            "# 第 1 卷卷弧",
            "### 弧1：抄供（第1–14章）", "- 弧内节拍：抄供；缺页；被警告；交底",
            "- 时间带：三月初三到初五", "- 必须回收：缺页供词", "- 弧末钩子：吴掌柜失踪",
            "### 弧2：查案（第15–28章）", "- 弧内节拍：查案；被栽赃；反查；烧档",
            "- 时间带：三月中旬", "- 必须回收：漕帮账", "- 弧末钩子：县衙封铺",
            "### 弧3：立规（第29–40章）", "- 弧内节拍：立规；试探；摊牌；代价",
            "- 时间带：三月末", "- 必须回收：供词原卷", "- 弧末钩子：新规反噬",
            "（弧内节拍必须落在章界内，跨弧即返修；时间带写清季节与时点。）" * 5,
        ]),
        "clock_md": "# 时间线与信息差\n\n" + "\n".join([
            "## 故事起点", "大晟三月初三，戌时开审。" * 12,
            "## 章内时间推进", "第 1 章从戌时到亥时末。" * 12,
            "## 已知信息边界", "已公开：案卷缺一页。" * 12,
            "必须扣留：缺的那页在谁手里，第 6 章才揭。" * 12,
            "## 季节与天候", "初春，夜里还冷，公堂烧炭。" * 12,
        ]),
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


def _run_one_click(client, auth, monkeypatch, fail_target: str | None, capture: list[str] | None = None) -> tuple[dict, str, dict]:
    from server.routers import production as P
    from server.services import book_bootstrap_service as B
    from server.services import gate_service as G
    from server.services import llm_service as L
    from server.services import quota_service as Q
    from server.services import scene_sim_service as S

    async def fake_ready(user_id, role="writer"):
        return {"ready": True}

    async def fake_resolve(user_id, role):
        return "fake-model"

    async def fake_quota(session, user):
        return None

    package = _package()
    story_gen_calls = {"n": 0}
    story_review_calls = {"n": 0}

    def fake_chat(role, messages, max_tokens=8000, timeout=300, model="", allow_web=True,
                  temperature=None, cancel_check=None):
        prompt = messages[0]["content"] if messages else ""
        if capture is not None:
            capture.append(prompt)
        base = {"ok": True, "model": "fake-bootstrap", "tier_used": "fake", "degraded": False}
        if "评审" in prompt:
            if fail_target == "storyline_retry" and "故事线" in prompt:
                story_review_calls["n"] += 1
                if story_review_calls["n"] == 1:
                    return {**base, "text": json.dumps({"exit": "修改", "summary": "退回重做"}, ensure_ascii=False)}
            return {**base, "text": json.dumps({"exit": "通过", "summary": "通过"}, ensure_ascii=False)}
        if "世界图谱" in prompt or "机器可校验的结构化图谱" in prompt:
            return {**base, "text": json.dumps(GRAPH, ensure_ascii=False)}
        if "故事线架构师" in prompt:
            if fail_target == "storyline_retry":
                story_gen_calls["n"] += 1
                if story_gen_calls["n"] >= 2:
                    # 重做稿故意写错 expected_payoff 格式（复现阶段N真实故障）
                    return {**base, "text": STORY_TEXT.replace("第2章·小兑现", "第2卷·小兑现")}
            return {**base, "text": STORY_TEXT}
        if "信息控制员" in prompt:
            return {**base, "text": SUSPENSE_TEXT}
        if "伏笔管理员" in prompt:
            return {**base, "text": FORESHADOW_TEXT}
        return {**base, "text": json.dumps(package, ensure_ascii=False)}

    def fake_generate(ctx, instruction="", model="", cancel_check=None):
        return {"ok": True, "text": "第1章正文。沈砚跪在公堂上，案卷缺了一页。", "model": "fake-writer",
                "tier": "fake", "degraded": False}

    def fake_expand(ctx, text, target_words=2200, model="", cancel_check=None):
        return {"ok": True, "text": text + "他抬头看见堂上的人，心里一沉。" * 180}

    def fake_check(ctx, draft_text, model="", cancel_check=None):
        return {"ok": True, "pass": True, "p1_count": 0, "p2_count": 0,
                "issues": [], "summary": "通过"}

    def fake_gates(text, task, book_dir, book_slug, baseline="", **kw):
        return {"ok": True, "problems": [], "results": {}, "all_available": True,
                "checks": {}, "passed": [], "failed": [],
                "level_summary": {"p0": 0, "p1": 0, "p2": 0, "blocking": False,
                                  "verdict": "可放行", "source": "fake"}}

    def fake_scene(ctx, root, number, instruction="", model="", hooks=None, **_kw):
        return {"ok": True, "text": fake_generate(ctx, instruction)["text"],
                "model": "fake-scene", "tier": "fake", "degraded": False,
                "scene_sim": {"scene_count": 1, "turn_count": 2, "pov": "沈砚"}}

    monkeypatch.setattr(L, "generation_readiness", fake_ready)
    monkeypatch.setattr(L, "resolve_model_for_role", fake_resolve)
    monkeypatch.setattr(L, "_chat", fake_chat)
    monkeypatch.setattr(S, "run_scene_sim", fake_scene)
    monkeypatch.setattr(L, "expand_chapter", fake_expand)
    monkeypatch.setattr(L, "check_chapter", fake_check)
    monkeypatch.setattr(G, "run_all", fake_gates)
    monkeypatch.setattr(Q, "assert_quota", fake_quota)

    def _boom(msg):
        def _raise(*args, **kwargs):
            raise ValueError(msg)
        return _raise

    if fail_target == "world_graph":
        monkeypatch.setattr(B, "_check_graph_power", _boom("mock graph boom"))
    elif fail_target == "storyline":
        monkeypatch.setattr(B, "_parse_storyline_text", _boom("mock storyline boom"))
    elif fail_target == "suspense":
        monkeypatch.setattr(B, "_check_suspense", _boom("mock suspense boom"))
    elif fail_target == "foreshadow":
        monkeypatch.setattr(B, "_check_foreshadow", _boom("mock foreshadow boom"))

    P.ensure_generation_worker()
    name = "降级书-" + os.urandom(4).hex()
    r = client.post("/api/books/one-click", json={
        "name": name, "genre": "悬疑", "style": "冷峻",
        "premise": "抄书吏替人抄供词，发现案卷缺页。", "target_words": 100000,
    "structure": "full",
    }, headers=auth)
    assert r.status_code == 200, r.text
    data = r.json()
    bid = data["book"]["id"]
    final = None
    for _ in range(120):
        time.sleep(0.25)
        task = client.get(f"/api/tasks/{data['task_id']}", headers=auth).json()["task"]
        if task["status"] in ("succeeded", "failed", "cancelled"):
            final = task
            break
    assert final is not None, "一键开书任务没有结束"
    info = client.get(f"/api/books/{bid}", headers=auth).json()
    book = info.get("book") or info
    return final, bid, book


def test_all_green_degraded_is_empty(client, auth, monkeypatch):
    """全绿：四个节点都过校验 → 顶层与 bootstrap.degraded 均为空数组；10 节点全 done。"""
    final, bid, _book = _run_one_click(client, auth, monkeypatch, None)
    try:
        assert final["status"] == "succeeded", json.dumps(final, ensure_ascii=False)
        res = final.get("result") or {}
        if isinstance(res, str):
            res = json.loads(res)
        assert res.get("degraded") == [], json.dumps(res.get("degraded"), ensure_ascii=False)
        assert res.get("bootstrap", {}).get("degraded") == []
        nodes = client.get(f"/api/tasks/{final['id']}/nodes", headers=auth).json()["nodes"]
        assert len(nodes) == 10
        assert all(n["status"] != "todo" for n in nodes), json.dumps([(n["node_id"], n["status"]) for n in nodes], ensure_ascii=False)
        by_id = {n["node_id"]: n["status"] for n in nodes}
        assert all(by_id[k] == "done" for k in (
            "core", "world", "storyline", "storyline:review", "suspense",
            "foreshadow", "card", "card:review", "draft")), json.dumps(by_id, ensure_ascii=False)
    finally:
        client.delete(f"/api/books/{bid}", headers=auth)


@pytest.mark.parametrize("target,node_name,msg", [
    ("world_graph", "world_graph", "mock graph boom"),
    ("storyline", "storyline", "mock storyline boom"),
    ("suspense", "suspense", "mock suspense boom"),
    ("foreshadow", "foreshadow", "mock foreshadow boom"),
])
def test_degraded_node_is_reported_not_silent(client, auth, monkeypatch, target, node_name, msg):
    """4 个 except 场景：开书仍成功（降级不阻断），但 degraded 必含正确 node/reason/raw_path。"""
    final, bid, book = _run_one_click(client, auth, monkeypatch, target)
    try:
        assert final["status"] == "succeeded", json.dumps(final, ensure_ascii=False)
        res = final.get("result") or {}
        if isinstance(res, str):
            res = json.loads(res)
        degraded = res.get("degraded") or []
        assert degraded, f"{target} 降级后 degraded 不能为空（不能静默）"
        hit = [d for d in degraded if d.get("node") == node_name]
        assert len(hit) == 1, json.dumps(degraded, ensure_ascii=False)
        item = hit[0]
        assert msg.split(" boom")[0].split()[-1] in item.get("reason", "") or "boom" in item.get("reason", "")
        assert item.get("at"), "degraded 项必须有时间 at"
        raw_path = item.get("raw_path") or ""
        assert raw_path, "degraded 项必须有 raw 备查路径"
        assert Path(raw_path).is_file(), f"raw_path 不存在：{raw_path}"
        assert Path(raw_path).stat().st_size > 0, f"raw_path 为空文件：{raw_path}"
        # 顶层与 bootstrap 回传一致
        assert res.get("bootstrap", {}).get("degraded") == degraded
        # 阶段O：节点不得悬在 todo；foreshadow 降级后应统一为 done（章纲卡兜底）
        nodes = client.get(f"/api/tasks/{final['id']}/nodes", headers=auth).json()["nodes"]
        assert all(n["status"] != "todo" for n in nodes), [(n["node_id"], n["status"]) for n in nodes]
        if target == "foreshadow":
            fnode = next(n for n in nodes if n["node_id"] == "foreshadow")
            assert fnode["status"] == "done", fnode
            assert "兜底" in (fnode.get("summary") or "")
            root = Path(book.get("content_root") or "")
            assert (root / "canon" / "foreshadow.json").is_file()
            assert (root / "canon" / "伏笔.md").is_file()
    finally:
        client.delete(f"/api/books/{bid}", headers=auth)


def test_storyline_retry_failure_rolls_back_to_first_version(client, auth, monkeypatch):
    """阶段O：故事线评审退回首稿通过、重做稿校验失败 → 回退保留首稿，story_md 不置空。"""
    captured: list[str] = []
    final, bid, book = _run_one_click(client, auth, monkeypatch, "storyline_retry", capture=captured)
    try:
        assert final["status"] == "succeeded", json.dumps(final, ensure_ascii=False)
        res = final.get("result") or {}
        if isinstance(res, str):
            res = json.loads(res)
        degraded = res.get("degraded") or []
        hit = [d for d in degraded if d.get("node") == "storyline"]
        assert len(hit) == 1, json.dumps(degraded, ensure_ascii=False)
        assert "已回退到上一版" in hit[0]["reason"], hit[0]
        assert "8 个节点" in hit[0]["reason"], hit[0]
        # 盘上保留首稿，不写重做稿坏值
        root = Path(book.get("content_root") or "")
        story_md = (root / "canon" / "故事线" / "_故事线.md").read_text(encoding="utf-8")
        assert "主线/01｜缺页" in story_md
        assert "第2卷·小兑现" not in story_md
        # 下游（悬念/伏笔 prompt）拿到的是首稿 story_md，不是空串
        downstream = [p for p in captured if "信息控制员" in p]
        assert downstream, "未捕获到悬念地图 prompt"
        assert "主线/01｜缺页" in downstream[0]
        assert "（故事线缺失" not in downstream[0]
        nodes = client.get(f"/api/tasks/{final['id']}/nodes", headers=auth).json()["nodes"]
        assert all(n["status"] != "todo" for n in nodes), [(n["node_id"], n["status"]) for n in nodes]
        snode = next(n for n in nodes if n["node_id"] == "storyline")
        assert snode["status"] == "done"
    finally:
        client.delete(f"/api/books/{bid}", headers=auth)