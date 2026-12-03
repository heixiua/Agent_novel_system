# -*- coding: utf-8 -*-
"""工作台 AI 辅助：选中段重写 + 自由对话。
复用 novel_engine_local/01_引擎/api_client.py 的 call_once（agnes 5账户轮转）。
"""
from __future__ import annotations
import sys, pathlib, time

ENG = pathlib.Path(__file__).resolve().parent.parent / "novel_engine_local" / "01_引擎"
sys.path.insert(0, str(ENG))
import api_client as ac

PROV = ac.load_env()
BASE = "https://apihub.agnes-ai.com/v1"
MODEL = "agnes-3.0-flash"
KEYS = [PROV[k] for k in ("AGNES_API_KEY","AGNES_BACKUP_API_KEY","AGNES_API_KEY2",
                          "AGNES_API_KEY3","AGNES_API_KEY4") if PROV.get(k)]

# 语感锚（正面样本对标原文区）
# 系统独立性：不再写死"我在南梁写死法"。book 由调用方传当前书；
# 未传时动态找第一本带 materials/正面样本.md 的书（避免绑死任何一本）。
def get_style_anchor(book: str = ""):
    shelf = ENG.parent / "02_书库"
    p = shelf / book / "materials" / "正面样本.md" if book else None
    if not p or not p.is_file():
        p = next((d / "materials" / "正面样本.md"
                  for d in sorted(shelf.iterdir())
                  if d.is_dir() and (d / "materials" / "正面样本.md").is_file()), None)
    if not p:
        return ""
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
        s = next(i for i,l in enumerate(lines) if l.startswith("##") and "对标原文区" in l)
        e = next(i for i,l in enumerate(lines) if l.startswith("##") and "自家定稿区" in l)
        return "\n".join(lines[s:e])[:1200]
    except Exception:
        return ""

def call(messages, temperature=0.7, max_tokens=2000, retries=2):
    last = ""
    for k in KEYS:
        for _ in range(retries):
            r = ac.call_once(BASE, MODEL, k, messages, temperature, max_tokens, timeout=180)
            if r.get("ok"):
                good, why = ac.quality_check(r["text"])
                if good:
                    return {"ok": True, "text": r["text"], "latency": r.get("latency")}
                last = why
            else:
                last = r.get("error", "")
            time.sleep(0.5)
    return {"ok": False, "error": str(last)[:300]}

def rewrite(selected: str, instruction: str, context_before: str = "", context_after: str = "",
            spine: str = "", book: str = "") -> dict:
    """选中段重写。
    instruction = 用户的修改要求（如'结尾改成主角的决定'）。
    spine = V3 脊梁句（人定的关键句，AI 不许改，只能照着落）。

    ★ prompt 定义在 prompting/assets/rewrite.py（注册制），此处只负责组合数据。
    """
    from prompting import get as _pget
    anchor = get_style_anchor(book)
    # 旧版：sys_prompt = f"""...""" 内联（已迁移到注册表，版本 2.0.0）
    sys_prompt = _pget("rewrite.selection").render(anchor=anchor, spine=spine or "")

    user = f"【修改要求】{instruction or '保持原意，写得更自然、更像人写的'}\n\n"
    if context_before:
        user += f"【上一段（供衔接，不要重写，也不许与之矛盾）】\n{context_before[-300:]}\n\n"
    user += f"【要重写的段落】\n{selected}\n"
    if context_after:
        user += f"\n【下一段（供衔接，不要重写，也不许与之矛盾）】\n{context_after[:300]}\n"

    r = call([{"role":"system","content":sys_prompt},{"role":"user","content":user}],
             temperature=0.8, max_tokens=1500)
    if not r.get("ok"):
        return r
    # 输出可能带引号包裹的 markdown 代码块，清一下
    text = r["text"].strip()
    if text.startswith("```"):
        text = text.split("\n",1)[-1].rsplit("```",1)[0].strip()
    return {"ok": True, "text": text, "latency": r.get("latency")}

def chat(question: str, chapter_text: str = "", book: str = "我在南梁写死法") -> dict:
    """自由对话：可以问这一章的问题，也可以问写作问题。"""
    from prompting import get as _pget
    sys_prompt = _pget("chat.assistant").render()
    user = ""
    if chapter_text:
        user += f"【当前章节正文】\n{chapter_text[:6000]}\n\n"
    user += f"【问题】{question}"
    return call([{"role":"system","content":sys_prompt},{"role":"user","content":user}],
                temperature=0.4, max_tokens=1000)

def gen_title(brief: str, genre: str = "", benchmark: str = "") -> dict:
    """生成书名候选（建书弹窗辅助）。给 5 个不同气质的候选，不替用户定。"""
    from prompting import get as _pget
    sys_prompt = _pget("generate.title").render()
    user = f"题材：{genre or '不限'}\n对标气质：{benchmark or '不限'}\n关键词/气质描述：\n{brief[:800]}"
    return call([{"role":"system","content":sys_prompt},{"role":"user","content":user}],
                temperature=0.9, max_tokens=600)


def gen_intro(brief: str, genre: str = "") -> dict:
    """生成简介候选（建书弹窗辅助）。"""
    from prompting import get as _pget
    sys_prompt = _pget("generate.intro").render()
    user = f"题材：{genre or '不限'}\n设定：\n{brief[:1500]}"
    return call([{"role":"system","content":sys_prompt},{"role":"user","content":user}],
                temperature=0.85, max_tokens=900)


def gen_asset_draft(kind: str, context: str, brief: str = "") -> dict:
    """按资产类型生成草稿（prompt 定义在 prompting/assets/generate.py，注册制）。"""
    from prompting import get as _pget
    if kind not in ("zhanggang","character","foreshadow","world","xigang"):
        return {"ok": False, "error": f"未知资产类型：{kind}"}
    sys_prompt = _pget("generate.asset." + kind).render()
    user = f"【上游材料】\n{context[:6000]}\n\n【额外要求】\n{brief[:800] or '无'}"
    return call([{"role": "system", "content": sys_prompt}, {"role": "user", "content": user}],
                temperature=0.6, max_tokens=3000)


def review(chapter_text: str) -> dict:
    """章节审稿：抄马良模板四——分三类、附原句、不打分、最小修改建议。"""
    from prompting import get as _pget
    sys_prompt = _pget("review.chapter").render()
    user = f"【本章正文】\n{chapter_text[:8000]}"
    r = call([{"role":"system","content":sys_prompt},{"role":"user","content":user}],
             temperature=0.3, max_tokens=2500)
    return r
