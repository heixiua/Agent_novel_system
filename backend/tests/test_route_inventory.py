"""路由清单防误删契约（P2-02）。

只读 FastAPI 应用生成的内存 OpenAPI schema，不启动服务、不访问真实数据。
模块级不 import lib.*/server.*；仅在测试函数内 import server.app。
"""
from __future__ import annotations

# 必须保留的 20 条核心路由：path -> 至少包含的 HTTP 方法（大写）
CRITICAL_ROUTES: dict[str, set[str]] = {
    "/api/health": {"GET"},
    "/api/auth/login": {"POST"},
    "/api/books": {"GET", "POST"},
    "/api/books/one-click": {"POST"},
    "/api/books/{book_id}": {"GET"},
    "/api/books/{book_id}/chapters": {"GET", "POST"},
    "/api/books/{book_id}/chapters/{number}": {"GET", "PATCH"},
    "/api/books/{book_id}/chapters/{number}/generate-async": {"POST"},
    "/api/books/{book_id}/next-chapter/generate-async": {"POST"},
    "/api/books/{book_id}/drafts/{name}/adopt": {"POST"},
    "/api/books/{book_id}/chapters/{number}/review": {"POST"},
    "/api/books/{book_id}/assets": {"GET", "POST"},
    "/api/books/{book_id}/assets/{asset_id}/relations": {"GET", "POST"},
    "/api/books/{book_id}/outlines": {"GET", "POST"},
    "/api/books/{book_id}/archive/whole": {"GET"},
    "/api/books/{book_id}/export": {"GET", "POST"},
    "/api/tasks": {"GET", "POST"},
    "/api/tasks/{task_id}": {"GET"},
    "/api/tasks/{task_id}/cancel": {"POST"},
    "/api/settings": {"GET", "PATCH"},
}

# P2-02 判定前实测基线：OpenAPI paths = 108；真死判定为 0 条，故拆后仍为 108。
BASELINE_OPENAPI_PATH_COUNT = 108


def test_critical_routes_present_in_openapi() -> None:
    """关键路由与 HTTP 方法必须继续出现在 OpenAPI 中（防后续清理误删）。"""
    from server.app import app

    paths = app.openapi().get("paths") or {}
    problems: list[str] = []

    for path, expected_methods in CRITICAL_ROUTES.items():
        node = paths.get(path)
        if node is None:
            problems.append(f"缺路径：{path}")
            continue
        actual_methods = {m.upper() for m in node.keys() if m.lower() != "parameters"}
        missing_methods = expected_methods - actual_methods
        if missing_methods:
            problems.append(f"{path} 缺方法：{sorted(missing_methods)}（实际 {sorted(actual_methods)}）")

    assert not problems, "核心路由从 OpenAPI 消失：\n" + "\n".join(problems)
    assert len(CRITICAL_ROUTES) == 20


def test_openapi_path_count_not_shrunk() -> None:
    """OpenAPI 路径总数不得低于 P2-02 清理前基线 108（当前真死路由 0 条）。"""
    from server.app import app

    count = len(app.openapi().get("paths") or {})
    assert count >= BASELINE_OPENAPI_PATH_COUNT, (
        f"OpenAPI 路径数回退：{count} < 基线 {BASELINE_OPENAPI_PATH_COUNT}；"
        "若确为有意删除路由，请同步更新本测试与 P2-02 判定表。"
    )