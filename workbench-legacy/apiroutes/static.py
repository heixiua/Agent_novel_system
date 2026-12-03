"""静态文件（/ /index.html /mock* /_ui_refs/*）

职责：返回前端文件。放在 handler 链最后，兜底 index.html。
"""
from __future__ import annotations
from infra.paths import STATIC

MOCK_MAP = {
    # 新方案 mock（信息架构收敛），自包含单文件，放 STATIC 根
    "/mockplan": ("mock-plan.html", ""),
    "/mockpaper": ("mock-paper.html", ""),
    # 旧三视觉稿：目录治理时 _ui_refs 移到 _refs/workbench-refs/，这里同步修正死链
    "/mock1": ("v1-suzhi.html", "../_refs/workbench-refs/_ui_refs/mock"),
    "/mock2": ("v2-gexian.html", "../_refs/workbench-refs/_ui_refs/mock"),
    "/mock3": ("v3-fushi.html", "../_refs/workbench-refs/_ui_refs/mock"),
    "/mock": ("ui-mock.html", ""),
}


def _serve(h, path) -> bool:
    if not path.is_file():
        return False
    body = path.read_bytes()
    h.send_response(200)
    h.send_header("Content-Type", "text/html; charset=utf-8")
    h.send_header("Content-Length", str(len(body)))
    h.end_headers()
    h.wfile.write(body)
    return True


def _serve_404(h) -> bool:
    """自定义 404 页（不是空白错误页）。"""
    f = STATIC / "404.html"
    if not f.is_file():
        return False
    body = f.read_bytes()
    h.send_response(404)
    h.send_header("Content-Type", "text/html; charset=utf-8")
    h.send_header("Content-Length", str(len(body)))
    h.end_headers()
    h.wfile.write(body)
    return True


def handle(h, parts, method: str, query) -> bool:
    if method != "GET":
        return False
    p = "/" + "/".join(parts) if parts else "/"

    # mock 稿
    if p in MOCK_MAP:
        name, sub = MOCK_MAP[p]
        f = (STATIC / sub / name) if sub else (STATIC / name)
        if _serve(h, f):
            return True
        h.send_error(404, name + " missing")
        return True

    # 404 页本身
    if p == "/404.html":
        if _serve(h, STATIC / "404.html"):
            return True

    # 首页
    if p in ("/", "/index.html"):
        if _serve(h, STATIC / "index.html"):
            return True
        h.send_error(404, "index.html missing")
        return True

    # 其他静态资源（css/js/png/svg 等）
    if parts and not parts[0].startswith("api"):
        cand = (STATIC / "/".join(parts)).resolve()
        try:
            cand.relative_to(STATIC.resolve())
        except ValueError:
            return False
        if cand.is_file():
            body = cand.read_bytes()
            h.send_response(200)
            ext = cand.suffix.lower()
            ctype = {".css": "text/css", ".js": "application/javascript",
                     ".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml",
                     ".json": "application/json", ".ico": "image/x-icon",
                     ".woff2": "font/woff2"}.get(ext, "application/octet-stream")
            if ext in (".css", ".js", ".json", ".svg"):
                ctype += "; charset=utf-8"
            h.send_header("Content-Type", ctype)
            h.send_header("Content-Length", str(len(body)))
            h.end_headers()
            h.wfile.write(body)
            return True
        # 静态路径但文件不存在 → 404 页（不认领 /api/ 路径）
        if _serve_404(h):
            return True

    return False
