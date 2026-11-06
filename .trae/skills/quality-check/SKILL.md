---
name: quality-check
description: 对小说正文执行质量检查（文采、伏笔、逻辑、AI审计）
trigger: 当用户说"检查""质量""审核""校验""审阅"时
---

# quality-check Skill

## 前置条件
- 需要检查的章节文件位于 `02_正文/` 目录下
- `00_核心设定/` 用于 AI 逻辑审计
- `memory/` 用于伏笔追踪

## 执行步骤

### 第1步：执行文采规则检查

```python
from novel_writing.quality_checker import QualityChecker

qc = QualityChecker(bible_dir="00_核心设定", mem_dir="memory")
text = open("02_正文/第01章.md", "r", encoding="utf-8").read()
result = qc.check_quality_rules(text)

print(f"文采得分: {result['score']}/100")
for issue in result["issues"]:
    print(f"- [{issue['severity']}] {issue['message']}（{issue['count']}处）")
```

### 第2步：检查伏笔回收状态

```python
foreshadow_result = qc.check_foreshadowing()
print(f"伏笔总数: {foreshadow_result['total']}")
print(f"待回收: {foreshadow_result['pending']}")
print(f"已回收: {foreshadow_result['completed']}")

# 检查到期未回收的伏笔
due = qc.check_due_foreshadows(current_chapter=10, mem_dir="memory")
if due:
    for h in due:
        print(f"⚠️ 到期未回收: {h['text']}（预设第{h['recycle_chapter']}章）")
```

### 第3步：AI 逻辑审计

```python
# 调用 LLM 进行逻辑审计（人物OOC/战力崩坏/时间线矛盾/因果不通）
audit_result = qc.ai_audit_chapter(text, bible_dir="00_核心设定")
print(f"AI 审计摘要: {audit_result['summary']}")
for issue in audit_result.get("issues", []):
    print(f"- [{issue['severity']}][{issue['dimension']}] {issue['detail']}")
    if issue.get('suggestion'):
        print(f"  建议: {issue['suggestion']}")
```

### 第4步：检查语气重复

```python
tone_result = qc.check_tone(text)
if tone_result["has_repetition"]:
    print(f"检测到重复短语: {tone_result['repetitive_phrases']}")
```

## 输出格式
- 文采评分（0-100分）
- 问题列表（按严重程度排序）
- 伏笔回收状态统计
- 到期未回收伏笔警告
- AI 逻辑审计结果（含OOC/战力/时间线/因果问题）

## 使用示例
```
用户：检查第一章的质量
Agent：运行 QualityChecker，输出评分、问题清单和 AI 审计结果
```