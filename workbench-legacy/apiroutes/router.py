"""路由注册与分发

设计：每个业务域一个 handler 模块，暴露 `handle(h, parts, method, query) -> bool`。
返回 True 表示已处理（响应已发出），False 表示不归我管（继续找下一个）。

这样 `do_GET` / `do_POST` 里只剩一个循环，不再有 1300 行 if 分支。

域划分（按业务，不按 URL 前缀）：
  chapters  章节正文 / 版本 / 回滚 / 档案 / 事实账
  assets    资产（世界观/人物/伏笔/大纲的读与改）
  canon     结构化真源（characters.json / foreshadow.json / waivers / memory）
  ai        AI 能力（重写/对话/审稿/生成/补全）
  review    审查（闸门/时间线/文风/feedback）
  tasks     任务与运行记录
  books     作品级（列表/建书）
  static    静态文件（index.html / mock）
"""
from __future__ import annotations

from . import chapters, assets, canon, ai, review, tasks, books, static, ai_assets

# 顺序有讲究：越具体的先匹配（static 最后，它兜底 index.html）
HANDLERS = [
    ai_assets,   # AI/资产/角色 POST 路由（从 server.py 整段外移）
    tasks,      # /api/tasks/*
    books,      # /api/book*
    canon,      # /api/canon* /api/character* /api/memory* /api/waivers* /api/foreshadow* /api/people
    assets,     # /api/assets* /api/outline* /api/readfile /api/edittext /api/asset_draft*
    chapters,   # /api/chapter* /api/archive /api/dossier
    ai,         # /api/rewrite /api/chat /api/gen_* /api/review /api/fill_card /api/card_adopt
    review,     # /api/gate* /api/timeline /api/style /api/feedback
    static,     # / , /index.html , /mock*
]


def dispatch(h, parts, method: str, query: dict) -> bool:
    """把请求交给各 handler。返回 True 表示已处理。"""
    for mod in HANDLERS:
        fn = getattr(mod, "handle", None)
        if fn is None:
            continue
        try:
            if fn(h, parts, method, query):
                return True
        except Exception as e:
            # 单个 handler 出错不该拖垮整个服务
            import traceback
            traceback.print_exc()
            try:
                from infra.io_utils import send_json
                send_json(h, 500, {"ok": False, "error": f"{mod.__name__} 处理失败：{e}"})
            except Exception:
                pass
            return True
    return False
