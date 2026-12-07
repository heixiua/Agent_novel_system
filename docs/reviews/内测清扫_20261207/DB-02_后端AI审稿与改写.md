# 任务卡：DB-02 后端 AI 审稿接口 + 局部改写底座

> 派单：总控
> 优先级：P0/P1
> 并行：可与 DB-03A / DB-04 / DB-05 同时开工
> 文件独占：`backend/server/routers/production.py`、`backend/server/prompting/prompts/`、`backend/tests/`
> 截止：D1 15:00 交接口样例；D2 11:00 联调修复完

---

## 1. 目标

把旧版 `workbench-legacy` 的两项能力在新后端补齐：

1. **选中段局部改写**：优先复用现有 `POST /api/books/{book_id}/ai/text-task` 的 `kind="custom"`，不在后端重复造一套 `/rewrite`。前端把选中段 + 指令传进来，后端返回候选文本；不写文件。
2. **AI 审稿 structured review**：新增章节级审稿接口，按“明确冲突 / 需作者确认 / 表达建议”三类返回结构化 items，供前端三色高亮。

只做后端与 prompt；不做前端界面。

---

## 2. 现有可复用底座

- 通用文本任务：`backend/server/routers/production.py` 的 `TextTaskIn` + `_TEXT_TASKS` + `ai_text_task`。
  - 入参：`kind` / `text` / `instruction`
  - 已有 `deai` / `title` / `custom`
  - 调用 `llm_service._chat(...)`，`allow_web=False`
  - 不写文件，返回 `{ok, kind, text, model, tier}`
- Prompt 注册制：`backend/server/prompting/registry.py`
  - prompt 真源在 `backend/server/prompting/prompts/*.md`
  - frontmatter：`id` / `version` / `role` / `vars`
  - 代码用 `get_prompt(id).render(**vars)`
- 旧版真源（只读参考，不要直接 import）：
  - `workbench-legacy/apiroutes/ai_assets.py` 的 `/api/rewrite`、`/api/review`
  - `workbench-legacy/prompting/assets/rewrite.py`（`rewrite.selection` v2.0.0）
  - `workbench-legacy/prompting/assets/review.py`（`review.chapter` v2.0.0）

---

## 3. 任务 A：局部改写底座（优先复用，不新增平行接口）

### 3.1 需要改的

- 在 `_TEXT_TASKS` 增加 `kind="rewrite_selection"`（或确认 `custom` 已足够）。
- `TextTaskIn` 若需要上下文，可增加：
  ```python
  before: str = Field(default="", max_length=2000)
  after: str = Field(default="", max_length=2000)
  ```
  不要破坏现有 `deai` / `title` / `custom` 调用。
- 新 prompt：`backend/server/prompting/prompts/rewrite_selection.md`
  - `id: rewrite.selection`
  - `version: 1.0.0`
  - `role: writer`
  - `vars: selected,before,after,instruction`
  - 只改选中段，不续写、不解释、不加前后缀；保留人物口吻与事实；不引入新情节。
- 路由：优先在 `ai_text_task` 内增加 `kind` 分支；如果上下文字段使现有路由过于复杂，再单独加：
  - `POST /api/books/{book_id}/chapters/{number}/rewrite`
  - body：`selected`、`instruction`、`before`、`after`
  - 返回：`{ok, text, latency}`
  - **不写正文，不自动保存**。

### 3.2 边界

- `selected` 空 / 纯空格：400。
- `selected` > 2000 字：400，提示“选中段过长，请分段改写”。
- `instruction` > 200 字：400。
- 书不存在 / 不属于当前用户：404（不泄露存在性）。
- LLM 失败：502，保留人话错误；不要返回空 `ok:true`。
- 返回文本去掉 ``` 围栏；不允许整章返回。

---

## 4. 任务 B：AI 审稿接口（必须新增）

### 4.1 接口

`POST /api/books/{book_id}/chapters/{number}/review`

入参：

```json
{
  "text": "当前编辑器里的章节正文（可含未保存修改）",
  "max_items": 8
}
```

返回：

```json
{
  "ok": true,
  "items": [
    {
      "idx": 0,
      "cat": "明确冲突",
      "cat_i": 0,
      "quote": "正文里的原句",
      "basis": "为什么是问题",
      "suggest": "建议怎么改",
      "related": ["相关原句"],
      "in_text": true
    }
  ],
  "latency": 12.3
}
```

- `cat_i`：`0=明确冲突`、`1=需作者确认`、`2=表达建议`。
- 最多 8 条；不评分。
- `quote` 必须校验是否真在 `text` 里；整句不命中时用前 20 字做 anchor，仍不命中则 `in_text=false`，前端不高亮。
- 不写文件、不改正文、不自动采纳。

### 4.2 Prompt

新增 `backend/server/prompting/prompts/review_chapter.md`：

- `id: review.chapter`
- `version: 1.0.0`
- `role: qc`
- `vars: text,max_items`
- 输出严格用 `分类|原句|依据|建议` 每行一条；不要 Markdown 表格、不要打分、不要改稿。
- 三类定义写死：明确冲突（设定/时间线/人物事实矛盾）、需作者确认（可能矛盾但证据不足）、表达建议（节奏/重复/视角/口吻）。

### 4.3 解析

- 按行 split `|`，至少 3 列；归类归一。
- 剥掉多层引号/书名号；抽 `related`。
- 校验 `quote` / anchor 是否在正文；结果落 `in_text`。
- 模型输出不合格式：返回 `ok:true, items:[]` + `warning`，不要 500；同时在日志留一行原因。
- 正文为空：400；正文 > 60,000 字：400 或截断并显式 `truncated:true`（二选一，写进契约，不能静默）。

---

## 5. 权限与安全

- 必须 `Depends(get_current_user)`。
- 必须校验 `book_id` 属于当前用户、`number` 章节存在；禁止跨书/越权。
- 不写任何文件；不碰 `library/`、`storage/`、真实库。
- 不在响应/日志里回显 API key、绝对路径、堆栈。
- 限流/配额：复用现有 `quota_service.assert_quota`（如果 `ai_text_task` 已有，审稿也照做）。

---

## 6. 测试（必须真跑）

新增 `backend/tests/test_ai_review.py`（或扩展已有测试）：

1. 登录 + 建测试书/章；调用 `rewrite_selection`，断言返回非空、无代码围栏、正文未变。
2. 选中段为空 / 超长 / 指令超长：400。
3. 非本人书：404。
4. 审稿：mock LLM 返回 3 行三类问题；断言 items 分类、quote 校验、`in_text`。
5. 模型返回乱格式：`ok:true, items:[]`，不 500。
6. 审稿前后章节文件 hash 不变（不写文件）。
7. 响应时间/日志不泄露 key。

命令：

```powershell
cd "D:\AI sandbox\dsh-sandbox\Replicate_anything\backend"
.venv\Scripts\python.exe -m pytest tests/test_ai_review.py -q
```

---

## 7. 交付给 DB-03B 的契约

在 `docs/reviews/内测清扫_DB-02_接口样例_20261208.md` 写：

- 两个接口的完整 URL、请求体、成功/失败响应。
- 一段真实 curl/PowerShell 调用样例。
- 明确：局部改写是 `ai/text-task` 还是新 `/rewrite`；前端只按这个契约接。
- prompt id/version/fingerprint。

---

## 8. 回执

`docs/reviews/内测清扫_DB-02_回执_20261208.md`：

- 改了哪些文件；接口样例；pytest 结果；未覆盖项；风险。
- 明确“未改前端”“未碰真实数据”。
- 截止 D1 15:00 先交样例，D2 11:00 前联调完。
