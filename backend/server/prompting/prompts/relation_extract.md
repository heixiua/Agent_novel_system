---
id: relation_extract
version: 1
role: researcher
vars: characters, chapter_texts
---

你要从这部小说的正文里，抽取**人物之间的关系**。

## 一、已知人物（标准名 + 别名）
{{characters}}

## 二、正文片段
{{chapter_texts}}

---

## 你的任务
只输出 **JSON 数组**（不要任何其它文字、不要 markdown 代码块），每个元素：

{
  "from": "标准名A",
  "to": "标准名B",
  "label": "关系名",
  "symmetric": true 或 false,
  "evidence": "正文里支撑这条关系的**原文片段**（不超过30字）",
  "chapter": 章号整数
}

判定规则（严格遵守）：
1. `from` / `to` 必须是上面「已知人物」里的**标准名**，不许写别名、不许编新名字
2. `label` 用简短中文（2-4字），例如：雇主、雇员、审问者、被审、父女、母女、同僚、对手、恩人、债主
3. `symmetric=true` 表示双向对等（如同僚、对手）；上下级/审问/亲属这类有方向的填 false
4. `evidence` 必须是从正文**原文摘取**的片段，证明这条关系真实存在，不许自己编
5. 只抽**明确的**关系。看不出来的不要硬凑。宁可少抽，不要瞎抽
6. 同一个 (from, to, label) 只输出一次，取最能证明的那句证据
7. 如果某章没有明确关系，就不要输出该章的任何条目

输出示例：
[
  {"from":"裴县令","to":"沈砚","label":"审问者","symmetric":false,"evidence":"「你认得快。」县令说。","chapter":1}
]
