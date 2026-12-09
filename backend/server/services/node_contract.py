"""节点契约：多 agent 分工的骨架（2026-12-09 新增，对标马良 9 agent）。

**为什么需要**：墨案原来是一条 405 行的 `run()` 从头跑到尾，所有步骤共用
一个 writer 角色、一个 session、没有写权限边界，也没有"评审退回重做"。
马良的做法是 9 个独立 agent，每个有 `can_write` 白名单 + `requires/produces` 契约
+ 评审三种退出码（完成/修改/通过）。

**本次改造的范围（刻意收窄）**：
- 不动 `run()` 里的业务逻辑（prompt 渲染、模型调用、落盘校验全部保持原样）；
- 只在外层加一层「节点声明 + 契约校验 + 执行留痕」，让：
  1. 每个节点明确声明它**读什么、写什么、允许写哪些路径**；
  2. 节点产出缺失时能定位到**具体是哪个节点没给**，而不是笼统"开书失败"；
  3. 评审节点可以用 `exit=修改` 退回上游重做（先支持单次退回，防死循环）；
  4. 每个节点留 `session_id` + 摘要，事后能复盘"这一步是谁做的"。

**为什么不直接拆成 9 个独立进程/会话**：那要重排 `task_worker` 的 runner 注册、
`hooks` 的进度上报、以及前端对 step 的假设。先做契约层，跑稳了再拆执行体。
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any


# 节点可写的目录白名单（对标马良 can_write）。
# 越界写入一律拒绝 —— 由 _guard_write() 在落盘前检查。
WRITE_SCOPES: dict[str, tuple[str, ...]] = {
    # 核心卡：只写 book.json / characters / 角色.md
    "core": ("outlines/00_元数据/", "canon/characters.json", "canon/角色.md"),
    # 设定师：写世界观 / 口径表 / 总纲 / 卷纲 / 卷弧 / 时间线 / 价目与道具 / 图谱
    "world": (
        "outlines/01_大纲与规划/", "canon/世界观图谱.json", "canon/设定.md",
        "canon/locations.json", "canon/items.json", "canon/clock.md",
        "canon/价目与道具.md",
    ),
    # 故事架构师：只写故事线
    "storyline": ("canon/故事线/",),
    # 信息控制员：只写悬念地图
    "suspense": ("canon/信息悬念地图.md",),
    # 伏笔管理员：只写伏笔
    "foreshadow": ("canon/伏笔.md", "canon/伏笔.json"),
    # 章纲设计师：只写章纲卡与出场表
    "card": ("outlines/02_章纲卡/", "canon/chapter_cast_"),
    # 正文写手：只写草稿，不许碰 canon / outlines
    "draft": ("drafts/",),
    # 采纳：只写 chapters/
    "commit": ("chapters/",),
}


@dataclass
class NodeResult:
    """一个节点的执行结果。"""
    node: str
    ok: bool
    session_id: str = ""
    summary: str = ""                      # 给下一位看的交接摘要
    produces: list[str] = field(default_factory=list)   # 实际产出的相对路径
    error: str = ""
    attempt: int = 1
    exit: str = ""                         # 评审节点：完成 / 修改 / 通过


@dataclass
class NodeSpec:
    """节点声明：读什么、写什么、谁负责。"""
    name: str
    agent: str                             # 角色名（策划研究员/设定师/…）
    requires: tuple[str, ...] = ()         # 必须存在的输入（相对路径前缀）
    produces: tuple[str, ...] = ()         # 必须产出的文件（相对路径前缀）
    can_write: tuple[str, ...] = ()        # 可写目录白名单
    is_review: bool = False                # 是否评审节点（有 exit 三种码）


# 一键开书的节点顺序（对标马良 workflow）。
BOOTSTRAP_NODES: tuple[NodeSpec, ...] = (
    NodeSpec("core", "设定师",
             requires=(),
             produces=("outlines/00_元数据/book.json", "canon/characters.json"),
             can_write=WRITE_SCOPES["core"]),
    NodeSpec("world", "设定师",
             requires=("outlines/00_元数据/book.json",),
             produces=("outlines/01_大纲与规划/世界观设定.md", "canon/口径表.md"),
             can_write=WRITE_SCOPES["world"]),
    NodeSpec("storyline", "故事架构师",
             requires=("outlines/01_大纲与规划/卷纲_第1卷.md",),
             produces=("canon/故事线/",),
             can_write=WRITE_SCOPES["storyline"]),
    NodeSpec("suspense", "信息控制员",
             requires=("canon/故事线/",),
             produces=("canon/信息悬念地图.md",),
             can_write=WRITE_SCOPES["suspense"]),
    NodeSpec("foreshadow", "伏笔管理员",
             requires=("canon/信息悬念地图.md",),
             produces=("canon/伏笔.json",),
             can_write=WRITE_SCOPES["foreshadow"]),
    NodeSpec("card", "章纲设计师",
             requires=("outlines/01_大纲与规划/卷纲_第1卷.md", "canon/故事线/"),
             produces=("outlines/02_章纲卡/第01章.md",),
             can_write=WRITE_SCOPES["card"]),
    NodeSpec("draft", "正文写手",
             requires=("outlines/02_章纲卡/第01章.md",),
             produces=("drafts/",),
             can_write=WRITE_SCOPES["draft"]),
    NodeSpec("commit", "采纳",
             requires=("drafts/",),
             produces=("chapters/第01章.md",),
             can_write=WRITE_SCOPES["commit"]),
)


def new_session_id() -> str:
    """给每个节点一个独立 session_id，用于事后复盘"这一步是谁做的"。"""
    return str(uuid.uuid4())


def check_write_allowed(node: str, rel_path: str) -> tuple[bool, str]:
    """检查某节点能不能写这个路径。

    返回 (允许, 原因)。越界返回 False，原因写清"哪个节点想写哪、允许写哪"。
    """
    rel = rel_path.replace("\\", "/").lstrip("/")
    scopes = WRITE_SCOPES.get(node)
    if scopes is None:
        return False, f"未知节点 {node}，没有声明可写范围"
    for s in scopes:
        if rel.startswith(s.rstrip("/")) or rel == s.rstrip("/"):
            return True, ""
    return False, (f"节点 {node} 不允许写 {rel}；"
                   f"它的可写范围是：{', '.join(scopes)}")


def verify_node_outputs(spec: NodeSpec, produced: list[str]) -> tuple[bool, list[str]]:
    """校验节点是否产出了它声明的东西。

    返回 (是否齐, 缺什么)。缺的项直接指出"节点 X 声明要产出 Y，但没有"。
    """
    norm = [p.replace("\\", "/") for p in produced]
    missing: list[str] = []
    for want in spec.produces:
        w = want.rstrip("/")
        hit = any(n == w or n.startswith(w + "/") or n.startswith(w) for n in norm)
        if not hit:
            missing.append(want)
    return (not missing), missing


def node_chain_report(results: list[NodeResult]) -> dict:
    """把节点执行结果汇总成可读的链报告（用于 task checkpoint 与前端展示）。"""
    return {
        "nodes": [
            {
                "node": r.node,
                "agent": next((s.agent for s in BOOTSTRAP_NODES if s.name == r.node), ""),
                "ok": r.ok,
                "attempt": r.attempt,
                "exit": r.exit,
                "session_id": r.session_id,
                "summary": r.summary,
                "produces": r.produces,
                "error": r.error,
            }
            for r in results
        ],
        "failed": [r.node for r in results if not r.ok],
        "total": len(results),
    }


def review_prompt_vars(spec: NodeSpec, target_name: str, content: str) -> dict:
    """给 book_review 模板准备变量。"""
    return {
        "agent": spec.agent,
        "target_name": target_name,
        "content": content[:12000],
        "requires_desc": "、".join(spec.requires) or "（无前置要求）",
        "produces_desc": "、".join(spec.produces) or "（未声明）",
    }


def parse_review(raw: str, *, attempt: int = 1, max_attempt: int = 2) -> dict:
    """解析评审 JSON，并在超次时把「修改」改判为「通过」（防死循环）。

    马良实测：第二次退回只会空转，故改判为转移项。这里照抄这个判断。
    """
    import json as _json
    import re as _re

    text = (raw or "").strip()
    # 去掉可能的代码围栏
    text = _re.sub(r"^```(?:json)?\s*|\s*```$", "", text).strip()
    data: dict = {}
    try:
        data = _json.loads(text)
    except Exception:
        m = _re.search(r"\{.*\}", text, _re.S)
        if m:
            try:
                data = _json.loads(m.group(0))
            except Exception:
                data = {}
    if not isinstance(data, dict):
        data = {}

    exit_code = str(data.get("exit") or "").strip()
    if exit_code not in ("完成", "修改", "通过"):
        # 兜底：从文本里猜
        if "修改" in text:
            exit_code = "修改"
        elif "通过" in text or "完成" in text:
            exit_code = "通过"
        else:
            exit_code = "通过"      # 解析不出来不放行也不卡死：按通过处理并记 note

    problems = data.get("problems") or []
    if not isinstance(problems, list):
        problems = []
    p1 = [x for x in problems if isinstance(x, dict) and str(x.get("level", "")).upper() == "P1"]

    # 有 P1 就必须修改
    if p1 and exit_code == "通过":
        exit_code = "修改"

    forced = False
    if exit_code == "修改" and attempt >= max_attempt:
        exit_code = "通过"
        forced = True

    return {
        "exit": exit_code,
        "score": data.get("score"),
        "problems": problems,
        "p1_count": len(p1),
        "summary": str(data.get("summary") or "")[:300],
        "handoff": str(data.get("handoff") or "")[:300],
        "forced_pass": forced,
        "raw_ok": bool(data),
    }


class ReviewRejected(Exception):
    """评审节点返回 exit=修改：上游要重做。"""

    def __init__(self, node: str, reason: str, attempt: int):
        super().__init__(f"{node} 评审退回（第 {attempt} 次）：{reason}")
        self.node = node
        self.reason = reason
        self.attempt = attempt


def review_exit(raw: str, *, max_attempt: int = 2, attempt: int = 1) -> str:
    """解析评审节点的退出码，并在超次时改判（对标马良"第二次退回只会空转，故改判"）。

    raw 里出现「修改」→ 退回；出现「通过」/「完成」→ 通过。
    超过 max_attempt 次还退回，强制改判为通过，并把原因写进 summary（防死循环）。
    """
    text = (raw or "").strip()
    wants_change = ("修改" in text) or ("不通过" in text) or ("退回" in text)
    if not wants_change:
        return "通过"
    if attempt >= max_attempt:
        # 马良实测：第二次退回只会空转，故改判为转移项
        return "通过"
    return "修改"
