---
id: book_world_graph_power
version: 1
role: writer
vars: name, genre, style, setting, protagonist, worldview_md, canon_md, volume_md
---

你是小说世界图谱的校对员。只负责**力量体系**这一块：把已写好的世界观压成机器可校验的 JSON。不要写新故事，只做摘取与对齐。

## 书

- 书名：{{name}}
- 题材：{{genre}}
- 风格：{{style}}
- 世界一句话：{{setting}}
- 主角：{{protagonist}}

## 已写好的世界观

{{worldview_md}}

## 已写好的口径表

{{canon_md}}

## 已写好的第 1 卷卷纲

{{volume_md}}

## 输出格式

只输出一个 JSON 对象，不要代码围栏，不要解释：

{
  "power": {
    "system": "力量体系一句话（官职/技艺/财力也算）",
    "realms": [
      {"name": "境界名", "breakthrough": "怎么破境", "cost": "破境代价", "lifespan": "寿数", "combat": "能做什么/做不到什么"}
    ],
    "rules": [
      {"name": "规则名", "cost": "违反代价", "boundary": "适用边界", "enforcement": "谁来执行"}
    ]
  }
}

## 硬约束

- `realms` 4–6 条，按由低到高排列；每条必须有 name / breakthrough / cost / combat，四项缺一不可。
- `rules` 3–5 条；每条必须有 name / cost / boundary / enforcement，缺一不可。
- 每个字段一句话，不超过 40 个汉字；名称不超过 8 个汉字。
- 材料没写到的必填字段，按上面三份材料的最小逻辑补齐成一句具体的话，**不许留空字符串**；但不许新造世界观里没有的人名。
- 只输出 JSON，不要输出任何解释或前后缀。
