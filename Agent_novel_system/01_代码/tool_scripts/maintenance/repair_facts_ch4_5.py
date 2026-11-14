"""
facts.db 一次性修复脚本（2026-11-07）

做三件事，全部幂等，可重复执行：

1. 清理历史版本里的**完全重复行**：同一 (entity_type, entity_name, attribute, value, chapter)
   出现多次时只保留最小 id。这类行是 extract 重跑同一章造成的，不是版本演进。
2. 修掉值里的 JSON 残渣（历史上 extract 失败时把引号和逗号写进了 value）。
3. 补录第4-5章缺失的事实：锈、小桃、江寒衣、沈孤鸿 四个人物此前**完全没有** character
   事实，Writer 写第6章时拿不到他们的任何设定。

用法：
    python repair_facts_ch4_5.py           # 预览（不写盘）
    python repair_facts_ch4_5.py --apply   # 真正写入
"""
from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DB_PATH = PROJECT_ROOT / "memory_db" / "facts.db"

# 值尾部的 JSON 残渣：extract 解析失败时被一起塞进 value 的标点
TRAILING_JUNK = re.compile(r'["“”\',，。;；]+\s*$')

# 第4-5章补录（依据 02_正文/定稿归档/第04章_最终定稿.md、第05章_最终定稿.md 原文）
MISSING_FACTS = [
    # --- 人物（此前 facts.db 中完全没有这四个人） ---
    ("character", "锈", "identity", "镜中人，通过镜子与林渊对话，指尖可穿过镜面，黑指甲，声音慵懒", 3, "mainline"),
    ("character", "锈", "rule", "以记忆为代价交易力量：一段记忆换一次机会；糖纸上的字是他反向留下的痕迹", 3, "mainline"),
    ("character", "小桃", "identity", "便利店红围裙打工，赠大白兔奶糖给林渊；碰到林渊手背时会缩手", 5, "mainline"),
    ("character", "江寒衣", "identity", "约三十岁，深灰套装短发，高跟鞋走近时声音被吸走，微笑弧度像精密计算过，称林渊钝化最快的，身份未知", 5, "mainline"),
    ("character", "沈孤鸿", "identity", "青冢研究所实战训练部学员，第四阶·锈化，虹膜颜色极淡，右拳缠绷带，对林渊敌对", 2, "mainline"),

    # --- 第4章 ---
    ("character", "林渊", "cultivation", "第一阶·失语；味觉彻底瓦解，掐虎口无感觉，黑线自伤疤边缘外爬", 4, "mainline"),
    ("event", "林渊", "chapter4", "顾轻舟告知神骨共鸣指数下降0.3%，不干预三个月内丧失所有高级感官；特制稳定剂含神骨萃取物，每次注射加速钝化；林渊自己注射并决定去找锈，达成交易意向", 4, "mainline"),
    ("item", "纸条", "attribute", "无字，只有一道深透纸背的划痕，与锈手指划过镜面的痕迹一致，边缘有金属光泽", 4, "subplot"),

    # --- 第5章 ---
    ("character", "林渊", "cultivation", "第一阶·失语；钝化指标上升七个百分点，黑线爬至手腕，奶糖甜味两秒内瓦解，糖纸上的锈字消失", 5, "mainline"),
    ("event", "顾轻舟", "chapter5", "私自修改林渊钝化数据下调四个百分点，说你欠我一次，并透露我小时候也有人帮过我妈", 5, "mainline"),
    ("event", "江寒衣", "chapter5", "首次出场，在走廊审视林渊并称他是钝化最快的，离开时高跟鞋声音被吸走", 5, "mainline"),
    ("event", "锈", "chapter5", "不需要镜子在场即可在林渊颅腔内发声，评价江寒衣：她的笑比你的面具还假", 5, "mainline"),
    ("relationship", "顾轻舟", "关联", "替林渊伪造钝化数据，动机与其母亲有关", 5, "mainline"),
]


def main(apply: bool) -> int:
    if not DB_PATH.exists():
        print(f"[ERR] 数据库不存在: {DB_PATH}")
        return 1

    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    mode = "APPLY" if apply else "DRY-RUN"

    # ---- 1. 完全重复的历史行 ----
    dup_groups = cur.execute(
        """SELECT entity_type, entity_name, attribute, value, chapter, COUNT(*) c,
                  GROUP_CONCAT(id) ids
           FROM facts
           GROUP BY entity_type, entity_name, attribute, value, chapter
           HAVING c > 1"""
    ).fetchall()
    ids_to_delete = []
    for _t, _n, _a, _v, _ch, _c, ids in dup_groups:
        candidates = sorted(int(x) for x in ids.split(","))
        # 优先保留 is_current=1 的那条，避免去重后该属性组没有 current
        keep_row = cur.execute(
            "SELECT id FROM facts WHERE id IN (%s) AND is_current=1"
            % ",".join("?" * len(candidates)),
            candidates,
        ).fetchone()
        keep = keep_row[0] if keep_row else candidates[0]
        ids_to_delete.extend(i for i in candidates if i != keep)
    print(f"[{mode}] 完全重复的历史行: {len(dup_groups)} 组，可删 {len(ids_to_delete)} 行")
    if apply and ids_to_delete:
        cur.executemany("DELETE FROM facts WHERE id = ?", [(i,) for i in ids_to_delete])

    # ---- 2. 值里的 JSON 残渣 ----
    dirty = cur.execute("SELECT id, value FROM facts").fetchall()
    cleaned = 0
    for fid, value in dirty:
        fixed = TRAILING_JUNK.sub("", value).strip()
        if fixed != value:
            cleaned += 1
            print(f"[{mode}] #{fid} 清理尾部残渣: {value!r} -> {fixed!r}")
            if apply:
                cur.execute("UPDATE facts SET value = ? WHERE id = ?", (fixed, fid))
    print(f"[{mode}] 需清理的脏值: {cleaned} 条")

    # ---- 3. 不变量自愈：去重可能把唯一的 current 行删掉，导致属性组 0 条 current ----
    broken = cur.execute(
        """SELECT entity_type, entity_name, attribute FROM facts
           GROUP BY 1,2,3 HAVING SUM(is_current) = 0"""
    ).fetchall()
    for etype, ename, attr in broken:
        row = cur.execute(
            """SELECT id FROM facts WHERE entity_type=? AND entity_name=? AND attribute=?
               ORDER BY chapter DESC, id DESC LIMIT 1""",
            (etype, ename, attr),
        ).fetchone()
        if row:
            print(f"[{mode}] 自愈: [{etype}] {ename}/{attr} 无 current，提升 #{row[0]}")
            if apply:
                cur.execute("UPDATE facts SET is_current = 1 WHERE id = ?", (row[0],))
    print(f"[{mode}] 自愈无 current 的属性组: {len(broken)} 组")

    # ---- 4. 补录缺失事实 ----
    added = 0
    for etype, ename, attr, value, chapter, cat in MISSING_FACTS:
        exists = cur.execute(
            "SELECT id FROM facts WHERE entity_type=? AND entity_name=? AND attribute=? AND value=?",
            (etype, ename, attr, value),
        ).fetchone()
        if exists:
            continue
        print(f"[{mode}] 补录 ch{chapter} [{etype}] {ename} | {attr} = {value[:40]}…")
        if apply:
            # 同 attribute 的旧事实降为非当前，保持「每组只有一条 current」不变量
            cur.execute(
                "UPDATE facts SET is_current = 0 "
                "WHERE entity_type=? AND entity_name=? AND attribute=? AND is_current=1",
                (etype, ename, attr),
            )
            cur.execute(
                "INSERT INTO facts (entity_type, entity_name, attribute, value, chapter, "
                "embedding_id, fact_category) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (etype, ename, attr, value, chapter, f"repair_{ename}_{attr}", cat),
            )
        added += 1
    print(f"[{mode}] 补录事实: {added} 条")

    if apply:
        conn.commit()
        total, current = cur.execute("SELECT COUNT(*), SUM(is_current) FROM facts").fetchone()
        bad = cur.execute(
            """SELECT COUNT(*) FROM (SELECT entity_type, entity_name, attribute FROM facts
               GROUP BY 1,2,3 HAVING SUM(is_current) <> 1)"""
        ).fetchone()[0]
        print(f"[OK] 事实总数 {total}，current {current}")
        print(f"[OK] 不变量检查：属性组 current 数 <> 1 的违反数 = {bad}（应为 0）")
    else:
        print("[DRY-RUN] 未写盘。加 --apply 执行。")

    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(apply="--apply" in sys.argv))
