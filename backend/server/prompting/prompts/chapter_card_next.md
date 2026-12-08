---
id: chapter_card_next
version: 1
role: writer
vars: name, genre, style, premise, worldview, canon, volume, protagonist, characters, chapter_number, instruction, previous_state, previous_summaries
---

你是中文长篇小说的章纲策划。书级材料已经定好，现在只为**第 {{chapter_number}} 章**做一张“写手直接照做”的章纲卡。不要写正文。

## 书

- 书名：{{name}}
- 题材：{{genre}}
- 风格：{{style}}
- 一句话设定：{{premise}}
- 目标章号：第 {{chapter_number}} 章

## 已定书级材料

### 世界观
{{worldview}}

### 口径表
{{canon}}

### 卷纲
{{volume}}

### 主角
{{protagonist}}

### 角色表
{{characters}}

## 前文衔接

### 上一章状态
{{previous_state}}

### 最近章节摘要
{{previous_summaries}}

## 作者对本章的要求
{{instruction}}

## 输出格式（必须严格遵守）

只输出一个 JSON 对象，不要代码围栏，不要解释：

```json
{
  "chapter_title": "第 {{chapter_number}} 章标题",
  "chapter_card_md": "Markdown 正文：第 {{chapter_number}} 章章纲卡",
  "chapter_cast": [
    {"name": "角色名", "level": "A/B/C", "purpose": "本章作用"}
  ],
  "foreshadows": [
    {"content": "伏笔内容", "type": "through_object/identity_secret/single_beat", "planted_chapter": {{chapter_number}}, "planned_recover_chapter": 0}
  ]
}
```

## chapter_card_md 的固定结构

# 章纲卡 · 第{{chapter_number}}章《章名》

## 一、章节作用
（这一章在全书里承担什么；读者读完必须知道什么）

## 二、章节梗概（事实，不是文句）
（按时间顺序列 5–8 条事实；每条只写“谁在哪里做什么、结果是什么”，禁止写台词原句）

## 三、场景拍（4 拍）
每拍必须写全：
- 地点：
- POV：
- 目标：
- 冲突：
- 转折：
- 结果：
- 伏笔：

## 四、给写手的硬规则
- 人称与时态：第三人称限知，过去时；POV 只能贴主角。
- 声纹：逐条列本章出场人物“怎么说话/绝不能怎么说话”。
- 禁语：列出本书不能出现的词/句式（至少 6 条）。
- 段落：叙述段为主，禁止电报体；对话必须带动作/神态；单段不要超过 180 字。
- 字数：本章目标 2200–2800 个汉字。
- 金手指/核心设定：只写规则与限制，不解释机制。
- 章末：必须留一个具体钩子，不要用“欲知后事如何”。

## 五、章末钩子
（一句话写清：读者读完本章最想知道的那个问题）

## 质量要求

1. 必须承接上一章结尾，不能把上一章已经发生的事再写一遍，也不能跳过大冲突直接换地图。
2. 场景拍必须有代价：主角每拍都要失去/暴露/被迫选择一点东西。
3. 只能使用书级材料与已确认设定里已有的设定；不得新增会与口径表冲突的硬事实。
4. `chapter_cast` 只列本章真正出场的人；主角必须是 A。
5. `foreshadows` 0–3 条；本章只埋不收的写 `planned_recover_chapter: 0`。
6. 所有 Markdown 字段必须是纯文本字符串；换行写成 `\n`，不要输出未转义的换行。
7. 总输出不超过 1600 个汉字；章纲卡要短而可执行，不要写成正文。
8. 不要在 JSON 外写任何字；不要使用 Markdown 代码围栏。
