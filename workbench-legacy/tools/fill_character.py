# -*- coding: utf-8 -*-
"""角色卡 AI 补全：照马良写作的补全逻辑，把 21 属性填满。

核心照抄马良的三条设计（实测抓取）：
  1. 已有信息标为「既定资料，不要改动，只补充空缺、丰富描述」
  2. 输出严格 JSON（按 schema 的 key）
  3. 结果只填进内存/候选文件，不自动写入 characters.json（人确认后才落盘）

用法：
  python fill_character.py --name 沈砚 --need "建康书铺抄手，穿越者，记得所有人怎么死" --dry
  python fill_character.py --name 沈砚 --need "..." --write    # 写入 candidates 文件
"""
from __future__ import annotations
import argparse, json, pathlib, sys, time

HERE = pathlib.Path(__file__).resolve().parent
WB = HERE.parent
ROOT = WB.parent
ENG = ROOT / "novel_engine_local" / "01_引擎"
SHELF = ROOT / "novel_engine_local" / "02_书库"  # 系统独立性：不绑定任何一本
def _book_dir(book: str = ""):
    """按书名定位；未传时取第一本带 canon/ 的书（CLI 兼容）。"""
    if book:
        return SHELF / book
    return next((d for d in sorted(SHELF.iterdir())
                 if d.is_dir() and (d / "canon").is_dir()), SHELF / "我在南梁写死法")
SCHEMA = HERE / "character_card_schema.json"
CAND = WB / "_character_candidates.json"

sys.path.insert(0, str(ENG))
import api_client as ac

BASE = "https://apihub.agnes-ai.com/v1"
MODEL = "agnes-3.0-flash"


def keys_of_schema():
    d = json.loads(SCHEMA.read_text(encoding="utf-8"))
    return [(f["key"], f["label"], f.get("note", "")) for f in d["fields"]]


def existing_character(name: str, book: str = ""):
    """从 characters.json 取已有字段，作为「既定资料」。"""
    p = _book_dir(book) / "canon" / "characters.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    for c in d.get("characters", []):
        if c.get("id") == name or c.get("name") == name:
            out = {k: v for k, v in c.items()
                   if k in ("id", "tier", "voice", "span", "trigger", "debut", "static") and v}
            return out
    return {}


def load_koujing(book: str = "") -> str:
    """读口径表的关键硬事实，作为不可违反的权威事实喂给 AI。"""
    p = _book_dir(book) / "canon" / "口径表.md"
    try:
        s = p.read_text(encoding="utf-8")
    except Exception:
        return ""
    # 抽取前 1500 字（期限/羁押/账目/在场四节），足够约束时代与设定
    return s[:1500]


def build_prompt(name: str, need: str, known: dict, book: str = ""):
    keys = keys_of_schema()
    field_lines = "\n".join(f'  "{k}": ""   // {lab}{" —— " + note if note else ""}'
                            for k, lab, note in keys)
    known_txt = json.dumps(known, ensure_ascii=False, indent=1) if known else "（无）"
    kj = load_koujing(book)
    kj_block = f"""
【本书权威口径表（**这是硬事实，一个字都不许违背**）】
{kj}

""" if kj else ""
    return f"""请根据以下需求生成/补全一个小说角色的设定卡。
{kj_block}
当前已有信息（**既定资料，不要改动，只补充空缺、丰富描述**）：
名称：{name}
已有档案：
{known_txt}

用户需求：
{need}

请严格输出 JSON，键如下（每个键都要填，不许留空，不许加别的键）：
{{
{field_lines}
}}

铁律：
- 只输出 JSON，不要解释、不要 markdown 代码块。
- **朝代、年号、地名、书铺/机构名、已有的人名，一律照抄口径表与已有档案，不许自己编**
  （不许写"南齐""建武""东晋""墨池斋"这类与本书不符的东西）。
- **不许发明新组织、新机构、新关系**（如"御史台暗桩""授业恩师"这类原文没有的）。
- 已有档案里出现的事实**不许改**，只能在不矛盾的前提下补充。
- 「能力限制」必须有真实代价（没有代价的金手指会毁掉张力）。
- 「标志特征」只写一处细节，不要写整张脸。
- 「底线」「忌讳」要具体到能引发冲突，不要写"善良""正直"这类空词。
- 「叙事功能」写这个角色在故事里承担什么（如"行走的死亡预言机"）。
- 「危险点」写他的存在本身会招来什么。
- 语言风格：简洁、具体、可执行，不写形容词堆砌。
"""


def call(prompt: str, retries=2):
    env = ac.load_env()
    keys = [env[k] for k in ("AGNES_API_KEY", "AGNES_BACKUP_API_KEY", "AGNES_API_KEY2",
                             "AGNES_API_KEY3", "AGNES_API_KEY4") if env.get(k)]
    last = ""
    for k in keys:
        for _ in range(retries):
            r = ac.call_once(BASE, MODEL, k,
                             [{"role": "user", "content": prompt}], 0.7, 3000, timeout=180)
            if r.get("ok"):
                return {"ok": True, "text": r["text"], "latency": r.get("latency")}
            last = r.get("error", "")
            time.sleep(0.6)
    return {"ok": False, "error": str(last)[:300]}


def parse_json(txt: str):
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--need", required=True)
    ap.add_argument("--write", action="store_true", help="写入候选文件（不直接改 characters.json）")
    a = ap.parse_args()

    known = existing_character(a.name)
    prompt = build_prompt(a.name, a.need, known)
    print(f"已有档案字段：{list(known.keys())}")
    r = call(prompt)
    if not r.get("ok"):
        print("调用失败：", r.get("error")); sys.exit(1)
    card = parse_json(r["text"])
    if not card:
        print("JSON 解析失败，原始输出：\n", r["text"][:800]); sys.exit(1)

    print(f"\n=== {a.name} 设定卡（{len(card)} 项，{r.get('latency')}s）===")
    for k, v in card.items():
        print(f"  {k}: {str(v)[:80]}")

    if a.write:
        try:
            old = json.loads(CAND.read_text(encoding="utf-8"))
        except Exception:
            old = {}
        old.setdefault(a.name, {})
        old[a.name].update(card)
        CAND.write_text(json.dumps(old, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n已写入候选：{CAND.name}（未改 characters.json，需人确认后再合并）")


if __name__ == "__main__":
    main()
