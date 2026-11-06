---
name: article-writer
description: 使用 LLM 生成小说章节，基于故事圣经设定进行创作
trigger: 当用户说"写章节""创作""生成""续写""开始写作"时
---

# article-writer Skill

## 前置条件
- 确保 `00_核心设定/` 目录下已有设定文档
- 确保 `memory/` 目录下已有真相文件
- 确保 `novel_writing.article_writer` 和 `novel_writing.writing_workflow` 模块可用

## 执行步骤

### 第0步：写前校验（先检查待回收伏笔）

```python
from novel_writing.writing_workflow import pre_write_check

check = pre_write_check(
    chapter_num=3,
    mem_dir="memory",
    bible_dir="00_核心设定",
)
print(f"写前校验: {check['summary']}")
if check["due_foreshadows"]:
    for h in check["due_foreshadows"]:
        print(f"⚠️ 需回收伏笔: {h['text']} → {h['hidden_meaning']}")
```

### 第1步：确认创作参数
明确：
- **章节号**（chapter_num）：如 1, 2, 3...
- **章节标题**（title）：如"初入仙途"
- **故事背景文档**（可选）：从 `00_核心设定/` 中选择要参考的设定

### 第2步：调用 ArticleWriter 生成（带伏笔提醒）

```python
from novel_writing.article_writer import ArticleWriter

writer = ArticleWriter(
    title="你的小说标题",
    output_dir="02_正文",
    bible_dir="00_核心设定",
)

path = writer.generate_chapter(
    chapter_num=1,
    title="初入仙途",
    context={
        "genre": "修仙",
        "style": "传统",
        "bible_docs": ["00_世界观", "01_人物档案"],
        "mem_dir": "memory",  # 传入 mem_dir 以获取待回收伏笔提醒
    },
)
print(f"章节已保存至: {path}")
```

### 第3步：写完归档（更新真相文件）

```python
from novel_writing.writing_workflow import post_write_archive

with open(path, "r", encoding="utf-8") as f:
    content = f.read()

archive = post_write_archive(
    chapter_num=1,
    title="初入仙途",
    chapter_content=content,
    chapter_dir="02_正文",
    mem_dir="memory",
    # 如有新埋伏笔：
    hooks_planted=[{
        "id": "F004",
        "chapter_set": 1,
        "text": "你埋下的伏笔原文",
        "hidden_meaning": "隐藏含义",
        "recycle_chapter": 10,
        "condition": "回收条件",
        "status": "待回收",
    }],
)
```

### 第4步：续写现有章节

```python
path = writer.continue_chapter(
    chapter_num=1,
    context={"genre": "修仙", "style": "传统"},
)
```

### 第5步：完整工作流一键执行

```python
from novel_writing.writing_workflow import full_workflow

result = full_workflow(
    chapter_num=2,
    title="初遇师尊",
    genre="修仙",
    style="传统",
    bible_dir="00_核心设定",
    mem_dir="memory",
    chapter_dir="02_正文",
)
print(f"章节: {result['chapter_path']}")
print(f"归档: {result['archive']}")
```

## 文风锁定
- 已使用完整的文风锚定 System Prompt
- 身份：自传体武侠/修仙长篇专职作者
- 硬性规则：禁用AI句式、每段≤3句、删除多余"了"、替换"他很X"
- 技术规则：OOC预警、战力守恒、时间线一致、伏笔回收

## 输出格式
- 章节保存为 `02_正文/第XX章.md`
- 每章包含：标题、正文、生成时间戳
- 正文可直接粘贴到编辑器中继续编辑