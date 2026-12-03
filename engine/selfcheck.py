#!/usr/bin/env python
"""novel_engine 开工自检（只读，不改任何状态/文件）

用途：总控每次开工第一条命令，一屏贴出「当前书 / 各章状态 / 注入齐不齐 / 台账对不对 / 哪几处脱节」。

用法：
    & $py 01_引擎\\selfcheck.py
    & $py 01_引擎\\selfcheck.py --book 我在南梁写死法

不做什么：不写 pipeline、不跑 gate、不改正文、不落任何文件。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from paths import PATHS  # 2026-11-30 目录治理：路径统一出口

ENGINE = Path(__file__).resolve().parent
ROOT = ENGINE.parent
BOOKS = ROOT / "02_书库"
STATE = ROOT / "04_状态" / "pipeline.json"
CFG = ROOT / "03_配置" / "books.json"
LEDGER = ROOT / "98_归档" / "封版md5台账.json"
sys.path.insert(0, str(ENGINE))

# 薄件下限（与交接文档 §十五 口径一致）：字节数低于此值视为「料薄，写作会缺手感」
THIN = {
    "materials/正面样本.md": 2900,
    "materials/style_fingerprint.json": 600,
    "materials/narrative_momentum.json": 1500,
}
ROLES = ("writer", "qc", "reviser", "researcher", "control", "auditor", "agent")


def md5(p: Path) -> str:
    # 统一大写：封版台账与 pipeline steps 存的都是大写，混用会全量误报「被改过」
    return hashlib.md5(p.read_bytes()).hexdigest().upper()


def hz(p: Path) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", p.read_text(encoding="utf-8")))


def load(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def chapter_files(book_dir: Path, n: int):
    # 2026-11-26 C37：先问统一取稿入口（章目录稿也算稿，否则自检会报「无稿」假红）
    work = None
    try:
        from chapter_locator import locate as _locate   # selfcheck 已在 sys.path 放 ENGINE
        work = _locate(book_dir, int(n))
    except Exception:  # noqa: BLE001
        work = None
    if work is None:
        work = book_dir / "chapters" / f"第{n:02d}章.md"
    arch = book_dir / "chapters" / "定稿归档" / f"第{n:02d}章.md"
    return work, arch


def ctx_paths(book_dir: Path, role: str, chapter: int | None):
    """把 CTX_FILES 展开成实际路径（{vol} 按章算卷；chapter_cast 按章档优先）。"""
    import roles
    out = []
    vol = 1
    try:
        vol = roles._current_volume(book_dir, chapter)  # noqa: SLF001
    except Exception:
        pass
    for rel0 in roles.CTX_FILES.get(role, []):
        rel = rel0.replace("{vol}", str(vol))
        p = book_dir / rel
        if rel == "canon/chapter_cast.md" and chapter:
            per = book_dir / "canon" / f"chapter_cast_第{chapter:02d}章.md"
            if per.is_file():
                p = per
        if not p.is_file():
            alt = roles._fallback_versioned(book_dir, rel)  # noqa: SLF001
            if alt is not None:
                p = alt
        out.append(p)
    return out


def seal_registry(book_dir: Path) -> dict:
    """书内封版机器账（seal.py 写）。没有则回退到 98_归档 的旧账（人手维护，标 legacy）。"""
    p = book_dir / "封版台账.json"
    if p.is_file():
        return (load(p, {}) or {}).get("sealed") or {}
    return {}


def main() -> int:
    ap = argparse.ArgumentParser(description="novel_engine 开工自检（只读）")
    ap.add_argument("--book", default="", help="只看某本书；省略则看全部")
    a = ap.parse_args()

    cfg = load(CFG, {"books": {}}).get("books", {})
    pipe = load(STATE, {"chapters": {}}).get("chapters", {})
    ledger = load(LEDGER, {})
    active = ""
    reg = ROOT / "active_book.json"
    if reg.is_file():
        active = load(reg, {}).get("active", "")

    books = list(cfg.keys())
    if a.book:
        books = [b for b in books if b == a.book] or books

    problems = []
    print(f"[自检] novel_engine｜{len(books)} 本在册｜active_book={active or '（无）'}")

    for b in books:
        bd = BOOKS / b
        lo, hi = (cfg.get(b, {}).get("word_range") or [0, 10**9])
        print(f"\n== {b}｜字数区间 {lo}-{hi} ==")
        print("  章  状态        工作位           归档            台账")
        print("      （台账 ✓=账稿一致 ·=有账无归档(撤封/未归档) 撤=已撤封 —=无账 ✗=归档被改）")
        sreg = seal_registry(bd)
        for n in range(1, 9):
            key = f"{b}::第{n}章"
            st = (pipe.get(key) or {}).get("status", "—")
            work, arch = chapter_files(bd, n)
            w = f"{md5(work)[:8]}/{hz(work)}字" if work.is_file() else "无稿"
            g = f"{md5(arch)[:8]}/{hz(arch)}字" if arch.is_file() else "无"
            _rec = sreg.get(key) or {}
            led = str(_rec.get("md5") or (ledger.get(key) or {}).get("md5") or "").upper()
            _am = md5(arch) if arch.is_file() else ""
            if _rec.get("revoked") and not _am:
                ok = "撤"
            else:
                ok = ("✓" if (_am and led and (_am.startswith(led) or led.startswith(_am)))
                      else ("·" if (led and not _am) else ("—" if not led else "✗")))
            print(f"  {n:<3} {st:<11} {w:<16} {g:<15} {ok}")

            if not work.is_file() and st in ("REVISION", "DRAFTING"):
                problems.append(f"{key} 状态 {st} 但工作位无稿 → 返修前先 --checkout {n}")
            if work.is_file() and not (lo <= hz(work) <= hi):
                problems.append(f"{key} 汉字 {hz(work)} 越区间 {lo}-{hi}")
            if arch.is_file() and led and not (_am.startswith(led) or led.startswith(_am)):
                problems.append(f"{key} 归档 md5 与封版台账不符（归档被改过）")

            # 状态/证据与正文是否同一版
            steps = (pipe.get(key) or {}).get("steps") or {}
            step_md5 = {v.get("md5") for v in steps.values() if v.get("md5")}
            if work.is_file() and step_md5 and md5(work)[:12] not in {m[:12] for m in step_md5}:
                problems.append(f"{key} 工作位 md5 {md5(work)[:8]} 与 steps 记录的 {sorted(x[:8] for x in step_md5)} 不一致（状态没跟上稿）")

        # 注入齐不齐
        print("  注入：", end="")
        for r in ROLES:
            ps = ctx_paths(bd, r, 4)  # 以第4章档展开（最常审的一章）
            miss = [p for p in ps if not p.is_file()]
            thin = [p for p in ps if p.is_file() and p.name in {Path(k).name for k in THIN}
                    and p.stat().st_size < THIN[next(k for k in THIN if Path(k).name == p.name)]]
            flag = "" if not miss and not thin else f"(缺{len(miss)}薄{len(thin)})"
            print(f"{r}{len(ps)-len(miss)}/{len(ps)}{flag}", end="  ")
            for p in miss:
                problems.append(f"{b} 注入缺件[{r}] {p.relative_to(bd).as_posix()}")
            for p in thin:
                problems.append(f"{b} 料薄[{r}] {p.relative_to(bd).as_posix()} {p.stat().st_size}B")
        print()

        # 伏笔口径（书级，2026-11-26 第28查同源）：回收点落在没有卷纲的卷，
        # 就是「线埋了、回收的地方还不存在」。放在开工自检里，每次开工都看得见。
        try:
            _checks = str(ENGINE / "gates" / "checks")
            if _checks not in sys.path:
                sys.path.insert(0, _checks)
            import foreshadow_check as _fc
            _iss, _n = _fc.collect(b, None)
            _p1 = [x for x in _iss if x["level"] == "P1"]
            _p2 = [x for x in _iss if x["level"] == "P2"]
            print(f"  伏笔：{_n} 条｜P1 {len(_p1)}｜P2 {len(_p2)}")
            for x in _p1:
                problems.append(f"{b} {x['msg']}")
            for x in _p2:
                problems.append(f"{b} 提示｜{x['msg']}")
        except Exception as e:  # noqa: BLE001
            print("  伏笔：未检")
            problems.append(f"{b} 伏笔检查跑不起来（{type(e).__name__}: {e}）")

        # 调研交付（书级，2026-11-26）：派单台账／回执探针／条数下限／事件五栏，
        # 与 research_audit.py 同一份判据；开工一屏就能看见「调研交了没有、合不合卡」。
        try:
            import research_audit as _ra
            _cards = sorted((bd / "outlines" / "01_大纲与规划").glob("任务卡_DB-RES-*.md"))
            if _cards:
                _au = _ra.collect(b)
                print(f"  调研：{_au.card_id or '?'}｜P1 {len(_au.p1)}｜P2 {len(_au.p2)}")
                for _s in _au.p1:
                    problems.append(f"{b} 调研交付[P1] {_s}")
                for _s in _au.p2:
                    problems.append(f"{b} 调研提示｜{_s}")
            else:
                print("  调研：无 DB-RES 卡（未派）")
        except Exception as e:  # noqa: BLE001
            print("  调研：未检")
            problems.append(f"{b} 调研交付闸跑不起来（{type(e).__name__}: {e}）")

    # 资产溯源（2026-11-26，C40）：判据是「位置 + 命名」，因为「谁写的」机器不可知。
    # 基线外新增的未归属文件一律进异常 —— 不靠谁记得别乱落盘，跑一次就现形。
    try:
        import tree_audit as _ta
        _d = _ta.scan()
        _new = _ta.new_strays(_d["strays"])
        print(f"  资产：{len(_d['rows'])} 个文件｜未归属 {len(_d['strays'])}"
              f"｜新增 {len(_new)}｜备份件 {len(_d['baks'])}")
        for _p in _new[:8]:
            problems.append(f"未归属新增文件 {_p}（归到流程目录，或移进 90_未归属/）")
        # 备份件只许待在 98_归档/ 下（2026-11-26）：每个脚本各自 with_suffix('.bak') 的结果，
        # 就是真源目录（canon/、03_配置/）里越跑越脏。这里把「98_归档 之外的 .bak」直接报异常，
        # 不靠人记得清，也不靠下一个脚本记得把备份写对地方。
        _bad_bak = [b for b in _d["baks"]
                    if not str(b).replace("\\", "/").startswith("98_归档/")]
        for _b in _bad_bak[:8]:
            problems.append(f"备份件落在真源目录 {_b}（备份一律进 98_归档/覆盖前 或 98_归档/backup）")
        # 只查「卡」与「细纲」：这两类文本的 md5 会被写进派单/回执/派收登记，逐字节比对，
        # 行尾一变就全线对不上。正文不受此限（历史稿本就可能是 CRLF，改了行尾反而让封版 md5 失效）。
        _crlf = []
        _bkname = (a.book or active or (books[0] if books else ""))
        _bk = ROOT / "02_书库" / _bkname       # 注意：ENGINE 是 01_引擎，书库在 ROOT 下
        if not _bk.is_dir():
            problems.append(f"行尾哨兵跑不了：书库不存在 {_bk}（判据没拿到＝异常，不是跳过）")
        for _pat in ("chapters/**/任务卡.md", "outlines/**/细纲_第*.md", "chapters/**/回执_*.md"):
            for _f in _bk.glob(_pat):
                try:
                    if b"\r\n" in _f.read_bytes():
                        _crlf.append(str(_f.relative_to(_bk)).replace("\\", "/"))
                except OSError:
                    pass
        for _p in _crlf[:8]:
            problems.append(f"行尾是 CRLF：{_p}（卡/细纲/回执只能用 LF，PS -Raw 回写会静默改 md5）")
    except Exception as e:  # noqa: BLE001
        print("  资产：未检")
        problems.append(f"资产盘点跑不起来（{type(e).__name__}: {e}）")

    # 字数口径漂移哨兵（2026-11-26，C39 收口）：字数只能有一个数——books.json word_range。
    # 判据实现在 word_range_guard（与 card_gate 的派卡前拦截共用一份，别在这里再抄一遍正则）。
    # 实账：book.json 写 2600/3100、范式真源写 2600—3100、两份细纲也写 2600–3100，
    # 而 books.json 是 2200—2500，book_audit 曾按 book.json 判 chars_ok（两把尺子量同一章）。
    # 豁免：历史决议/流水账（共识.json、ledger.md、evidence/evidence_archive）不扫——那是当时的事实，
    # 改它等于伪造历史；只扫「现在还要被照抄的活口径文件」。
    try:
        import word_range_guard as _wrg
        _bkname = (a.book or active or (books[0] if books else ""))
        _bd = BOOKS / _bkname
        _targets = [
            _bd / "outlines" / "00_元数据" / "book.json",
            _bd / "canon" / "style_bind.json",
            _bd / "outlines" / "01_大纲与规划" / "总纲_定稿.md",
            _bd / "outlines" / "01_大纲与规划" / "立项表.md",
            _bd / "bible" / "风格范式.md",
            _bd / "bible" / "写作知识.md",
        ]
        _targets += sorted(_bd.glob("outlines/**/细纲_第*.md"))
        _targets += sorted(_bd.glob("chapters/**/任务卡.md"))
        # 引擎级的「范式真源」也是活口径：style_bind 指到哪个范式文件，那个文件的字数表
        # 就是作家照抄的东西（2026-11-26 实测它写着 2600—3100）。
        try:
            _sb = json.loads((_bd / "canon" / "style_bind.json").read_text(encoding="utf-8"))
            _sk = _sb.get("style_skill") or ""
            if _sk:
                _pp = PATHS.style_paradigms / f"{_sk}.md"
                if _pp.is_file():
                    _targets.append(_pp)
                else:
                    problems.append(f"字数口径哨兵：style_bind 指向的范式文件不存在 {_pp}")
        except Exception:  # noqa: BLE001
            pass
        _rows = _wrg.scan_files(_bkname, _targets)
        if _wrg.get_range(_bkname) is None:
            problems.append(f"字数口径哨兵跑不了：{_bkname} 在 books.json 里没有 word_range")
        print(f"  字数口径：漂移 {len(_rows)} 处（真源 books.json {_wrg.get_range(_bkname)}）")
        for _p, _ln, _why in _rows[:8]:
            problems.append(f"字数口径漂移｜{_p} 第{_ln}行 {_why}（口径只许引 books.json word_range）")
    except Exception as e:  # noqa: BLE001
        print("  字数口径：未检")
        problems.append(f"字数口径哨兵跑不起来（{type(e).__name__}: {e}）")

    # C51 配置一致性（2026-11-26）：同一字段两处配置，代码读错一处就静默错判。
    # 前车之鉴：字数 book.json 2600/3100 vs books.json 2200—2500 → book_audit 按错尺判 chars_ok。
    # 这里把「书级元数据 vs 中央配置」逐字段比一遍，谁不一样就报，不等下一次撞车。
    try:
        _cfg_books = cfg or {}
        _bad_cfg = []
        for _b in ((a.book,) if a.book else tuple(books)):
            _bd2 = BOOKS / _b
            _bj = _bd2 / "outlines" / "00_元数据" / "book.json"
            _bc = _cfg_books.get(_b) or {}
            if not _bj.is_file():
                continue
            try:
                _jd = json.loads(_bj.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                _bad_cfg.append(f"{_b} book.json 读不了（判据拿不到＝异常）")
                continue
            _wr2 = (_bc.get("word_range") or [])
            _s = _jd.get("settings") or {}
            if len(_wr2) == 2 and (_s.get("word_min") != _wr2[0] or _s.get("word_max") != _wr2[1]):
                _bad_cfg.append(f"{_b} book.json settings 字数 {_s.get('word_min')}/{_s.get('word_max')}"
                                f" ≠ books.json word_range {_wr2[0]}—{_wr2[1]}")
            for _k, _jk in (("volumes", "volume_count"), ("chapters_per_volume", "chapters_per_volume")):
                if _bc.get(_k) is not None and _jd.get(_jk) is not None and int(_bc[_k]) != int(_jd[_jk]):
                    _bad_cfg.append(f"{_b} book.json {_jk}={_jd[_jk]} ≠ books.json {_k}={_bc[_k]}")
            # Q-006（2026-11-26）：p2_max / target_words / frozen_* 的唯一真源＝03_配置/books.json。
            # book.json 同名格一律废止（置 0 或删）。这里逐格判两件事：
            #   值不一致 = 反造（有人绕过真源改了下游）；值一致但非 0 = 未废止（双源还在，下一次必撞）。
            _tw_cfg = _bc.get("target_words")
            if _tw_cfg is not None:
                if "target_words" not in _jd:
                    _bad_cfg.append(f"{_b} book.json 缺 target_words 废止格"
                                    f"（真源 books.json target_words={_tw_cfg}；缺了等于旧读端还能读到实数）")
                else:
                    _tw_j = int(_jd.get("target_words") or 0)
                    if _tw_j and _tw_j != int(_tw_cfg):
                        _bad_cfg.append(f"{_b} book.json target_words={_tw_j} ≠ books.json target_words={_tw_cfg}"
                                        f"（反造：真源只在 books.json）")
                    elif _tw_j:
                        _bad_cfg.append(f"{_b} book.json target_words={_tw_j} 与真源同值但仍写实数"
                                        f"（应废止置 0；双源留着，改一处必撞）")
            _pm_cfg = _bc.get("p2_max")
            if _pm_cfg is not None and "p2_max" in _jd:
                _pm_j = int(_jd.get("p2_max") or 0)
                if _pm_j != int(_pm_cfg):
                    _bad_cfg.append(f"{_b} book.json p2_max={_pm_j} ≠ books.json p2_max={_pm_cfg}"
                                    f"（反造：真源只在 books.json）")
                elif _pm_j:
                    _bad_cfg.append(f"{_b} book.json 仍写 p2_max={_pm_j}（应废止置 0 或删）")
            if "frozen_chapters" in _jd or "frozen_reason" in _jd:
                _fz_j = [int(x) for x in (_jd.get("frozen_chapters") or [])]
                _fz_c = [int(x) for x in (_bc.get("frozen_chapters") or [])]
                if _fz_j != _fz_c:
                    _bad_cfg.append(f"{_b} book.json frozen_chapters={_fz_j} ≠ books.json frozen_chapters={_fz_c}"
                                    f"（反造：冻结名单真源只在 books.json）")
                else:
                    _bad_cfg.append(f"{_b} book.json 仍留着 frozen_* 格（应删；真源只在 books.json）")
        print(f"  配置一致性：打架 {len(_bad_cfg)} 处")
        for _x in _bad_cfg[:6]:
            problems.append(f"配置双源打架｜{_x}（真源＝03_配置/books.json）")
    except Exception as e:  # noqa: BLE001
        print("  配置一致性：未检")
        problems.append(f"配置一致性哨兵跑不起来（{type(e).__name__}: {e}）")

    # C52 前置件引号（2026-11-26）：细纲/卡/回执也不许直角引号「」与 ASCII 直引号。
    # 实账：总控1 写第3章时细纲 30 对、卡 16 对全用直角引号，card_gate 五项全过、selfcheck 0 条，
    # 靠人眼看见才手改。分档：卡已派单的历史件只提示（改它会废 md5/指纹），未派单的进异常。
    try:
        _q_rows, _q_legacy = [], []
        _bkname2 = (a.book or active or (books[0] if books else ""))
        _bd3 = BOOKS / _bkname2
        import receipt as _rc5
        for _f in list(_bd3.glob("outlines/**/细纲_第*.md")) + list(_bd3.glob("chapters/**/任务卡.md")) \
                + list(_bd3.glob("chapters/**/回执_*.md")):
            try:
                _tx = _f.read_text(encoding="utf-8")
            except OSError:
                continue
            _n_bad = sum(_tx.count(c) for c in "「」『』") + _tx.count('"')
            if not _n_bad:
                continue
            _ch = 0
            import re as _re5
            _m5 = _re5.search(r"第(\d+)章", _f.as_posix())
            if _m5:
                _ch = int(_m5.group(1))
            _disp = False
            if _ch:
                try:
                    _disp = bool(_rc5._dispatch_card(_bkname2, _ch, "writer"))
                except Exception:  # noqa: BLE001
                    _disp = False
            _row = f"{_f.relative_to(_bd3).as_posix()} 共 {_n_bad} 处直角/ASCII 引号"
            (_q_legacy if _disp else _q_rows).append(_row)
        print(f"  前置件引号：待改 {len(_q_rows)} 件｜历史件只提示 {len(_q_legacy)} 件")
        for _x in _q_rows[:6]:
            problems.append(f"前置件用了直角/ASCII 引号｜{_x}（未派单，改中文弯引号“”）")
    except Exception as e:  # noqa: BLE001
        print("  前置件引号：未检")
        problems.append(f"前置件引号哨兵跑不起来（{type(e).__name__}: {e}）")

    # 取稿入口棘轮（2026-11-26 C37 收口）：不许任何脚本再自拼 chapters 正文路径。
    # 病根：18 个检查器各抄一份取稿表，第1章稿进章目录后集体判「缺正文」→ 18 条假 P1。
    # 那批改完了，但「下一个写检查器的人还会再抄一份」——所以判据进代码：每跑自检一次，
    # 有未登记的自拼路径就报出来（豁免登记在 03_配置/locator_exempt.json，理由与签批都在那件里）。
    try:
        import audit_locator as _al
        _r = _al.scan()
        print(f"  取稿入口：未登记 {len(_r['hits'])} 个文件（豁免 {_r['allow']} 个已登记）")
        for _q in (_r.get("problems") or []):
            problems.append(f"豁免登记件不合格：{_q}（只许登记在 03_配置/locator_exempt.json）")
        for _h in _r["hits"][:6]:
            problems.append(f"取稿没走统一入口：{_h['file']} 行 {_h['lines'][:6]}"
                            f"（改 from chapter_locator import locate，或登记进 03_配置/locator_exempt.json）")
    except Exception as e:  # noqa: BLE001
        print("  取稿入口：未检")
        problems.append(f"取稿入口棘轮跑不起来（{type(e).__name__}: {e}）")

    # md5 位宽哨兵（2026-11-26）：`hexdigest().upper()[:12]` 在 12 个文件里各写一遍（14 处），
    # 手写没出事，出事的是**位宽写错**——写成 [:10]/[:16] 时台账、派单、回执的指纹会静默对不上。
    # 口径统一在 engine_io.md5_12()；这里只抓「不是 12 位」的切片，存量 12 位写法不追。
    try:
        _bad_w = []
        # 已登记的非 12 位用法（各自用途不同，不是文件指纹，别硬改）：
        #   audit_assets 8 位 = 内容去重键（只比同一批文件，不跨台账）
        #   checker_determinism 10 位 = 两次运行输出比对，不是文件指纹
        _w_allow = {("audit_assets.py", 8), ("checker_determinism.py", 10)}
        for _p in list(ENGINE.glob("*.py")) + list((ENGINE / "gates").glob("*.py")) \
                + list((ENGINE / "gates" / "checks").glob("*.py")):
            try:
                _t = _p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for _m in re.finditer(r"hexdigest\(\)[^\n]{0,24}\[\s*:\s*(\d+)\s*\]", _t):
                _w = int(_m.group(1))
                _line = _t[_m.start(): _t.find("\n", _m.start())]
                if "sha256" in _line:
                    continue                     # 前缀哈希（16 位）不是文件指纹口径
                if (_p.name, _w) in _w_allow:
                    continue
                if "read_bytes()" in _t[max(0, _m.start() - 80): _m.start()] and _w != 12:
                    _bad_w.append(f"{_p.name}「{_m.group(0).strip()}」")
        print(f"  md5 位宽：非 12 位 {len(_bad_w)} 处")
        for _x in _bad_w[:6]:
            problems.append(f"md5 位宽不是 12：{_x}（指纹口径统一走 engine_io.md5_12）")
    except Exception as e:  # noqa: BLE001
        print("  md5 位宽：未检")
        problems.append(f"md5 位宽哨兵跑不起来（{type(e).__name__}: {e}）")

    # 派活队列（2026-11-26）：队列空 = 有人会干等；有卡住 = 流程断在这。
    # 判据进代码：不靠派单人记得「该补件了」，每次自检都把队列状态摆出来。
    try:
        _q = json.loads((ROOT / "04_状态" / "task_queue.json").read_text(encoding="utf-8")) \
            if (ROOT / "04_状态" / "task_queue.json").is_file() else {"items": []}
        _items = _q.get("items") or []
        _st = {"queued": 0, "claimed": 0, "done": 0, "blocked": 0}
        _stale = []
        for _it in _items:
            _s = _it.get("state", "queued")
            _st[_s] = _st.get(_s, 0) + 1
            if _s == "claimed" and _it.get("claimed_at"):
                try:
                    from datetime import datetime as _dt, timedelta as _td
                    if _dt.now() - _dt.strptime(_it["claimed_at"], "%Y-%m-%d %H:%M:%S") > _td(hours=6):
                        _stale.append(f"{_it.get('id')}（{_it.get('claimed_by')} 领了超 6h）")
                except Exception:  # noqa: BLE001
                    pass
        print(f"  派活队列：待领 {_st['queued']}｜在做 {_st['claimed']}｜卡住 {_st['blocked']}｜完成 {_st['done']}")
        if not _items:
            problems.append("派活队列是空的：没有可领的件，任何人做完手上这件都会站着等 —— 该投件了")
        for _x in _stale:
            problems.append(f"队列卡壳：{_x}（要么催，要么 block 掉换下一件）")
    except Exception as e:  # noqa: BLE001
        print("  派活队列：未检")
        problems.append(f"派活队列读不了（{type(e).__name__}: {e}）")

    print("\n自检项：注入路径／伏笔／调研交付／资产归属／字数口径／配置一致性／前置件引号／取稿入口／md5 位宽 9 项已装；**未装**：语义质量(戏/人物立得住)、跨章连续性语义、读者手感 —— 这三类机器不判，只能人读")
    # C59（2026-11-26）：原来「[异常] N 条」把「提示｜」「调研提示」也数进去——
    # 挂起书的旧提示一多，异常数就虚高，人看不出哪条是真红。提示单列，不进异常计数。
    _tips = [s for s in problems if ("提示｜" in s or "提示|" in s)]
    _hard = [s for s in problems if s not in _tips]
    print(f"\n[异常] {len(_hard)} 条（硬项：判据不过，必须处理）")
    for i, s in enumerate(_hard, 1):
        print(f"  {i}. {s}")
    if not _hard:
        print("  无")
    if _tips:
        print(f"\n[提示] {len(_tips)} 条（有基准/口径缺陷，但不拦活；需人拍是否处理）")
        for i, s in enumerate(_tips, 1):
            print(f"  {i}. {s}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
