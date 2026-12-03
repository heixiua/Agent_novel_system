# -*- coding: utf-8 -*-
"""用 AI 给伏笔批量生成「读者已知 / 作者答案」初稿（供人审核，不直接写 canon）。

照马良"伏笔回收局"的语义：
  reader_known = 到当前揭示点之前，读者能看见/推出的事实（表层）
  author_answer = 真相（底层），可能要到 reveal_chapter 才揭

设计原则：
  - 只产出候选，写进 _foreshadow_gap_draft.json
  - 人审通过后才合并回 foreshadow.json（用 --apply 的另一条路）
  - 严格 JSON，逐条处理（避免长上下文串味）

用法：
  python foreshadow_gap_ai.py --book 我在南梁写死法
  python foreshadow_gap_ai.py --book 我在南梁写死法 --ids FS-001,FS-005
"""
from __future__ import annotations
import argparse, json, pathlib, sys, time

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
ENG = ROOT / "novel_engine_local" / "01_引擎"
BOOKS = ROOT / "novel_engine_local" / "02_书库"
TEMPLATE = WB / "_foreshadow_gap_template.json"
DRAFT = WB / "_foreshadow_gap_draft.json"

sys.path.insert(0, str(ENG))
import api_client as ac

BASE = "https://apihub.agnes-ai.com/v1"
MODEL = "agnes-3.0-flash"


def call(prompt: str, retries=2):
    env = ac.load_env()
    keys = [env[k] for k in ("AGNES_API_KEY", "AGNES_BACKUP_API_KEY", "AGNES_API_KEY2",
                             "AGNES_API_KEY3", "AGNES_API_KEY4") if env.get(k)]
    last = ""
    for k in keys:
        for _ in range(retries):
            r = ac.call_once(BASE, MODEL, k, [{"role": "user", "content": prompt}],
                             0.4, 900, timeout=120)
            if r.get("ok"):
                return r["text"]
            last = r.get("error", "")
            time.sleep(0.5)
    return None


def parse_json(txt: str):
    if not txt:
        return None
    t = txt.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[-1].rsplit("```", 1)[0]
    s, e = t.find("{"), t.rfind("}")
    if s < 0 or e <= s:
        return None
    try:
        return json.loads(t[s:e + 1])
    except Exception:
        return None


def prompt_for(fid: str, it: dict) -> str:
    notes = it.get("_notes") or ""
    notes_block = f"\n【作者原始设定（这是**真相**，必须严格照它写，不许改、不许加戏）】\n{notes}\n" if notes else ""
    return f"""这是一部南朝历史权谋小说《我在南梁写死法》里的一条伏笔。请把它拆成「读者已知」和「作者答案」两层。

伏笔编号：{fid}
类型：{it.get('_type')}
埋设章：{it.get('_planted')}
计划回收/揭示章：{it.get('_recover')}
伏笔内容：{it.get('_content')}
{notes_block}
定义：
- reader_known（读者已知）：**到揭示之前**，读者在正文里能直接看到、或能合理推出的事实。只能写表层，不能提前泄露真相。
- author_answer（作者答案）：**真相本身**。如果上面给了"作者原始设定"，就**直接照它提取**，一个字都不要加。

铁律（违反即作废）：
- **不许发明新人物、新组织、新机构、新关系**（如"御史台暗桩""授业恩师""灭门血证"这类原文没有的，一律禁止）。
- 不许把"悬念"具体化成原文没写的答案。
- 如果作者原始设定写的是"揭晓某线索""加重恐惧""砸在她身上产生后果"这类**抽象表述**，
  就照抽象写，**不要替作者决定具体是什么**。
- reader_known 不超过 60 字；author_answer 不超过 60 字。
- 两者必须**有明显落差**（否则不叫伏笔）。

严格输出 JSON，只要两个键：
{{"reader_known": "...", "author_answer": "..."}}
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--ids", help="只处理这些（逗号分隔）")
    a = ap.parse_args()

    tpl = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    ids = a.ids.split(",") if a.ids else list(tpl.keys())
    try:
        draft = json.loads(DRAFT.read_text(encoding="utf-8"))
    except Exception:
        draft = {}

    for fid in ids:
        it = tpl.get(fid)
        if not it:
            print(f"{fid} 不在模板里，跳过"); continue
        if it.get("reader_known") and it.get("author_answer"):
            print(f"{fid} 已有内容，跳过"); continue
        txt = call(prompt_for(fid, it))
        r = parse_json(txt)
        if not r:
            print(f"{fid} 失败：{str(txt)[:120]}"); continue
        rk = r.get("reader_known", "").strip()
        aa = r.get("author_answer", "").strip()
        draft[fid] = {
            "reader_known": rk,
            "author_answer": aa,
            "reveal_chapter": it.get("reveal_chapter"),
            "_content": it.get("_content"),
            "_need_review": True,
            "_warn": check_fabrication(aa, it),
        }
        flag = f"  ⚠ {draft[fid]['_warn']}" if draft[fid]["_warn"] else ""
        print(f"{fid} ✓{flag}")
        print(f"   读者已知：{rk}")
        print(f"   作者答案：{aa}")

    DRAFT.write_text(json.dumps(draft, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n已存草稿：{DRAFT.name}（{len(draft)} 条）")
    print("→ 人工审核后，用 foreshadow_gap.py --apply 合并回 foreshadow.json")


# 已知的"编造高危词"：AI 容易无中生有往里塞
FABRICATION_WORDS = [
    "史官", "残魂", "转世", "神仙", "系统", "面板", "位面", "穿越者身份是",
    "前世是", "其实是神", "天命之子", "主角光环",
]


def check_fabrication(answer: str, it: dict) -> str:
    """检测 AI 是否编造了原文没有的核心设定。"""
    src = f"{it.get('_content','')} {it.get('reader_known','')}"
    hits = [w for w in FABRICATION_WORDS if w in answer and w not in src]
    if hits:
        return f"疑似编造设定：{'/'.join(hits)}（原文未出现，需人核）"
    return ""


if __name__ == "__main__":
    main()
