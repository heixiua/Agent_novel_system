# 02 · 墨案_raw（一键开书运行证据）

## 运行参数

| 项 | 值 |
|---|---|
| 服务 | 本地 uvicorn `127.0.0.1:8792`，独立 DATA_DIR（`temp/20261208_对比测评/moan_data`），不碰用户真实库 |
| 模型 | `deepseek-v4.1-flash`（workbuddy 通道，与马良"深度探索者V4闪电版"对应） |
| 温度 | 0.8（writer 默认） |
| 任务 | book_bootstrap，`task_id` 见 `raw/task_id_v2.txt` |
| 结果 | **succeeded**，step=commit，progress=100 |
| 成稿 | 3028 字，`drafts/ch01_20261208_234202.json` |
| 质检 | check_pass=false；P1=3、P2=4；repair_rounds=2、expand_short=true |
| 模型参数 | workbuddy/deepseek-v4.1-flash，temp 0.8 |

## 原始证据文件（工作目录 `temp/20261208_对比测评/raw/`）

| 文件 | 内容 |
|---|---|
| `01_request_oneclick_v2.json` | 提交的一键开书请求（书名/题材/风格/字数/premise） |
| `02_response_oneclick_v2.json` | `/api/books/one-click` 响应（book_id、task_id、poll） |
| `03_task_polls_v2.json` | 任务全过程轮询（每步 status/step/progress/events） |
| `writer_prompts_full.json` | **11 次 writer 调用的完整 messages 原文**（含 model/temp） |
| `moan_trace/call_*.json` | 14 个原始探针文件（每次模型调用的 role/messages/model/temp/max_tokens） |
| `chapter_draft_prompt_raw.txt` | **第 1 章草稿 prompt 完整原文（3978 字）** |

## chapter_draft prompt 的 8 个 section（运行时实测）

```
一、章纲卡（本章必须照着写的指令）
二、上一章状态（衔接用）
三、出场人物声纹（每个角色说话的规矩，违反即串味）
四、文风指纹（要贴住的笔法）
五、本章要处理的伏笔
六、硬约束（口径表，违反即退） + 【已确认设定（人勾选入库…）】
七、作者补充要求
八、番茄投稿前必查（官方清单，违反即降档）
```

**世界观 / 总纲 / 卷纲 / 卷弧 / 风格范式与正面样本 / clock 六个原文块没有进 prompt** —— 详见 05 报告。

## 首稿 / 终稿说明

- **首稿**：`drafts/ch01_*.json` 的 `text`（自动修复前）
- **终稿**：任务 result 里 chapter 正文；因 check_pass=false，P1 未清，仍落 `chapters/第01章.md`（status=draft）
- **修复轮次**：`repair_history` / `expand_history` 在 drafts json 中，实测 2 轮 repair + 1 轮 expand（以 json 为准）
- 本次不人工润色，成稿原样进入 04 匿名对照

> 注：探针是测试专用（engine/api_client.py 里 `MOAN_TRACE_DIR` 门控），默认关闭，不改产品行为；密钥从未写入探针。
