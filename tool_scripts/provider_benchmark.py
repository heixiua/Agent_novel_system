"""
供应商压测脚本 — 逐个测试所有API供应商的响应速度、成功率、输出长度

用法:
    python tool_scripts/provider_benchmark.py
    python tool_scripts/provider_benchmark.py --quick  # 快速模式(短prompt)
    python tool_scripts/provider_benchmark.py --provider glm  # 只测单个供应商
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
API_CALL_SCRIPT = PROJECT_ROOT / "tool_scripts" / "codex_api_call.py"
PYTHON_EXE = sys.executable

# 供应商配置（直接从 codex_api_config.yaml 摘取）
PROVIDERS = {
    "glm": {"name": "GLM-4.7-Flash", "base_url": "https://open.bigmodel.cn/api/paas/v4"},
    "agnes_enterprise": {"name": "Agnes企业版", "base_url": "https://apihub.agnes-ai.com/v1"},
    "agnes": {"name": "Agnes个人版", "base_url": "https://apihub.agnes-ai.com/v1"},
    "nvidia_deepseek": {"name": "NVIDIA DeepSeek V4", "base_url": "https://integrate.api.nvidia.com/v1"},
    "siliconflow": {"name": "硅基流动", "base_url": "https://api.siliconflow.cn/v1"},
    "qwen_local": {"name": "千问2.5 7B (本地)", "base_url": "http://localhost:11434/v1"},
}

# 测试prompt（短/中/长）
TEST_PROMPTS = {
    "short": "请用一句话介绍修仙世界观中的'灵气'概念。只输出一句话。",
    "medium": "请用100字左右描述一个修仙世界的基本设定，包括修炼境界、势力格局、核心冲突。",
    "long": "请用300字左右，详细描述一个修仙世界的完整设定，包括：修炼体系（从凡人到最高境界至少5个境界）、势力格局（至少3个势力）、核心冲突、地理设定。要求结构化输出。",
}


def test_provider_direct(provider_id: str, prompt: str, timeout: int = 300) -> dict:
    """
    直接调用指定供应商（绕过降级链，直接指定provider）
    通过 codex_api_call.py 的 --provider 参数（如果支持）或直接HTTP调用
    """
    # 使用 codex_api_call.py 调用，但强制指定单个provider
    # 由于 codex_api_call.py 用 --agent 参数走降级链，我们需要另一种方式
    # 直接用 Python requests 调用

    import requests
    import yaml

    config_path = PROJECT_ROOT.parent / "codex_api_config.yaml"
    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    provider_cfg = config["api_providers"].get(provider_id)
    if not provider_cfg:
        return {"provider": provider_id, "success": False, "error": "配置不存在"}

    base_url = provider_cfg["base_url"]
    api_key = provider_cfg["key"]
    # 模型名映射（与 codex_api_call.py 保持一致）
    MODEL_NAME_MAP = {
        "agnes": "agnes-2.0-flash",
        "agnes_enterprise": "agnes-2.0-flash",
        "glm": "glm-4.7-flash",
        "nvidia_deepseek": "deepseek-ai/deepseek-v4-pro",
        "siliconflow": "Qwen/Qwen2.5-7B-Instruct",
        "qwen_local": "qwen2.5:7b",
    }
    model = MODEL_NAME_MAP.get(provider_id, provider_id)
    provider_timeout = provider_cfg.get("timeout", 120)

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    # 构建请求
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 2048,
        "temperature": 0.7,
    }

    t_start = time.time()
    try:
        resp = requests.post(
            f"{base_url}/chat/completions",
            headers=headers,
            json=payload,
            timeout=min(timeout, provider_timeout),
        )
        elapsed = time.time() - t_start

        if resp.status_code == 200:
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            # 统计中文字数
            cn_chars = sum(1 for c in content if '\u4e00' <= c <= '\u9fff')
            return {
                "provider": provider_id,
                "name": PROVIDERS[provider_id]["name"],
                "success": True,
                "elapsed_seconds": round(elapsed, 1),
                "output_chars": len(content),
                "output_cn_chars": cn_chars,
                "model_used": model,
                "preview": content[:100],
            }
        else:
            return {
                "provider": provider_id,
                "name": PROVIDERS[provider_id]["name"],
                "success": False,
                "elapsed_seconds": round(elapsed, 1),
                "error": f"HTTP {resp.status_code}: {resp.text[:200]}",
            }
    except requests.Timeout:
        elapsed = time.time() - t_start
        return {
            "provider": provider_id,
            "name": PROVIDERS[provider_id]["name"],
            "success": False,
            "elapsed_seconds": round(elapsed, 1),
            "error": f"超时({timeout}s)",
        }
    except Exception as e:
        elapsed = time.time() - t_start
        return {
            "provider": provider_id,
            "name": PROVIDERS[provider_id]["name"],
            "success": False,
            "elapsed_seconds": round(elapsed, 1),
            "error": str(e)[:200],
        }


def main():
    parser = argparse.ArgumentParser(description="供应商压测脚本")
    parser.add_argument("--quick", action="store_true", help="快速模式（只测短prompt）")
    parser.add_argument("--provider", type=str, help="只测指定供应商")
    parser.add_argument("--timeout", type=int, default=300, help="单个供应商超时(秒)")
    args = parser.parse_args()

    providers_to_test = [args.provider] if args.provider else list(PROVIDERS.keys())
    prompt_types = ["short"] if args.quick else ["short", "medium", "long"]

    print("=" * 70)
    print("  供应商压测")
    print(f"  测试供应商: {len(providers_to_test)}个 | 测试prompt: {len(prompt_types)}种")
    print(f"  单次超时: {args.timeout}s")
    print("=" * 70)

    all_results = []
    total_start = time.time()

    for provider_id in providers_to_test:
        name = PROVIDERS[provider_id]["name"]
        print(f"\n{'─' * 70}")
        print(f"📡 测试: {name} ({provider_id})")
        print(f"{'─' * 70}")

        for prompt_key in prompt_types:
            prompt = TEST_PROMPTS[prompt_key]
            print(f"  [{prompt_key}] ", end="", flush=True)

            result = test_provider_direct(provider_id, prompt, args.timeout)
            result["prompt_type"] = prompt_key
            all_results.append(result)

            if result["success"]:
                print(f"✅ {result['elapsed_seconds']}s | {result['output_cn_chars']}字 | {result['preview'][:60]}...")
            else:
                print(f"❌ {result['error']}")

            # 间隔1秒避免触发限流
            time.sleep(1)

        print()

    total_elapsed = time.time() - total_start

    # 汇总报告
    print("\n" + "=" * 70)
    print("  汇总报告")
    print("=" * 70)

    # 按供应商汇总
    provider_stats = {}
    for r in all_results:
        pid = r["provider"]
        if pid not in provider_stats:
            provider_stats[pid] = {
                "name": r["name"],
                "total": 0,
                "success": 0,
                "fail": 0,
                "avg_time": 0,
                "avg_cn_chars": 0,
                "errors": [],
            }
        stats = provider_stats[pid]
        stats["total"] += 1
        if r["success"]:
            stats["success"] += 1
            stats["avg_time"] += r["elapsed_seconds"]
            stats["avg_cn_chars"] += r.get("output_cn_chars", 0)
        else:
            stats["fail"] += 1
            stats["errors"].append(r.get("error", "unknown"))

    # 计算平均值
    for pid, stats in provider_stats.items():
        if stats["success"] > 0:
            stats["avg_time"] = round(stats["avg_time"] / stats["success"], 1)
            stats["avg_cn_chars"] = round(stats["avg_cn_chars"] / stats["success"])
        else:
            stats["avg_time"] = "N/A"
            stats["avg_cn_chars"] = "N/A"

    # 打印表格
    print(f"\n{'供应商':<20} {'成功率':<10} {'平均耗时':<10} {'平均字数':<10} {'错误'}")
    print("-" * 70)
    for pid in providers_to_test:
        stats = provider_stats.get(pid, {})
        if not stats:
            print(f"{PROVIDERS[pid]['name']:<20} {'未测试'}")
            continue
        success_rate = f"{stats['success']}/{stats['total']}"
        avg_time = f"{stats['avg_time']}s" if stats['avg_time'] != "N/A" else "N/A"
        avg_chars = str(stats['avg_cn_chars']) if stats['avg_cn_chars'] != "N/A" else "N/A"
        errors = "; ".join(stats['errors'][:2]) if stats['errors'] else "-"
        print(f"{stats['name']:<20} {success_rate:<10} {avg_time:<10} {avg_chars:<10} {errors[:50]}")

    print(f"\n总耗时: {total_elapsed:.0f}s")

    # 保存JSON报告
    report = {
        "test_time": datetime.now().isoformat(),
        "total_elapsed": round(total_elapsed, 1),
        "provider_stats": {pid: {k: v for k, v in s.items() if k != "errors"} for pid, s in provider_stats.items()},
        "provider_errors": {pid: s["errors"] for pid, s in provider_stats.items() if s["errors"]},
        "details": all_results,
    }
    report_path = PROJECT_ROOT / "03_报告与日志" / "provider_benchmark_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n📄 详细报告: {report_path}")

    # 建议
    print("\n" + "=" * 70)
    print("  建议")
    print("=" * 70)
    for pid, stats in provider_stats.items():
        if stats["success"] == 0:
            print(f"  ❌ {stats['name']}: 完全不可用，建议从降级链移除")
        elif stats["success"] < stats["total"]:
            print(f"  ⚠️ {stats['name']}: 部分失败 ({stats['success']}/{stats['total']})，建议降级链靠后")
        elif stats["avg_time"] != "N/A" and stats["avg_time"] > 30:
            print(f"  🐢 {stats['name']}: 响应慢 ({stats['avg_time']}s)，建议超时设大")
        else:
            print(f"  ✅ {stats['name']}: 正常 ({stats['avg_time']}s/{stats['avg_cn_chars']}字)")


if __name__ == "__main__":
    main()