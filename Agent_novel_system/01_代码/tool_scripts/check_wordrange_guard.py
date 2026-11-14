# -*- coding: utf-8 -*-
"""守卫：字数口径按章判定（藏拙期 2200-2800 / 标准章 2500-3000）。"""
import sys
from pathlib import Path
sys.path.insert(0, "01_代码/tool_scripts")
import book_settings as bs
import book_audit

B = "别说谎，我在听"
print("=" * 66)
print("字数口径守卫：三处消费方必须一致")
print("=" * 66)
fail = 0

# (章, 期望 mode, 期望 min, 期望 max, 是否已写正文)
CASES = [(1, "standard", 2500, 3000, True),
         (2, "conceal", 2200, 2800, True),
         (6, "standard", 2500, 3000, False)]   # 第6章尚未写

for ch, mode, mn, mx, written in CASES:
    got = bs.chapter_word_range(B, ch)
    ok = got == (mn, mx, mode)
    print(f"  {'PASS' if ok else 'FAIL'} 第{ch}章 -> {got}  (期望 {(mn,mx,mode)})")
    if not ok:
        fail += 1

    # publish_meta 必须消费同一函数（仅对已写正文的章验）
    if written:
        r = book_audit.publish_meta(B, ch)
        wr = r.get("word_range") or {}
        ok2 = (wr.get("min") == mn and wr.get("max") == mx
               and wr.get("mode") == mode and r.get("chars_ok") is True)
        print(f"  {'PASS' if ok2 else 'FAIL'} 第{ch}章 publish chars_ok="
              f"{r.get('chars_ok')} range={wr}")
        if not ok2:
            fail += 1
    else:
        print(f"  --   第{ch}章未写正文，跳过 publish_meta")

# 藏拙期判定必须来自细纲，不能硬编码章号
print()
p2 = bs.bc.outline_dir(B) / "细纲_第02章.md"
has = "藏拙期" in p2.read_text(encoding="utf-8")
print(f"  {'PASS' if has else 'FAIL'} 第2章细纲含「藏拙期」标记 -> {bs.conceal_chapter(B,2)}")
if not has:
    fail += 1

print("\n" + "=" * 66)
print(f"{'✅ 全过' if not fail else f'❌ {fail} 项失败'}")
print("=" * 66)
sys.exit(1 if fail else 0)
