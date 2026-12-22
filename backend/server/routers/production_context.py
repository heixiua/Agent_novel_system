"""production 的上下文装配路由：GET /chapters/{n}/context。

从 production.py 拆出（2026-12-14 安全重构）；装配逻辑未改，只换文件。
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from fastapi import APIRouter, Body, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lib.db import get_session
from lib.models import Asset, Setting, User
from server.auth import get_current_user
from server.prompting.registry import get_prompt
from server.services.canon_sync import foreshadow_status_text
from server.services.context_config import (
    DEFAULT_TOKEN_BUDGET,
    estimate_tokens,
    load_config,
    model_token_limit,
    normalize_config,
    save_config,
)

from server.routers.production_assembly import (
    DEFAULT_BUDGET,
    _cast_descriptions,
    _current_volume,
    _flat,
    _md_sections,
    _own_book,
    _part,
    _prev_prose_fingerprint,
    _read,
    _voice_from_description,
)

router = APIRouter()
_log = logging.getLogger("novel.review")

# 阶段18：lean 分层投喂的默认预算（字节）。目标把 60KB 装配压到 ≤20KB。
LEAN_BUDGET = 20000


def _world_name_list(root: Path) -> list[str]:
    """设定 name_only：世界观图谱实体名 + 世界观设定.md 小节名（不读全文正文）。"""
    names: list[str] = []

    def _add(x: object) -> None:
        s = str(x or "").strip()
        if s and s not in names:
            names.append(s)

    gpath = root / "canon" / "世界观图谱.json"
    if gpath.is_file():
        try:
            g = json.loads(_read(gpath))
            for key in ("realms", "rules", "factions", "forces", "locations",
                        "relations", "resources", "entries"):
                rows = g.get(key) or []
                if not isinstance(rows, list):
                    continue
                for it in rows:
                    if isinstance(it, dict):
                        _add(it.get("name") or it.get("title") or it.get("id"))
                    elif isinstance(it, str):
                        _add(it[:20])
        except Exception:  # noqa: BLE001
            pass
    md = _read(root / "outlines" / "01_大纲与规划" / "世界观设定.md")
    for sec in _md_sections(md):
        _add(re.sub(r"^[一二三四五六七八九十0-9]+[、.．]\s*", "", sec)[:20])
    return names


def _suspense_name_list(susp_txt: str) -> str:
    """悬念 name_only：信息表只留 id + 信息名；其余小节只留标题。"""
    lines: list[str] = []
    ti = susp_txt.find("## 一、信息表")
    if ti >= 0:
        tj = susp_txt.find("\n## ", ti + 3)
        table = susp_txt[ti:tj if tj > 0 else len(susp_txt)]
        rows = [ln for ln in table.splitlines() if ln.strip().startswith("|")]
        for r in rows[2:]:
            cols = [c.strip() for c in r.strip().strip("|").split("|")]
            if len(cols) >= 2 and cols[0] and not set(cols[0]) <= set("-: "):
                lines.append(f"- {cols[0]}｜{cols[1][:30]}")
    if not lines:
        for m in re.finditer(r"^##\s+(.+)$", susp_txt, re.M):
            lines.append("- " + m.group(1).strip())
    return "\n".join(lines)


def _story_range(root: Path, number: int, cfg: dict) -> tuple[int, int, list[str], str]:
    """按配置算故事线/章纲范围 → (lo, hi, 附加说明, 范围短线)。"""
    scope = cfg.get("outline_scope") or "near"
    if scope == "volume":
        vol = _current_volume(root, number)
        meta = _read(root / "outlines" / "00_元数据" / "book.json")
        cpv = 0
        if meta.strip():
            try:
                cpv = int(json.loads(meta).get("chapters_per_volume") or 0)
            except Exception:  # noqa: BLE001
                cpv = 0
        if cpv <= 0:
            cpv = 100
        lo = (vol - 1) * cpv + 1
        hi = vol * cpv
        return lo, hi, ["卷纲/故事线范围：本卷（第%d–%d章）" % (lo, hi)], "本卷"
    if scope == "recent":
        n = int(cfg.get("recent_n") or 3)
        lo = max(1, number - n + 1)
        return lo, number, ["卷纲/故事线范围：最近 %d 章（第%d–%d章）" % (n, lo, number)], f"最近{n}章"
    if scope == "specified":
        lo = int(cfg.get("from_chapter") or number)
        hi = int(cfg.get("to_chapter") or lo)
        if hi < lo:
            lo, hi = hi, lo
        return lo, hi, ["卷纲/故事线范围：指定第%d–%d章" % (lo, hi)], "指定范围"
    # near：保持原行为（本章前后各 2 章）
    return number - 2, number + 2, [], "本章前后各 2 章"


def _outline_cards_brief(root: Path, lo: int, hi: int, limit: int = 60) -> list[str]:
    """范围内章纲卡首行标题（不读全文，名目级）。"""
    out: list[str] = []
    card_dir = root / "outlines" / "02_章纲卡"
    if not card_dir.is_dir():
        return out
    for f in sorted(card_dir.glob("第*章.md")):
        m = re.search(r"第(\d+)章", f.name)
        if not m:
            continue
        ch = int(m.group(1))
        if ch < lo or ch > hi:
            continue
        first = ""
        for ln in _read(f).splitlines():
            if ln.strip():
                first = ln.strip().lstrip("#").strip()[:60]
                break
        out.append(f"- 第{ch}章：{first or '（空）'}")
        if len(out) >= limit:
            break
    return out


@router.get("/{book_id}/context-config")
async def get_context_config(
    book_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """读本书的上下文装配配置（未保存过 → 默认全开）。"""
    book = await _own_book(book_id, user, session)
    cfg = load_config(Path(book.content_root))
    return {"ok": True, "book_id": book_id, "config": cfg}


@router.put("/{book_id}/context-config")
async def put_context_config(
    book_id: str,
    body: dict = Body(...),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """保存本书的上下文装配配置（落 storage/<user>/<book>/context_config.json）。"""
    book = await _own_book(book_id, user, session)
    raw = body.get("config") if isinstance(body.get("config"), dict) else body
    cfg = save_config(Path(book.content_root), raw)
    return {"ok": True, "book_id": book_id, "config": cfg}


@router.get("/{book_id}/chapters/{number}/context")
async def assemble_context(
    book_id: str,
    number: int,
    budget: int = DEFAULT_BUDGET,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """装配写第 N 章需要注入的全部材料（确定性计算，非 AI 决定）。

    阶段 A：按书读取 context_config.json（缺省=全开），并附 tokens_est / token_budget / over。
    """
    return await assemble_context_impl(book_id, number, budget, user, session)


async def assemble_context_impl(
    book_id: str,
    number: int,
    budget: int = DEFAULT_BUDGET,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    config: dict | None = None,
) -> dict:
    """assemble_context 的实现体；config 为 None 时读磁盘配置（向后兼容旧签名）。"""
    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)
    cfg = normalize_config(config) if config is not None else load_config(root)
    parts: list[dict] = []

    # ① 章纲卡（写手指令）
    card_path = root / "outlines" / "02_章纲卡" / f"第{number:02d}章.md"
    parts.append(_part("章纲卡（写手指令）", f"outlines/02_章纲卡/第{number:02d}章.md", _read(card_path)))

    # ② 上一章状态（衔接）
    prev = ""
    prev_source = "canon/chapter_continuity.json"
    if number > 1:
        cont = _read(root / "canon" / "chapter_continuity.json")
        if cont:
            try:
                data = json.loads(cont)
                ch = (data.get("chapters") or {}).get(str(number - 1)) or {}
                if ch:
                    bits = []
                    if ch.get("start") or ch.get("end"):
                        bits.append(f"时间：{ch.get('start', '?')} → {ch.get('end', '?')}")
                    if ch.get("main_place"):
                        bits.append(f"主场景：{ch['main_place']}")
                    if ch.get("places"):
                        bits.append("涉及地点：" + "、".join(map(str, ch["places"])))
                    if ch.get("cast"):
                        bits.append("出场：" + "、".join(map(str, ch["cast"])))
                    # 阶段AW：上一章状态改吃章末 ending（不再喂开头摘录）；旧档案缺 ending 时现算
                    ending = str(ch.get("ending") or "").strip()
                    if not ending:
                        from server.services.archive_build_service import _chapter_ending
                        ending = _chapter_ending(_read(root / "chapters" / f"第{number - 1:02d}章.md"))
                    if ending:
                        bits.append("章末：" + ending)
                    prev = "\n".join(bits)
            except json.JSONDecodeError:
                prev = ""
        # 0→1 生成早期档案还没整理时，continuity 可能不存在；
        # 退到上一章正文结尾（真文本，不编摘要），保证“衔接”不是开头摘录。
        if not prev:
            prev_md = _read(root / "chapters" / f"第{number - 1:02d}章.md")
            if prev_md.strip():
                from server.services.archive_build_service import _chapter_ending
                tail = _chapter_ending(prev_md, limit=600) or re.sub(r"\s+", " ", prev_md).strip()[-600:]
                bits = [f"正文结尾：{tail}"]
                pcast = _cast_descriptions(_read(root / "canon" / f"chapter_cast_第{number - 1:02d}章.md"))
                if pcast:
                    bits.append("出场：" + "、".join(pcast.keys()))
                prev = "\n".join(bits)
                prev_source = f"chapters/第{number - 1:02d}章.md（chapter_continuity.json 缺，正文结尾兜底）"
    parts.append(_part("上一章状态（衔接）", prev_source, prev, optional=(number == 1)))

    # ③ 出场人物声纹
    # characters.json 是首选真源；0→1 书库可能只有 canon/角色.md 与 chapter_cast，
    # 此时不能报“missing”，要从角色卡/本章作用里取可追溯的人物口径（不编 voice）。
    cast_path = root / "canon" / f"chapter_cast_第{number:02d}章.md"
    cast_desc = _cast_descriptions(_read(cast_path))
    cast_names: set[str] = set(cast_desc)
    chars_json = _read(root / "canon" / "characters.json")
    voices: list[str] = []
    voice_names: list[str] = []
    voice_source = "canon/characters.json + canon/chapter_cast_第NN章.md"
    if chars_json:
        try:
            cdata = json.loads(chars_json)
            entries = cdata.get("characters") if isinstance(cdata, dict) else cdata
            for c in entries or []:
                nm = str(c.get("id") or c.get("name") or "").strip()
                if not nm:
                    continue
                # 有在场名单时只取在场的；没有名单时全给（第一章尚无名单的情况）
                if cast_names and nm not in cast_names:
                    continue
                voice_names.append(nm)
                voice = _flat(c.get("voice"))
                ban = _flat(c.get("syntax_ban"))
                if voice and voice != "UNVERIFIED":
                    voices.append(_annotate_catchphrase_quota(f"{nm}：{voice}") + (f"（禁：{ban}）" if ban else ""))
        except json.JSONDecodeError:
            pass
    if not voices:
        roles_text = _read(root / "canon" / "角色.md")
        roles = _md_sections(roles_text)
        names = list(cast_names) if cast_names else list(roles)
        if names:
            voice_names = list(names)
        for nm in names:
            desc = cast_desc.get(nm) or roles.get(nm) or ""
            voice = _voice_from_description(desc)
            if voice:
                voices.append(_annotate_catchphrase_quota(f"{nm}：{voice}"))
        if voices:
            voice_source = "canon/角色.md + canon/chapter_cast_第NN章.md（characters.json 缺失，声纹取角色卡）"
    char_mode = cfg["characters"]
    if char_mode == "name_only":
        voice_text = ("出场人物（仅名称，未给全文声纹）：" + "、".join(voice_names)) if voice_names else ""
    else:
        voice_text = "\n".join(voices)
        # 2026-12-20 阶段T：按章号（seed）取 3–5 条口语句式参考附在声纹末尾；
        # 只给「句式模式 + 出处」，不摘真人原句（见 corpus/风格范式/口语样本库.md）。
        if voice_text:
            from server.prompting.style_library import render_voice_sample_block

            _block = render_voice_sample_block(seed=number, limit=5)
            if _block:
                voice_text = voice_text + "\n" + _block
    _p = _part("出场人物声纹", voice_source, voice_text)
    _p["mode"] = char_mode
    parts.append(_p)

    # ④ 文风指纹（新书可未配置，标 optional，不混进 required missing）
    style = ""
    fp = _read(root / "materials" / "style_fingerprint.json")
    bind = _read(root / "canon" / "style_bind.json")
    if fp or bind:
        style = (fp + "\n" + bind).strip()
    parts.append(_part("文风指纹", "materials/style_fingerprint.json + canon/style_bind.json", style, optional=True))

    # ⑤ 伏笔（本章相关；计划型按卷/章命中，至少带出未回收项）
    #    解析口径走共享出口 load_foreshadow_items：伏笔.md 是人源，json 仅兜底，
    #    章纲卡回填 planted_chapter；不在装配侧另写一套正则（P2-09/10）。
    from server.services.canon_sync import load_foreshadow_items

    fore_items = load_foreshadow_items(root)
    fore_source = "canon/伏笔.md" if (root / "canon" / "伏笔.md").is_file() else "canon/foreshadow.json"
    fore = ""
    if fore_items:
        exact: list[str] = []
        pending: list[str] = []
        for it in fore_items:
            content = re.sub(r"\*\*|__|`", "", str(it.get("content") or "")).strip()
            meta = {
                "status": it.get("status") or "待回收",
                "planted_chapter": it.get("planted_chapter") or 0,
                "planted_volume": it.get("planted_volume") or 0,
                "planned_recover_chapter": it.get("planned_recover_chapter") or 0,
                "planned_recover_volume": it.get("planned_recover_volume") or 0,
            }
            pch = int(meta["planted_chapter"] or 0)
            rch = int(meta["planned_recover_chapter"] or 0)
            status = str(meta["status"])
            line = f"{it.get('id', '')}（{foreshadow_status_text(meta)}）：{content[:90]}"
            if (pch and pch == number) or (rch and rch == number):
                exact.append(line)
            elif status != "已回收":
                pending.append(line)
        # 没有精确命中时，至少把未回收的伏笔带进上下文（第五轮 8 条全空）。
        fore = "\n".join(exact or pending)

    # 2026-12-09：优先用五段式（canon/伏笔.json），比原来的一行式信息量大得多。
    # 五段 = 埋在哪 / 用在哪儿 / 回收在哪 / 回收时读者会怎样 / 写作纪律。
    fore_five = ""
    fj = root / "canon" / "伏笔.json"
    if fj.is_file():
        try:
            fdata = json.loads(_read(fj))
            rows5 = fdata.get("foreshadows") or []
            picked5 = []
            for r in rows5:
                pc = int(r.get("planted_chapter") or 0)
                rc = int(r.get("planned_recover_chapter") or 0)
                if (pc and abs(pc - number) <= 3) or (rc and abs(rc - number) <= 3) \
                        or (not pc and not rc):
                    picked5.append(r)
            if picked5:
                buf = []
                for r in picked5:
                    buf += [
                        f"### {r.get('id')}｜{r.get('name')}",
                        f"- **埋在哪**：{r.get('plant')}",
                        f"- **用在哪儿**：{r.get('use')}",
                        f"- **回收在哪**：{r.get('recover')}",
                        f"- **回收时读者会怎样**：{r.get('reader_feel')}",
                        f"- **写作纪律**：{r.get('discipline')}",
                        "",
                    ]
                fore_five = "\n".join(buf)
                if fdata.get("no_plant"):
                    fore_five += f"\n**不许埋伏的说明**（作者决定）：\n{fdata['no_plant']}\n"
        except Exception:
            fore_five = ""
    if fore_five.strip():
        fore = fore_five
        fore_source = "canon/伏笔.json（五段式）"
    parts.append(_part("本章相关伏笔", fore_source, fore))

    # ⑥ 硬约束（口径表）——新书可未配置，标 optional
    parts.append(_part("口径表（硬约束）", "canon/口径表.md", _read(root / "canon" / "口径表.md"), optional=True))

    # ⑦ 已确认设定（3A 人工勾选入库的 7 类资产；DB 索引即可，不必再扫全 canon）
    #    只带非人物/非伏笔/非大纲：人物走声纹，伏笔走上面的章节相关伏笔，避免重复喂。
    #    这是“候选入库 → 下一章生成真的用上”的闭环；没有就 optional_missing，不报错。
    setting_lines: list[str] = []
    try:
        rows = (
            await session.execute(
                select(Asset)
                .where(
                    Asset.book_id == book_id,
                    Asset.hidden_from_ai.is_(False),
                    Asset.kind.in_(("setting", "place", "item", "org", "event", "concept")),
                )
                .order_by(Asset.updated_at.desc())
                .limit(40)
            )
        ).scalars().all()
        for a in rows:
            summary = _flat(a.summary)[:140]
            setting_lines.append(f"- [{a.kind}] {a.name}：{summary}")
    except Exception as e:  # noqa: BLE001
        _log.warning("装配已确认设定失败：%s", e)
        setting_lines = []
    parts.append(
        _part(
            "已确认设定（人勾选入库）",
            "DB assets / canon/<kind>/*.md",
            "\n".join(setting_lines),
            optional=True,
        )
    )

    # ⑧ 世界观设定（书级真源；0→1 新书七节，旧书可能只有三节，照读）
    #    之前装配根本没有这一块：写手只拿到 274 字卷纲和 4 行口径表，
    #    “世界”从未进入上下文——这是第 1 章不像玄幻的直接原因（2026-12-08）。
    #    阶段 A：config.setting=name_only 时只给世界观实体名/小节名，不喂全文。
    setting_mode = cfg["setting"]
    if setting_mode == "name_only":
        wnames = _world_name_list(root)
        world_text = ("世界观相关名目（仅名称，未给全文设定）：" + "、".join(wnames)) if wnames else ""
    else:
        world_text = _read(root / "outlines" / "01_大纲与规划" / "世界观设定.md")
    _wp = _part("世界观设定（世界本身）", "outlines/01_大纲与规划/世界观设定.md", world_text, optional=True)
    _wp["mode"] = setting_mode
    parts.append(_wp)

    # ⑨ 总纲（书级）：新书叫 总纲_定稿.md；旧书写的是 总纲_第1卷.md
    outline_src, outline_txt = "", ""
    for rel in ("outlines/01_大纲与规划/总纲_定稿.md", "outlines/01_大纲与规划/总纲_第1卷.md"):
        txt = _read(root / rel)
        if txt.strip():
            outline_src, outline_txt = rel, txt
            break
    parts.append(_part("总纲（书级卖点/冲突引擎/主角弧）", outline_src or "outlines/01_大纲与规划/总纲_定稿.md",
                       outline_txt, optional=True))

    # ⑩ 卷纲 / ⑪ 卷弧（按当前章算卷，缺 chapters_per_volume 按 100 章一卷）
    volume = _current_volume(root, number)
    volume_src = f"outlines/01_大纲与规划/卷纲_第{volume}卷.md"
    volume_txt = _read(root / volume_src)
    if not volume_txt.strip() and volume == 1 and outline_src.endswith("总纲_第1卷.md"):
        volume_txt = ""  # 同一份文件不在两块里重复喂，下面标 optional_missing
    parts.append(_part(f"卷纲（第{volume}卷目标与弧表）", volume_src, volume_txt, optional=True))

    arc_src = f"outlines/01_大纲与规划/卷弧_第{volume}卷.md"
    parts.append(_part(f"卷弧（第{volume}卷逐情节拍）", arc_src, _read(root / arc_src), optional=True))

    # ⑫ 风格范式 + 正面样本（旧作家岗 18 件里的两件，新管线漏了）
    style_parts: list[str] = []
    style_srcs: list[str] = []
    for rel in ("bible/风格范式.md", "materials/正面样本.md"):
        txt = _read(root / rel)
        if txt.strip():
            style_parts.append(txt.strip())
            style_srcs.append(rel)
    style_norm = "\n\n".join(style_parts)
    parts.append(_part("风格范式与正面样本", " + ".join(style_srcs) or "bible/风格范式.md + materials/正面样本.md",
                       style_norm, optional=True))

    # ⑬ 时间线/谁知道什么（clock）：旧作家岗必带，防“人物知道了不该知道的事”
    parts.append(_part("时间线与信息差（clock）", "canon/clock.md",
                       _read(root / "canon" / "clock.md"), optional=True))

    # ⑭ 故事线节点（2026-12-09 新增，对标官方 51 份节点）
    # 默认只喂「本章附近」：前 2 章 + 本章 + 后 2 章，避免整卷塞进去淹掉章纲。
    # 阶段 A：章纲范围可配（本卷 / 最近 N 章 / 指定）→ 控故事线节点窗口 + 范围章纲卡名目。
    story_lo, story_hi, story_extra, story_brief_mode = _story_range(root, number, cfg)
    story_parts: list[str] = []
    story_dir = root / "canon" / "故事线"
    if story_dir.exists():
        for f in sorted(story_dir.rglob("*.md")):
            if f.name.startswith("_"):
                continue
            txt = _read(f)
            if not txt.strip():
                continue
            m = re.search(r"^planned_chapter:\s*(\d+)", txt, re.M)
            if not m:
                continue
            ch = int(m.group(1))
            if story_lo <= ch <= story_hi:
                story_parts.append(f"<!-- {f.relative_to(root)} -->\n{txt.strip()}")
    if cfg.get("outline_scope", "near") == "near":
        story_label = "故事线节点（本章前后各 2 章；看「选择与代价」「读者看到的那一场」）"
        story_src = "canon/故事线/**"
    else:
        brief = _outline_cards_brief(root, story_lo, story_hi)
        if brief:
            story_parts.insert(0, "## 章纲范围（" + story_brief_mode + "）章纲卡名目\n" + "\n".join(brief))
        story_label = f"故事线节点（{story_brief_mode}：第{story_lo}–{story_hi}章；看「选择与代价」「读者看到的那一场」）"
        story_src = "canon/故事线/** + outlines/02_章纲卡/**"
    parts.append(_part(story_label, story_src, "\n\n".join(story_parts), optional=True))

    # ⑮ 信息悬念地图（2026-12-09 新增）：只喂「读者的钟」+「阶段扣留清单」+ 本章相关的表行
    susp_txt = _read(root / "canon" / "信息悬念地图.md")
    susp_keep = ""
    if susp_txt.strip():
        # 全文喂太长（30 条表），拆：保留「读者的钟」「阶段扣留清单」，表只留本章附近的
        keep_parts: list[str] = []
        for sec in ("三、读者的钟", "四、阶段扣留清单"):
            i = susp_txt.find("## " + sec)
            if i >= 0:
                j = susp_txt.find("\n## ", i + 3)
                keep_parts.append(susp_txt[i:j if j > 0 else len(susp_txt)].strip())
        # 表：只留含「第N章」且 N 在本章附近的
        ti = susp_txt.find("## 一、信息表")
        if ti >= 0:
            tj = susp_txt.find("\n## ", ti + 3)
            table = susp_txt[ti:tj if tj > 0 else len(susp_txt)]
            rows = [ln for ln in table.splitlines() if ln.strip().startswith("|")]
            picked = [rows[0]] if rows else []
            if len(rows) > 1:
                picked.append(rows[1])      # 分隔线
            for r in rows[2:]:
                chs = [int(x) for x in re.findall(r"第\s*(\d+)\s*章", r)]
                if not chs or any(abs(c - number) <= 3 for c in chs):
                    picked.append(r)
            keep_parts.insert(0, "## 一、信息表（只列与本章相关的行）\n" + "\n".join(picked))
        susp_keep = "\n\n".join(keep_parts)
    # 阶段 A：config.suspense=name_only 时只给信息名（id + 信息名），不喂钟/扣留全文。
    susp_mode = cfg["suspense"]
    if susp_mode == "name_only":
        susp_keep = _suspense_name_list(_read(root / "canon" / "信息悬念地图.md")) if susp_txt.strip() else ""
    _sp = _part("信息悬念地图（读者的钟 / 必须扣留 / 本章相关信息行）",
                "canon/信息悬念地图.md", susp_keep, optional=True)
    _sp["mode"] = susp_mode
    parts.append(_sp)

    # ⑯ 前文样本量化（2026-12-09 新增，缺口 #12）
    # 第 1 章没有前文 → 空；第 2 章起，从已写章节量出句长/段长/对白占比喂给写手。
    prev_fp_txt, prev_fp = _prev_prose_fingerprint(root, number)
    parts.append(_part("前文样本量化（已写章节实测，贴着这个区间写）",
                       "chapters/第*章.md（实测）", prev_fp_txt, optional=True))

# ⑳ 读者契约（2026-12-10 新增）：上一章读者评审团 ≥7/10 的共识。
    # 只注入契约，不注入全部反馈——避免把噪声灌给写手。
    reader_txt = ""
    rj = root / "canon" / "读者反馈.json"
    if rj.is_file():
        try:
            rd = json.loads(_read(rj))
            items = rd.get("reader_contract") or []
            if items:
                buf = ["## 读者契约（10 位读者中 ≥7 位的共识，本章必须守）"]
                for it in items:
                    cnt = it.get("count") or 0
                    buf.append(
                        f"- [{it.get('level') or 'P1'}｜{cnt}/10] {str(it.get('why') or '')[:100]}")
                    if it.get("fix"):
                        buf.append(f"  - **怎么写**：{str(it['fix'])[:120]}")
                    if it.get("quote"):
                        buf.append(f"  - 读者引的原文：{str(it['quote'])[:60]}")
                buf.append("")
                buf.append("> 这些是**上章**的读者共识，写本章时要避开同类问题；"
                           "不要求回头改已写章。")
                reader_txt = "\n".join(buf)
        except Exception:
            reader_txt = ""
    parts.append(_part("读者契约（上章读者共识，本章必须守）",
                       "canon/读者反馈.json", reader_txt, optional=True))
# ㉑ 待确认实体（2026-12-11 新增）：scene-sim 发现但没建卡的人物/地点/物品。
    # 只列"待确认"，不自动当正式设定；写手知道有新东西，但不许当既定事实用。
    pend_txt = ""
    pj = root / "canon" / "待确认实体.json"
    if pj.is_file():
        try:
            pd = json.loads(_read(pj))
            items = [x for x in (pd.get("items") or []) if x.get("status") == "待确认"]
            # 只注入与本章相关的（章号命中）+ 高置信的
            near = [x for x in items if number in (x.get("seen_in") or [])
                    or x.get("confidence") == "medium"][:10]
            if near:
                buf = ["## 待确认实体（新出现、尚未建卡；可提及但不要当既定事实写）"]
                for x in near:
                    pm = f"（疑似已登记的「{x['possible_match']}」，未合并，交人判）" if x.get("possible_match") else ""
                    ev = (x.get("evidence_quotes") or [""])[0]
                    buf.append(f"- [{x.get('kind')}] {x.get('name')} 见第{x.get('seen_in')}章{pm}")
                    if ev:
                        buf.append(f"  - 出处原文：{str(ev)[:60]}")
                buf.append("")
                buf.append("> 这些是正文里出现过、但还没正式建卡的实体。用它们时保守写，等人审建卡。")
                pend_txt = "\n".join(buf)
        except Exception:
            pend_txt = ""
    parts.append(_part("待确认实体（新出现，尚未建卡）",
                       "canon/待确认实体.json", pend_txt, optional=True))
    # ㉒ 改稿经验：2026-12-13 用户明确"先不要"——人审意见让人自己改、自己保存，
    # 不把上几章改动自动灌进本章装配。写入口（/revisions）保留，装配不再注入。

    # ⑰ 数值总账 + 时间线（2026-12-09 新增，缺口 #13）
    # 官方硬规矩：总账「必须对得上」，推不出来的进待确认；时间线要标「正文写明 / 推算」。
    ledger_txt = ""
    lj = root / "canon" / "数值总账.json"
    if lj.is_file():
        try:
            ld = json.loads(_read(lj))
            items = ld.get("items") or []
            pend = ld.get("pending") or []
            if items:
                buf = ["## 数值总账（从已写正文累计，写作时不许与之矛盾）"]
                for it in items[:20]:
                    moves = it.get("moves") or []
                    last = moves[-1] if moves else {}
                    buf.append(
                        f"- **{it.get('item')}（{it.get('unit')}）**：当前结余 {it.get('balance')}，"
                        f"最近一笔记在「第{last.get('chapter')}章：{str(last.get('quote'))[:40]}」")
                if pend:
                    buf.append("")
                    buf.append("**待确认（抽不准，不许当依据）**：")
                    for x in pend[:5]:
                        buf.append(f"- 第{x.get('chapter')}章：{str(x.get('reason'))[:40]}｜{str(x.get('quote'))[:40]}")
                ledger_txt = "\n".join(buf)
        except Exception:
            ledger_txt = ""
    parts.append(_part("数值总账（写钱/物/数时必须对得上）", "canon/数值总账.json",
                       ledger_txt, optional=True))

    # ⑱ 时间线（逐章时间 + 标注是写明还是推算）
    time_txt = ""
    tj = root / "canon" / "时间线.json"
    if tj.is_file():
        try:
            td = json.loads(_read(tj))
            rows = td.get("chapters") or []
            near = [r for r in rows if abs(int(r.get("chapter") or 0) - number) <= 3]
            if near:
                buf = ["## 时间线（本章前后的书中时间）"]
                for r in near:
                    mark = r.get("mark") or "（未写）"
                    cert = r.get("certainty")
                    tag = {"high": "正文写明", "medium": "推算", "low": "未写"}.get(cert, cert)
                    buf.append(f"- 第{r.get('chapter')}章：{mark}　[{tag}]")
                time_txt = "\n".join(buf)
        except Exception:
            time_txt = ""
    parts.append(_part("逐章时间表（本章前后，标注写明还是推算）", "canon/时间线.json",
                       time_txt, optional=True))

    # ⑲ 价目与道具（2026-12-09 新增，缺口 #9）
    # 官方的价目表是独立一篇（粮价/工食/市井/陋规 四层），每项有具体数字。
    parts.append(_part("价目与道具（写钱、写物、写数时必须照此，不许随口变）",
                       "canon/价目与道具.md",
                       _read(root / "canon" / "价目与道具.md"), optional=True))



    total = sum(p["bytes"] for p in parts)
    missing = [p["label"] for p in parts if p["missing"]]
    optional_missing = [p["label"] for p in parts if p.get("optional_missing")]
    over = [p["label"] for p in parts if p["bytes"] > budget]

    # 阶段 A：token 估算与双上限（默认 60000 / 所选模型上限）
    tokens_est = estimate_tokens(total)
    model_name = ""
    try:
        row = (await session.execute(
            select(Setting).where(Setting.user_id == user.id, Setting.key == "model.writer")
        )).scalar_one_or_none()
        model_name = (row.value if row else "") or ""
    except Exception:  # noqa: BLE001
        model_name = ""
    model_limit = model_token_limit(model_name)
    effective_limit = min(DEFAULT_TOKEN_BUDGET, model_limit) if model_limit > 0 else DEFAULT_TOKEN_BUDGET
    over_tokens = tokens_est > effective_limit
    for p in parts:
        p.setdefault("mode", "full")
        p["tokens_est"] = estimate_tokens(p["bytes"])
        p["over"] = p["bytes"] > budget

    return {
        "ok": True,
        "chapter": number,
        "parts": parts,
        "total_bytes": total,
        "budget": budget,
        "within_budget": total <= budget,
        "missing": missing,
        "optional_missing": optional_missing,
        "over_budget_parts": over,
        # 2026-12-09 加：前文写法指纹，供 check_chapter 做文风漂移检测（缺口 #14）
        "prev_prose_fingerprint": prev_fp,
        # 阶段 A（2026-12-20）：token 估算 + 双上限 + 越界标记 + 生效配置
        "tokens_est": tokens_est,
        "token_budget": {"default": DEFAULT_TOKEN_BUDGET, "model": model_limit},
        "token_model": model_name,
        "token_limit_effective": effective_limit,
        "over": over_tokens,
        "config": cfg,
    }


# ---------------------------------------------------------------------------
# 阶段18：assemble_lean —— 分层投喂（不改原 assemble_context，可对照/回退）
# ---------------------------------------------------------------------------

def _lean_compact(text: object, limit: int) -> str:
    """压成一行并截断，用于 lean 降级块。"""
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]


def _lean_prev_state(root: Path, number: int) -> tuple[str, str]:
    """上一章衔接（仅 number>1；逻辑复用原 assemble_context ②）。"""
    if number <= 1:
        return "", ""
    prev = ""
    prev_source = "canon/chapter_continuity.json"
    cont = _read(root / "canon" / "chapter_continuity.json")
    if cont:
        try:
            data = json.loads(cont)
            ch = (data.get("chapters") or {}).get(str(number - 1)) or {}
            if ch:
                bits = []
                if ch.get("start") or ch.get("end"):
                    bits.append(f"时间：{ch.get('start', '?')} → {ch.get('end', '?')}")
                if ch.get("main_place"):
                    bits.append(f"主场景：{ch['main_place']}")
                if ch.get("places"):
                    bits.append("涉及地点：" + "、".join(map(str, ch["places"])))
                if ch.get("cast"):
                    bits.append("出场：" + "、".join(map(str, ch["cast"])))
                # 阶段AW：同 assemble_context，改为章末 ending
                ending = str(ch.get("ending") or "").strip()
                if not ending:
                    from server.services.archive_build_service import _chapter_ending
                    ending = _chapter_ending(_read(root / "chapters" / f"第{number - 1:02d}章.md"))
                if ending:
                    bits.append("章末：" + ending)
                prev = "\n".join(bits)
        except json.JSONDecodeError:
            prev = ""
    if not prev:
        prev_md = _read(root / "chapters" / f"第{number - 1:02d}章.md")
        if prev_md.strip():
            from server.services.archive_build_service import _chapter_ending
            tail = _chapter_ending(prev_md, limit=600) or re.sub(r"\s+", " ", prev_md).strip()[-600:]
            bits = [f"正文结尾：{tail}"]
            pcast = _cast_descriptions(_read(root / "canon" / f"chapter_cast_第{number - 1:02d}章.md"))
            if pcast:
                bits.append("出场：" + "、".join(pcast.keys()))
            prev = "\n".join(bits)
            prev_source = f"chapters/第{number - 1:02d}章.md（chapter_continuity.json 缺，正文结尾兜底）"
    return prev_source, prev


def _annotate_catchphrase_quota(voice: str) -> str:
    """阶段V（V2）：`voices` 注入里口头禅后注明「（全章至多 1 次）」，防 composer 当每句配额用。"""
    if not voice or "全章至多 1 次" in voice:
        return voice
    return re.sub(
        r"(口头禅\s*[「『][^」』]{1,12}[」』])",
        lambda m: m.group(1) + "（全章至多 1 次）",
        voice, count=1,
    )


def _lean_voices(root: Path, number: int) -> tuple[str, str]:
    """出场人物声纹（逻辑复用原 assemble_context ③）。"""
    cast_path = root / "canon" / f"chapter_cast_第{number:02d}章.md"
    cast_desc = _cast_descriptions(_read(cast_path))
    cast_names: set[str] = set(cast_desc)
    chars_json = _read(root / "canon" / "characters.json")
    voices: list[str] = []
    voice_source = "canon/characters.json + canon/chapter_cast_第NN章.md"
    if chars_json:
        try:
            cdata = json.loads(chars_json)
            entries = cdata.get("characters") if isinstance(cdata, dict) else cdata
            for c in entries or []:
                nm = str(c.get("id") or c.get("name") or "").strip()
                if not nm:
                    continue
                if cast_names and nm not in cast_names:
                    continue
                voice = _flat(c.get("voice"))
                ban = _flat(c.get("syntax_ban"))
                if voice and voice != "UNVERIFIED":
                    voices.append(_annotate_catchphrase_quota(f"{nm}：{voice}") + (f"（禁：{ban}）" if ban else ""))
        except json.JSONDecodeError:
            pass
    if not voices:
        roles_text = _read(root / "canon" / "角色.md")
        roles = _md_sections(roles_text)
        names = list(cast_names) if cast_names else list(roles)
        for nm in names:
            desc = cast_desc.get(nm) or roles.get(nm) or ""
            voice = _voice_from_description(desc)
            if voice:
                voices.append(_annotate_catchphrase_quota(f"{nm}：{voice}"))
        if voices:
            voice_source = "canon/角色.md + canon/chapter_cast_第NN章.md（characters.json 缺失，声纹取角色卡）"
    text = "\n".join(voices)
    if text:
        # 2026-12-20 阶段T：同 assemble_context，附 3–5 条口语句式参考（句式模式+出处，不摘原句）
        from server.prompting.style_library import render_voice_sample_block

        _block = render_voice_sample_block(seed=number, limit=5)
        if _block:
            text = text + "\n" + _block
    return voice_source, text


def _lean_foreshadow(root: Path, number: int) -> tuple[str, str]:
    """本章相关伏笔：只取 planted/recover == number 的条目；无命中才取前后 1 章；不喂全量五段式。"""
    fj = root / "canon" / "伏笔.json"
    rows: list[dict] = []
    if fj.is_file():
        try:
            rows = json.loads(_read(fj)).get("foreshadows") or []
        except Exception:  # noqa: BLE001
            rows = []
    if rows:
        exact: list[dict] = []
        near: list[dict] = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            pc = int(r.get("planted_chapter") or 0)
            rc = int(r.get("planned_recover_chapter") or 0)
            if (pc and pc == number) or (rc and rc == number):
                exact.append(r)
            elif (pc and abs(pc - number) <= 1) or (rc and abs(rc - number) <= 1):
                near.append(r)
        matched = exact or near
        if matched:
            buf: list[str] = []
            for r in matched:
                pc = int(r.get("planted_chapter") or 0)
                rc = int(r.get("planned_recover_chapter") or 0)
                buf.append(f"### {r.get('id')}｜{r.get('name')}（第{pc or '?'}章埋 → 第{rc or '?'}章收）")
                for label, key, lim in (
                    ("埋", "plant", 120),
                    ("用", "use", 140),
                    ("收", "recover", 120),
                    ("纪律", "discipline", 160),
                ):
                    val = _lean_compact(r.get(key), lim)
                    if val:
                        buf.append(f"- {label}：{val}")
            mode = "本章要埋/收" if exact else "临近章节"
            return f"canon/伏笔.json（{mode}，精简）", "\n".join(buf)
    # 旧书无五段式 json 时退回伏笔.md 解析，仍只取本章相关行
    try:
        from server.services.canon_sync import load_foreshadow_items

        items = load_foreshadow_items(root)
    except Exception:  # noqa: BLE001
        items = []
    lines: list[str] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        pc = int(it.get("planted_chapter") or 0)
        rc = int(it.get("planned_recover_chapter") or 0)
        if (pc and pc == number) or (rc and rc == number):
            content = _lean_compact(re.sub(r"\*\*|__|`", "", str(it.get("content") or "")), 100)
            meta = {
                "status": it.get("status") or "待回收",
                "planted_chapter": pc,
                "planted_volume": it.get("planted_volume") or 0,
                "planned_recover_chapter": rc,
                "planned_recover_volume": it.get("planned_recover_volume") or 0,
            }
            lines.append(f"{it.get('id', '')}（{foreshadow_status_text(meta)}）：{content}")
    return ("canon/伏笔.md（本章相关）", "\n".join(lines)) if lines else ("canon/伏笔.json", "")


def _lean_suspense(root: Path, number: int) -> tuple[str, str]:
    """信息悬念地图：只留读者的钟 + 当前阶段必须扣留 + 本章相关表行，去全局说明段。"""
    txt = _read(root / "canon" / "信息悬念地图.md")
    if not txt.strip():
        return "canon/信息悬念地图.md", ""

    def sec(name: str) -> str:
        """截取 Markdown 文本中指定二级标题小节的正文。"""
        i = txt.find("## " + name)
        if i < 0:
            return ""
        j = txt.find("\n## ", i + 3)
        return txt[i:j if j > 0 else len(txt)].strip()

    keep: list[str] = []
    table = sec("一、信息表")
    if table:
        rows = [ln for ln in table.splitlines() if ln.strip().startswith("|")]
        picked = rows[:2]
        pat = re.compile(rf"第\s*0*{number}\s*章")
        for r in rows[2:]:
            if pat.search(r):
                picked.append(r)
        if len(picked) > 2:
            keep.append("## 一、信息表（只列与本章相关的行）\n" + "\n".join(picked))
    clock = sec("三、读者的钟")
    if clock:
        keep.append(clock)
    hold = sec("四、阶段扣留清单")
    if hold:
        lines = hold.splitlines()
        kept_lines = [lines[0]] if lines else []
        for ln in lines[1:]:
            if not ln.strip():
                continue
            m = re.match(r"阶段[一二三四五六七八九十]+（第\s*(\d+)\s*[–\-~至]\s*(\d+)\s*章）", ln.strip())
            if m:
                a, b = int(m.group(1)), int(m.group(2))
                if a <= number <= b:
                    kept_lines.append(ln.strip())
        if len(kept_lines) > 1:
            keep.append("\n".join(kept_lines))
    return "canon/信息悬念地图.md（精简：读者的钟+当前阶段扣留+本章信息行）", "\n\n".join(keep)


def _lean_story(root: Path, number: int) -> tuple[str, str]:
    """故事线节点：本章前后各 1 章（原各 2 章）。"""
    story_parts: list[str] = []
    story_dir = root / "canon" / "故事线"
    if story_dir.exists():
        for f in sorted(story_dir.rglob("*.md")):
            if f.name.startswith("_"):
                continue
            txt = _read(f)
            if not txt.strip():
                continue
            m = re.search(r"^planned_chapter:\s*(\d+)", txt, re.M)
            if not m:
                continue
            ch = int(m.group(1))
            if abs(ch - number) <= 1:
                story_parts.append(f"<!-- {f.relative_to(root)} -->\n{txt.strip()}")
    return "canon/故事线/**", "\n\n".join(story_parts)


def _lean_worldview(root: Path, number: int, match_text: str) -> tuple[str, str]:
    """世界观：只喂本章相关地点/势力段；无匹配则标题+一句话摘要。"""
    rel = "outlines/01_大纲与规划/世界观设定.md"
    txt = _read(root / rel)
    if not txt.strip():
        return rel, ""
    names: set[str] = set()
    for m in re.finditer(r"\*\*([^*\n]{2,24})\*\*", txt):
        nm = re.sub(r"（[^）]*）", "", m.group(1)).strip()
        if nm:
            names.add(nm)
    for line in match_text.splitlines():
        if "地点：" in line:
            loc = line.split("地点：", 1)[1]
            for tok in re.split(r"[，,、；;/。\s]+", loc):
                tok = tok.strip()
                if len(tok) >= 2:
                    names.add(tok)

    def _matched(name: str) -> bool:
        if name in match_text:
            return True
        for tok in re.split(r"[县衙（）()、，,与和的了\s]+", name):
            if len(tok) >= 2 and tok in match_text:
                return True
        return False

    kept_sections: list[str] = []
    for sec in re.split(r"\n(?=## )", txt):
        lines = sec.splitlines()
        if not lines:
            continue
        head = lines[0] if lines[0].startswith("## ") else ""
        body = lines[1:] if head else lines
        blocks: list[str] = []
        cur: list[str] = []
        for ln in body:
            if not ln.strip():
                if cur:
                    blocks.append("\n".join(cur).strip())
                    cur = []
            else:
                cur.append(ln)
        if cur:
            blocks.append("\n".join(cur).strip())
        picked: list[str] = []
        for blk in blocks:
            if re.search(rf"第\s*0*{number}\s*章", blk):
                picked.append(blk)
                continue
            bnames = [re.sub(r"（[^）]*）", "", x).strip()
                      for x in re.findall(r"\*\*([^*\n]{2,24})\*\*", blk)]
            if any(nm and _matched(nm) for nm in bnames):
                picked.append(blk)
            elif any(len(nm) <= 8 and nm in blk and _matched(nm) for nm in names):
                picked.append(blk)
        if picked:
            kept_sections.append((head + "\n" if head else "") + "\n\n".join(picked))
    if kept_sections:
        return rel + "（本章相关地点/势力段）", "\n\n".join(kept_sections)
    title = next((ln for ln in txt.splitlines() if ln.startswith("#")), "世界观设定")
    first_para = next((p.strip() for p in txt.split("\n\n")
                       if p.strip() and not p.lstrip().startswith("#")), "")
    return rel + "（摘要）", f"{title}\n{_lean_compact(first_para, 160)}"


def _lean_total_outline(root: Path, number: int) -> tuple[str, str]:
    """总纲：仅相关卷/章段，无匹配则标题+一句话摘要。"""
    rel = "outlines/01_大纲与规划/总纲_定稿.md"
    txt = _read(root / rel)
    if not txt.strip():
        rel = "outlines/01_大纲与规划/总纲_第1卷.md"
        txt = _read(root / rel)
    if not txt.strip():
        return rel, ""
    title = next((ln for ln in txt.splitlines() if ln.startswith("#")), "总纲")
    blocks = [b.strip() for b in re.split(r"\n\s*\n", txt) if b.strip()]
    pat = re.compile(rf"第\s*0*{number}\s*[卷章]")
    picked = [b for b in blocks if pat.search(b) and not b.startswith("#")]
    if not picked:
        non_head = [b for b in blocks if not b.startswith("#")]
        picked = [non_head[0][:180]] if non_head else []
    body = "\n".join(_lean_compact(b, 240) for b in picked[:2])
    return rel + "（本章相关段）", f"{title}\n{body}".strip()


def _lean_volume_outline(root: Path, number: int, volume: int) -> tuple[str, str]:
    """卷纲：只取覆盖本章的弧表行；无匹配则标题+一句话摘要。"""
    rel = f"outlines/01_大纲与规划/卷纲_第{volume}卷.md"
    txt = _read(root / rel)
    if not txt.strip():
        return rel, ""
    title = next((ln for ln in txt.splitlines() if ln.startswith("#")), f"第{volume}卷卷纲")
    picked: list[str] = []
    for ln in txt.splitlines():
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        for m in re.finditer(r"第\s*(\d+)\s*[–\-~至]\s*(\d+)\s*章", ln):
            if int(m.group(1)) <= number <= int(m.group(2)):
                picked.append(ln.strip())
                break
    if not picked:
        first = next((ln.strip() for ln in txt.splitlines()
                      if ln.strip() and not ln.lstrip().startswith("#")), "")
        picked = [_lean_compact(first, 180)] if first else []
    return rel + "（本章相关弧段）", (title + "\n" + "\n".join(picked)).strip()


def _lean_volume_arc(root: Path, number: int, volume: int) -> tuple[str, str]:
    """卷弧：只取覆盖本章的弧块；无匹配则标题+一句话摘要。"""
    rel = f"outlines/01_大纲与规划/卷弧_第{volume}卷.md"
    txt = _read(root / rel)
    if not txt.strip():
        return rel, ""
    title = next((ln for ln in txt.splitlines() if ln.startswith("#")), f"第{volume}卷卷弧")
    picked: list[str] = []
    for block in re.split(r"\n(?=### )", txt):
        if not block.lstrip().startswith("### "):
            continue
        for m in re.finditer(r"第\s*(\d+)\s*[–\-~至]\s*(\d+)\s*章", block):
            if int(m.group(1)) <= number <= int(m.group(2)):
                picked.append(block.strip())
                break
    if not picked:
        non_head = [b.strip() for b in txt.split("\n\n")
                    if b.strip() and not b.lstrip().startswith("#")]
        picked = [_lean_compact(non_head[0], 180)] if non_head else []
    return rel + "（本章相关弧块）", (title + "\n\n" + "\n\n".join(picked[:1])).strip()


def _lean_reader_contract(root: Path) -> str:
    """读者契约（逻辑复用原 assemble_context ⑳）。"""
    rj = root / "canon" / "读者反馈.json"
    if not rj.is_file():
        return ""
    try:
        rd = json.loads(_read(rj))
        items = rd.get("reader_contract") or []
        if not items:
            return ""
        buf = ["## 读者契约（10 位读者中 ≥7 位的共识，本章必须守）"]
        for it in items:
            cnt = it.get("count") or 0
            buf.append(f"- [{it.get('level') or 'P1'}｜{cnt}/10] {str(it.get('why') or '')[:100]}")
            if it.get("fix"):
                buf.append(f"  - **怎么写**：{str(it['fix'])[:120]}")
            if it.get("quote"):
                buf.append(f"  - 读者引的原文：{str(it['quote'])[:60]}")
        buf.append("")
        buf.append("> 这些是**上章**的读者共识，写本章时要避开同类问题；不要求回头改已写章。")
        return "\n".join(buf)
    except Exception:  # noqa: BLE001
        return ""


def _lean_pending(root: Path, number: int) -> str:
    """待确认实体（仅 include_pending_entities=True 时调用；逻辑复用原 ㉑）。"""
    pj = root / "canon" / "待确认实体.json"
    if not pj.is_file():
        return ""
    try:
        pd = json.loads(_read(pj))
        items = [x for x in (pd.get("items") or []) if x.get("status") == "待确认"]
        near = [x for x in items if number in (x.get("seen_in") or [])
                or x.get("confidence") == "medium"][:10]
        if not near:
            return ""
        buf = ["## 待确认实体（新出现、尚未建卡；可提及但不要当既定事实写）"]
        for x in near:
            pm = f"（疑似已登记的「{x['possible_match']}」，未合并，交人判）" if x.get("possible_match") else ""
            ev = (x.get("evidence_quotes") or [""])[0]
            buf.append(f"- [{x.get('kind')}] {x.get('name')} 见第{x.get('seen_in')}章{pm}")
            if ev:
                buf.append(f"  - 出处原文：{str(ev)[:60]}")
        buf.append("")
        buf.append("> 这些是正文里出现过、但还没正式建卡的实体。用它们时保守写，等人审建卡。")
        return "\n".join(buf)
    except Exception:  # noqa: BLE001
        return ""


def _lean_ledger(root: Path) -> str:
    """数值总账（逻辑复用原 ⑰）。"""
    lj = root / "canon" / "数值总账.json"
    if not lj.is_file():
        return ""
    try:
        ld = json.loads(_read(lj))
        items = ld.get("items") or []
        pend = ld.get("pending") or []
        if not items:
            return ""
        buf = ["## 数值总账（从已写正文累计，写作时不许与之矛盾）"]
        for it in items[:20]:
            moves = it.get("moves") or []
            last = moves[-1] if moves else {}
            buf.append(
                f"- **{it.get('item')}（{it.get('unit')}）**：当前结余 {it.get('balance')}，"
                f"最近一笔记在「第{last.get('chapter')}章：{str(last.get('quote'))[:40]}」")
        if pend:
            buf.append("")
            buf.append("**待确认（抽不准，不许当依据）**：")
            for x in pend[:5]:
                buf.append(f"- 第{x.get('chapter')}章：{str(x.get('reason'))[:40]}｜{str(x.get('quote'))[:40]}")
        return "\n".join(buf)
    except Exception:  # noqa: BLE001
        return ""


def _lean_timeline(root: Path, number: int) -> str:
    """逐章时间表（逻辑复用原 ⑱）。"""
    tj = root / "canon" / "时间线.json"
    if not tj.is_file():
        return ""
    try:
        td = json.loads(_read(tj))
        rows = td.get("chapters") or []
        near = [r for r in rows if abs(int(r.get("chapter") or 0) - number) <= 3]
        if not near:
            return ""
        buf = ["## 时间线（本章前后的书中时间）"]
        for r in near:
            mark = r.get("mark") or "（未写）"
            cert = r.get("certainty")
            tag = {"high": "正文写明", "medium": "推算", "low": "未写"}.get(cert, cert)
            buf.append(f"- 第{r.get('chapter')}章：{mark}　[{tag}]")
        return "\n".join(buf)
    except Exception:  # noqa: BLE001
        return ""


@router.get("/{book_id}/chapters/{number}/context-lean")
async def assemble_lean_route(
    book_id: str,
    number: int,
    budget: int = LEAN_BUDGET,
    include_pending_entities: bool = False,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """lean 分层投喂的只读检查入口（默认预算 20KB；不影响 /context）。"""
    return await assemble_lean(
        book_id, number, budget, user, session,
        include_pending_entities=include_pending_entities,
    )


async def assemble_lean(
    book_id: str,
    number: int,
    budget: int = LEAN_BUDGET,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    include_pending_entities: bool = False,
) -> dict:
    """分层投喂装配（阶段18）：必留块全量 + 降级块瘦身 + 超预算按优先级真裁剪。

    与原 assemble_context 返回结构一致：
    parts / total_bytes / budget / within_budget / missing / optional_missing /
    over_budget_parts / prev_prose_fingerprint；另附 lean/trimmed/note 供审计。
    原 assemble_context 未改动，默认链路不调用本函数（lean_context=True 才走）。
    """
    book = await _own_book(book_id, user, session)
    root = Path(book.content_root)
    entries: list[dict] = []

    def add(label: str, source: str, text: str, *, optional: bool = False,
            protected: bool = False, priority: int = 0) -> None:
        """向上下文条目列表追加一条记录（默认不裁）。"""
        entries.append({
            "label": label, "source": source, "text": text or "",
            "optional": optional, "protected": protected, "priority": priority,
            "dropped": False,
        })

    # ── 必留块（protected=True，任何预算都不裁） ──
    card_path = root / "outlines" / "02_章纲卡" / f"第{number:02d}章.md"
    card_txt = _read(card_path)
    add("章纲卡（写手指令）", f"outlines/02_章纲卡/第{number:02d}章.md", card_txt, protected=True)

    if number > 1:
        prev_src, prev_txt = _lean_prev_state(root, number)
        add("上一章状态（衔接）", prev_src, prev_txt, protected=True)

    voice_src, voice_txt = _lean_voices(root, number)
    add("出场人物声纹", voice_src, voice_txt, protected=True)

    add("口径表（硬约束）", "canon/口径表.md", _read(root / "canon" / "口径表.md"),
        optional=True, protected=True)

    style_txt = _read(root / "bible" / "风格范式.md").strip()
    add("风格范式与正面样本", "bible/风格范式.md", style_txt, optional=True, protected=True)

    add("时间线与信息差（clock）", "canon/clock.md", _read(root / "canon" / "clock.md"),
        optional=True, protected=True)

    prev_fp_txt, prev_fp = _prev_prose_fingerprint(root, number)
    if number > 1:
        add("前文样本量化（已写章节实测，贴着这个区间写）",
            "chapters/第*章.md（实测）", prev_fp_txt, optional=True, protected=True)

    reader_txt = _lean_reader_contract(root)
    add("读者契约（上章读者共识，本章必须守）", "canon/读者反馈.json", reader_txt,
        optional=True, protected=True)

    add("数值总账（写钱/物/数时必须对得上）", "canon/数值总账.json", _lean_ledger(root),
        optional=True, protected=True)

    add("逐章时间表（本章前后，标注写明还是推算）", "canon/时间线.json", _lean_timeline(root, number),
        optional=True, protected=True)

    # ── 降级块（默认进 prompt 但瘦身；超预算按 priority 从低到高裁） ──
    fore_src, fore_txt = _lean_foreshadow(root, number)
    add("本章相关伏笔", fore_src, fore_txt, optional=True, priority=90)

    susp_src, susp_txt = _lean_suspense(root, number)
    add("信息悬念地图（读者的钟 / 必须扣留 / 本章相关信息行）", susp_src, susp_txt,
        optional=True, priority=80)

    story_src, story_txt = _lean_story(root, number)
    add("故事线节点（本章前后各 1 章；看「选择与代价」「读者看到的那一场」）",
        story_src, story_txt, optional=True, priority=70)

    volume = _current_volume(root, number)
    cast_txt = _read(root / "canon" / f"chapter_cast_第{number:02d}章.md")
    world_src, world_txt = _lean_worldview(root, number, card_txt + "\n" + cast_txt)
    add("世界观设定（世界本身）", world_src, world_txt, optional=True, priority=60)

    arc_src, arc_txt = _lean_volume_arc(root, number, volume)
    add(f"卷弧（第{volume}卷逐情节拍）", arc_src, arc_txt, optional=True, priority=55)

    vol_src, vol_txt = _lean_volume_outline(root, number, volume)
    add(f"卷纲（第{volume}卷目标与弧表）", vol_src, vol_txt, optional=True, priority=50)

    out_src, out_txt = _lean_total_outline(root, number)
    add("总纲（书级卖点/冲突引擎/主角弧）", out_src, out_txt, optional=True, priority=45)

    fp = _read(root / "materials" / "style_fingerprint.json")
    bind = _read(root / "canon" / "style_bind.json")
    style_fp = (fp + "\n" + bind).strip()
    if style_fp:
        add("文风指纹", "materials/style_fingerprint.json + canon/style_bind.json", style_fp,
            optional=True, priority=20)

    setting_lines: list[str] = []
    try:
        rows = (
            await session.execute(
                select(Asset)
                .where(
                    Asset.book_id == book_id,
                    Asset.hidden_from_ai.is_(False),
                    Asset.kind.in_(("setting", "place", "item", "org", "event", "concept")),
                )
                .order_by(Asset.updated_at.desc())
                .limit(40)
            )
        ).scalars().all()
        for a in rows:
            setting_lines.append(f"- [{a.kind}] {a.name}：{_flat(a.summary)[:140]}")
    except Exception as e:  # noqa: BLE001
        _log.warning("lean 装配已确认设定失败：%s", e)
    if setting_lines:
        add("已确认设定（人勾选入库）", "DB assets / canon/<kind>/*.md",
            "\n".join(setting_lines), optional=True, priority=15)

    if include_pending_entities:
        add("待确认实体（新出现，尚未建卡）", "canon/待确认实体.json", _lean_pending(root, number),
            optional=True, priority=15)

    add("价目与道具（写钱、写物、写数时必须照此，不许随口变）", "canon/价目与道具.md",
        _read(root / "canon" / "价目与道具.md"), optional=True, priority=40)

    # ── budget 真裁剪：超预算只从最低优先级的降级块开始裁，必留块不动 ──
    total = sum(len(e["text"].encode("utf-8")) for e in entries)
    trimmed: list[str] = []
    if total > budget:
        for e in sorted((x for x in entries if not x["protected"]),
                        key=lambda x: (x["priority"], x["label"])):
            if total <= budget:
                break
            if not e["text"].strip():
                continue
            total -= len(e["text"].encode("utf-8"))
            e["dropped"] = True
            trimmed.append(e["label"])

    parts = [
        _part(e["label"], e["source"], e["text"], optional=e["optional"])
        for e in entries if not e["dropped"]
    ]
    total = sum(p["bytes"] for p in parts)
    missing = [p["label"] for p in parts if p["missing"]] + trimmed
    optional_missing = [p["label"] for p in parts if p.get("optional_missing")]
    over = [p["label"] for p in parts if p["bytes"] > budget]
    if trimmed:
        note = (f"lean 注入：预算 {budget}B，已按优先级从低到高裁掉降级块 {len(trimmed)} 个："
                + "、".join(trimmed) + "；必留块未裁。")
    else:
        note = f"lean 注入：全部块合计 {total}B ≤ 预算 {budget}B，未裁剪。"
    return {
        "ok": True,
        "chapter": number,
        "parts": parts,
        "total_bytes": total,
        "budget": budget,
        "within_budget": total <= budget,
        "missing": missing,
        "optional_missing": optional_missing,
        "over_budget_parts": over,
        "prev_prose_fingerprint": prev_fp,
        # 审计字段（不影响原有字段读取）
        "lean": True,
        "trimmed": trimmed,
        "include_pending_entities": bool(include_pending_entities),
        "note": note,
    }
