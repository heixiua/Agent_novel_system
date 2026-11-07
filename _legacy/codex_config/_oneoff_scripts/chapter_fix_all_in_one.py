#!/usr/bin/env python3
"""
全章一体化修复工具 (All-in-One Chapter Fixer)
=============================================
整合三大修复模块，通过 --mode 参数控制执行。
替代原 fix_blocking_bugs.py / fix_style_and_details.py / fix_character_scene.py

用法:
  # 仅修复致命逻辑断层（时序+伏笔）
  py chapter_fix_all_in_one.py --mode block --chapters 3,4,5

  # 仅修复文风+细节
  py chapter_fix_all_in_one.py --mode style --chapters 3,4,5

  # 仅修复人设+场景
  py chapter_fix_all_in_one.py --mode scene --chapters 3,4,5

  # 全量修复（默认）
  py chapter_fix_all_in_one.py --mode all --chapters 3,4,5
"""

import openai, yaml, time, re, sys, argparse
from pathlib import Path
from datetime import datetime

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(Path(__file__).parent))
import book_context as bc  # 唯一路径入口（2026-11：多书化）
SWITCH_PATH = PROJECT_ROOT / "model_switch.yaml"
CHAPTERS_DIR = bc.archive_dir()
# 2026-11：旧 03_报告与日志 已归档，报告写进当前书的目录
REPORT_DIR = bc.book_root() / "06_报告"
REPORT_DIR.mkdir(parents=True, exist_ok=True)

with open(SWITCH_PATH, encoding="utf-8") as f:
    _sw = yaml.safe_load(f)
    # 2026-11：旧键 agnes_enterprise 已随模型链重构废弃，改为读 active_model
    CFG = _sw["models"][_sw["active_model"]]

CLIENT = openai.OpenAI(base_url=CFG["base_url"], api_key=CFG["api_key"], timeout=CFG["timeout"])


def call_api(sys_prompt: str, usr_prompt: str, max_tokens: int = 16384) -> dict:
    start = time.time()
    try:
        resp = CLIENT.chat.completions.create(
            model=CFG["model"],
            messages=[{"role": "system", "content": sys_prompt}, {"role": "user", "content": usr_prompt}],
            temperature=CFG["temperature"], max_tokens=max_tokens
        )
        out = resp.choices[0].message.content or ""
        if out.startswith("```"): out = out.split("\n", 1)[1] if "\n" in out else out
        if out.endswith("```"): out = out[:-3]
        return {"success": True, "output": out.strip(), "elapsed": round(time.time() - start, 1), "error": None}
    except Exception as e:
        return {"success": False, "output": "", "elapsed": round(time.time() - start, 1), "error": str(e)}


def count_cn(text: str) -> int:
    return len(re.sub(r'[^\u4e00-\u9fff]', '', text))


def load_chapter(num: int, source_dir: Path = None) -> tuple:
    """加载章节正文+JSON块"""
    if source_dir is None:
        source_dir = CHAPTERS_DIR
    for fmt in [f"第{num:02d}章_最终定稿.md", f"第{num:02d}章_场景润色.md",
                 f"第{num:02d}章.md", f"第{num}章.md"]:
        p = source_dir / fmt
        if p.exists():
            full = p.read_text(encoding="utf-8")
            js = full.find("```json")
            if js > 0:
                return full[:js].strip(), full[js:]
            return full.strip(), ""
    return "", ""


# ============================================================
# 模块1: 致命逻辑断层修复（原 fix_blocking_bugs.py）
# ============================================================

def fix_timeline() -> dict:
    """修复第4-5章时间线断层"""
    print("\n  [模块1] 时序断层修复...")
    ch4_body, _ = load_chapter(4)
    ch5_body, ch5_json = load_chapter(5)

    if not ch4_body or not ch5_body:
        return {"success": False, "error": "章节加载失败"}

    sys_prompt = """你是一位精通《龙族》风格的小说作家。你要为第4章结尾和第5章开头之间写一段过渡段落。

## 剧情背景
- 第4章结尾：林渊通过镜子与镜中人·锈做了交易，意识被拉入记忆幻境。幻境中他回到了过去，见到了还没变成研究所成员的秦烈。幻境最后画面：秦烈的笑容、温热的豆浆、从前的街道。
- 第5章开头：林渊在公交站台等车，准备去研究所，小桃给他奶糖。

## 过渡段落要求
1. 长度400-600字
2. 完整描写林渊从幻境脱离、回归现实的过程：
   - 幻境中最后看到的画面：秦烈的笑容、温热的豆浆、从前的街道
   - 幻境崩塌的感官：镜面碎裂声、记忆画面像玻璃一样剥落
   - 回归现实的躯体感受：手心残留豆浆的温热在晨风中冷却、虎口黑线又爬了一截
   - 意识锚定：公交站台铁栏杆的冰凉、广告牌的铁锈味、晨风刺骨
3. 全部通过感官细节体现，禁止直白心理概括
4. 不新增任何伏笔、对话、新人物
5. 直接输出过渡段落"""

    usr = f"## 第4章结尾\n{ch4_body[-800:]}\n\n## 第5章开头\n{ch5_body[:500]}\n\n直接输出过渡段落。"
    result = call_api(sys_prompt, usr, max_tokens=3072)
    if not result["success"]:
        return {"success": False, "error": result["error"]}

    transition = result["output"]
    # 插入第5章标题后
    lines = ch5_body.split("\n")
    new_lines = []
    title_found = False
    for line in lines:
        new_lines.append(line)
        if not title_found and line.strip().startswith("# ") and "章" in line:
            title_found = True
            new_lines.append("")
            new_lines.append(transition)
            new_lines.append("")

    new_body = "\n".join(new_lines)
    out = CHAPTERS_DIR / "第05章_最终定稿.md"
    out.write_text(new_body.strip() + "\n" + ch5_json, encoding="utf-8")
    print(f"    过渡段落: {count_cn(transition)}字 → 第05章_最终定稿.md")
    return {"success": True, "transition": transition}


def fix_foreshadowing() -> dict:
    """注入顾轻舟+江寒衣前置伏笔"""
    print("\n  [模块1] 前置伏笔注入...")

    ch4_body, ch4_json = load_chapter(4)
    if not ch4_body:
        return {"success": False, "error": "第4章加载失败"}

    # 顾轻舟伏笔: 在办公室场景注入
    sys_gu = """你是一位小说编辑。在以下文字中插入一句微伏笔（1-2句，30-50字）：
顾轻舟整理林渊档案时，把一份病历单独抽出来，夹进一本旧笔记本——笔记本封面隐约露出一角泛黄老照片。

要求：自然嵌入，不打断叙事节奏，不引起读者过度注意，直接输出伏笔文本。"""

    # 江寒衣伏笔: 在走廊场景注入
    sys_jiang = """你是一位小说编辑。在以下文字中插入一句微伏笔（1-2句，30-50字）：
林渊在走廊路过时，听到两个工作人员低语——"上面有人关注钝化异常的那个学员，名单已经递上去了。"

要求：像背景噪音一样一闪而过，直接输出伏笔文本。"""

    gu_triggers = ["顾轻舟", "食指敲", "白大褂"]
    jiang_triggers = ["走廊", "B区", "地下"]

    results = {}

    # 顾轻舟伏笔
    for trigger in gu_triggers:
        idx = ch4_body.find(trigger)
        if idx > 0:
            ctx = ch4_body[idx:idx + 200]
            r = call_api(sys_gu, f"在以下位置后插入伏笔：\n{ctx}", max_tokens=512)
            if r["success"]:
                insert_pos = idx + len(trigger)
                ch4_body = ch4_body[:insert_pos] + "\n" + r["output"] + "\n" + ch4_body[insert_pos:]
                results["顾轻舟"] = True
                print(f"    顾轻舟伏笔: 已注入 ({len(r['output'])}字)")
                break

    # 江寒衣伏笔
    for trigger in jiang_triggers:
        idx = ch4_body.find(trigger)
        if idx > 0:
            ctx = ch4_body[idx:idx + 200]
            r = call_api(sys_jiang, f"在以下位置后插入伏笔：\n{ctx}", max_tokens=512)
            if r["success"]:
                insert_pos = idx + len(trigger)
                ch4_body = ch4_body[:insert_pos] + "\n" + r["output"] + "\n" + ch4_body[insert_pos:]
                results["江寒衣"] = True
                print(f"    江寒衣伏笔: 已注入 ({len(r['output'])}字)")
                break

    if results:
        out = CHAPTERS_DIR / "第04章_最终定稿.md"
        out.write_text(ch4_body.strip() + "\n" + ch4_json, encoding="utf-8")
        print(f"    更新: 第04章_最终定稿.md")

    return {"success": bool(results), "results": results}


# ============================================================
# 模块2: 文风模板+细节修复（原 fix_style_and_details.py）
# ============================================================

def fix_style(chapters: list) -> dict:
    """文风模板清洗 + 细节修复"""
    print("\n  [模块2] 文风+细节修复...")

    sys_prompt = """你是一位精通《龙族》风格的小说精修师。对一段小说做以下修复，绝不动剧情、对话、伏笔：

### 1. 首尾去模板化
- 糖纸/豆浆/甜味从开头结尾移除，分散到中段
- 首尾改用环境意象收束（晨光/暮色/雾气/冷风/铁锈味）

### 2. 直白心理清洗
- 删除"他感到/他觉得/意识到/心中/绝望/麻木/空洞"等直白心理词
- 替换为动作和感官描写

### 3. 钝化感官递进
- 味觉钝化加入分层描写：甜味→2秒后瓦解为涩味→只剩涩味

### 4. 稳定剂副作用肉体体现
- 注射后增加：针眼周围皮肤发灰、视线模糊、手指颤抖

### 5. 糖纸字迹交代
- 在合适位置暗示"锈"字是镜中人留下的痕迹

### 格式
直接输出修复后的完整片段。"""

    all_results = []
    for ch in chapters:
        body, json_block = load_chapter(ch)
        if not body:
            continue

        before = count_cn(body)
        mid = len(body) // 2
        for i in range(mid, min(mid + 500, len(body))):
            if body[i] == "\n" and i + 1 < len(body) and body[i + 1] == "\n":
                mid = i; break

        half1, half2 = body[:mid].strip(), body[mid:].strip()

        r1 = call_api(sys_prompt, f"## 待修复\n{half1}\n\n直接输出修复后片段。")
        h1 = r1["output"] if r1["success"] else half1

        r2 = call_api(sys_prompt, f"## 待修复\n{half2}\n\n直接输出修复后片段。")
        h2 = r2["output"] if r2["success"] else half2

        merged = h1 + "\n\n" + h2 + "\n" + json_block
        after = count_cn(merged)

        out = CHAPTERS_DIR / f"第{ch:02d}章_最终定稿.md"
        out.write_text(merged.strip(), encoding="utf-8")
        print(f"    第{ch}章: {before}→{after}字")
        all_results.append({"chapter": ch, "before": before, "after": after})

    return {"success": True, "results": all_results}


# ============================================================
# 模块3: 人设+场景丰富（原 fix_character_scene.py）
# ============================================================

def fix_scene(chapters: list) -> dict:
    """秦烈微动作 + 旧伏笔呼应 + 市井场景"""
    print("\n  [模块3] 人设+场景扩充...")

    sys_prompt = """你是一位精通《龙族》风格的小说精修师。不改变剧情、对话、伏笔，做以下微调：

### 1. 秦烈生活化微动作（10-15字/处）
- 揣零钱数硬币、啃包子、扯校服袖子、踢石子、把烟头踩灭

### 2. 旧伏笔微量呼应（15-25字/处）
- 林渊摸到口袋旧豆浆杯盖、想起沈孤鸿说过的话、虎口伤疤闪回

### 3. 市井场景点缀（10-20字/处）
- 早餐铺蒸笼白汽、卖菜吆喝、电线杆褪色寻人启事、油锅滋啦声

### 格式
直接输出润色后的完整片段。"""

    all_results = []
    for ch in chapters:
        body, json_block = load_chapter(ch)
        if not body:
            continue

        before = count_cn(body)
        mid = len(body) // 2
        for i in range(mid, min(mid + 500, len(body))):
            if body[i] == "\n" and i + 1 < len(body) and body[i + 1] == "\n":
                mid = i; break

        half1, half2 = body[:mid].strip(), body[mid:].strip()

        r1 = call_api(sys_prompt, f"## 待润色\n{half1}\n\n直接输出润色后片段。")
        h1 = r1["output"] if r1["success"] else half1

        r2 = call_api(sys_prompt, f"## 待润色\n{half2}\n\n直接输出润色后片段。")
        h2 = r2["output"] if r2["success"] else half2

        merged = h1 + "\n\n" + h2 + "\n" + json_block
        after = count_cn(merged)

        out = CHAPTERS_DIR / f"第{ch:02d}章_最终定稿.md"
        out.write_text(merged.strip(), encoding="utf-8")
        print(f"    第{ch}章: {before}→{after}字")
        all_results.append({"chapter": ch, "before": before, "after": after})

    return {"success": True, "results": all_results}


# ============================================================
# 主流程
# ============================================================

def main():
    parser = argparse.ArgumentParser(description="全章一体化修复工具")
    parser.add_argument("--mode", type=str, default="all",
                        choices=["block", "style", "scene", "all"],
                        help="修复模式: block(时序+伏笔) / style(文风+细节) / scene(人设+场景) / all(全部)")
    parser.add_argument("--chapters", type=str, default="3,4,5",
                        help="目标章节，逗号分隔，如 3,4,5")
    args = parser.parse_args()
    chapters = [int(c.strip()) for c in args.chapters.split(",")]

    print("=" * 60)
    print(f"全章一体化修复（{CFG['name']}）")
    print(f"模式: {args.mode} | 章节: 第{','.join(str(c) for c in chapters)}章")
    print("=" * 60)

    if args.mode in ("block", "all"):
        r1 = fix_timeline()
        print(f"  时序修复: {'OK' if r1.get('success') else 'FAIL'}")
        r2 = fix_foreshadowing()
        print(f"  伏笔注入: {'OK' if r2.get('success') else 'FAIL'}")

    if args.mode in ("style", "all"):
        fix_style(chapters)

    if args.mode in ("scene", "all"):
        fix_scene(chapters)

    print(f"\n{'='*60}")
    print("修复完成")
    print(f"{'='*60}")
    print(f"定稿归档: 02_正文/定稿归档/第XX章_最终定稿.md")


if __name__ == "__main__":
    main()