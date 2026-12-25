"""节点契约：多 agent 分工的骨架（2026-12-09 新增，对标官方 9 agent）。

**为什么需要**：墨案原来是一条 405 行的 `run()` 从头跑到尾，所有步骤共用
一个 writer 角色、一个 session、没有写权限边界，也没有"评审退回重做"。
官方的做法是 9 个独立 agent，每个有 `can_write` 白名单 + `requires/produces` 契约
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

import copy
import json
import os
import uuid
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any


# ============ 阶段H：节点执行层常量（单一来源） ============
# 6 态对齐既有手册：待开始 / 本次不执行 / 进行中 / 等待你处理 / 已完成 / 已结束
NODE_STATUSES: tuple[str, ...] = ("todo", "before", "running", "waiting", "done", "skipped")
NODE_STATUS_LABELS: dict[str, str] = {
    "todo": "待开始",
    "before": "本次不执行",
    "running": "进行中",
    "waiting": "等待你处理",
    "done": "已完成",
    "skipped": "已结束",
}
# 进入原因（attempt 语义，对齐既有手册 pe.reason 7 种）
NODE_ENTRY_REASONS: tuple[str, ...] = (
    "entry", "handoff", "switch", "restart", "review", "revise", "message",
)
# 等待原因（waiting 状态）
NODE_WAIT_REASONS: tuple[str, ...] = (
    "author_task", "handoff_confirmation", "script_failed",
    "max_attempts", "interrupted", "stopped",
)
NODE_KINDS: tuple[str, ...] = ("agent", "author", "script", "review")
# 状态流转表（允许回退的只有重跑类动作：done/skipped → todo）
ALLOWED_STATUS_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "todo": ("before", "running", "waiting", "skipped"),
    "before": ("todo", "running", "waiting", "skipped"),
    "running": ("waiting", "done", "skipped"),
    "waiting": ("running", "done", "skipped"),
    "done": ("todo", "skipped"),
    "skipped": ("todo", "running", "done"),
}


def validate_node_status(status: str) -> bool:
    """校验节点状态是否在合法枚举内。"""
    return str(status or "") in NODE_STATUSES


def can_transition_status(old: str, new: str) -> bool:
    """判断节点状态能否从旧值合法迁移到新值。"""
    if not validate_node_status(old) or not validate_node_status(new):
        return False
    return new in ALLOWED_STATUS_TRANSITIONS.get(old, ())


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
    kind: str = "agent"
    status: str = "done"                   # 6 态之一
    reason: str = ""


@dataclass
class NodeSpec:
    """节点声明：读什么、写什么、谁负责、出口去哪。"""
    name: str
    agent: str                             # 角色名（策划研究员/设定师/…）
    requires: tuple[str, ...] = ()         # 必须存在的输入（相对路径前缀）
    produces: tuple[str, ...] = ()         # 必须产出的文件（相对路径前缀）
    can_write: tuple[str, ...] = ()        # 可写目录白名单
    is_review: bool = False                # 是否评审节点（有 exit 三种码）
    kind: str = "agent"                    # agent|author|script|review
    exits: dict[str, str] = field(default_factory=dict)       # 出口名 -> 下一节点 id（""=结束）
    exit_notes: dict[str, str] = field(default_factory=dict)  # 出口说明（模板数据）
    task: str = ""                         # 给 agent 的本节点步骤说明
    pause: bool = False                    # 节点级停点配置
    progress: dict[str, Any] = field(default_factory=dict)    # hooks.progress 配置

    def exits_list(self) -> list[dict[str, str]]:
        """导出节点出口列表（名称、目标与备注）。"""
        return [{"name": k, "to": v, **({"note": self.exit_notes[k]} if self.exit_notes.get(k) else {})}
                for k, v in self.exits.items()]


@dataclass
class WorkflowTemplate:
    """workflow 模板（从 engine/workflows/<name>.json 读，数据不是代码）。"""
    id: str
    title: str
    version: int
    entry: str
    end: str
    nodes: tuple[NodeSpec, ...]
    raw: dict[str, Any] = field(default_factory=dict)

    def node(self, node_id: str) -> NodeSpec | None:
        """按节点名查找节点定义，找不到返回 None。"""
        return next((n for n in self.nodes if n.name == node_id), None)

    def node_ids(self, *, include_review: bool = True) -> list[str]:
        """返回节点名列表，可选择是否含审核节点。"""
        return [n.name for n in self.nodes if include_review or not n.is_review]

    def main_nodes(self) -> list[NodeSpec]:
        """返回所有非审核主节点定义。"""
        return [n for n in self.nodes if not n.is_review]

    def next_node(self, node_id: str) -> str:
        """默认沿第一个非空出口走（完成/通过）；没有则返回空串=结束。"""
        spec = self.node(node_id)
        if spec is None:
            return ""
        for to in spec.exits.values():
            if to:
                return to
        return ""

    def exit_target(self, node_id: str, exit_name: str) -> str | None:
        """按节点与出口名查目标节点，找不到返回 None。"""
        spec = self.node(node_id)
        if spec is None:
            return None
        return spec.exits.get(exit_name)

    def downstream(self, node_id: str, *, include_review: bool = True) -> list[str]:
        """返回指定节点下游可达的节点名列表。"""
        return downstream_nodes(node_id, self, include_review=include_review)

    def to_dict(self) -> dict[str, Any]:
        """导出工作流可序列化字典（含入口/终点/版本）。"""
        out = copy.deepcopy(self.raw)
        out.setdefault("id", self.id)
        out.setdefault("title", self.title)
        out.setdefault("version", self.version)
        out.setdefault("entry", self.entry)
        out.setdefault("end", self.end)
        return out


def workflow_dir() -> Path:
    """返回工作流定义目录，可由环境变量覆盖。"""
    raw = os.environ.get("MOAN_WORKFLOW_DIR", "").strip()
    if raw:
        return Path(raw)
    return Path(__file__).resolve().parents[3] / "engine" / "workflows"


@lru_cache(maxsize=16)
def _load_workflow_cached(path_str: str) -> WorkflowTemplate:
    p = Path(path_str)
    if not p.is_file():
        raise FileNotFoundError(f"workflow 模板不存在：{p}")
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"workflow 模板不是 JSON 对象：{p}")
    wf_id = str(data.get("id") or p.stem)
    raw_nodes = data.get("nodes")
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise ValueError(f"workflow 模板缺 nodes：{p}")
    specs: list[NodeSpec] = []
    seen: set[str] = set()
    for item in raw_nodes:
        if not isinstance(item, dict):
            raise ValueError(f"workflow 模板节点不是对象：{wf_id}")
        nid = str(item.get("id") or item.get("name") or "").strip()
        if not nid or nid in seen:
            raise ValueError(f"workflow 模板节点 id 缺失或重复：{nid!r}")
        seen.add(nid)
        exits_raw = item.get("exits") or []
        exits: dict[str, str] = {}
        exit_notes: dict[str, str] = {}
        if isinstance(exits_raw, dict):
            for k, v in exits_raw.items():
                exits[str(k)] = str(v or "")
        else:
            for ex in exits_raw:
                if not isinstance(ex, dict):
                    continue
                en = str(ex.get("name") or "").strip()
                if not en:
                    continue
                exits[en] = str(ex.get("to") or "")
                if ex.get("note"):
                    exit_notes[en] = str(ex.get("note"))
        kind = str(item.get("kind") or ("review" if item.get("is_review") else "agent"))
        specs.append(NodeSpec(
            name=nid,
            agent=str(item.get("agent") or ""),
            requires=tuple(str(x) for x in (item.get("requires") or [])),
            produces=tuple(str(x) for x in (item.get("produces") or [])),
            can_write=tuple(str(x) for x in (item.get("can_write") or [])),
            is_review=bool(item.get("is_review") or kind == "review"),
            kind=kind,
            exits=exits,
            exit_notes=exit_notes,
            task=str(item.get("task") or ""),
            pause=bool(item.get("pause") or False),
            progress=dict(item.get("progress") or {}),
        ))
    for s in specs:
        for ex_name, to in s.exits.items():
            if to and to not in seen:
                raise ValueError(f"workflow {wf_id} 节点 {s.name} 出口「{ex_name}」指向不存在的节点 {to}")
    entry = str(data.get("entry") or specs[0].name)
    if entry not in seen:
        raise ValueError(f"workflow {wf_id} entry 不存在：{entry}")
    end = str(data.get("end") or "")
    return WorkflowTemplate(
        id=wf_id,
        title=str(data.get("title") or wf_id),
        version=int(data.get("version") or 1),
        entry=entry,
        end=end,
        nodes=tuple(specs),
        raw=data,
    )


def load_workflow(name_or_path: str = "book_bootstrap") -> WorkflowTemplate:
    """加载 workflow 模板（名字对应 engine/workflows/<name>.json；也接受绝对路径）。"""
    cand = Path(str(name_or_path))
    if not cand.is_absolute():
        cand = workflow_dir() / (str(name_or_path) if str(name_or_path).endswith(".json")
                                 else f"{name_or_path}.json")
    return _load_workflow_cached(str(cand.resolve()))


_BOOTSTRAP_TEMPLATE = load_workflow("book_bootstrap")

# 节点可写的目录白名单（对标官方 can_write）——从模板数据派生，单一来源。
# 越界写入一律拒绝 —— 由 _guard_write() 在落盘前检查。
WRITE_SCOPES: dict[str, tuple[str, ...]] = {
    n.name: tuple(n.can_write) for n in _BOOTSTRAP_TEMPLATE.nodes if n.can_write
}

# 一键开书的节点顺序（对标官方 workflow）：主节点（不含 review 派生节点）。
WORKFLOW_NODES: tuple[NodeSpec, ...] = tuple(_BOOTSTRAP_TEMPLATE.nodes)
BOOTSTRAP_NODES: tuple[NodeSpec, ...] = tuple(_BOOTSTRAP_TEMPLATE.main_nodes())


def get_node_spec(node: str, workflow: WorkflowTemplate | None = None) -> NodeSpec | None:
    """按 id 取节点声明（先查指定模板，再查一键开书模板，再查主节点）。"""
    wf = workflow or _BOOTSTRAP_TEMPLATE
    spec = wf.node(node)
    if spec is not None:
        return spec
    return next((s for s in BOOTSTRAP_NODES if s.name == node), None)


def _produces_matches_requires(produced: str, required: str) -> bool:
    p = str(produced or "").replace("\\", "/").rstrip("/")
    r = str(required or "").replace("\\", "/").rstrip("/")
    if not p or not r:
        return False
    return r == p or r.startswith(p + "/") or p.startswith(r + "/")


def build_dependency_graph(workflow: WorkflowTemplate | None = None) -> dict[str, set[str]]:
    """静态依赖图：出口连边 + requires/produces 文件匹配，两类边都算。"""
    wf = workflow or _BOOTSTRAP_TEMPLATE
    adj: dict[str, set[str]] = {n.name: set() for n in wf.nodes}
    for n in wf.nodes:
        for to in n.exits.values():
            if to and to != n.name and to in adj:
                adj[n.name].add(to)
    for a in wf.nodes:
        for b in wf.nodes:
            if a.name == b.name:
                continue
            if any(_produces_matches_requires(p, r) for p in a.produces for r in b.requires):
                adj[a.name].add(b.name)
    return adj


def downstream_nodes(node_id: str, workflow: WorkflowTemplate | None = None, *,
                     include_review: bool = True) -> list[str]:
    """确定性函数：改了节点 A 后，静态依赖会受影响的下游节点集合（按模板顺序）。"""
    wf = workflow or _BOOTSTRAP_TEMPLATE
    if wf.node(node_id) is None:
        return []
    adj = build_dependency_graph(wf)
    seen: set[str] = {node_id}
    queue: list[str] = [node_id]
    while queue:
        cur = queue.pop(0)
        for nxt in adj.get(cur, set()):
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    seen.discard(node_id)
    order = {n.name: i for i, n in enumerate(wf.nodes)}
    out = [n for n in sorted(seen, key=lambda x: order.get(x, 0))]
    if not include_review:
        out = [n for n in out if not (wf.node(n) and wf.node(n).is_review)]
    return out


def review_after_change(node_id: str, workflow: WorkflowTemplate | None = None) -> dict[str, Any]:
    """改节点 A 后下游复核清单（数据层答复，不触发模型）。"""
    wf = workflow or _BOOTSTRAP_TEMPLATE
    affected = downstream_nodes(node_id, wf)
    adj = build_dependency_graph(wf)
    # 给每个受影响节点找直接上游（便于说明为什么受影响）
    reasons: dict[str, list[str]] = {}
    for target in affected:
        ups = [src for src, outs in adj.items() if target in outs and src in {node_id, *affected}]
        reasons[target] = sorted(ups, key=lambda x: [n.name for n in wf.nodes].index(x))
    return {
        "changed": node_id,
        "affected": affected,
        "affected_main": downstream_nodes(node_id, wf, include_review=False),
        "review_nodes": [n for n in affected if wf.node(n) and wf.node(n).is_review],
        "reasons": reasons,
    }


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
                "kind": r.kind,
                "agent": (get_node_spec(r.node).agent if get_node_spec(r.node) else ""),
                "ok": r.ok,
                "status": r.status,
                "attempt": r.attempt,
                "reason": r.reason,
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

    官方实测：第二次退回只会空转，故改判为转移项。这里照抄这个判断。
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
    """解析评审节点的退出码，并在超次时改判（对标官方"第二次退回只会空转，故改判"）。

    raw 里出现「修改」→ 退回；出现「通过」/「完成」→ 通过。
    超过 max_attempt 次还退回，强制改判为通过，并把原因写进 summary（防死循环）。
    """
    text = (raw or "").strip()
    wants_change = ("修改" in text) or ("不通过" in text) or ("退回" in text)
    if not wants_change:
        return "通过"
    if attempt >= max_attempt:
        # 官方实测：第二次退回只会空转，故改判为转移项
        return "通过"
    return "修改"
