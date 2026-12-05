"""文本与标题口径（一处定义，导出/索引/恢复共用）。

历史坑：
- 导出时无条件拼「第N章 + 标题」，导入的标题本身已含「第一章」，结果
  `第1章 第一章 长书测试1`（内测 P3-05）。
- 删章恢复/重建索引时标题一律写 ""，恢复后变「未命名」（内测 P2-09）。

所以标题前缀的"剥"和"补"只能有一套实现。
"""
from __future__ import annotations

import re
from pathlib import Path

_CN_DIGITS = "零一二三四五六七八九"
_CN_UNITS = ("", "十", "百", "千")


def cn_num(n: int) -> str:
    """阿拉伯数字 → 中文小写数字（1..9999）。用于匹配「第一章」这类标题。"""
    if n <= 0 or n >= 10000:
        return str(n)
    parts: list[str] = []
    zero = False
    for i, unit in enumerate(_CN_UNITS):
        d = (n // (10 ** i)) % 10
        if d == 0:
            zero = True
            continue
        if zero and parts:
            parts.append("零")
        zero = False
        parts.append(_CN_DIGITS[d] + unit)
    s = "".join(reversed(parts))
    if n < 20 and s.startswith("一十"):
        s = s[1:]
    return s


_PREFIX_SEP = r"[\s:：·、._\-—－]*"
# 任意章号前缀（含阿拉伯/中文数字），用于"这行本身是章标题"的判定
_ANY_PREFIX = re.compile(r"^第\s*[0-9０-９一二三四五六七八九十百千零两]+\s*章" + _PREFIX_SEP)


def strip_chapter_prefix(title: str, number: int) -> str:
    """去掉标题开头与本 chapter 号一致的「第N章 / 第X章」前缀。

    只剥**编号一致**的前缀：`第1章 第一章 长书测试1` → `长书测试1`；
    编号对不上时保持原样（可能是作者故意写的卷首语/引子）。
    """
    t = (title or "").strip()
    if not t:
        return ""
    nums = {str(number), cn_num(number), f"{number:02d}"}
    pat = re.compile(
        r"^第\s*(" + "|".join(re.escape(x) for x in sorted(nums, key=len, reverse=True)) + r")\s*章" + _PREFIX_SEP
    )
    m = pat.match(t)
    if not m:
        return t
    return t[m.end():].strip()


def titled_chapter_label(number: int, title: str) -> str:
    """统一的「第N章 标题」标签：标题已带同号前缀时不再重复。"""
    rest = strip_chapter_prefix(title, number)
    return f"第{number}章 {rest}".strip() if rest else f"第{number}章"


_FIRST_LINE_MAX = 60


def title_from_text(text: str, number: int) -> str:
    """从正文首行回填标题（P2-09 兜底：禁止一律 title=""）。

    规则：取第一行非空文本。是「第N章 …」这种章标题就剥掉编号取后半；
    是短标题行就用；是正文句子就不当作标题（返回 ""，界面显示「第N章」也不会是「未命名」）。
    """
    for raw in (text or "").splitlines():
        line = raw.strip().lstrip("#").strip()
        if not line:
            continue
        if _ANY_PREFIX.match(line):
            rest = strip_chapter_prefix(line, number)
            if rest == line:
                # 编号对不上：仍按"这一行是章标题"处理，去掉任意编号前缀
                rest = _ANY_PREFIX.sub("", line).strip()
            return rest if 0 < len(rest) <= _FIRST_LINE_MAX else ""
        # 普通首行：像标题的（短、不以句末标点结尾）才当标题，避免把正文第一句当标题
        if len(line) <= 24 and not line.endswith(("。", "！", "？", "”")):
            return line
        return ""
    return ""


def title_from_path(rel_path: str, number: int) -> str:
    """文件名兜底：`chapters/第100章.md` → ""（界面显示「第100章」，不再是「未命名」）。"""
    stem = Path(rel_path).stem
    rest = strip_chapter_prefix(stem, number)
    return rest if rest and rest != stem else ""
