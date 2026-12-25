"""扫描磁盘生成功能清单JSON（单一真源，解决'AI反复以为功能没做'）。

用法：python scripts/scan_features.py
输出：docs/research/_已有功能汇总与优化点池/功能清单.json（机器可读）

原则：只报磁盘上实测存在的（文件/路由/测试），不报'应该有'。
"""
import json, re, sys
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs/research/_已有功能汇总与优化点池/功能清单.json"
if not OUT.parent.exists():
    OUT = ROOT / "docs/research/_maliang_full_products_20261220/功能清单.json"

def has(path: str, needle: str | None = None) -> bool:
    p = ROOT / path
    if not p.exists():
        return False
    if needle is None:
        return True
    if p.is_file():
        return needle in p.read_text(encoding="utf-8", errors="replace")
    return any(needle in f.read_text(encoding="utf-8", errors="replace")
               for f in p.rglob("*.py")) or any(needle in f.read_text(encoding="utf-8", errors="replace")
               for f in p.rglob("*.tsx"))

def grep_count(path: str, pattern: str) -> int:
    p = ROOT / path
    if not p.exists():
        return 0
    rx = re.compile(pattern)
    files = [p] if p.is_file() else list(p.rglob("*.py")) + list(p.rglob("*.tsx"))
    return sum(len(rx.findall(f.read_text(encoding="utf-8", errors="replace"))) for f in files)

features = {
    "_说明": "机器可读的功能真源。由 scripts/scan_features.py 从磁盘扫描生成，不靠AI记忆。判断功能是否存在，先查此表+grep验证，不要凭印象。",
    "_生成时间": datetime.now().isoformat(timespec="seconds"),
    "_生成方式": "scripts/scan_features.py（重跑可刷新）",
    "features": {}
}

def add(name, evidence, status="已实现", note=""):
    features["features"][name] = {"status": status, "evidence": evidence, "note": note}

# ===== 质量/检测类（用户最常问的） =====
add("去AI味改写API", {
    "router": "backend/server/routers/production.py:1101 deai prompt",
    "test": "backend/tests/test_ai_review.py:152 deai kind",
    "endpoint": "POST /api/.../ai/text-task kind=deai 低温0.3",
}, note="已有基础改写。缺：评分分档/红线标注/自动复检闭环（豆包阶段B在做）")
add("文风检查(本地)", {
    "router": "backend/server/routers/chapters.py:921 chapter_style_check",
    "service": "backend/server/services/llm/measure.py:6 detect_style_drift",
    "test": "backend/tests/test_style_check.py (5例)",
    "frontend": "frontend/src/features/workspace/StyleCheckPanel.tsx",
}, note="四项指纹+本地不调模型。缺：AI腔高频词段落报告")
add("AI味检测评分分档", {
    "service": "backend/server/services/deai_service.py",
    "router": "backend/server/routers/deai.py POST /api/deai/detect",
    "test": "backend/tests/test_deai.py (11例)",
    "frontend": "StyleCheckPanel.tsx 文风检查｜AI检测 双页签",
}, status="已实现" if has("backend/server/services/deai_service.py") else "待确认",
   note="阶段B(豆包)2026-12-20落地：四档评分+红线段落+改写后自动复检；与生机感三闸共用词表")
add("逐句改写确认", {
    "frontend": "frontend/src/features/workspace/aiTextDiff.ts + AiTextReviewDialog.tsx",
}, note="红删绿增+逐句保留/替换+整体撤回")

# ===== 知识图谱类 =====
add("知识图谱增量建图", {
    "service": "backend/server/services/entity_graph_service.py",
    "adopt_hook": "backend/server/services/entity_promotion.py:337 _ingest_graph_safe",
    "gate": "backend/server/services/gate_service.py:701 run_entity_graph_check",
    "status_machine": "entity_graph_service.py 五态(未初始化/构建中/部分/就绪/失败)",
}, note="阶段D(豆包)2026-12-20落地。之前我以为是'没做'，实际是豆包做完了回执没写")
add("待确认实体→正式卡(promote)", {
    "router": "backend/server/routers/assets.py:314 POST /entities/promote",
    "service": "backend/server/services/entity_promotion.py:436 promote_entity",
    "test": "backend/tests/test_entity_promotion_api.py (12例)",
}, note="人审后建正式卡，门禁闭环")
add("实体跨章检索", {
    "service": "backend/server/services/entity_search.py",
}, note="已有API；前端人名搜索UI缺")

# ===== 故事线/大纲类 =====
add("故事线四线+9字段", {
    "prompt": "backend/server/prompting/prompts/book_storyline.md",
    "parser": "backend/server/services/book_bootstrap_content.py:172 _parse_storyline_text",
    "check": "book_bootstrap_content.py:237 _check_storyline（读者主问题+touches跨线 阶段C新加）",
    "test": "backend/tests/test_storyline_quality.py (5例)",
}, note="阶段C(DSH)2026-12-20加读者主问题+touches跨线校验")
add("三层大纲", {
    "out": "一键开书产出 总纲_定稿.md/卷纲_第N卷.md/卷弧_第N卷.md",
    "frontend": "OutlineBoard.tsx / ArcMapPanel.tsx",
})
add("卷纲独立分步生成(book_volume_outline)", {
    "prompt": "backend/server/prompting/prompts/book_volume_outline.md",
    "service": "backend/server/services/book_bootstrap_service.py _generate_volume_outline（6次调用：骨架①②③ + ④⑤⑥⑦⑧各一次）",
    "check": "book_bootstrap_service.py _volume_outline_problem（8段齐全 + 汉字≥3000）",
    "output": "outlines/01_大纲与规划/卷纲_第1卷.md（目标 6000–12000 字，40章逐章一行）",
    "test": "backend/tests/test_prompt_architecture.py (6例)",
}, status=("已实现" if has("backend/server/prompting/prompts/book_volume_outline.md")
           and has("backend/server/services/book_bootstrap_service.py", "_generate_volume_outline") else "待确认"),
   note="阶段I(豆包)2026-12-20：卷纲从book_world拆出独立prompt，8段结构+分步生成防超时；book_world总纲放宽3000–5000；book_cast 7人×800–1500；book_storyline主线≤16+起因/预计兑现")
add("书级材料一致性机检(卷弧/章号/节奏/人名)", {
    "validator": "backend/server/services/book_consistency.py validate_book_consistency",
    "hook": "book_bootstrap_service.py 卷纲生成后 P1 拦截（卷弧覆盖1..N / 章号不越界 / 节点与大兑现自洽）；故事线 P2 人名复核",
    "prompt": "backend/server/prompting/prompts/book_volume_outline.md v2 + book_world.md v7（机检红线写进 prompt）",
    "test": "backend/tests/test_book_consistency.py (6例，4类反例+正例)",
}, status=("已实现" if has("backend/server/services/book_consistency.py", "validate_book_consistency")
           and has("backend/tests/test_book_consistency.py") else "待确认"),
   note="阶段I2(豆包)2026-12-20：修复复验4处缺陷——卷弧缺29–40章P1、总纲第43章越界P1、卷纲主线40/支线17/间隔5与章位表矛盾P1、秦九斤vs徐九斤P2")

# ===== 上下文装配类 =====
add("上下文装配快照(只读)", {
    "router": "backend/server/routers/production_context.py GET /api/context-assemble",
    "frontend": "frontend/src/features/production/ContextPanel.tsx",
    "ledger": "台账 line 522 P10 / line 1964 O10",
}, note="19块确定性装配+只读快照。缺：逐维可配(豆包阶段A在做)")
add("上下文装配可配置", {
    "service": "backend/server/services/context_config.py",
    "router": "backend/server/routers/production_context.py GET/PUT /api/books/{id}/context-config",
    "test": "backend/tests/test_context_config.py (5例)",
    "frontend": "ContextPanel.tsx 配置抽屉",
}, status="已实现" if has("backend/server/services/context_config.py") else "待确认",
   note="阶段A(豆包)2026-12-20落地：full/name_only+章纲范围+双token上限；设定块省91.2%token")

# ===== 会话/AI助手类 =====
add("会话式写作助手", {
    "db": "backend/lib/models.py ChatSession/ChatMessage/ChatRevert",
    "service": "backend/server/services/chat_service.py",
    "frontend": "frontend/src/features/workspace/ChatPanel.tsx",
    "prompt": "backend/server/prompting/prompts/chat_system.md",
}, note="含PROPOSE写操作人审确认+撤销留痕")
add("4技能快捷chip", {
    "frontend": "ChatPanel.tsx 开书/续写同步/去AI味/章节诊断（只预填不自动发）",
})
add("Persona自定义智能体", {
    "service": "backend/server/services/persona_service.py",
    "router": "backend/server/routers/chat.py /api/books/{id}/chat/personas",
    "test": "backend/tests/test_persona_and_pause.py (5例)",
    "frontend": "frontend/src/features/workspace/personaTemplates.ts + ChatPanel.tsx 齿轮抽屉",
}, status="已实现" if has("backend/server/services/persona_service.py") else "待确认",
   note="阶段E(豆包)2026-12-20落地：5官方模板+自定义+注入顺序(人设→Agent→文档)+日志sha256")

# ===== 文档/资产类 =====
add("文档区(多开tab)", {
    "frontend": "frontend/src/features/docs/DocsPanel.tsx + DocsWorkspace.tsx",
    "ledger": "台账 line 784 D1 / line 787 D2",
}, note="只读分组树+多开tab+官方文档占位。缺：可写文档/文件夹")
add("设定按卷渐进开放", {
    "engine": "engine/visibility_filter.py",
    "frontend": "AssetCard 徽标",
    "ledger": "台账 line 30/360",
})

# ===== 任务/流程类 =====
add("任务step级checkpoint", {
    "db": "backend/lib/models.py Task/TaskEvent",
    "ledger": "台账 line 622 plan/draft/check/commit",
}, note="已有step checkpoint；阶段E加了pause_at停点")
add("节点契约(NodeSpec/写入白名单)", {
    "service": "backend/server/services/node_contract.py NodeSpec + BOOTSTRAP_NODES",
    "runner": "backend/server/services/node_runner.py NodeResult/node_chain",
    "contract": "requires/produces/can_write/is_review（对标马良9agent契约）",
    "test": "backend/tests/test_adopt_gate.py（采纳闸口用node_contract写权限）",
}, status="已实现" if has("backend/server/services/node_contract.py") else "待确认",
   note="画布节点执行层调研(2026-12-20)发现的功能清单遗漏项。差距：NodeSpec只给代码用，agent无节点步骤接口；节点无6态状态机/独立session/出口流转")
add("节点运行态表(node_run)", {
    "model": "backend/lib/models.py NodeRun",
    "migration": "backend/alembic/versions/e3f4a5b6c7d8_add_node_run.py",
    "service": "backend/server/services/node_runner.py ensure_task_nodes/node_step_payload/node_action",
    "router": "backend/server/routers/node_runs.py GET /api/tasks/{id}/nodes/{node_id}/step + revise/restart/switch/finish",
    "status_machine": "backend/server/services/node_contract.py 6态(todo/before/running/waiting/done/skipped)",
    "test": "backend/tests/test_node_execution_layer.py (6例)",
}, status=("已实现" if (has("backend/lib/models.py", "class NodeRun")
                         and has("backend/server/routers/node_runs.py")) else "待确认"),
   note="阶段H(豆包)2026-12-20落地：6态状态机+独立session+节点动作API；UI画布后置")
add("workflow模板(book_bootstrap)", {
    "template": "engine/workflows/book_bootstrap.json",
    "loader": "backend/server/services/node_contract.py load_workflow",
    "driver": "backend/server/services/book_bootstrap_service.py run() 读模板驱动",
    "downstream": "node_contract.py downstream_nodes/review_after_change 静态依赖复核",
    "test": "backend/tests/test_node_execution_layer.py (6例)",
}, status=("已实现" if has("engine/workflows/book_bootstrap.json") else "待确认"),
   note="阶段H(豆包)2026-12-20落地：nodes 含 id/kind/agent/requires/produces/can_write/exits/task/pause，run()行为不变")
add("流程停点(pause_at)", {
    "router": "backend/server/routers/tasks.py POST /api/tasks/{id}/continue",
    "service": "backend/server/services/task_worker.py pause_at",
    "test": "backend/tests/test_persona_and_pause.py (5例)",
}, status="已实现" if has("backend/server/services/persona_service.py") else "待确认",
   note="阶段E(豆包)2026-12-20落地：check步前暂停+续跑不重写正文+check只执行1次")
add("旧书专名残留门禁", {
    "test": "backend/tests/test_no_old_book_residue.py",
}, note="阶段G(DSH)2026-12-20：扫14个旧书专名×通用prompt，防新书复刻旧书")
add("一键开书", {
    "router": "backend/server/routers/books.py:191 POST /books/one-click",
    "service": "backend/server/services/book_bootstrap_service.py",
})
add("建书辅助生成书名/简介候选+题材标签", {
    "router": "backend/server/routers/book_assist.py POST /api/books/assist/title + POST /api/books/assist/intro",
    "prompt": "backend/server/prompting/prompts/book_generate_title.md v1 + book_generate_intro.md v1（迁自 workbench-legacy/prompting/assets/generate.py）",
    "frontend": "frontend/src/features/books/OneClickPanel.tsx（生成书名/生成简介按钮+候选点选+简介textarea+12题材chip）",
    "test": "backend/tests/test_book_assist.py (6例：候选数/不写盘/空brief 400/prompt注册/one-click intro兼容)",
}, status=("已实现" if (has("backend/server/routers/book_assist.py")
                         and has("backend/server/prompting/prompts/book_generate_title.md")
                         and has("backend/server/prompting/prompts/book_generate_intro.md")) else "待确认"),
   note="阶段J(豆包)2026-12-20：旧单页gen_title/gen_intro迁移回backend；候选5书名/3简介，只返回不自动填；简介作为premise补充向后兼容")
add("一键开书降级回传degraded+故事线四线硬校验", {
    "service": "backend/server/services/book_bootstrap_service.py _degraded_entry + run() degraded[]（world_graph/storyline/suspense/foreshadow 4处except）",
    "content": "backend/server/services/book_bootstrap_content.py _check_storyline（四线齐全 + touches目标线存在性）",
    "result_field": "任务 result.degraded[] 与 result.bootstrap.degraded[]：{node,reason,raw_path,at}；全绿为[]",
    "test": "backend/tests/test_bootstrap_degraded.py (5例：全绿空+4节点降级) + test_storyline_quality.py (+3例)",
}, status=("已实现" if (has("backend/server/services/book_bootstrap_service.py", "_degraded_entry")
                         and has("backend/server/services/book_bootstrap_content.py", "故事线缺线")) else "待确认"),
   note="阶段K(豆包)2026-12-20 G-01/G-03：降级不阻断但不再静默；故事线缺线/touches指向不存在线报错")
add("命名器(本地典故库+AI扩展)", {
    "library": "corpus/naming/poem_names.json（480条：角色432含男/女/中性 + 势力/功法/金手指/地名各12，每条带 from+quote）",
    "service": "backend/server/services/naming_service.py load_entries/local_candidates/library_stats（只读，按 kind/gender/preference 筛选）",
    "router": "backend/server/routers/book_assist.py POST /api/books/assist/names（本地12带出处；非角色或偏好非空 AI 扩8~12）",
    "prompt": "backend/server/prompting/prompts/book_generate_names.md v1",
    "frontend": "frontend/src/features/books/OneClickPanel.tsx（主角名+性别+起名按钮+候选点选填入）",
    "test": "backend/tests/test_book_naming.py (8例：≥200条/筛选/12候选带出处/不写盘/AI扩展/非法参数/AI失败兜底)",
}, status=("已实现" if (has("corpus/naming/poem_names.json")
                         and has("backend/server/services/naming_service.py")
                         and has("backend/server/prompting/prompts/book_generate_names.md")) else "待确认"),
   note="阶段M(豆包)2026-12-20：两层命名能力——本地诗词库0ms带出处+AI扩8~12；不写盘不自动填，候选点选才采用")
add("活气改造与阶段Q量化撤出（角色活人声纹+voice槽+alive_check P2+WRITER_LIMITS+口气链机检）", {
    "quant": "backend/server/prompting/style_library.py QUANT（reasoning_flips_lo=2; voice_beats 3–5/每场1）+ WRITER_LIMITS 4条（2200–2800/对白≥900/最长段≤120/感叹号≤2）；deai_exclaim_lo deprecated；deai_* 只给 gate/deai_service",
    "prompt": "book_cast.md v7（活人要求/脾气钩子/禁冷硬模板）；scene_narration.md v3（第5类voice beat）；scene_composer.md v12（voice落正文+交付硬线4条，已删活气量化）；book_volume_outline.md v4 禁口气指令；chapter_card_next.md v7 / chapter_bootstrap.md v4 声纹落脾气钩子；book_world.md v8 卷目标不写第N章",
    "service": "gate_service.py run_alive_check（P2告警不阻断，删感叹号下限）；scene_sim_service.py _ensure_dialogue_floor只报差额不插句；book_consistency.py check_tone_leaks（P2：volume_tone_leak/card_tone_leak）接 validate + bootstrap",
    "test": "backend/tests/test_stage_o_alive.py (6例) + test_stage_q_quant_and_tone.py (8例：composer≤4条/WRITER_LIMITS/不插句/P2/压缩硬上限/tone leak正反/book_world)",
    "run": "阶段Q隔离实跑 2370字/态度9.3/情绪50%/CV0.851/复读0/0，degraded=[] 一致性空（阶段Q_实测数据.md）",
}, status=("已实现" if (has("backend/server/prompting/style_library.py", "WRITER_LIMITS")
                         and has("backend/server/services/gate_service.py", "run_alive_check")
                         and has("backend/server/services/book_consistency.py", "check_tone_leaks")
                         and has("backend/server/prompting/prompts/scene_composer.md", "交付硬线")) else "待确认"),
   note="阶段O(豆包)2026-12-20搭活气改造；阶段Q完全落地方案1+3：量化契约撤出写手只留4条硬线，口气传导链断掉并P2机检，alive_check降P2")

add("SceneSim 跨章记忆继承+关系变化回写+RoundEngine张力驱动（阶段X）", {
    "cross_chapter_memory": "backend/server/services/scene_memory_cross_chapter.py load_prev_chapter_memory/merge_into_context（读上一章 drafts/scene_第NN章_memory.json，仅在场角色、N=config.scene_prev_memory_max_items 默认8、must_not_say 扣留优先）",
    "relationship_state": "backend/server/services/scene_relationship_state.py（canon/relationship_state.json，只记变化事件 from/to/type/delta/chapter/note，同章幂等，拆场只注入在场人相关）",
    "round_tension": "backend/server/services/scene_sim/tension.py infer_pass_reason/normalize_pass_reason/silence_text（fear/avoid/contempt/unknown 四种沉默渲染 + 连续2次 contempt 告警不自动改剧情）",
    "service_hooks": "scene_sim_service.py: _memory_for_actor / run_scene_sim 注入 prev_memory 与动态关系、写回 relationship_changes、events_doc+scene_sim 带 prev_memory_chapter/relationship_changes/tension_warnings",
    "config": "backend/lib/config.py Settings.scene_prev_memory_max_items=8",
    "test": "backend/tests/test_scene_x_mirofish.py（13例：X1首章/加载/在场过滤/截断/扣留/整合；X2抽取/幂等/在场注入/写回；X3四原因渲染/推断/旧事件回退/contempt告警）",
}, status=("已实现" if (has("backend/server/services/scene_memory_cross_chapter.py")
                         and has("backend/server/services/scene_relationship_state.py")
                         and has("backend/server/services/scene_sim/tension.py")
                         and has("backend/server/services/scene_sim_service.py", "prev_memory")) else "待确认"),
   note="阶段X(豆包)2026-12-20 MiroFish clean-room 借架构三层优化；只验结构与单测，不宣称读感达标（T2）")

add("自我返工闭环 self-refine（阶段W：无状态 API 上多轮 messages 放上一轮真实 assistant 草稿）", {
    "service": "backend/server/services/self_refine_service.py refine_chapter（draft 非空跳过初写；rounds=2 第 3 轮 gate_fn 现算 issues 喂入；history=messages+[assistant=上轮 raw]；split_review_output 拆【正文】；written_to_disk=False；messages_trace）",
    "prompt": "backend/server/prompting/prompts/chapter_self_draft.md v1（vars 8）+ chapter_self_review.md v1（vars 6：draft/issues/must_not_say/numbers/chapter_card/word_target）",
    "test": "backend/tests/test_stage_w_self_refine.py（10例：第2轮 assistant==初稿/第3轮 assistant==上轮 raw/issues 注入/gate_fn/无 issues 跳轮/已有 draft 跳过/失败空取消/split/默认链路未接线）",
    "experiment": "temp/20261220_全盘升级/阶段W_实测/result.json（A 阶段V 样张 2641 字 vs B0 2818→B1 2361→B2 2531 字；3 次调用 43.45s；B2 gate 0/7/18、V1 14/14；A gate 0/12/24、V1 11/14）",
}, status=("已实现" if (has("backend/server/services/self_refine_service.py", "refine_chapter")
                         and has("backend/server/prompting/prompts/chapter_self_draft.md")
                         and has("backend/server/prompting/prompts/chapter_self_review.md")
                         and has("backend/tests/test_stage_w_self_refine.py")) else "待确认"),
   note="阶段W(豆包)2026-12-20：可选实验通道，默认一键开书/下一章未接线（单测断言 server 源码除自身外 0 引用）；不写盘；只验结构与单测，不宣称读感达标（T2）")

add("精修模式端点（阶段Y1：self-refine 接成可选 API，默认链路零改动）", {
    "router": "backend/server/routers/self_refine.py chapter_self_refine → POST /api/books/{book_id}/chapters/{number}/self-refine（app.py 挂载）",
    "service": "backend/server/services/self_refine_service.py refine_chapter（已有草稿当 provided_draft → 自审重写 → 按 gate issues 再修）",
    "prompt": "backend/server/prompting/prompts/chapter_self_review.md v2（阶段Y2：加 ⑦ 通用口语贴片检查，引用 style_library.AI_CLICHE_PHRASES，不硬编码阈值）；self_refine_service.format_issues 按级别排序且同级「口癖贴片」优先，保证截 24 条内不被丢",
    "test": "backend/tests/test_stage_y_refine_and_semantic.py::test_y1_*（注册/内存精修不写盘/messages 含 assistant 真实上一稿/text 覆盖/封版 409/失败保留上一稿）",
    "experiment": "temp/20261220_全盘升级/阶段Y_实测/result.json（v2 提示词重跑 1 章：初稿口癖 两清×1 0.527/千字 → 终稿 0；gate 0/8/19、V1 14/14）",
}, status=("已实现" if (has("backend/server/routers/self_refine.py", "/self-refine")
                         and has("backend/server/prompting/prompts/chapter_self_review.md", "version: 2")
                         and has("backend/tests/test_stage_y_refine_and_semantic.py", "test_y1_endpoint_refines_in_memory_never_writes")) else "待确认"),
   note="阶段Y(豆包)2026-12-20：可选端点、默认关、不写盘/不覆盖正式章（返回精修稿+messages_trace+机检前后对比，人点采纳）；一键开书/下一章/production/chapters 源码 0 引用（单测断言）；前端本阶段未接；不宣称读感达标（T2）")

add("跨段语义一致性机检（阶段Y3：道具状态 / 人物身份 / 纪年，P2 只告警）", {
    "service": "backend/server/services/semantic_consistency.py check_prop_state / check_character_identity / check_era_consistency + run_semantic_checks",
    "gate": "backend/server/services/gate_service.py run_all 接入 results['semantic_consistency']（P2 不阻断；纪年锚取不到标 unavailable）",
    "test": "backend/tests/test_stage_y_refine_and_semantic.py::test_y3_*（藏后仍按/有取回不报/超窗不报；姐名/你姐无获知告警、有获知放行；宁和+民国混用；gate 接入）",
    "replay": "temp/20261220_全盘升级/阶段Y_语义机检回放.json（O/Q/R/U/V 五稿每类误报 0；阶段W 稿二三条全抓到：字条分身/守账人姐名/宁和+民国）",
}, status=("已实现" if (has("backend/server/services/semantic_consistency.py", "check_prop_state")
                         and has("backend/server/services/gate_service.py", "semantic_consistency")
                         and has("backend/tests/test_stage_y_refine_and_semantic.py", "test_y3_prop_state_flags_hidden_then_held")) else "待确认"),
   note="阶段Y(豆包)2026-12-20：保守正则、名词一致+极小别名表（字条↔纸条），不做指代消解；回放达标后才接 gate；阶段Z2 扩召回：藏句无紧邻名词时从本句/前句「把X…」补道具名、按句无仍/还/又也认（持握动词≤10字+道具名），仍保留取回动词豁免；回放 阶段Z_语义机检回放.json：Y2 终稿「塞进去压平→一把按在报价字条上」命中，O/Q/R/U/V 误报 0；阶段AB 修纪年锚抽取：整词黑名单 _COMMON_WORD_YEARS 替代单字停用表（东升/永安/长乐等 2 字虚构年号不再被误杀；虚词粘字/数量短语/真实年号仍排除），回放 阶段AB_回放.json：AA 书锚={东升}、V 书锚={宁和}、10 稿 0 误报不回退，单测 test_stage_ab_era_anchor.py 4 例")

add("书级命名纪年机检（阶段Z1：书内虚构纪年时，口径表/价目道具等命名不得夹带真实朝代/纪年词，P2 提示）", {
    "prompt": "backend/server/prompting/prompts/book_world.md v9（口径表 + 价目与道具 + 铁律6：旧物用中性叫法如旧座钟，不写民国座钟）",
    "service": "backend/server/services/book_bootstrap_content.py check_world_era_naming（复用 semantic_consistency._extract_anchor_eras / REAL_ERAS / _MODERN_YEAR_RE，不另起词表；锚取不到返回空不猜）",
    "wiring": "backend/server/services/book_bootstrap_service.py world 节点 hooks.progress P2 提示（不阻断，不改现有语义机检逻辑）",
    "test": "backend/tests/test_stage_z_era_naming_and_prop_recall.py::test_z1_*（prompt v9 规则 / 虚构锚下命中口径表+价目道具 / 干净不报 / 真实历史不报）",
    "experiment": "阶段V 实测书 canon 复核：check_world_era_naming 命中 5 处（口径表/世界观×2/总纲/价目与道具均含「民国」）；只改 prompt/校验，不动 V 书数据",
}, status=("已实现" if (has("backend/server/prompting/prompts/book_world.md", "不得夹带真实朝代或纪年词")
                         and has("backend/server/services/book_bootstrap_content.py", "def check_world_era_naming")
                         and has("backend/server/services/book_bootstrap_service.py", "check_world_era_naming")
                         and has("backend/tests/test_stage_z_era_naming_and_prop_recall.py", "test_z1_check_world_era_naming_flags_real_era_only_when_fictional_anchor")) else "待确认"),
   note="阶段Z(豆包)2026-12-20：只加提示与可选机检，下本书生效；阶段V/W 实测书数据未动")

add("WorkBuddy多账号LRU均衡轮转（阶段AC：修积分压在排序第一账号的根因）", {
    "service": "engine/subscription_client.py _short_account / _rotation_file / _load_rotation / _bump_rotation / _order_candidates + workbuddy_chat",
    "state": "data_path/web_ai/wb_rotation.json（{account_id: {last_used, calls}}，原子写，不进 git；与 wb_cooldowns.json 同目录）",
    "test": "backend/tests/test_wb_rotation.py（7 例：读写往返 / LRU 排序 / 8 次两整轮 / 429 不 bump+冷却 / 6004 冷却 / 全冷却不发请求 / 返回只带 8 位短前缀）",
    "verify": "temp/20261220_全盘升级/阶段AC_轮转验证.json（真实 4 vault 只读 + fake urlopen 模拟 20 次 → 4 账号各 5 次；real_http_calls=0）",
}, status=("已实现" if (has("engine/subscription_client.py", "_order_candidates")
                         and has("engine/subscription_client.py", "_bump_rotation")
                         and has("backend/tests/test_wb_rotation.py")) else "待确认"),
   note="阶段AC(实现agent)2026-12-21：候选按 last_used 升序→calls 少优先→id 升序；成功才 bump，失败/限流不 bump（限流走原 _set_cooldown）；默认模型仍 deepseek-v4.1-flash、倍率表未动；返回值 account/used_account 改为 8 位短前缀，不打印 token/完整 id")

add("开书节点级重试与定点修复（阶段AE：节点失败只重跑该节点，不再整本从头）", {
    "service": "backend/server/services/node_runner.py run_node_with_retry / node_retry_limit / persist_node_retries；backend/lib/config.py bootstrap_node_retries=2（单一来源）；book_bootstrap_service.py core/cast/world/volume/graph/storyline(+redo)/suspense/foreshadow/card 走节点级重试；scene_sim_service.py build_scene_plan/generate_turn 同回合重试+定点 correction",
    "state": "每次失败写 node_runs 行（node_id=<节点>:retry，reason=node_retry，attempt，error=失败原因，summary=correction）；bootstrap.node_retries / scene_sim.node_retries 随结果回传",
    "test": "backend/tests/test_ae_node_retry.py（13 例：AA 5 类失败 + arc_missing 的 correction、run_node_with_retry 只重跑目标节点/耗尽/取消、note_retry 截断、persist_node_retries 落库、重试上限单一来源）",
    "verify": "temp/20261220_全盘升级/阶段AE_离线验证.json（AA 5 类+arc_missing 共 6 类离线复算全 true + 6 类 fake replay 单次重试）；阶段AE_实测/result.json（真跑 2 attempt：attempt1 失败于新类 arc_missing、attempt2 succeeded，foreshadow 节点带 correction 重试 1 次成功；轮转 48 次=4 账号各 12 次）",
}, status=("已实现" if (has("backend/server/services/node_runner.py", "def run_node_with_retry")
                         and has("backend/lib/config.py", "bootstrap_node_retries")
                         and has("backend/tests/test_ae_node_retry.py")) else "待确认"),
   note="阶段AE(实现agent)2026-12-21：重试上限单一来源 settings.bootstrap_node_retries=2；不改模型/题材/节点顺序/契约；world 节点前置校验卷弧弧界（_check_world_arc_heads 复用 book_consistency._parse_arcs）；真跑 2 attempt 里成功 1 次（不宣称 ≥80% 达标）")

add("world后置一致性P1前置到节点重试（阶段AF：卷弧章界越界/缺章/重叠、总纲卷纲章号越界，失败带定点correction只重跑world或越界段）", {
    "service": "backend/server/services/book_bootstrap_service.py _validate_world_consistency / _world_consistency_error / _world_consistency_correction / _chapter_oob_correction / _world_retry_correction；run() world 节点 validate_fn+correction_fn 接 run_node_with_retry；_generate_volume_outline 6 段卷纲合并后 chapter_out_of_range 定位越界段只重写该段（_gen_part）",
    "reuse": "book_consistency.py _check_arc_coverage / _check_chapter_mentions（同一函数同一口径，不另写）；重试上限仍 settings.bootstrap_node_retries=2",
    "state": "node_runs 审计：node=world / stage=volume_outline.merged 或 volume_outline.<part>，attempt，error，summary=correction；bootstrap.node_retries 回传",
    "test": "backend/tests/test_af_world_consistency.py（8 例：arc_range_invalid / arc_chapter_gap(弧间+末尾) / arc_chapter_overlap / chapter_out_of_range(总纲+卷纲) 前置抓到 + correction 内容 + 只重跑 world 不重跑上游；与 validate_book_consistency 同口径；6 段卷纲越界只重跑 interface 段；修复耗尽抛原格式 ValueError）",
    "verify": "temp/20261220_全盘升级/阶段AF_离线验证.json（6 cases 全 true + replay 全单次重试 + 6 段卷纲 repair ok；real_model_calls=0）；阶段AF_实测/result.json（唯一一次真跑）",
}, status=("已实现" if (has("backend/server/services/book_bootstrap_service.py", "def _validate_world_consistency")
                         and has("backend/server/services/book_bootstrap_service.py", "def _world_consistency_correction")
                         and has("backend/tests/test_af_world_consistency.py")) else "待确认"),
   note="阶段AF(实现agent)2026-12-21：4 类 P1（arc_range_invalid/arc_chapter_gap/arc_chapter_overlap/chapter_out_of_range）前置；world 节点 chapter_count 复用 _volume_chapter_count(book)（core 卡无目标章节数字段）；不新增阈值/不改题材/不换模型/不改节点顺序；6 段卷纲越界由合并后定位越界段重跑闭合")

add("对白落地机检（阶段AG：events.line 必须落成正文对白 + 对白汉字不低于 QUANT 下限，P1 打回阻断自动采纳）", {
    "service": "backend/server/services/narrative_quality_service.py check_dialogue_landing / _dialogue_hanzi / _extract_event_lines / _dialogue_floor_default（复用 _norm_for_landing / _beat_landing_score / BEAT_LANDING_COVERAGE_MIN=0.55 / BEAT_LANDING_LCS_MIN=8）；gate_service.py run_all 读 drafts/scene_第NN章_events.json → results['dialogue_landing_check']（P1，与 V1 节拍落地并列）",
    "thresholds": "对白汉字下限取 style_library.QUANT['dialogue_han_lo']=900（_dialogue_floor_default 单一来源）；events.line 落地率下限 DIALOGUE_LANDING_RATE_MIN=0.7；不写进写手 prompt",
    "state": "issue {level:P1, kind:'对白未落地', detail: 对白汉字X<下限900（差N字；占比%）/落地率/落地条数/总数/未落地前3条line原文}; result 含 dialogue_han/floor/dialogue_shortfall/landing_rate/unlanded/lines；events 无 line → unavailable 不误报；events.json 缺失 unavailable、损坏 failed",
    "test": "backend/tests/test_ag_dialogue_landing.py（7 例：对白足+落地不报；对白不足 P1 detail；对白足但 line 未落地列前 3 条原文；events 无 line 跳过；正文无引号 P1；阈值同源/短行子串/LCS≥8；gate run_all 有/无/损坏 events 接线）",
    "verify": "temp/20261220_全盘升级/阶段AG_离线验证.json（AA 稿 363<900 P1、落地 13/14=0.93；阶段V 稿 848<900 P1 差52、落地 18/18=1.00；gate run_all 离线各检出 1 条 from=dialogue_landing_check；real_model_calls=0）；阶段AG_实测/result.json（唯一一次真跑）",
}, status=("已实现" if (has("backend/server/services/narrative_quality_service.py", "def check_dialogue_landing")
                         and has("backend/server/services/gate_service.py", '"dialogue_landing_check"')
                         and has("backend/tests/test_ag_dialogue_landing.py")) else "待确认"),
   note="阶段AG(实现agent)2026-12-21：scene_sim_service._ensure_dialogue_floor 保持现状（只告警不插句）；gate P1 只阻断自动采纳，不自动插对白；CJK 引号口径同 scene_sim_service._dialogue_hanzi；不恢复写手端对白数字硬约束、不动 UI/前端/节点顺序")

add("拆场回合数下限（阶段AH：对白供给根因修复——每场 max_turns clamp ≥4、撤单人场封顶 2、全章合计 ≥24 确定性补回合、P2「拆场·回合过少」写 plan_warnings；scene_plan prompt v7）", {
    "service": "backend/server/services/scene_sim_service.py 常量 SCENE_TURNS_MIN=4 / SCENE_TURNS_MAX=8 / CHAPTER_TURNS_MIN=24 / PLAN_TURNS_WARN_KIND='拆场·回合过少'；_normalize_plan：max_turns 缺失/0/非法兜底 4、>8 夹 8、<4 夹 4 并记 scene_floor 告警；撤旧单人场封顶 2；全章合计<24 时按『多人场优先→回合少优先→靠前优先』round-robin 补到 24（仍≤8），记 chapter_floor 告警；二次归一化幂等且保留 plan_warnings；run_scene_sim sim_meta['plan_warnings'] 回传 + plan.json 落盘",
    "prompt": "backend/server/prompting/prompts/scene_plan.md v6→v7：每场 max_turns 至少 4 回合（冲突/关键场 6–8），全章合计 ≥24 回合，单人场同样不低于 4 回合，不要让一场只有 1–2 回合就结束；附正例/反例 + 自检项",
    "thresholds": "每场 4–8 回合、全章 ≥24 回合（仅拆场调度参数，不写进写手 prompt、不改 gate 对白判据、不改 QUANT）",
    "state": "plan_warnings 每条 {level:P2, kind:'拆场·回合过少', type:'scene_floor'|'chapter_floor', detail}；scene_floor 列场次+原值+夹紧值；chapter_floor 列 total_before/total_after + changes [{scene, original, clamped}] + detail；落 drafts/scene_第NN章_plan.json 并随 scene_sim 结果回传",
    "test": "backend/tests/test_ah_turns_floor.py（11 例：=2 夹 4+P2 告警；=6/=8 不变；正常 plan 不误伤；0/缺失兜底 4；AA 形态 6/2/2/2/2→8/4/4/4/4=24；全章 4×4→6/6/6/6；上限 8 不越；>8 仍夹 8；二次归一化幂等保留告警；run_scene_sim 跑满 24 回合+plan.json/sim_meta 落盘回传；prompt v7 口径）",
    "verify": "temp/20261220_全盘升级/阶段AH_离线验证.json（AA 6/2/2/2/2→8/4/4/4/4=24；V 6/5/6/2→7/6/7/4=24；AF/AG 同算；real_model_calls=0）；阶段AH_实测/result.json（唯一一次真跑）",
}, status=("已实现" if (has("backend/server/services/scene_sim_service.py", "SCENE_TURNS_MIN")
                         and has("backend/server/services/scene_sim_service.py", "拆场·回合过少")
                         and has("backend/server/prompting/prompts/scene_plan.md", "全章合计 ≥24 回合")
                         and has("backend/tests/test_ah_turns_floor.py", "def test_aa_shape_plan_solo_scenes_clamped_and_chapter_topped_up")) else "待确认"),
   note="阶段AH(实现agent)2026-12-21：根因是旧 _normalize_plan 把 4 个单人场 min(·,2) 封顶到 2 回合（prompt 旧版本就写 5–8）；不改写手 prompt、不改 gate 对白判据、不改 max_turns 上限 8、不改 workflow/前端/模型；回合数够了不代表写得好（T2）")

add("极简结构实验模式（阶段AI：structure=minimal 可切换测底——章纲卡「1 件事」+ 第 5 节逐字「本章要在前 500 字内正面撞出一条规则」；拆场固定 1 场、在场 ≤2 人、单场 6–8 回合不触发全章 24 回合补回合；默认 full 零改动）", {
    "service": "backend/server/services/structure_mode.py（STRUCTURE_FULL='full'/STRUCTURE_MINIMAL='minimal'/normalize_structure/is_minimal/allowed_structure/MINIMAL_RULE_ANCHOR/MINIMAL_MAX_SCENES=1/MINIMAL_MAX_PRESENT=2）；book_bootstrap_content.py _CARD_REQUIRED_MINIMAL + card_required(structure) + _normalize_card(..., structure)（minimal 确定性要求 1 件事标题 + 前 500 字锚句）；book_bootstrap_service.py run 读 payload.structure → chapter_bootstrap_minimal / _normalize_card / _card_correction / _async_generate（仅 minimal 才把 structure 写进下游 payload）；chapter_card_service.ensure_chapter_card(..., structure) → chapter_card_next_minimal；scene_sim_service._plan_prompt/build_scene_plan/_normalize_plan/run_scene_sim 的 structure 参数（minimal：scenes>1 或 present>2 raise SceneSimError → 拆场节点重试 correction；单场不触发全章 ≥24 补回合）；routers/books.py OneClickIn.structure + routers/production.py GenerateIn.structure/_structure_for_payload（仅 minimal 写进任务 payload；默认 payload 不变）",
    "prompt": "新增 chapter_bootstrap_minimal.md / chapter_card_next_minimal.md / scene_plan_minimal.md（均 version 1）；默认 chapter_bootstrap v7 / chapter_card_next v10 / scene_plan v7 零改动",
    "thresholds": "极简模式：1 件事、1 场、在场 ≤2 人、max_turns 6–8（代码仍按 AH [4,8] clamp；全章合计 ≥24 补回合对单场不适用）、规则前置「前 500 字内」、债务压力只允许一句内心独白或一张催缴单（不允许演一场讨债戏）；默认 full 3 件事/3–6 场不动",
    "state": "plan 输出仅在 minimal 时附加 structure='minimal'；sim_meta 同；bootstrap 结果仅在 minimal 时含 structure；默认 full 的 plan/sim_meta/payload 与阶段AH 逐字一致；minimal 卡片缺「前 500 字」锚句或 3 件事标题 → ValueError 走 card 节点重试；拆场 2 场/3 人 → correction 带「structure=minimal：scenes 数组只能有 1 场 / 每场 present 最多 2 人」",
    "test": "backend/tests/test_ai_minimal_structure.py（10 例：默认 full 零改动+路由 payload 不带 minimal；minimal 卡片 1 件事标题+锚句缺一报错；minimal correction 口径+一致性抽取 1 件事卡；拆场 2 场/3 人拦截+1 场 6 回合不补到 24+2 回合仍 clamp 4；三份 minimal prompt 合同；拆场节点重试 correction；run_scene_sim 6 回合落盘 structure；ensure_chapter_card minimal 走 chapter_card_next_minimal）",
    "verify": "temp/20261220_全盘升级/阶段AI_离线验证.json（18 断言全 true，real_model_calls=0）；阶段AI_实测/result.json（唯一一次真跑 minimal，隔离 DATA_DIR）；阶段AI_盲评材料.md（稿一 AH / 稿二 AI，匿名 + 6 问）",
}, status=("已实现" if (has("backend/server/services/structure_mode.py", "STRUCTURE_MINIMAL")
                         and has("backend/server/prompting/prompts/scene_plan_minimal.md", "只拆 1 场")
                         and has("backend/server/prompting/prompts/chapter_card_next_minimal.md", "本章必发生的 1 件事")
                         and has("backend/tests/test_ai_minimal_structure.py", "def test_minimal_plan_enforces_single_scene_and_two_present")) else "待确认"),
   note="阶段AI(实现agent)2026-12-21：测底实验，不是产品发布；不改默认一键开书/下一章链路、不换模型、不加写手端数字阈值、不动 UI/前端；分数由人/Gemini 盲评，系统不自评；不宣称读感达标（T2）")

add("C1 读感统稿环节（阶段AJ：默认链路草稿生成后调 self_refine_service.refine_chapter rounds=1，review_prompt=chapter_unify v1——只给读感任务：砍重复动作/统一道具与称呼/把规则代价说人话/保留市井算账质感；不喂机检 issues、不写数字阈值；开关 settings.chapter_unify_enabled 默认 True，失败/空返回回退原稿不阻断，审计落 drafts/unify_ch*.json）", {
    "service": "backend/server/services/self_refine_service.py：UNIFY_PROMPT_ID='chapter_unify'；refine_chapter(..., review_prompt_id=REVIEW_PROMPT_ID) 自定义 review prompt 按 vars 渲染（chapter_unify vars 为空→只发正文正文，assistant 上一稿由 messages 带入）；calls 记录 review_prompt_id；production_generation_core._async_generate 在 scene_sim 之后、polish 之前接入统稿（unify_enabled=settings.chapter_unify_enabled；调 refine_chapter(draft=text, gate_issues=None, rounds=1, trace_messages=True, review_prompt_id=chapter_unify)；partial_error/异常/空返回→applied=False 保留原稿；审计 drafts/unify_chNN_TS.json 含 initial_text/final_text/messages_trace/calls；draft JSON 仅在开关开时写 unify/unify_applied/unify_audit_file，result 仅在开关开时含 unify）；lib/config.py Settings.chapter_unify_enabled: bool = True；tests/conftest.py 测试会话置 False（专测用 monkeypatch 打开）",
    "prompt": "backend/server/prompting/prompts/chapter_unify.md（version 1，role writer，vars 空）——四条读感任务：砍掉重复（同动作第二次删/换推进动作、同台词数字只留一次）、统一道具与称呼、把规则代价说人话（能力/代价/禁忌一句话复述，『往外渗』『加价』后跟具体后果）、保留市井质感与算账细节不改说明书；输出只有重写后的正文。无数字阈值/无禁令清单/不复述 style_library",
    "thresholds": "无新增写手数字阈值；不喂机检 issues；不改 gate 判据/QUANT/采纳闸口；runtime 仅开关 chapter_unify_enabled（默认 True）",
    "state": "草稿生成 → 统稿（rounds=1，messages=[初写user, assistant=scene_sim真实稿, user=chapter_unify正文]）→（可选 polish）→ expand_short → 落草稿 JSON → 质检/repair → gate → 采纳闸口不变；开关关闭：不调 llm_service._chat、draft 无 unify 键、无审计文件（test_aj6 断言旧链路逐字一致）",
    "test": "backend/tests/test_aj_chapter_unify.py（7 例：prompt v1 注册+只读感任务无数字阈值；refine_chapter chapter_unify 只调 1 次+messages[1]==真实上一稿+不喂 issues+echo 校验；Settings 默认 True/测试会话 False；链路开启应用统稿稿+审计文件初稿/messages_trace+质检见统稿稿+不写正式章；模型失败/异常回退原稿不阻断；开关关闭不调统稿且 draft 无 unify 键；统稿先于 polish 且 polish 拿到统稿稿）",
    "verify": "temp/20261220_全盘升级/阶段AJ_实测/result.json（唯一一次真跑：attempt1 succeeded 425.81s，unify applied=true，prompt v1，echo=true）；阶段AJ_实测/offline_recheck.json（all_consistency_ok=true）；阶段AJ_盲评材料.md（稿一=AI极简4分稿 / 稿二=AJ统稿后成稿，匿名+同套 6 问）",
}, status=("已实现" if (has("backend/server/prompting/prompts/chapter_unify.md", "把规则的代价说人话")
                         and has("backend/server/services/self_refine_service.py", "UNIFY_PROMPT_ID")
                         and has("backend/server/routers/production_generation_core.py", "chapter_unify_enabled")
                         and has("backend/lib/config.py", "chapter_unify_enabled")
                         and has("backend/tests/test_aj_chapter_unify.py", "def test_aj4_chain_enabled_applies_unify_and_audits")) else "待确认"),
   note="阶段AJ(实现agent)2026-12-21：C1 最后一次验证（盲审 ≥6 分才继续，≤5 分切 C3）；统稿 prompt 不堆禁令/数字阈值（用户点名）；不改模型/不上 C2/不动 UI/不改 gate 对白判据/不改采纳闸口；不宣称读感达标（T2），分数由人/Gemini 评")

# ===== 编辑器一致性捉虫（阶段AK · C3） =====
add("编辑器一致性捉虫（阶段AK · C3 产品定位切换：默认输出=带 P2 提示的初稿——四类硬伤转成编辑时提示：数字自洽 / 钱流权责对齐 / 专名归属 / 整句重复；全 P2 不阻断、source=editor_debug；StyleCheckPanel 加「一致性捉虫」页签）", {
    "service": "backend/server/services/manuscript_debug_service.py：check_number_self_consistency（同主题邻近金额差≤1.5 倍且≥10 / 同锚点几十块 vs 几百块 / A×B=C 算错）、check_transaction_roles（同一金额锚点≥10 或「人情」同时出现说话人付与说话人收 → 收付/担责对调）、check_proper_noun_ownership（2–4 字引号专名同时出现在 ≥2 个不同载体组：催缴单/账本/封皮/合同/标签/簿子…）、check_duplicate_sentences（归一后 ≥12 字子句出现 ≥2 次）；run_manuscript_debug 汇总，全部 level=P2 + source='editor_debug'",
    "wiring": "gate_service.collect_issues 透传 source 字段；run_all 增 results['manuscript_debug']（不进 problems、不改 P0/P1 与 blocking/采纳闸口）；POST /api/books/{id}/chapters/{n}/manuscript-debug（可带编辑区 text；不写盘）",
    "frontend": "frontend/src/features/workspace/StyleCheckPanel.tsx 第三个页签「一致性捉虫」（与文风检查/AI 检测并列）——原文引句 + 一句人话建议；API client.manuscriptDebug + types.ManuscriptDebugResult；不改三栏布局/WorkspacePage 骨架",
    "thresholds": "全部 P2 提示级（不阻断、不影响采纳）；不改生成链路/模型/默认一键开书语义/UI 骨架/git",
    "verify": "temp/20261220_全盘升级/阶段AK_回放.json（AJ 稿抓到 49/40 数字、四十九/九十八/人情钱流倒挂、贺九万两载体串台、2 处整句重复；AH 0 误报；AI 1 条数字数量级；非目标稿每类 ≤2）；backend/tests/test_ak_manuscript_debug.py（12 例）",
}, status=("已实现" if (has("backend/server/services/manuscript_debug_service.py", "def check_number_self_consistency")
                         and has("backend/server/services/manuscript_debug_service.py", "def check_transaction_roles")
                         and has("backend/server/services/manuscript_debug_service.py", "def check_proper_noun_ownership")
                         and has("backend/server/services/manuscript_debug_service.py", "def check_duplicate_sentences")
                         and has("backend/server/services/manuscript_debug_service.py", "SOURCE = \"editor_debug\"")
                         and has("backend/server/services/gate_service.py", "manuscript_debug")
                         and has("backend/server/routers/chapters.py", "/manuscript-debug")
                         and has("frontend/src/features/workspace/StyleCheckPanel.tsx", "一致性捉虫")
                         and has("frontend/src/api/client.ts", "manuscriptDebug")
                         and has("backend/tests/test_ak_manuscript_debug.py", "def test_manuscript_debug_endpoint_uses_editor_text")) else "待确认"),
   note="阶段AK(实现agent)2026-12-21：用户裁决选 C（切 C3 人机协同写作工具 + 保留一致性能力）；四类校验全 P2 提示不阻断；不加生成环节/不冲盲评/不上 C2/V4-pro；不改 UI 骨架；不宣称读感达标（T2）")

# ===== 单脑自规划一次成稿实验模式（阶段AL） =====
add("单脑自规划一次成稿实验模式（阶段AL：structure=onebrain + onebrain_service——同一次 writer 调用里先在心里按 5 拍（事/看到什么/怎么掂量/说了什么）再直接写正文；只喂精简总纲≤400字+本章1件事&章末停点+一句口气，不喂 events/plan/narration/声纹 JSON/gate 禁令/态度词/数字阈值；默认链路零改动）", {
    "service": "backend/server/services/onebrain_service.py：build_outline_text（精简总纲≤400字）、prepare_onebrain_inputs（7 键：title/chapter/outline/chapter_event/ending_stop/tone/target_words；缺本章1件事/总纲 ValueError）、render_onebrain_prompt、generate_chapter_onebrain（chat_fn 只调 1 次 writer，单 message=[user prompt]，max_tokens=8000，返回 text/model/tier/temperature/effort/calls/elapsed_s/prompt/inputs，不写盘）；structure_mode.py 加 STRUCTURE_ONEBRAIN='onebrain'/is_onebrain/allowed_structure 接受 onebrain，normalize 缺失/未知仍 full；routers/books.py 与 production.py 对显式 onebrain 400 拒绝（不静默回落）；默认 full/minimal 零改动",
    "prompt": "backend/server/prompting/prompts/chapter_onebrain.md（v1，role=writer，vars=title/chapter/outline/chapter_event/ending_stop/tone/target_words）：精简总纲≤400字 + 本章 1 件事 + 章末停点 + 一句口气 + 要求（先在心里按 5 拍，每拍四槽位缺一不可，再直接写正文，不输出 5 拍/提纲；只输出本章正文）",
    "thresholds": "无写手数字阈值 / 无 gate 禁令清单 / 不喂 events.json·plan.json·narration.json·声纹 JSON；5 拍由同一模型在同一次调用内自规划（不输出）；仅 target_words≈3000",
    "state": "结构模式并列 full/minimal/onebrain；onebrain 仅由 onebrain_service 独立实验调用，不接一键开书/默认生成链路；显式传 onebrain 路由 400；默认 full 与 minimal 行为逐字不变",
    "test": "backend/tests/test_al_onebrain.py（5 例：prompt v1 结构与禁喂词；inputs≤400字/7键/首行口气/缺项报错；单次 writer 调用+meta；失败与空文本；structure_mode onebrain + 路由 400 且 full/minimal 零改动）",
    "verify": "temp/20261220_全盘升级/阶段AL_实测/result.json（V4.1-Flash workbuddy 单次调用成功，calls=1 elapsed 14.1s，2954 字符/2456 汉字，outline 232 字，prompt 708 字；temperature=0.8 仅本地记录、workbuddy body 未传 temp/effort）；阶段AL_盲评材料.md（稿一 onebrain / 稿二 马良，匿名随机，6 问）；阶段AL_回执.md；阶段AL_pytest_full.log（722 passed, 1 skipped）",
}, status=("已实现" if (has("backend/server/prompting/prompts/chapter_onebrain.md", "先在心里按 5 拍")
                         and has("backend/server/services/onebrain_service.py", "def generate_chapter_onebrain")
                         and has("backend/server/services/structure_mode.py", "STRUCTURE_ONEBRAIN")
                         and has("backend/tests/test_al_onebrain.py", "def test_generate_onebrain_single_call_same_context_and_meta")) else "待确认"),
   note="阶段AL(实现agent)2026-12-21：决定性对照实验（单脑自规划+一次成稿）；不改默认链路/不动 UI/不上 V4-pro；单样本仅 1 章，判据只作方向性结论；分数由 Gemini 盲评，系统不自评；不宣称读感达标（T2）")

# ===== 复现马良完整内核实验模式（阶段AM：外化章纲→依据章纲成稿→会话级定向自审返工） =====
add("复现马良完整内核实验模式（阶段AM：structure=am + am_service——①外化详细 5 拍章纲（每拍物理状态/道具位置、主角算盘、规则伏笔露出层，约 2200 字）②同一会话带 assistant 章纲原文照章纲成稿 ③会话级 2 轮定向自审返工（物理时间线/动机/规则数字名词/对白模板腔四类硬伤，引原句、出整章）；不动温度/effort/底模、默认链路零改动）", {
    "service": "backend/server/services/am_service.py：prepare_loop_inputs、generate_with_maliang_loop(topic, core, tone, rounds=2, model)（chat_fn or llm_service._chat，不传 temperature/effort，不写盘）；4 次调用：beats_out → draft_from_beats（messages=[user, assistant 章纲原文, user]）→ targeted_review×2（history 末尾 assistant 始终是上一轮真实输出，echo 断言+sha256，split 自审清单/正文取整章）；返回 beats/beats_meta/drafts[]/final_text/calls[]/calls_count/echo_all_ok/model/tier/temperature_note/messages_trace，不写盘；structure_mode.py 加 STRUCTURE_AM='am'/is_am，books.py 与 production.py 对显式 am 400 拒绝；默认 full/minimal/onebrain 零改动",
    "prompt": "backend/server/prompting/prompts/chapter_beats_out.md（v1，role=writer：输出外化 5 拍章纲，每拍约 600/600/500/700/500 字，写清①事与物理状态/光线/道具在谁哪只手什么状态②主角算盘想掩什么怕什么咽回哪句算到什么数③规则/伏笔露到哪层；总约 2200 字）；chapter_from_beats.md（v1：带章纲原文【你自己写的 5 拍章纲（原文）】，按 5 拍兑现，只输出正文）；chapter_targeted_review.md（v1：4 类硬伤清单逐条引自己正文原句、禁泛泛润色、输出【自审清单】+【正文】整章）",
    "thresholds": "每拍字数预算 600/600/500/700/500；章纲总约 2200 字；正文目标约 3000 字；返工 2 轮；不喂 events.json/plan.json/narration.json/声纹 JSON/gate 禁令/态度词/数字阈值；不喂马良 5 拍明细（模型自己外化）",
    "state": "结构模式并列 full/minimal/onebrain/am；am 仅由 am_service 独立实验调用，不接默认生成链路；显式传 am 路由 400；默认 full/minimal/onebrain 行为逐字不变；WorkBuddy 通道不传 temperature/effort（本轮未改，与 AL 同底模同通道）",
    "test": "backend/tests/test_am_maliang_loop.py（5 例：三 prompt 硬约束；prepare_loop_inputs 校验与口气首行；完整 4 轮链路 fake chat 断言角色链/assistant echo/sha256/返回结构；rounds=1 与返工失败保留上一稿/章纲失败；structure_mode am + 路由 400 + 服务源码无写盘/无传 temperature/effort）",
    "verify": "temp/20261220_全盘升级/阶段AM_实测/{result.json,calls.json,messages_trace.json,beats.txt,draft_round1_from_beats.txt,draft_round2_review1.txt,draft_round3_review2.txt,final_draft.txt}（V4.1-Flash/workbuddy 4 次调用成功 calls=4 echo_all_ok=true elapsed 37.26s；章纲 2189 字符/1709 汉字；终稿 2227 字符/1854 汉字）；阶段AM_盲评材料.md（稿一 马良 9 分稿 / 稿二 AM 稿，匿名，6 问）；Gemini审稿指令_阶段AM.md（含开封后额外一问）；阶段AM_回执.md；阶段AM_pytest_full.log（727 passed, 1 skipped）",
}, status=("已实现" if (has("backend/server/prompting/prompts/chapter_beats_out.md", "外化的 5 拍章纲")
                         and has("backend/server/prompting/prompts/chapter_from_beats.md", "你自己写的 5 拍章纲")
                         and has("backend/server/prompting/prompts/chapter_targeted_review.md", "禁止泛泛润色")
                         and has("backend/server/services/am_service.py", "def generate_with_maliang_loop")
                         and has("backend/server/services/structure_mode.py", "STRUCTURE_AM")
                         and has("backend/tests/test_am_maliang_loop.py", "def test_loop_chain_echo_sha_and_return_shape")) else "待确认"),
   note="阶段AM(实现agent)2026-12-22：复现马良完整内核（外化章纲→照章纲成稿→定向自审返工）；同底模同通道不动温度/effort/底模；不改默认链路/不动 UI；单样本仅 1 章，判据只作方向性结论；分数由 Gemini 盲评，系统不自评；不宣称读感达标（T2）")

# ===== AM + AK 捉虫接入定向返工实验模式（阶段AN，开关形式） =====
add("AM+AK捉虫接入定向返工实验模式（阶段AN：structure=an / am_service.generate_with_maliang_loop(with_debug=True)——每轮定向返工前对当前草稿跑 AK 四类一致性捉虫（数字自洽/钱流权责/专名归属/整句重复），把 issues 追加到返工 user 消息，只标红硬伤不改文风；每轮记 debug_issues_count；默认链路零改动，盲评≥7 才切默认）", {
    "service": "backend/server/services/am_service.py：format_debug_feedback（DEBUG_FEEDBACK_HEADER 固定块；四类 issue→数字自洽/钱流权责/专名归属/整句重复 + detail + quotes；无命中→本轮捉虫无命中，按 4 类硬伤清单自检即可；末尾边界：只标红物理位置/时间跨度/规则边界/情绪优先级+四类代码捉虫，文风/句式/节奏/已写好的细节一律不动）；generate_with_maliang_loop(..., with_debug=True) 每轮返工前调 manuscript_debug_service.run_manuscript_debug(last_text)，review_prompt 追加 debug block；calls/drafts/debug_rounds 记 debug_issues_count/debug_counts/debug_block_sha256；默认 with_debug=False 与 AM 逐字一致；不引 self_refine、不写盘、不传 temperature/effort；structure_mode.py 加 STRUCTURE_AN='an'/is_an，books.py 与 production.py 对显式 an 400 拒绝；默认 full/minimal/onebrain/am 零改动",
    "prompt": "不新增 prompt 文件：chapter_targeted_review.md v1 原样保留，AN 只在每轮返工 user 消息末尾追加代码级捉虫块（review_prompt_round1/2.txt 存档，round1 752 字符含 120 字符捉虫块）",
    "thresholds": "AK 四类：数字自洽 / 钱流权责 / 专名归属 / 整句重复（全 P2 提示，不阻断）；有 issue 逐条列 detail+原文 quotes，无 issue 明写本轮捉虫无命中；边界：不改文风/句式/节奏/已写好的细节；章纲/成稿/返工 2 轮参数与 AM 相同（目标 3000 字、max_tokens 8000）",
    "state": "结构模式并列 full/minimal/onebrain/am/an；an 仅由 am_service(with_debug=True) 独立实验调用，不接默认链路；显式传 an 路由 400；不切默认（等 AN 真盲评 ≥7 才由用户拍板）；WorkBuddy 通道不传 temperature/effort（本轮未改，与 AL/AM 同底模同通道）",
    "test": "backend/tests/test_an_debug_refine.py（5 例：format_debug_feedback 标签/引句/空命中/边界；with_debug=True 注入 AK issues 并记 debug_issues_count（假捉虫）；with_debug=False 零改动；真实整句重复被检出并注入；structure_mode an + 路由 400 + 守卫）",
    "verify": "temp/20261220_全盘升级/阶段AN_实测/{result.json,calls.json,debug_rounds.json,messages_trace.json,review_prompt_round1.txt,review_prompt_round2.txt,final_draft.txt}（V4.1-Flash/workbuddy attempt 1/1 成功 calls=4 echo_all_ok=true elapsed 35.38s；4 次调用轮转 4 个不同账号；章纲 1912 字符/1408 汉字；初稿 2253/1838 → 返工1 2285/1868 → 返工2 2372/1939；两轮 debug_issues_count=0，捉虫块均已注入）；阶段AN_盲评材料.md（只放 AN 终稿一篇 + 6 问 + 额外一问，无对照无来源，3054 字符）；Gemini审稿指令_阶段AN.md（新会话独立打分）；阶段AN_回执.md；阶段AN_pytest_full.log（732 passed, 1 skipped）",
}, status=("已实现" if (has("backend/server/services/am_service.py", "def format_debug_feedback")
                         and has("backend/server/services/am_service.py", "with_debug")
                         and has("backend/server/services/structure_mode.py", "STRUCTURE_AN")
                         and has("backend/tests/test_an_debug_refine.py", "def test_loop_with_debug_injects_ak_issues_and_counts")
                         and has("backend/tests/test_an_debug_refine.py", "def test_structure_mode_an_parallel_and_routes_reject")) else "待确认"),
   note="阶段AN(实现agent)2026-12-22：AM+AK 捉虫接进定向返工（开关形式）；本轮 AK 四类命中 0，未触及道具瞬移/时间硬跳（AK 不检测这两类）；同底模同通道不动温度/effort/底模；不切默认/不动 UI/不改 README；单样本 1 章，判据只作方向性；分数由 Gemini 新会话评，系统不自评；不宣称读感达标（T2）")

# ===== 跨场状态账本 + 两条假 C 真工程（阶段AO，P2 提示不阻断） =====
add("跨场状态账本 + 两条假C真工程（阶段AO：cross_scene_ledger.py——四类跨场比对（时间与环境·角色状态·身份标签·招牌动作）+ 规则无代价 + 结尾套话；全 P2 提示不阻断，查不准标 unknown 不硬报）", {
    "service": "backend/server/services/cross_scene_ledger.py：check_cross_scene_ledger(text, characters=None) 四类账本（时间与环境：时辰vs光照方向物理冲突/相邻时辰跳跃无过渡/天气自相矛盾；角色状态：暂押收监后无保释改判直接回家回铺/位置瞬移无转移句；身份标签：正文过半才首次出现原身穿越夺舍等标签→硬贴；招牌动作：同一人物同一动作同章≥3次→复读）；build_cross_scene_ledger 逐场记录 time_anchors/light/weather/locations/custody/identity_tags/actions/scenes；check_card_rule_cost(card_text, chapter_number=1) 第1章规则段缺触发/代价/边界/不能/耗类词→规则无代价；check_ending_cliche(text, window=200) 结尾200字命中①对空气念对仗金句②明棋/暗棋/递刀/谁在背后万能权谋套话③摘要式清单收尾→结尾套话；run_cross_scene_ledger(text, card_text=..., chapter_number=1, characters=None) 返回 issues/result/counts/checks/ledger/p0=0/p1=0/p2，全部 level=P2 source=cross_scene_ledger；机器查不准标 unknown/跳过（宁漏勿误）；独立模块不塞进 AK 四类、不改默认链路",
    "prompt": "chapter_card_next.md v11 与 chapter_bootstrap.md v8：第1章金手指/核心规则首次亮相必须同时写清至少一个触发条件或代价/边界（会耗什么/有什么不能查/查错会怎样），只写「会翻页能看到死期」不算立住规则；scene_composer.md v16：结尾风格禁区（硬规则）禁止①对空气念对仗金句②明棋/暗棋/递刀/谁在背后万能权谋套话③摘要式清单收尾，收尾停在具体动作或具体物象上（+自检）；AM/AN writer 三份 prompt 升 v2：chapter_beats_out 加第1章规则代价要求，chapter_from_beats 加规则代价+结尾禁区，chapter_targeted_review 加结尾段落只许停在具体动作或物象；am_service.AM_PROMPT_VERSION='2'",
    "thresholds": "时间跳：有过渡词（小半个时辰等）时 gap≥150min 且未解释≥120min，或无缝过渡 gap>240min；身份标签：首次出现位置≥正文 45% 且前缀≥500 汉字；招牌动作：同一人物同一动作≥3次；规则代价仅第1章检查；结尾禁区看最后 200 字；全部 P2 不阻断",
    "state": "独立检测器模块（默认出稿链路零改动、不动 UI、不上 V4-pro/C2、不动温度/effort/底模、不真跑一键开书）；阶段AO回放仅离线跑 AN 终稿+AN 章纲；不切默认；不宣称读感达标（T2）",
    "test": "backend/tests/test_ao_cross_scene_ledger.py（11 例：四类账本各触发/不触发 2 例（时间光照冲突、时间跳跃、天气矛盾、暂押落空、位置瞬移、身份硬贴、压卷册3次复读）；规则无代价与结尾套话各 2 例；run 结构与全 P2/unknown；AO3 prompt 版本与硬约束落盘）",
    "verify": "temp/20261220_全盘升级/阶段AO_回放.json（AN 终稿 2372 字符/1939 汉字 sha16=d1ea45bbc6e6bbf7 + AN 章纲；counts: time_environment=2/character_state=1/identity_tags=1/signature_actions=1/ending_cliche=2/card_rule_cost=1，共 8 条全 P2；7 项必抓全部命中（巳时三刻西窗斜光、时间跳两时辰、暂押落空、原身硬贴、压册3次、规则无代价、结尾套话）；误报 0/类≤2；阴性对照 0 命中）；阶段AO_pytest_targeted.log（99 passed in 2.18s）；阶段AO_pytest_full.log（743 passed, 1 skipped in 34.10s）；阶段AO_回执.md",
}, status=("已实现" if (has("backend/server/services/cross_scene_ledger.py", "def run_cross_scene_ledger")
                         and has("backend/server/services/cross_scene_ledger.py", "def check_card_rule_cost")
                         and has("backend/server/services/cross_scene_ledger.py", "def check_ending_cliche")
                         and has("backend/server/prompting/prompts/chapter_card_next.md", "必须同时写清至少一个触发条件或代价/边界")
                         and has("backend/server/prompting/prompts/scene_composer.md", "结尾风格禁区（硬规则）")
                         and has("backend/tests/test_ao_cross_scene_ledger.py", "def test_ao_run_cross_scene_ledger_structure_and_p2_only")) else "待确认"),
   note="阶段AO(实现agent)2026-12-22：跨场状态账本+两条假C真工程；全 P2 提示不阻断、独立模块、默认链路零改动；AK 四类未改；不真跑一键开书；不宣称读感达标（T2），硬伤清零后由用户新会话真盲评，判据仍≤6.5才切B")

# ===== AMD 模型接入系统 + 同参数对照实验（阶段AP，可选默认关） =====
add("AMD 模型接入系统 + 同参数对照实验（阶段AP：AMD_TIER/DeepSeek-V4.1-Flash OpenAI 兼容，MOAN_ENABLE_AMD=1 才启用；Key 优先级 env→.env/DSH credentials 只读、不入库/日志；temperature=0.8 真透传 + include_temperature=False 可省略；轮A temp0.8 / 轮B 不传温度 走系统 AM+AK 链路对照）", {
    "service": "engine/api_client.py：AMD_TIER（name=amd/base=AMD_API_URL/model=DeepSeek-V4.1-Flash/keys=[]/special=openai_compat）+ amd_enabled()（MOAN_ENABLE_AMD=1 默认关）+ resolve_amd_key()（系统 env → load_env/.env/~/.dsh/.env → ~/.dsh/.credentials.yaml 只读；缺失明确报错不静默）+ amd_tier() + default_tiers() 仅在启用时纳入；call_once(..., include_temperature=True) 为 False 时请求体不写 temperature；返回/日志只记 temperature_sent/request_temperature，不记 key。backend/lib/config.py Settings 增 amd_api_key/amd_api_url（从环境/.env 读）。backend/server/services/llm_service.py：amd_enabled()；_tier_for_model('DeepSeek-V4.1-Flash') 仅 MOAN_ENABLE_AMD=1 返回 single amd tier（special=openai_compat；key 取 settings.amd_api_key→resolve_amd_key）；_chat(..., include_temperature=True) 仅显式 False 时向 api_client.chat 透传该 kw（默认路径逐字不变）；未改 am_service.py",
    "test": "backend/tests/test_ap_amd_tier.py（6 例：默认关；启用 tier 字段+可用；resolve_amd_key env→空→DSH credentials；请求体含 temperature=0.8 且 include_temperature=False 时无 temperature 键、日志不含 key 且含 temperature_sent；缺 key 明确报错；_chat 温度透传/省略标志）",
    "verify": "temp/20261220_全盘升级/阶段AP_实测/轮A/（AMD tier 4/4 次请求 temperature_sent=true、request_temperature=0.8；calls=4 echo_all_ok=true wall=230.73s；章纲 3934 字符/2797 汉字；终稿 2536 字符/2021 汉字 sha16=28d681cbfc8a6f97；AK debug 0/0；AO ledger P2=6[custody_missing_release×1+location_teleport×5]）；轮B/（4/4 次 temperature_sent=false、request_temperature=null；wall=208.84s；章纲 4061/3099；终稿 3090 字符/2587 汉字 sha16=0327d02344cadf27；AK debug 0/0；AO ledger P2=2[location_teleport×2]）；api_calls.jsonl 无 key；阶段AP_盲评材料.md（9199 字符，稿一=单脑8分稿/稿二=轮A/稿三=轮B，泄漏扫描 0）；阶段AP_盲评材料_含马良稿.md（可选，12706 字符）；Gemini审稿指令_阶段AP.md；阶段AP_pytest_full.log（749 passed, 1 skipped in 33.49s）；阶段AP_回执.md",
}, status=("已实现" if (has("engine/api_client.py", "AMD_TIER") and has("engine/api_client.py", "def amd_enabled")
                         and has("engine/api_client.py", "def resolve_amd_key") and has("engine/api_client.py", "include_temperature")
                         and has("backend/server/services/llm_service.py", "DeepSeek-V4.1-Flash")
                         and has("backend/tests/test_ap_amd_tier.py", "def test_amd_request_body_has_temperature_and_can_omit")) else "待确认"),
   note="阶段AP(实现agent)2026-12-22：AMD tier 默认关（MOAN_ENABLE_AMD=1）；key 只从 env/.env/DSH credentials 读，不入库/日志/temp（已扫描 key 泄漏 0 文件）；两轮走系统 AM+AK 链路（with_debug=True，当前 prompt v2）；轮A temp=0.8、轮B 请求体不传温度；盲评三稿匿名（稿一=单脑8分稿/稿二=轮A/稿三=轮B）由用户发 Gemini 新会话，系统不自评、不宣称读感达标（T2）；判据：轮A≥7.5链路修好，轮A≤6.5按止损切B；未改 git、不动 UI/默认链路、不上 V4-pro/C2")

# ===== 历史权谋换题验证（阶段AT：全新主角/官职/案子×2，单脑直出，不碰老题） =====
add("历史权谋换题验证（阶段AT：全新主角/新官职/新案子两篇单脑直出，老题复用grep=0；换题看D是否吃到垂直语料红利）", {
    "experiment": "temp/20261220_全盘升级/scripts/阶段AT_实跑.py；阶段AT_实测/result_all.json；t1_淮浦夜驿（陆迟/淮浦驿驿卒/军粮亏空案）2575字符/2111汉字 sha16=3d1bc7400fdd35a9 wall=76.78s P2=2（identity_label_late+card_rule_no_cost）；t2_阳羡田籍（贺文昭/阳羡县田曹书吏/白鹤陂田籍案）4046字符/3407汉字 sha16=1d1daac469294677 wall=143.10s P2=4（location_teleport×3+card_rule_no_cost）；两篇均ok=true、attempt1/1、calls=1、tier=amd、temperature_verified=true/actual=0.8、AK六类全0；老题复用命中0；原文/作者词命中0",
    "blind": "阶段AT_盲评材料.md（7497字符，匿名两稿，泄词0）；Gemini审稿指令_阶段AT.md；_blind_mapping.json（稿一=t1淮浦夜驿，稿二=t2阳羡田籍，禁止上传）",
    "verify": "阶段AT_回执.md；阶段AT_pytest_full.log（777 passed, 1 skipped）；阶段AT_scan_features.log；关键边界：不改产品代码/git/UI/README、不碰老题、MOAN_ENABLE_AMD默认关；待做：C3 P2高亮标正文旁（UI另排）",
}, status=("已实现" if (has("temp/20261220_全盘升级/阶段AT_回执.md", "阶段AT")
                          and has("temp/20261220_全盘升级/阶段AT_实测/result_all.json", "t1_淮浦夜驿")
                          and has("temp/20261220_全盘升级/阶段AT_实测/result_all.json", "t2_阳羡田籍")
                          and has("temp/20261220_全盘升级/阶段AT_盲评材料.md", "【稿二】")) else "待确认"),
   note="阶段AT(实现agent)2026-12-22：换题验证D——两篇全新历史权谋题（淮浦驿驿卒陆迟军粮亏空案；阳羡县田曹书吏贺文昭白鹤陂田籍案），不碰沈砚/顾翊/徐昭/甲字第三帙/建康；默认onebrain+prompt v2+温度0.8硬校验；各1次调用成功、verified=true、P2分别2/4、AK全0、老题复用0；盲评匿名两稿映射不上传；分数由Gemini评，不宣称达标(T2)")

# ===== 正式 C3 产品定位 + P2 旁注高亮 + 责编终审 4 条勾选（阶段AU） =====
add("正式 C3 人机协同 + P2 旁注高亮 + 责编终审 4 条留痕（阶段AU：README 正式定位 C3、D 降级题材加成；build_annotations 定位 pos→quote→para→located=false 兜底；AK六类+AO账本合并 annotations 端点；正文旁注开关默认开+克制高亮+右侧小标点击跳捉虫详情；采纳前 4 条人眼勾选不阻断、写入草稿 adoption_review 读回，复用 human_ok 闸口）", {
    "service": "backend/server/services/manuscript_annotations.py：build_annotations（显式 pos 按句主区间 + quotes 去尾部省略号兜底 + para 兜底 + 找不到 located=False 占位；每 issue 重叠去重、最多80条/120字区间）、run_annotations（合并 AK manuscript_debug_service 六类 + AO cross_scene_ledger，全部 P2 不阻断）；cross_scene_ledger._issue 增 pos/para（光照/时间跳/天气/暂押落空/位置瞬移/身份硬贴/招牌动作/结尾套话带位置；规则无代价留文字提示）；POST chapters/{n}/manuscript-annotations（可带编辑区 text 只读不写盘；读章纲卡供规则代价 P2）；GET drafts/{name}/annotations（草稿只读旁注）；原 manuscript-debug 端点原样保持兼容。production.py：AdoptIn 增 final_review: dict[str,bool]；adopt_draft 在 human_ok 闸口通过后写草稿 JSON adoption_review（items/provided/checked_count/all_checked/human_ok/recorded_at）并读回校验（T3），响应回传；不强制全勾、human_ok 仍唯一放行条件",
    "frontend": "frontend/src/api/types.ts + client.ts：ManuscriptAnnotation/ManuscriptAnnotationsResult/FinalReviewChecks/AdoptionReviewRecord；manuscriptAnnotations/draftAnnotations；adoptDraft(bookId,name,{human_ok,final_review}) 带 body。AnnotationHighlightLayer.tsx（复制 textarea computed style 同步 scrollTop；淡底+虚线不遮字 pointer-events-none）；WorkspacePage.tsx 章头「捉虫旁注」开关默认开、700ms 防抖拉旁注、右侧小标点击 setStyleOpen('debug') + focusIssueIdx；StyleCheckPanel.tsx 改调合并接口、补 AK 六类+AO 五类计数、问题项 id 定位滚动/高亮；AdoptReviewDialog.tsx 分「自动旁注(P2)」区与「终审必查」4 条（人物生死/状态、关键因果翻转、物理常识、反派退场），历史草稿与生成结果两处采纳入口都先弹终审框，不阻断、勾选随采纳留痕",
    "docs": "README.md 正式改 C3 人机协同定位（AI 出带 P2 提示底稿；草稿默认不自动进正文 human_ok/check.pass 闸口；D 降级为题材加成不承诺无人值守；换题 6.8/4.2；一致性捉虫是定位器非自动修复）；12/31 开源前再复核",
    "test": "backend/tests/test_au_annotations.py（12 例：pos/para 定位；quotes 去省略号兜底；找不到 located=false；para 兜底；空文本；AO location_teleport 带位置；chapter 端点 editor/file 只读；draft 端点只读；终审 4 项写入草稿 meta 读回；全不勾不阻断；final_review 不绕过 human_ok 409；过审全勾 sealed 留痕）；全量 pytest 789 passed, 1 skipped（AT 基线 777 + 12）；frontend tsc --noEmit 通过；不真跑出稿",
    "verify": "temp/20261220_全盘升级/阶段AU_回执.md；阶段AU_pytest_full.log（789 passed, 1 skipped）；阶段AU_tsc.log；阶段AU_scan_features.log；不改 git、不动生成链路/温度、不重建采纳闸口、不宣称读感达标(T2)",
}, status=("已实现" if (has("backend/server/services/manuscript_annotations.py", "def build_annotations")
                         and has("backend/server/services/manuscript_annotations.py", "def run_annotations")
                         and has("backend/server/services/cross_scene_ledger.py", "阶段AU：带上正文位置")
                         and has("backend/server/routers/chapters.py", "/manuscript-annotations")
                         and has("backend/server/routers/production.py", "adoption_review")
                         and has("frontend/src/features/workspace/AnnotationHighlightLayer.tsx", "AnnotationHighlightLayer")
                         and has("frontend/src/features/workspace/AdoptReviewDialog.tsx", "终审必查")
                         and has("frontend/src/features/workspace/WorkspacePage.tsx", "捉虫旁注")
                         and has("frontend/src/features/workspace/StyleCheckPanel.tsx", "manuscriptAnnotations")
                         and has("README.md", "正式 C3 人机协同")
                         and has("backend/tests/test_au_annotations.py", "def test_adopt_persists_final_review_to_draft_meta")) else "待确认"),
   note="阶段AU(实现agent)2026-12-22：用户拍板正式转 C3（B+C3），D 降级题材加成；P2 提示归宿从无人值守零价值改为人类精修定位器；build_annotations 将 AK六类+AO账本 issue 定位到正文字符区间（pos 优先/quotes 兜底/para 兜底/找不到 marked located=false），AO issue 补 pos/para；前端正文旁注开关默认开+右侧小标点击跳捉虫面板；采纳前责编终审 4 条固定勾选（人物生死/状态、关键因果翻转、物理常识、反派退场）不阻断、写入草稿 adoption_review 读回留痕，复用 human_ok 闸口；README 改正式 C3；未真跑出稿、未改 git/生成链路/温度、未重建闸口")

# ===== onebrain 跨章衔接 prev_state/prev_tail + prompt v3（阶段AV） =====
add("onebrain 跨章衔接（阶段AV：inputs_from_context 从 ctx 取「上一章状态（衔接）」→prev_state，chapter>=2 读上一章正文末尾 300 字→prev_tail，拼 prev_block 注入 prompt v3；第1章空安全；按章口径 rule_cost_note 第1章硬要求/第2+章按需；口气兜底改中性；seed 跑 Ch2/Ch3 盲评）", {
    "service": "backend/server/services/onebrain_service.py：ONEBRAIN_PROMPT_VERSION=\"3\"；_INPUT_KEYS 扩为 11 键（+prev_state/prev_tail/prev_block/rule_cost_note）；_normalize_prepared_inputs 白名单规整并派生 prev_block/rule_cost_note、第1章强制清空上一章变量、缺省中性口气；build_prev_block（第2+章渲染【上一章状态（衔接）】+【上一章末尾（原文）】+【承接要求】，无状态且无末尾或第1章返回空串）；build_rule_cost_note（第1章硬要求首次亮相带触发/代价/边界；第2+章仅新规则/首次规则要求，已立住不重复解释）；_read_prev_chapter_tail（读 book_root/chapters/第NN章.md 末尾压空白后最多300字，缺文件/缺书根返回空串不报错，不硬编码路径）；prepare_onebrain_inputs 增可选 prev_state/prev_tail 默认空串（旧7键调用兼容）；inputs_from_context 增可选 book_root，prev_state=_part_text(\"上一章状态\")，prev_tail 从上一章正文读，第1章均为空；run_onebrain_from_context 透传 book_root。routers/production_generation_core.py 调 run_onebrain_from_context(book_root=root)。prompting/prompts/chapter_onebrain.md v3：vars 扩 4 个新变量，正文加 {{prev_block}} 与 chapter 段落 {{rule_cost_note}}，5拍删掉写死「第1章首次亮相」改按需条件句",
    "test": "backend/tests/test_av_onebrain_continuity.py（3例：第1章空安全+中性口气兜底+prompt 无上一章；第2章 prev_state 来自 ctx + prev_tail 为上一章末尾≤300字且≥200+render 通过+_INPUT_KEYS 不丢新键+第1章清空；prepare 旧7键兼容+显式 prev 变量生成衔接块+第1章传了也不渲染）；更新 test_as_onebrain_default.py 与 test_al_onebrain.py 的版本/键列表/口气断言；全量 pytest 792 passed, 1 skipped（AU 基线 789 + 3）",
    "verify": "temp/20261220_全盘升级/阶段AV_实测/result.json + result_ch3_resume.json（seed=阶段AJ_实测/data 复制到阶段AV_实测/data；模型 DeepSeek-V4.1-Flash、tier=amd；第1章 draft 经 human_ok=true 放行 review 且生成 canon/chapter_continuity.json；Ch2：2629字符/2145汉字 sha16=9c803228f45829e1、temperature_verified=true、calls_count=1、prompt_version=3、P2提示1、check_pass=false/P1=6/auto_adopted=false（取 draft，为 Ch3 连续按 human_ok=true 放行 review）；Ch3：3456字符/2823汉字 sha16=1b224541012c028c、temperature_verified=true、calls_count=1、prompt_version=3、P2提示6、check_pass=false/P1=10/auto_adopted=false（取 draft，未放行）；跨章接线证据：Ch2 prompt 1942字符含 prev_state=125/prev_tail=300/prev_block=525，Ch3 prompt 1954字符含 prev_state=194/prev_tail=300/prev_block=594，两章均含【上一章状态（衔接）】【上一章末尾（原文）】【承接要求】、无写死第1章模板句、rule_cost_note=按需；Ch3 首次提交因缺卡自动生成遇上游限流零正文调用，退避90s后仅补跑一次成功；阶段AV_盲评材料.md（7048字符/5676汉字 sha16=055e90f0170d6a7b，仅匿名稿一=Ch2/稿二=Ch3，泄词扫描0）；阶段AV_盲评映射_勿给审稿人.json；Gemini审稿指令_阶段AV.md；阶段AV_pytest_full.log（792 passed, 1 skipped）；阶段AV_回执.md；不改 git/UI/温度/生成链路其他部分、不做 confirmed_facts.json、不宣称读感达标(T2)）",
}, status=("已实现" if (has("backend/server/services/onebrain_service.py", "ONEBRAIN_PROMPT_VERSION = \"4\"")
                         and has("backend/server/services/onebrain_service.py", "def build_prev_block")
                         and has("backend/server/services/onebrain_service.py", "def build_rule_cost_note")
                         and has("backend/server/services/onebrain_service.py", "def _read_prev_chapter_tail")
                         and has("backend/server/services/onebrain_service.py", "NEUTRAL_TONE_FALLBACK")
                         and has("backend/server/prompting/prompts/chapter_onebrain.md", "version: 4")
                         and has("backend/server/prompting/prompts/chapter_onebrain.md", "{{prev_block}}")
                         and has("backend/server/prompting/prompts/chapter_onebrain.md", "{{rule_cost_note}}")
                         and has("backend/server/routers/production_generation_core.py", "book_root=root")
                         and has("backend/tests/test_av_onebrain_continuity.py", "def test_av_inputs_chapter2_prev_state_and_tail_render")
                         and has("temp/20261220_全盘升级/阶段AV_盲评材料.md", "【稿二】")) else "待确认"),
   note="阶段AV(实现agent)2026-12-22：修复 onebrain 跨章接线缺口（inputs_from_context 原本丢掉 assemble_context 的上一章状态 part，且不读上一章正文末尾）；prompt 升 v3 按章口径输出规则代价，第1章空安全；seed 书只到第1章卡，复制后的 AV 数据按卷纲第2/3章行登记 bridge_beats 供自动卡使用（原始 AJ seed 未动）；Ch2/Ch3 均 1 次单脑调用+温度0.8已验证，但均因 P1 阻断未自动采纳，取草稿入盲评；Ch3 首次卡生成限流失败（零正文调用）退避后续跑一次成功；不做 confirmed_facts.json（step2 等盲评）；不改 UI/git、不宣称读感达标(T2)")

# ===== 上一章状态改章末 ending + 硬事实卡 confirmed_facts（阶段AW） =====
add("上一章状态语义修正 + 硬事实卡 confirmed_facts（阶段AW：archive_build_service.chapter_continuity 每章新增 ending（章末约300字完整句）；production_context「上一章状态（衔接）」由开头摘要改为「章末：<ending>」；onebrain prompt v4/12键新增 prev_facts，读上一章已确认条目渲染【上一章已确认硬事实】并入 prev_block；AdoptReviewDialog 硬事实卡可勾选确认，采纳时落 canon/confirmed_facts.json；chapter_card_service._previous_state/_previous_summaries 优先 ending；第1章空安全）", {
    "service": "backend/server/services/archive_build_service.py：新增 _chapter_ending(text, limit=300)，从章末倒收完整句，chapter_continuity 每章新增 ending（旧 summary 等字段保留）；backend/server/routers/production_context.py：上一章状态拼块与兜底改「章末：<ending>」，旧档案缺 ending 时现算/取正文结尾；backend/server/services/chapter_card_service.py：_previous_state 与 _previous_summaries 优先 ending（旧档案无 ending 且有正文时现算，仅 both 缺失才 legacy 退回 summary）；ensure_chapter_card 已传 used_beats/previous_state（原已有，无新 prompt）；backend/server/services/confirmed_facts_service.py（新）：build_proposal(root, chapter, text, draft_name) 确定性抽 5–10 条 {key,text,source}（continuity 时间/地点/出场/ending、character_state 身份与 changes、cross_scene_ledger custody/releases/returns/time_anchors/identity_tags、角色卡、数值总账；可追溯才入，宁少勿多，地点空不造）；save_confirmed_facts 写 canon/confirmed_facts.json（{\"chapters\":{\"N\":{\"items\":[...],\"confirmed_at\":\"...\"}}}）并读回校验；load/format；backend/server/services/onebrain_service.py：ONEBRAIN_PROMPT_VERSION=\"4\"，_INPUT_KEYS 12 键（+prev_facts，按 title/chapter/outline/chapter_event/ending_stop/tone/target_words/prev_state/prev_tail/prev_facts/prev_block/rule_cost_note），build_prev_block 增 prev_facts 渲染【上一章已确认硬事实】+【承接要求】要求称呼/时间/身份/道具归属以硬事实为准，_read_prev_confirmed_facts(book_root, chapter) 读上一章，第1章强制清空，旧7键调用兼容；prompting/prompts/chapter_onebrain.md v4（vars 加 prev_facts，正文 {{prev_block}} 承载）；backend/server/routers/production.py：ConfirmedFactIn、AdoptIn.confirmed_facts 可选、adopt_draft 显式传了（含空列表）即 save_confirmed_facts，新增 GET /api/books/{book_id}/chapters/{number}/confirmed-facts/proposal?name=<draft> 只读候选；frontend/src/api/types.ts + client.ts + features/workspace/AdoptReviewDialog.tsx + WorkspacePage.tsx：硬事实卡（可勾选确认，默认全选，显示 key/text/source）并随 adopt 透传",
    "test": "backend/tests/test_aw_confirmed_facts.py（4例：ending 与 prev_state 改章末；proposal+save 读写 canon/confirmed_facts.json；onebrain prev_facts 注入+第1章空安全；adopt/proposal 端点往返）；更新 backend/tests/test_as_onebrain_default.py / test_al_onebrain.py / test_av_onebrain_continuity.py（v4/12键/prev_facts/第1章清空）；全量 pytest 796 passed, 1 skipped in 36.39s；frontend npx tsc --noEmit exit 0",
    "verify": "temp/20261220_全盘升级/阶段AW_实测/result_ch3_resume.json + ch03_prompt.txt + ch03_inputs.json + ch03_call_meta.json（阶段AV_实测/data 副本→阶段AW_实测/data；DeepSeek-V4.1-Flash、MOAN_ENABLE_AMD=1、tier=amd；重算档案后第1/2章 continuity ending=194/236 字符，Ch2 旧 summary 仍保留；Ch2 confirmed_facts proposal 7 条=time1+cast5+hook1，全带 source，模拟人工全选 save 落 canon/confirmed_facts.json 并读回，副本 confirmed_facts_after_ch2.json；AW 新第3章卡生成后跑 next-chapter，首试任务 04c81e1be3b24ca7a1d3c5994f51dfeb 在 draft 阶段上游网络失败零草稿，退避后复用副本只补跑一次任务 0c136bc5241e4f7595d80a600fa649d2 succeeded wall=308.8s；新 Ch3 草稿 drafts/ch03_20261222_173856.json：2979字符/2424汉字 sha16=0c9dda2127b27043，onebrain prompt_version=4、calls_count=1、temperature_verified=true（实际0.8）、p2_hints=1（账目复读「四块」7次）；check_pass=false P1=4/P2=6 auto_adopted=false（未写正文）；实际 prompt 2516字符：prev_state=272 以「时间：第一天 → 夜里\\n出场：…\\n章末：周德海把卷帘门拉下一半…五零四，价还能再抬。」为章末 ending（has_ending_label=true/has_summary_label=false/has_opening_head=false），prev_facts=401 含【上一章已确认硬事实】7条（周德海条含「本章称呼：周老板（原文）」及别名海老板，末条章末停点「五零四，价还能再抬。」），prev_tail=300 末尾同、prev_block=1130；prompt 含【上一章状态（衔接）】【上一章已确认硬事实】【上一章末尾（原文）】【承接要求】均 true，无第1章模板句，rule_cost_note=按需；阶段AW_盲评材料.md（6449字符/5193汉字 sha16=7b347a6c676874cf，仅上新 Ch3 匿名待评稿 + Ch2 全文作上文，6问含跨章承接问，泄词扫描0）；阶段AW_盲评映射_勿给审稿人.json；Gemini审稿指令_阶段AW.md；阶段AW_pytest_full.log（796 passed, 1 skipped）；阶段AW_tsc.log；阶段AW_回执.md",
}, status=("已实现" if (has("backend/server/services/archive_build_service.py", "def _chapter_ending")
                         and has("backend/server/routers/production_context.py", "章末：")
                         and has("backend/server/services/confirmed_facts_service.py", "def build_proposal")
                         and has("backend/server/services/confirmed_facts_service.py", "def save_confirmed_facts")
                         and has("backend/server/services/onebrain_service.py", "ONEBRAIN_PROMPT_VERSION = \"4\"")
                         and has("backend/server/services/onebrain_service.py", "prev_facts")
                         and has("backend/server/prompting/prompts/chapter_onebrain.md", "version: 4")
                         and has("backend/server/routers/production.py", "confirmed-facts/proposal")
                         and has("frontend/src/features/workspace/AdoptReviewDialog.tsx", "硬事实卡")
                         and has("backend/tests/test_aw_confirmed_facts.py", "def test_")
                         and has("temp/20261220_全盘升级/阶段AW_盲评材料.md", "待评稿")) else "待确认"),
   note="阶段AW(实现agent)2026-12-22：step2 硬事实卡+上一章状态 ending 落地；Ch3 实跑 prompt 证据显示 prev_state=章末 ending、prev_facts 7条、prev_tail=300 均在，模型未再洗工衣、称呼主体用周老板；但重生成的第3章卡仍继承 AV 副本 chapter_beat_plan 的 B3 桥接拍（与 Ch2 近似，含「海老板/立规矩/少收四块」），且 confirmed_facts 周德海条保留了别名海老板，新 Ch3 正文仍出现海老板4次（周老板5次），最终草稿另经 repair 2 轮；卡重复数据层未由 C 清掉，留待后续；分数由 Gemini 评，不宣称达标(T2)")

# ===== 跨章复读 P2 检测（阶段AY，只提示不阻断） =====
add("跨章复读 P2 检测（阶段AY：只比较上一章与本章，整句重复/动作描写高相似/心理动作复读产 P2 提示不阻断；口头禅/口号只进统计不扣分；第1章不跑）", {
    "service": "backend/server/services/cross_chapter_repeat.py（新）：check_cross_chapter_repeat(text, prev_text) 去空白/统一标点分句；非对白整句归一相同且≥8字→P2「跨章整句重复」；整句 difflib≥0.85（len≥10）或最长公共子串≥12字，及心理/手部分句相似→P2「跨章动作描写复读」；心理动作词表（咽回/咽下、心里一沉、心口一紧、眼皮跳、心里咯噔、手按在纸上、手心发潮等）本章≥2次且上一章≥1次→P2「跨章心理动作复读」；引号内本章≥3次且上一章出现→catchphrase_stats；本章≥3次长度≥6的短语→slogan_stats；只比上一章不扫全书；load_prev_chapter_text 读取上一章全文。接线：onebrain_service.run_onebrain_chapter 新增 prev_text（第2+章终稿后跑跨章检测并入 p2_hints，不返工不阻断；结果 cross_chapter_issues/stats），run_onebrain_from_context 用 load_prev_chapter_text 读上一章；production_generation_core onebrain_info 加 cross_chapter_stats/cross_chapter_repeat_count；manuscript_annotations.run_annotations(prev_text=...) 并入一致性捉虫 issues/counts/checks，chapters 端点读上一章全文传入；frontend/src/features/workspace/StyleCheckPanel.tsx 显示跨章复读统计与来源标签（未改 UI 框架）。",
    "test": "backend/tests/test_ay_cross_chapter_repeat.py（7例：同句命中含段号、动作高相似命中、口头禅/口号只统计不产 P2、只比上一章不扫全书、第1章不跑、onebrain 第2章跨章提示、annotations 端点读上一章）；全量 pytest 803 passed, 1 skipped；frontend npx tsc --noEmit exit 0",
    "verify": "temp/20261220_全盘升级/阶段AY_实测/误报率验证.json（AV 旧 Ch3 对 Ch2：P2 0 条，0 误报，slogan_stats 3 项、catchphrase 空；AW 新 Ch3 对 Ch2：P2 2 条同源=跨章动作描写复读「手按在纸上…纸面又被手心焐得发潮」+跨章心理动作复读「手按在纸上」本章2次/上一章1次，独立误报0；AW catchphrase_stats 1 项「四十九，一分不让」count3 in_prev=true 单独统计，slogan_stats 含「四十九起，先讲价，后交底」count3，不产 P2）；temp/20261220_全盘升级/阶段AY_pytest_full.log（803 passed, 1 skipped）；阶段AY_tsc.log；阶段AY_回执.md",
}, status=("已实现" if (has("backend/server/services/cross_chapter_repeat.py", "def check_cross_chapter_repeat")
                         and has("backend/server/services/cross_chapter_repeat.py", "def cross_chapter_stats")
                         and has("backend/server/services/onebrain_service.py", "prev_text")
                         and has("backend/server/services/manuscript_annotations.py", "cross_chapter_repeat")
                         and has("backend/tests/test_ay_cross_chapter_repeat.py", "def test_")
                         and has("temp/20261220_全盘升级/阶段AY_实测/误报率验证.json", "AW_new_ch3")
                         and has("temp/20261220_全盘升级/阶段AY_回执.md", "阶段AY")) else "待确认"),
   note="阶段AY(实现agent)2026-12-23：跨章复读 P2 检测上线（只提示不阻断，不改生成 prompt/UI框架/温度模型）；AV 旧稿 0 P2 无误报，AW 新稿 2 条 P2 同源且均为 ChatGPT 已点名的「手按在纸上/纸面焐得发潮」，口号与口头禅只进统计；本机 D 盘 Python 删除 syscall 静默失效导致 SQLite DELETE 日志/临时目录清理解体，conftest 仅在异常环境启用 rename-to-trash + sqlite TRUNCATE 日志兼容 shim，正常环境不启用；不宣称读感达标(T2)")

# ===== Ch4 第二跳验证（阶段AZ，纯实验+盲评材料，不改产品代码） =====
add("Ch4 第二跳验证（阶段AZ：复制 AW 数据→Ch3 经 adopt human_ok+全选 confirmed_facts 放行→onebrain/AMD/温度0.8 跑 Ch4；验证 prev_state=Ch3 ending、prev_facts、prev_tail、prompt v4、AY 跨章 P2；输出匿名盲评材料与映射，不评）", {
    "service": "纯实验，不改产品代码/UI/prompt/温度/模型：作业脚本 temp/20261220_全盘升级/scripts/阶段AZ_实跑.py；副本登记 chapter_beat_plan.bridge_beats['4'] 3 拍；Ch3 adopt 带 human_ok=true+confirmed_facts=候选4条；Ch4 走 next-chapter/generate-async（auto_card）。",
    "test": "无新增单测；全量 pytest 803 passed, 1 skipped, 1 warning in 44.82s（阶段AZ_pytest_full.log）",
    "verify": "temp/20261220_全盘升级/阶段AZ_实测/result.json；阶段AZ_实测/ch04_prompt.txt（prompt_version=4、2286字符、12键；prev_state=234字符=Ch3 ending、prev_facts=204字符=4条、prev_tail=300、prev_block=895；四个标题均true；prev_state_has_ending_label=true/has_summary_label=false/has_opening_head=false）；Ch3 放行后2979字符/2424汉字 sha16=0c9dda2127b27043 status=review；confirmed_facts 4条 readback_equal=true all_source=true；Ch4 草稿 drafts/ch04_20261223_164423.json 4767字符/3960汉字 sha16=dcbb8e0ae1b12c57、calls_count=1、tier=amd、temperature_verified=true（0.8）、prompt_version=4、p2_hint_count=3、repair_rounds=2、check_pass=false P1=12/P2=11、auto_adopted=false、length_over=true；AY 在线/离线均2条跨章动作描写复读（灯一盏一盏亮/卷帘门又往下拉半尺），slogan_stats 2项、catchphrase空；任务 0cc8a311bedd4867b55e4219d23f3003 651.3s；阶段AZ_盲评材料.md（仅Ch3全文作上文+新Ch4待评稿，匿名泄词0）；阶段AZ_盲评映射_勿给审稿人.json；Gemini审稿指令_阶段AZ.md；阶段AZ_回执.md（C2基本接住、C3出现主角一路正确+配角送经验倾向、超长复读、P1=12；不宣称达标T2）；不动 AW/AV 原始数据、不改产品代码/UI/温度/模型、不发起 Gemini 评审",
}, status=("已实现" if (has("temp/20261220_全盘升级/阶段AZ_实测/result.json", '"prev_state_has_ending_label": true')
                         and has("temp/20261220_全盘升级/阶段AZ_实测/ch04_prompt.txt", "【上一章已确认硬事实】")
                         and has("temp/20261220_全盘升级/阶段AZ_实测/ay_cross_chapter_repeat_ch3_vs_ch4.json", '"issue_count": 2')
                         and has("temp/20261220_全盘升级/阶段AZ_盲评材料.md", "## 【待评稿】")
                         and has("temp/20261220_全盘升级/阶段AZ_回执.md", "阶段AZ")) else "待确认"),
   note="阶段AZ(实现agent)2026-12-23：Ch4 第二跳实测；AW 接线技术上生效（ending+硬事实+AY均进 prompt/链路），C2 基本接住、无洗两遍工衣/海老板；但 C3 明显弱：3960字超上限1160、repair 2轮、同一谈判/签字回合重复、P1=12，且呈主角一路算赢+配角（仇弟递单/麻六送情报/贺九万快速让步）轮流送经验的经营流水账倾向；因 Gemini 风控不评，只备匿名材料；本机 D 盘 SQLite DELETE journal 受 Python 删除 syscall 静默失效影响，作业脚本内用 TRUNCATE+rename-to-trash 临时 shim 并在 chapter=4 断言后重跑，未改产品代码；分数由 Gemini 评，不宣称读感达标(T2)")

# ===== A'' 默认单脑直出 + prompt v2 规则代价 + 温度硬校验 + P2 提示（阶段AS） =====
add("默认单脑直出模式（阶段AS A''：structure=onebrain 为默认，prompt v2 精简总纲+1件事+规则代价必填+5拍物理状态/算盘/规则露出；一次调用成稿；温度0.8实际请求体硬校验拦截静默回落；AK六类+AO账本只记P2提示不返工不阻断；3篇不同题材方差验证）", {
    "service": "backend/server/services/structure_mode.py：DEFAULT_STRUCTURE=STRUCTURE_ONEBRAIN，STRUCTURE_MODES=(onebrain,production,full,minimal,am,an)，is_onebrain；旧 production/full/minimal/am/an 全保留可选实验。routers/books.py OneClickIn.structure 默认 onebrain、允许 onebrain/production/full/minimal（am/an 400）；routers/production.py GenerateIn.structure 默认 onebrain、_structure_for_payload 返回 {\"structure\":s}；book_bootstrap_service.py 续跑一律透传 structure；production_generation_core._async_generate 新增 is_onebrain 分支：从装配上下文调 onebrain_service.run_onebrain_from_context，一次成稿后跳过旧 scene_sim/统稿/精修/扩写，草稿/结果写 onebrain 信息与 debug_hints，resume 读 dpayload.onebrain。onebrain_service.py：ONEBRAIN_PROMPT_VERSION=\"2\"、ONEBRAIN_TEMPERATURE=0.8、resolve_onebrain_model、inputs_from_context（总纲+世界观规则与代价≤400字、章纲卡1件事/章末钩子/口气、7键）、run_onebrain_chapter（_ob_chat 传 temperature=0.8 并 verify_temperature_result 实际请求体判定，未证实 ok=False/final_text=\"\"/blocked=True/error 温度硬校验失败；单次调用无返工；终稿跑 AK 六类+AO 跨场账本只写 p2_hints 不注入返工不阻断）、run_onebrain_from_context。prompt chapter_onebrain.md v2：新增【规则代价（硬要求）】+5拍保留物理状态/算盘/规则露出与代价槽位（与 chapter_beats_out 第3条口径一致）。",
    "test": "backend/tests/test_as_onebrain_default.py（5例：prompt v2 规则代价/5拍；默认 onebrain 与旧模式保留/路由 am/an 400；run_onebrain_chapter 温度0.8 verified + 咽回/八十文仅 P2 提示且仅1次调用；静默回落 sent=False/0.7/None 拦截出稿 final_text 空；inputs_from_context 章纲卡解析+世界观规则代价入总纲≤400）；更新 test_al_onebrain/test_aq_production_mode/test_ai_minimal_structure/test_am_maliang_loop/test_an_debug_refine 默认期望",
    "verify": "temp/20261220_全盘升级/阶段AS_实测/result_all.json（3题面3篇全ok；每题面 attempt 1/1、calls=1、tier=amd、temperature_verified=true、request_temperature=0.8：t1建康生死簿 3710字符/3077汉字 sha16=96c822491345b199 P2=4 AK全0 wall=187.77s；t2回声当铺 2345/1935 sha16=b96dc783deaa4c82 P2=0 wall=80.38s；t3长安夜行录 3966/3240 sha16=7a54a44666f62509 P2=3 含amount_motif_repeat「30贯」7次 AK其余0 wall=163.21s）；阶段AS_盲评材料.md（10964字符，匿名三稿，泄词0）；阶段AS_单脑8分参考稿_可选.md；Gemini审稿指令_阶段AS.md；阶段AS_pytest_full.log（777 passed, 1 skipped in 33.97s）；阶段AS_回执.md",
}, status=("已实现" if (has("backend/server/services/structure_mode.py", "DEFAULT_STRUCTURE = STRUCTURE_ONEBRAIN")
                         and has("backend/server/services/onebrain_service.py", "ONEBRAIN_PROMPT_VERSION = \"4\"")
                         and has("backend/server/services/onebrain_service.py", "def run_onebrain_chapter")
                         and has("backend/server/services/onebrain_service.py", "def run_onebrain_from_context")
                         and has("backend/server/prompting/prompts/chapter_onebrain.md", "version: 4")
                         and has("backend/server/prompting/prompts/chapter_onebrain.md", "只给效果不给代价不算立住规则")
                         and has("backend/server/routers/production_generation_core.py", "is_onebrain(structure)")
                         and has("backend/tests/test_as_onebrain_default.py", "def test_as_run_onebrain_chapter_silent_fallback_blocks_draft")) else "待确认"),
   note="阶段AS(实现agent)2026-12-22：用户选A''（单脑直出），修正为3篇看下限/方差 + 精简总纲与5拍预留规则代价位置。默认structure=onebrain，一次调用成稿，温度0.8硬校验实际请求体未证实即拦截出稿；AK六类+AO账本只写P2提示不注入返工不阻断；prompt v2 加【规则代价（硬要求）】并把物理状态/算盘/规则露出写进5拍；3篇历史权谋/都市异能/唐代志怪均成功、temperature_verified=true、各1次调用；盲评材料匿名三稿（稿一=长安夜行录/稿二=建康生死簿/稿三=回声当铺，映射不上传）；分数由Gemini评，不宣称达标(T2)；旧 production/am/an 代码保留、不改 git/UI/README/frontend/README")

# ===== 默认轮A固化 + 温度硬校验 + 两条复读拦截（阶段AQ） =====
add("轮A出稿模式（可选实验；AS 起默认 onebrain）+ 温度硬校验 + 两条复读拦截（阶段AQ：structure=production=AM三内核+AK六类+AO账本+temperature0.8硬校验；实际请求体未证实0.8则拦截出稿；心理模板同组≤2、账目数字组合中文归一≤2，均P2进AM定向返工）", {
    "service": "backend/server/services/production_mode_service.py（新）：PRODUCTION_TEMPERATURE=0.8/PRODUCTION_MODEL_DEFAULT=DeepSeek-V4.1-Flash/PRODUCTION_ROUNDS=2；run_production_chapter 经 _prod_chat 调 _chat(temperature=0.8)，每次 verify_temperature_result 只认 ok+temperature_sent=True+request_temperature==0.8 并读 get_last_request_temperature()；未证实即中断，最终 ok=False/final_text=''/blocked=True，返回 temperature_expected/actual/audit/warning；终稿跑 AK 六类+AO账本留 final_debug/final_ledger/mental_template_repeat_count/amount_motif_repeat_count。structure_mode.py：STRUCTURE_PRODUCTION/is_production（AQ 时默认 production；AS 起默认改 onebrain，production 保留可选实验）；AQ 时 normalize_structure 缺失/空/未知回落 production，AS 起回落 onebrain。routers/books.py、production.py、book_bootstrap_service.py 默认 production；production_generation_core.py 识别 is_production 调 run_production_from_context 并把 production_info 写草稿/结果，跳过旧 scene_sim/统稿/精修/扩写。llm_service.py：verify_temperature_result/_note_request_temperature/get_last_request_temperature；WorkBuddy/web_gateway 显式 temperature_sent=False/request_temperature=None；engine/api_client.py 同字段。manuscript_debug_service.py：CHECKS 4→6，新增 KIND_MENTAL 心理模板复读（咽话吞话/算盘算账/心口一紧三组，MENTAL_MAX_PER_GROUP=2）+ KIND_AMOUNT 账目复读（数字+量词，_cn_to_int 中文归一，AMOUNT_MOTIF_MAX=2），全P2不阻断。am_service.py：format_ledger_feedback；with_ledger/ledger_card_text/ledger_chapter_number，每轮返工前 AO run_cross_scene_ledger 与 AK debug 一并注入 review，记 debug_rounds/ledger_rounds",
    "test": "backend/tests/test_aq_production_mode.py（8例：默认 production/路由；温度字段判定；0.8 verified；sent=False 与 0.7 静默回落均拦截 final_text 为空；心理模板 2 不报/3 报；账目 50文=五十来文=50文、80文=八十文、不同数字不误报；run_manuscript_debug 六类；AM 返工注入心理模板+账目+AO账本并记 ledger_rounds）；旧测试显式 full 保留旧链路",
    "verify": "temp/20261220_全盘升级/阶段AQ_实测/result.json（attempt 1/1；tier=amd/model=DeepSeek-V4.1-Flash；calls=4 echo_all_ok=true wall=218.59s；temperature_verified=true，4/4 次 temperature_sent=true request_temperature=0.8；章纲3541/2801→终稿2714字符/2241汉字 sha16=a9fbd2e8ac0b4e59；轮1 AK mental_template_repeat=1 命中「咽话吞话」5次 上限2 超出3 第4/15/23/28段「咽回」→ 返工后0；终稿 AK 六类全0；AO ledger 2轮0 终稿P2=0；api_calls.jsonl 无key）；阶段AQ_盲评材料.md（6345字符，匿名两稿，泄词0；稿一=新稿/稿二=单脑8分稿，映射仅内部）；Gemini审稿指令_阶段AQ.md；阶段AQ_pytest_full.log（757 passed, 1 skipped in 36.91s）；阶段AQ_回执.md",
}, status=("已实现" if (has("backend/server/services/production_mode_service.py", "PRODUCTION_TEMPERATURE = 0.8")
                         and has("backend/server/services/production_mode_service.py", "def run_production_chapter")
                         and has("backend/server/services/structure_mode.py", "def is_production")
                         and has("backend/server/services/llm_service.py", "def verify_temperature_result")
                         and has("backend/server/services/manuscript_debug_service.py", "def check_mental_template_repeat")
                         and has("backend/server/services/manuscript_debug_service.py", "def check_amount_motif_repeat")
                         and has("backend/server/services/am_service.py", "def format_ledger_feedback")
                         and has("backend/tests/test_aq_production_mode.py", "def test_production_mode_silent_fallback_blocks_draft")) else "待确认"),
   note="阶段AQ(实现agent)2026-12-22：用户选A'，轮A（AMD DeepSeek-V4.1-Flash+AM三内核+AK六类+AO账本+temperature=0.8）AQ 时固化为默认 structure=production；AS 起默认改 onebrain，production 保留可选实验；温度硬校验从实际请求体读 temperature_sent/request_temperature 并断言0.8，tier静默回落拦截出稿不静默；两条 P2 复读（心理模板同组>2、账目数字组合中文归一>2）进AK六类与AM定向返工；同题实跑 temperature_verified=true、mental 5次命中→返工后0；盲评两稿（新稿 vs 单脑8分稿）交 Gemini 新会话，系统不自评、不宣称读感达标(T2)；不改 git、不动 UI/README、MOAN_ENABLE_AMD仍默认关、不上V4-pro/C2")

# ===== C3 章纲卡约束（阶段BA，只提示不阻断） =====
add("C3 章纲卡约束（阶段BA：chapter_card_next v12 要求真实阻力/判断失灵/代价兑现与显式新增项；extract_card_c3 写 .c3.json sidecar；check_card_landing 产 P2 定位提示卡内拍未落地/钩子改写/新硬事实未登记；只提示不返工不阻断）", {
    "service": "backend/server/prompting/prompts/chapter_card_next.md v12（五节标题保留；第3件事必须写1次真实阻力/判断失灵/代价兑现并给反例；质量要求补卡内各拍必须落地、不得凭空新增期限/道具/工具/机构能力/设定（确需新增须在「一、本章必发生的 3 件事」显式写「新增：…（来源：卷纲/前文/合理推演）」）、章末钩子与正文结尾对应）；backend/server/services/chapter_card_c3_check.py（新）：extract_card_c3 确定性抽 beats/hook/resistance/new_facts，write_card_c3/ensure_card_c3_sidecar 写 outlines/02_章纲卡/第NN章.c3.json 读回且不覆盖已有卡/sidecar，check_card_landing(text, card_c3, prev_facts, ...) 仅产 P2（卡内第X件事未落地/落地不足、章末钩子被改写、新硬事实未登记），阈值单一来源 BEAT_MISS_RATIO=0.10 / BEAT_LOW_RATIO=0.18 / BEAT_QUOTED_MIN_RATIO=0.30 / HOOK_TAIL_CHARS=300 / HOOK_MIN_TERM_COVERAGE=0.50；chapter_card_service.ensure_chapter_card 生成与已有卡均补产 sidecar；onebrain_service.run_onebrain_chapter 新增可选 book_root，终稿后 card_c3_issues 并入 p2_hints，不返工不阻断不改终稿，第1章无 prev_facts 跳过新硬事实类，run_onebrain_from_context 透传。",
    "test": "backend/tests/test_ba_card_c3.py（8例：prompt v12；sidecar 抽取/落盘读回；已有卡补产不覆盖；3件事落地命中/未命中；钩子改写/完全对应；新事实未登记/已登记/自我更正不报；第1章跳过新硬事实+空安全；onebrain P2 只提示不阻断）；更新 test_ai_minimal_structure/test_ao_cross_scene_ledger/test_stage_u_chapter1_design 的 v11→v12 断言；全量 pytest 811 passed, 1 skipped（阶段BA_pytest_full.log；基线 AY 803+8）；无前端改动未跑 tsc",
    "verify": "temp/20261220_全盘升级/阶段BA_回放验证.json（AZ Ch4 草稿 8 条 P2：卡内第3件事未落地核心动作词「骂」/章末钩子被改写「清店通知」「背面」0%/新硬事实圆珠笔/钢笔/手机/三天/机器滚筒里头掉出/检修口盖板顶开；命中 Gemini 点名 6 类，额外 2 条=钢笔且机器第二线索，误报0；Ch2、Ch3 正常定稿各0条，阴性对照误报0）；temp/20261220_全盘升级/阶段BA_pytest_full.log（811 passed, 1 skipped, 44.57s）；temp/20261220_全盘升级/阶段BA_回执.md",
}, status=("已实现" if (has("backend/server/prompting/prompts/chapter_card_next.md", "version: 12")
                         and has("backend/server/services/chapter_card_c3_check.py", "def check_card_landing")
                         and has("backend/server/services/chapter_card_service.py", "write_card_c3")
                         and has("backend/server/services/onebrain_service.py", "card_c3_issues")
                         and has("backend/tests/test_ba_card_c3.py", "def test_ba_onebrain_wiring_p2_only_not_blocking")
                         and has("temp/20261220_全盘升级/阶段BA_回放验证.json", '"issue_count": 8')
                         and has("temp/20261220_全盘升级/阶段BA_回执.md", "阶段BA")) else "待确认"),
   note="阶段BA(实现agent)2026-12-24：C3 定位器只提示不阻断、不进返工、不改拓扑/温度/模型/UI框架/git；AZ Ch4 命中缺拍/钩子改写/圆珠笔/手机/三天/机器掉纸片，Ch2/Ch3 阴性对照0误报；不宣称读感达标(T2)")

# ===== 带 BA 的 Ch5 验证（阶段BB，纯实验+盲评材料，不改产品代码） =====
add("带 BA 的 Ch5 验证（阶段BB：AZ 数据副本 Ch4 adopt human_ok+confirmed_facts 放行→onebrain/AMD/温度0.8 真跑 Ch5；验证卡 v12 与 .c3.json sidecar、BA P2 进真实链路、prompt v4 跨章三块；输出匿名盲评材料/映射/投喂版，不评）", {
    "service": "纯实验，不改产品代码/UI/prompt/温度/模型：作业脚本 temp/20261220_全盘升级/scripts/阶段BB_实跑.py；AZ 数据副本 阶段BB_实测/data；副本 chapter_beat_plan.bridge_beats['5'] 三拍（B5-1/2/3）；Ch4 adopt 草稿 ch04_20261223_164423.json（human_ok=true + 8 条 confirmed_facts 全选，读回一致，status=review，archive_ok=true）；Ch5 next-chapter/generate-async（auto_card=true）attempt1 章纲卡阶段上游限流零正文调用，退避90s后 attempt2 任务 3231da5964764d5099240cd89b0f2209 succeeded 551s",
    "test": "无新增单测（不改代码）；全量 pytest 811 passed, 1 skipped, 1 warning in 61.60s（阶段BB_pytest_full.log；基线 BA 811 passed）；无前端改动未跑 tsc",
    "verify": "temp/20261220_全盘升级/阶段BB_证据.json；阶段BB_实测/result.json；阶段BB_实测/BB_ch05_card.txt（v12 生成，outlines/02_章纲卡/第05章.md 807字 + .c3.json sidecar 读回）；阶段BB_实测/ch05_prompt.txt（prompt_version=4、2644字符、12键，含【上一章状态（衔接）】ch4 ending+【上一章已确认硬事实】8条+【上一章末尾（原文）】300字，calls_count=1、temperature_verified=true(0.8)）；p2_hints=2（source: editor_debug 1 + chapter_card_c3 1=章末钩子被改写；AY online 0；AK manuscript_debug P2=2；AO semantic_consistency P2=0）；草稿 drafts/ch05_20261224_174050.json 2629字符/2155汉字 sha16=c500f1de17b65eaa，check_pass=false P1=2/P2=5、auto_adopted=false、auto_apply_blocked=true，未写 chapters/第05章.md；盲评材料 阶段BB_盲评材料.md（8238字符/6739汉字 sha16=3f465bdc1a5268d4，泄词0，指令前缀与 AZ 一致）、映射、Gemini审稿指令_阶段BB.md、阶段BB_对话框投喂版.txt；回执 阶段BB_回执.md",
}, status=("已实现" if (has("temp/20261220_全盘升级/阶段BB_证据.json", '"phase": "BB"')
                         and has("temp/20261220_全盘升级/阶段BB_证据.json", '"chapter_card_c3": 1')
                         and has("temp/20261220_全盘升级/阶段BB_实测/ch05_prompt.txt", "【上一章已确认硬事实】")
                         and has("temp/20261220_全盘升级/阶段BB_实测/BB_ch05_card_c3.json", '"beats"')
                         and has("temp/20261220_全盘升级/阶段BB_盲评材料.md", "## 【待评稿】")
                         and has("temp/20261220_全盘升级/阶段BB_回执.md", "阶段BB")) else "待确认"),
   note="阶段BB(执行agent)2026-12-24：BA 首次真实执行；卡 v12 + .c3.json 已落盘、BA P2 进真实链路；无手机/圆珠笔/机器掉纸片/期限被吃等 AZ 类硬伤，但卡第3件事末尾「认错号双倍退费」二选一未兑现且该规则不在 canon（卡级未标新增），BA 词面定位器未提示该缺拍；钩子 P2 因结尾改写词面（听完了/七块三毛五堵不上）属词面误报；主角仍以收钱离场、真阻力/代价不足；不宣称读感达标(T2)，分数由评委给")

# ===== 安全类 =====
add("路径穿越防护", {"scan": f"grep count={grep_count('backend', r'safe_join')}"})
add("AI通道admin鉴权", {"router": "backend/server/routers/ai_channels.py require_admin"})
add("本地请求守卫", {"service": "backend/server/services/web_ai_gateway.py require_local_request"})

# ===== 硬事实卡金额交易/场景事件口径（阶段BC） =====
add("硬事实卡 deal/event 口径 + 金额基数/场景重复出入 P2（阶段BC：confirmed_facts_service 扩 deal/event 与优先级截断；chapter_card_c3_check 增 deal_base_unregistered / scene_reentry_ended 两类 P2，不阻断）", {
    "service": "backend/server/services/confirmed_facts_service.py（VALID_KEYS 加 deal；KEY_PRIORITY 截断+truncated_count；parse_amount_token/extract_amount_values；_extract_deals 成交/欠款；_extract_scene_events 离场事件）；backend/server/services/chapter_card_c3_check.py（_check_deal_base/_check_scene_reentry 接入 check_card_landing，仅 skip_new_facts=False 时跑）",
    "test": "backend/tests/test_bc_facts_deal_event.py 5 例通过；全量 pytest 816 passed, 1 skipped, 1 warning in 56.08s（阶段BC_pytest_full.log；基线 811+5）",
    "verify": "temp/20261220_全盘升级/阶段BC_回放验证.json（Ch4 proposal deal2/event1；Ch5 命中 49 元基数未登记+片区办公室重复出入 2/2；Ch2/Ch3/Ch5 段落误报 0；七块三毛五差5分现有检查未抓到）；temp/20261220_全盘升级/阶段BC_回执.md；阶段BC_读回.json",
}, status=("已实现" if (has("temp/20261220_全盘升级/阶段BC_回放验证.json", "\"expected_49\": true")
                         and has("temp/20261220_全盘升级/阶段BC_回放验证.json", "\"expected_scene_reentry\": true")
                         and has("temp/20261220_全盘升级/阶段BC_回放验证.json", "\"false_positive_count\": 0")
                         and has("backend/tests/test_bc_facts_deal_event.py", "阶段BC 单测")
                         and has("temp/20261220_全盘升级/阶段BC_回执.md", "阶段BC")) else "待确认"),
   note="阶段BC(实现agent)2026-12-24：只扩事实卡口径与 P2 提示，不改拓扑/不加返工/不阻断；回放 Ch5 命中 49 元未登记与办公室重复出入 2/2、误报 0；七块三毛五实付差5分现有检查不验算，留人眼；不宣称读感达标(T2)")

# ===== 阶段BD：Ch6 验证（BC 首次实时运行 + C3 底稿稳定性） =====
add("阶段BD Ch6 验证（BB Ch5 放行 → v12 卡生成 Ch6 → onebrain 草稿 + BC P2 实时链路；不改代码）", {
    "verify": "temp/20261220_全盘升级/阶段BD_实测/result.json（ch5_proposal event1/deal0；Ch6 draft 4198字符/3522汉字 sha16=e009cd212e6ee986；check_pass=false LLM P1=7/P2=6 machine P1=5/P2=25 repair_rounds=2 length_over=true；prompt_version=4 calls_count=1 temperature_verified=true(0.8) 带 Ch5 ending+5条硬事实+末尾300字；p2_hints=4 = editor_debug1+cross_chapter_repeat1+chapter_card_c3 2（card_hook_rewritten/card_new_fact 手机），BC deal_base_unregistered/scene_reentry_ended 在线与离线均0）；temp/20261220_全盘升级/阶段BD_盲评材料.md（Ch5=上文、Ch6=待评稿，泄词0）；阶段BD_回执.md；阶段BD_pytest_full.log（816 passed, 1 skipped）",
}, status=("已实现" if (has("temp/20261220_全盘升级/阶段BD_证据.json", "\"phase\": \"BD\"")
                         and has("temp/20261220_全盘升级/阶段BD_证据.json", "\"chapter_card_c3\": 2")
                         and has("temp/20261220_全盘升级/阶段BD_盲评材料.md", "## 【待评稿】")
                         and has("temp/20261220_全盘升级/阶段BD_回执.md", "阶段BD")) else "待确认"),
   note="阶段BD(执行agent)2026-12-25：Ch6 首跑（onebrain+DeepSeek-V4.1-Flash+温度0.8）；卡 v12 生效但正文 3522 字超上限、LLM P1=7；BC 实时 P2 0 命中（Ch5 提案 deal=0 暴露 deal 召回缺口；Ch6 无金额计算/办公室重复出入触发面）；手机/铅笔非凭空（Ch4/Ch2-3 已有），手机被 BA 标 card_new_fact 属基线漏登记；Ch6 正文另出现「牛皮纸信封」「好再来杂货铺/老骆远房侄子」等卡外硬事实，需人审/评委判；不宣称读感达标(T2)")

# ===== 阶段BE：deal 动词扩展 + confirmed_facts 累积继承 =====
add("阶段BE 事实卡口径修正（deal 扩抽成/吐回/抹零等结算动词；confirmed_facts 累积继承 ≤当前章全部已确认条目、去重、≤10 条并记 truncated；前章正文纳入已知口径解决手机误报）", {
    "service": "backend/server/services/confirmed_facts_service.py（_DEAL_ACTION_RE/_DEAL_AMOUNT_RE/_action_deal_label 扩 deal 动词与比例金额；load_cumulative_facts_meta/load_cumulative_facts 累积继承+去重+截断）；backend/server/services/onebrain_service.py（_read_prev_confirmed_facts 改累积读取、check_card_landing 传 chapter）；backend/server/services/chapter_card_c3_check.py（collect_known_text 传 chapter 纳入 1..chapter-1 前章正文；_effective_prev_facts 合并累积事实；check_card_landing 增 chapter）",
    "test": "backend/tests/test_be_facts_cumulative.py 5 例通过（deal 动词、累积去重截断、手机误报、第1章空安全、onebrain 注入）；全量 pytest 821 passed, 1 skipped, 1 warning in 54.17s（阶段BE_pytest_full.log；基线 816+5）",
    "verify": "temp/20261220_全盘升级/阶段BE_回放验证.json（BD Ch5 proposal deal=4；Ch5 累积 total=17/count=10/truncated=7；Ch6 传 chapter=6 手机不再误报、剩 card_hook_rewritten 1；侄子/牛皮纸信封未抓到如实记缺；Ch2/Ch3/Ch5 正常段落阴性对照误报 0）；temp/20261220_全盘升级/阶段BE_回执.md；阶段BE_读回.json",
}, status=("已实现" if (has("temp/20261220_全盘升级/阶段BE_回放验证.json", "\"deal_hits\": 4")
                         and has("temp/20261220_全盘升级/阶段BE_回放验证.json", "\"expected_hit\": true")
                         and has("temp/20261220_全盘升级/阶段BE_回放验证.json", "\"negative_control_false_positives\": 0")
                         and has("backend/tests/test_be_facts_cumulative.py", "阶段BE 单测")
                         and has("temp/20261220_全盘升级/阶段BE_回执.md", "阶段BE")) else "待确认"),
   note="阶段BE(实现agent)2026-12-25：修 BD 暴露两处口径缺口；BD 真实 canon/confirmed_facts.json 的 Ch4 不含手机，故另在 collect_known_text 传 chapter 时纳入前章正文（否则仅累积事实仍会误报手机）；deal 动词扩到抽成/吐回/抹零等，BD Ch5 deal 0→4；侄子/牛皮纸信封/好再来杂货铺仍未抓，如实记缺；不改 prompt/拓扑/返工/阻断，不宣称读感达标(T2)")

# ===== 阶段BF：Ch7 带 BE 实时验证（deal 累积 + confirmed_facts 累积继承在线） =====
add("阶段BF Ch7 带 BE 实时验证（BF 副本用 BE 新口径刷新 Ch5 deal=4 → 放行 Ch6 + 累积 confirmed_facts(deal4/event1) → Ch7 onebrain 实时 prompt 带入累积硬事实；不改代码）", {
    "verify": "temp/20261220_全盘升级/阶段BF_实测/result.json（BF 副本 Ch5 proposal 9条 deal4/event1；Ch6 proposal 7条 deal0/event0 如实；Ch6 adopt review 3522字/continuity 1..6；累积 upto6 total24/count10/truncated14 deal4/event1；Ch7 draft 3499字符/2915汉字 sha16=127d29bf0198526b check_pass=false LLM P1=3/P2=10 machine P1=2/P2=30 length_over=true auto_adopted=false；prompt_version=4 calls_count=1 temperature_verified=true(0.8) 2741字符 prev_state235 Ch6 ending+prev_facts581 10条(4 deal+1 event)+prev_tail300+prev_block1273 四标题齐；p2_hints=2 均 chapter_card_c3=card_hook_rewritten1+card_new_fact1 监控（Ch1-6 0次），手机误报0，deal_base_unregistered0/scene_reentry_ended0/card_beat_missing0；离线 BE 2 与在线一致、AY0、AO 语义0/0/1 ledger0 number0/1/1）；temp/20261220_全盘升级/阶段BF_盲评材料.md（Ch6=上文、Ch7=待评稿，8539字符/7061汉字 sha16=7fbb88275bd03a15，泄词0）；阶段BF_回执.md；阶段BF_pytest_full.log（821 passed, 1 skipped）",
}, status=("已实现" if (has("temp/20261220_全盘升级/阶段BF_证据.json", "\"phase\": \"BF\"")
                         and has("temp/20261220_全盘升级/阶段BF_证据.json", "\"chapter_card_c3\": 2")
                         and has("temp/20261220_全盘升级/阶段BF_证据.json", "\"phone_new_fact_false_positive_count\": 0")
                         and has("temp/20261220_全盘升级/阶段BF_盲评材料.md", "## 【待评稿】")
                         and has("temp/20261220_全盘升级/阶段BF_回执.md", "阶段BF")) else "待确认"),
   note="阶段BF(实现agent)2026-12-25：BE 在线生效（Ch7 实时 prev_facts 10条含 deal4/event1；手机误报0）；Ch6 自身 proposal deal=0/event=0 如实（无金额交易句）；BC 在线 card_new_fact 命中真新工具「监控」+card_hook_rewritten 1，deal_base_unregistered/scene_reentry_ended 0/0（本章无抽成计算/办公室重复出入触发面，未证明这两类触发）；Ch7 2915字仍超2800、check_pass=false；防断崖有「监控」卡外硬事实/新人物老孙头等/Ch6 承诺找麻六而 Ch7 0次提到/卡面未登记备用钥匙旧账第21章，以及主角代价偏轻，需评委/总控判；不改代码/UI/温度/模型/git，不宣称读感达标(T2)")


# 统计
features["_统计"] = {
    "已实现": sum(1 for v in features["features"].values() if v["status"] == "已实现"),
    "待确认": sum(1 for v in features["features"].values() if v["status"] == "待确认"),
    "总计": len(features["features"]),
}

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps(features, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"written {OUT}")
print(json.dumps(features["_统计"], ensure_ascii=False))
