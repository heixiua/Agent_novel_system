# -*- coding: utf-8 -*-
"""chapter_continuity 抽取器自检：正例必须抽出，反例不能误报。"""
import sys
sys.path.insert(0, "01_代码/tool_scripts")
import chapter_continuity as cc

CASES = [
    # (文本, 期望时间点数, 期望第一个时刻 or None, 说明)
    ("凌晨三点四十，他抬头。", 1, "03:40", "标准绝对时间"),
    ("三点五十二，广播响。", 1, "03:52", "带分钟"),
    ("四点半，同事来接班。", 1, "04:30", "半"),
    ("四点一刻，他翻表。", 1, "04:15", "一刻"),
    ("五点过，女人跑来。", 1, "05:00", "过"),
    ("3:40 他看了眼钟。", 1, "03:40", "阿拉伯+冒号"),
    ("三点四十。半小时后，又来一人。", 2, "03:40", "相对时间累加"),
    ("表情比走时更空一点。", 0, None, "程度副词，不能当 1:00"),
    ("把湿脚印一点点拖掉。", 0, None, "一点点，不能当 1:00"),
    ("他说了句，差一点儿。", 0, None, "一点儿"),
    ("临川的夜很长。走廊灯闪了一下。", 0, None, "无时间词"),
]

print("=" * 66)
print("时间抽取器自检")
print("=" * 66)
fail = 0
for text, want_n, want_first, note in CASES:
    times, _, _ = cc.extract(text)
    got_n = len(times)
    got_first = cc.fmt(times[0]["min"]) if times else None
    ok = (got_n == want_n and got_first == want_first)
    print(f"  {'PASS' if ok else 'FAIL'}  {note}")
    if not ok:
        print(f"        期望 n={want_n} first={want_first}，实得 n={got_n} first={got_first}")
        print(f"        raw={[t['raw'] for t in times]}")
        fail += 1

# 章内倒退必须抓到
t = "凌晨三点四十，他坐下。半小时后，又来一人。三点五十二，广播响。"
r = cc.scan_chapter(t, 99)
p0 = [i for i in r["issues"] if i["level"] == "P0"]
print(f"\n  {'PASS' if p0 else 'FAIL'}  章内倒退检测（3:40→4:10→3:52）")
if not p0:
    fail += 1
else:
    print(f"        {p0[0]['msg']}")

# 换夜点明检测（2026-11-12 实报误报修复）
NEWDAY_CASES = [
    # (正文开头, 期望是否算「已点明换夜」, 说明)
    ("# 第2章\n\n又是一夜。凌晨两点半，预检台前的电子钟跳了一下。", True, "又是一夜"),
    ("# 第2章\n\n第二天，他七点就到了。", True, "第二天"),
    ("# 第2章\n\n次日清晨，雨停了。", True, "次日"),
    ("# 第2章\n\n隔了一天，登记台换了新表格。", True, "隔了一天"),
    ("# 第2章\n\n凌晨两点半，他接班。", False, "没点明换夜"),
    ("# 第2章\n\n接着刚才的话，他又问了一遍。", False, "写的是同一夜"),
    ("# 第2章\n\nsecondly, the night shift began.", False, "英文不算"),
]
print()
for text, want, note in NEWDAY_CASES:
    got = cc._declares_new_day(text)
    ok = (got == want)
    print(f"  {'PASS' if ok else 'FAIL'}  换夜点明：{note}（期望 {want} 实得 {got}）")
    if not ok:
        fail += 1

print("\n" + "=" * 66)
print(f"{'✅ 全过' if not fail else f'❌ {fail} 项失败'}")
print("=" * 66)
sys.exit(1 if fail else 0)
