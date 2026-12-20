"""新实体回写（2026-12-11，对标官方知识图谱「补进设定」）。

**官方依据**：knowledge-graph 页 L185——
「图里提到但还没建卡的人物或设定，可直接添加为角色/设定/悬念」

**边界（硬规矩）**：
- **不自动建正式卡**：新实体写 `canon/待确认实体.json`，状态 `待确认`
- 每条带 `evidence_quote`（正文原文）+ `seen_in`（章号），可回溯
- 冲突（名字像已登记实体）不合并、不覆盖，列 `possible_match` 交人判
- 只有人审通过才提升为 characters/locations/items 正式卡

从 scene events 抽三类：
1. actor / target → 候选人物
2. scene.location → 候选地点（先做包含匹配，避免"陈七茶摊"vs"县前街"重复建卡）
3. scene.props → 候选物品（只收出现≥2章的，过滤一次性道具）
"""
from __future__ import annotations

import json
import re
import shutil
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from lib.path_safety import safe_join

# 三类待确认实体 → 正式卡文件 + 顶层键
_FORMAL = {
    "角色": ("canon/characters.json", "characters"),
    "地点": ("canon/locations.json", "locations"),
    "物品": ("canon/items.json", "items"),
}
# 正式卡文件清单：只有 promote_entity 能新增条目，其它写入路径一律拦（见 chat_service）
FORMAL_CARD_FILES = tuple(rel for rel, _key in _FORMAL.values())
PENDING_REL = "canon/待确认实体.json"


def _load_names(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    try:
        d = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return set()
    rows = d if isinstance(d, list) else (d.get("items") or d.get("locations") or d.get("characters") or [])
    return {str(r.get("name")).strip() for r in rows
            if isinstance(r, dict) and str(r.get("name") or "").strip()}


def _related(name: str, known: set[str]) -> str:
    """疑似同一个实体的已登记名（包含关系），交人判，不自动合并。"""
    for k in sorted(known):
        if k and (k in name or name in k):
            return k
    return ""


def collect_candidates(root: Path, chapter: int) -> dict[str, Any]:
    """扫第 chapter 章的 scene events，返回待确认实体候选（不写盘）。"""
    ev_path = root / "drafts" / f"scene_第{chapter:02d}章_events.json"
    if not ev_path.is_file():
        return {"ok": False, "error": f"没有第{chapter}章事件日志"}
    try:
        ev = json.loads(ev_path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"事件日志解析失败：{e}"}

    canon = root / "canon"
    known = {
        "角色": _load_names(canon / "characters.json"),
        "地点": _load_names(canon / "locations.json"),
        "物品": _load_names(canon / "items.json"),
    }

    seen: dict[str, dict[str, Any]] = {}

    def add(kind: str, name: str, quote: str = "") -> None:
        """登记一个待确认新实体，合并章节与证据引文。"""
        name = str(name or "").strip()
        if not name or len(name) > 24:
            return
        # 已登记的名字直接跳过（known[kind] 里存的是裸名字，不是 "地点:xxx"）
        if name in known[kind]:
            return
        key = f"{kind}:{name}"
        rec = seen.setdefault(key, {
            "kind": kind, "name": name,
            "seen_in": [], "evidence_quotes": [],
            "possible_match": _related(name, known[kind]),
            "status": "待确认",
        })
        if chapter not in rec["seen_in"]:
            rec["seen_in"].append(chapter)
        if quote and len(rec["evidence_quotes"]) < 3 and quote not in rec["evidence_quotes"]:
            rec["evidence_quotes"].append(quote[:100])

    for sc in ev.get("scenes") or []:
        loc = str(sc.get("location") or "")
        if loc:
            add("地点", loc.replace("（夜）", "").split("，")[0].strip())
        for prop in sc.get("props") or []:
            add("物品", str(prop))
        for e in sc.get("events") or []:
            if not isinstance(e, dict):
                continue
            line = str(e.get("line") or "").strip()
            action = str(e.get("action") or "").strip()
            quote = line or action
            add("角色", str(e.get("actor") or ""), quote)
            add("角色", str(e.get("target") or ""), quote)

    # 物品只保留出现 1 次以上章的（过滤一次性道具），其余全留候选
    out = []
    for rec in seen.values():
        if rec["kind"] == "物品" and len(rec["seen_in"]) < 2:
            # 单次道具也留，但标 low confidence，不进默认注入
            rec["confidence"] = "low"
        else:
            rec["confidence"] = "medium"
        out.append(rec)

    return {
        "ok": True, "chapter": chapter,
        "candidates": sorted(out, key=lambda x: (x["kind"], x["name"])),
        "stats": {"total": len(out),
                  "by_kind": {k: sum(1 for x in out if x["kind"] == k)
                              for k in ("角色", "地点", "物品")}},
    }


def _merge_pending(root: Path, candidates: list[dict]) -> dict[str, Any]:
    """把候选合并进 canon/待确认实体.json（幂等，不改人审过的状态）。

    events 回写与正文扫描共用这一个写入口：新实体只有这一条路能进待确认，
    正式卡只能由 promote_entity 建（T1：门禁在代码里，不靠调用方自觉）。
    """
    p = root / "canon" / "待确认实体.json"
    if p.is_file():
        try:
            doc = json.loads(p.read_text(encoding="utf-8-sig"))
        except Exception:
            doc = {}
    else:
        doc = {}
    doc.setdefault("version", 1)
    doc.setdefault("updated_at", "")
    items: dict[str, dict] = {f"{x['kind']}:{x['name']}": x
                              for x in (doc.get("items") or [])
                              if isinstance(x, dict)}
    added = 0
    for c in candidates:
        key = f"{c['kind']}:{c['name']}"
        old = items.get(key)
        if old:
            # 已提升/已忽略的条目不再被自动回写打扰（人审结论优先）
            if str(old.get("status") or "待确认") != "待确认":
                continue
            # 幂等：只追加章号与引文，不改人审状态
            for ch in c["seen_in"]:
                if ch not in old.get("seen_in", []):
                    old.setdefault("seen_in", []).append(ch)
            for q in c["evidence_quotes"]:
                if q not in old.get("evidence_quotes", []):
                    old.setdefault("evidence_quotes", []).append(q)
        else:
            items[key] = c
            added += 1
    doc["items"] = sorted(items.values(), key=lambda x: (x["kind"], x["name"]))
    # 阶段D：每条带稳定公开 id（类型:名字），供 POST /api/entities/{id}/promote 使用
    for it in doc["items"]:
        if isinstance(it, dict) and not str(it.get("id") or "").strip():
            it["id"] = f"{it.get('kind', '').strip()}:{it.get('name', '').strip()}"
    doc["updated_at"] = datetime.now().isoformat(timespec="seconds")
    payload = json.dumps(doc, ensure_ascii=False, indent=2)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(payload, encoding="utf-8")
    if p.read_text(encoding="utf-8") != payload:  # T3
        return {"ok": False, "error": "待确认实体.json 读回不一致"}
    return {"ok": True, "added": added, "total": len(doc["items"]),
            "saved_to": "canon/待确认实体.json"}


def promote_to_pending(root: Path, chapter: int) -> dict[str, Any]:
    """把 scene events 里的候选合并进 canon/待确认实体.json（幂等）。"""
    res = collect_candidates(root, chapter)
    if not res.get("ok"):
        return res
    out = _merge_pending(root, res["candidates"])
    if out.get("ok"):
        out["stats"] = res["stats"]
    return out


# ---------- 正文扫描兜底（2026-12-11：采纳路径不能只靠 scene events） ----------
# 多角色场景模拟关掉/失败时没有 events，采纳路径就零留痕（实测第 4 章「吴贴书」
# 出现 32 次、待确认里一条没有，最后只能手改 characters.json）。
# 这里用**确定性规则**从成稿里捞"疑似新人物"：姓氏 + 2~3 字 + 说话动词。
# 只写待确认（confidence=low，source=正文扫描），绝不建正式卡。
_SURNAMES = set(
    "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜戚谢邹喻"
    "柏窦章云苏潘葛范彭郎鲁韦昌马苗凤花方俞任袁柳鲍史唐费廉岑薛雷贺倪汤滕殷罗"
    "毕郝邬安常乐于傅皮卞齐康伍余元卜顾孟平黄和穆萧尹姚邵湛汪祁毛禹狄米贝明臧"
    "计伏成戴谈宋茅庞熊纪舒屈项祝董梁杜阮蓝闵席季麻强贾路娄危江童颜郭梅盛林刁"
    "钟徐邱骆高夏蔡田樊胡凌霍虞万支柯管卢莫房裘缪解应宗丁宣邓郁单杭洪包诸左石"
    "崔吉龚程邢裴陆荣翁荀羊惠甄曲封芮储靳段富巫乌焦巴牧山谷车侯全班秋仲伊宫宁"
    "仇栾暴甘厉戎祖武符刘景詹束龙叶幸司韶黎薄印宿白怀蒲邰鄂索咸籍赖卓蔺屠蒙池"
    "乔阴胥苍双闻莘党翟谭贡劳姬申扶堵冉宰郦雍桑桂濮牛寿通边扈燕冀浦尚农温别庄"
    "晏柴瞿阎慕连茹习宦艾鱼容向古易慎戈廖庾终居衡步都耿满弘匡国文寇广禄阙欧沃"
    "利蔚越隆师巩聂晁勾敖融冷辛阚简饶曾沙鞠丰巢关蒯相查荆红游权盖桓"
)
# 只认"句首主语位"的人名：姓 + 1~2 字，且在同一章里以主语出现 ≥2 次。
# 不靠说话动词——实测第 4 章写的是「吴贴书打着哈欠」「吴贴书凑过来」，没有「道」。
_TEXT_STOP = {
    "众人", "有人", "那人", "这人", "旁人", "屋里", "门外", "两人", "三人", "一人",
    "大家", "别人", "自己", "我们", "他们", "你们", "咱们", "上头", "下头", "外边",
    "外面", "里面", "左边", "右边", "前面", "后面", "中间", "边", "这儿", "那儿",
}
# 候选名末字是这些时基本是误切（「边上两道」「三两下」「我们也」）
_BAD_TAIL = set("道边上下里面中内外两三几半们得了着过的地之其")
_LEAD_CHARS = "“\"'「『（(《【 \t\u3000"


def _known_names(root: Path) -> dict[str, set[str]]:
    canon = root / "canon"
    return {
        "角色": _load_names(canon / "characters.json"),
        "地点": _load_names(canon / "locations.json"),
        "物品": _load_names(canon / "items.json"),
    }


def _scan_text_candidates(text: str, chapter: int, reject_extra) -> list[dict]:
    """句首主语位扫名（确定性）：长名优先，同一章出现 ≥2 次才认。"""
    sentences = [s.strip().lstrip(_LEAD_CHARS)
                 for s in re.split(r"(?<=[。！？!?\n])", text or "")]
    found: dict[str, dict] = {}
    for s in sentences:
        if len(s) < 4:
            continue
        for L in (3, 2):
            name = s[:L]
            if len(name) < L or reject_extra(name):
                continue
            rec = found.setdefault(name, {
                "kind": "角色", "name": name, "seen_in": [], "evidence_quotes": [],
                "status": "待确认", "confidence": "low", "source": "正文名词扫描",
                "_subject_hits": 0,
            })
            rec["_subject_hits"] += 1
            if int(chapter) not in rec["seen_in"]:
                rec["seen_in"].append(int(chapter))
            if len(rec["evidence_quotes"]) < 3 and s[:100] not in rec["evidence_quotes"]:
                rec["evidence_quotes"].append(s[:100])
            break                                # 长名优先，别把「吴贴书」拆成「吴贴」
    out = [c for c in found.values()
           if c.pop("_subject_hits", 0) >= 2 and (text or "").count(c["name"]) >= 2]
    return sorted(out, key=lambda x: x["name"])


def _base_reject_name(name: str) -> bool:
    if len(name) < 2 or name in _TEXT_STOP:
        return True
    # 2026-12-13：句首切名会带出标点（实测「师爷，」进了待确认），
    # 名字里出现标点/空白一律不认。
    if re.search(r"[，,。.、；;：:！？!?…—\-\s]", name):
        return True
    if name[0] not in _SURNAMES:            # 只认姓氏开头
        return True
    if name[-1] in _BAD_TAIL:
        return True
    return False


def collect_text_candidates(root: Path, chapter: int, text: str) -> dict[str, Any]:
    """从成稿正文里捞疑似新角色名（确定性规则，不调 LLM，不写盘）。"""
    known = _known_names(root)
    pend = root / "canon" / "待确认实体.json"
    if pend.is_file():
        try:
            for x in (json.loads(pend.read_text(encoding="utf-8-sig")).get("items") or []):
                if isinstance(x, dict) and str(x.get("kind") or "") == "角色":
                    known["角色"].add(str(x.get("name") or "").strip())
        except Exception:
            pass

    def _reject(name: str) -> bool:
        if _base_reject_name(name):
            return True
        if name in known["角色"]:
            return True
        if any(name in k or k in name for k in known["角色"] if k):
            return True                          # 已登记名的截断/扩展不重复建候选
        return False

    out = _scan_text_candidates(text, chapter, _reject)
    for c in out:
        c["possible_match"] = _related(c["name"], known["角色"])
    return {"ok": True, "chapter": int(chapter), "candidates": out,
            "stats": {"total": len(out), "by_kind": {"角色": len(out), "地点": 0, "物品": 0}}}


def unknown_text_candidates(root: Path, chapter: int, text: str) -> dict[str, Any]:
    """写后机检用：只排除正式 canon 角色名，**故意不排除待确认**。

    「已在待确认」不等于「已入库正式设定」；gate 要报它未入库，
    提示人审后走 promote。
    """
    known = _known_names(root)
    # 世界观图谱/正式设定里的角色名也当已登记（避免把存量设定角色误报未入库）
    try:
        from server.services.entity_graph_service import formal_name_index
        formal = formal_name_index(root)
        for k, vals in formal.items():
            if k == "角色":
                known["角色"] |= set(vals)
    except Exception:
        pass

    def _reject(name: str) -> bool:
        if _base_reject_name(name):
            return True
        if name in known["角色"]:
            return True
        if any(name in k or k in name for k in known["角色"] if k):
            return True
        return False

    out = _scan_text_candidates(text, chapter, _reject)
    for c in out:
        c["possible_match"] = _related(c["name"], known["角色"])
    return {"ok": True, "chapter": int(chapter), "candidates": out,
            "stats": {"total": len(out), "by_kind": {"角色": len(out), "地点": 0, "物品": 0}}}


def _ingest_graph_safe(root: Path, chapter: int, text: str) -> dict[str, Any]:
    """定稿后增量建图（失败不影响采纳主流程，但把错误原样放回结果）。"""
    try:
        from server.services.entity_graph_service import ingest_chapter
        res = ingest_chapter(root, int(chapter), text=text or "")
        if res.get("ok"):
            return {
                "ok": True, "saved_to": res.get("saved_to"),
                "nodes_created": res.get("nodes_created", 0),
                "nodes_merged": res.get("nodes_merged", 0),
                "edges_created": res.get("edges_created", 0),
                "edges_merged": res.get("edges_merged", 0),
                "conflicts_added": res.get("conflicts_added", 0),
                "nodes_total": res.get("nodes_total", 0),
                "edges_total": res.get("edges_total", 0),
                "status": (res.get("meta") or {}).get("status"),
            }
        return {"ok": False, "error": str(res.get("error") or "增量建图失败")[:200]}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"增量建图异常：{str(e)[:200]}"}


def pending_from_text(root: Path, chapter: int, text: str) -> dict[str, Any]:
    """采纳后兜底：正文里的疑似新角色进待确认（幂等，不建正式卡）+ 增量建图。"""
    res = collect_text_candidates(root, chapter, text)
    if not res.get("ok"):
        return res
    if not res["candidates"]:
        graph = _ingest_graph_safe(root, chapter, text)
        return {"ok": True, "added": 0, "total": 0, "candidates": [],
                "stats": res["stats"], "saved_to": "canon/待确认实体.json",
                "note": "正文里没有识别到新角色名", "entity_graph": graph}
    out = _merge_pending(root, res["candidates"])
    out["candidates"] = [{"kind": c["kind"], "name": c["name"]} for c in res["candidates"]]
    out["stats"] = res["stats"]
    out["entity_graph"] = _ingest_graph_safe(root, chapter, text)
    return out


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _write_json_verified(path: Path, doc: dict) -> bool:
    """落盘后逐字读回（T3）。"""
    payload = json.dumps(doc, ensure_ascii=False, indent=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload, encoding="utf-8")
    return path.read_text(encoding="utf-8") == payload


def _card_for(kind: str, target: str, seen_in: list, quotes: list, ts: str) -> dict:
    """按现有正式卡结构生成卡片：事实字段留空交人补，来源留可追溯块。

    空字符串不是"猜"，是明确的人审未填；不把待确认条目的 confidence/
    possible_match 等推理字段搬进正式卡（一个事实只放一处）。
    """
    source = {
        "promoted_from": PENDING_REL,
        "promoted_at": ts,
        "seen_in": list(seen_in),
        "evidence_quote": quotes[0] if quotes else "",
        "evidence_quotes": list(quotes),
    }
    if kind == "角色":
        return {
            "id": target, "name": target, "role": "", "description": "",
            "voice": "", "syntax_ban": "", "want_deep": "", "believes_wrong": "",
            "weakness_bait": "", "tension": "", "source": source,
        }
    if kind == "地点":
        return {"name": target, "type": "", "description": "", "region": "",
                "source": source}
    return {"name": target, "kind": "", "owner": "",
            "state": {"unit": "", "price": "", "scarcity": ""}, "source": source}


def _backup_before_write(root: Path, path: Path) -> dict[str, Any] | None:
    """写前备份（同目录 ``<name>.<ts>.bak``，与 assets.py 备份口径一致）。"""
    if not path.is_file():
        return None
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    bak = path.with_name(f"{path.name}.{ts}.bak")
    n = 1
    while bak.exists():
        bak = path.with_name(f"{path.name}.{ts}_{n}.bak")
        n += 1
    shutil.copy2(path, bak)
    src_size = path.stat().st_size
    if not bak.is_file() or bak.stat().st_size != src_size:
        raise OSError(f"备份字节数不一致：{bak.name}")
    if bak.read_bytes() != path.read_bytes():
        raise OSError(f"备份内容校验失败：{bak.name}")
    try:
        rel = str(bak.relative_to(root)).replace("\\", "/")
    except ValueError:
        rel = str(bak)
    return {"path": rel, "bytes": src_size}


def promote_entity(root: Path, kind: str, name: str, *,
                   as_name: str | None = None) -> dict[str, Any]:
    """人审确认后把待确认实体提升为正式卡（不自动调用，只走 API）。

    拒绝条件：kind 不合法 / 名字为空 / 待确认里没有这条 / 状态已不是待确认
    （已提升或已忽略）/ 正式卡已有同名（不重复建卡、不自动合并冲突）。
    写前对正式卡与待确认文件做 .bak 备份；写后读回校验（T3）。
    只写 canon 正式卡与待确认文件，不碰正文。
    """
    root = Path(root)
    kind = str(kind or "").strip()
    name = str(name or "").strip()
    if kind not in _FORMAL:
        return {"ok": False, "error": f"kind 只能是 角色/地点/物品，收到「{kind}」"}
    if not name:
        return {"ok": False, "error": "name 不能为空"}

    pend_path = safe_join(root, PENDING_REL)
    if not pend_path.is_file():
        return {"ok": False, "error": "没有 canon/待确认实体.json（还没有候选实体）"}
    try:
        pend = _read_json(pend_path)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"待确认实体.json 解析失败：{e}"}

    items = pend.get("items")
    if not isinstance(items, list):
        return {"ok": False, "error": "待确认实体.json 缺少 items 列表"}
    idx, rec = -1, None
    for i, x in enumerate(items):
        if (isinstance(x, dict) and str(x.get("kind") or "").strip() == kind
                and str(x.get("name") or "").strip() == name):
            idx, rec = i, x
            break
    if rec is None:
        return {"ok": False, "error": f"待确认实体里没有「{kind}:{name}」"}
    status = str(rec.get("status") or "待确认")
    if status != "待确认":
        return {"ok": False, "error": f"「{kind}:{name}」状态是「{status}」，不能重复提升"}

    target = str(as_name or "").strip() or name
    if len(target) > 24:
        return {"ok": False, "error": "正式名过长（≤24 字）"}

    rel, key = _FORMAL[kind]
    card_path = safe_join(root, rel)
    old_text = card_path.read_text(encoding="utf-8-sig") if card_path.is_file() else None
    if old_text is None:
        doc: dict[str, Any] = {key: []}
    else:
        try:
            doc = json.loads(old_text)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"{rel} 解析失败，先修文件再提升：{e}"}
    rows = doc.get(key)
    if not isinstance(rows, list):
        rows = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        if str(r.get("name") or r.get("id") or "").strip() == target:
            return {"ok": False, "error": f"{rel} 已有「{target}」，不重复建卡"}

    ts = datetime.now().isoformat(timespec="seconds")
    seen_in = [int(c) for c in (rec.get("seen_in") or []) if str(c).isdigit() or isinstance(c, int)]
    quotes = [str(q) for q in (rec.get("evidence_quotes") or []) if str(q).strip()]
    card = _card_for(kind, target, seen_in, quotes, ts)

    rows.append(card)
    doc[key] = rows

    # 阶段D：写前备份（正式卡已存在才备份；新建卡无旧文件可备）
    backups: list[dict[str, Any]] = []
    try:
        for pth in (card_path, pend_path):
            b = _backup_before_write(root, pth)
            if b is not None:
                backups.append({"target": str(pth.relative_to(root)).replace("\\", "/"), **b})
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"写前备份失败：{e}"}

    if not _write_json_verified(card_path, doc):
        return {"ok": False, "error": f"{rel} 读回不一致"}

    # 待确认条目标记已提升（保留原 seen_in / evidence_quotes，不动人审痕迹）
    rec["status"] = "已提升"
    rec["promoted_to"] = f"{rel}::{target}"
    rec["promoted_as"] = target
    rec["promoted_at"] = ts
    rec["id"] = str(rec.get("id") or f"{kind}:{name}")
    items[idx] = rec
    pend["items"] = items
    pend["updated_at"] = ts
    if not _write_json_verified(pend_path, pend):
        # 回滚正式卡，避免"卡建了但待确认还是待确认"的半状态
        if old_text is None:
            card_path.unlink(missing_ok=True)
        else:
            card_path.write_text(old_text, encoding="utf-8")
        return {"ok": False, "error": "待确认实体.json 读回不一致（正式卡已回滚）"}

    return {"ok": True, "kind": kind, "name": target,
            "source_name": name, "saved_to": rel,
            "pending_to": PENDING_REL, "card": card,
            "backups": backups,
            "backup_paths": [b["path"] for b in backups]}
