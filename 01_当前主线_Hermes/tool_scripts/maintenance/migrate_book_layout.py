# -*- coding: utf-8 -*-
"""
migrate_book_layout.py — 把旧全局布局迁入「每书自包含」布局（幂等）

旧：memory_db/{facts.db,chroma_store,style_locks} 全局共享，谁写谁污染。
新：书库/<书>/03_记忆库/ 下按书隔离（book_context 布局）。

一次跑完（对九曲锈河）：搬文件 + 写 book.json/rules.json/active_book.json。
新布局已存在则跳过对应步骤，可放心重跑。
"""
import sys, io, os, json, shutil, sqlite3
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import book_context as bc

BOOK = "九曲锈河"
OLD_MEM = bc.HERMES_ROOT / "memory_db"

def move(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        print(f"  跳过（目标已存在）: {dst.relative_to(bc.HERMES_ROOT)}")
        return
    if not src.exists():
        print(f"  跳过（源不存在）: {src.relative_to(bc.HERMES_ROOT)}")
        return
    shutil.move(str(src), str(dst))
    print(f"  移动: {src.relative_to(bc.HERMES_ROOT)} → {dst.relative_to(bc.HERMES_ROOT)}")

print(f"迁移《{BOOK}》…")
bc.ensure_skeleton(BOOK)

move(OLD_MEM / "facts.db", bc.facts_db_path(BOOK))
move(OLD_MEM / "chroma_store", bc.chroma_path(BOOK))
for md in ("core_image.md", "character_action.md", "world_unlocked.md"):
    move(OLD_MEM / "style_locks" / md, bc.style_locks_dir(BOOK) / md)

# book.json
meta_p = bc.meta_path(BOOK)
if not meta_p.exists():
    meta_p.write_text(json.dumps({
        "name": BOOK, "genre": "都市超能力（对标龙族）", "protagonist": "林渊",
        "one_line_idea": "钝化症少年以记忆为代价与镜中人·锈交易，在青冢研究所隐瞒身份求生",
        "benchmark": "龙族", "created": "2026-11-07", "phase": "serialized",
        "pending_decisions": ["第6章是否继续（用户曾表态此书可弃）"]
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print("  + book.json")

# rules.json：把散在代码里的九曲锈河专属规则收编（能力铁律从 memory_api 迁出）
rules_p = bc.rules_path(BOOK)
if not rules_p.exists():
    power_rules = (
        "青冢研究所职位→七阶对应（P0铁律，严禁违反）：\n"
        "实习学员=第一阶·失语；正式成员=第一阶→第二阶·模仿；首席=第二阶·模仿；"
        "研究员=第二阶→第三阶·遗忘；部门主管=第三阶→第四阶·锈化；"
        "副所长=第四阶→第五阶·归零；所长=第六阶·归墟及以上。\n"
        "严禁：第二阶当主管、第三阶研究员压着第四阶副所长打、实习学员比正式成员阶位高。"
    )
    rules_p.write_text(json.dumps({
        "characters": {"protagonist_pronouns": {"subject": "他", "forbidden": ["她"]},
                        "known_errors": {"沈师姊": "沈师兄"}},
        "protagonist_name": "林渊",
        "female_names": ["小桃", "顾轻舟", "江寒衣", "沈婉"],
        "realm_order": ["第一阶·失语", "第二阶·模仿", "第三阶·遗忘",
                        "第四阶·锈化", "第五阶·归零", "第六阶·归墟", "第七阶·重启"],
        "high_realm_pattern": "(第五阶|第六阶|第七阶|归零|归墟|重启)",
        "power_rules_md": power_rules,
        "worldview": {"forbidden_terms": [
            "僵尸", "鬼魂", "怨灵", "幽灵", "亡灵", "阴魂", "恶鬼", "厉鬼", "鬼怪", "孤魂"]}
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print("  + rules.json（能力铁律从 memory_api 硬编码收编）")

bc.set_active(BOOK)
print(f"  active_book → {BOOK}")

# 清理旧 memory_db 空壳
try:
    if OLD_MEM.exists() and not any(OLD_MEM.iterdir()):
        OLD_MEM.rmdir()
        print("  删除空目录 memory_db/")
except OSError:
    pass
print("完成")
