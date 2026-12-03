#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""pipeline.py —— 写一章的完整流水（照马良的 workflow，一条命令）

## 马良的工作流（代码里挖出来的原文）
- 续写并同步：按章纲续写下一章，**写完让章纲与正文对上**（随章变化由档案员记进档案）
- 写作评审-示例：写一章 → 评审挑刺并把意见发回写手修改 → **设定跟着正文同步**，做完交给你

**共同点：写之前有考据，写之后有归档，中间有评审。** 我们现在补上了。

## 三个阶段
```
写前  pre_research  → 本章史实卡（从354KB史料捞可用史实+禁写边界）
写中  write         → 按 writer.md + 任务卡 + 史实卡 + 上一章档案
写后  after_chapter → 档案员 + 判据 + 人抽读
```

## 每一步都能单独跑（这是关键）
- `--stage pre`   只做考据
- `--stage write` 只写
- `--stage post`  只做写后流水
- 不传就是全跑

## 用法
```bash
# 全流水（写第3章）
python pipeline.py --book 我在南梁写死法 --chapter 3 --scene "公堂对白" --words 3000

# 只做写前考据
python pipeline.py --book 我在南梁写死法 --chapter 3 --stage pre --scene "公堂对白"

# 只做写后归档
python pipeline.py --book 我在南梁写死法 --chapter 3 --stage post
```
"""
from __future__ import annotations
import argparse, pathlib, re, subprocess, sys

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
BOOKS = ROOT / "novel_engine_local" / "02_书库"
ENG = ROOT / "novel_engine_local" / "01_引擎"
CHECKS = ENG / "gates" / "checks"

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ENG))

HAN = re.compile(r"[\u4e00-\u9fff]")


def han(s): return len(HAN.findall(s))


def run(cmd: list[str], timeout=600, quiet=False):
    r = subprocess.run(cmd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    if not quiet:
        for l in r.stdout.splitlines():
            if l.strip():
                print("  " + l)
    return r.stdout


def stage_pre(book, chapter, scene, k=3):
    print(f"\n━━━ [写前] 考据 · 第{chapter}章 ━━━")
    run([sys.executable, "-X", "utf8", str(HERE / "pre_research.py"),
         "--book", book, "--chapter", str(chapter),
         "--scene", scene, "--write", "--k", str(k)], timeout=600)
    p = BOOKS / book / "materials" / "史实卡" / f"第{chapter:02d}章.md"
    return p if p.is_file() else None


def stage_write(book, chapter, words, task_path=None):
    print(f"\n━━━ [写中] 正文 · 约{words}字 ━━━")
    from model_pool import chat
    bd = BOOKS / book

    # 组材料：任务卡 + 史实卡 + 上一章档案 + 写作规程
    parts = []
    tp = pathlib.Path(task_path) if task_path else bd / "chapters" / f"第{chapter:02d}章" / "任务卡.md"
    if tp.is_file():
        parts.append(f"【任务卡】\n{tp.read_text(encoding='utf-8')}")
    sp = bd / "materials" / "史实卡" / f"第{chapter:02d}章.md"
    if sp.is_file():
        parts.append("【本章史实卡（必须遵守「禁写」那节）】\n" + sp.read_text(encoding="utf-8"))
    # 生成前硬约束清单（代码确定性提取，替代整章档案全文注入——给系统减负 + 不靠 AI 自觉）
    try:
        from memory_guard import build as mg_build, to_markdown as mg_md
        guard = mg_build(book, chapter)
        guard_md = mg_md(guard)
        parts.append(guard_md)
        print(f"  硬约束清单：禁重复{guard['stats']['no_repeat']}·基线{guard['stats']['baseline']}·伏笔{guard['stats']['foreshadow']}（{len(guard_md)}字）")
        if guard.get('gaps'):
            print(f"  ⚠⚠ 数据地基告警：{len(guard['gaps'])} 处人物基线过期/缺失（清单顶部已列出，写这些人时人工核对）")
        # 上一章档案只在有清单时仍注入（保留细节），但清单在前、是硬约束
    except Exception as e:
        print(f"  ⚠ memory_guard 失败（继续）：{e}")
    ap_ = bd / "档案" / f"第{chapter-1:02d}章.md"
    if ap_.is_file():
        parts.append("【上一章档案（接上它的「章后」状态；硬约束以清单为准）】\n" + ap_.read_text(encoding="utf-8"))
    wp = ENG / "roles" / "prompts" / "writer.md"
    system = wp.read_text(encoding="utf-8") if wp.is_file() else ""

    if not parts:
        print("  ✗ 缺任务卡/史实卡/档案，无法写")
        return None

    user = "\n\n".join(parts) + f"\n\n请写完这一章，约 {words} 汉字。只输出正文，不要解释。"
    print(f"  材料：{len(parts)} 块 / {han(user)} 汉字")
    r = chat(user, role="writer", system=system,
             temperature=0.85, max_tokens=int(words * 2.5), timeout=600)
    if not r.get("ok"):
        print(f"  ✗ 失败：{r.get('error')}")
        return None
    md = r["text"].strip()
    if md.startswith("```"):
        md = md.split("\n", 1)[-1].rsplit("```", 1)[0]
    out = WB / f"_ch{chapter}_draft.md"
    out.write_text(md, encoding="utf-8", newline="\n")
    print(f"  ✓ {r['latency']}s via {r['via']}｜{han(md)} 汉字 → {out.name}")
    return out


def stage_post(book, chapter, write_archive=True):
    print(f"\n━━━ [写后] 归档+验收 · 第{chapter}章 ━━━")
    args = [sys.executable, "-X", "utf8", str(HERE / "after_chapter.py"),
            "--book", book, "--chapter", str(chapter)]
    if write_archive:
        args.append("--write-archive")
    run(args, timeout=600)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--scene", default="公堂")
    ap.add_argument("--words", type=int, default=3000)
    ap.add_argument("--stage", choices=["pre", "write", "post", "all"], default="all")
    ap.add_argument("--task", default=None)
    a = ap.parse_args()

    print(f"╔══════════════════════════════════════╗")
    print(f"║  《{a.book}》第 {a.chapter} 章 · 流水线       ")
    print(f"╚══════════════════════════════════════╝")

    if a.stage in ("pre", "all"):
        stage_pre(a.book, a.chapter, a.scene)
    if a.stage in ("write", "all"):
        stage_write(a.book, a.chapter, a.words, a.task)
    if a.stage in ("post", "all"):
        stage_post(a.book, a.chapter)

    print(f"\n═══ 完 ═══")
    print("  产物：materials/史实卡/第NN章.md｜档案/第NN章.md｜_chN_draft.md")
    print("  ⚠ 判据绿≠好文章。最后一步必须人抽读（看档案对不对、局面变了没有）")


if __name__ == "__main__":
    main()
