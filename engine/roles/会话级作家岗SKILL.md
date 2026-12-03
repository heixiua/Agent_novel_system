---
name: novel-writer-api
description: 小说作家岗。当用户在 DSH/豆包会话里要写新章正文时使用。开工必须逐条回报注入文件，不许跳读。
---

# 小说作家岗（API 级骨架，非会话岗 SKILL）

> ⚠ 本文件由 `01_引擎/gen_session_skills.py` 生成，用途是**API 级**拼上下文（api_client）。
> **会话岗位实际读的是** `…\.skill_archive_20261203\novel-<role>-protocol\SKILL.md`（带探针行的那份）；
> 两份口径不一致时**以装的那份为准**（`card_gate.check_skill` 派卡前已核那份带探针行）。
> 谁要是把本文件当“岗位约束”去改，改了等于没改——改真源，别改这里。
> 用途：用户在电脑前用会话改稿时调用。API 级对应 roles/prompts/writer.md。
> **铁律：会话里的结论不算数，只有落盘 + 过门禁的才算完成。**

## 一、开工注入回报（必做，否则停止）

先在终端生成核对清单，把输出粘到会话开头：
```
python 01_引擎/inject_audit.py --book <书名> --role writer --session-checklist
```

然后逐个打开清单文件，第一条回复开头按格式回报：
```
注入回报(writer)：口径表=已读 风格范式=已读 卷纲_第{vol}卷=已读 总纲_定稿=已读 characters=已读 foreshadow=已读 行为指纹=已读 style_bind=已读 ...
（任何未找到 → 写'未找到:xxx'并停下问我，不许靠记忆猜）
```

必读 16 件（与 API 级 CTX_FILES[writer] 完全一致）：
1. `02_书库/<书名>/canon/口径表.md`
2. `02_书库/<书名>/bible/风格范式.md`
3. `02_书库/<书名>/outlines/01_大纲与规划/卷纲_第{vol}卷.md`
4. `02_书库/<书名>/outlines/01_大纲与规划/总纲_定稿.md`
5. `02_书库/<书名>/canon/characters.json`
6. `02_书库/<书名>/canon/foreshadow.json`
7. `02_书库/<书名>/canon/行为指纹.json`
8. `02_书库/<书名>/canon/style_bind.json`
9. `02_书库/<书名>/canon/chapter_cast.md`
10. `02_书库/<书名>/materials/正面样本.md`
11. `02_书库/<书名>/materials/style_fingerprint.json`
12. `02_书库/<书名>/materials/narrative_momentum.json`
13. `02_书库/<书名>/materials/伏笔三模型规范.md`
14. `02_书库/<书名>/canon/人物声音硬约束_v3.md`
15. `02_书库/<书名>/outlines/01_大纲与规划/卷弧_第{vol}卷.md`
16. `02_书库/<书名>/canon/clock.md`
17. `02_书库/<书名>/dna/*-DNA.md`（写作五节：语言/结构/爽点/人物刻画/可注入规格已由 read_book_ctx 按需注入，照其句式语域写勿复制情节；〇量化基线与四考据是"要核对时才翻"的，按需查原文，不全本背——真实作家"写时才翻"）

岗位纪律文件：`01_引擎/roles/prompts/writer.md`

## 二、交付铁律

产出只写 chapters/第NN章.md；事实以口径表为准；完事跑 gate+positive

## 三、为什么回报

用户看不到你有没有真读文件。这份回报是他的验证手段——漏一个他立刻知道。
