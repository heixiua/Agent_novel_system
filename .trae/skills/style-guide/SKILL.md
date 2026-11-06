---
name: style-guide
description: 基于文采标准对小说内容进行风格润色
trigger: 当用户说"润色""修改风格""优化文笔""文采"时
---

# style-guide Skill

## 前置条件
- `00_核心设定/06_文采标准.md` 定义了润色规则
- `00_核心设定/05_风格指南.md` 定义了禁用词和偏好

## 执行步骤

### 第1步：读取文采标准

```python
from novel_writing.story_bible import StoryBible

bible = StoryBible("00_核心设定")
standards = bible.load("06_文采标准")
style_guide = bible.load("05_风格指南")
```

### 第2步：运行质量检查发现需改进处

```python
from novel_writing.quality_checker import QualityChecker

qc = QualityChecker(bible_dir="00_核心设定")
text = open("02_正文/第01章.md", "r", encoding="utf-8").read()
result = qc.check_quality_rules(text)
print(f"当前得分: {result['score']}/100")
```

### 第3步：调用 LLM 润色

```python
from novel_writing.llm_client import chat_with_system

polish_prompt = f"""请基于以下标准润色文本：

## 文采标准
{standards}

## 风格指南
{style_guide}

## 需润色的文本
{text}

## 润色要求
1. 删除所有不必要的'了'字
2. 将'他很X'句式替换为动作或环境描写
3. 每段最多3句话
4. 增加至少1处比喻、拟人或通感修辞
5. 把直接心理描写改为行为暗示
6. 使用"展示而非叙述"原则改写

请输出润色后的全文："""

polished = chat_with_system(
    system_prompt="你是一名专业的文学编辑，擅长小说润色。",
    user_message=polish_prompt,
    temperature=0.5,
    max_tokens=4096,
)
```

## 文风锚定
- 身份：自传体武侠/修仙长篇专职作者
- 硬性规则：禁用AI句式、每段≤3句、删除多余"了"、替换"他很X"
- 技术规则：人物OOC预警、战力守恒、时间线一致

## 输出格式
- 润色后的完整文本
- 可替换原文件或另存为新版本

## 使用示例
```
用户：润色第一章的文笔
Agent：读取文采标准，调用 LLM 润色段落，输出修改建议
```