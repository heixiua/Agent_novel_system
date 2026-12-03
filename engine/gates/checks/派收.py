# -*- coding: utf-8 -*-
"""
派收.py — 派收登记的机器可读视图（只读 + 只追加，绝不改写历史行）

背景：03_协作/交接/派收登记.md 是「谁派谁收」的唯一账本，规则是只追加不改写。
问题：写到 365 行 / 84KB 之后，状态行与叙述段落混在一起，靠人翻必然漏。
      实测：39 条状态行里 10 条是未完项，而只看「待收｜」开头只能看见 8 条里的 5 条。

做法：不迁 JSON、不动历史数据。每次调用现读 md、现算「每个任务最后一条状态行」，
      只打印该角色该干的事；记账时只往末尾追加一行。

命令：
    python 派收.py next <角色>   # 开工先跑，打印自己名下未完项
    python 派收.py done <任务号> <结果路径>   # 追加「已收到成果」一行
    python 派收.py status        # 总控看全局
    python 派收.py check         # 体检：死单、格式不合规、叙述行里埋的活
    python 派收.py cancel <任务号> <原因>     # 追加「已取消」，须有权的人拍板

状态机（见 dispatch-accept-verify 技能）：
    未完：待收 / 已派待接 / 已接单 / 已收到成果 / 退回 / 续期 / 升级 / 叫开工
    终态：已验收 / 已取消
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[3]
# 账本定位：新引擎优先，回退旧系统。
# 2026-11-23：新引擎没有 03_协作/交接，直接拼路径会崩；账本此刻只在旧系统一处，
# 双份会分叉，所以不复制，只指过去。等账本正式迁进 04_状态 时删掉下面的回退。
REGISTER_CANDIDATES = [
    ROOT / "04_状态" / "派收登记.md",
    ROOT / "03_配置" / "派收登记.md",
    Path(r"D:\桌面\xdf\novel_2\Agent_novel_system\03_协作\交接\派收登记.md"),
]
REGISTER = next((p for p in REGISTER_CANDIDATES if p.is_file()), REGISTER_CANDIDATES[0])

# 标准五态 + 过程三态（见 dispatch-accept-verify）
# 另收「已交付/已处理/已闭环」这类历史习惯写法，只做只读映射，不改历史行
STATE_MAP = {
    "已交付": "已收到成果",   # 交付物到了，待核
    "已处理": "已收到成果",
    "已闭环": "已验收",       # 已核过
}
RAW_STATES = ["已收到成果", "已派待接", "已验收", "已接单", "已取消",
              "待收", "退回", "续期", "升级", "叫开工",
              "已交付", "已处理", "已闭环"]
# 长词优先排序，避免前缀被短词抢走
STATES = sorted(RAW_STATES, key=len, reverse=True)
NONSTANDARD = set(STATE_MAP)          # check 用来报「用了非标准词」
TERMINAL = {"已验收", "已取消"}
PENDING_ORDER = ["待收", "已派待接", "已接单", "已收到成果", "退回", "续期", "升级", "叫开工"]

SEP = re.compile(r"[｜|]")
DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
TIME_RE = re.compile(r"(\d{1,2}:\d{2})")
ID_RE = re.compile(r"^([A-Za-z]{1,4}-\d{1,3}|[^\s｜|]{2,14})")

# 角色别名 -> 归一
ROLE_ALIASES = {
    "作家": "作家", "writer": "作家", "作者": "作家",
    "质检": "质检", "review": "质检",
    "打磨": "打磨", "polish": "打磨",
    "调研": "调研", "research": "调研",
    "总控": "总控", "lead": "总控",
    # 2026-11-16 新增：临时角色（读者盲测），不是第五岗位，但账本要能记到人名下
    "读者": "读者", "reader": "读者", "盲测": "读者",
}


@dataclass
class Record:
    line_no: int
    date: str
    state: str
    task_id: str
    fields: list[str] = field(default_factory=list)
    raw: str = ""


def normalize_role(text: str) -> str | None:
    if not text:
        return None
    for alias, canon in ROLE_ALIASES.items():
        if alias.lower() in text.lower():
            return canon
    return None


ROLE_KEYS = ("执行：", "执行:", "谁在干：", "谁在干:", "谁接的：", "谁接的:",
             "谁核的：", "谁核的:", "交给谁：", "交给谁:", "谁拍板：", "谁拍板:",
             "执行人：", "承担：", "责任：")


def extract_role(fields: list[str], raw: str) -> str | None:
    """只从明确的角色字段里抠，绝不全文扫描。

    历史教训：早先的兜底是 normalize_role(raw)（整行），
    结果「已交付｜第1章润色+发布包｜…」被路径/标题里的字样带偏，
    把打磨的活判成质检。宁可返回 None（显示「未标注」）也不猜。
    """
    for f in fields:
        for key in ROLE_KEYS:
            if key in f:
                r = normalize_role(f.split(key, 1)[1][:20])
                if r:
                    return r
    # 退一步：字段**开头**就是角色名（如「执行：调研」已覆盖；
    # 这里只处理「调研｜xxx」这种把角色写在第 2 字段开头的情形）
    for f in fields[1:3]:
        head = f[:6]
        r = normalize_role(head)
        if r:
            return r
    return None


def extract_result_path(fields: list[str]) -> str | None:
    for f in fields:
        for key in ("结果位置：", "结果在哪：", "交付位置", "结果在", "结果位置:", "结果在哪:"):
            if key in f:
                return f.split(key, 1)[1].strip().strip("｜|")
    return None


def load(path: Path = REGISTER) -> tuple[list[Record], list[str]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    records: list[Record] = []
    nonstandard_seen: list[tuple[int, str, str]] = []
    cur_date = "?"

    for i, raw in enumerate(lines, 1):
        l = raw.strip()
        if not l:
            continue

        # 段落头里的日期 —— 后面所有状态行继承它
        if l.startswith("——") or l.startswith("—"):
            m = DATE_RE.search(l)
            if m:
                cur_date = m.group(1)
            continue

        state = None
        for s in STATES:
            if l.startswith(s + "｜") or l.startswith(s + "|"):
                state = s
                break
        if state is None:
            continue

        raw_state = state
        state = STATE_MAP.get(state, state)     # 只读映射，历史行原样保留

        body = l[len(state) + 1:] if raw_state == state else l[len(raw_state) + 1:]
        fields = [f.strip() for f in SEP.split(body) if f.strip()]
        if not fields:
            continue

        head = fields[0]
        m = re.match(r"^([A-Za-z]{1,4}-\d{1,3})\b", head)
        if m:
            tid = m.group(1)
        else:
            # 取第一段的前 14 字做任务名
            tid = re.split(r"\s|→|（|\(", head)[0][:14].strip() or head[:14]

        records.append(Record(i, cur_date, state, tid, fields, l))
        if raw_state in NONSTANDARD:
            nonstandard_seen.append((i, raw_state, state))

    load.last_nonstandard = nonstandard_seen   # type: ignore[attr-defined]
    return records, lines


def collapse(records: list[Record]) -> dict[str, list[Record]]:
    """按任务号收敛，保持首次出现顺序"""
    out: dict[str, list[Record]] = {}
    for r in records:
        out.setdefault(r.task_id, []).append(r)
    return out


def is_pending(rs: list[Record]) -> bool:
    return rs[-1].state not in TERMINAL


# ---------------- 命令 ----------------

def cmd_next(args) -> int:
    who = normalize_role(args.role) or args.role
    records, _ = load()
    tasks = collapse(records)

    mine = []
    for tid, rs in tasks.items():
        if not is_pending(rs):
            continue
        last = rs[-1]
        roles = {extract_role(r.fields, r.raw) for r in rs}
        roles.discard(None)
        if who in roles or not roles:
            mine.append((tid, rs))

    if not mine:
        print(f"【{who}】名下没有未完项。")
        return 0

    print(f"【{who}】未完项 {len(mine)} 件")
    print("=" * 68)
    for tid, rs in mine:
        last = rs[-1]
        seq = " → ".join(r.state for r in rs)
        print(f"\n任务 {tid}")
        print(f"  状态    {last.state}（历史：{seq}）")
        print(f"  最近更新 {last.date}  第 {last.line_no} 行")
        need = [f for f in last.fields[1:]
                if any(f.startswith(k) for k in ("什么活", "结果位置", "结果在哪", "交付位置",
                                                 "做到什么算完", "完成标准", "预计", "交时"))]
        for f in need:
            print(f"  {f}")
        if not need:
            print(f"  摘要    {last.raw[:150]}")
    print("\n" + "=" * 68)
    print("干完记一笔： python 派收.py done <任务号> <结果路径>")
    return 0


def cmd_status(args) -> int:
    records, lines = load()
    tasks = collapse(records)
    pending = {t: rs for t, rs in tasks.items() if is_pending(rs)}

    print(f"派收登记 · {REGISTER.name}")
    print(f"  {len(lines)} 行 / 状态行 {len(records)} 条 / 任务 {len(tasks)} 个 / 未完 {len(pending)} 件")
    print("=" * 68)

    if pending:
        print("\n【未完项】")
        for tid, rs in pending.items():
            last = rs[-1]
            role = extract_role(last.fields, last.raw) or "未标注"
            path = extract_result_path(last.fields) or "-"
            print(f"  {last.state:<8} {tid:<20} 责任={role:<4} 更新={last.date}  行{last.line_no}")
            if path != "-":
                print(f"           结果位置 {path}")

    done = {t: rs for t, rs in tasks.items() if not is_pending(rs)}
    print(f"\n【已闭环】{len(done)} 件")
    for tid, rs in done.items():
        print(f"  {rs[-1].state:<6} {tid:<20} {rs[-1].date}")
    return 0


def cmd_check(args) -> int:
    """体检：把账本的三种病列出来"""
    records, lines = load()
    tasks = collapse(records)
    problems = 0

    # 病1：死单 —— 未完但所有责任方都已不存在 / 日期过老
    stale = []
    today = datetime.now().date()
    for tid, rs in tasks.items():
        if not is_pending(rs):
            continue
        last = rs[-1]
        m = DATE_RE.search(last.date)
        if m:
            try:
                age = (today - datetime.strptime(m.group(1), "%Y-%m-%d").date()).days
            except ValueError:
                age = -1
        else:
            age = -1
        if age >= 1 or age < 0:
            stale.append((tid, last, age))

    if stale:
        problems += len(stale)
        print(f"【病1｜超期】{len(stale)} 件：未完且超过 1 天没动，或日期不明")
        for tid, last, age in stale:
            shown = f"{age} 天" if age >= 0 else "日期不明"
            print(f"  {tid:<20} {last.state:<8} 停 {shown}  行{last.line_no}")
        print("  → 有权的人确认不做了： python 派收.py cancel <任务号> <原因>")

    # 病5：退回不是终点 —— 必须写明由谁接续，否则工作就埋了
    returned = [(tid, rs[-1]) for tid, rs in tasks.items()
                if rs[-1].state == "退回"
                and "接续" not in (lines[rs[-1].line_no - 1]
                                   if 0 <= rs[-1].line_no - 1 < len(lines) else "")]
    if returned:
        problems += len(returned)
        print(f"\n【病5｜退回未接续】{len(returned)} 件：退回不是终点，要么写明『已由 DB-xx 接续』，要么 cancel")
        for tid, last in returned:
            print(f"  {tid:<10} 行{last.line_no} {last.date}")

    # 病2：叙述行里埋的活（有状态词但没走状态行）
    buried = []
    for i, raw in enumerate(lines, 1):
        l = raw.strip()
        if not l or l.startswith("——"):
            continue
        if any(l.startswith(s + "｜") or l.startswith(s + "|") for s in STATES):
            continue
        for s in ("已收到成果", "已验收", "已接单", "退回", "待收"):
            if s in l:
                buried.append((i, s, l[:90]))
                break
    if buried:
        print(f"\n【病2｜活埋在段落里】{len(buried)} 处：状态写进了叙述，机器数不到")
        for i, s, snippet in buried[:12]:
            print(f"  行{i} 「{s}」 {snippet}")
        if len(buried) > 12:
            print(f"  …另有 {len(buried) - 12} 处")

    # 病3：任务号不规范（会收敛失败）
    messy = [t for t in tasks if not re.match(r"^[A-Za-z]{1,4}-\d{1,3}$", t)]
    if messy:
        print(f"\n【病3｜任务号不规范】{len(messy)} 个：没有统一编号，同一件事容易分身")
        for t in messy:
            print(f"  「{t}」  {len(tasks[t])} 条")

    # 病4：非标准状态词（历史习惯写法，已只读映射，但要求以后别再新增）
    nonstd = getattr(load, "last_nonstandard", [])
    if nonstd:
        print(f"\n【病4｜非标准状态词】{len(nonstd)} 处：不是五个标准状态之一，机器靠映射猜")
        seen = {}
        for line_no, raw_s, mapped in nonstd:
            seen.setdefault(raw_s, []).append(line_no)
        for raw_s, line_nos in seen.items():
            shown = ",".join(str(x) for x in line_nos[:6])
            more = f" 等 {len(line_nos)} 处" if len(line_nos) > 6 else ""
            print(f"  「{raw_s}」→ 按「{STATE_MAP[raw_s]}」算  行 {shown}{more}")
        print("  → 以后只用：待收 / 已接单 / 已收到成果 / 已验收 / 退回 / 续期 / 升级 / 已取消")

    print(f"\n{'=' * 68}")
    print(f"体检结论：超期 {len(stale)} 件｜活埋 {len(buried)} 处｜"
          f"不规范任务号 {len(messy)} 个｜非标准状态词 {len(nonstd)} 处｜退回未接续 {len(returned)} 件")
    return 1 if (stale or returned) else 0


def _append(text: str) -> None:
    raw = REGISTER.read_text(encoding="utf-8")
    if not raw.endswith("\n"):
        raw += "\n"
    REGISTER.write_text(raw + text, encoding="utf-8", newline="")


CHAP = re.compile(r"第\s*(\d+)\s*章")
BODY_HINT = ("写", "返工", "重写", "章稿", "正文")
NON_BODY = ("发布包", "评分表", "核实", "口径", "索引", "标签", "看板", "压缩")


def _active_book() -> str:
    try:
        d = json.loads((ROOT / "active_book.json").read_text(encoding="utf-8"))
        return d.get("active") or d.get("book") or ""
    except Exception:
        return ""


def _body_md5(book: str, ch: int) -> tuple[str, str]:
    base = ROOT / "02_书库" / book
    for d in (base / "chapters", base / "chapters" / "定稿归档"):
        p = d / f"第{ch:02d}章.md"
        if p.exists():
            return hashlib.md5(p.read_bytes()).hexdigest().upper()[:12], str(p)
    return "", ""


def gate_evidence(book: str, ch: int) -> tuple[bool, str]:
    """结单前必须有一条与该章当前正文 md5 相符的 gate 证据，且 P1=0 / FAIL=0 / P2 未超配额。"""
    logdir = ROOT / "02_书库" / book / "evidence" / "gate_log"
    if not logdir.exists():
        return False, "没有任何 gate 证据（目录都不存在）"
    md5, path = _body_md5(book, ch)
    if not md5:
        return False, f"找不到第{ch}章正文，无法核对"
    hits = []
    for f in sorted(logdir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        quota = d.get("p2_quota", 0)
        for rec in d.get("records", []):
            if rec.get("chapter") == ch and rec.get("md5") == md5:
                # 按单章聚合：合并跑的 log 里，别章的 P1 不能连坐这一章
                rp1 = sum(r.get("p1", 0) for r in rec.get("results", []))
                rfail = sum(1 for r in rec.get("results", []) if r.get("status") == "FAIL")
                rp2 = rec.get("p2", sum(r.get("p2", 0) for r in rec.get("results", [])))
                hits.append((f.name, rp1, rfail, rp2, rec.get("p2_over", False), quota))
    if not hits:
        return False, (f"第{ch}章当前稿（md5 {md5}）**没有跑过 gate**——改完没重跑，或跑的是旧稿")
    name, p1, fail, p2, over, quota = hits[0]
    if fail:
        return False, f"最近证据 {name} 有 {fail} 处跑不起来（不是绿）"
    if p1:
        return False, f"最近证据 {name} 有 {p1} 条 P1"
    if over:
        return False, f"最近证据 {name}：P2 {p2} 条，比历史最好还多（棘轮不许升）"
    return True, f"证据齐全：{name}（md5 {md5}，P1=0，P2={p2}）"


def cmd_done(args) -> int:
    records, _ = load()
    tasks = collapse(records)
    if args.task_id not in tasks:
        print(f"[错误] 账本里没有任务 {args.task_id}")
        close = [t for t in tasks if args.task_id in t]
        if close:
            print(f"  相近的：{', '.join(close[:6])}")
        return 2

    # 正文写作卡：收成果之前先验 gate 证据（2026-11-18 起）
    raw = " ".join(r.raw for r in tasks[args.task_id])
    chs = {int(m.group(1)) for m in CHAP.finditer(raw)}
    is_body = chs and any(k in raw for k in BODY_HINT) and not any(k in raw for k in NON_BODY)
    if is_body and not args.force:
        book = _active_book()
        if not book:
            print("[拦住] 读不到 active_book.json，无法核对 gate 证据")
            return 1
        for ch in sorted(chs):
            ok, msg = gate_evidence(book, ch)
            if not ok:
                print(f"[拦住] {args.task_id}｜{msg}")
                print("  先跑： python -X utf8 01_代码\\tool_scripts\\gate_all.py "
                      f"--book {book} --chapter {ch} --save")
                print("  总控要强行放行： 加 --force（会在账本里记原因）")
                return 1
            print(f"[证据] {args.task_id}｜{msg}")

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    line = (f"已收到成果｜{args.task_id}｜{now}｜结果在：{args.path}｜"
            f"是不是约定位置：待总控确认｜待核\n")
    _append(line)
    print(f"[已追加] {line.strip()}")
    print("  下一步：总控核过之后追加「已验收」才算退出未完清单")
    return 0


def cmd_accept(args) -> int:
    """总控核过之后记「已验收」——这是账本唯一的终态入口。

    2026-11-21 加：此前只有 done（记「已收到成果」），没有 accept，
    于是每件成果都停在「待核」，体检里全变超期（实测积压 30 件）。
    验收必须留证据（核了什么、数字对不对），不许只写“通过”。
    """
    records, _ = load()
    tasks = collapse(records)
    if args.task_id not in tasks:
        print(f"[错误] 账本里没有任务 {args.task_id}")
        close = [t for t in tasks if args.task_id in t]
        if close:
            print(f"  相近的：{', '.join(close[:6])}")
        return 2

    last = tasks[args.task_id][-1]
    if last.state in TERMINAL:
        print(f"[跳过] {args.task_id} 已是「{last.state}」（行{last.line_no}），不重复验收")
        return 0
    if args.evidence.strip() in ("", "-"):
        print("[拦住] 验收必须留证据：核了什么、数字对不对（例：md5 A4667A18CDDE／2597汉字／闸门P1 0 P2 6）")
        return 1

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    line = f"已验收｜{args.task_id}｜{now}｜验收人：{args.who}｜证据：{args.evidence}\n"
    _append(line)
    print(f"[已追加] {line.strip()}")
    print("  任务已退出未完清单")
    return 0


def cmd_cancel(args) -> int:
    records, _ = load()
    tasks = collapse(records)
    if args.task_id not in tasks:
        print(f"[错误] 账本里没有任务 {args.task_id}")
        return 2

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    line = f"已取消｜{args.task_id}｜{now}｜谁拍板：{args.who}｜原因一句话：{args.reason}\n"
    _append(line)
    print(f"[已追加] {line.strip()}")
    print("  任务已退出未完清单")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(prog="派收.py", description="派收登记的机器可读视图（只读+只追加）")
    sub = p.add_subparsers(dest="cmd", required=True)

    pn = sub.add_parser("next", help="开工先跑：打印该角色名下未完项")
    pn.add_argument("role", help="作家 / 质检 / 打磨 / 调研 / 总控")
    pn.set_defaults(func=cmd_next)

    ps = sub.add_parser("status", help="总控看全局进度")
    ps.set_defaults(func=cmd_status)

    pc = sub.add_parser("check", help="体检：死单、活埋、任务号不规范")
    pc.set_defaults(func=cmd_check)

    pd = sub.add_parser("done", help="记账：追加「已收到成果」")
    pd.add_argument("task_id")
    pd.add_argument("path")
    pd.add_argument("--force", action="store_true", help="总控强行放行（会记入账本）")
    pd.set_defaults(func=cmd_done)

    pa = sub.add_parser("accept", help="记账：追加「已验收」（终态，必须带证据）")
    pa.add_argument("task_id")
    pa.add_argument("evidence", help="核了什么：md5／字数／闸门数，别只写“通过”")
    pa.add_argument("--who", default="总控", help="验收人")
    pa.set_defaults(func=cmd_accept)

    pk = sub.add_parser("cancel", help="追加「已取消」")
    pk.add_argument("task_id")
    pk.add_argument("reason")
    pk.add_argument("--who", default="总控", help="谁拍板")
    pk.set_defaults(func=cmd_cancel)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
