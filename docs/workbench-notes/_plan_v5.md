# Plan v5（2026-11-30，基于复盘三十七轮 + impeccable 实测诊断）

## 一、当前真实状态（不粉饰）

### 已完成（有证据）
| 项 | 证据 |
|---|---|
| Prompt 注册制 | 11 个 prompt，`workbench/prompting/`，真实 API 调通 |
| 任务系统 | `workbench/tasks/`，SQLite，7 条事件实测，UI 可看 |
| Skill 加载 | 8 个进 catalog，`impeccable` 实测调用成功 |
| Skill 目录统一 | 真源 37.3MB / 生效 8 junction / gate 0.24MB，三段式 |
| AGENTS.md | 全局 + 工作区两份生效 |

### impeccable 实测诊断（这是新拿到的硬数据）
```
foundations: 4 of 13 in place
  ✗ No generic AI patterns
  ✗ No giant files          ← index.html 2044 行正好中招
  ✗ Readable contrast       ← 最高优先级（下一条建议）
  ✓ Design tokens
  ✓ Reduced motion

detect:
  [warning] low-contrast: #999999 on #fbfbfa = 2.8:1（需 4.5:1），另有 10 处
  [warning] overused-font: Inter（AI 生成界面的泛滥字体）
  [advisory] repeating-gradient 装饰条纹
```

**这解释了用户一直说的"廉价感"**：
1. 文字对比度不达标（2.8:1 vs 需要 4.5:1）—— 看着累、不精致
2. 用 Inter —— 一眼就是 AI 生成
3. 重复渐变条纹 —— 典型 AI 味

## 二、核心判断

**不要再"凭感觉改 UI"。** 之前 v4→v5→v6→豆包润色都没过关，就是因为没有硬指标。

现在有了：
- `impeccable detect` 能查出具体问题（带行号和修复建议）
- `foundations` 能给出 13 项清单
- `taste-skill` 的 22 篇 references 有硬指标（对比度/字号档/边框阴影二选一）

**做法：以 impeccable 的诊断为验收标准，逐条修。**

## 三、Goal：按硬指标把界面修到过关，同时完成地基

### M1 · 对比度修复（最高优先，立刻见效）
- impeccable 说这是"Next up"
- 具体：`#999999` → 提到 ≥4.5:1
- 全站扫描所有 `var(--ink-3)` 等低对比色
- **验收**：`impeccable detect` 不再报 low-contrast

### M2 · 字体去 AI 味
- 现在用 Inter，换成有性格的字体
- 候选：思源宋体/霞鹜文楷（中文正文）+ 一个非 Inter 的界面字体
- **验收**：detect 不再报 overused-font

### M3 · 拆巨型文件（foundations 的 no-giant-files）
- `index.html` 2044 行 → 按职责拆
- `server.py` 1029 行 → 按 domain/application/infrastructure 拆
- **注意**：拆之前先做 M1/M2，因为拆完还要改样式，顺序反了要改两遍

### M4 · 资产可编辑
- 人物/伏笔/章纲卡现在只能看不能改
- 用任务系统 + prompt 注册制（都已备好）

### M5 · 断点续跑
- 任务系统已备好，缺恢复逻辑

## 四、执行顺序（关键）

```
M1 对比度  →  M2 字体  →  M3 拆文件  →  M4 可编辑  →  M5 续跑
   ↑            ↑
 立刻见效    去AI味
```

**为什么 M1/M2 在 M3 之前**：
- 改样式只改 CSS 变量，不用碰结构
- 拆完文件后再改，要跨多个文件改，容易漏
- 而且 M1/M2 立刻能看出效果，用户能马上判断方向对不对

## 五、纪律

- 不碰正式稿、不建定时任务、不碰 B43/C89
- **不用机检绿灯宣称质量**——但这次不同：impeccable 查的是**可量化的对比度/字体**，这些是客观标准，不是"感觉"
- 写盘必读回验证
- 每阶段汇报

## 六、需要用户拍板

**字体方向**（这个只能人定）：
- A. 正文用宋体/仿宋（古籍纸感，符合已定方向）
- B. 正文用霞鹜文楷（手写感，更文气）
- C. 你指定

界面字体我建议避开 Inter，用系统 UI 字体栈或思源黑体。
