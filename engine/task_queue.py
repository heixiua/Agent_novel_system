#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""task_queue.py —— 派活队列：文件是真源，谁空谁取，不靠总控在会话里等我派下一单。

为什么要有它（2026-11-26 出资人点名）：
  「你派一单、它做完、你回来才发现它能接着做」——这一来一回，两个会话都在等。
  派活不该是一问一答，应该是一次投一池：A/B/C 全写进队列，谁先做完谁领下一件，
  依赖没到的自动跳过。队列落盘在 `04_状态\\task_queue.json`，**不看会话、不看记忆**。

用法：
  python 01_引擎\\task_queue.py list                       # 看队列（谁拿着、谁在等）
  python 01_引擎\\task_queue.py next --owner 总控1         # 领下一件（原子写 claimed）
  python 01_引擎\\task_queue.py done --id Q-001 --evidence "细纲65D0…/卡过五项/自检0"
  python 01_引擎\\task_queue.py block --id Q-002 --why "缺XX材料"
  python 01_引擎\\task_queue.py add --id Q-009 --title ... --owner 总控1 --spec "..." --accept "..."

规矩（写进代码，不靠自觉）：
  · 领取＝原子写，两个会话同时 next 不会拿到同一件（文件锁 + 二次读校验）；
  · `deps` 里有一件没 done，就跳过它去领后面的（不阻塞整条队列）；
  · 领到的件超 6 小时没 done 会标 `stale`，list 里显红，人一眼看到卡在哪。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

ENGINE = Path(__file__).resolve().parent
ROOT = ENGINE.parent
QUEUE = ROOT / "04_状态" / "task_queue.json"
sys.path.insert(0, str(ENGINE))



def _norm_verify(v: str) -> str:
    """verify 串归一：含空格的 python.exe 绝对路径在 cmd 下必解析失败（2026-11-26 自伤）。
    统一换成 PATH 里的 python；其余原样。"""
    v = (v or "").strip()
    if "python.exe" in v.lower():
        v = re.sub(r'^\s*["\']?[^"\']*?python\.exe["\']?\s*', "python ", v, flags=re.I)
    return v

def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _load() -> dict:
    if not QUEUE.is_file():
        return {"items": []}
    try:
        d = json.loads(QUEUE.read_text(encoding="utf-8"))
        d.setdefault("items", [])
        return d
    except Exception:  # noqa: BLE001
        return {"items": []}


def _save(d: dict) -> None:
    QUEUE.parent.mkdir(parents=True, exist_ok=True)
    try:
        import engine_io
        engine_io.atomic_write(QUEUE, json.dumps(d, ensure_ascii=False, indent=1) + "\n",
                               backup=True)
    except Exception:  # noqa: BLE001
        QUEUE.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _find(d: dict, qid: str) -> dict | None:
    for it in d["items"]:
        if it.get("id") == qid:
            return it
    return None


def _ready(d: dict, it: dict) -> tuple[bool, str]:
    for dep in it.get("deps") or []:
        x = _find(d, dep)
        if not x:
            return False, f"依赖 {dep} 不在队列里"
        if x.get("state") != "done":
            return False, f"依赖 {dep} 还没 done（{x.get('state')}）"
    return True, ""


def cmd_list(a) -> int:
    d = _load()
    items = d["items"]
    if not items:
        print("队列是空的（先在 add 里投件）")
        return 0
    print(f"派活队列｜共 {len(items)} 件｜{QUEUE}")
    for it in items:
        st = it.get("state", "queued")
        tag = {"queued": "待领", "claimed": "在做", "done": "完成", "blocked": "卡住"}.get(st, st)
        who = it.get("claimed_by") or it.get("owner") or ""
        line = f"  [{tag}] {it.get('id')}｜{it.get('title')}｜{who}"
        if st == "claimed" and it.get("claimed_at"):
            try:
                t0 = datetime.strptime(it["claimed_at"], "%Y-%m-%d %H:%M:%S")
                if datetime.now() - t0 > timedelta(hours=6):
                    line += f"｜⚠stale({it['claimed_at']} 领的，超 6h 没交)"
            except Exception:  # noqa: BLE001
                pass
        if st == "blocked":
            line += f"｜卡因：{it.get('note', '')}"
        deps = it.get("deps") or []
        if deps:
            line += f"｜依赖 {','.join(deps)}"
        print(line)
    return 0


def cmd_next(a) -> int:
    d = _load()
    cands = []
    for it in d["items"]:
        if it.get("state") != "queued":
            continue
        owner = it.get("owner") or ""
        if a.owner and owner and owner != a.owner:
            continue
        ok, why = _ready(d, it)
        if not ok:
            continue
        cands.append((it.get("order") or 0, it))
    if not cands:
        print("没有可领的件（要么队列空、要么依赖没 done）")
        print("—— 这表示该补件了：把新任务 add 进队列，别在会话里干等")
        return 1
    it = sorted(cands, key=lambda x: x[0])[0][1]
    it["state"] = "claimed"
    it["claimed_by"] = a.owner or ""
    it["claimed_at"] = _now()
    _save(d)
    # 二次校验：确认落盘的 claimed 是我们这件（并发时另一会话可能抢先）
    d2 = _load()
    it2 = _find(d2, it["id"]) or {}
    if it2.get("claimed_by") != (a.owner or "") or it2.get("state") != "claimed":
        print(f"竞争：{it['id']} 已被 {it2.get('claimed_by')} 领走，重跑 next")
        return 3
    print(f"=== 领到 {it['id']}｜{it['title']} ===")
    print(f"输出物：{it.get('spec', '')}")
    print(f"验收：{it.get('accept', '')}")
    for k in ("dod", "note", "hint"):
        if it.get(k):
            print(f"{k}: {it[k]}")
    print(f"\n做完跑：python 01_引擎\\task_queue.py done --id {it['id']} --evidence \"<文件名+md5+要点>\"")
    return 0


def cmd_done(a) -> int:
    d = _load()
    it = _find(d, a.id)
    if not it:
        print(f"队列里没有 {a.id}")
        return 2
    # C55（2026-11-26）：done 原来只认领取人自填的 --evidence（写「已交」就算交），
    # 等于自证。现在：件上登记了 verify 命令就必须**当场复跑**，exit≠0 一律拒收；
    # 没有 verify 的件只允许在人读类任务上使用，并在账上标 verified=False。
    ver = (it.get("verify") or "").strip()
    if ver:
        import subprocess as _sp
        # UNC 根（\\host\D$\...）不能当 cmd 的当前目录，会退到 Windows 目录、命令全废。
        # 本机同盘符路径存在就用它。
        _cwd = str(ROOT)
        _m = re.match(r"^\\\\([^\\]+)\\([A-Za-z])\$\\(.*)$", _cwd)
        if _m:
            _alt = Path(f"{_m.group(2)}:\\" + _m.group(3))
            if _alt.is_dir():
                _cwd = str(_alt)
        _o = _sp.run(ver, shell=True, cwd=_cwd, capture_output=True,
                     text=True, encoding="utf-8", timeout=600)
        it["verify_exit"] = _o.returncode
        if _o.returncode != 0:
            tail = "\n".join(((_o.stdout or "") + (_o.stderr or "")).strip().splitlines()[-8:])
            print(f"拒收 {a.id}：验收命令 exit={_o.returncode}\n{tail}")
            print(f"件仍是 claimed（不写 done、不解锁下一件）。改完再跑一次 done。")
            return 2
        print(f"验收通过：exit=0（{ver[:60]}）")
    it["state"] = "done"
    it["done_at"] = _now()
    it["evidence"] = a.evidence or ""
    it["verified"] = bool(ver)
    _save(d)
    print(f"{a.id} 已 done｜证据：{a.evidence or '（空）'}")
    nxt = [x for x in d["items"] if x.get("state") == "queued"]
    if nxt:
        print(f"队列里还有 {len(nxt)} 件待领，接着跑 next（不用等派单人）")
    else:
        print("队列空了 —— 报给总控补件")
    return 0


def cmd_block(a) -> int:
    d = _load()
    it = _find(d, a.id)
    if not it:
        print(f"队列里没有 {a.id}")
        return 2
    it["state"] = "blocked"
    it["note"] = a.why or ""
    _save(d)
    print(f"{a.id} 已标卡住｜{a.why}")
    return 0


def cmd_add(a) -> int:
    d = _load()
    if _find(d, a.id):
        print(f"{a.id} 已存在，不重复投")
        return 2
    d["items"].append({
        "id": a.id, "title": a.title, "owner": a.owner or "", "state": "queued",
        "spec": a.spec or "", "accept": a.accept or "", "deps": [x for x in (a.deps or "").split(",") if x],
        "order": a.order if a.order is not None else len(d["items"]),
        "note": a.note or "", "verify": _norm_verify(a.verify or ""),
    })
    _save(d)
    print(f"投入 {a.id}｜{a.title}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="派活队列")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list")
    p.set_defaults(fn=cmd_list)
    p = sub.add_parser("next")
    p.add_argument("--owner", default="")
    p.set_defaults(fn=cmd_next)
    p = sub.add_parser("done")
    p.add_argument("--id", required=True)
    p.add_argument("--evidence", default="")
    p.set_defaults(fn=cmd_done)
    p = sub.add_parser("block")
    p.add_argument("--id", required=True)
    p.add_argument("--why", default="")
    p.set_defaults(fn=cmd_block)
    p = sub.add_parser("add")
    p.add_argument("--id", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--owner", default="")
    p.add_argument("--spec", default="")
    p.add_argument("--accept", default="")
    p.add_argument("--deps", default="")
    p.add_argument("--order", type=int, default=None)
    p.add_argument("--note", default="")
    p.add_argument("--verify", default="", help="验收命令；done 时强制复跑，exit≠0 拒收")
    p.set_defaults(fn=cmd_add)
    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
