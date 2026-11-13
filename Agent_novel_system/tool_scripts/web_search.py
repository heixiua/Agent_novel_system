# -*- coding: utf-8 -*-
"""
Keenable 联网搜索（通用工具：小说系统 Creator 用，DSH 任何脚本/会话也可用）

零第三方依赖（纯 urllib），任何 Python 3.9+ 直接跑。

用法（CLI）：
    python web_search.py "龙族 江南 世界观设定"
    python web_search.py "北京地铁末班车时间" -n 8
    python web_search.py "金阙市 真实原型" --json     # 机器可读

用法（import）：
    from web_search import web_search
    results = web_search("查询词", top_n=5)
    # -> [{"title":..., "url":..., "snippet":...}, ...]

密钥来源（优先级从高到低）：
    1. 环境变量 KEENABLE_API_KEY
    2. DSH_HOME（默认 ~/.dsh）/.env 里的 KEENABLE_API_KEY（本机默认）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path
from typing import List, Dict

ENV_FILE = Path(os.environ.get("DSH_HOME", str(Path.home() / ".dsh"))) / ".env"
DEFAULT_BASE_URL = "https://api.keenable.ai"


def _load_key() -> str:
    key = os.environ.get("KEENABLE_API_KEY", "").strip()
    if key:
        return key
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("KEENABLE_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise RuntimeError(
        "KEENABLE_API_KEY 未找到（检查环境变量或 " + str(ENV_FILE) + "）")


def web_search(query: str, top_n: int = 5,
               timeout: int = 30) -> List[Dict[str, str]]:
    """调用 Keenable 搜索，返回 [{title,url,snippet}]。失败抛异常。"""
    base = os.environ.get("KEENABLE_API_URL", "").strip()
    if not base and ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("KEENABLE_API_URL="):
                base = line.split("=", 1)[1].strip()
                break
    base = base or DEFAULT_BASE_URL

    body = json.dumps({"query": query, "max_results": top_n}).encode()
    req = urllib.request.Request(
        base.rstrip("/") + "/v1/search",
        data=body,
        headers={
            "Authorization": "Bearer " + _load_key(),
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    out: List[Dict[str, str]] = []
    for r in payload.get("results", [])[:top_n]:
        out.append({
            "title": (r.get("title") or "").strip(),
            "url": (r.get("url") or "").strip(),
            "snippet": (r.get("snippet") or r.get("description") or "").strip(),
        })
    return out


def main() -> int:
    if len(sys.argv) > 0 and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows GBK 控制台防崩
    ap = argparse.ArgumentParser(description="Keenable 联网搜索")
    ap.add_argument("query", help="搜索词")
    ap.add_argument("-n", "--num", type=int, default=5, help="结果条数（默认5）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    try:
        results = web_search(args.query, top_n=args.num)
    except Exception as e:
        print(f"搜索失败: {type(e).__name__}: {e}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=1))
    else:
        if not results:
            print("（无结果）")
        for i, r in enumerate(results, 1):
            print(f"[{i}] {r['title']}")
            print(f"    {r['url']}")
            if r["snippet"]:
                snip = r["snippet"][:200] + ("…" if len(r["snippet"]) > 200 else "")
                print(f"    {snip}")
            print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
