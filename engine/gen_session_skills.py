#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""生成会话级各岗位 SKILL.md（带注入回报机制），与 API 级 CTX_FILES 对齐。

用户痛点：用豆包会话写作，怀疑"缺这缺那没注入"，无法验证。
解法：每个岗位 skill 开头强制"逐条回报已读文件"，用户一眼看出漏没漏。
"""
import pathlib
import sys

sys.stdout.reconfigure(encoding="utf-8")
E = pathlib.Path(r"Y:\桌面\xdf\novel_engine")
OUT = E / "01_引擎" / "roles"
sys.path.insert(0, str(E / "01_引擎"))
from roles import CTX_FILES, PROMPT_FILES  # noqa: E402

ROLE_DESC = {
    "writer": ("作家岗", "写新章正文", "产出只写 chapters/第NN章.md；事实以口径表为准；完事跑 gate+positive"),
    "qc": ("质检岗", "审某章能不能过", "只看不改；必报三分类(必改/建议/误报)；报告落盘 evidence/"),
    "reviser": ("返修岗", "按用户反馈改某章", "风格锁死+字数不增+三关门禁；三关全过才落盘"),
}

for role, (label, when, rule) in ROLE_DESC.items():
    files = CTX_FILES.get(role, [])
    lines = [
        "---",
        f"name: novel-{role}-api",
        f"description: 小说{label}。当用户在 DSH/豆包会话里要{when}时使用。开工必须逐条回报注入文件，不许跳读。",
        "---", "",
        f"# 小说{label}（API 级骨架，非会话岗 SKILL）", "",
        "> ⚠ 本文件由 `01_引擎/gen_session_skills.py` 生成，用途是**API 级**拼上下文（api_client）。",
        "> **会话岗位实际读的是** `…\\.skill_archive_20261203\\novel-<role>-protocol\\SKILL.md`（带探针行的那份）；",
        "> 两份口径不一致时**以装的那份为准**（`card_gate.check_skill` 派卡前已核那份带探针行）。",
        "> 谁要是把本文件当“岗位约束”去改，改了等于没改——改真源，别改这里。",
        f"> 用途：用户在电脑前用会话改稿时调用。API 级对应 roles/prompts/{PROMPT_FILES.get(role,'')}。",
        "> **铁律：会话里的结论不算数，只有落盘 + 过门禁的才算完成。**", "",
        "## 一、开工注入回报（必做，否则停止）", "",
        "先在终端生成核对清单，把输出粘到会话开头：",
        "```", f"python 01_引擎/inject_audit.py --book <书名> --role {role} --session-checklist", "```",
        "", "然后逐个打开清单文件，第一条回复开头按格式回报：",
        "```", f"注入回报({role})：" + " ".join(f"{f.split('/')[-1].replace('.md','').replace('.json','')}=已读" for f in files[:8]) + " ...",
        "（任何未找到 → 写'未找到:xxx'并停下问我，不许靠记忆猜）", "```", "",
        f"必读 {len(files)} 件（与 API 级 CTX_FILES[{role}] 完全一致）：",
    ]
    for i, rel in enumerate(files, 1):
        lines.append(f"{i}. `02_书库/<书名>/{rel}`")
    if role in ("writer", "reviser"):
        lines.append(f"{len(files)+1}. `02_书库/<书名>/dna/*-DNA.md`（写作五节：语言/结构/爽点/人物刻画/可注入规格已由 read_book_ctx 按需注入，照其句式语域写勿复制情节；〇量化基线与四考据是\"要核对时才翻\"的，按需查原文，不全本背——真实作家\"写时才翻\"）")
    lines += ["", "岗位纪律文件：`01_引擎/roles/prompts/" + PROMPT_FILES.get(role, "") + "`", "",
              "## 二、交付铁律", "", rule, "",
              "## 三、为什么回报", "",
              "用户看不到你有没有真读文件。这份回报是他的验证手段——漏一个他立刻知道。",
              ""]
    p = OUT / f"会话级{label}SKILL.md"
    p.write_text("\n".join(lines), encoding="utf-8")
    print(f"生成 {p.name}（{len(files)}件注入）")
