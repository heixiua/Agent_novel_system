# -*- coding: utf-8 -*-
"""追加章纲卡"截图式"布局 CSS（无边框流式，一次覆盖旧规则）"""
from pathlib import Path
p = Path(r"D:\AI sandbox\dsh-sandbox\Replicate_anything\workbench\styles.css")
css = """

   /* ===== 章纲编辑卡 · 按马良截图真源重做布局（无边框流式/单滚动/层次标题） ===== */
   #outlineCard{width:min(680px,92vw)!important;max-height:94vh!important;}
   #outlineCard .oc-body{overflow-y:auto!important;overflow-x:hidden;padding:8px 40px 32px!important;}
   /* 章节导航胶囊 */
   .oc-crumbs{display:flex;gap:8px;justify-content:center;padding:14px 0 6px;}
   .oc-pill{font-size:11px;padding:4px 12px;border-radius:14px;background:var(--line-soft);
            color:var(--ink-2);white-space:nowrap;}
   /* 居中大标题 + 菱形装饰 */
   .oc-bigtitle{text-align:center;font-size:22px;font-weight:600;color:var(--ink);
                margin:6px 0 0;letter-spacing:.02em;font-family:var(--font-read);}
   .oc-dot{text-align:center;color:var(--ink-3);font-size:11px;margin:10px 0 4px;}
   /* 字段段：无边框、大间距 */
   .oc-sec{margin:26px 0;}
   .oc-sec-hd{display:flex;align-items:center;gap:7px;font-size:14px;font-weight:600;
              color:var(--ink);margin:0 0 10px;}
   .oc-dia{color:var(--ink-3);font-size:11px;}
   .oc-sec-hd .oc-meta{margin-left:auto;font-size:10px;color:var(--ink-3);font-weight:400;}
   .oc-sec-body{font-family:var(--font-read);font-size:13.5px;line-height:1.95;color:var(--ink);
                outline:none;white-space:pre-wrap;word-break:break-word;}
   .oc-sec-body:focus{background:var(--accent-soft);border-radius:4px;}
   /* 场景拍 */
   .oc-beat{margin:16px 0 22px;}
   .oc-beat-hd{font-size:13px;font-weight:600;color:var(--ink);margin:0 0 8px;
               display:flex;align-items:baseline;gap:6px;}
   .oc-budget{font-size:11px;font-weight:400;color:var(--ink-3);outline:none;}
   .oc-budget:focus{background:var(--accent-soft);border-radius:3px;}
   /* 隐藏旧的带框输入样式影响 */
   #outlineCard .oc-field{display:none!important;}
"""
txt = p.read_text(encoding="utf-8")
if "oc-bigtitle" not in txt:
    p.write_text(txt.rstrip() + css, encoding="utf-8", newline="\n")
    print("appended", len(css))
else:
    print("skip")
