"""章节档案：把 canon 里的分散数据装配成「旧稿式档案」。

旧稿档案的真实结构（用户截图 2026-11-30）：
  标题：第1章·第1章诈冒·档案
  对应：[第1章 第1章 诈冒]
  tab：时间线(N) / 数值与物品
  条目（带标签）：梗概 / 变化 / 状态 / 关系 / 位置 / 时间 / 伏笔 / 故事线
  查看原文按钮：在时间线之外单列

数据来源（全部是已有真源，不新造）：
  memory.json            → 梗概（chapter 匹配的 memory 条目）
  character_state.json   → 状态/变化（按章取 state）
  chapter_continuity.json→ 位置/时间
  foreshadow.json        → 伏笔（本章埋/收）
  chapter_cast_第NN章.md → 关系（在场名单）
"""
from __future__ import annotations

import json
import re
from pathlib import Path

TAG_ORDER = ["梗概", "变化", "状态", "关系", "出场人物", "位置", "时间", "伏笔", "故事线", "数值与物品"]


def _items_for(book_root: Path, chapter_no: int | None = None, name: str | None = None) -> list[str]:
    """从 canon/items.json 装配与本章/本角色相关的物件金额期限。查不到返回空列表（不编造）。"""
    data = _load(book_root / "canon" / "items.json")
    if not data:
        return []
    rows = data.get("items") if isinstance(data, dict) else data
    out: list[str] = []
    for it in rows or []:
        if not isinstance(it, dict):
            continue
        owner = _flat(it.get("owner"))
        acq = it.get("acquired") or {}
        state = it.get("state") or {}
        acq_ch = acq.get("chapter") if isinstance(acq, dict) else None
        state_ch = state.get("chapter") if isinstance(state, dict) else None
        seen = state_ch or acq_ch or it.get("last_seen_chapter")
        # 角色过滤：owner 精确匹配，或别名里出现角色名
        if name is not None:
            aliases = [_flat(a) for a in (it.get("aliases") or [])]
            if name not in owner and name not in aliases:
                continue
        # 章节过滤：获得章 / 状态章 / 最后出现章 命中
        if chapter_no is not None:
            hit = any(str(x) == str(chapter_no) for x in (acq_ch, state_ch, seen) if x is not None)
            if not hit:
                continue
        bits: list[str] = []
        if it.get("name"):
            bits.append(f"{_flat(it.get('name'))}（{_flat(it.get('id'))}）")
        if isinstance(acq, dict) and acq_ch:
            bits.append(f"第{acq_ch}章得自{_flat(acq.get('from')) or '?'}（{_flat(acq.get('method'))}）")
        if isinstance(state, dict) and state.get("desc"):
            bits.append(f"第{state_ch or '?'}章状态：{_flat(state.get('desc'))[:100]}")
        if owner:
            bits.append(f"持有：{owner}")
        if bits:
            out.append("｜".join(bits))
    return out


def _load(p: Path):
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


def _flat(v) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, (list, tuple)):
        return "；".join(x for x in (_flat(i) for i in v) if x)
    if isinstance(v, dict):
        return "；".join(f"{k}={_flat(x)}" for k, x in v.items() if _flat(x))
    return str(v)


def build_chapter_archive(book_root: Path, chapter_no: int) -> dict:
    """装配某一章的档案。返回 {title, subject, sections:[{tag, text, source}]}。"""
    canon = book_root / "canon"
    sections: list[dict] = []
    sources: list[str] = []

    # ---------- ① 梗概（memory.json 里 chapter 匹配的条目） ----------
    mem = _load(canon / "memory.json")
    if mem:
        items = mem.get("items") if isinstance(mem, dict) else mem
        hits = []
        for it in items or []:
            try:
                if int(it.get("chapter") or 0) == chapter_no:
                    t = str(it.get("title") or "").strip()
                    c = str(it.get("content") or "").strip()
                    hits.append(f"{t}：{c}" if t else c)
            except (TypeError, ValueError):
                continue
        if hits:
            sections.append({"tag": "梗概", "text": "\n".join(hits), "source": "canon/memory.json"})
            sources.append("memory.json")

    # ---------- ② 状态 / 变化（character_state.json 按章取） ----------
    cs = _load(canon / "character_state.json")
    if cs and isinstance(cs, dict):
        chars = cs.get("characters") or {}
        state_lines: list[str] = []
        change_lines: list[str] = []
        for name, arr in chars.items():
            if not isinstance(arr, list):
                continue
            for rec in arr:
                try:
                    ch = int(rec.get("chapter") or 0)
                except (TypeError, ValueError):
                    continue
                if ch != chapter_no:
                    continue
                st = rec.get("state") or {}
                if isinstance(st, dict):
                    bits = []
                    for k in ("identity", "condition"):
                        if k == "condition" and st.get("changes"):
                            # 变化句单独进“变化”段，避免状态/变化重复同一句
                            continue
                        v = _flat(st.get(k))
                        if v:
                            bits.append(f"{'身份' if k == 'identity' else '处境'}：{v}")
                    knows = st.get("knows")
                    if knows:
                        bits.append("已知：" + _flat(knows))
                    if bits:
                        state_lines.append(f"{name} — " + "｜".join(bits))
                # 变化：优先用正文提取到的真实变化句；不再拿“出场次数”冒充处境变化
                cur_changes = st.get("changes") if isinstance(st, dict) else None
                if isinstance(cur_changes, list) and cur_changes:
                    change_lines.append(
                        f"{name} — 第{ch}章：" + "；".join(str(x) for x in cur_changes[:3])
                    )
        if state_lines:
            sections.append({"tag": "状态", "text": "\n".join(state_lines), "source": "canon/character_state.json"})
            sources.append("character_state.json")
        if change_lines:
            sections.append({"tag": "变化", "text": "\n".join(change_lines), "source": "canon/character_state.json"})

    # ---------- ③ 位置 / 时间（chapter_continuity.json） ----------
    cont = _load(canon / "chapter_continuity.json")
    if cont and isinstance(cont, dict):
        chs = cont.get("chapters") or {}
        rec = chs.get(str(chapter_no)) or chs.get(chapter_no)
        if isinstance(rec, dict):
            places = rec.get("places")
            main_place = rec.get("main_place")
            if main_place or places:
                # places 有重复，去重保序
                uniq: list[str] = []
                for p in places or []:
                    if p not in uniq:
                        uniq.append(str(p))
                txt = (f"主场景：{main_place}｜" if main_place else "") + ("涉及：" + "、".join(uniq) if uniq else "")
                if txt.strip():
                    sections.append({"tag": "位置", "text": txt, "source": "canon/chapter_continuity.json"})
                    sources.append("chapter_continuity.json")
            s, e = rec.get("start"), rec.get("end")
            if s or e:
                sections.append(
                    {"tag": "时间", "text": f"{s or '?'} → {e or '?'}", "source": "canon/chapter_continuity.json"}
                )

    # ---------- ④ 伏笔（本章埋/收） ----------
    # 解析口径走共享出口 load_foreshadow_items：伏笔.md 是人源，json 仅在 md
    # 缺失/stale 时兜底；章纲卡回填的 planted_chapter 在这里一并生效（P2-09/10）。
    from server.services.canon_sync import load_foreshadow_items

    fore_items = load_foreshadow_items(book_root)
    if fore_items:
        lines = []
        fore_source = "canon/伏笔.md" if (canon / "伏笔.md").is_file() else "canon/foreshadow.json"
        for it in fore_items:
            planted = str(it.get("planted_chapter") or "")
            recover = str(it.get("planned_recover_chapter") or it.get("recover_chapter") or "")
            fid = it.get("id") or ""
            content = _flat(it.get("content") or it.get("summary") or it.get("desc"))
            if planted == str(chapter_no):
                lines.append(f"{fid}（埋下）{content[:120]}")
            elif recover == str(chapter_no):
                lines.append(f"{fid}（回收）{content[:120]}")
        if lines:
            sections.append({"tag": "伏笔", "text": "\n".join(lines), "source": fore_source})
            sources.append("foreshadow")

    # ---------- ⑤ 关系（在场名单表格） ----------
    cast_p = canon / f"chapter_cast_第{chapter_no:02d}章.md"
    if cast_p.is_file():
        txt = cast_p.read_text(encoding="utf-8", errors="replace")
        rel_rows: list[str] = []
        identity_rows: list[str] = []
        for line in txt.splitlines():
            m = re.match(r"^\|\s*([^|]+?)\s*\|\s*([A-Z])\s*\|\s*([^|]*)\|", line)
            if not m:
                continue
            name_, level, desc = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
            row = f"{name_}（{level}级）{desc}"
            # P2-11：身份描述不冒充关系，单列「出场人物」段。
            if desc.startswith("身份："):
                identity_rows.append(row)
            else:
                rel_rows.append(row)
        cast_rel = f"canon/chapter_cast_第{chapter_no:02d}章.md"
        if rel_rows:
            sections.append({"tag": "关系", "text": "\n".join(rel_rows), "source": cast_rel})
            sources.append(f"chapter_cast_第{chapter_no:02d}章.md")
        if identity_rows:
            sections.append({"tag": "出场人物", "text": "\n".join(identity_rows), "source": cast_rel})
            sources.append(f"chapter_cast_第{chapter_no:02d}章.md")

    # ---------- ⑥ 数值与物品（canon/items.json 本章相关） ----------
    item_lines = _items_for(book_root, chapter_no=chapter_no)
    if item_lines:
        sections.append({"tag": "数值与物品", "text": "\n".join(item_lines), "source": "canon/items.json"})
        sources.append("items.json")

    # 按 TAG_ORDER 排序
    order = {t: i for i, t in enumerate(TAG_ORDER)}
    sections.sort(key=lambda s: order.get(s["tag"], 99))

    return {
        "ok": True,
        "chapter": chapter_no,
        "title": f"第{chapter_no}章 · 档案",
        "subject": f"第{chapter_no}章",
        "sections": sections,
        "counts": {t: sum(1 for s in sections if s["tag"] == t) for t in TAG_ORDER},
        "sources": sources,
        "empty": len(sections) == 0,
    }


def build_character_archive(book_root: Path, name: str, upto_chapter: int | None = None) -> dict:
    """角色档案：旧稿那种「对应 XXX」+ 状态/变化/关系/位置 条目。"""
    canon = book_root / "canon"
    sections: list[dict] = []
    sources: list[str] = []
    subject_state: dict = {}

    cs = _load(canon / "character_state.json")
    if cs and isinstance(cs, dict):
        arr = (cs.get("characters") or {}).get(name)
        if isinstance(arr, list) and arr:
            recs = []
            for r in arr:
                try:
                    recs.append((int(r.get("chapter") or 0), r.get("state") or {}))
                except (TypeError, ValueError):
                    continue
            recs.sort(key=lambda x: x[0])
            if upto_chapter is not None:
                recs = [r for r in recs if r[0] <= upto_chapter]
            if recs:
                last_ch, last_st = recs[-1]
                subject_state = {"chapter": last_ch, "state": last_st}
                bits = []
                for k, label in (("identity", "身份"), ("condition", "处境")):
                    if k == "condition" and last_st.get("changes"):
                        continue
                    v = _flat(last_st.get(k))
                    if v:
                        bits.append(f"{label}：{v}")
                knows = last_st.get("knows")
                if knows:
                    bits.append("已知：" + _flat(knows))
                if bits:
                    sections.append(
                        {
                            "tag": "状态",
                            "text": f"截至第{last_ch}章｜" + "｜".join(bits),
                            "source": "canon/character_state.json",
                        }
                    )
                    sources.append("character_state.json")

                # 变化：逐章展示正文提取到的真实变化句；没有就不写，不用次数凑
                diffs = []
                for ch1, s1 in recs:
                    changes = s1.get("changes") if isinstance(s1, dict) else None
                    if isinstance(changes, list):
                        for c in changes[:3]:
                            diffs.append(f"第{ch1}章：{c}")
                if diffs:
                    sections.append(
                        {"tag": "变化", "text": "\n".join(diffs[:20]), "source": "canon/character_state.json"}
                    )

    # 关系（从 asset_relations 之外的静态来源：cast 名单共现）
    cast_hits = []
    for p in sorted(canon.glob("chapter_cast_第*章.md")):
        txt = p.read_text(encoding="utf-8", errors="replace")
        if name in txt:
            m = re.search(r"第(\d+)章", p.name)
            if m:
                cast_hits.append(int(m.group(1)))
    if cast_hits:
        sections.append(
            {
                "tag": "关系",
                "text": f"出场章节：第{'、'.join(map(str, cast_hits[:20]))}章",
                "source": "canon/chapter_cast_*.md",
            }
        )
        sources.append("chapter_cast_*.md")

    # 声纹/触发（characters.json）
    cj = _load(canon / "characters.json")
    if cj:
        for c in (cj.get("characters") if isinstance(cj, dict) else cj) or []:
            if str(c.get("id") or "").strip() == name:
                voice = _flat(c.get("voice"))
                trig = _flat(c.get("trigger"))
                bits = []
                if voice:
                    bits.append(f"声纹：{voice}")
                if trig:
                    bits.append(f"触发：{trig}")
                if bits:
                    sections.append(
                        {"tag": "状态", "text": "｜".join(bits), "source": "canon/characters.json"}
                    )
                break

    # 数值与物品（角色持有）
    item_lines = _items_for(book_root, name=name)
    if item_lines:
        sections.append({"tag": "数值与物品", "text": "\n".join(item_lines), "source": "canon/items.json"})
        sources.append("items.json")

    order = {t: i for i, t in enumerate(TAG_ORDER)}
    sections.sort(key=lambda s: order.get(s["tag"], 99))

    return {
        "ok": True,
        "title": f"{name} · 档案",
        "subject": f"{name}",
        "sections": sections,
        "subject_state": subject_state,
        "sources": sources,
        "empty": len(sections) == 0,
    }


def build_whole_archive(book_root: Path) -> dict:
    """全书档案（旧稿目录工具行「全书档案」弹窗：现状/随章变化/数值 3 tab）。

    复用 build_character_archive 逐角色装配，按 tag 分装到三栏；不新造数据。
    只收有档案数据的角色（empty=False），避免空条目刷屏。
    """
    canon = book_root / "canon"
    names: list[str] = []

    # 角色全集：characters.json（id）+ character_state.json（有滚动状态的人）
    cj = _load(canon / "characters.json")
    if cj:
        for c in (cj.get("characters") if isinstance(cj, dict) else cj) or []:
            nm = str(c.get("id") or c.get("name") or "").strip()
            if nm and nm not in names:
                names.append(nm)
    cs = _load(canon / "character_state.json")
    if cs and isinstance(cs, dict):
        for nm in (cs.get("characters") or {}).keys():
            if nm and nm not in names:
                names.append(nm)

    tabs: dict[str, list[dict]] = {"现状": [], "随章变化": [], "数值": []}
    tag_to_tab = {"状态": "现状", "声纹": "现状", "变化": "随章变化", "数值与物品": "数值", "数值": "数值"}
    sources: set[str] = set()
    for nm in names:
        r = build_character_archive(book_root, nm)
        if r.get("empty"):
            continue
        for sec in r["sections"]:
            tab = tag_to_tab.get(sec["tag"])
            if tab:
                tabs[tab].append({"subject": nm, "tag": sec["tag"], "text": sec["text"], "source": sec["source"]})
        sources.update(r.get("sources") or [])

        # 数值 tab 的确定性口径：出场章数（来自 cast 文件，可回溯）
        cast_chs = []
        for p in sorted(canon.glob("chapter_cast_第*章.md")):
            if nm in p.read_text(encoding="utf-8", errors="replace"):
                m = re.search(r"第(\d+)章", p.name)
                if m:
                    cast_chs.append(int(m.group(1)))
        if cast_chs:
            tabs["数值"].append({
                "subject": nm,
                "tag": "数值",
                "text": f"出场 {len(cast_chs)} 章：第" + "、".join(map(str, cast_chs[:30])) + "章",
                "source": "canon/chapter_cast_*.md",
            })
            sources.add("chapter_cast_*.md")

    return {
        "ok": True,
        "tabs": tabs,
        "counts": {k: len(v) for k, v in tabs.items()},
        "subjects": len(names),
        "sources": sorted(sources),
        "empty": all(len(v) == 0 for v in tabs.values()),
    }
