# -*- coding: utf-8 -*-
"""session_snapshot.py —— 会话快照与断点续写（照马良 agent-session-retry-mechanism）

## 马良的原文（官方博客）
> **自动续写**：生成在3000字时中断，系统会从中断点继续，而不是从头重写。
> 5000字的章节，已完成的部分不会丢失。
> **模型自动切换**：首选模型出现问题时，系统悄悄切换到备用模型继续工作。
> **随时取消、随时恢复**：不想继续当前生成？点取消。想继续？从最近的快照恢复。

## 我们的现状（实测）
写正文脚本 `pipeline.py --stage write` 一旦失败/中断，只能从头再来，
长章节（3000字）重跑一次很贵（时间 + token）。

## 这个模块做什么
1. **分段生成**：按场景把一章拆成 4~6 段，逐段写，每段完成就落盘快照
2. **快照文件**：`99_临时/快照/第NN章_快照.json`
   - 记录：已完成的段、当前字数、上次用的模型、时间戳
   - **每段即时写盘** —— 中断了也只丢最后一段
3. **恢复**：`--resume` 从快照读，接着写下一段，不从头
4. **多模型接力**：每段可用不同模型（写手/审稿轮换），或首选失败自动切备用

## 禁区
- 快照只存产出，**不覆盖正文真源**（写到 `99_临时/`，人确认后才落 chapters/）
- 恢复时校验快照完整性，损坏则拒绝（fail-closed）

## 用法
  python session_snapshot.py --book 我在南梁写死法 --chapter 6 --sections 5
  python session_snapshot.py --book 我在南梁写死法 --chapter 6 --resume
  python session_snapshot.py --book 我在南梁写死法 --chapter 6 --status
"""
from __future__ import annotations
import argparse, hashlib, json, pathlib, re, sys, time
from datetime import datetime

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
BOOKS = ROOT / "novel_engine_local" / "02_书库"
SNAPDIR = WB / "_snapshots"
sys.path.insert(0, str(HERE))
from model_pool import chat, pick

HAN = re.compile(r"[\u4e00-\u9fff]")
def han(s): return len(HAN.findall(s))


def snap_path(book, n):
    return SNAPDIR / f"{book}_第{n:02d}章.json"


def load_snap(book, n):
    p = snap_path(book, n)
    if not p.is_file():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        # 完整性校验：必须有 sections 数组和 book/chapter
        if d.get("book") != book or d.get("chapter") != n or not isinstance(d.get("sections"), list):
            return None
        return d
    except Exception:
        return None


def save_snap(d):
    SNAPDIR.mkdir(exist_ok=True)
    p = snap_path(d["book"], d["chapter"])
    d["updated_at"] = datetime.now().isoformat(timespec="seconds")
    p.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    return p


def build_outline(bd, n):
    """从本章章纲拆出场景列表；没有章纲就用通用四段式。"""
    for d in (bd / "outlines", bd / "outlines" / "01_大纲与规划"):
        for f in d.glob(f"*第{n:02d}章*"):
            s = f.read_text(encoding="utf-8", errors="replace")
            # 按 ## 小节标题拆
            parts = re.split(r"(?m)^##\s+", s)
            if len(parts) > 2:
                return [p.strip()[:400] for p in parts[1:6]]
    return None


SYS = """你是小说写手。只写你被要求的这一段正文。

禁区：
- 保持第三人称限知视角、人名、时间口径与提供材料一致
- 不许新增材料里没有的人物/事件/设定
- 段落按叙事单元组织（台词+动作打包，叙述段 60~110 字）
- 关键叙述块走完四拍：看见→不对劲→推出去→落到我
- 不打分、不写解释、不要用「判断：」「代价：」标签
- **只输出这一段正文，不要标题、不要"第X段"字样**"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--sections", type=int, default=5)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--words", type=int, default=3000)
    a = ap.parse_args()

    bd = BOOKS / a.book
    if a.status:
        d = load_snap(a.book, a.chapter)
        if not d:
            print("无快照"); return
        done = sum(1 for s in d["sections"] if s.get("text"))
        print(json.dumps({"book": d["book"], "chapter": d["chapter"],
                          "sections": len(d["sections"]), "done": done,
                          "han": sum(han(s.get("text","")) for s in d["sections"]),
                          "updated_at": d.get("updated_at"),
                          "models": [s.get("via") for s in d["sections"] if s.get("via")]},
                         ensure_ascii=False, indent=1))
        return

    d = None if a.resume else load_snap(a.book, a.chapter)
    if a.resume:
        d = load_snap(a.book, a.chapter)
        if not d:
            print("没有可恢复的快照"); sys.exit(2)
        print(f"=== 恢复 · {a.book} 第{a.chapter}章（已完成 "
              f"{sum(1 for s in d['sections'] if s.get('text'))}/{len(d['sections'])} 段）===")
    else:
        outline = build_outline(bd, a.chapter) or [
            f"第{i}场：承接前情，推进本章目标（目标见任务卡）" for i in range(1, a.sections + 1)]
        d = {"book": a.book, "chapter": a.chapter, "total": a.words,
             "sections": [{"idx": i, "outline": o, "text": "", "via": None}
                          for i, o in enumerate(outline)]}
        save_snap(d)
        print(f"=== 新建快照 · {a.book} 第{a.chapter}章 / {len(d['sections'])} 段 ===")

    # 材料
    task = ""
    tp = bd / "chapters" / f"第{a.chapter:02d}章" / "任务卡.md"
    if tp.is_file():
        task = tp.read_text(encoding="utf-8")[:2000]
    hist = bd / "materials" / "史实卡" / f"第{a.chapter:02d}章.md"
    hist_txt = hist.read_text(encoding="utf-8")[:2000] if hist.is_file() else ""
    prev = bd / "档案" / f"第{a.chapter-1:02d}章.md"
    prev_txt = prev.read_text(encoding="utf-8")[:1200] if prev.is_file() else ""

    # 逐段写（每段完成立即落盘快照）
    for sec in d["sections"]:
        if sec.get("text"):
            print(f"  段{sec['idx']+1}: 已有（{han(sec['text'])}字），跳过")
            continue
        # 已写部分的末尾做衔接
        written = "".join(s.get("text", "") for s in d["sections"])
        tail = written[-500:] if written else "（本章开头）"
        prompt = f"""【任务卡】\n{task or '（无）'}\n\n【本章史实卡】\n{hist_txt or '（无）'}\n\n【上一章档案】\n{prev_txt or '（无）'}\n\n【已写部分末尾（承接它，不要重复）】\n{tail}\n\n【本段要求】\n{sec['outline']}\n\n请写这一段，约 {a.words // len(d['sections'])} 汉字。"""
        print(f"  段{sec['idx']+1}/{len(d['sections'])} 写作中…", end=" ", flush=True)
        r = chat(prompt, role="writer", system=SYS,
                 temperature=0.85, max_tokens=int(a.words / len(d["sections"]) * 3), timeout=300)
        if not r.get("ok"):
            print("失败（快照保留，可 --resume 重试）")
            break
        t = r["text"].strip()
        sec["text"] = t
        sec["via"] = r["via"]
        save_snap(d)   # ★ 每段即时落盘
        print(f"✓ {han(t)}字 via {r['via']}")

    done = sum(1 for s in d["sections"] if s.get("text"))
    total = sum(han(s.get("text", "")) for s in d["sections"])
    print(f"\n进度 {done}/{len(d['sections'])} 段 / {total} 汉字")
    if done == len(d["sections"]):
        out = WB / f"_ch{a.chapter}_snapshot_done.md"
        out.write_text("\n\n".join(s["text"] for s in d["sections"]),
                       encoding="utf-8", newline="\n")
        print(f"✓ 全章完成 → {out.name}（未覆盖正文，人确认后再落）")
    else:
        print(f"未完成，可继续：python session_snapshot.py --book {a.book} --chapter {a.chapter} --resume")


if __name__ == "__main__":
    main()
