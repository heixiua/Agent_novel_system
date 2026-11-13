# 附录 C · DSH 平台踩坑铁律

> 这一份是**平台层**的，与小说业务无关，但接手团队只要动插件 / 装插件 / 调 Host 服务就会踩。
> 全部来自全局长期记忆与实测，每条都标了「曾经的症状」方便反查。
> **铁律优先级高于直觉**：这些结论有的推翻过更早的结论（例：「文件锁」已被证伪）。

---

## C.1 装 / 更新任何 DSH 插件的正确流程（铁律）

```
1. 完全退出 DSH —— 必须是全部 6 个 DeepSeek Harness.exe 进程，
   不是关窗口、不是最小化。任务管理器确认进程数归零。
2. 备份 profile 的 cordis.patch.yml
3. cd 到 profile 目录，跑 pnpm add <pkg>@<exact-ver>
4. 校验：目标目录文件数 > 0、package.json 齐全、lib/ 与 locale/ 齐全
5. 立刻检查 pnpm-workspace.yaml 的 allowBuilds
   有没有 "set this to true or false" 占位符 → 有就改成 true/false
6. 跑一次 pnpm install 验证
7. 再启动 DSH
```

**为什么第 1 步不能省**：DSH 运行时持有文件句柄，`pnpm add` 会重写整棵 `node_modules` 树。
**为什么第 5 步不能省**：占位符不处理，会破坏用户**后续安装所有插件**的能力，而且症状出现在别人装插件时，极难归因。

**绝对禁止**：
- ❌ `Copy-Item` 进 `node_modules` 来「安装」插件 —— 会破坏 `.modules.yaml` 状态，曾连带毁掉 `dsh-llm-fallbacks`
- ❌ 把 HMR watcher 的 root 指向 `node_modules` 内的任何路径（见 C.3）

**Live 副本同步**（这个是允许的，与「安装」不同）：
```
目标：D:\AI agent cache\dsh\profiles\desktop\node_modules\dsh-novel-studio
文件：client.js / lib/service.js / lib/novel-tools.js / index.js /
      cordis.patch.yml / check-game-render.mjs
方式：Copy-Item 覆盖 + 双端 MD5 校验
```
Python 脚本从 workspace 直接读，不需要同步。

---

## C.2 安装冲突真正根因（旧结论已证伪）

| | 结论 | 状态 |
|---|---|---|
| 旧 | 「运行中文件锁」 | ❌ **已证伪** |
| 新 | profile `cordis.patch.yml` 曾把 HMR watcher 的 root 指向 `node_modules/@heixui/dsh-session-suite`（全局唯一指向 node_modules 的 watcher）。它递归持有目录句柄，且是 **profile 配置、DSH 每次启动自动恢复**，所以重启无效。`pnpm` 装任何插件都重写整棵树，碰到被 watch 的目录即 `ERR_PNPM_EPERM` | ✅ 实测 |

**中断不回滚的后果**（曾发生）：
我们插件被清空只剩删不掉的 `lib`；新包文件在磁盘上，但 `package.json` / `bundles` / `patch` / `lockfile` / `.modules.yaml` **四处全没写** —— 这是「从未注册」，不是「崩了」。

**修法**：
```
hmr.disabled: true
→ 完全退出 DSH
→ 删坏目录
→ pnpm add 重装
→ 绝不再把 HMR root 指向 node_modules 内路径
```
代价：Host 半改代码需重启才生效（见主文档 §2.5）。

**无重启修复**（插件已坏但不想退 DSH 时）：
把 `dsh-session-suite_tmp_<pid>_<n>` 完整残留目录（先 SHA256 比对 workspace 源码 + `node --check` 全部 js）改名归位，再 `plugin_manager set_bundle @heixui/dsh-session-suite disabled→enabled` 触发重挂，两次应返回 `application:applied`。旧空壳保留可回滚。

---

## C.3 HMR 与 cordis.patch.yml

- HMR watcher 的 root **绝不能**指向 `node_modules` 目录（C.2 的根因）
- `cordis.patch.yml` 是 **profile 配置，DSH 每次启动自动恢复** —— 所以「改了没用就重启」这条路对它是无效的，必须改配置文件本身
- `d36b2d2` 事故：`novelRoot` 硬编码旧路径，改 workspace 源码怎么重启都不生效
- 当前有效值见主文档 §2.4

---

## C.4 报错序列的因果顺序（别查错方向）

```
duplicate factory registration
  → web boot entry did not activate
    → import failed
```

**最后一条 `import failed` 是结果，不是原因。**
别去查 Host 导入（Host 单独 import 总是正常的），要往回查「是不是同一个 factory 注册了两次」。

---

## C.5 调 Host 服务的契约坑（必先 cordis_inspect）

> **调 Host 服务前必须 `cordis_inspect` 核对方法名与参数，别凭记忆写。**

反复踩过的具体点：

| 服务/方法 | 坑 |
|---|---|
| `sessionController` | **没有 `inspect`**，只有 `events(request, signal)` |
| `events()` | `signal` **必传**，否则 `throwIfAborted` 崩 |
| `events()` 的 cursor | 是**日志末尾**不是页边界；翻页要用本页**最旧 seq** 作 `beforeSeq` |
| `events()` 分页 | 需传 `maxMessages`，默认仅 50 |
| 可选链 `?.` | 会让「方法不存在」**静默变成空数据**，比报错更难查 |

> 通用教训：**静默的空数据比异常更危险**（与附录 B 形态 1 同源）。

---

## C.6 dsh-infinite-canvas@0.20.1 的 media-studio 预设 bug

**症状**：本机 DSH `0.2.2-rc.1` 报「加载失败：`tool-subagent-list-agents ... never started`」。
**根因**：`cordis.patch.yml:160-161` 多插了一行指向不存在的 `./list-agents` 子路径（`list_agents` 主模块本已注册）。
**修法**：删掉那两行即可。与小说工坊无关，但同一台机器上装过，记录以防再次出现。

---

## C.7 本机环境事实

| 项 | 值 |
|---|---|
| DSH 版本 | `0.2.2-rc.1` |
| DSH 实现 checkout | `D:\AI app\DSH\resources\app\dsh\` |
| 日常 profile | `desktop`（另有 `web`） |
| 上次 Web GUI | `http://127.0.0.1:55133` |
| 系统 Node | `v26.13.0` |
| DSH 内置 Node | `v24.21.0` |
| 本机 BGE 模型 | `D:\AI agent cache\dsh\models\bge-base-zh-v1.5`（base 版） |
| 旧 `memory_api.py` 硬编码 | `bge-small-zh-v1.5` 路径（该文件已删，仅作环境记录） |
| GitHub DNS 污染事故 | 2026-11-07 `github.com` 被污染到 `20.205.243.166`（`api.github.com` 正常），`git push` 超时。修法：hosts 钉 `github.com` / `api.github.com` → `140.82.112.3`；原 hosts 备份在 `D:\AI sandbox\dsh-sandbox\Agent_novel_system\_hosts.bak` |
| 经典 5 会话 ID | 打磨 `session-06a5a60b-9ce8-4b1b-8be7-c1d282e620f0`<br>质检 `session-7efd5bee-b70a-4412-a3bf-187c53acb554`<br>作家 `session-4fd8c7ca-7884-497c-966c-01d637151563`<br>调研 `session-798194a9-8caf-40e8-846d-91ce0deae910`<br>调优 `session-6021491c-b7a4-4e72-be25-ff85a4f60be4` |
| DS Bot 状态文件 | `D:\AI agent cache\dsh\bot\state.json` 与 `C:\Users\Administrator\.dsh\bot\state.json` 两处（见附录 A.4） |

**调度策略**（全局记忆 `mem_3e3cb432db14`）：代码任务优先消耗 WorkBuddy 积分（16 个模型含 DeepSeek-V4.1-Flash 一百万上下文），Trae CN 已登录可作备用；仅在核心推理时才用贵的模型。

---

## C.8 与本项目相关的「不要做」

| 不要 | 原因 |
|---|---|
| 不要主动 `git commit` / `git push` | House Rule：除非用户明确要求。当前 `main` 领先 `origin/main` 11 个提交，**用户没让 push 就别推** |
| 不要提交 `codex_api_config.yaml` | 含密钥，`.gitignore` 已挡 |
| 不要提交 `内容/书库/` | `.gitignore` L28 已忽略；磁盘文件是唯一权威源 |
| 不要把书的内容写进全局记忆 | 见主文档 §4.4 |
| 不要在书库出现第 2 本时删掉 `active_book.json` | `book_context.active_book()` 会抛 `RuntimeError`；`safe_active_book()` 有兜底但别依赖 |
| 不要操作 DSH 窗口 / Computer Use | 除非用户明确要求 |

---

## C.9 用户协作偏好（接手团队的行为准则）

来自工作区/全局记忆，跨会话稳定生效：

1. **交付物默认中文**（`rule_d9b6e1f0f8af`）
2. **优先向成熟开源项目取经**，反对自己死磕（`sum_67b773ecc289`）；点名 Awesome-Novel-Agent、StoryMemory Studio
3. **AI 要主动落盘记忆**，不等用户说「记住」——每轮自行判断新偏好、已确认事实、踩坑、决策结论并写入（`mem_d6ff7658eddb`）
4. **要实测，不要断言**：用户反复要求「看实际文件/命令输出」，拒绝「已做完」但重复还在、拒绝「换个地方继续保留」当清理
5. **要精确数值**：字数、px、行号、版本号要对得上
6. **说「看看/盘一下/先确认，别着急改」= 只验证**；说「改/修/做/落实」= 执行；说「算了」= 停
7. **不主动问授权/范围**，缺细节填 `[占位符]` 继续
8. 记忆标签规范：小写、去重、按语义分层；`dsh` 与 `DSH` 合并；系统内部状态不进用户可见标签

---

> **一句话**：DSH 这一层的所有坑，几乎都源于「配置会自动恢复」「静默失败」「状态分两处」。
> 遇到「改了没生效」「看起来正常但结果是空的」，先查这三件事，别去查业务逻辑。
