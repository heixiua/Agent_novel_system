"""把各浮层的壳统一成 .dlg 三段式，顺带补 Esc 关闭。

2026-12-04：全站 12 个浮层里，只有右键菜单能 Esc 关；设置/备份/用量/体检历史/
文风/工具 都只能点遮罩或 ✕。这里做一次性归一：
- 容器：scrim + .dlg，宽度不改（各面板内容不同，改宽度会挤）
- 头：.dlg-head / .dlg-title / .dlg-sub
- 身：.dlg-body
- 关闭：.tool-btn + 统一 IconClose
- 挂 <EscToClose />
幂等：每处替换统计次数，已改过就跳过。
"""
import io
import os
import re
import sys

ROOT = r"D:\AI sandbox\dsh-sandbox\Replicate_anything\frontend\src"

FILES = {
    "features/workspace/BackupPanel.tsx": "onClose",
    "features/workspace/UsagePanel.tsx": "onClose",
    "features/workspace/GateHistoryPanel.tsx": "onClose",
    "features/workspace/StyleCheckPanel.tsx": "onClose",
    "features/workspace/PolishPanel.tsx": "onClose",
    "features/production/ContinuePanel.tsx": "onClose",
    "features/books/ImportPanel.tsx": "onClose",
}

# 统一替换对（old -> new），逐文件尝试
PAIRS = [
    # 遮罩
    ('className="fixed inset-0 z-50 flex items-center justify-center bg-ink/10"',
     'className="scrim z-50 flex items-center justify-center p-3"'),
    ('className="fixed inset-0 z-[62] flex items-center justify-center bg-ink/15"',
     'className="scrim z-[62] flex items-center justify-center p-3"'),
    ('className="fixed inset-0 z-[70] flex items-center justify-center bg-ink/10"',
     'className="scrim z-[70] flex items-center justify-center p-3"'),
    # 头
    ('<div className="flex shrink-0 items-center gap-2 border-b border-line px-4 py-3">',
     '<div className="dlg-head">'),
    ('<div className="flex items-center border-b border-line px-4 py-3">',
     '<div className="dlg-head">'),
    ('<div className="flex items-center pb-2">',
     '<div className="dlg-head !min-h-0 !pb-2 !shadow-none">'),
    # 标题
    ('className="font-serif text-[15px] font-semibold text-ink"', 'className="dlg-title"'),
    ('className="font-serif text-[14px] font-semibold text-ink"', 'className="dlg-title"'),
    # 副标题
    ('className="truncate text-2xs text-ink-3"', 'className="dlg-sub truncate"'),
    ('className="text-2xs text-ink-3"', 'className="dlg-sub"'),
    ('className="ml-2 text-2xs text-ink-3"', 'className="dlg-sub ml-2"'),
    # 身
    ('className="min-h-0 flex-1 overflow-y-auto px-4 py-3"', 'className="dlg-body"'),
    ('className="max-h-[60vh] overflow-y-auto p-3"', 'className="dlg-body !max-h-[62vh]"'),
    # 关闭
    ('<button className="ml-auto text-ink-3 hover:text-ink" onClick={onClose} aria-label="关闭">\n            ✕\n          </button>',
     '<button className="tool-btn ml-auto" onClick={onClose} aria-label="关闭">\n            <IconClose size={15} />\n          </button>'),
]

ICON_IMPORT = 'import { IconClose } from "@/components/icons";\n'
ESC_IMPORT = 'import { EscToClose } from "@/components/ui/EscToClose";\n'

changed = []
for rel, closer in FILES.items():
    path = os.path.join(ROOT, rel.replace("/", os.sep))
    with io.open(path, "r", encoding="utf-8-sig") as f:
        src = f.read()
    orig = src
    hits = 0
    for old, new in PAIRS:
        if old in src:
            n = src.count(old)
            src = src.replace(old, new)
            hits += n
    # 补 Esc：在 role="dialog" 所在元素的结束 > 后插入
    if "EscToClose" not in src and 'role="dialog"' in src:
        m = re.search(r'role="dialog"[^>]*>', src)
        if m:
            src = src[: m.end()] + "\n        <EscToClose onClose={onClose} />" + src[m.end():]
            hits += 1
    # 补 import
    if "EscToClose" in src and ESC_IMPORT.strip() not in src:
        # 插到最后一个 import 之后
        imports = list(re.finditer(r'^import .*?;\s*$', src, re.M))
        if imports:
            pos = imports[-1].end()
            src = src[:pos] + "\n" + ESC_IMPORT.rstrip() + src[pos:]
            hits += 1
    if "<IconClose" in src and "IconClose" not in src.split("export")[0]:
        imports = list(re.finditer(r'^import .*?;\s*$', src, re.M))
        if imports:
            pos = imports[-1].end()
            src = src[:pos] + "\n" + ICON_IMPORT.rstrip() + src[pos:]
            hits += 1
    if src != orig:
        with io.open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(src)
        changed.append((rel, hits))

for rel, hits in changed:
    print(f"{rel}: {hits} 处")
print(f"共 {len(changed)} 个文件")

