"""节点执行器：把 run() 里内嵌的记录器/评审器抽出来（2026-12-09）。

**为什么抽**：`book_bootstrap_service.run()` 已涨到 520+ 行，超过 E1 的 1300 行硬阈值
（整个文件 1630 行）。其中「记录节点 + 跑评审 + 校验产出」这三件事与业务流程无关，
是横切关注点，抽出来能让 `run()` 瘦身，也让这些能力能被其它 runner（比如一键下一章）复用。

**边界**：
- 本模块只管「记录/评审/校验」，不碰 prompt 渲染与落盘；
- 需要 `hooks`（进度上报）、`llm_service._chat`、`get_prompt` 三个依赖，用参数注入，
  不在模块顶层 import（避免循环依赖）。
"""
from __future__ import annotations

from typing import Any, Callable

from server.services import node_contract as nc


class NodeRunner:
    """节点执行记录器 + 评审器 + 产出校验器。

    用法（在 run() 里）：
        runner = NodeRunner(book_id=book_id, hooks=hooks, qc_model=qc_model,
                            chat=llm_service._chat, get_prompt=get_prompt)
        runner.record("core", True, list(core_files), summary="书名《X》")
        runner.check_outputs("core", list(core_files))
        rv = runner.review("storyline", "故事线节点", content)
        if rv["exit"] == "修改":
            ...重做...
    """

    def __init__(
        self,
        *,
        book_id: str,
        hooks: Any,
        qc_model: str,
        chat: Callable[..., dict],
        get_prompt: Callable[[str], Any],
        cancel_check: Callable[[], bool] | None = None,
    ) -> None:
        self.book_id = book_id
        self.hooks = hooks
        self.qc_model = qc_model
        self._chat = chat
        self._get_prompt = get_prompt
        self._cancel = cancel_check or (lambda: False)
        self.results: list[nc.NodeResult] = []

    # ---------- 记录 ----------
    def record(
        self,
        node: str,
        ok: bool,
        produces: list[str],
        *,
        summary: str = "",
        error: str = "",
        attempt: int = 1,
        exit_code: str = "",
    ) -> nc.NodeResult:
        """记一个节点的执行结果，并立刻写进 checkpoint（前端/复盘能看到）。"""
        r = nc.NodeResult(
            node=node, ok=ok, session_id=nc.new_session_id(), summary=summary,
            produces=sorted(produces), error=error, attempt=attempt, exit=exit_code,
        )
        self.results.append(r)
        try:
            self.hooks.checkpoint({
                "stage": "nodes",
                "book_id": self.book_id,
                "node_chain": self.report(),
            })
        except Exception:
            pass
        return r

    def check_outputs(self, node: str, produces: list[str]) -> None:
        """校验节点是否产出了它声明的东西；缺了立刻报「哪个节点（哪个 agent）缺什么」。"""
        spec = next((x for x in nc.BOOTSTRAP_NODES if x.name == node), None)
        if spec is None:
            return
        ok, missing = nc.verify_node_outputs(spec, produces)
        if not ok:
            raise ValueError(
                f"节点 {node}（{spec.agent}）声明要产出但没给：{', '.join(missing)}")

    def report(self) -> dict:
        return nc.node_chain_report(self.results)

    # ---------- 评审 ----------
    def review(
        self,
        node: str,
        target_name: str,
        content: str,
        *,
        attempt: int = 1,
        max_attempt: int = 2,
    ) -> dict:
        """跑一次评审。**失败不阻断**——评审挂了按通过放行，不让整本书卡死。"""
        spec = next((x for x in nc.BOOTSTRAP_NODES if x.name == node), None)
        if spec is None:
            return {"exit": "通过", "summary": "（无节点声明，跳过评审）"}
        if not (content or "").strip():
            # 空内容直接判修改：这比让模型瞎评更诚实（2026-12-09 实跑踩过传空串）
            return {"exit": "修改", "summary": "提交内容为空，无法评审",
                    "problems": [{"level": "P1", "where": "全文", "why": "内容为空",
                                  "fix": "重新生成后再提交"}]}
        try:
            prompt = self._get_prompt("book_review").render(
                **nc.review_prompt_vars(spec, target_name, content))
            rr = self._chat("qc", [{"role": "user", "content": prompt}],
                            max_tokens=2000, timeout=180,
                            model=self.qc_model, cancel_check=self._cancel)
            if not rr.get("ok"):
                return {"exit": "通过",
                        "summary": f"评审调用失败，按通过放行：{str(rr.get('error'))[:60]}"}
            res = nc.parse_review(rr.get("text") or "", attempt=attempt,
                                  max_attempt=max_attempt)
            summary = res.get("summary") or ""
            if res.get("handoff"):
                summary = f"{summary}｜{res['handoff']}" if summary else res["handoff"]
            self.record(f"{node}:review", True, [], summary=summary,
                        exit_code=res.get("exit") or "")
            return res
        except Exception as e:  # noqa: BLE001
            return {"exit": "通过", "summary": f"评审异常，按通过放行：{str(e)[:60]}"}
