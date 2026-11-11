"""
Codex Agent API 调用器（5级降级）

用法：
    python tool_scripts/codex_api_call.py --agent writer --prompt "写第20章正文"
    python tool_scripts/codex_api_call.py --agent router --system "你是路由Agent" --prompt "分析任务"

由 Hermes 调度时调用，读取 codex_api_config.yaml 中的降级链，
按优先级依次尝试各个API供应商，直到成功返回结果。
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import yaml
from openai import OpenAI

# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parent.parent
# 2026-11-11 仓库合并：扁平化后 tool_scripts/ 直接在项目根，
# parent.parent 就是项目根。加自愈：若那层没有 codex_api_config.yaml 就上溯一级。
if not (PROJECT_ROOT / "codex_api_config.yaml").exists() and \
        (PROJECT_ROOT.parent / "codex_api_config.yaml").exists():
    PROJECT_ROOT = PROJECT_ROOT.parent
CONFIG_PATH = PROJECT_ROOT / "codex_api_config.yaml"

# 运行时统计：记录每次API调用的提供商、耗时、是否降级
STATS_DIR = PROJECT_ROOT / "runtime_stats"
STATS_PATH = STATS_DIR / "api_call_stats.jsonl"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("codex_api")


# ---------------------------------------------------------------------------
# 模型名称映射（provider key → 实际API模型名）
# ---------------------------------------------------------------------------
MODEL_NAME_MAP = {
    "agnes": "agnes-2.0-flash",
    "agnes_enterprise": "agnes-2.0-flash",
    "glm": "glm-4.7-flash",
    "nvidia_deepseek": "deepseek-ai/deepseek-v4-pro",
    "siliconflow": "Qwen/Qwen2.5-7B-Instruct",
}


def _log_call_stats(
    agent_key: str,
    provider: str,
    model: str,
    elapsed: float,
    is_fallback: bool,
    fallback_from: str = "",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
) -> None:
    """持久化运行时统计：记录每次API调用的提供商、耗时、是否降级。"""
    try:
        STATS_DIR.mkdir(parents=True, exist_ok=True)
        record = {
            "timestamp": datetime.now().isoformat(),
            "agent": agent_key,
            "provider": provider,
            "model": model,
            "elapsed_seconds": round(elapsed, 1),
            "is_fallback": is_fallback,
            "fallback_from": fallback_from,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
        }
        with open(STATS_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass  # 统计记录失败不影响主流程


def _print_stats() -> None:
    """打印运行时API调用统计汇总。"""
    if not STATS_PATH.exists():
        print("暂无运行时统计数据。")
        print(f"统计文件路径: {STATS_PATH}")
        print("每次通过 codex_api_call.py 调用API后会自动记录。")
        return

    records = []
    with open(STATS_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    pass

    if not records:
        print("统计文件为空。")
        return

    # 按agent分组汇总
    from collections import defaultdict
    agent_stats = defaultdict(lambda: {"total": 0, "fallback": 0, "total_time": 0.0, "providers": defaultdict(int)})

    for r in records:
        agent = r["agent"]
        agent_stats[agent]["total"] += 1
        agent_stats[agent]["total_time"] += r["elapsed_seconds"]
        if r["is_fallback"]:
            agent_stats[agent]["fallback"] += 1
        agent_stats[agent]["providers"][r["provider"]] += 1

    print(f"\n{'='*70}")
    print(f"  API 运行时调用统计")
    print(f"  记录数: {len(records)} | 文件: {STATS_PATH}")
    print(f"{'='*70}")
    print(f"\n{'Agent':<15} {'调用次数':<10} {'降级次数':<10} {'降级率':<10} {'总耗时':<10} {'首选模型':<15} {'实际模型分布'}")
    print("-" * 90)

    for agent in sorted(agent_stats.keys()):
        s = agent_stats[agent]
        fallback_rate = f"{s['fallback']/s['total']*100:.0f}%" if s["total"] > 0 else "0%"
        avg_time = f"{s['total_time']/s['total']:.1f}s" if s["total"] > 0 else "N/A"
        provider_dist = ", ".join(f"{p}:{c}" for p, c in sorted(s["providers"].items(), key=lambda x: -x[1]))
        print(f"{agent:<15} {s['total']:<10} {s['fallback']:<10} {fallback_rate:<10} {avg_time:<10} {'N/A':<15} {provider_dist}")

    # 最近10条记录
    print(f"\n{'─'*70}")
    print(f"  最近10条调用记录")
    print(f"{'─'*70}")
    print(f"{'时间':<22} {'Agent':<12} {'提供商':<18} {'耗时':<8} {'降级':<6}")
    print("-" * 70)
    for r in records[-10:]:
        fb = "YES" if r["is_fallback"] else "-"
        print(f"{r['timestamp']:<22} {r['agent']:<12} {r['provider']:<18} {r['elapsed_seconds']}s{'':<4} {fb:<6}")


def load_config() -> dict:
    """加载 codex_api_config.yaml"""
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(f"配置文件不存在: {CONFIG_PATH}")
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def get_agent_chain(config: dict, agent_key: str) -> list[str]:
    """获取指定Agent的API降级链"""
    chains = config.get("agent_api_chains", {})
    if agent_key not in chains:
        raise ValueError(
            f"未知Agent: {agent_key}。可用: {list(chains.keys())}"
        )
    return chains[agent_key]["chain"]


def get_provider_info(config: dict, provider_key: str) -> dict:
    """获取provider的API配置"""
    providers = config.get("api_providers", {})
    if provider_key not in providers:
        raise ValueError(f"未知Provider: {provider_key}")
    return providers[provider_key]


def call_llm_with_fallback(
    system_prompt: str,
    user_prompt: str,
    agent_key: str,
    temperature: float = 0.7,
    max_tokens: int = 8192,
    max_retries_per_provider: int = 3,
    force_first: str | None = None,
) -> dict:
    """
    按降级链调用LLM，返回结果字典。

    force_first（2026-11-08 新增）：把指定 provider 提到链首。
    用途：并发跑多个独立任务时（如三版总纲 PK），让它们分别落到不同账号，
    避免同一账号短时间收到大量请求被限流。其余链保持不变，降级能力不丢。

    Returns:
        {
            "success": bool,
            "content": str,       # 响应文本
            "provider": str,      # 实际使用的provider
            "model": str,         # 实际使用的模型名
            "elapsed": float,     # 耗时(秒)
            "error": str | None,  # 错误信息
        }
    """
    config = load_config()
    chain = get_agent_chain(config, agent_key)
    providers = config.get("api_providers", {})
    if force_first:
        # 2026-11-10 修：force_first 现在可能是 "env:AGNES_API_KEY"（.env 供应商），
        # 它不在 api_providers 里，原来会被判"无配置"静默忽略 —— 于是三版总纲
        # 全部落到链首同一个账号，互相拖慢直到超时。
        # 判定：能匹配链里任意一项的 provider 部分即可（env: 与裸 key 都算）。
        chain_keys = {str(x).split("||")[0] for x in chain}
        if force_first in chain_keys:
            # 从链里取原项（保留 ||model），把它提到最前
            orig = next(x for x in chain if str(x).split("||")[0] == force_first)
            chain = [orig] + [p for p in chain
                              if str(p).split("||")[0] != force_first]
            logger.info(f"[{agent_key}] 分散到账号 {force_first}（{orig}）")
        elif force_first in providers:
            chain = [force_first] + [p for p in chain
                                     if str(p).split("||")[0] != force_first]
        else:
            logger.warning(f"[{agent_key}] 指定的 provider「{force_first}」不在链中，忽略")

    tried = []
    last_error = None
    # chain 项可能是 "key||model"，统计口径只取 provider 部分
    first_provider = str(chain[0]).partition("||")[0] if chain else "unknown"

    for _entry in chain:
        # 2026-11-10：chain 项支持两种写法
        #   "env:AGNES_API_KEY2||agnes-3.0-flash"  ← 模型配置窗口产出的新写法：
        #        供应商 = .env 变量名（账号），密钥从 .env 读，baseURL 按平台查
        #   "agnes1||agnes-3.0-flash" / "agnes1"    ← 老写法：读 codex_api_config.yaml
        provider_key, _, _model_override = str(_entry).partition("||")

        if provider_key.startswith("env:"):
            try:
                import provider_catalog
                _base, _key = provider_catalog.resolve_api(provider_key)
            except Exception as e:
                tried.append(f"{provider_key}(解析失败:{e})")
                continue
            if not _base or not _key:
                tried.append(f"{provider_key}(缺key/url)")
                continue
            base_url, api_key = _base, _key
            model_name = _model_override or ""
            # env 形式必须指定模型（供应商本身不带默认模型）
            if not model_name:
                tried.append(f"{provider_key}(未指定模型)")
                continue
            info = {"timeout": 300}
        else:
            if provider_key not in providers:
                tried.append(f"{provider_key}(无配置)")
                continue
            info = providers[provider_key]
            base_url = info.get("base_url", "")
            api_key = info.get("key", "")
            # 模型名：chain 里指定了就用它；否则用配置文件 model: 字段
            model_name = (_model_override or info.get("model")
                          or MODEL_NAME_MAP.get(provider_key, provider_key))

        if not base_url or not api_key:
            tried.append(f"{provider_key}(缺key/url)")
            continue

        client = OpenAI(base_url=base_url, api_key=api_key, timeout=info.get("timeout", 120))

        for attempt in range(max_retries_per_provider):
            try:
                t_start = time.time()

                response = client.chat.completions.create(
                    model=model_name,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    temperature=temperature,
                    max_tokens=max_tokens,
                )

                elapsed = time.time() - t_start
                content = response.choices[0].message.content or ""

                usage_info = ""
                if response.usage:
                    usage_info = (
                        f" in:{response.usage.prompt_tokens} "
                        f"out:{response.usage.completion_tokens}"
                    )

                # 检测安全审核拒绝（Agnes可能返回拒绝文本而非HTTP错误）
                safety_reject_markers = [
                    "我无法执行此请求", "无法为您撰写", "安全准则",
                    "不能生成", "I cannot fulfill", "I cannot generate",
                ]
                if any(marker in content for marker in safety_reject_markers):
                    logger.warning(
                        f"[{agent_key}] {provider_key} 安全审核拒绝，触发降级"
                    )
                    raise Exception(f"SAFETY_REJECTION: {content[:200]}")

                logger.info(
                    f"[{agent_key}] ✓ {provider_key}({model_name}) "
                    f"{elapsed:.1f}s{usage_info}"
                )

                # 持久化运行时统计
                is_fallback = (provider_key != first_provider)
                _log_call_stats(
                    agent_key=agent_key,
                    provider=provider_key,
                    model=model_name,
                    elapsed=elapsed,
                    is_fallback=is_fallback,
                    fallback_from=first_provider if is_fallback else "",
                    prompt_tokens=response.usage.prompt_tokens if response.usage else 0,
                    completion_tokens=response.usage.completion_tokens if response.usage else 0,
                )

                return {
                    "success": True,
                    "content": content,
                    "provider": provider_key,
                    "model": model_name,
                    "elapsed": elapsed,
                    "error": None,
                }

            except Exception as exc:
                err_str = str(exc)[:200]

                if "429" in err_str or "rate" in err_str.lower():
                    wait_s = 2 ** attempt
                    logger.warning(
                        f"[{agent_key}] {provider_key} 速率限制，"
                        f"等待{wait_s}s (attempt {attempt + 1}/{max_retries_per_provider})"
                    )
                    time.sleep(wait_s)
                    continue

                if attempt < max_retries_per_provider - 1:
                    wait_s = 2 ** attempt
                    logger.warning(
                        f"[{agent_key}] {provider_key} 失败 "
                        f"(attempt {attempt + 1}/{max_retries_per_provider}): {err_str[:100]}"
                    )
                    time.sleep(wait_s)
                else:
                    logger.error(
                        f"[{agent_key}] {provider_key} 全部重试失败: {err_str[:100]}"
                    )
                    last_error = err_str
                    tried.append(f"{provider_key}(失败)")

        logger.info(f"[{agent_key}] {provider_key} → 降级到下一个...")

    tried_str = " → ".join(tried)
    return {
        "success": False,
        "content": "",
        "provider": "",
        "model": "",
        "elapsed": 0,
        "error": f"所有API均失败。尝试链: {tried_str}。最后错误: {last_error}",
    }


def main():
    # 2026-11-08：强制 stdout/stderr 用 UTF-8。
    # 中文 Windows 默认 gbk，print 中文会变成不可逆的替换字符。
    # 即使调用方忘了传 -X utf8，这里也能兜住。
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    parser = argparse.ArgumentParser(description="Codex Agent API调用器（5级降级）")
    parser.add_argument(
        "--agent", "-a", required=True,
        # 2026-11-10 命名口径重定（见 AGENT_ROLES.md）：
        #   critic=只做总纲评审 / worldbuilder=世界观生成 / setting_auditor=兼容旧名
        # 三者不再混用。旧脚本里的 setting_auditor 仍可用（映射到审计 prompt）。
        choices=["creator", "critic", "worldbuilder", "setting_auditor",
                 "router", "writer", "polisher", "auditor"],
        help="Agent名称",
    )
    parser.add_argument(
        "--system", "-s",
        help="系统提示词（也可从文件读取）",
    )
    parser.add_argument(
        "--system-file",
        help="系统提示词文件路径",
    )
    parser.add_argument(
        "--prompt", "-p", required=True,
        help="用户提示词",
    )
    parser.add_argument(
        "--temperature", "-t", type=float, default=0.7,
        help="采样温度 (default: 0.7)",
    )
    parser.add_argument(
        "--max-tokens", "-m", type=int, default=4096,
        help="最大输出token数 (default: 4096)",
    )
    parser.add_argument(
        "--json", action="store_true",
        help="以JSON格式输出结果",
    )
    parser.add_argument(
        "--stats", action="store_true",
        help="查看运行时API调用统计（不发起调用）",
    )
    parser.add_argument(
        "--provider",
        help="把指定 provider 提到本次调用的降级链首位（并发任务分账号用）",
    )
    parser.add_argument(
        "--no-book-context", action="store_true",
        help="不注入书专属设定块（通用任务/自检用；默认会从当前书动态注入）",
    )
    parser.add_argument(
        "--book", default=None,
        help="指定注入哪本书的设定（缺省=active_book）",
    )
    parser.add_argument(
        "--print-system", action="store_true",
        help="只打印拼装后的 system prompt（调试/自检用，不调用模型）",
    )

    args = parser.parse_args()

    # --stats 模式：查看统计
    if args.stats:
        _print_stats()
        sys.exit(0)

    # 读取系统提示词
    system_prompt = ""
    if args.system_file:
        spath = Path(args.system_file)
        if spath.exists():
            system_prompt = spath.read_text(encoding="utf-8")
        else:
            print(f"ERROR: 系统提示词文件不存在: {args.system_file}", file=sys.stderr)
            sys.exit(1)
    elif args.system:
        system_prompt = args.system
    else:
        # 默认从 codex_config 读取
        agent_name_map = {
            "creator": "00_世界构建Agent",
            "critic": "00_设定审计Agent",
            "worldbuilder": "00_世界观Agent",   # 2026-11-10 新增：世界观专职
            "setting_auditor": "00_设定审计Agent",  # 兼容旧名，等价 critic
            "router": "01_路由规划Agent",
            "writer": "03_正文执笔Agent",
            "polisher": "05_文笔润色Agent",
            "auditor": "09_章节审计Agent",
        }
        default_path = PROJECT_ROOT / "codex_config" / f"{agent_name_map[args.agent]}.md"
        if default_path.exists():
            system_prompt = default_path.read_text(encoding="utf-8")

    # 2026-11-09 去硬编码：默认路径（读 codex_config 通用 prompt）时，
    # 把「当前书的专属设定」动态注入到 system prompt 前面。
    # 之前 6 份 prompt 写死《九曲锈河》设定，新建书生成新大纲/世界观后
    # prompt 却不变 → 串书。现在通用 prompt 只留方法论，书设定从这里注入。
    # --system 显式传参时（outline_pipeline 的自定义 system）不注入，避免污染。
    if not args.no_book_context and not args.system and not args.system_file:
        try:
            import book_profile
            block = book_profile.render_book_block(book_profile.load_profile(args.book))
            if block:
                system_prompt = block + "\n\n" + (system_prompt or "")
        except Exception as e:
            # 注入失败不该阻断调用：退回纯通用 prompt，但响亮告警（别静默）
            print(f"WARN: 书专属设定注入失败，使用通用 prompt: {e}", file=sys.stderr)

    if args.print_system:
        print(system_prompt)
        sys.exit(0)

    result = call_llm_with_fallback(
        system_prompt=system_prompt,
        user_prompt=args.prompt,
        agent_key=args.agent,
        temperature=args.temperature,
        max_tokens=args.max_tokens,
        force_first=args.provider,
    )

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        if result["success"]:
            print(result["content"])
        else:
            print(f"ERROR: {result['error']}", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()