"""旧稿导入：把用户已有的整本 txt / md 拆成章节。

为什么单独一层：老作者迁移是「能不能卖出去」的关键一步（100 章旧稿搬不进来，
再好的生成也没人用）。拆章规则必须是**代码确定性**的，不能靠模型猜——
用户能看见拆出来的章名和字数，错了可以换规则重来。

三种切法：
- auto：先按章节标题正则；识别不到再按长度切
- heading：只按标题，识别不到就报错（让用户改文件）
- length：忽略标题，按目标字数硬切（适合无标题的散文式旧稿）
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# 中文/英文章节标题：整行匹配，避免正文里"第三章说过"被误判。
# 注意用 [ \t] 而不是 \s：\s 会跨行吃掉前面的空行，导致切出来的正文带着标题行。
HEADING_RE = re.compile(
    r"^[ \t]*(?:"
    r"第[零一二三四五六七八九十百千万0-9]{1,6}[章节回幕卷篇](?:[ \t]*[：:、.．]?[ \t]*[^\n]{0,40})?"
    r"|(?:序章|楔子|引子|尾声|后记|番外)(?:[ \t]*[：:、.．]?[ \t]*[^\n]{0,40})?"
    r"|(?:Chapter|CHAPTER)[ \t]+[0-9IVXLC]{1,6}(?:[ \t]*[：:.\-]?[ \t]*[^\n]{0,40})?"
    r")[ \t]*$",
    re.MULTILINE,
)

MAX_CHARS = 8_000_000   # 单文件上限（约 400 万汉字）
MAX_CHAPTERS = 3000


# ── 字数口径（唯一出口）───────────────────────────────────────────────
# 审查 P3：同一份稿子预览说 53 字、入库说 68 字。原因是预览用 len(text)，
# 入库时又把章标题拼进了正文再按"去空白字数"统计，两套算法。
# 现在正文拼装与计数都走这两个函数，预览所示即入库所得。

def chapter_body(ch: "ParsedChapter") -> str:
    """章节落盘的正文字节。

    标题不写进正文：标题已存在 Chapter.title 和文件名里，写作台也会单独渲染，
    再往正文第一行塞一遍，打开就是「第一章 雨夜」出现两次。
    这里保留成函数是为了让"最终正文"只有一个出口，预览字数与入库字数同源。
    """
    return ch.text


def count_chars(s: str) -> int:
    """字数 = 去掉所有空白后的字符数（中文习惯，不含空格换行）。"""
    return len(re.sub(r"\s+", "", s))



@dataclass
class ParsedChapter:
    number: int
    title: str
    text: str


@dataclass
class ParseResult:
    ok: bool
    mode: str
    chapters: list[ParsedChapter] = field(default_factory=list)
    note: str = ""
    error: str = ""


def decode_bytes(raw: bytes) -> tuple[str, str]:
    """按常见中文编码依次试。返回 (文本, 用的编码)。"""
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8(乱码替换)"


def _split_by_heading(text: str) -> list[ParsedChapter]:
    marks = [(m.start(), m.group(0).strip()) for m in HEADING_RE.finditer(text)]
    if len(marks) < 2:
        return []

    chapters: list[ParsedChapter] = []
    # 第一个标题前的内容：够长就当作"前言/序"保留，太短（书名页）丢掉
    head = text[: marks[0][0]].strip()
    if len(head) >= 200:
        chapters.append(ParsedChapter(1, "前言", head))

    for i, (start, title) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else len(text)
        body = text[start:end]
        # 去掉标题行本身
        nl = body.find("\n")
        content = body[nl + 1:].strip() if nl >= 0 else ""
        if not content:
            continue
        chapters.append(ParsedChapter(len(chapters) + 1, title[:60], content))
    return chapters


def _split_by_length(text: str, target: int) -> list[ParsedChapter]:
    """按段落边界切，尽量不在一句话中间断。整本没有空行时退回按句号硬切。"""
    paras = [p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    if not paras:
        return []

    # 整本一大段（旧稿常见：每段只换行不空行）→ 按句末标点硬切
    if len(paras) == 1 and len(paras[0]) > target * 1.2:
        s = paras[0]
        chunks: list[str] = []
        i = 0
        while i < len(s):
            end = min(len(s), i + target)
            if end < len(s):
                floor = i + max(target // 2, 1)
                for j in range(end, floor, -1):
                    if s[j - 1] in "。！？…":
                        end = j
                        break
            chunks.append(s[i:end].strip())
            i = end
        return [ParsedChapter(n + 1, f"第{n + 1}节", c) for n, c in enumerate(chunks) if c]

    chapters: list[ParsedChapter] = []
    buf: list[str] = []
    size = 0
    for p in paras:
        buf.append(p)
        size += len(p)
        if size >= target:
            chapters.append(ParsedChapter(len(chapters) + 1, f"第{len(chapters) + 1}节", "\n\n".join(buf)))
            buf, size = [], 0
    if buf:
        chapters.append(ParsedChapter(len(chapters) + 1, f"第{len(chapters) + 1}节", "\n\n".join(buf)))
    return chapters


def parse(raw: bytes, mode: str = "auto", target_chars: int = 2500) -> ParseResult:
    """解析导入文本为章节列表（自动/标题/长度拆分）并校验上限。"""
    if not raw:
        return ParseResult(False, mode, error="文件是空的")
    text, enc = decode_bytes(raw)
    if len(text) > MAX_CHARS:
        return ParseResult(False, mode, error=f"文件太大（{len(text):,} 字），上限 {MAX_CHARS:,}")

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    chapters: list[ParsedChapter] = []
    used = mode

    if mode in ("auto", "heading"):
        chapters = _split_by_heading(text)
        if not chapters and mode == "heading":
            return ParseResult(False, mode, error="没识别到章节标题（如“第一章 xxx”）。换“按长度切”或整理文件后再试。")
        if chapters:
            used = "heading"

    if not chapters:
        chapters = _split_by_length(text, max(800, int(target_chars)))
        used = "length"

    if len(chapters) > MAX_CHAPTERS:
        return ParseResult(False, mode, error=f"拆出 {len(chapters)} 章，超过上限 {MAX_CHAPTERS}；请先分卷再导入")
    if not chapters:
        return ParseResult(False, mode, error="没有可导入的正文")

    total = sum(count_chars(chapter_body(c)) for c in chapters)
    how = "按章节标题" if used == "heading" else f"按每章约 {target_chars} 字"
    return ParseResult(
        True, used, chapters,
        note=f"编码 {enc}；{how}拆成 {len(chapters)} 章，共 {total:,} 字",
    )
