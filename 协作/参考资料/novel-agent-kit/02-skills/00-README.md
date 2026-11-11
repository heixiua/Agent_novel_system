# 02-skills — Skill 索引与挂载说明

> **核心原则：Skill 分三类，加载位置不同。装错位置 = 写作会话开始做分析，或者蒸馏会话开始编故事。**
> 每个 Skill 文件头部都有 YAML frontmatter（`name` / `description`），可直接被支持 Skill 规范的 Harness 识别、自动路由。

---

## 一、三类 Skill 与挂载位置

| 类别 | 作用 | 加载到 | 是否可绑定到单本书 | 举例 |
|---|---|---|---|---|
| **A. 蒸馏器** | 把文本拆成手法规则 | **只用**在调研会话 | ❌ 不可，属于工具 | narrative-engine / archetype-beat / lexical-voice |
| **B. 作家约束** | 约束正文怎么写 | 作家会话 | ✅ 可，一书可绑多个（但风格类互斥） | foreshadow-governor / pacing-governor / consistency-warden / character-consistency |
| **C. 质检器** | 事后审查 | 质检会话 | ✅ 可，只读 | drift-detector / plot-hole-auditor / foreshadow-auditor |

---

## 二、完整清单

| 文件 | 类别 | 加载到哪个会话 | 绑书 | 优先级 | 一句话用途 |
|---|---|---|---|---|---|
| `narrative-engine.md` | A 蒸馏器 | 调研会话 | ❌ | P1 | 拆叙事引擎六组件：信息披露、冲突生成、悬念链、情绪杠杆、视角控制、节奏时钟 |
| `archetype-beat.md` | A 蒸馏器 | 调研会话 | ❌ | P2 | 拆节拍配方与人物原型（适合节奏工整的流水线文） |
| `lexical-voice.md` | A 蒸馏器 | 调研会话 | ❌ | P2 | 只拆语言层：句式、用词、比喻体系、对话范式 |
| `foreshadow-governor.md` | B 作家约束 | 作家会话 | ✅ | **P0** | 伏笔总督：埋点规则、回收冷却、禁止提前爆底、回收必带新钩 |
| `pacing-governor.md` | B 作家约束 | 作家会话 | ✅ | P2 | 节奏总督：锁住连续压抑上限、连续爽点上限、大高潮间隔 |
| `consistency-warden.md` | B 作家约束 | 作家会话 | ✅ | P2 | 设定守御：战力、地理、种族、物品规则不写崩 |
| `character-consistency.md` | B 作家约束 | 作家会话 | ✅ | P2 | 角色总督：行为逻辑、口吻、执念、软肋，防 OOC |
| `drift-detector.md` | C 质检 | 质检会话 | ✅只读 | P1 | 风格漂移检测：钩子位置、伏笔模式、语言声纹是否跑偏 |
| `plot-hole-auditor.md` | C 质检 | 质检会话 | ✅只读 | P1 | 剧情漏洞：时序、因果、动机、战力矛盾 |
| `foreshadow-auditor.md` | C 质检 | 质检会话 | ✅只读 | **P0** | 伏笔对账：漏回收、过早回收、回收无新钩、死伏笔堆积 |
| `outline-splitter.md` | 辅助 | 作家会话或独立 | ✅ | P2 | 把一卷大纲拆成分章节拍卡片（不写正文） |
| `chendong-narrative-style.md` | 成品范例 | 作家会话 | ✅ | 示例 | 辰东叙事范式的完整成品，作为其他作者范式的格式样板 |

---

## 三、安装后如何做「择优」

如果 Harness 支持按 description 自动路由，frontmatter 里的 description 已经写清触发条件，直接全装即可，它会自己选。

如果只能手工启用，按这个规则：

```
调研会话  → 启用 narrative-engine（默认）
              ├ 需要语言层细节时额外启用 lexical-voice
              └ 作者节奏特别工整时额外启用 archetype-beat

作家会话  → 必须启用 foreshadow-governor
              ├ 长篇 20 万字以上 → 加 pacing-governor
              ├ 设定复杂的玄幻/修仙 → 加 consistency-warden
              ├ 多主角/群像 → 加 character-consistency
              └ 再加载 1 份「成品风格 Skill」（如 chendong-narrative-style）

质检会话  → foreshadow-auditor（必开）+ drift-detector + plot-hole-auditor
```

---

## 四、风格类 Skill 的互斥规则（重要）

- **蒸馏器（A 类）**：可以多个同时启用，它们互相补充（叙事引擎 + 语言声纹 + 节拍）。
- **作家约束（B 类）**：可以多个同时启用，因为它们管的是不同维度（伏笔 / 节奏 / 设定 / 角色）。
- **成品风格 Skill**（如辰东、土豆）：**同一本书只能生效一个**。辰东（大量留白、碎片悬念、低爽点密度）与番茄（主线笔直、信息透明、爽点干净）底层逻辑冲突，同时加载会导致叙事节奏自相矛盾。

---

## 五、成品风格 Skill 的标准结构（造新作者时照抄这个骨架）

```
---
name: <author>-narrative-style
description: 当需要以 <作者> 的叙事工程范式写作/校验时使用。仅含叙事手法，不含任何原作剧情与专有设定。
---

## 一、总纲｜底层叙事逻辑（一句话核心 + 明线/暗线结构）
## 二、节奏总规则（周期划分、情绪曲线、冲突密度）
## 三、钩子 / 开篇 / 场景引入规则
## 四、伏笔 & 悬念系统（分类、埋笔方式、回收规则、悬念接力）
## 五、人物塑造规则（主角 / 反派 / 配角 / 路人）
## 六、叙事语言、视角、描写配比
## 七、边界约束与反模式（禁止怎么写）
## 八、调用示例（全新虚构片段，与原著无关）
## 九、校验规则（供质检会话使用）
## 十、可调参数（悬念密度、悲凉权重、回收跨度、揭秘克制度、打斗频率）
```

`chendong-narrative-style.md` 就是按这个骨架写满的完整样例，可直接当模板改。

---

## 六、禁止事项

- ❌ 把 A 类蒸馏器加载进作家会话（模型会开始输出分析报告而不是正文）
- ❌ 把 C 类质检器加载进作家会话（模型会一边写一边自我挑刺，输出变得畏缩）
- ❌ 同一本书加载两个成品风格 Skill
- ❌ 把成品风格 Skill 里的「调用示例」当成剧情素材直接拿去用（那只是格式演示）
