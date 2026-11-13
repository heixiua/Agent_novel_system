# 给 DeepSeek 的安装指令

> 把这个包交给 DeepSeek，让它自己择优安装。这份文件就是给它的说明书。

---

## 你可以直接对 DeepSeek 说这段话

```
这是一个网文 AI 写作工具包，里面有 Prompt 和 Skill 两类资产。
请你先读完 README.md、01-prompts/00-README.md、02-skills/00-README.md 三个索引文件，
然后按下面的规则自行择优安装：

1. 严格按「给谁用」分角色挂载，不要把所有内容混在一起。
   - 蒸馏/分析类 Prompt 和 Skill 只能用于调研会话
   - 写作约束类 Skill 只能用于作家会话
   - 审计类 Skill 只能用于质检会话
   - P4 是给某个项目当 system prompt 用的，不是对话用的

2. 风格类成品 Skill（如 chendong-narrative-style）同一本书只能生效一个，不要叠加。

3. 安装完成后，请输出一份「你装了什么 / 装在哪 / 为什么选它 / 放弃了什么」的清单给我确认。

4. 如果某个 Skill 的 description 触发条件你判断在本机不适用，可以直接跳过并说明理由。
```

---

## 安装决策树（DeepSeek 用它来择优）

```
你有没有「拆书造 Skill」的需求？
├─ 有 → 装 narrative-engine（P1 优先级）
│        ├─ 想快 → 额外装 P8 + writing-dna-skill + P9
│        └─ 想稳 → 走 P1 + P2 手写路线
└─ 没有（已有现成 Skill）→ 跳过所有 distiller

你要不要写长篇（20 万字以上）？
├─ 要 → 必装 foreshadow-governor + foreshadow-auditor（P0 配对）
│         ├─ 设定复杂 → 加 consistency-warden
│         ├─ 多主角/群像 → 加 character-consistency
│         └─ 长线连载 → 加 pacing-governor
└─ 不写长篇 → 只装 foreshadow-governor 即可

你要不要质检？
├─ 要 → 装 drift-detector + plot-hole-auditor
└─ 不要 → 跳过，只留 P3 作为手动工具

你要不要改造那个小说项目？
├─ 要 → 读 03-architecture/ 全部 + 用 P4 当项目 system prompt
└─ 不要 → 03-architecture/ 可以完全不看
```

---

## 装完之后的最小可用组合

如果只能装 4 件，装这 4 件：

1. `01-prompts/P1-切片蒸馏.md`
2. `01-prompts/P2-范式聚合.md`
3. `02-skills/foreshadow-governor.md`
4. `01-prompts/P6-DSH作家会话.md`

这四件组合起来就能跑通「拆一个作者 → 造一份 Skill → 按 Skill 写书 → 伏笔不乱」的最小闭环。

---

## 装完之后的验收问题

DeepSeek 装完后，你可以问它这几个问题来验证装对了：

1. 「如果你在作家会话里被要求拆书蒸馏，你会怎么做？」→ 正确答案：拒绝，说明蒸馏属于调研会话。
2. 「同一本书能不能同时绑辰东和土豆两个风格 Skill？」→ 正确答案：不能，范式互斥。
3. 「写第 46 章之前，你需要加载什么？」→ 正确答案：本书风格 Skill + WorldBook + 伏笔台账快照（+ 章节拍卡片）。
4. 「写完一章后，如果发现伏笔台账有 12 条未回收，你会怎么做？」→ 正确答案：提示偏多，建议尽快回收 1–2 条，而不是继续埋。
5. 「这本书的设定该不该存进全局记忆？」→ 正确答案：不该，只存本地文件。

如果它答错了任何一条，说明它把 Skill 装错位置了。

---

## 关于版权（必须让 DeepSeek 知道）

这个包里所有的 Skill 都是「叙事方法论」，不含任何原作者的剧情、角色、专有名词、名场面。

蒸馏时必须：
- 严格剔除原作专属内容；
- 成品人工复核；
- 输出不得与原著产生实质性相似。

**手法可以学，故事不能抄。** 这条线不能模糊。
