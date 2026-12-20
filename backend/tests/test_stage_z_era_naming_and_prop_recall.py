# -*- coding: utf-8 -*-
"""阶段Z 单测：Z1 纪年命名源头约束（prompt + 书级命名 P2 机检）/ Z2 check_prop_state 扩召回。"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


# ================================================================ Z1

def test_z1_book_world_prompt_has_fictional_era_naming_rule():
    from server.prompting.registry import get_prompt, reload_prompts

    reload_prompts()
    world = get_prompt("book_world")
    assert int(world.version) >= 9
    body = world.body
    assert "不得夹带真实朝代或纪年词" in body
    assert "虚构纪年不夹带真实纪年词" in body
    assert "旧座钟" in body and "中性叫法" in body
    # 正反两面都写清：真实历史背景的书不受限
    assert "真实历史背景的书不受此限" in body
    # 口径表 / 价目与道具 两处都点名
    assert "民国座钟" in body and "道具清单里的道具名" in body


def test_z1_check_world_era_naming_flags_real_era_only_when_fictional_anchor():
    from server.services.book_bootstrap_content import check_world_era_naming

    world = {
        "canon_md": "| 类别 | 口径 | 说明 |\n|---|---|---|\n"
                    "| 时间锚 | 书内纪年是宁和十一年九月初九，不写现代纪年 | 按此推算 |\n"
                    "| 关键物件 | 民国座钟停摆，整点敲名 | 钟面刻字 |\n",
        "clock_md": "## 故事起点\n宁和十一年九月初九，巳时。\n",
        "price_md": "# 价目与道具\n## 二、道具清单\n| 民国座钟 | 钟守仁 | 整点敲名 | 钟摆发涩 |\n",
        "worldview_md": "## 一、力量体系\n钟表行当。\n",
    }
    issues = check_world_era_naming(world)
    assert len(issues) >= 2
    assert all(i["level"] == "P2" and i["kind"] == "语义·设定命名夹带真实纪年" for i in issues)
    details = "\n".join(i["detail"] for i in issues)
    assert "口径表" in details and "民国" in details
    assert "价目与道具" in details
    assert "宁和" in details
    # 不带真实纪年词的写法 → 不报
    clean = dict(world)
    clean["canon_md"] = world["canon_md"].replace("民国座钟", "旧座钟")
    clean["price_md"] = world["price_md"].replace("民国座钟", "旧座钟")
    assert check_world_era_naming(clean) == []
    # 真实历史背景（书内纪年锚抽不到）→ 不猜、不报
    modern = dict(world)
    modern["canon_md"] = "| 时间锚 | 民国二十六年九月 | 按此推算 |\n"
    modern["clock_md"] = "## 故事起点\n民国二十六年九月。\n"
    assert check_world_era_naming(modern) == []


def test_z1_bootstrap_service_wires_era_naming_hint_as_p2_progress():
    """接线守门：world 节点落盘后调用 check_world_era_naming，命中只发 P2 progress 提示、不抛错阻断。"""
    src = (ROOT / "backend/server/services/book_bootstrap_service.py").read_text(
        encoding="utf-8", errors="ignore")
    assert "check_world_era_naming(world)" in src
    assert "书级命名纪年提示（P2）" in src
    # 失败吞掉、不阻断：调用放在 try/except 里
    i = src.index("check_world_era_naming(world)")
    seg = src[max(0, i - 400): i + 500]
    assert "try:" in seg and "except Exception" in seg


# ================================================================ Z2

def test_z2_prop_state_recalls_ba_object_then_nounless_hide_then_plain_hold():
    from server.services.semantic_consistency import check_prop_state

    # Y2 终稿漏报型：藏句「塞进去压平」无紧邻物件名；按句「一把按在…报价字条上」无仍/还/又
    text = (
        "他把纸条对折又对折，蹲下身掀起柜底那块松动的木板，摸到里头一层灰布，塞进去压平，木板合上。\n\n"
        "西口外头有人推着板车过去，车轱辘碾过门槛，咯噔一声，没停。\n\n"
        "门边那人一步跨进来，整只手掌一把按在那张折好的报价字条上，按得柜面咯吱响。"
    )
    out = check_prop_state(text)
    assert len(out) == 1
    assert out[0]["level"] == "P2" and out[0]["kind"] == "语义·道具跨段状态矛盾"
    assert "纸条" in out[0]["detail"] and "报价字条" in out[0]["detail"]


def test_z2_prop_state_still_exempts_retrieve_and_placement():
    from server.services.semantic_consistency import check_prop_state

    # 中间段有取回动作 → 不报
    between = (
        "他把纸条对折又对折，掀起柜底那块松动的木板，塞进去压平。\n\n"
        "他从木板底下取出字条，抖了抖灰。\n\n"
        "门边那人一把按在那张报价字条上。"
    )
    assert check_prop_state(between) == []
    # 按句本身带取回动作 → 不报
    same = (
        "他把纸条对折又对折，掀起柜底那块松动的木板，塞进去压平。\n\n"
        "他掀开木板，拿出字条，一把按在那张报价字条上。"
    )
    assert check_prop_state(same) == []
    # 放置句（字条 + 压在柜底，不是拿在手上）→ 不报
    place = (
        "他把纸条对折又对折，掀起柜底那块松动的木板，塞进去压平。\n\n"
        "五十一张字条，眼下压在柜底了。"
    )
    assert check_prop_state(place) == []