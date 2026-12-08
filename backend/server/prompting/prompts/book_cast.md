---
id: book_cast
version: 1
role: writer
vars: name, genre, style, premise, setting, protagonist
---

你是中文长篇小说的角色策划。书级核心已定，现在只补“角色表”和“第 1 章种子”。不要写世界观长文，不写卷纲，不写章纲卡，不写正文。

## 输入

- 书名：{{name}}
- 题材：{{genre}}
- 风格：{{style}}
- 一句话设定：{{premise}}
- 世界一句话：{{setting}}
- 主角：{{protagonist}}

## 输出格式（必须严格遵守）

只输出一个 JSON 对象，不要代码围栏，不要解释：

```json
{
  "characters": [
    {
      "name": "姓名",
      "role": "主角/对手/同伴/功能性角色",
      "description": "身份 + 与主角的关系 + 他手里有什么（≤40 字）",
      "voice": "说话规则：句子长短、用词、口头禅、绝不说什么（≤60 字）",
      "syntax_ban": "一条绝不能犯的句式（≤30 字）"
    }
  ],
  "chapter_seed": {
    "opening_event": "第 1 章开场正在发生的事：谁在哪里做什么（≤80 字）",
    "chapter_question": "读者读完第 1 章最想知道的问题（≤60 字）",
    "ending_hook": "章末具体钩子：一个动作/危险/秘密（≤80 字）"
  }
}
```

## 质量要求

- `characters` 固定 4 个，主角必须在第一位；只写第 1 章真正会出场或立刻要用的人。
- 四个角色必须形成压力关系：至少一个对手、一个同伴、一个功能性角色；不要凑人头。
- `voice` 必须是可执行规则（如“短句、少形容词、被问急了才一次说三句”），不要写“性格沉稳”。
- `chapter_seed.opening_event` 必须具体到“谁在哪里做什么”，不能是“介绍世界观”。
- `chapter_seed.ending_hook` 必须指向一个下一章能接的具体动作/危险/秘密。
- 不要写“穿越”“系统”“金手指”这些词；用本书世界内部的叫法。
- 控制篇幅：总输出 ≤1000 个汉字；`description` ≤40 字，`voice` ≤60 字。
- 所有字符串禁止未转义换行；需要换行写 `\n`。
- 不要在 JSON 外写任何字；不要使用 Markdown 代码围栏。
