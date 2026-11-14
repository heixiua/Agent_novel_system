# -*- coding: utf-8 -*-
"""chapter_dup_check 守卫自检。

每个用例是一个假书目录 + 两章正文，直接调 check_chapter()。
必须 exit=0，否则说明判据退化了（不是「没有重复」）。
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8")

import book_context as bc
import chapter_dup_check as dc

CASES = []

BODY_FILLER = (
    "登记台的灯只开了一盏，光落在表格边上，纸面起了毛。他把笔帽扣上，"
    "又拧开，指尖在桌沿蹭了两下，等走廊那头的声音过去。"
)

# ── 正例 1：整句照搬 → P0 sentence_reuse ──
CH1_A = f"""# 第1章 甲

夜里登记台没别人。他把本子合上，指腹在拉链上蹭了两下。{BODY_FILLER}

他一直没弄清楚自己会少的那段记忆是什么，只确信那东西比春游贴身。

他抬头看了看钟，四点十二。
"""

CH2_A = f"""# 第2章 乙

又是一夜。他把本子合上，指腹在拉链上蹭了两下。{BODY_FILLER}

他一直没弄清楚自己会少的那段记忆是什么，只确信那东西比春游贴身。

他把笔放下，觉得今晚比昨晚更冷一些。
"""
CASES.append(("整句照搬", CH1_A, CH2_A, {"dup.sentence_reuse"}))

# ── 正例 2：结尾同套式（换中间短语，保同前后） → P0 ending_template ──
CH1_B = f"""# 第1章 丙

{BODY_FILLER}

他低头把表归进夹子。

他不知道，自己已经在这道关不上的门里，替别人开始记账了。而账，迟早要有人认。
"""
CH2_B = f"""# 第2章 丁

{BODY_FILLER}

她转身把灯关了。

他不知道，自己已经在这道关不上的门里，替别人认了一笔他没亲眼见的事。而账，迟早要有人认。
"""
CASES.append(("结尾同套式", CH1_B, CH2_B, {"dup.ending_template"}))

# ── 正例 3：骨架大面积照搬 → P1 ngram_reuse ──
CH1_C = f"""# 第1章 戊

{BODY_FILLER}老周把签字笔放在登记表上，笔尖在自诉栏点了点。{BODY_FILLER}
"""
CH2_C = f"""# 第2章 己

{BODY_FILLER}小吴把签字笔放在登记表上，笔尖在自诉栏点了点。{BODY_FILLER}
"""
CASES.append(("骨架照搬", CH1_C, CH2_C, {"dup.ngram_reuse"}))

# ── 反例 1：同题材、同场景、正常续写 → 必须干净 ──
CH1_D = """# 第1章 庚

凌晨三点四十，登记台前只剩一盏灯。老周说「我没事」，那句在他耳朵里没合拢。
他把签字笔放回笔筒，笔尖朝上。

他记下「担架已推完」，没记那句没事。
"""
CH2_D = """# 第2章 辛

五分钟后走廊尽头传来担架轮子卡住的声音，他放下笔走出去。
担架卡在门槛上，他蹲下去抬，抬起来时手指在金属杆上滑了一下。

回来时登记台前站了个抱孩子的女人。
"""
CASES.append(("正常续写", CH1_D, CH2_D, set()))

# ── 反例 2：「不是A，是B」句式相同但内容不同 → 不该判重复 ──
CH1_E = """# 第1章 壬

他把窗推开一条缝，雨味进来了。
错的不是时间，是那张表。

他把窗关上。
"""
CH2_E = """# 第2章 癸

杯子在桌上留了一圈水印，她用袖口抹了两遍。
不对的不是她，是记录本身。

她把杯子推远。
"""
CASES.append(("同句式不同内容", CH1_E, CH2_E, set()))


def run() -> int:
    bad = 0
    for name, c1, c2, expect_cats in CASES:
        d = Path(tempfile.mkdtemp(prefix="dupcase_"))
        try:
            book = "守卫测试书"
            root = d / "02_数据" / "书库" / book
            ch = root / "02_正文"
            ch.mkdir(parents=True)
            (ch / "第01章.md").write_text(c1, encoding="utf-8")
            (ch / "第02章.md").write_text(c2, encoding="utf-8")
            (root / "00_元数据").mkdir(parents=True)
            (root / "00_元数据" / "book.json").write_text(
                '{"title":"守卫测试书"}', encoding="utf-8")

            old = bc.LIBRARY_DIR
            bc.LIBRARY_DIR = d / "02_数据" / "书库"
            try:
                r = dc.check_chapter(book, 2)
            finally:
                bc.LIBRARY_DIR = old

            if not r.get("ok"):
                bad += 1
                print(f"  ✗ {name}: 检查未执行 {r.get('error')}")
                continue
            got = {i["cat"] for i in r.get("issues", [])}
        finally:
            shutil.rmtree(d, ignore_errors=True)

        if expect_cats:
            ok = expect_cats <= got
            if not ok:
                bad += 1
                print(f"  ✗ {name}: 期望 {sorted(expect_cats)}，实得 {sorted(got) or '无'}")
            else:
                print(f"  ✓ {name}: 命中 {sorted(expect_cats)}")
        else:
            # 反例：不允许出现 P0
            p0 = [i for i in r.get("issues", []) if i["level"] == "P0"]
            if p0:
                bad += 1
                print(f"  ✗ {name}: 误报 P0 {[i['cat'] for i in p0]}")
            else:
                print(f"  ✓ {name}: 干净（P1={r.get('p1_count', 0)}）")

    print(f"\n{'OK' if bad == 0 else f'FAIL {bad} 例'}")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(run())
