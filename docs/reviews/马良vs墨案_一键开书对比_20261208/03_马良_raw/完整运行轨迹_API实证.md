# 马良开书会话 · 完整运行轨迹（API 实证）

> 来源：`GET /api/v2/agent/sessions/a60892c3-531e-47a1-8bdd-75b703d17036/history`
> 返回 **224KB / 267 个事件**，完整记录了「总纲设定人物」这一轮 agent 的所有动作。
> 这是本次测评拿到的**最底层证据**：agent 说了什么、做了什么、写了什么文件、花了多少 token。

---

## 一、会话基本信息

| 项 | 值 |
|---|---|
| session_id | `a60892c3-531e-47a1-8bdd-75b703d17036` |
| novel_id | `6b182737a332381e63483c71` |
| model | 深度探索者V4闪电版 |
| writer_model | （见 session.writer_model） |
| runs | `03f94853a7804c2cbf8d32bc7eee5d6e`（1 个 run） |
| created | 1796745737.73 |
| last_active | 1796746195.07 |

### ⚠️ 注入的 System Prompt 版本（`run.started.prompts` 字段原文）

```json
{
  "label": "prod",
  "pi": {
    "system/agent_prompt.md": {
      "label": "prod",
      "sha": "e42dcedff142",
      "src": "langfuse",
      "v": 32
    },
    "system/sandbox_manual.md": {
      "label": "prod",
      "sha": "ca779324d4ba",
      "src": "langfuse",
      "v": 11
    }
  },
  "skills": "e0f5f7c740c34fe8"
}
```

**关键结论**：
1. **马良的 system prompt 存在 Langfuse 云端**（`src: langfuse`），不是硬编码在代码里 —— 这让他们能不改代码就迭代 prompt。
2. `agent_prompt.md` 是 **v32**，`sandbox_manual.md` 是 **v11**，两者都有 sha 校验。
3. `skills` 有一个独立 hash `e0f5f7c740c34fe8` —— 技能包也是版本化注入的。

---

## 二、事件类型分布（267 个事件）

| 事件类型 | 数量 | 含义 |
|---|---|---|
| `message.started` | 26 | agent 开始输出一条消息 |
| `message.delta` | 31 | 流式输出的增量片段 |
| `message.completed` | 26 | 一条消息完成（含 usage/stop_reason） |
| `tool.preparing` | 28 | 准备调用工具 |
| `tool.started` | 28 | 工具调用开始（**含完整 input**） |
| `tool.input` | 15 | 工具输入增量 |
| `tool.output` | 20 | 工具输出 |
| `tool.completed` | 28 | 工具调用完成 |
| **`workspace.committed`** | **11** | **文件写入提交（含 commit sha + 变更清单）** |
| `credits.updated` | 26 | 每次调用的积分扣减 |
| `usage.updated` | 26 | 每次调用的 token 用量 |
| `run.started` / `run.completed` | 1 / 1 | 轮次开始与结束 |

---

## 三、11 次文件提交（commit 链）

agent 的每一次写盘都产生一个 commit，**这是"文件是怎么被写出来的"的直接证据**：

| # | commit sha | 触发命令（reason） | 写入内容 |
|---|---|---|---|
| 1 | `8eaf49f` | `mkdir -p 设定/世界观 设定/金手指 ...` | 世界观、西差房、青溪河埠、户房、青溪县衙、考成簿（6 个设定） |
| 2 | `ed2ccae` | `cat > 设定/概念与规则/钱粮征收与追比.md <<'EOF'` | 谁认这笔账、推人背账、钱粮征收与追比、串票、实征册（5 个设定） |
| 3 | `11e5a4f` | `cat > 角色/周砚.md <<'EOF'` | 7 个角色（周守拙、周砚、曹有粮、沈敬之…） |
| 4 | `2d2fb0a` | `cat > /tmp/fixrole.py <<'PY'` | **修复角色格式**（7 个角色全部 modified） |
| 5 | `9f7a575` | `sed -i -E 's/^- \\*(([^*]|\\*[^*])*)\\*\\*$/**\\1**/' 角色/*.md` | **用 sed 批量修 markdown 粗体语法**（7 个角色） |
| 6 | `6df77db` | `python3 - <<'PY'` | 再改角色（7 个） |
| 7 | `f96690c` | `write 总纲.md` | 总纲.md |
| 8 | `ad1bd29` | `write 总纲.md` | 总纲.md（二次） |
| 9 | `3325ea3` | `write 开书/04-文风卡.md` | 文风卡补第八节 |
| 10 | `b70fba3` | `python3 - <<'PY'` | 总纲 + 7 角色（**修年份矛盾**） |
| 11 | `acba089` | `python3 - <<'PY'` | 04-文风卡（人物口气样本） |

**从 commit 链能看出的工作方式**：
- 先 `mkdir -p` 建目录，再 `cat > 文件 <<'EOF'` 批量写
- **写完会用 `sed` / `python3` / `fixrole.py` 回头修格式**（说明它自己检查发现格式不对）
- 总纲写了两次（f96690c → ad1bd29）
- 最后一轮 `python3` 修改是**修年份矛盾**（对应评审提的年龄问题）

---

## 四、28 次工具调用（tool.started 全清单）

| seq | tool | 动作 |
|---|---|---|
| 18 | bash | `ls -R . \| head -60; echo ---; ls 开书`（先看目录结构） |
| 22 | read | 读 `开书/03-融合方案.md` |
| 40 | read | 读 `开书/01-立项.md` |
| 41 | read | 读 `开书/04-文风卡.md` |
| 62 | read | 读 `开书/02-对标.md` |
| 64 | bash | `cat 总纲.md; cat 章纲/_全局大纲.md; ls 设定/*; ls -a 角色`（检查现有文件） |
| **5418** | **bash** | **`mkdir -p` + 6 个 `cat > ... <<'EOF'`（世界观/西差房/河埠/户房/县衙/考成簿）** |
| **5581** | **bash** | **5 个 `cat > ... <<'EOF'`（主题/推人背账/钱粮追比/串票/实征册）** |
| **5636** | **bash** | **7 个角色的 `cat >`** |
| **5709** | **bash** | 修角色格式的脚本 |
| ... | ... | （共 28 次，前 6 次是读，后 22 次是写/改） |

**关键观察**：`seq` 从 64 直接跳到 5418 —— 说明中间有大量 agent 思考与生成，事件 seq 是全局递增的。

---

## 五、Token 用量实证（可直接对比墨案）

第一次调用的 `message.completed`：

```json
{
  "stop_reason": "toolUse",
  "usage": {
    "input_tokens": 8168,
    "output_tokens": 110,
    "cache_read_tokens": 11648,
    "cache_write_tokens": 0,
    "reasoning_tokens": 0,
    "total_tokens": 19926
  }
}
```

**这组数字的信息量极大**：

| 指标 | 值 | 说明 |
|---|---|---|
| `input_tokens` | 8168 | 本轮实际输入 |
| **`cache_read_tokens`** | **11648** | **命中缓存的输入 token**（比 input 还多！） |
| `output_tokens` | 110 | 本轮输出 |
| `total_tokens` | 19926 | 合计 |

**结论**：马良**大量使用 prompt caching** —— 缓存读取 11648 tokens，说明 system prompt + 已有上下文被高度复用。这是它能在长流程里控制成本的关键。

**对比墨案**：墨案的 `chapter_draft` prompt 3978 字（约 3000 tokens），一次调用全量重发，**没有缓存**。

---

## 六、agent 的完整行为模式（从 267 个事件还原）

```
1. run.started（记录 prompts 版本）
2. 读 4 份上游文件（03融合方案/01立项/04文风卡/02对标）  ← 先读完所有输入
3. bash 检查现有目录与总纲                        ← 确认状态
4. bash mkdir + 6 个 cat > 写世界观类设定           ← 批量写
5. bash 5 个 cat > 写规则类设定                    ← 批量写
6. bash 7 个 cat > 写角色                          ← 批量写
7. bash cat > /tmp/fixrole.py 修格式               ← 自查后修
8. bash sed -i 批量修正则                         ← 再修
9. bash python3 修角色                            ← 三修
10. write 总纲.md                                 ← 写总纲
11. write 总纲.md（二次）                          ← 改总纲
12. write 开书/04-文风卡.md                        ← 补第八节
13. python3 修年份矛盾                             ← 对应评审问题
14. python3 修文风卡                               ← 补人物口气样本
15. run.completed
```

**核心发现：它不是"一次生成"，而是「读全输入 → 批量写 → 自查 → 回头修」**。11 个 commit 里有 **5 个是"修"**（2d2fb0a、9f7a575、6df77db、b70fba3、acba089），占 45%。

---

## 七、这份证据解决了什么问题

| 问题 | 答案 |
|---|---|
| 马良的 system prompt 是什么 | **存在 Langfuse，`agent_prompt.md` v32 + `sandbox_manual.md` v11**，有 sha 校验 |
| agent 怎么产生文件 | **直接用 bash `cat > 文件 <<'EOF'` 写**，11 个 commit 可追溯 |
| agent 会不会自查 | **会**：写了 5 轮修改（格式/markdown/年份矛盾） |
| 注入的上下文有多大 | `input_tokens 8168 + cache_read 11648`（第一次调用） |
| 有没有 prompt 缓存 | **有，且大量使用**（cache_read 比 input 还多） |
| 文件最终版本在哪 | 每个 commit sha 都能精确定位（`8eaf49f`/`b70fba3` 等） |

---

## 八、待补

1. **26 条 `message.delta` 的正文**（agent 说的话原文）—— 需要另取
2. **各文件的最终版内容**（按最新 commit `acba089` 逐个取）
3. **其余 3 个 workflow 节点**（章节切分等）的 history —— 需要对应 session_id
