"""LLM 返回 JSON 的宽容解析：剥 fence、弯引号/反斜杠/漏引号/漏逗号修补、括号配对抓取。"""
from __future__ import annotations

import json
import re
from typing import Any

def strip_code_fence(text: str) -> str:
    """模型常把 JSON 包在 ```json 里，剥掉。"""
    t = text.strip()
    m = re.match(r"^```[a-zA-Z]*\s*\n(.*?)\n```\s*$", t, re.S)
    return (m.group(1) if m else t).strip()


def _repair_smart_quote_values(text: str) -> str:
    """把模型把 JSON 字符串边界写成中文弯引号的常见畸形修回 ASCII。

    只处理“键: “值””整行形态，值内部的弯引号保持原样（它们不是 JSON 边界）。
    典型：`"quote": “我要搬鱼。”沈砚说，“筐太重了。”`
    """
    out: list[str] = []
    pat = re.compile(r'^(\s*"(?:[^"\\]|\\.)*"\s*:\s*)“(.+)”(\s*[,}]?\s*)$')
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = pat.match(line)
        if not m:
            out.append(line)
            continue
        inner = m.group(2).replace('"', '\\"')
        suffix = m.group(3)
        if not suffix.strip():
            # 原模型经常漏掉字符串后的逗号；只有下一行还是键时才补，避免尾逗号。
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines) and re.match(r'\s*"', lines[j]):
                suffix = ","
        out.append(f'{m.group(1)}"{inner}"{suffix}')
    return "\n".join(out)


def _repair_unquoted_string_values(text: str) -> str:
    """修模型漏写字符串起始引号的行：`"role":功能性角色",`。

    只处理“键: 非引号开头 + 行尾闭合引号”的非法行；合法 JSON 行以
    引号开头，不会被误改。
    """
    out: list[str] = []
    pat = re.compile(
        r'^(\s*"(?:[^"\\]|\\.)*"\s*:\s*)'
        r'([^\s"\[\]{},][^"\n]*?)"(\s*[,}]?\s*)$'
    )
    for line in text.splitlines():
        m = pat.match(line)
        if m:
            out.append(f'{m.group(1)}"{m.group(2)}"{m.group(3)}')
        else:
            out.append(line)
    return "\n".join(out)


def _repair_unclosed_json_lines(text: str) -> str:
    """模型经常在长句 why/fix 末尾漏掉 ASCII 引号/逗号；按行补齐。"""
    lines = text.splitlines()
    out: list[str] = []
    key_re = re.compile(r'^\s*"(?:[^"\\]|\\.)*"\s*:')
    for i, line in enumerate(lines):
        if key_re.match(line) and line.count('"') % 2 == 1:
            line += '"'
        stripped = line.rstrip()
        # 对象/数组的开头不是“缺逗号的值行”，不能补逗号（`"protagonist": {`）。
        if key_re.match(line) and not stripped.endswith(("{", "[")):
            if not stripped.endswith((",", "}")):
                j = i + 1
                while j < len(lines) and not lines[j].strip():
                    j += 1
                if j < len(lines) and re.match(r'\s*"(?:[^"\\]|\\.)*"\s*:', lines[j]):
                    line = line.rstrip() + ","
        out.append(line)
    return "\n".join(out)


def _clean_parsed_strings(obj: Any) -> Any:
    """清掉 JSON 里被当成转义解析出来的回车（2026-12-08 实包）。

    `$\\rightarrow$` 在 JSON 里是合法转义 `\\r`，json.loads 会解析成「CR + ightarrow」，
    写盘时再被 T3 读回校验判成不一致。这里统一把这段还原成箭头，其余裸 CR 删除。
    """
    if isinstance(obj, str):
        return obj.replace("\rightarrow", "→").replace("\r", "")
    if isinstance(obj, list):
        return [_clean_parsed_strings(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _clean_parsed_strings(v) for k, v in obj.items()}
    return obj


def _repair_json_backslashes(t: str) -> str:
    """修模型把 LaTeX 命令写进 JSON 字符串导致的非法转义（2026-12-08 实包）。

    实测：章纲卡写 `$\\le$` / `$\\rightarrow$`，`JSONDecodeError` 直接判整卡失败。
    规则：`\\` 后跟合法单字母转义（n/r/t/b/f）或 `\\u` 保持原样；其余字母串
    （如 `\\le`、`\\rightarrow`）补成 `\\\\`，让原文按字面保留。
    """
    def repl(m: re.Match) -> str:
        """修复 JSON 非法转义：合法转义保留，其余反斜杠双写。"""
        word = m.group(1)
        if word in ("n", "r", "t", "b", "f", "u"):
            return m.group(0)
        return "\\\\" + word

    return re.sub(r"\\([A-Za-z]+)", repl, t)


def parse_json_loose(text: str) -> Any:
    """宽容解析模型返回的 JSON（剥 fence → 直接 loads → 抓第一个完整 JSON 值）。

    同时支持 **对象 `{...}` 和数组 `[...]`**（2026-11-30 修：原来只抓花括号，
    导致关系抽取返回数组时解析成 None）。
    2026-12-07：修模型用中文弯引号当 JSON 字符串边界（Agnes 实测会把
    `"quote": “原文”` 写成非法 JSON，导致整章质检被判 failed）。
    """
    t = strip_code_fence(text)
    # 先按原样解析：模型有时输出完全合法的 JSON，后面的“修补”反而会把它改坏。
    # strict=False 允许字符串里的裸换行（模型长 logline 常见），但不接受缺引号/缺逗号。
    try:
        return _clean_parsed_strings(json.loads(t, strict=False))
    except json.JSONDecodeError:
        pass
    t = _repair_smart_quote_values(t)
    t = _repair_json_backslashes(t)
    try:
        return _clean_parsed_strings(json.loads(t, strict=False))
    except json.JSONDecodeError:
        pass
    t = _repair_unquoted_string_values(t)
    try:
        return _clean_parsed_strings(json.loads(t, strict=False))
    except json.JSONDecodeError:
        pass
    t = _repair_unclosed_json_lines(t)
    try:
        return _clean_parsed_strings(json.loads(t, strict=False))
    except json.JSONDecodeError:
        pass

    # 抓第一段完整的 [] 或 {}
    starts = [i for i in (t.find("["), t.find("{")) if i >= 0]
    if not starts:
        return None
    start = min(starts)
    opener = t[start]
    closer = "]" if opener == "[" else "}"

    # 括号配对扫描（跳过字符串内的括号）
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(t)):
        ch = t[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                try:
                    return _clean_parsed_strings(json.loads(t[start: i + 1]))
                except json.JSONDecodeError:
                    return None
    return None
