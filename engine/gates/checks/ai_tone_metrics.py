#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ai_tone_metrics.py —— AI味量化诊断（阶段4，全部提示级P2，不进硬门禁）。

依据 07_资料/蒸馏缺口_20261123.md 的实测基线（豆包2026-11-23）：
  身体词/千：神作9.5-18.8，我们24.0-32.7 → 上限20/千
  感官词/千：神作4.0-4.6，我们9.7-24.7 → 上限6/千
  量词复读"一X"：>6/千报P2、>10/千提示更高（豆包建议>10报P1，我们降为P2因为提示级）
  段长分布：≥100字长段≥1处 + 段长标准差≥10（神作双峰，我们单峰22）
  台词绑定率：引号句带动作/神态比例<40%报P2

对白占比不在这里判（缺口1需按书定基线，见 books.json 的 dialogue_baseline）。

用法： python ai_tone_metrics.py --book 我在南梁写死法 --chapter 4 [--json]
退出码恒0（纯诊断，不拦任何流程）。
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

E = Path(__file__).resolve().parents[2]   # engine/
if str(E) not in sys.path:
    sys.path.insert(0, str(E))
from paths import PATHS  # noqa: E402
BOOKS = PATHS.library

BODY_WORDS = ["手", "指", "袖", "肩", "眼", "眉", "嘴", "唇", "脸", "头", "背", "腰", "腿", "脚", "膝", "腕", "臂", "膀"]
SENSE_WORDS = ["看", "听", "闻", "嗅", "摸", "触", "凉", "热", "冷", "暖", "疼", "痛", "酸", "腥", "香", "臭", "湿", "干", "糙", "滑"]
ACTION_NEAR = ["道", "说", "笑", "抬", "放", "按", "擦", "转", "看", "指", "摸", "皱", "点头", "摇头", "顿"]


def paras(text: str) -> list[str]:
    return [l.strip() for l in text.splitlines()
            if l.strip() and not l.startswith("#") and l != "---"]


import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))  # 01_引擎（chapter_locator 所在）
from chapter_locator import locate as _locate  # 取稿唯一入口（C37）

def chapter_file(book_dir: Path, ch: int) -> Path | None:
    """2026-11-26 C37：统一取稿入口。"""
    return _locate(book_dir, ch)


def main() -> int:
    ap = argparse.ArgumentParser(description="AI味量化诊断（提示级）")
    ap.add_argument("--book", required=True)
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--debug", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()
    bd = BOOKS / a.book
    tf = chapter_file(bd, a.chapter)
    if not tf:
        print("✗ 无正文")
        return 2
    text = tf.read_text(encoding="utf-8")
    han = len(re.findall(r"[\u4e00-\u9fff]", text))
    if "--debug" in sys.argv:
        print(f"[debug] 文件={tf} 汉字={han} 手={text.count('手')}", file=sys.stderr)
    k = max(han, 1)  # 汉字数；每千 = 计数 / k * 1000
    body = sum(text.count(w) for w in BODY_WORDS)
    sense = sum(text.count(w) for w in SENSE_WORDS)
    # 量词复读：一+量词
    quant = re.findall(r"一[个页册格行张片块只把根条道处]", text)
    q_per_k = len(quant) / k * 1000

    ps = paras(text)
    plens = [len(re.findall(r"[\u4e00-\u9fff]", p)) for p in ps]
    std = statistics.pstdev(plens) if len(plens) > 1 else 0
    long_paras = sum(1 for x in plens if x >= 100)

    # 台词绑定率：引号句前后8字内有动作词
    dlg_total = dlg_bound = 0
    for p in ps:
        for m in re.finditer(r"[「“]([^」”]+)[」”]", p):
            dlg_total += 1
            ctx = p[max(0, m.start()-8):min(len(p), m.end()+8)]
            if any(w in ctx for w in ACTION_NEAR):
                dlg_bound += 1
    bind_rate = dlg_bound / max(dlg_total, 1)

    body_k = body / k * 1000
    sense_k = sense / k * 1000
    issues = []
    if body_k > 20:
        issues.append({"kind": "身体词密度偏高", "detail": f"{body_k:.1f}/千（神作9.5-18.8）",
                       "hint": "同一套身体动作反复用=AI味；减不是增，改用物件/关系承载"})
    if sense_k > 6:
        issues.append({"kind": "感官词密度偏高", "detail": f"{sense_k:.1f}/千（神作4.0-4.6）",
                       "hint": "凉/热/看/听堆太多；删掉不承载信息的感官词"})
    if q_per_k > 6:
        issues.append({"kind": "量词结构复读", "detail": f"一格/一页/一册类 {q_per_k:.1f}/千（{len(quant)}次）",
                       "hint": "神作top8无一X结构；每30字一次成噪音，换成具体物名"})
    if long_paras < 1:
        issues.append({"kind": "缺长段承重", "detail": f"≥100字段落 {long_paras}处",
                       "hint": "神作双峰：短段密集+长段承重；全挤在20字会平"})
    if std < 10:
        issues.append({"kind": "段长分布太均匀", "detail": f"段长标准差{std:.1f}<10",
                       "hint": "长短交错，别全书一个节奏"})
    if dlg_total >= 5 and bind_rate < 0.4:
        issues.append({"kind": "台词绑定率偏低", "detail": f"{bind_rate:.0%}（引号句带动作/神态）",
                       "hint": "把台词嵌进动作里：'王扬脑后一痛，\"轻着点！\"'，别一段一句干台词"})

    metrics = {"body_per_k": round(body_k, 1), "sense_per_k": round(sense_k, 1),
               "quant_per_k": round(q_per_k, 1), "para_std": round(std, 1),
               "long_paras": long_paras, "dialogue_bind": round(bind_rate, 2),
               "dialogue_lines": dlg_total}
    if a.json:
        print(json.dumps({"book": a.book, "chapter": a.chapter, "metrics": metrics,
                          "issues": issues}, ensure_ascii=False, indent=1))
    else:
        print(f"=== AI味量化诊断 · {a.book} 第{a.chapter}章（提示级，不拦流程）===")
        print(f"  身体词{body_k:.1f}/千 感官词{sense_k:.1f}/千 一X结构{q_per_k:.1f}/千")
        print(f"  段长标准差{std:.1f} 长段{long_paras}处 台词绑定率{bind_rate:.0%}")
        for i in issues:
            print(f"  [P2] {i['kind']}: {i['detail']}")
            print(f"        → {i['hint']}")
        if not issues:
            print("  ✓ 量化指标均在神作基线附近")
    return 0


if __name__ == "__main__":
    sys.exit(main())
