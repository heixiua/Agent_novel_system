# -*- coding: utf-8 -*-
"""
小说阅读浏览器 · 生成器
=======================
扫描 Agent_novel_system/02_数据/书库/<书名>/ 里的正文与大纲，
生成一个自包含的 reader.html（单文件，双击即读，无需服务器/依赖）。

用法：
    python build_reader.py                 # 读 active_book.json 指定书
    python build_reader.py --book 书名      # 指定某本书
    python build_reader.py --all           # 生成所有书（index 里切换）

生成后：本目录下的 reader.html 就是阅读浏览器。
每写完新章节，重跑一次本脚本即可刷新 reader.html。
"""
import argparse
import html
import json
import re
import sys
from pathlib import Path

# 项目根：本脚本位于  <项目根>/阅读器/build_reader.py
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SYS_ROOT = PROJECT_ROOT / "Agent_novel_system"
BOOK_LIB = SYS_ROOT / "02_数据" / "书库"
OUT_DIR = Path(__file__).resolve().parent


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def md_to_html(text: str) -> str:
    """轻量 markdown → HTML：只处理标题、段落、粗体、行内代码。正文是纯段落。"""
    lines = text.splitlines()
    out = []
    para = []
    def flush():
        if para:
            p = "".join(para).strip()
            # 行内：粗体 / 代码
            p = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", p)
            p = re.sub(r"`([^`]+?)`", r"<code>\1</code>", p)
            if p:
                out.append("<p>" + p + "</p>")
            para.clear()
    for ln in lines:
        if not ln.strip():
            flush()
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", ln)
        if m:
            flush()
            lvl = len(m.group(1))
            out.append(f"<h{lvl}>{html.escape(m.group(2))}</h{lvl}>")
            continue
        para.append(ln)
    flush()
    return "\n".join(out)


def collect_book(book_dir: Path):
    book = {"dir": book_dir.name}
    meta = load_json(book_dir / "00_元数据" / "book.json") or {}
    book["meta"] = meta

    # 正文：顶层工作稿 + 定稿归档（去重：同章号优先顶层工作稿，无则定稿归档）
    # 定稿归档可能叫 第NN章.md / 第NN章_最终定稿.md；_发布包 / .bak 不算正文
    chapters = []
    body_dir = book_dir / "02_正文"
    archive_dir = body_dir / "定稿归档"

    def _scan(files):
        out = []
        for f in sorted(files):
            if f.suffix != ".md" or ".bak" in f.name or "发布包" in f.name:
                continue
            text = f.read_text(encoding="utf-8")
            m = re.match(r"#\s*(.+)\s*$", text.splitlines()[0] if text.splitlines() else "")
            title = m.group(1) if m else f.stem
            cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
            out.append({"name": f.stem, "file": f.name, "title": title,
                        "cjk": cjk, "html": md_to_html(text), "num": _ch_num(f.stem)})
        return out

    top = _scan(body_dir.glob("*.md")) if body_dir.exists() else []
    arc = _scan(archive_dir.glob("*.md")) if archive_dir.exists() else []
    # 按章号合并：顶层优先（工作稿最新），定稿归档补缺
    by_num = {}
    for c in arc:
        by_num[c["num"]] = c
    for c in top:
        by_num[c["num"]] = c
    chapters = sorted(by_num.values(), key=lambda c: c["num"])
    for c in chapters:
        c.pop("num", None)
    book["chapters"] = chapters

    # 发布包（定稿归档/*_发布包.md）
    archive_dir = book_dir / "02_正文" / "定稿归档"
    release = []
    if archive_dir.exists():
        for f in sorted(archive_dir.glob("*发布包.md")):
            text = f.read_text(encoding="utf-8")
            cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
            release.append({"name": f.stem, "title": f.stem, "cjk": cjk, "html": md_to_html(text)})
    book["release"] = release

    # 大纲/规划
    outlines = []
    plan_dir = book_dir / "01_大纲与规划"
    if plan_dir.exists():
        for f in sorted(plan_dir.glob("*.md")):
            text = f.read_text(encoding="utf-8")
            cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
            outlines.append({"name": f.stem, "title": f.stem, "cjk": cjk, "html": md_to_html(text)})
    book["outlines"] = outlines

    # 台账
    ledgers = {}
    for key, fn in (("characters", "characters.json"), ("foreshadow", "foreshadow.json"),
                    ("items", "items.json"), ("continuity", "chapter_continuity.json")):
        ledgers[key] = load_json(book_dir / fn)
    book["ledgers"] = ledgers
    return book


def _ch_num(name: str) -> int:
    m = re.search(r"(\d+)", name)
    return int(m.group(1)) if m else 0


def books():
    result = []
    if not BOOK_LIB.exists():
        return result
    for d in sorted(BOOK_LIB.iterdir()):
        if d.is_dir() and (d / "00_元数据" / "book.json").exists():
            result.append(d)
    return result


def main():
    ap = argparse.ArgumentParser(description="生成小说阅读浏览器 reader.html")
    ap.add_argument("--book", help="指定书目录名")
    ap.add_argument("--all", action="store_true", help="生成全部书")
    args = ap.parse_args()

    active = load_json(SYS_ROOT / "active_book.json") or {}
    active_name = (active.get("active") or "").strip()
    lib = {d.name: d for d in books()}

    targets = []
    if args.all:
        targets = list(lib.values())
    elif args.book:
        if args.book in lib:
            targets = [lib[args.book]]
        else:
            print(f"书不存在: {args.book}"); sys.exit(1)
    elif active_name and active_name in lib:
        targets = [lib[active_name]]
    elif lib:
        targets = [next(iter(lib.values()))]
    else:
        print("书库为空"); sys.exit(1)

    book_data = [collect_book(d) for d in targets]
    _write_reader(book_data, active_name)
    for b in book_data:
        print(f"已生成: {b['dir']}  正文{len(b['chapters'])}章 大纲{len(b['outlines'])}份")
    print("输出: " + str(OUT_DIR / "reader.html"))


def _write_reader(book_data, active_name):
    payload = json.dumps(book_data, ensure_ascii=False)
    # active_name 必须作为 JS 字符串字面量：json.dumps 自动加引号并转义（html.escape 不加引号，中文书名会变成裸标识符导致 JS 报错）
    active_lit = json.dumps(active_name or "", ensure_ascii=False)
    html_doc = _TEMPLATE.replace("__PAYLOAD__", payload).replace("__ACTIVE__", active_lit)
    (OUT_DIR / "reader.html").write_text(html_doc, encoding="utf-8")


_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>小说阅读 · 总控</title>
<style>
:root{
  --bg:#faf7f2; --fg:#2b2620; --muted:#8a8378; --accent:#8a5a3b; --card:#ffffff;
  --border:#e8e0d4; --serif:"Noto Serif SC","Source Han Serif SC","Songti SC","SimSun",serif;
}
[data-theme="dark"]{
  --bg:#171512; --fg:#d9d2c4; --muted:#7d7769; --accent:#c9a07e; --card:#201d19; --border:#3a352c;
}
*{box-sizing:border-box}
body{margin:0;font-family:var(--serif);background:var(--bg);color:var(--fg);line-height:1.9;transition:background .2s,color .2s}
.toolbar{position:sticky;top:0;z-index:20;display:flex;gap:10px;align-items:center;padding:10px 18px;
  background:var(--card);border-bottom:1px solid var(--border);font-size:14px;flex-wrap:wrap}
.toolbar button,.toolbar select{background:var(--bg);color:var(--fg);border:1px solid var(--border);
  border-radius:6px;padding:4px 10px;font-family:inherit;cursor:pointer}
.toolbar button:hover{border-color:var(--accent)}
.wrap{display:flex;min-height:calc(100vh - 49px)}
.side{width:270px;flex-shrink:0;border-right:1px solid var(--border);background:var(--card);
  overflow-y:auto;max-height:calc(100vh - 49px);position:sticky;top:49px;padding:14px 12px;font-size:14px}
.side h3{font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);margin:14px 0 6px}
.side a{display:block;color:var(--fg);text-decoration:none;padding:4px 6px;border-radius:5px;cursor:pointer}
.side a:hover{background:var(--bg)}
.side a.on{color:var(--accent);background:var(--bg);font-weight:600}
.side .meta{color:var(--muted);font-size:12px;margin-top:6px}
.reader{flex:1;max-width:760px;margin:0 auto;padding:34px 34px 90px}
.doc{display:none}
.doc.on{display:block}
.doc h1{font-size:26px;margin:0 0 6px}
.doc .ch-tag{color:var(--muted);font-size:13px;margin-bottom:26px}
.doc p{margin:0 0 1.15em;text-align:justify}
.doc h2,.doc h3{color:var(--accent);margin:1.4em 0 .6em}
.doc code{background:var(--bg);padding:1px 5px;border-radius:4px;font-size:.9em}
.empty{color:var(--muted);text-align:center;padding:80px 0}
.sel-book{margin-right:auto}
.nav-end{margin-top:34px;display:flex;justify-content:space-between;gap:10px}
.nav-end button{background:var(--card);border:1px solid var(--border);color:var(--fg);
  border-radius:6px;padding:6px 14px;font-family:inherit;cursor:pointer}
.nav-end button:hover:not(:disabled){border-color:var(--accent)}
.nav-end button:disabled{opacity:.4;cursor:default}
.ledger-table{width:100%;border-collapse:collapse;font-size:13px;margin-top:10px}
.ledger-table th,.ledger-table td{border:1px solid var(--border);padding:5px 8px;text-align:left;vertical-align:top}
.ledger-table th{background:var(--bg);color:var(--muted);font-weight:600}
.tag{display:inline-block;background:var(--bg);border:1px solid var(--border);border-radius:4px;padding:0 5px;margin:2px;font-size:12px;color:var(--accent)}
.big-title{font-size:20px;margin:6px 0 2px}
.book-meta{font-size:13px;color:var(--muted)}
.one-line{font-size:15px;color:var(--accent);margin-top:6px}
</style>
</head>
<body data-theme="light">
<div class="toolbar">
  <strong>📖 小说阅读</strong>
  <span style="color:var(--muted);font-size:12px">总控 · 阅读浏览器</span>
  <select id="bookSel" class="sel-book"></select>
  <button id="themeBtn">夜间</button>
  <label style="color:var(--muted);font-size:12px">字号 <input id="sizeSlider" type="range" min="14" max="24" value="17" style="vertical-align:middle"></label>
</div>
<div class="wrap">
  <nav class="side" id="side"></nav>
  <main class="reader" id="reader"></main>
</div>
<script>
const DATA = __PAYLOAD__;
const activeBook = __ACTIVE__;
const state = { book: activeBook || (DATA[0]&&DATA[0].dir) || "", view: "chapters", item: null };
const booksByName = {}; DATA.forEach(b=>booksByName[b.dir]=bPub(b));
function bPub(b){return {dir:b.dir,meta:b.meta||{},chapters:b.chapters||[],release:b.release||[],outlines:b.outlines||[],ledgers:b.ledgers||{}}}
const $=s=>document.querySelector(s);
function setActive(n){document.querySelectorAll('.side a').forEach(a=>a.classList.toggle('on',a.dataset.k===''+n));}

function renderSide(){
  const b=booksByName[state.book]; const side=$('#side'); side.innerHTML='';
  if(!b){side.innerHTML='<div class="empty">书库为空</div>';return;}
  const meta=b.meta;
  let h='';
  h+='<div class="big-title">'+esc(b.dir)+'</div>';
  if(meta.genre)h+='<div class="book-meta">'+esc(meta.genre)+' · '+esc(meta.platform||'')+'</div>';
  if(meta.one_line_idea)h+='<div class="one-line">'+esc(meta.one_line_idea)+'</div>';
  h+='<h3>正文</h3>';
  b.chapters.forEach((c,i)=>h+='<a data-k="'+i+'" data-v="chapters" data-i="'+i+'">'+esc(c.title)+' <span style="color:var(--muted);font-size:11px">'+c.cjk+'字</span></a>');
  if(b.release.length){h+='<h3>发布包</h3>';b.release.forEach((c,i)=>h+='<a data-k="r'+i+'" data-v="release" data-i="'+i+'">'+esc(c.title)+'</a>');}
  h+='<h3>大纲与规划</h3>';
  b.outlines.forEach((c,i)=>h+='<a data-k="o'+i+'" data-v="outlines" data-i="'+i+'">'+esc(c.title)+'</a>');
  h+='<h3>台账</h3>';
  h+='<a data-k="led-characters" data-v="ledger" data-i="characters">人物</a>';
  h+='<a data-k="led-foreshadow" data-v="ledger" data-i="foreshadow">伏笔</a>';
  h+='<a data-k="led-items" data-v="ledger" data-i="items">物品</a>';
  h+='<h3>切换书</h3>';
  Object.keys(booksByName).forEach(n=>h+='<a data-k="book-'+n+'" data-v="book" data-i="'+n+'">'+esc(n)+'</a>');
  side.innerHTML=h;
  side.querySelectorAll('a').forEach(a=>a.onclick=()=>{state.view=a.dataset.v;state.item=a.dataset.i;renderReader();renderSide();});
  setActive(state.view==='book'?('book-'+state.item):(state.view==='ledger'?('led-'+state.item):(state.item+'') ) );
}

function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')}

function renderReader(){
  const b=booksByName[state.book]; const r=$('#reader'); if(!b){r.innerHTML='<div class="empty">书库为空</div>';return;}
  let html='';
  const i=parseInt(state.item);
  const body=(h,cls)=>{const docs=b[cls];if(!docs[i])return '';const d=docs[i];
    return '<article class="doc on" id="doc"><h1>'+esc(d.title)+'</h1><div class="ch-tag">'+d.cjk+' 字</div>'+d.html+
      prevNext(state.view,cls,i,docs.length)+'</article>';};
  if(state.view==='chapters')html=body('chapters','chapters');
  else if(state.view==='release')html=body('release','release');
  else if(state.view==='outlines')html=body('outlines','outlines');
  else if(state.view==='book'){const t=booksByName[state.item]||b;const m=t.meta||{};
    html='<article class="doc on"><h1>'+esc(t.dir)+'</h1><div class="book-meta">'+esc(m.genre||'')+' · '+esc(m.platform||'')+' · 已写 '+t.chapters.length+' 章 · 规划 '+esc(m.volume_count||'?')+'卷×'+esc(m.chapters_per_volume||'?')+'章</div><div class="one-line">'+esc(m.one_line_idea||'')+'</div></article>';}
  else if(state.view==='ledger')html=renderLedger(b.ledgers[state.item]);
  else html='<div class="empty">还没有内容</div>';
  r.innerHTML=html;
}
function renderLedger(led){if(!led)return '<div class="empty">台账为空</div>';
  if(Array.isArray(led)){if(led.length===0)return '<div class="empty">台账为空</div>';
    const cols=Object.keys(led[0]);const cell=v=>{if(typeof v==='string')return esc(v);return esc(JSON.stringify(v));};
    let t='<table class="ledger-table"><tr>'+cols.map(c=>'<th>'+esc(c)+'</th>').join('')+'</tr>'+led.map(row=>'<tr>'+cols.map(c=>'<td>'+cell(row[c])+'</td>').join('')+'</tr>').join('')+'</table>';return t;}
  return '<div class="empty">（对象台账，可后续展开）</div>';}
function prevNext(view,cls,i,n){
  const p=i>0?`<button onclick="go(${i-1})">← 上一章</button>`:`<button disabled>← 上一章</button>`;
  const q=i<n-1?`<button onclick="go(${i+1})">下一章 →</button>`:`<button disabled>下一章 →</button>`;
  return `<div class="nav-end">${p}${q}</div>`;
}
function go(x){state.item=String(x);renderReader();renderSide();window.scrollTo(0,0);}

// 工具栏
function initBooks(){const sel=$('#bookSel');sel.innerHTML='';DATA.forEach(b=>{const o=document.createElement('option');o.value=b.dir;o.textContent=b.dir;sel.appendChild(o);});sel.value=state.book;sel.onchange=()=>{state.book=sel.value;state.view='chapters';state.item='0';renderSide();renderReader();};}
$('#themeBtn').onclick=()=>{const d=document.body.dataset.theme==='dark'?'light':'dark';document.body.dataset.theme=d;$('#themeBtn').textContent=d==='dark'?'日间':'夜间';};
$('#sizeSlider').oninput=e=>{document.querySelectorAll('.reader').forEach(()=>{});const r=document.querySelector('.reader');r.style.fontSize=e.target.value+'px';};
initBooks();renderSide();renderReader();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()