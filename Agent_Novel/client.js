/**
 * dsh-novel-studio — Client 半。
 *
 * 在出厂 Web UI 上追加：
 *   sidebar.panellist   —— 左侧栏「小说工坊」图标
 *   main                —— 该图标对应的整块面板（key: novel-studio）
 *
 * 只 require('react')：Harness 的 Client 包不能被插件 import，
 * 所以下面的控件都按宿主主题 token（--dsw-alias-*）手写，
 * 明暗色自动跟随，不在本地硬编码颜色。
 */

/**
 * 模块 id 必须是包名。
 *
 * dsh-client-modules 用「解析出的包」生成 manifest 的 id，浏览器端 loader
 * 又按同一个 id 去重。若这里写成别的字符串，combo 脚本注册一次、graph
 * 行再 import 一次，第二次会抛
 *
 *   client-modules: duplicate factory registration for "..."
 *
 * 整个 web boot 直接中止（应用起不来）。所以 id 与 package.json 的 name
 * 必须完全一致。
 */
window.__ModuleLoader__.load({
  id: 'dsh-novel-studio',
  factory(require) {
    const React = require('react')
    const h = React.createElement
    const { useCallback, useEffect, useMemo, useRef, useState } = React

    const NS = 'novel-studio'
    const ROUTE = 'api/novel-studio'
    const API_TIMEOUT_MS = 30000
    const JOB_POLL_MS = 1500

    // ---------------------------------------------------------------- locale
    const DICTS = {
      zh: {
        'panel.title': '小说工坊',
        'panel.subtitle': '书籍资产工作台',
        'panel.refresh': '刷新',
        'panel.loading': '读取中…',
        'panel.error': '出错了',
        'panel.retry': '重试',
        'modelCfg.button': '模型配置',
        'modelCfg.title': '模型配置 · 按 Agent 分配降级链',
        'modelCfg.lead': '每个 Agent 一条有序链：第 1 个模型失败（超时/限流/错误）自动降级到第 2 个，依次类推。个数不限，可增删、上下移排序。模型选项来自 DSH 宿主已配置的模型。',
        'modelCfg.save': '保存配置',
        'modelCfg.saved': '已保存（下次调用即生效）',
        'modelCfg.provider': '供应商',
        'modelCfg.model': '模型',
        'modelCfg.pickProvider': '选择供应商',
        'modelCfg.pickModel': '选择模型',
        'modelCfg.add': '+ 添加选择器',
        'modelCfg.up': '上移',
        'modelCfg.down': '下移',
        'modelCfg.remove': '删除',
        'modelCfg.unusable': '（本机未配密钥，选了跑不了）',
        'modelCfg.empty': '尚未配置任何模型，点「+ 添加选择器」开始。',
        'modelCfg.chainCount': '共 {n} 个模型',
        'modelCfg.loadErr': '读取配置失败',
        'modelCfg.noCatalog': '未读到 DSH 原生模型目录（可能 profile 路径变了），仍可手改已有链。',
        'panel.empty': '书库为空',
        'panel.emptyHint': '点下方「新建书」开一本。',
        'empty.title': '从这里开始一本书',
        'empty.leadNew': '新建书走 DSH 会话，插件不再提供建书表单。',
        'empty.howTitle': '怎么建一本新书',
        'empty.howBody': '切到作家会话（或调研会话），说「新建一本书：书名 XX，题材 XX」——它会调 novel_save_outline 把世界观与骨架存进书库，回来点右上角「刷新」就能看到这本书。',
        'empty.start': '新建书',
        'empty.afterNote': '世界观、总纲、正文都由会话产出并通过工具存回书库；插件只负责展示与编辑。',
        'book.pick': '当前书籍',
        'book.new': '新建书',
        'progress.title': '进度',
        'progress.final': '已定稿',
        'progress.chapterUnit': '章',
        'progress.next': '下一步',
        'progress.nextValue': '第 {n} 章',
        'progress.finalShort': '已定稿 {n} 章',
        'stats.facts': '现行事实',
        'stats.current': '现行',
        'stats.entities': '实体',
        'stats.foreshadow': '未回收伏笔',
        'stats.risk': '高/中风险',
        'stats.riskHint': '高/中风险=晾了8章以上要优先收；全部未回收伏笔见右侧任务日志。',
        'step.outline': '细纲',
        'step.draft': '正文',
        'step.final': '定稿',
        'outline.title': '总纲与大纲',
        'outline.noCandHint': '还没有总纲。总纲由「作家会话」或「调研会话」产出后通过工具存入书库。插件这边负责：展示候选、对比、记录你选了哪版。',
        'outline.generate': '到会话里生成总纲',
        'outline.recommend': '评审推荐：候选 {c}',
        'outline.best': '推荐',
        'outline.missing': '未生成',
        'outline.readCand': '读全文',
        'outline.pick': '记录我选这版',
        'outline.readReport': '查看评审报告',
        'outline.pickHint': '选一版定稿',
        'outline.finalized': '已定稿',
        'outline.hasVolume': '卷纲已存',
        'outline.noVolume': '卷纲未存',
        'outline.readFinal': '读定稿',
        'outline.readVolume': '读卷纲',
        'outline.confirmPick': '采用候选 {c} 作为定稿？将生成卷纲并回填规则。',
        'outline.hostStale': '总纲功能需要重启 DSH 才生效（插件 Host 半不热加载，只有 Client 半热加载）。重启后这里会出现「生成三版总纲」。',
        'outline.regen': '重新生成三版总纲',
        'outline.regenHint': '清掉现有候选/定稿/卷纲，用当前世界观重新出三版（已写章节不受影响）',
        'outline.regenConfirm': '将清空现有的三版候选、总纲定稿和卷纲，用当前世界观重新生成。已写的章节正文不受影响。继续吗？',
        'world.title': '世界观',
        'world.ready': '已就位',
        'world.missing': '未就位',
        'world.hint': '本书的世界观母本（上游锁死约束）。由「调研会话」产出并存入，插件只展示与查看原文。',
        'world.import': '从文件导入',
        'world.generate': '在会话里生成',
        'world.filePlaceholder': '外部 WorldBook 的 md 路径（如 ../_协作/调研/交接给作家/驿路残影_WorldBook.md）',
        'world.pickHint': '— 从工作区选一份 WorldBook —',
        'world.noList': '— 没找到 WorldBook（点 ⟳ 刷新）—',
        'world.reload': '重新扫描工作区的 WorldBook',
        'world.overwriteConfirm': '世界观已就位，导入会用新母本覆盖它（含锁死设定）。已写章节不受影响，但总纲需重新生成。继续吗？',
        'world.importBtn': '导入',
        'world.read': '读原文',
        'world.importOk': '世界观已导入并规范化',
        'world.genOk': '世界观已生成',
        'world.needFile': '先选一份 WorldBook',
        'world.stale': '世界观功能需要重启 DSH 才生效（Host 半不热加载）。',
        'pipeline.s1': '细纲',
        'pipeline.s2': '正文',
        'pipeline.s3': '质检',
        'pipeline.s4': '润色',
        'pipeline.s5': '归档',
        'pipeline.s6': '追踪',
        'pipeline.running': '生产中',
        'pipeline.done': '已全部完成',
        'pipeline.failed': '中途失败',
        'pipeline.stopped': '已停止',
        'pipeline.at': '当前第 {n} 步',
        'rel.title': '关系编辑',
        'rel.count': '共 {n} 条',
        'rel.existing': '已有关系',
        'rel.empty': '还没有关系',
        'rel.addNew': '新增关系',
        'rel.from': '从（人名）',
        'rel.to': '到（人名）',
        'rel.kind': '关系性质（盟友/敌对/师徒…）',
        'rel.chapter': '章',
        'rel.add': '添加',
        'rel.edit': '编辑关系',
        'rel.confirmDelete': '删除这条关系？',
        'fs.title': '伏笔编辑',
        'fs.count': '共 {n} 条',
        'fs.hint': '改状态后点保存。回收的伏笔不再出现在风险列表里。',
        'fs.edit': '编辑伏笔',
        'fs.save': '保存改动',
        'fs.changed': '已改 {n} 条',
        'fs.status.active': '进行中',
        'fs.status.mentioned': '已提及',
        'fs.status.resolved': '已回收',
        'fs.status.abandoned': '已弃用',
        'bookMgr.title': '书籍管理',
        'bookMgr.button': '书籍',
        'bookMgr.count': '共 {n} 本',
        'bookMgr.current': '当前',
        'bookMgr.switch': '切换',
        'bookMgr.delete': '删除',
        'bookMgr.deleteTitle': '删除《{n}》',
        'bookMgr.deleteHint': '默认移到书库/_deleted/（可从那里搬回）。勾选「彻底删除」才真正删掉，无法恢复。',
        'bookMgr.typeToConfirm': '输入书名「{n}」确认',
        'bookMgr.purge': '彻底删除（不进回收站，不可恢复）',
        'bookMgr.confirmDelete': '确认删除',
        'logs.title': '运行日志',
        'logs.button': '日志',
        'logs.count': '共 {n} 次',
        'logs.empty': '还没有运行日志（跑过一次任务后出现）',
        'logs.open': '查看',
        'logs.viewing': '日志：{id}',
        'edit.open': '编辑',
        'edit.entityTitle': '编辑：{n}',
        'edit.orphanHint': '未登记',
        'edit.orphanBody': '这个角色在事实库里有记录，但还没登记进实体表。保存后会分配正式编号（CHAR_xxx），图谱上就能正常显示。',
        'edit.noCode': '未编号',
        'edit.kind': '实体类别',
        'edit.type': '角色类型',
        'edit.typePlaceholder': '主角 / 配角 / 路人…',
        'edit.attrKey': '属性名',
        'edit.attrValue': '值',
        'edit.addAttr': '添加',
        'edit.save': '保存',
        'edit.cancel': '取消',
        'edit.snapshotNote': '保存前会自动备份（保留最近 10 次），改错了可在「历史」里复原。',
        'history.title': '编辑历史',
        'history.button': '历史',
        'history.keep': '保留最近 10 次',
        'history.empty': '还没有编辑历史（第一次编辑后就会出现）',
        'history.restore': '复原',
        'history.noReason': '（未记录原因）',
        'history.confirm': '确定复原到快照 {s}？当前数据会先被备份，所以这次复原本身也能撤销。',
        'memory.title': '记忆',
        'memory.search': '搜索实体或设定…',
        'memory.allTypes': '全部类型',
        'memory.allCats': '全部分类',
        'memory.catMainline': '主线',
        'memory.catSubplot': '支线',
        'memory.catPermanent': '永久',
        'memory.showPlaceholder': '显示「出场章节」占位',
        'memory.noMatch': '没有匹配的事实',
        'memory.empty': '事实库还是空的（写章节后会自动提取）',
        'memory.count': '{n} 条',
        'memory.viewGraph': '图谱',
        'memory.jumpChapter': '跳到该章',
        'memory.typeCharacter': '人物',
        'memory.typeLocation': '地点',
        'memory.typeItem': '物品',
        'memory.typeEvent': '事件',
        'memory.typeRelation': '关系',
        'world.title': 'World book',
        'world.empty': '还没有人物关系数据',
        'world.hint': 'The world book is an upstream locked constraint, produced by the research session and stored in the library; this plugin only shows it.',
        'entity.attrs': '属性',
        'entity.relations': '关系',
        'entity.foreshadows': '相关伏笔',
        'entity.facts': '事实库记录',
        'entity.current': '现行',
        'entity.span': '第 {a}–{b} 章',
        'entity.chapter': '第 {n} 章',
        'health.title': '发现中断残件',
        'health.detail': '共 {n} 项（.part 临时文件 / 空文件）。取消任务会强杀进程，可能留下这些。',
        'health.brokenJson': '其中 {n} 个 JSON 已损坏，会打崩检查器。',
        'health.clean': '清理残件',
        'health.nothingCleaned': '没有需要清理的残件。',
        'doc.candTitle': '总纲候选 {c}',
        'doc.reportTitle': '评审报告',
        'doc.finalTitle': '总纲定稿',
        'doc.volumeTitle': '卷一卷纲',
        'doc.researchTitle': '调研笔记',
        'action.title': '操作',
        'action.outline': '看细纲',
        'action.write': '看正文',
        'action.check': '跑本地检查',
        'action.pipeline': '写下一章（去会话）',
        'action.read': '阅读',
        'action.running': '进行中…',
        'action.confirmPipeline': '正文写作已移到「作家会话」。这里只提示操作路径，不会真的生成。要看说明吗？',
        'foreshadow.title': '伏笔风险',
        'foreshadow.none': '没有未回收伏笔',
        'foreshadow.gap': '晾 {n} 章',
        'foreshadow.allClear': '暂无需要处理的伏笔',
        'foreshadow.countHint': '这里 {n} = 全部未回收伏笔；列表默认只显示高/中风险（晾8章以上）。在「游戏模式 → 任务日志」可按三态验收。',
        'foreshadow.more': '还有 {n} 条（展开）',
        'foreshadow.collapse': '收起',
        'risk.high': '高风险',
        'risk.medium': '中风险',
        'risk.low': '低风险',
        'risk.normal': '常规',
        'chapters.title': '章节',
        'chapters.final': '定稿',
        'chapters.draft': '草稿',
        'chapters.empty': '还没有章节',
        'log.title': '运行日志',
        'log.empty': '暂无日志',
        'log.cancel': '取消任务',
        'log.done': '完成',
        'log.failed': '失败',
        'log.cancelled': '已取消',
        'log.running': '运行中',
        'log.interrupted': '已中断',
        'pending.title': '待人工裁决',
        'reader.title': '第 {n} 章',
        'reader.chars': '{n} 字',
        'reader.close': '关闭',
        'settings.expand': '展开详细设定（可选）',
        'settings.collapse': '收起详细设定',
        'settings.hint': '填了就按你的设定写；不填让 AI 自由决定。全部可留空。',
        'settings.autoNote': '不填设定也能生成 —— AI 会根据上面的点子自由发挥。想控制方向可展开详细设定。',
        'settings.audience': '目标读者（如 男频爽文 / 女频言情 / 出版向）',
        'settings.length': '篇幅规模（如 长篇100万字 / 短篇10万）',
        'settings.chapterWords': '每章字数（如 3000-4000）',
        'settings.style': '文风基调（如 冷峻克制、不煽情）',
        'settings.protagonistWant': '主角想要什么（欲望）',
        'settings.protagonistLack': '主角缺什么（缺陷/代价）',
        'settings.notes': '其他要求',
        'settings.hooks': '核心爽点（逗号分隔）',
        'settings.hooksHint': '打脸逆袭, 成长变强, 探秘解谜…',
        'settings.avoid': '绝对不要的（逗号分隔）',
        'settings.avoidHint': '无脑后宫, 系统文, 龙傲天…',
        'new.title': '新建书',
        'new.bookName': '书名（可暂名）',
        'new.needWorldBook': '请填写 WorldBook 的 md 路径',
        'new.mode.worldbook': '从 WorldBook 建书（推荐）',
        'new.mode.quick': '快速试水（只给点子）',
        'style.label': '写作风格预设',
        'style.auto': '自动（按题材推断）',
        'style.powerFantasy': '番茄爽文：2500-3000字 / 每章至少 1 个爽点',
        'style.tragedy': '悲剧 / 历史向：3000-4000字 / 不塞爽点',
        'style.suspense': '悬疑：3000-3500字 / 每章 1 个钩子',
        'style.hint': '决定每章字数与爽点密度。选错会让爽文写得又长又闷。',
        // ── 架构纠偏引导文案（2026-11-11）────────────────────────
        // 这些功能从"插件自己跑流水线"改成"会话通过工具读写资产"。
        // 按钮保留但改成引导，避免用户点了没反应。
        'legacy.pipelineGuide': '正文写作已改到「作家会话」里进行。\n\n'
          + '为什么：会话自带上下文压缩与长期记忆，比插件串行调 API 更快更稳。\n\n'
          + '怎么做：切到作家会话说「写第 N 章」，它会自己调 novel_snapshot 读设定、'
          + '写完调 novel_save_chapter 存回书库。',
        'legacy.writeGuide': '单独写正文也请在「作家会话」里做。\n\n'
          + '会话里说「写第 N 章」即可，插件这边只负责展示与编辑。',
        'legacy.outlineGuide': '总纲生成已改到「调研会话」或「作家会话」里做。\n\n'
          + '为什么：三版总纲要读完整世界观，会话里上下文更干净、不会超时。\n\n'
          + '怎么做：会话里说「按这本书的世界观出三版总纲」，'
          + '选定后用 novel_save_outline 存进来。',
        'legacy.pickGuide': '采用候选 {c} 请在会话里做。\n\n'
          + '会话里说「采用候选 {c}，并生成卷纲和卷弧」，'
          + '它会调 novel_save_outline 依次存好。',
        'legacy.worldbookGuide': '世界观导入已改为「会话读取 + 工具保存」。\n\n'
          + '怎么做：\n'
          + '1. 切到「调研会话」或「作家会话」\n'
          + '2. 说「读这个 WorldBook 并存入本书：{file}」\n'
          + '3. 会话会调 novel_save_outline(kind="worldbook") 存进来\n\n'
          + '为什么：旧做法在插件里串行拉 agent，上下文越滚越长、容易超时。',
        'legacy.worldGuide': '世界观生成请在「调研会话」里做。\n\n'
          + '会话里说「给我一个XX题材的世界观」，产出后调 novel_save_outline 存进来。\n\n'
          + '为什么：世界观要考据和长上下文，会话里做质量更高。',
        'new.mode.worldbookHint': '世界观是第一输入：给书名 + WorldBook 路径，建书骨架并记下母本位置；世界观与总纲随后由会话产出并存入。',
        'new.mode.quickHint': '不想先准备世界观？只给一句话点子，建一本空书，之后在会话里生成世界观。',
        'new.worldBookLabel': 'WorldBook 的 md 路径（可手填）',
        'new.worldBookPick': '从工作区选择 WorldBook',
        'new.worldBookPickHint': '— 从下拉里选一份，或在下方手填路径 —',
        'new.worldBookPlaceholder': '../_协作/调研/交接给作家/驿路残影_WorldBook.md',
        'new.protagonistOptional': '主角名（可选，WorldBook 有就填，没有留空）',
        'new.protagonistPlaceholder': '主角姓名',
        'new.submitWorldbook': '从 WorldBook 建书',
        'new.genre': '题材',
        'new.protagonist': '主角名',
        'new.idea': '一句话点子',
        'new.bench': '对标作品',
        'new.submit': '创建',
        'new.cancel': '取消',
        'new.required': '书名不能为空',
        'config.missing': '插件配置有问题',
        // ── 工坊 v2：游戏模式 / 导演台 ─────────────────────────────
        'mode.pipeline': '资产视图',
        'mode.game': '阅读模式',
        'game.hud': '存档',
        'game.chapter': '章',
        'game.saveHint': '深色存档界面 · 点人物查看装备/时间线 · 顶部切回资产视图',
        'game.roster': '队伍',
        'game.rosterHint': '点击角色切换，查看装备与状态',
        'game.faction.protagonist': '主角',
        'game.faction.institute': '研究所',
        'game.faction.corp': '金阙集团',
        'game.faction.fog': '白雾区',
        'game.faction.other': '未归类',
        'game.char.status': '状态卡',
        'game.char.equip': '装备栏',
        'game.char.equipEmpty': '暂无装备（在导演台排「装备/获得」后归档会登记）',
        'game.char.relations': '关系网',
        'game.char.timeline': '事件时间线',
        'game.char.timelineEmpty': '还没有事件（挂彩/获得/失去…）',
        'game.char.quests': '相关任务',
        'game.char.facts': '登场史',
        'game.char.ledger': '交换账本',
        'game.char.first': '初登场',
        'game.char.last': '末登场',
        'game.char.ghost': '幽灵实体（事实库有、未登记）',
        'game.char.pick': '← 从队伍栏选一个角色',
        'game.quest.title': '任务日志',
        'game.quest.active': '进行中',
        'game.quest.mentioned': '已触发',
        'game.quest.resolved': '已完成',
        'game.quest.expired': '⚠ 过期',
        'game.quest.abandoned': '已弃用',
        'game.quest.planted': '埋于第 {n} 章',
        'game.quest.gap': '已晾 {n} 章',
        'game.quest.filterAll': '全部',
        'game.quest.empty': '还没有伏笔任务',
        'game.quest.revealed': '读者已知',
        'game.quest.hidden': '读者未知',
        'game.desk.title': '导演台',
        'game.desk.subtitle': '给第 {n} 章排片，AI 写正文时逐条落实',
        'game.desk.summary': '排片 {t} · 已落实 {a} · 待落实 {p}',
        'game.desk.add': '排一条',
        'game.desk.kind': '类型',
        'game.desk.entity': '角色（可空）',
        'game.desk.entityPh': '如 秦烈',
        'game.desk.detail': '事件内容',
        'game.desk.detailPh': '如 左臂骨折挂彩',
        'game.desk.words': '对账关键词（逗号分隔，可空）',
        'game.desk.wordsPh': '秦烈,左臂,骨折',
        'game.desk.submit': '加入排片',
        'game.desk.cancel': '取消',
        'game.desk.reconcile': '对账本章',
        'game.desk.reconciling': '对账中…',
        'game.desk.applied': '已落实',
        'game.desk.pending': '待落实',
        'game.desk.markApplied': '标记已落实',
        'game.desk.markPending': '撤销',
        'game.desk.delete': '删除',
        'game.desk.empty': 'Nothing scheduled for this chapter. Schedules are stored in the library and read by the session when writing.',
        'game.desk.reconDone': 'Reconciled: applied {a}/{t}, pending {p}',
        'game.desk.reconFail': '对账失败：{e}',
        'game.desk.reconNote': '关键词命中≠文笔达标，仍需人工验收。可手动标记。',
        'game.desk.hit': '命中 {h}/{t}',
        'game.desk.injectNote': 'Schedules live in the library and are read as hard instructions when the session writes this chapter.',
        'game.guide.title': '怎么用这个界面',
        'game.guide.1': '① 左侧「队伍」点一个角色 → 中间看装备、账本、事件时间线、相关伏笔。正文在中间栏读。',
        'game.guide.2': '② 右侧「任务日志」是伏笔：进行中/已触发/已完成/过期，验收就看这里。',
        'game.guide.close': '知道了',
      },
      en: {
        'panel.title': 'Novel Studio',
        'panel.subtitle': 'Book asset workbench',
        'panel.refresh': 'Refresh',
        'panel.loading': 'Loading…',
        'panel.error': 'Something failed',
        'panel.retry': 'Retry',
        'modelCfg.button': 'Models',
        'modelCfg.title': 'Model config · per-Agent fallback chains',
        'modelCfg.lead': 'Each Agent has an ordered chain: if the 1st model fails (timeout/rate limit/error), it automatically falls back to the 2nd, and so on. No limit on count; add, remove, reorder freely. Model options come from the DSH host configured models.',
        'modelCfg.save': 'Save',
        'modelCfg.saved': 'Saved (takes effect on next call)',
        'modelCfg.provider': 'Provider',
        'modelCfg.model': 'Model',
        'modelCfg.pickProvider': 'Select provider',
        'modelCfg.pickModel': 'Select model',
        'modelCfg.add': '+ Add selector',
        'modelCfg.up': 'Up',
        'modelCfg.down': 'Down',
        'modelCfg.remove': 'Remove',
        'modelCfg.unusable': '(no local key, will not run)',
        'modelCfg.empty': 'No models yet. Click "+ Add selector" to start.',
        'modelCfg.chainCount': '{n} models',
        'modelCfg.loadErr': 'Failed to load config',
        'modelCfg.noCatalog': 'No DSH native model catalog found (profile path may have changed); existing chains are still editable.',
        'panel.empty': 'No books yet',
        'panel.emptyHint': 'Click "New book" below to start.',
        'empty.title': 'Start a book here',
        'empty.leadNew': 'Books are created from a DSH session; this plugin has no create form.',
        'empty.howTitle': 'How to create a book',
        'empty.howBody': 'Switch to the writer (or research) session and say "create a book: title XX, genre XX" — it calls novel_save_outline to store the world book and skeleton, then hit Refresh here.',
        'empty.start': 'New book',
        'empty.afterNote': 'World book, outlines and prose are produced by the session and saved back through tools; this plugin only displays and edits them.',
        'book.pick': 'Current book',
        'book.new': 'New book',
        'progress.title': 'Progress',
        'progress.final': 'Finalized',
        'progress.chapterUnit': 'ch.',
        'progress.next': 'Next',
        'progress.nextValue': 'chapter {n}',
        'progress.finalShort': '{n} chapters finalized',
        'stats.facts': 'Facts',
        'stats.current': 'current',
        'stats.entities': 'Entities',
        'stats.foreshadow': 'Open foreshadows',
        'stats.risk': 'To handle',
        'step.outline': 'Outline',
        'step.draft': 'Draft',
        'step.final': 'Final',
        'outline.title': 'Outline',
        'outline.noCandHint': 'No outline yet. It researches comparable works, writes three versions from different angles, has a critic score them, then you pick one. Takes a few minutes.',
        'outline.generate': 'Generate outline in session',
        'outline.recommend': 'Critic recommends: draft {c}',
        'outline.best': 'Best',
        'outline.missing': 'missing',
        'outline.readCand': 'Read',
        'outline.pick': 'Record my pick',
        'outline.readReport': 'View critic report',
        'outline.pickHint': 'pick one',
        'outline.finalized': 'Finalized',
        'outline.hasVolume': 'Volume outline stored',
        'outline.noVolume': 'No volume outline',
        'outline.readFinal': 'Read final',
        'outline.readVolume': 'Read volume outline',
        'outline.confirmPick': 'Use draft {c} as the final outline? This generates the volume outline and fills in the rules.',
        'outline.hostStale': 'The outline feature needs a DSH restart to activate: only the Client half hot-reloads, the Host half does not.',
        'outline.regen': 'Regenerate all three drafts',
        'outline.regenHint': 'Clear existing drafts/final/volume outline and regenerate with the current World Book (written chapters are untouched)',
        'outline.regenConfirm': 'This clears the three drafts, the final outline and the volume outline, then regenerates from the current World Book. Written chapters are untouched. Continue?',
        'world.title': 'World book',
        'world.ready': 'In place',
        'world.missing': 'Not in place',
        'world.hint': 'The world book is an upstream locked constraint, produced by the research session and stored in the library; this plugin only shows it.',
        'world.import': 'Import from file',
        'world.generate': 'Generate in session',
        'world.filePlaceholder': 'Path to WorldBook .md (e.g. ../_协作/调研/交接给作家/xxx_WorldBook.md)',
        'world.pickHint': '— pick a WorldBook from the workspace —',
        'world.noList': '— no WorldBook found (click ⟳) —',
        'world.reload': 'Rescan workspace for WorldBooks',
        'world.overwriteConfirm': 'A World Book is already in place. Importing will overwrite it (including locked settings). Written chapters are untouched, but outlines need regenerating. Continue?',
        'world.importBtn': 'Import',
        'world.read': 'Read',
        'world.importOk': 'World Book imported',
        'world.genOk': 'World Book generated',
        'world.needFile': 'Pick a WorldBook first',
        'world.stale': 'World Book feature needs a DSH restart (Host half does not hot-reload).',
        'pipeline.s1': 'Outline',
        'pipeline.s2': 'Draft',
        'pipeline.s3': 'Check',
        'pipeline.s4': 'Polish',
        'pipeline.s5': 'Archive',
        'pipeline.s6': 'Tracking',
        'pipeline.running': 'Running',
        'pipeline.done': 'All steps done',
        'pipeline.failed': 'Failed midway',
        'pipeline.stopped': 'Stopped',
        'pipeline.at': 'step {n}',
        'rel.title': 'Edit relations',
        'rel.count': '{n} total',
        'rel.existing': 'Existing',
        'rel.empty': 'No relations yet',
        'rel.addNew': 'Add relation',
        'rel.from': 'From',
        'rel.to': 'To',
        'rel.kind': 'Relation (ally / rival / mentor…)',
        'rel.chapter': 'ch.',
        'rel.add': 'Add',
        'rel.edit': 'Edit relations',
        'rel.confirmDelete': 'Delete this relation?',
        'fs.title': 'Edit foreshadows',
        'fs.count': '{n} total',
        'fs.hint': 'Change a status then save. Resolved foreshadows leave the risk list.',
        'fs.edit': 'Edit foreshadows',
        'fs.save': 'Save changes',
        'fs.changed': '{n} changed',
        'fs.status.active': 'active',
        'fs.status.mentioned': 'mentioned',
        'fs.status.resolved': 'resolved',
        'fs.status.abandoned': 'abandoned',
        'bookMgr.title': 'Books',
        'bookMgr.button': 'Books',
        'bookMgr.count': '{n} total',
        'bookMgr.current': 'current',
        'bookMgr.switch': 'Switch',
        'bookMgr.delete': 'Delete',
        'bookMgr.deleteTitle': 'Delete "{n}"',
        'bookMgr.deleteHint': 'Moves to 书库/_deleted/ by default (recoverable). Check purge to delete permanently.',
        'bookMgr.typeToConfirm': 'Type "{n}" to confirm',
        'bookMgr.purge': 'Delete permanently (no trash, unrecoverable)',
        'bookMgr.confirmDelete': 'Delete',
        'logs.title': 'Run logs',
        'logs.button': 'Logs',
        'logs.count': '{n}',
        'logs.empty': 'No run logs yet (appear after a job)',
        'logs.open': 'Open',
        'logs.viewing': 'Log: {id}',
        'edit.open': 'Edit',
        'edit.entityTitle': 'Edit: {n}',
        'edit.orphanHint': 'unregistered',
        'edit.orphanBody': 'This name has facts but no entity row. Saving assigns a proper code (CHAR_xxx) so it shows up in the graph.',
        'edit.noCode': 'no code',
        'edit.kind': 'Entity kind',
        'edit.type': 'Role type',
        'edit.typePlaceholder': 'protagonist / supporting / minor…',
        'edit.attrKey': 'Attribute',
        'edit.attrValue': 'Value',
        'edit.addAttr': 'Add',
        'edit.save': 'Save',
        'edit.cancel': 'Cancel',
        'edit.snapshotNote': 'A backup is taken before saving (last 10 kept). Restore from History if this goes wrong.',
        'history.title': 'Edit history',
        'history.button': 'History',
        'history.keep': 'last 10 kept',
        'history.empty': 'No edit history yet (appears after your first edit)',
        'history.restore': 'Restore',
        'history.noReason': '(no reason recorded)',
        'history.confirm': 'Restore snapshot {s}? Current data is backed up first, so this restore is itself undoable.',
        'memory.title': 'Memory',
        'memory.search': 'Search entities or facts…',
        'memory.allTypes': 'All types',
        'memory.allCats': 'All categories',
        'memory.catMainline': 'Mainline',
        'memory.catSubplot': 'Subplot',
        'memory.catPermanent': 'Permanent',
        'memory.showPlaceholder': 'Show "appears in" placeholders',
        'memory.noMatch': 'No matching facts',
        'memory.empty': 'No facts yet (extracted as chapters are written)',
        'memory.count': '{n}',
        'memory.viewGraph': 'Graph',
        'memory.jumpChapter': 'Open chapter',
        'memory.typeCharacter': 'Character',
        'memory.typeLocation': 'Location',
        'memory.typeItem': 'Item',
        'memory.typeEvent': 'Event',
        'memory.typeRelation': 'Relation',
        'world.title': 'World book',
        'world.empty': 'No relationship data yet',
        'world.hint': 'The world book is an upstream locked constraint, produced by the research session and stored in the library; this plugin only shows it.',
        'entity.attrs': 'Attributes',
        'entity.relations': 'Relations',
        'entity.foreshadows': 'Related foreshadows',
        'entity.facts': 'Facts',
        'entity.current': 'current',
        'entity.span': 'ch. {a}–{b}',
        'entity.chapter': 'ch. {n}',
        'health.title': 'Interrupted leftovers found',
        'health.detail': '{n} item(s): .part temp files or empty files. Cancelling a job kills the process and can leave these.',
        'health.brokenJson': '{n} JSON file(s) are corrupted and will break the checkers.',
        'health.clean': 'Clean up',
        'health.nothingCleaned': 'Nothing to clean.',
        'doc.candTitle': 'Draft {c}',
        'doc.reportTitle': 'Critic report',
        'doc.finalTitle': 'Final outline',
        'doc.volumeTitle': 'Volume outline',
        'doc.researchTitle': 'Research notes',
        'action.title': 'Actions',
        'action.outline': 'View outline',
        'action.write': 'View prose',
        'action.check': 'Run local checks',
        'action.pipeline': 'Write next chapter (in session)',
        'action.read': 'Read',
        'action.running': 'Running…',
        'action.confirmPipeline': 'A full run goes outline → draft → check → polish → archive → tracking. It can take 5-20 minutes. Continue?',
        'foreshadow.title': 'Foreshadow risk',
        'foreshadow.none': 'No open foreshadows',
        'foreshadow.gap': 'idle {n} ch.',
        'foreshadow.allClear': 'Nothing needs attention',
        'foreshadow.more': '{n} more (expand)',
        'foreshadow.collapse': 'Collapse',
        'risk.high': 'high',
        'risk.medium': 'medium',
        'risk.low': 'low',
        'risk.normal': 'normal',
        'chapters.title': 'Chapters',
        'chapters.final': 'final',
        'chapters.draft': 'draft',
        'chapters.empty': 'No chapters yet',
        'log.title': 'Run log',
        'log.empty': 'No log yet',
        'log.cancel': 'Cancel job',
        'log.done': 'Done',
        'log.failed': 'Failed',
        'log.cancelled': 'Cancelled',
        'log.running': 'Running',
        'log.interrupted': 'Interrupted',
        'pending.title': 'Needs your decision',
        'reader.title': 'Chapter {n}',
        'reader.chars': '{n} chars',
        'reader.close': 'Close',
        'settings.expand': 'Detailed settings (optional)',
        'settings.collapse': 'Hide detailed settings',
        'settings.hint': 'Fill these and the AI follows them; leave blank and it decides. Everything is optional.',
        'settings.autoNote': 'You can generate without any settings — the AI works from the idea above. Expand for control.',
        'settings.audience': 'Audience (e.g. male-oriented / female-oriented / literary)',
        'settings.length': 'Length (e.g. 1M words / 100k)',
        'settings.chapterWords': 'Words per chapter (e.g. 3000-4000)',
        'settings.style': 'Tone (e.g. cold and restrained)',
        'settings.protagonistWant': 'What the protagonist wants',
        'settings.protagonistLack': 'What the protagonist lacks',
        'settings.notes': 'Other requirements',
        'settings.hooks': 'Core payoffs (comma separated)',
        'settings.hooksHint': 'face-slapping, power growth, mystery…',
        'settings.avoid': 'Absolute no-gos (comma separated)',
        'settings.avoidHint': 'harem, system-cheat, invincible hero…',
        'new.title': 'New book',
        'new.bookName': 'Title (working title is fine)',
        'new.needWorldBook': 'Enter the WorldBook .md path',
        'new.mode.worldbook': 'Create from WorldBook (recommended)',
        'new.mode.quick': 'Quick start (idea only)',
        'style.label': 'Writing style preset',
        'style.auto': 'Auto (inferred from genre)',
        'style.powerFantasy': 'Web-novel power fantasy: 2500-3000 chars / ≥1 payoff per chapter',
        'style.tragedy': 'Tragedy / historical: 3000-4000 chars / no forced payoffs',
        'style.suspense': 'Suspense: 3000-3500 chars / 1 hook per chapter',
        'style.hint': 'Sets chapter length and payoff density. The wrong preset makes fast-paced stories dull.',
        'new.mode.worldbookHint': 'The World Book is the first input: give a title + WorldBook path. The system reads it, derives genre/idea, creates the book, and locks the world as an upstream constraint. Only then are outlines generated.',
        'new.mode.quickHint': 'No WorldBook yet? Give a one-line idea and the system generates the world first, then outlines.',
        'new.worldBookLabel': 'WorldBook .md path (editable)',
        'new.worldBookPick': 'Pick a WorldBook from the workspace',
        'new.worldBookPickHint': '— choose from the list, or type a path below —',
        'new.worldBookPlaceholder': '../_协作/调研/交接给作家/xxx_WorldBook.md',
        'new.protagonistOptional': 'Protagonist (optional)',
        'new.protagonistPlaceholder': 'Protagonist name',
        'new.submitWorldbook': 'Create from WorldBook',
        'new.genre': 'Genre',
        'new.protagonist': 'Protagonist',
        'new.idea': 'One-line idea',
        'new.bench': 'Benchmark',
        'new.submit': 'Create',
        'new.cancel': 'Cancel',
        'new.required': 'Title is required',
        'config.missing': 'Plugin is misconfigured',
      },
    }

    function pickLocale() {
      try {
        const lang = (navigator?.language || '').toLowerCase()
        return lang.startsWith('zh') ? 'zh' : 'en'
      } catch {
        return 'zh'
      }
    }

    const LOCALE = pickLocale()
    const dict = DICTS[LOCALE] ?? DICTS.zh

    function t(key, vars) {
      let text = dict[key] ?? DICTS.zh[key] ?? key
      if (vars) {
        for (const [k, v] of Object.entries(vars)) {
          text = text.replaceAll(`{${k}}`, String(v))
        }
      }
      return text
    }

    // ------------------------------------------------------------------ api
    //
    // 主题变量用哪些是查出来的，不是猜的。
    //
    // 2026-11-07 事故：阅读弹窗全黑。原因是我写了两个**不存在的变量**
    // `--dsw-alias-bg-l1` / `--dsw-alias-bg-inset`，并给它们配了深色兜底
    // （#1b1b1d / rgba(0,0,0,.28)）。变量不存在 → 兜底生效 → 不管明暗主题
    // 一律黑底黑字。同样不存在的还有 --dsw-alias-interactive-bg-primary
    // （正确的是 --dsw-alias-brand-primary）。
    //
    // 现在的依据：从 session-suite / connect-trae / dsh-context / infinite-canvas
    // 四个能正常显示的插件里统计实际用到的变量（共 34 个），只用其中的。
    // 三个 token 的层级语义：
    //   bg-layer-1  页面底        bg-layer-2  卡片          bg-layer-3  浮层
    // 弹窗必须用 bg-layer-2 或 bg-layer-3 + 不透明兜底，不能是自己编的名字。
    const TOKEN = {
      bg: 'var(--dsw-alias-bg-layer-1, #1b1b1d)',
      card: 'var(--dsw-alias-bg-layer-2, #232326)',
      overlay: 'var(--dsw-alias-bg-layer-3, #2a2a2e)',
      mask: 'var(--dsw-alias-bg-mask-1, rgba(0,0,0,.45))',
      border: 'var(--dsw-alias-border-l2, rgba(0,0,0,.1))',
      text: 'var(--dsw-alias-label-primary, #e8e8e8)',
      text2: 'var(--dsw-alias-label-secondary, #c4c4c4)',
      text3: 'var(--dsw-alias-label-tertiary, #8b8b8b)',
      brand: 'var(--dsw-alias-brand-primary, #4d6bfe)',
      hover: 'var(--dsw-alias-interactive-bg-hover, rgba(0,0,0,.06))',
      danger: 'var(--dsw-alias-state-error-primary, #d93025)',
      ok: 'var(--dsw-alias-state-success-primary, #30a46c)',
    }

    async function call(payload, init) {
      const controller = new AbortController()
      const timer = setTimeout(() => controller.abort(), init?.timeoutMs ?? API_TIMEOUT_MS)
      try {
        const response = await fetch(ROUTE, {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify(payload),
          signal: controller.signal,
        })
        const text = await response.text()
        let parsed
        try {
          parsed = JSON.parse(text)
        } catch {
          throw new Error(text.slice(0, 300) || `HTTP ${response.status}`)
        }
        if (!parsed.ok) {
          const error = new Error(parsed.error || `HTTP ${response.status}`)
          error.code = parsed.code
          throw error
        }
        return parsed.data
      } finally {
        clearTimeout(timer)
      }
    }

    // ----------------------------------------------------------------- css
    //
    // 全部走宿主主题 token，明暗色自动跟随。前缀 ns- 避免与出厂样式相撞。
    const CSS = `
.ns-panel { display:flex; flex-direction:column; height:100%; overflow:hidden;
  color: var(--dsw-alias-label-primary, #e8e8e8); font-size:13px;
  background: var(--dsw-alias-bg-layer-1, #1b1b1d); }
.ns-head { display:flex; align-items:center; gap:10px; padding:14px 16px 10px;
  border-bottom:1px solid var(--dsw-alias-border-l2, rgba(0,0,0,.1)); }
/* 头尾通栏，内容居中限宽。
   2026-11-11 二次调整：1240 → 960（嫌太散）→ 1600（嫌太窄）。
   1600 在 2K/4K 屏上刚好：两列卡片各 780 左右不空旷，
   单列正文也不会拉成一行 100 字的超长行。 */
.ns-head-inner, .ns-body-inner { width:100%; max-width:1600px; margin:0 auto; }
.ns-head { justify-content:center; }
.ns-head-inner { display:flex; align-items:center; gap:10px; }
.ns-head h1 { margin:0; font-size:15px; font-weight:600; letter-spacing:.2px; }
.ns-head .ns-sub { font-size:11px; color: var(--dsw-alias-label-tertiary, #8b8b8b); }
.ns-head .ns-spacer { flex:1; }
.ns-body { flex:1; overflow-y:auto; padding:14px 16px 28px; }
/* 内容区最宽 1600 居中；卡片网格按可用宽度自适应列数。 */
.ns-body > * { max-width:1600px; margin-left:auto; margin-right:auto; }
.ns-grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(420px,1fr));
  gap:14px; align-items:start; max-width:1600px; margin:0 auto; }
.ns-grid > .ns-card { margin-bottom:0; }\n.ns-grid > .ns-card:not(.ns-col-span) { min-height:120px; }
/* 需要整行的卡片（图谱、记忆这种横向内容多的） */
.ns-col-span { grid-column:1 / -1; }
@media (max-width: 700px) {
  .ns-grid { grid-template-columns:1fr; }
}
.ns-card { border:1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.08));
  border-radius: var(--dsw-radius-md, 10px); padding:12px 14px; margin-bottom:12px;
  background: color-mix(in srgb, var(--dsw-alias-label-primary, #fff) 3%, transparent); }
.ns-card h2 { margin:0 0 10px; font-size:12px; font-weight:600; letter-spacing:.4px;
  text-transform:uppercase; color: var(--dsw-alias-label-tertiary, #9a9a9a); }
.ns-row { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
.ns-stat { display:flex; flex-direction:column; gap:2px; min-width:76px; }
.ns-stat .v { font-size:19px; font-weight:600; font-variant-numeric: tabular-nums; }
.ns-stat .k { font-size:11px; color: var(--dsw-alias-label-tertiary, #8b8b8b); }
.ns-stats { display:flex; gap:20px; flex-wrap:wrap; }
.ns-btn { appearance:none; cursor:pointer; font:inherit; font-size:12px;
  padding:6px 12px; border-radius: var(--dsw-radius-sm, 7px);
  border:1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.14));
  background: transparent; color: var(--dsw-alias-label-primary, #e8e8e8);
  transition: background .12s ease; }
.ns-btn:hover:not(:disabled) {
  background: color-mix(in srgb, var(--dsw-alias-label-primary, #fff) 9%, transparent); }
.ns-btn:disabled { opacity:.45; cursor:default; }
.ns-btn.ns-primary {
  background: var(--dsw-alias-brand-primary, #4d6bfe); color:#fff;
  border-color: transparent; }
.ns-btn.ns-primary:hover:not(:disabled) { filter:brightness(1.08); }
.ns-btn.ns-danger { color: var(--dsw-alias-state-error-primary, #e5484d);
  border-color: color-mix(in srgb, var(--dsw-alias-state-error-primary, #e5484d) 45%, transparent); }
.ns-select { font:inherit; font-size:12px; padding:6px 10px; border-radius: var(--dsw-radius-sm, 7px);
  border:1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.14));
  background: var(--dsw-alias-bg-layer-2, #232326); color: inherit; max-width:260px; }
.ns-bar { height:6px; border-radius:99px; overflow:hidden; margin:10px 0 6px;
  background: color-mix(in srgb, var(--dsw-alias-label-primary, #fff) 10%, transparent); }
.ns-bar > i { display:block; height:100%; border-radius:99px;
  background: var(--dsw-alias-brand-primary, #4d6bfe);
  transition: width .35s ease; }
.ns-badge { font-size:10.5px; padding:2px 7px; border-radius:99px; font-weight:600;
  border:1px solid transparent; }
.ns-badge.ns-hi { color:#ff9a9a; background: color-mix(in srgb, #e5484d 18%, transparent); }
.ns-badge.ns-mid { color:#ffc978; background: color-mix(in srgb, #f5a524 18%, transparent); }
.ns-badge.ns-lo { color:#8fe3a6; background: color-mix(in srgb, #30a46c 18%, transparent); }
.ns-badge.ns-ok { color: var(--dsw-alias-label-tertiary, #9a9a9a);
  background: color-mix(in srgb, var(--dsw-alias-label-primary, #fff) 8%, transparent); }
.ns-list { display:flex; flex-direction:column; gap:6px; }
.ns-item { display:flex; gap:8px; align-items:baseline; line-height:1.5; }
.ns-item .ns-code { font-size:11px; font-variant-numeric: tabular-nums;
  color: var(--dsw-alias-label-tertiary, #8b8b8b); flex:0 0 auto; }
.ns-item .ns-text { flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis;
  white-space:nowrap; color: var(--dsw-alias-label-secondary, #c4c4c4); }
.ns-log { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size:11.5px;
  line-height:1.55; max-height:220px; overflow-y:auto; white-space:pre-wrap;
  word-break:break-word; padding:8px 10px; border-radius: var(--dsw-radius-sm, 7px);
  background: var(--dsw-alias-bg-layer-2, #232326);
  color: var(--dsw-alias-label-secondary, #c4c4c4); }
.ns-muted { color: var(--dsw-alias-label-tertiary, #8b8b8b); font-size:12px; }
.ns-err { color: var(--dsw-alias-state-error-primary, #e5484d); font-size:12px;
  white-space:pre-wrap; margin-top:8px; }
.ns-chaps { display:flex; flex-wrap:wrap; gap:6px; }
.ns-chap { font-size:11.5px; padding:5px 9px; border-radius: var(--dsw-radius-sm, 7px);
  cursor:pointer; border:1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.12));
  background:transparent; color:inherit; font-family:inherit;
  display:inline-flex; align-items:baseline; gap:5px; line-height:1.2; }
.ns-chap:hover { background: color-mix(in srgb, var(--dsw-alias-label-primary, #fff) 9%, transparent); }
.ns-chap.ns-final { border-color: color-mix(in srgb, #30a46c 50%, transparent); }
.ns-chap .ns-chap-n { font-variant-numeric: tabular-nums; font-weight:600; }
.ns-chap .ns-chap-w { font-size:10px; opacity:.62; font-variant-numeric: tabular-nums; }

/* ── 设定问卷（新建书弹窗内可展开区）──────────────────── */
.ns-settings-box { border:1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.1));
  border-radius: var(--dsw-radius-md, 10px); padding:12px 14px; margin-bottom:10px;
  background: color-mix(in srgb, var(--dsw-alias-label-primary, #fff) 3%, transparent); }
.ns-settings-box .ns-field:last-child { margin-bottom:0; }

/* ── 可折叠卡标题 ─────────────────────────────────────── */
.ns-h2-toggle { display:flex; align-items:center; gap:6px; cursor:pointer;
  margin:0 0 10px; font-size:12px; font-weight:600; letter-spacing:.4px;
  text-transform:uppercase; color: var(--dsw-alias-label-tertiary, #9a9a9a);
  user-select:none; }
.ns-h2-toggle:hover { color: var(--dsw-alias-label-secondary, #c4c4c4); }
.ns-caret { font-size:9px; width:10px; display:inline-block; }
.ns-h2-summary { text-transform:none; letter-spacing:0; font-weight:400;
  font-size:11px; opacity:.85; margin-left:auto; }

/* 记忆区限高：25 组全展开会把下面的卡片全推走 */
.ns-mem-scroll { max-height:420px; overflow-y:auto; padding-right:4px; }

/* ── 生产进度条（六步）────────────────────────────────── */
.ns-pipe { margin-bottom: 12px; }
.ns-pipe-steps { display:flex; flex-wrap:wrap; gap:6px 4px; align-items:center; }
.ns-pipe-step { display:inline-flex; align-items:center; gap:5px;
  padding:3px 9px 3px 4px; border-radius:999px; font-size:11.5px;
  border:1px solid transparent; }
.ns-pipe-dot { width:15px; height:15px; border-radius:50%; flex:none;
  display:inline-flex; align-items:center; justify-content:center;
  font-size:9.5px; font-weight:700; line-height:1;
  background: color-mix(in srgb, var(--dsw-alias-label-primary, #fff) 10%, transparent);
  color: var(--dsw-alias-label-tertiary, #7d7d7d); }
.ns-pipe-done { color: color-mix(in srgb, #30a46c 82%, var(--dsw-alias-label-primary, #fff)); }
.ns-pipe-done .ns-pipe-dot { background: color-mix(in srgb, #30a46c 26%, transparent); color:#8fe3a6; }
.ns-pipe-cur { color: var(--dsw-alias-label-primary, #fff); font-weight:600;
  background: color-mix(in srgb, var(--dsw-alias-brand-primary, #4d6bfe) 16%, transparent);
  border-color: color-mix(in srgb, var(--dsw-alias-brand-primary, #4d6bfe) 45%, transparent); }
.ns-pipe-cur .ns-pipe-dot { background: var(--dsw-alias-brand-primary, #4d6bfe); color:#fff; }
.ns-pipe-fail { color: var(--dsw-alias-state-error-primary, #d93025); font-weight:600; }
.ns-pipe-fail .ns-pipe-dot { background: color-mix(in srgb, #d93025 28%, transparent); color:#ff9a9a; }
.ns-pipe-meta { display:flex; align-items:center; gap:4px; flex-wrap:wrap;
  font-size:11.5px; margin-top:6px;
  color: var(--dsw-alias-label-secondary, #c4c4c4); }

/* ── 关系/伏笔/书管理/日志 ────────────────────────────── */
.ns-rel-row { display:flex; gap:8px; align-items:center; padding:5px 0;
  font-size:12.5px; border-top:1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.06)); }
.ns-rel-row:first-child { border-top:0; }
.ns-rel-from, .ns-rel-to { color: var(--dsw-alias-label-primary, #e8e8e8); font-weight:600; }
.ns-rel-arrow { color: var(--dsw-alias-label-tertiary, #7d7d7d); }
.ns-rel-kind { color: var(--dsw-alias-brand-primary, #4d6bfe); font-size:11.5px; }
.ns-fs-row { display:flex; gap:8px; align-items:center; padding:5px 0;
  border-top:1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.06)); }
.ns-fs-row:first-of-type { border-top:0; }
.ns-fs-select { flex:0 0 auto; min-width:96px; font-size:11.5px; padding:3px 6px; }
.ns-book-row { display:flex; gap:8px; align-items:center; padding:8px 2px;
  border-top:1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.06)); }
.ns-book-row:first-child { border-top:0; }
.ns-book-n { font-size:13px; font-weight:600;
  color: var(--dsw-alias-label-primary, #e8e8e8); }
.ns-danger-text { color: var(--dsw-alias-state-error-primary, #d93025) !important; }
/* 禁用态必须可见：以前 .ns-mini 没有 :disabled 样式，单本书时删除按钮被
   disabled 却看起来能点，用户以为「点了没反应」。补上灰化+禁止光标。 */
.ns-mini:disabled { opacity:.4; cursor:not-allowed; }
.ns-mini:disabled:hover { background:transparent; }
.ns-log-full { margin:0; padding:12px; border-radius: var(--dsw-radius-sm, 7px);
  background: var(--dsw-alias-bg-layer-2, #232326);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size:11.5px; line-height:1.55; white-space:pre-wrap; word-break:break-word;
  max-height:64vh; overflow:auto;
  color: var(--dsw-alias-label-secondary, #c4c4c4); }

/* ── 编辑器 / 历史 ────────────────────────────────────── */
.ns-attr-row { display:flex; gap:6px; align-items:center; margin-bottom:6px; }
.ns-attr-k { width:120px; flex:0 0 auto; }
.ns-hint { font-size:11.5px; line-height:1.6;
  color: var(--dsw-alias-label-tertiary, #8b8b8b); }
.ns-hist-row { display:flex; gap:10px; align-items:center; padding:7px 2px;
  border-top:1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.07)); }
.ns-hist-row:first-child { border-top:0; }
.ns-hist-reason { font-size:12.5px; color: var(--dsw-alias-label-secondary, #c4c4c4);
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }

/* ── 记忆区 ───────────────────────────────────────────── */
.ns-search { flex:1; min-width:140px; }
.ns-check { display:inline-flex; align-items:center; gap:5px; font-size:11.5px;
  color: var(--dsw-alias-label-tertiary, #9a9a9a); cursor:pointer; user-select:none;
  white-space:nowrap; }
.ns-check input { margin:0; cursor:pointer; }
.ns-mem-group { border-top:1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.07)); }
.ns-mem-group:first-of-type { border-top:0; }
.ns-mem-head { display:flex; align-items:center; gap:8px; padding:7px 2px;
  cursor:pointer; border-radius: var(--dsw-radius-sm, 6px); }
.ns-mem-head:hover { background: var(--dsw-alias-interactive-bg-hover, rgba(255,255,255,.05)); }
.ns-mem-caret { width:10px; font-size:9px; color: var(--dsw-alias-label-tertiary, #7d7d7d); }
.ns-mem-name { font-size:13px; font-weight:600;
  color: var(--dsw-alias-label-primary, #e8e8e8); }
.ns-mem-body { padding:2px 0 8px 20px; display:flex; flex-direction:column; gap:5px; }
.ns-mem-row { display:flex; gap:10px; align-items:baseline; font-size:12px;
  line-height:1.6; }
.ns-mem-attr { flex:0 0 auto; min-width:74px; color: var(--dsw-alias-label-tertiary, #8b8b8b);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size:11px; }
.ns-mem-val { flex:1; min-width:0; color: var(--dsw-alias-label-secondary, #c4c4c4);
  overflow-wrap:anywhere; }
.ns-mini { appearance:none; cursor:pointer; font:inherit; font-size:10.5px;
  padding:1px 7px; border-radius:999px; white-space:nowrap;
  border:1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.14));
  background:transparent; color: var(--dsw-alias-label-tertiary, #8b8b8b); }
.ns-mini:hover { color: var(--dsw-alias-label-primary, #e8e8e8);
  background: var(--dsw-alias-interactive-bg-hover, rgba(255,255,255,.08)); }

/* ── 关系图谱 ─────────────────────────────────────────── */
.ns-graph-wrap { width:100%; border-radius: var(--dsw-radius-md, 10px);
  background: var(--dsw-alias-bg-layer-2, #232326);
  border:1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.08));
  padding:6px; overflow:hidden; }
.ns-graph { width:100%; height:auto; display:block; }
.ns-edge { stroke: var(--dsw-alias-label-tertiary, #7d7d7d); stroke-width:1.1;
  opacity:.45; transition: opacity .15s ease, stroke-width .15s ease; }
.ns-edge-bad { stroke: var(--dsw-alias-state-error-primary, #d93025); }
.ns-edge-good { stroke: var(--dsw-alias-state-success-primary, #30a46c); }
.ns-edge-on { opacity:1; stroke-width:2.2; }
.ns-edge-label { font-size:9.5px; fill: var(--dsw-alias-label-secondary, #c4c4c4);
  paint-order: stroke; stroke: var(--dsw-alias-bg-layer-2, #232326);
  stroke-width:3px; stroke-linejoin:round; }
.ns-node circle { fill: var(--dsw-alias-brand-primary, #4d6bfe);
  stroke: var(--dsw-alias-bg-layer-1, #1b1b1d); stroke-width:2;
  transition: filter .15s ease; }
.ns-node-character circle { fill: var(--dsw-alias-brand-primary, #4d6bfe); }
.ns-node-location circle { fill: var(--dsw-alias-state-success-primary, #30a46c); }
.ns-node-artifact circle { fill: var(--dsw-alias-state-warn-primary, #f5a524); }
.ns-node-ghost circle { fill: transparent;
  stroke: var(--dsw-alias-label-tertiary, #7d7d7d); stroke-dasharray:3 2; }
.ns-node-on circle { filter: brightness(1.25) drop-shadow(0 0 6px currentColor); }
.ns-node-sel circle { stroke: var(--dsw-alias-label-primary, #fff); stroke-width:2.4; }
.ns-node-label { font-size:10px; fill: var(--dsw-alias-label-secondary, #c4c4c4);
  paint-order: stroke; stroke: var(--dsw-alias-bg-layer-2, #232326);
  stroke-width:2.5px; stroke-linejoin:round; pointer-events:none; }
.ns-legend { display:flex; gap:14px; flex-wrap:wrap; margin-top:8px;
  font-size:11px; color: var(--dsw-alias-label-tertiary, #8b8b8b); }
.ns-legend-i::before { content:'●'; margin-right:4px;
  color: var(--dsw-alias-brand-primary, #4d6bfe); }
.ns-legend-i:nth-child(2)::before { color: var(--dsw-alias-state-success-primary, #30a46c); }
.ns-legend-i:nth-child(3)::before { color: var(--dsw-alias-label-tertiary, #7d7d7d); }

.ns-h3 { font-size:12px; font-weight:600; margin:14px 0 8px; padding-bottom:5px;
  border-bottom:1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.08));
  color: var(--dsw-alias-label-tertiary, #9a9a9a); letter-spacing:.3px; }
.ns-h3:first-child { margin-top:0; }
.ns-kv { display:grid; grid-template-columns:auto minmax(0,1fr); gap:6px 14px;
  font-size:12.5px; line-height:1.6; }
.ns-kv-row { display:contents; }
.ns-kv-k { color: var(--dsw-alias-label-tertiary, #8b8b8b); white-space:nowrap; }
.ns-kv-v { color: var(--dsw-alias-label-secondary, #c4c4c4);
  overflow-wrap:anywhere; }

/* 世界观栏（上游）：轻量边框区，跟总纲区视觉分层 */
.ns-worldbar { padding:10px 12px; border-radius: var(--dsw-radius-md, 8px);
  border:1px solid var(--dsw-alias-border-l2);
  background: var(--dsw-alias-bg-layer-1); }
.ns-worldbar .ns-input { font-size:12px; }

/* 模型配置：按 Agent 分组的降级链卡片（学 dsh-llm-fallbacks 的分段选择器） */
.ns-mc-card { border:1px solid var(--dsw-alias-border-l2); border-radius: var(--dsw-radius-md, 8px);
  margin-bottom:10px; background: var(--dsw-alias-bg-layer-1); }
.ns-mc-head { display:flex; align-items:center; gap:8px; padding:10px 12px; cursor:pointer; }
.ns-mc-caret { width:14px; color: var(--dsw-alias-label-tertiary); }
.ns-mc-body { padding:4px 12px 12px; }
.ns-mc-row { display:grid; grid-template-columns:24px minmax(120px,1fr) minmax(140px,1.2fr) 32px 32px 32px;
  gap:6px; align-items:center; margin-bottom:6px; }
.ns-mc-idx { text-align:center; color: var(--dsw-alias-label-tertiary); font-size:12px; }
.ns-mc-sel { font-size:12px; min-width:0; }

/* 空书库引导：别再是一大片空白 */
.ns-empty { padding:8px 2px; max-width:1100px; }
.ns-empty-title { font-size:18px; font-weight:600; margin:0 0 8px;
  color: var(--dsw-alias-label-primary); }
.ns-empty-steps { display:grid; gap:10px; margin:18px 0 4px;
  grid-template-columns:repeat(auto-fit, minmax(200px, 1fr)); }
.ns-empty-step { padding:12px 14px; border-radius: var(--dsw-radius-md, 8px);
  border:1px solid var(--dsw-alias-border-l2);
  background: var(--dsw-alias-bg-layer-1); }
.ns-empty-step strong { display:block; font-size:13px; margin-bottom:6px;
  color: var(--dsw-alias-brand-primary); }

/* ── 中断残件提示条 ───────────────────────────────────── */
.ns-health { display:flex; align-items:center; gap:12px; flex-wrap:wrap;
  padding:10px 14px; margin-bottom:12px;
  border-radius: var(--dsw-radius-md, 10px);
  border:1px solid color-mix(in srgb, var(--dsw-alias-state-warn-primary, #f5a524) 45%, transparent);
  background: color-mix(in srgb, var(--dsw-alias-state-warn-primary, #f5a524) 10%, transparent); }
.ns-health-text { flex:1; min-width:0; font-size:12px; line-height:1.55;
  color: var(--dsw-alias-label-secondary, #c4c4c4); }
.ns-health-text strong { color: var(--dsw-alias-state-warn-primary, #f5a524); }
.ns-health-bad { color: var(--dsw-alias-state-error-primary, #d93025); }

/* ── 总纲区：三版候选卡片 ──────────────────────────────── */
.ns-cands { display:grid; grid-template-columns:repeat(auto-fit, minmax(220px, 1fr));
  gap:10px; }
.ns-cand { border:1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.1));
  border-radius: var(--dsw-radius-md, 10px); padding:10px 12px;
  background: var(--dsw-alias-bg-layer-2, #232326); min-width:0; }
.ns-cand-best { border-color: color-mix(in srgb, var(--dsw-alias-brand-primary, #4d6bfe) 55%, transparent);
  background: color-mix(in srgb, var(--dsw-alias-brand-primary, #4d6bfe) 8%,
    var(--dsw-alias-bg-layer-2, #232326)); }
.ns-cand-head { display:flex; align-items:center; gap:6px; }
.ns-cand-head strong { font-size:16px; font-weight:700; letter-spacing:.5px; }
.ns-cand-angle { font-size:11.5px; line-height:1.5; margin-top:5px;
  color: var(--dsw-alias-label-secondary, #c4c4c4); }
.ns-excerpt { font-size:12px; line-height:1.75; white-space:pre-wrap; margin-top:8px;
  padding:10px 12px; border-radius: var(--dsw-radius-sm, 7px);
  background: var(--dsw-alias-bg-layer-2, #232326);
  color: var(--dsw-alias-label-secondary, #c4c4c4); }

/* ── 进度 hero：突出「下一步」 ───────────────────────────── */
.ns-hero { display:flex; align-items:flex-start; justify-content:space-between;
  gap:18px; flex-wrap:wrap; padding:14px 16px; margin-bottom:12px;
  border-radius: var(--dsw-radius-md, 10px);
  border:1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.08));
  background: linear-gradient(135deg,
    color-mix(in srgb, var(--dsw-alias-brand-primary, #4d6bfe) 9%, transparent),
    transparent 62%); }
.ns-hero-main { min-width:0; }
.ns-hero-label { font-size:11px; letter-spacing:.5px; text-transform:uppercase;
  color: var(--dsw-alias-label-tertiary, #9a9a9a); }
.ns-hero-value { font-size:27px; font-weight:650; line-height:1.2; letter-spacing:-.4px;
  color: var(--dsw-alias-label-primary, #f0f0f0); margin-top:2px;
  font-variant-numeric: tabular-nums; }
.ns-hero-sub { font-size:11.5px; color: var(--dsw-alias-label-tertiary, #8b8b8b);
  margin-top:3px; }
.ns-hero-side { display:flex; gap:20px; flex-wrap:wrap; align-items:flex-end; }
.ns-hero-side .ns-stat .v { font-size:16px; font-weight:600; }
.ns-hero-side .ns-stat .k { font-size:10.5px; }

/* ── 步骤条：一眼看出卡在哪一步 ─────────────────────────── */
.ns-steps { display:flex; align-items:center; gap:0; flex-wrap:wrap; margin-bottom:12px; }
.ns-step-wrap { display:flex; align-items:center; }
.ns-step { display:inline-flex; align-items:center; gap:6px; font-size:12px;
  padding:4px 9px; border-radius:999px; border:1px solid transparent; }
.ns-step-dot { width:16px; height:16px; border-radius:50%; flex:none;
  display:inline-flex; align-items:center; justify-content:center;
  font-size:10px; font-weight:700; line-height:1;
  font-variant-numeric: tabular-nums; }
.ns-step-done { color: color-mix(in srgb, #30a46c 82%, var(--dsw-alias-label-primary, #fff)); }
.ns-step-done .ns-step-dot { background: color-mix(in srgb, #30a46c 26%, transparent);
  color:#8fe3a6; }
.ns-step-current {
  color: var(--dsw-alias-label-primary, #fff);
  background: color-mix(in srgb, var(--dsw-alias-brand-primary, #4d6bfe) 16%, transparent);
  border-color: color-mix(in srgb, var(--dsw-alias-brand-primary, #4d6bfe) 45%, transparent);
  font-weight:600; }
.ns-step-current .ns-step-dot {
  background: var(--dsw-alias-brand-primary, #4d6bfe); color:#fff; }
.ns-step-todo { color: var(--dsw-alias-label-tertiary, #7d7d7d); }
.ns-step-todo .ns-step-dot {
  background: color-mix(in srgb, var(--dsw-alias-label-primary, #fff) 9%, transparent);
  color: var(--dsw-alias-label-tertiary, #7d7d7d); }
.ns-step-line { display:inline-block; width:22px; height:1px; margin:0 2px;
  background: var(--dsw-alias-border-l2, rgba(255,255,255,.12)); }
.ns-step-line-done { background: color-mix(in srgb, #30a46c 48%, transparent); }

/* 「还有 N 条」展开按钮 */
.ns-more { appearance:none; cursor:pointer; font:inherit; font-size:11.5px;
  margin-top:8px; padding:4px 10px; border-radius:999px;
  border:1px dashed var(--dsw-alias-border-l2, rgba(255,255,255,.16));
  background:transparent; color: var(--dsw-alias-label-tertiary, #9a9a9a); }
.ns-more:hover { color: var(--dsw-alias-label-primary, #e8e8e8);
  background: color-mix(in srgb, var(--dsw-alias-label-primary, #fff) 6%, transparent); }
.ns-head-title { min-width:0; }
.ns-overlay { position:fixed; inset:0; z-index:60; display:flex; align-items:center;
  justify-content:center; background: var(--dsw-alias-bg-mask-1, rgba(0,0,0,.45)); padding:24px; }
.ns-modal { width:min(720px, 100%); max-height:84vh; display:flex; flex-direction:column;
  border-radius: var(--dsw-radius-lg, 14px); overflow:hidden;
  background: var(--dsw-alias-bg-layer-3, #2a2a2e);
  border:1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.1)); }
.ns-modal-head { display:flex; align-items:center; gap:10px; padding:12px 16px;
  border-bottom:1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.08)); }
.ns-modal-body { padding:20px 26px; overflow-y:auto; white-space:pre-wrap; line-height:1.9;
  font-size:14px; letter-spacing:.2px; }
.ns-field { display:flex; flex-direction:column; gap:5px; margin-bottom:10px; }
.ns-field label { font-size:11.5px; color: var(--dsw-alias-label-tertiary, #9a9a9a); }
.ns-input { font:inherit; font-size:12.5px; padding:7px 10px; border-radius: var(--dsw-radius-sm, 7px);
  border:1px solid var(--dsw-alias-border-l2, rgba(255,255,255,.14));
  background: var(--dsw-alias-bg-layer-2, #232326); color:inherit; }

/* ══════════════════════════════════════════════════════════════════
   工坊 v3：双主题三栏工作台（取经 dsh-tavern，路径 A）
   ─ 颜色全部走 --nv-* 语义 token；字面色值只出现在下面两个定义块里。
   ─ 浅色=米白纸感，深色=克制墨色，跟随 body[data-ds-dark-theme] 自动切换。
   ─ 中间主栏=章节阅读器（17px / 1.9 / 720px），游戏面板收进右侧折叠栏。
   ─ 只 require('react')，零第三方库、零 npm 依赖。
   ══════════════════════════════════════════════════════════════════ */

/* ① 设计 token（浅色默认） */
.nv-root {
  --nv-font-ui: var(--dsw-font-sans, system-ui, "Microsoft YaHei", "PingFang SC", sans-serif);
  --nv-font-reading: var(--dsw-font-serif, "Songti SC", "STSong", "SimSun", Georgia, serif);
  --nv-fs-meta: 11px;  --nv-fs-small: 12px;  --nv-fs-body: 13px;
  --nv-fs-heading: 15px;  --nv-fs-title: 17px;
  --nv-reading-size: 17px; --nv-reading-leading: 1.9; --nv-reading-width: 720px;
  --nv-fw-normal: 400; --nv-fw-strong: 600;
  --nv-radius: 8px; --nv-radius-lg: 12px; --nv-radius-pill: 999px;
  --nv-gap: 14px; --nv-gap-tight: 8px;
  --nv-nav-w: 232px; --nv-side-w: 328px;
  --nv-ease: cubic-bezier(.23, 1, .32, 1);
  /* 浅色语义色 */
  --nv-bg: #faf7f1; --nv-surface: #fffdf9; --nv-surface-2: #f3ece0;
  --nv-sidebar: #f5efe5;
  --nv-ink: #2c2620; --nv-ink-2: #6a6055; --nv-ink-3: #9b9083;
  --nv-hairline: #e6ddcf; --nv-hairline-strong: #d8ccba;
  --nv-accent: #b0533a; --nv-accent-ink: #8f3f2b; --nv-accent-soft: #f5e6dd;
  --nv-ok: #4a7c59; --nv-ok-soft: #e7f0e6;
  --nv-warn: #b07d2a; --nv-warn-soft: #f6ecd6;
  --nv-danger: #b3453b; --nv-danger-soft: #f7e2df;
  --nv-info: #5a6b8c; --nv-info-soft: #e8ecf3;
  --nv-shadow-ink: rgba(60, 48, 32, .10); --nv-hover: rgba(60, 48, 32, .05);
  --nv-shadow: 0 1px 2px var(--nv-shadow-ink);
  color-scheme: light;
}
/* ② 深色覆盖（低灰黑墨色，不用荧光蓝） */
body[data-ds-dark-theme] .nv-root {
  --nv-bg: #191817; --nv-surface: #221f1d; --nv-surface-2: #2b2724;
  --nv-sidebar: #1f1d1b;
  --nv-ink: #e7e1d7; --nv-ink-2: #b3aa9e; --nv-ink-3: #837b70;
  --nv-hairline: #37322e; --nv-hairline-strong: #48413b;
  --nv-accent: #c78a6d; --nv-accent-ink: #e0a888; --nv-accent-soft: #3a2c25;
  --nv-ok: #7fae86; --nv-ok-soft: #26352a;
  --nv-warn: #c9a45f; --nv-warn-soft: #38301f;
  --nv-danger: #d08578; --nv-danger-soft: #3a2724;
  --nv-info: #96a2b8; --nv-info-soft: #282c33;
  --nv-shadow-ink: rgba(0, 0, 0, .35); --nv-hover: rgba(255, 255, 255, .05);
  color-scheme: dark;
}

/* 根容器 */
.nv-root { display:flex; flex-direction:column; height:100%; overflow:hidden;
  font-family: var(--nv-font-ui); font-size: var(--nv-fs-body);
  color: var(--nv-ink); background: var(--nv-bg); }
.nv-root * { box-sizing: border-box; }

/* 顶栏（细，非主视觉） */
.nv-top { display:flex; align-items:center; gap:10px; padding:9px 16px;
  border-bottom:1px solid var(--nv-hairline); background: var(--nv-surface);
  flex:none; }
.nv-top .nv-brand { display:flex; align-items:center; gap:9px; min-width:0; }
.nv-top .nv-sigil { width:26px; height:26px; border-radius:7px; flex:none;
  display:flex; align-items:center; justify-content:center; font-size:14px;
  color: var(--nv-accent-ink); background: var(--nv-accent-soft);
  border:1px solid var(--nv-hairline-strong); }
.nv-top .nv-book { font-size: var(--nv-fs-title); font-weight: var(--nv-fw-strong);
  letter-spacing:.2px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.nv-top .nv-genre { font-size: var(--nv-fs-meta); color: var(--nv-ink-3); }
.nv-top .nv-spacer { flex:1; }
.nv-switch { display:inline-flex; border:1px solid var(--nv-hairline-strong);
  border-radius: var(--nv-radius); overflow:hidden; }
.nv-switch button { font:inherit; font-size: var(--nv-fs-small); padding:4px 11px;
  cursor:pointer; border:none; background:transparent; color: var(--nv-ink-2); }
.nv-switch button.nv-on { background: var(--nv-accent); color: var(--nv-surface); font-weight: var(--nv-fw-strong); }
.nv-btn { appearance:none; cursor:pointer; font:inherit; font-size: var(--nv-fs-small);
  padding:5px 11px; border-radius: var(--nv-radius);
  border:1px solid var(--nv-hairline-strong); background: transparent; color: var(--nv-ink);
  transition: background .12s var(--nv-ease); }
.nv-btn:hover:not(:disabled) { background: var(--nv-hover); }
.nv-btn:disabled { opacity:.45; cursor:default; }
.nv-btn.nv-primary { background: var(--nv-accent); color: var(--nv-surface); border-color:transparent; }
.nv-mini { font:inherit; font-size: var(--nv-fs-meta); padding:2px 8px;
  border-radius:6px; cursor:pointer; border:1px solid var(--nv-hairline-strong);
  background:transparent; color: var(--nv-ink-2); }
.nv-mini:hover { background: var(--nv-hover); }
.nv-mini.nv-del { color: var(--nv-danger); border-color: var(--nv-danger); }

/* 三栏栅格
   2026-11-11：撤销上一版的 max-width:1320 + margin:0 auto。
   加限宽后出问题：nv-cols 在 flex 父级里同时有 flex:1 与 width:100%，
   max-width 生效时把整个栅格压到 615px 左右，于是固定宽的左右栏
   吃掉几乎所有空间，中间正文栏被挤成 55px（截图可见中栏几乎没了）。
   原来的写法（不限宽、flex:1 撑满）才是对的，恢复它。 */
.nv-cols { display:grid; grid-template-columns: var(--nv-nav-w) minmax(0,1fr) var(--nv-side-w);
  gap: var(--nv-gap); flex:1; min-height:0; padding: var(--nv-gap);
  align-items:start; overflow:hidden; }
@media (max-width:1180px){
  .nv-cols { grid-template-columns: var(--nv-nav-w) minmax(0,1fr); }
  .nv-side { grid-column: 1 / -1; }
}
@media (max-width:860px){
  .nv-cols { grid-template-columns: 1fr; }
  .nv-nav, .nv-side { grid-column: 1; }
}

/* 左窄栏 */
.nv-nav { height:100%; overflow-y:auto; display:flex; flex-direction:column; gap:14px;
  padding:12px; background: var(--nv-sidebar);
  border:1px solid var(--nv-hairline); border-radius: var(--nv-radius-lg); }
.nv-nav-group { display:flex; flex-direction:column; gap:4px; }
.nv-nav-label { font-size: var(--nv-fs-meta); font-weight: var(--nv-fw-strong);
  letter-spacing:.08em; color: var(--nv-ink-3); text-transform:uppercase;
  margin:2px 4px 5px; }
.nv-nav-item { display:flex; align-items:center; gap:8px; width:100%; text-align:left;
  font:inherit; font-size: var(--nv-fs-small); padding:6px 9px; cursor:pointer;
  border:1px solid transparent; border-radius: var(--nv-radius);
  background:transparent; color: var(--nv-ink-2); }
.nv-nav-item:hover { background: var(--nv-hover); }
.nv-nav-item.nv-on { background: var(--nv-accent-soft); color: var(--nv-accent-ink);
  border-color: var(--nv-hairline-strong); font-weight: var(--nv-fw-strong); }
.nv-nav-item .nv-tag { margin-left:auto; font-size: var(--nv-fs-meta); color: var(--nv-ink-3); }
.nv-nav-chaps { display:flex; flex-wrap:wrap; gap:5px; padding:0 2px; }
.nv-chap { font:inherit; font-size: var(--nv-fs-meta); padding:4px 9px; cursor:pointer;
  border:1px solid var(--nv-hairline-strong); border-radius: var(--nv-radius);
  background:var(--nv-surface); color: var(--nv-ink-2); font-variant-numeric:tabular-nums; }
.nv-chap.nv-on { background: var(--nv-accent); color: var(--nv-surface); border-color:transparent; }
.nv-nav-foot { margin-top:auto; padding-top:10px; border-top:1px solid var(--nv-hairline);
  font-size: var(--nv-fs-meta); color: var(--nv-ink-3); }
.nv-phc { display:flex; align-items:center; gap:7px; font-size: var(--nv-fs-meta);
  color: var(--nv-ink-3); padding:6px 9px; border:1px dashed var(--nv-hairline-strong);
  border-radius: var(--nv-radius); cursor:pointer; background:transparent; }
.nv-phc:hover { background: var(--nv-hover); }

/* 中栏：章节阅读器（★ 第一优先级） */
.nv-main { height:100%; overflow-y:auto; background: var(--nv-surface);
  border:1px solid var(--nv-hairline); border-radius: var(--nv-radius-lg);
  padding: 0 0 40px; }
.nv-reader { max-width: var(--nv-reading-width); margin:0 auto; padding:28px 32px 0; }
.nv-reader-head { display:flex; align-items:baseline; gap:12px; flex-wrap:wrap;
  padding-bottom:14px; margin-bottom:22px; border-bottom:1px solid var(--nv-hairline); }
.nv-reader-head h1 { margin:0; font-family: var(--nv-font-reading);
  font-size: calc(var(--nv-reading-size) + 5px); font-weight: var(--nv-fw-strong);
  letter-spacing:.3px; color: var(--nv-ink); }
.nv-reader-head .nv-chmeta { font-size: var(--nv-fs-meta); color: var(--nv-ink-3); }
.nv-reader-body { font-family: var(--nv-font-reading);
  font-size: var(--nv-reading-size); line-height: var(--nv-reading-leading);
  color: var(--nv-ink); }
.nv-reader-body p { margin:0 0 1.1em; text-align:justify; }
.nv-reader-nav { display:flex; justify-content:space-between; gap:10px;
  max-width: var(--nv-reading-width); margin:30px auto 0; padding:14px 32px 0;
  border-top:1px solid var(--nv-hairline); }
.nv-reader-empty { max-width: var(--nv-reading-width); margin:0 auto; padding:60px 32px;
  text-align:center; color: var(--nv-ink-3); }
.nv-reader-empty h2 { font-family: var(--nv-font-reading); font-size: var(--nv-fs-title);
  font-weight: var(--nv-fw-strong); color: var(--nv-ink-2); margin:0 0 10px; }
.nv-reader-empty p { font-size: var(--nv-fs-body); line-height:1.8; margin:0 0 8px; }
.nv-guide-inline { max-width: var(--nv-reading-width); margin:0 auto; padding:0 32px; }
.nv-guide-card { padding:14px 18px; margin-bottom:20px; border-radius: var(--nv-radius-lg);
  background: var(--nv-surface-2); border:1px solid var(--nv-hairline); }
.nv-guide-card h3 { margin:0 0 8px; font-size: var(--nv-fs-heading); color: var(--nv-ink); }
.nv-guide-card ol { margin:0; padding-left:18px; }
.nv-guide-card li { font-size: var(--nv-fs-small); color: var(--nv-ink-2); line-height:1.85; }

/* 右栏：折叠状态栏（★ 渐进披露） */
.nv-side { height:100%; overflow-y:auto; display:flex; flex-direction:column;
  gap: var(--nv-gap-tight); padding:12px; background: var(--nv-sidebar);
  border:1px solid var(--nv-hairline); border-radius: var(--nv-radius-lg); }
.nv-panel { background: var(--nv-surface); border:1px solid var(--nv-hairline);
  border-radius: var(--nv-radius); overflow:hidden; }
.nv-panel-head { display:flex; align-items:center; gap:8px; width:100%; text-align:left;
  font:inherit; padding:10px 12px; cursor:pointer; border:none; background:transparent;
  color: var(--nv-ink); }
.nv-panel-head:hover { background: var(--nv-hover); }
.nv-panel-head .nv-caret { font-size:9px; width:11px; color: var(--nv-ink-3); }
.nv-panel-head .nv-pt { font-size: var(--nv-fs-heading); font-weight: var(--nv-fw-strong); }
.nv-panel-head .nv-summary { margin-left:auto; font-size: var(--nv-fs-meta);
  color: var(--nv-ink-3); font-variant-numeric:tabular-nums; }
.nv-panel-body { padding:4px 12px 12px; border-top:1px solid var(--nv-hairline); }

/* 面板内：通用卡片/文字 */
.nv-hint { font-size: var(--nv-fs-meta); color: var(--nv-ink-3); line-height:1.6; margin:0 0 10px; }
.nv-chip { font-size: var(--nv-fs-meta); padding:1px 7px; border-radius: var(--nv-radius-pill);
  border:1px solid var(--nv-hairline-strong); color: var(--nv-ink-2); white-space:nowrap; }
.nv-chip.nv-ghost { border-style:dashed; }
.nv-kv { display:flex; gap:8px; font-size: var(--nv-fs-small); margin:4px 0; }
.nv-kv .k { color: var(--nv-ink-3); min-width:56px; }
.nv-kv .v { color: var(--nv-ink); }
.nv-badge { font-size: var(--nv-fs-meta); padding:1px 7px; border-radius: var(--nv-radius-pill);
  font-weight: var(--nv-fw-strong); border:1px solid transparent; }
.nv-b-ok { color: var(--nv-ok); background: var(--nv-ok-soft); }
.nv-b-warn { color: var(--nv-warn); background: var(--nv-warn-soft); }
.nv-b-danger { color: var(--nv-danger); background: var(--nv-danger-soft); }
.nv-b-info { color: var(--nv-info); background: var(--nv-info-soft); }

/* 队伍角色卡 */
.nv-faction { font-size: var(--nv-fs-meta); color: var(--nv-ink-3); letter-spacing:.06em;
  margin:10px 2px 5px; padding-bottom:3px; border-bottom:1px dashed var(--nv-hairline); }
.nv-char { display:flex; align-items:center; gap:9px; width:100%; text-align:left;
  padding:7px 9px; margin-bottom:5px; cursor:pointer; font:inherit;
  background: var(--nv-surface-2); color: var(--nv-ink);
  border:1px solid var(--nv-hairline); border-radius: var(--nv-radius);
  transition: background .12s var(--nv-ease), border-color .12s var(--nv-ease); }
.nv-char:hover { background: var(--nv-hover); }
.nv-char.nv-on { border-color: var(--nv-accent); background: var(--nv-accent-soft); }
.nv-avatar { width:30px; height:30px; flex:none; border-radius:7px;
  display:flex; align-items:center; justify-content:center; font-size:14px;
  background: var(--nv-info-soft); color: var(--nv-info); }
.nv-avatar.nv-item { background: var(--nv-warn-soft); color: var(--nv-warn); }
.nv-avatar.nv-loc { background: var(--nv-ok-soft); color: var(--nv-ok); }
.nv-char-main { min-width:0; flex:1; }
.nv-char-name { font-size: var(--nv-fs-small); font-weight: var(--nv-fw-strong);
  white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.nv-char-meta { font-size: var(--nv-fs-meta); color: var(--nv-ink-3); margin-top:1px; }
.nv-detail-head { display:flex; align-items:center; gap:12px; margin-bottom:10px; }
.nv-detail-head .nv-avatar { width:42px; height:42px; font-size:20px; border-radius:10px; }
.nv-detail-head .nm { font-size: var(--nv-fs-title); font-weight: var(--nv-fw-strong); }
.nv-detail-head .sub { font-size: var(--nv-fs-meta); color: var(--nv-ink-3); margin-top:2px; }
.nv-ledger { display:flex; gap:6px; flex-wrap:wrap; margin:6px 0 2px; }
.nv-ledger .lg { font-size: var(--nv-fs-meta); padding:2px 8px; border-radius:6px;
  background: var(--nv-surface-2); border:1px solid var(--nv-hairline); color: var(--nv-ink-2); }
.nv-grid2 { display:grid; grid-template-columns:1fr 1fr; gap:10px; }
@media (max-width:560px){ .nv-grid2 { grid-template-columns:1fr; } }

/* 装备格子 */
.nv-slots { display:grid; grid-template-columns:repeat(auto-fill,minmax(84px,1fr)); gap:7px; }
.nv-slot { aspect-ratio:1/1; border:1px solid var(--nv-hairline); border-radius: var(--nv-radius);
  background: var(--nv-surface-2); padding:7px; display:flex; flex-direction:column;
  align-items:center; justify-content:center; text-align:center; gap:3px; }
.nv-slot .ico { font-size:18px; color: var(--nv-warn); }
.nv-slot .nm { font-size: var(--nv-fs-meta); color: var(--nv-ink); line-height:1.25;
  max-height:2.5em; overflow:hidden; }
.nv-slot .ow { font-size: var(--nv-fs-meta); color: var(--nv-ink-3); }
.nv-slot.nv-empty { border-style:dashed; opacity:.6; }

/* 时间线 */
.nv-tl { display:flex; flex-direction:column; gap:0; }
.nv-tl-row { display:flex; gap:9px; position:relative; padding-bottom:10px; }
.nv-tl-row:not(:last-child)::before { content:''; position:absolute; left:9px; top:18px;
  bottom:0; width:1px; background: var(--nv-hairline); }
.nv-tl-dot { width:19px; height:19px; flex:none; border-radius:50%; font-size:9px;
  display:flex; align-items:center; justify-content:center; z-index:1;
  background: var(--nv-surface-2); border:1px solid var(--nv-hairline-strong); }
.nv-tl-dot.s-wound { background: var(--nv-danger-soft); border-color: var(--nv-danger); }
.nv-tl-dot.s-gain,.nv-tl-dot.s-equip { background: var(--nv-ok-soft); border-color: var(--nv-ok); }
.nv-tl-dot.s-lose { background: var(--nv-warn-soft); border-color: var(--nv-warn); }
.nv-tl-body { flex:1; min-width:0; }
.nv-tl-ch { font-size: var(--nv-fs-meta); color: var(--nv-ink-3); }
.nv-tl-d { font-size: var(--nv-fs-small); color: var(--nv-ink); line-height:1.5; }
.nv-tl-tag { font-size: var(--nv-fs-meta); padding:1px 6px; border-radius: var(--nv-radius-pill);
  background: var(--nv-info-soft); color: var(--nv-info); margin-left:6px; }

/* 任务日志（状态色，克制） */
.nv-qtabs { display:flex; gap:5px; flex-wrap:wrap; margin-bottom:10px; }
.nv-qtab { font-size: var(--nv-fs-meta); padding:2px 8px; border-radius: var(--nv-radius-pill);
  cursor:pointer; font-family:inherit; border:1px solid var(--nv-hairline-strong);
  background:transparent; color: var(--nv-ink-2); }
.nv-qtab.nv-on { background: var(--nv-accent-soft); color: var(--nv-accent-ink);
  border-color: var(--nv-accent); }
.nv-quest { padding:8px 10px; margin-bottom:6px; border-radius: var(--nv-radius);
  background: var(--nv-surface-2); border-left:3px solid var(--nv-info); }
.nv-quest.q-active { border-left-color: var(--nv-info); }
.nv-quest.q-mentioned { border-left-color: var(--nv-warn); }
.nv-quest.q-resolved { border-left-color: var(--nv-ok); opacity:.8; }
.nv-quest.q-expired { border-left-color: var(--nv-danger); background: var(--nv-danger-soft); }
.nv-quest.q-abandoned { border-left-color: var(--nv-ink-3); opacity:.6; }
.nv-quest .q-top { display:flex; align-items:center; gap:7px; margin-bottom:3px; }
.nv-quest .q-id { font-size: var(--nv-fs-meta); color: var(--nv-ink-3); font-variant-numeric:tabular-nums; }
.nv-quest .q-txt { font-size: var(--nv-fs-small); color: var(--nv-ink); line-height:1.5; }
.nv-quest .q-foot { font-size: var(--nv-fs-meta); color: var(--nv-ink-3); margin-top:4px;
  display:flex; gap:10px; flex-wrap:wrap; }

/* 导演台 */
.nv-desk-summary { font-size: var(--nv-fs-meta); color: var(--nv-ink-2); margin-bottom:8px; }
.nv-plan { padding:8px 10px; margin-bottom:6px; border-radius: var(--nv-radius);
  background: var(--nv-surface-2); border:1px solid var(--nv-hairline); }
.nv-plan.s-pending { border-color: var(--nv-warn); }
.nv-plan.s-applied { border-color: var(--nv-ok); }
.nv-plan .p-top { display:flex; align-items:center; gap:7px; }
.nv-plan .p-kind { font-size: var(--nv-fs-meta); padding:1px 7px; border-radius: var(--nv-radius-pill);
  background: var(--nv-info-soft); color: var(--nv-info); }
.nv-plan .p-status { margin-left:auto; font-size: var(--nv-fs-meta); }
.nv-plan .p-status.ok { color: var(--nv-ok); }
.nv-plan .p-status.no { color: var(--nv-warn); }
.nv-plan .p-detail { font-size: var(--nv-fs-small); color: var(--nv-ink); margin:4px 0; line-height:1.5; }
.nv-plan .p-actions { display:flex; gap:6px; flex-wrap:wrap; margin-top:5px; }
.nv-form { display:flex; flex-direction:column; gap:6px; margin-top:8px;
  padding:10px; border-radius: var(--nv-radius); background: var(--nv-surface-2);
  border:1px solid var(--nv-hairline); }
.nv-form label { font-size: var(--nv-fs-meta); color: var(--nv-ink-2); }
.nv-input, .nv-form select { font:inherit; font-size: var(--nv-fs-small); padding:6px 9px;
  border-radius: var(--nv-radius); border:1px solid var(--nv-hairline-strong);
  background: var(--nv-surface); color: var(--nv-ink); }
.nv-note { font-size: var(--nv-fs-meta); color: var(--nv-ink-3); line-height:1.55; margin-top:8px; }
.nv-row { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
.nv-muted { color: var(--nv-ink-3); font-size: var(--nv-fs-small); }
.nv-err { color: var(--nv-danger); font-size: var(--nv-fs-small); white-space:pre-wrap; margin-top:8px; }

`

    // ---------------------------------------------------------------- store
    //
    // 一个极小的订阅式 store：面板与图标共享同一份数据，避免两处各自
    // 轮询。用 useSyncExternalStore 的等价手写版（不 import 宿主包）。
    function createStore(initial) {
      let value = initial
      const listeners = new Set()
      return {
        get: () => value,
        set(next) {
          value = typeof next === 'function' ? next(value) : next
          for (const listener of listeners) listener()
        },
        subscribe(listener) {
          listeners.add(listener)
          return () => listeners.delete(listener)
        },
      }
    }

    const uiStore = createStore({ open: false, readingChapter: null, creating: false })

    function useUi() {
      const [, force] = useState(0)
      useEffect(() => {
        let alive = true
        const off = uiStore.subscribe(() => {
          if (alive) force(n => n + 1)
        })
        return () => {
          alive = false
          off()
        }
      }, [])
      return uiStore
    }

    // ------------------------------------------------------------- 组件：图标
    function NovelIcon(props) {
      const size = typeof props?.size === 'number' ? props.size : 18
      return h(
        'svg',
        {
          width: size,
          height: size,
          viewBox: '0 0 16 16',
          fill: 'none',
          stroke: 'currentColor',
          strokeWidth: 1.4,
          strokeLinecap: 'round',
          strokeLinejoin: 'round',
          'aria-hidden': 'true',
        },
        // 一本翻开的书：小说工坊的语义，且与 session-suite 的层叠方块区分
        h('path', { key: 'a', d: 'M8 3.4c-1.3-.9-2.9-1.2-4.6-1.1v8.6c1.7-.1 3.3.2 4.6 1.1' }),
        h('path', { key: 'b', d: 'M8 3.4c1.3-.9 2.9-1.2 4.6-1.1v8.6c-1.7-.1-3.3.2-4.6 1.1' }),
        h('path', { key: 'c', d: 'M8 3.4v8.6' }),
      )
    }

    // ------------------------------------------------------- 组件：小件
    function Stat(props) {
      return h(
        'div',
        { className: 'ns-stat' },
        h('div', { className: 'v' }, props.value),
        h('div', { className: 'k' }, props.label),
      )
    }

    function RiskBadge(props) {
      const map = {
        high: ['ns-hi', t('risk.high')],
        medium: ['ns-mid', t('risk.medium')],
        low: ['ns-lo', t('risk.low')],
        normal: ['ns-ok', t('risk.normal')],
      }
      const [cls, text] = map[props.risk] ?? map.normal
      return h('span', { className: `ns-badge ${cls}` }, text)
    }

    function Section(props) {
      // span=true：这张卡横跨整行（图谱/记忆/日志这类横向内容多的）
      // collapsible + defaultOpen：长内容卡可以收起，避免把下面的东西全挤走
      //
      // 为什么需要：图谱固定 420px 高、记忆区 25 组全展开后会占满整屏，
      // 用户想看的「操作」和「章节」被推到很下面。折叠后一屏能看到全部
      // 卡片，需要细节时再展开。
      const cls = props.span ? 'ns-card ns-col-span' : 'ns-card'
      const collapsible = !!props.collapsible
      const [open, setOpen] = useState(props.defaultOpen !== false)

      const titleEl = collapsible
        ? h(
            'h2',
            {
              className: 'ns-h2-toggle',
              onClick: () => setOpen(v => !v),
            },
            h('span', { className: 'ns-caret' }, open ? '▾' : '▸'),
            props.title,
            props.summary
              ? h('span', { className: 'ns-h2-summary' }, props.summary)
              : null,
          )
        : h('h2', null, props.title)

      return h(
        'div',
        { className: cls },
        titleEl,
        collapsible && !open ? null : props.children,
      )
    }

    // --------------------------------------------------- 组件：步骤条
    //
    // 「生成细纲 → 撰写正文 → 质检」是有顺序的，四个同权重的按钮看不出流程，
    // 也看不出卡在哪。步骤条把 nextState（后端算好的三个产物是否存在）
    // 画成 ①②③，一眼定位。
    function StepBar(props) {
      const state = props.state
      const steps = [
        { key: 'outline', label: t('step.outline'), done: !!state?.outline },
        { key: 'draft', label: t('step.draft'), done: !!state?.draft },
        { key: 'final', label: t('step.final'), done: !!state?.final },
      ]
      // 第一个未完成的步骤 = 当前该干的事
      let currentIndex = steps.findIndex(s => !s.done)
      if (currentIndex < 0) currentIndex = steps.length

      return h(
        'div',
        { className: 'ns-steps' },
        ...steps.map((step, index) => {
          const isDone = step.done
          const isCurrent = index === currentIndex
          const cls = isDone ? 'ns-step ns-step-done'
            : isCurrent ? 'ns-step ns-step-current'
            : 'ns-step ns-step-todo'
          return h(
            'div',
            { className: 'ns-step-wrap', key: step.key },
            h(
              'div',
              { className: cls },
              h('span', { className: 'ns-step-dot' },
                isDone ? '✓' : String(index + 1)),
              h('span', { className: 'ns-step-label' }, step.label),
            ),
            index < steps.length - 1
              ? h('span', {
                  // 连线表示「这一步与下一步之间的进度」：只有当前步已完成才点亮
                  className: `ns-step-line${isDone ? ' ns-step-line-done' : ''}`,
                })
              : null,
          )
        }),
      )
    }

    // --------------------------------------------------- 组件：伏笔列表
    //
    // 18 条伏笔全铺开会淹没真正的重点。默认只显示「需要处理」的
    // （高/中风险），其余折叠成一行「还有 N 条」——展开才看全。
    function ForeshadowList(props) {
      const items = props.items ?? []
      const [expanded, setExpanded] = useState(false)

      const urgent = items.filter(f => f.risk === 'high' || f.risk === 'medium')
      const rest = items.filter(f => f.risk !== 'high' && f.risk !== 'medium')
      const visible = expanded ? items : urgent
      const hidden = rest.length

      if (!items.length) {
        return h('div', { className: 'ns-muted' }, t('foreshadow.none'))
      }

      const row = f => h(
        'div',
        { className: 'ns-item', key: f.id },
        h('span', { className: 'ns-code' }, f.id),
        h(RiskBadge, { risk: f.risk }),
        h('span', { className: 'ns-text', title: f.content }, f.content),
        h('span', { className: 'ns-muted' }, t('foreshadow.gap', { n: f.gapChapters })),
      )

      return h(
        'div',
        null,
        urgent.length
          ? h('div', { className: 'ns-list' }, ...urgent.map(row))
          : h('div', { className: 'ns-muted', style: { marginBottom: 6 } },
              t('foreshadow.allClear')),
        hidden > 0
          ? h(
              'button',
              {
                className: 'ns-more',
                onClick: () => setExpanded(v => !v),
              },
              expanded
                ? t('foreshadow.collapse')
                : t('foreshadow.more', { n: hidden }),
            )
          : null,
        // 展开后显示其余（含低风险），但不再重复 urgent
        expanded
          ? h('div', { className: 'ns-list', style: { marginTop: 8 } },
              ...rest.map(row))
          : null,
      )
    }

    // ----------------------------------------------------- 组件：阅读浮层
    function ReaderOverlay() {
      const ui = useUi()
      const state = ui.get()
      const [body, setBody] = useState(null)
      const [error, setError] = useState(null)

      useEffect(() => {
        if (!state.readingChapter) return
        let alive = true
        setBody(null)
        setError(null)
        call({ action: 'read', chapter: state.readingChapter })
          .then(data => {
            if (alive) setBody(data)
          })
          .catch(err => {
            if (alive) setError(err.message)
          })
        return () => {
          alive = false
        }
      }, [state.readingChapter])

      if (!state.readingChapter) return null
      const close = () => ui.set(s => ({ ...s, readingChapter: null }))

      return h(
        'div',
        {
          className: 'ns-overlay',
          onClick: event => {
            if (event.target === event.currentTarget) close()
          },
        },
        h(
          'div',
          { className: 'ns-modal' },
          h(
            'div',
            { className: 'ns-modal-head' },
            h('strong', null, t('reader.title', { n: state.readingChapter })),
            body ? h('span', { className: 'ns-muted' }, t('reader.chars', { n: body.chineseChars })) : null,
            h('span', { style: { flex: 1 } }),
            h('button', { className: 'ns-btn', onClick: close }, t('reader.close')),
          ),
          h(
            'div',
            { className: 'ns-modal-body' },
            error ? h('div', { className: 'ns-err' }, error) : null,
            body ? body.text : error ? null : h('div', { className: 'ns-muted' }, t('panel.loading')),
          ),
        ),
      )
    }

    // ----------------------------------------------------- 组件：新建书表单
    function NewBookOverlay(props) {
      const ui = useUi()
      const state = ui.get()
      const onJob = props?.onJob || null
      const [form, setForm] = useState({ title: '', genre: '', protagonist: '', idea: '', bench: '' })
      // 建书模式（2026-11-10）：默认「从 WorldBook 建书」——世界观是第一输入。
      // 「快速试水」才是旧的手填问卷路径（系统从点子自动生成世界观）。
      const [mode, setMode] = useState('worldbook')
      // 风格预设（2026-11-10）：''=自动（按题材推断）/ power-fantasy / tragedy / suspense
      const [stylePreset, setStylePreset] = useState('')
      const [wbFile, setWbFile] = useState('')
      const [wbList, setWbList] = useState([])
      // 弹窗打开时拉一次可选 WorldBook 列表（下拉选择，不用手打路径）
      useEffect(() => {
        if (!state.creating) return
        let alive = true
        call({ action: 'listWorldBooks' })
          .then(r => { if (alive) setWbList(r?.worldBooks ?? []) })
          .catch(() => { if (alive) setWbList([]) })
        return () => { alive = false }
      }, [state.creating])
      // 设定问卷：默认收起（不填 = 让 AI 决定），想控制再展开
      const [showSettings, setShowSettings] = useState(false)
      const [settings, setSettings] = useState({
        audience: '', length: '', chapterWords: '', style: '',
        protagonistWant: '', protagonistLack: '', notes: '',
      })
      // 多选类：爽点 / 雷点，用逗号分隔输入更省事
      const [hooksText, setHooksText] = useState('')
      const [avoidText, setAvoidText] = useState('')
      const [busy, setBusy] = useState(false)
      const [error, setError] = useState(null)

      if (!state.creating) return null
      const close = () => ui.set(s => ({ ...s, creating: false }))
      const field = key => event => setForm(f => ({ ...f, [key]: event.target.value }))
      const setKey = key => event => setSettings(v => ({ ...v, [key]: event.target.value }))

      const submit = async () => {
        if (!form.title.trim()) {
          setError(t('new.required'))
          return
        }
        setBusy(true)
        setError(null)
        try {
          if (mode === 'worldbook') {
            // 世界观是**第一输入**：书名 + WorldBook 路径（+可选主角）一步建书。
            // 不先填题材/点子问卷 —— 那些从 WorldBook 里抽，避免重复输入、避免
            // 让世界观看起来像「建完书再补进来的第二步」。
            if (!wbFile.trim()) { setError(t('new.needWorldBook')); return }
            // ★ 2026-11-11 架构纠偏：create-from-worldbook 走旧 outline_pipeline
            // （串行串 Agent + 直调 API），已从后端移除。
            // 新流程：建书骨架由 initBook 完成，世界观与总纲在会话里产出后
            // 由会话调 novel_save_outline 存进书库。
            const payload = { ...form, title: form.title.trim() }
            if (stylePreset) payload.stylePreset = stylePreset
            const started = await call({ action: 'initBook', ...payload })
            if (started && started.id && onJob) {
              onJob(started, t('new.title'))
            }
            close()
            alert(t('legacy.worldbookGuide', { file: wbFile.trim() }))
            return
          }
          // 快速试水：旧路径（只填点子，系统自动生成世界观）
          const payload = { ...form }
          if (showSettings) {
            const s2 = {}
            for (const [k, v] of Object.entries(settings)) {
              if (v && String(v).trim()) s2[k] = String(v).trim()
            }
            const hooks = hooksText.split(/[,，、\s]+/).map(x => x.trim()).filter(Boolean)
            const avoid = avoidText.split(/[,，、\s]+/).map(x => x.trim()).filter(Boolean)
            if (hooks.length) s2.hooks = hooks
            if (avoid.length) s2.avoid = avoid
            if (Object.keys(s2).length) payload.settings = s2
          }
          if (stylePreset) payload.stylePreset = stylePreset
          await call({ action: 'initBook', ...payload })
          close()
        } catch (err) {
          setError(err.message)
        } finally {
          setBusy(false)
        }
      }

      const BASIC = [
        ['title', 'new.bookName'],
        ['genre', 'new.genre'],
        ['protagonist', 'new.protagonist'],
        ['idea', 'new.idea'],
        ['bench', 'new.bench'],
      ]
      const EXTRA = [
        ['audience', 'settings.audience'],
        ['length', 'settings.length'],
        ['chapterWords', 'settings.chapterWords'],
        ['style', 'settings.style'],
        ['protagonistWant', 'settings.protagonistWant'],
        ['protagonistLack', 'settings.protagonistLack'],
        ['notes', 'settings.notes'],
      ]

      // 字段渲染器（两种模式共用）
      const inputField = (key, labelKey, placeholderKey) =>
        h('div', { className: 'ns-field', key },
          h('label', null, t(labelKey)),
          h('input', {
            className: 'ns-input',
            value: form[key],
            onChange: field(key),
            placeholder: t(placeholderKey || labelKey),
          }))

      // 模式切换：默认「从 WorldBook 建书」= 世界观是第一输入
      const modeTabs = h('div', { className: 'ns-row', style: { marginBottom: 12, gap: 6 } },
        h('button', {
          className: mode === 'worldbook' ? 'ns-btn ns-primary' : 'ns-btn',
          onClick: () => setMode('worldbook'),
        }, t('new.mode.worldbook')),
        h('button', {
          className: mode === 'quick' ? 'ns-btn ns-primary' : 'ns-btn',
          onClick: () => setMode('quick'),
        }, t('new.mode.quick')),
      )

      // 模式一：从 WorldBook 建书 —— 不填题材/点子（那些从 WorldBook 抽）
      // 路径改成「可选择」：下拉列出 _协作/ 下的候选 md，选中即填入；
      // 下面保留可编辑输入框（自定义路径/手填兜底）。
      const wbPicker = wbList.length
        ? h('div', { className: 'ns-field' },
            h('label', null, t('new.worldBookPick')),
            h('select', {
              className: 'ns-input',
              value: wbList.some(w => w.file === wbFile) ? wbFile : '',
              onChange: e => { if (e.target.value) setWbFile(e.target.value) },
            },
              h('option', { value: '' }, t('new.worldBookPickHint')),
              ...wbList.map(w =>
                h('option', { key: w.file, value: w.file },
                  `${w.dir}/${w.name}`)),
            ),
          )
        : null
      const worldbookBody = h('div', null,
        h('div', { className: 'ns-hint', style: { marginBottom: 12 } },
          t('new.mode.worldbookHint')),
        inputField('title', 'new.bookName'),
        wbPicker,
        h('div', { className: 'ns-field' },
          h('label', null, t('new.worldBookLabel')),
          h('input', {
            className: 'ns-input',
            value: wbFile,
            onChange: e => setWbFile(e.target.value),
            placeholder: t('new.worldBookPlaceholder'),
          })),
        h('div', { className: 'ns-field' },
          h('label', null, t('new.protagonistOptional')),
          h('input', {
            className: 'ns-input',
            value: form.protagonist,
            onChange: field('protagonist'),
            placeholder: t('new.protagonistPlaceholder'),
          })),
      )

      // 模式二：快速试水 —— 旧问卷（系统从点子自动生成世界观）
      const quickBody = h('div', null,
        h('div', { className: 'ns-hint', style: { marginBottom: 12 } },
          t('new.mode.quickHint')),
        ...BASIC.map(([key, labelKey]) => inputField(key, labelKey)),
        // 风格预设（2026-11-10）：决定字数区间 / 每章爽点数 / 调性。
        // 爽文用"番茄快节奏"（2500-3000 字、每章至少 1 个爽点），
        // 悲剧/历史向用"严肃向"（3000-4000 字、不塞爽点）。
        h('div', { className: 'ns-field' },
          h('label', null, t('style.label')),
          h('select', {
            className: 'ns-input',
            value: stylePreset,
            onChange: e => setStylePreset(e.target.value),
          },
            h('option', { value: '' }, t('style.auto')),
            h('option', { value: 'power-fantasy' }, t('style.powerFantasy')),
            h('option', { value: 'tragedy' }, t('style.tragedy')),
            h('option', { value: 'suspense' }, t('style.suspense')),
          ),
          h('div', { className: 'ns-hint', style: { marginTop: 4 } },
            t('style.hint')),
        ),
        h('button', {
          className: 'ns-more',
          style: { marginTop: 4, marginBottom: 10 },
          onClick: () => setShowSettings(v => !v),
        }, showSettings ? t('settings.collapse') : t('settings.expand')),
        showSettings
          ? h('div', { className: 'ns-settings-box' },
              h('div', { className: 'ns-hint', style: { marginBottom: 12 } }, t('settings.hint')),
              ...EXTRA.map(([key, labelKey]) =>
                h('div', { className: 'ns-field', key },
                  h('label', null, t(labelKey)),
                  h('input', {
                    className: 'ns-input', value: settings[key],
                    onChange: setKey(key), placeholder: t(labelKey),
                  }))),
              h('div', { className: 'ns-field' },
                h('label', null, t('settings.hooks')),
                h('input', { className: 'ns-input', value: hooksText,
                  onChange: e => setHooksText(e.target.value),
                  placeholder: t('settings.hooksHint') })),
              h('div', { className: 'ns-field' },
                h('label', null, t('settings.avoid')),
                h('input', { className: 'ns-input', value: avoidText,
                  onChange: e => setAvoidText(e.target.value),
                  placeholder: t('settings.avoidHint') })),
            )
          : h('div', { className: 'ns-hint', style: { marginBottom: 10 } },
              t('settings.autoNote')),
      )

      return h(
        'div',
        {
          className: 'ns-overlay',
          onClick: event => {
            if (event.target === event.currentTarget) close()
          },
        },
        h(
          'div',
          { className: 'ns-modal', style: { width: 'min(560px, 100%)' } },
          h(
            'div',
            { className: 'ns-modal-head' },
            h('strong', null, t('new.title')),
            h('span', { style: { flex: 1 } }),
            h('button', { className: 'ns-btn', onClick: close }, t('new.cancel')),
          ),
          h(
            'div',
            { className: 'ns-modal-body' },
            modeTabs,
            mode === 'worldbook' ? worldbookBody : quickBody,

            error ? h('div', { className: 'ns-err' }, error) : null,
            h(
              'div',
              { className: 'ns-row', style: { marginTop: 6 } },
              h(
                'button',
                { className: 'ns-btn ns-primary', onClick: submit, disabled: busy },
                busy ? t('panel.loading')
                     : mode === 'worldbook' ? t('new.submitWorldbook') : t('new.submit'),
              ),
            ),
          ),
        ),
      )
    }

    // --------------------------------------------------------- 组件：主面板

    /**
     * 面板自己的可调参数。
     *
     * main 槽的 props 不由宿主注入 config（那是别的槽的约定），所以这两项
     * 必须在本地给常量，否则 props?.config 永远 undefined。要改请同时改
     * Host 端 cordis.patch.yml 与这里。
     */
    const AUTO_REFRESH_MS = 15000   // 无任务在跑时的状态轮询间隔
    const LOG_TAIL = 200            // 日志只渲染尾部这么多行，防卡顿

    // ══════════════════════════════════════════════════════════════════
    // 工坊 v3：双主题三栏工作台（小说阅读为主，游戏面板为右侧折叠辅助）
    //
    // 取经 dsh-tavern：中间大块章节阅读器是第一优先级；队伍/装备/任务/导演台
    // 全部收进右侧可折叠面板，默认只显示摘要（渐进披露）。
    // 所有颜色走 --nv-* 语义 token，跟随宿主明暗主题自动切换。
    // 只 require('react')，零第三方库。数据层/service 一律不动。
    // ══════════════════════════════════════════════════════════════════

    const NV_KIND_ICON = {
      wound: '✚', gain: '✦', lose: '◇', status: '◈',
      equip: '▣', foreshadow: '❖', event: '◆',
    }
    const NV_AVATAR = { character: '人', artifact: '宝', location: '地', item: '物', unknown: '?' }
    const NV_FACTION_KEYS = ['protagonist', 'institute', 'corp', 'fog', 'other']

    function nvFaction(name, node) {
      const s = (name || '') + (node?.type || '')
      if (/林渊|主角/.test(s)) return 'protagonist'
      if (/顾轻舟|沈孤鸿|小桃|苏叶|研究所|实习|学员|老师/.test(s)) return 'institute'
      if (/江寒衣|金阙集团|陈默|清理部|大小姐/.test(s)) return 'corp'
      if (/白雾|流放|守墓|江董/.test(s)) return 'fog'
      return 'other'
    }
    function nvQuestClass(st, expired) {
      if (expired) return 'q-expired'
      return ({ active: 'q-active', mentioned: 'q-mentioned',
                resolved: 'q-resolved', abandoned: 'q-abandoned' })[st] || 'q-active'
    }

    // ── 右栏通用折叠面板（★ 渐进披露，默认折叠）──────────────────
    function NvPanel(props) {
      const { id, title, summary, children, defaultOpen } = props
      const [open, setOpen] = useState(!!defaultOpen)
      return h('div', { className: 'nv-panel', key: id },
        h('button', { className: 'nv-panel-head', onClick: () => setOpen(v => !v) },
          h('span', { className: 'nv-caret' }, open ? '▾' : '▸'),
          h('span', { className: 'nv-pt' }, title),
          h('span', { className: 'nv-summary' }, summary || ''),
        ),
        open ? h('div', { className: 'nv-panel-body' }, children) : null,
      )
    }

    // ── 队伍：角色卡列表（点选）──────────────────────────────────
    function Roster(props) {
      const { nodes, selected, onPick } = props
      const chars = (nodes || []).filter(n => n.kind === 'character' || n.ghost)
      const grouped = {}
      for (const k of NV_FACTION_KEYS) grouped[k] = []
      for (const c of chars) grouped[nvFaction(c.name, c)].push(c)
      return h('div', null,
        h('p', { className: 'nv-hint' }, t('game.rosterHint')),
        ...NV_FACTION_KEYS.flatMap(k => {
          const list = grouped[k]
          if (!list.length) return []
          return [
            h('div', { className: 'nv-faction', key: 'f-' + k }, t('game.faction.' + k)),
            ...list.map(c => h('button', {
              key: c.id,
              className: 'nv-char' + (selected && selected.id === c.id ? ' nv-on' : ''),
              onClick: () => onPick(c),
            },
              h('span', { className: 'nv-avatar' }, NV_AVATAR[c.kind] || '人'),
              h('span', { className: 'nv-char-main' },
                h('div', { className: 'nv-char-name' }, c.name),
                h('div', { className: 'nv-char-meta' }, `${t('game.char.last')} 第${c.last || 0}章`),
              ),
              c.ghost ? h('span', { className: 'nv-chip nv-ghost' }, '幽灵') : null,
            )),
          ]
        }),
      )
    }

    // ── 装备格子 ────────────────────────────────────────────────
    function EquipGrid(props) {
      const { artifacts, entityName } = props
      const owned = (artifacts || []).filter(a =>
        (a.owner && a.owner === entityName) ||
        (a.owner && entityName && a.owner.indexOf(entityName) >= 0))
      const slots = owned.length ? owned : [null]
      return h('div', { className: 'nv-slots' },
        ...slots.map((a, i) => a
          ? h('div', { className: 'nv-slot', key: a.id, title: a.description || '' },
              h('div', { className: 'ico' }, '◆'),
              h('div', { className: 'nm' }, a.name),
              h('div', { className: 'ow' }, a.type || '法宝'),
            )
          : h('div', { className: 'nv-slot nv-empty', key: 'e' + i },
              h('div', { className: 'ico' }, '＋'),
              h('div', { className: 'nm' }, t('game.char.equipEmpty')),
            )),
      )
    }

    // ── 事件时间线 ──────────────────────────────────────────────
    function Timeline(props) {
      const { events } = props
      if (!events || !events.length)
        return h('div', { className: 'nv-hint' }, t('game.char.timelineEmpty'))
      return h('div', { className: 'nv-tl' },
        ...events.map(e => h('div', { className: 'nv-tl-row', key: e.id },
          h('div', { className: 'nv-tl-dot s-' + (e.kind || 'status') }, NV_KIND_ICON[e.kind] || '◆'),
          h('div', { className: 'nv-tl-body' },
            h('div', { className: 'nv-tl-ch' }, `第 ${e.chapter} 章`,
              h('span', { className: 'nv-tl-tag' }, e.kind_label || e.kind),
              e.applied ? h('span', { className: 'nv-tl-tag' }, '✓') : null),
            h('div', { className: 'nv-tl-d' }, e.detail),
          ),
        )),
      )
    }

    // ── 角色详情（在队伍面板展开后显示）──────────────────────────
    function CharDetail(props) {
      const { node, game, entityDetail, timeline } = props
      if (!node) return h('p', { className: 'nv-hint' }, t('game.char.pick'))
      const d = entityDetail || {}
      const attrs = node.attrs || {}
      const ledger = []
      if (attrs.失去 || attrs.lose) ledger.push(`失：${attrs.失去 || attrs.lose}`)
      if (attrs.换来 || attrs.gain) ledger.push(`得：${attrs.换来 || attrs.gain}`)
      if (d.ledger) for (const l of d.ledger) ledger.push(l)
      const rels = (game.edges || []).filter(e => e.from === node.name || e.to === node.name)
      const quests = (game.foreshadows || []).filter(f =>
        (f.related || []).indexOf(node.name) >= 0 || (f.content || '').indexOf(node.name) >= 0)
      return h('div', null,
        h('div', { className: 'nv-detail-head' },
          h('div', { className: 'nv-avatar' }, NV_AVATAR[node.kind] || '人'),
          h('div', null,
            h('div', { className: 'nm' }, node.name),
            h('div', { className: 'sub' },
              `${node.type || node.kind} · ${node.status || 'active'}`,
              node.ghost ? ` · ${t('game.char.ghost')}` : ''),
          ),
        ),
        h('div', { className: 'nv-kv' },
          h('span', { className: 'k' }, t('game.char.first')), h('span', { className: 'v' }, `第 ${node.first || 0} 章`)),
        h('div', { className: 'nv-kv' },
          h('span', { className: 'k' }, t('game.char.last')), h('span', { className: 'v' }, `第 ${node.last || 0} 章`)),
        node.description
          ? h('div', { className: 'nv-kv' }, h('span', { className: 'k' }, '档案'), h('span', { className: 'v' }, node.description))
          : null,
        ledger.length ? h('div', { className: 'nv-ledger' },
          ...ledger.map((l, i) => h('span', { className: 'lg', key: i }, l))) : null,
        h('div', { className: 'nv-faction' }, t('game.char.equip')),
        h(EquipGrid, { artifacts: (game.nodes || []).filter(a => a.kind === 'artifact'), entityName: node.name }),
        h('div', { className: 'nv-grid2', style: { marginTop: 10 } },
          h('div', null,
            h('div', { className: 'nv-faction' }, t('game.char.relations')),
            rels.length ? h('div', null, ...rels.map((e, i) =>
              h('div', { className: 'nv-kv', key: i },
                h('span', { className: 'k' }, e.from === node.name ? `→ ${e.to}` : `← ${e.from}`),
                h('span', { className: 'v' }, e.relation))))
              : h('div', { className: 'nv-hint' }, '—'),
          ),
          h('div', null,
            h('div', { className: 'nv-faction' }, t('game.char.quests')),
            quests.length ? h('div', null, ...quests.slice(0, 8).map(q =>
              h('div', { className: 'nv-kv', key: q.id },
                h('span', { className: 'k' }, q.id),
                h('span', { className: 'v' }, (q.content || '').slice(0, 20)))))
              : h('div', { className: 'nv-hint' }, '—'),
          ),
        ),
        h('div', { className: 'nv-faction' }, t('game.char.timeline')),
        h(Timeline, { events: timeline }),
      )
    }

    // ── 任务日志（伏笔三态）──────────────────────────────────────
    function QuestLog(props) {
      const { foreshadows } = props
      const [filter, setFilter] = useState('all')
      const all = foreshadows || []
      const expiredCount = all.filter(f => f.expired).length
      const tabs = [
        ['all', t('game.quest.filterAll')], ['active', t('game.quest.active')],
        ['mentioned', t('game.quest.mentioned')], ['resolved', t('game.quest.resolved')],
        ['expired', `${t('game.quest.expired')} ${expiredCount || ''}`.trim()],
      ]
      const shown = all.filter(f =>
        filter === 'all' ? true : filter === 'expired' ? f.expired : f.status === filter)
      return h('div', null,
        h('div', { className: 'nv-qtabs' },
          ...tabs.map(([k, label]) => h('button', {
            key: k, className: 'nv-qtab' + (filter === k ? ' nv-on' : ''),
            onClick: () => setFilter(k),
          }, label))),
        shown.length ? h('div', null, ...shown.map(f => {
          const cls = nvQuestClass(f.status, f.expired)
          const statusLabel = f.expired ? t('game.quest.expired') : t('game.quest.' + f.status) || f.status
          return h('div', { className: 'nv-quest ' + cls, key: f.id },
            h('div', { className: 'q-top' },
              h('span', { className: 'q-id' }, f.id),
              h('span', { className: 'nv-chip' }, statusLabel),
              f.type ? h('span', { className: 'nv-chip' }, f.type) : null,
            ),
            h('div', { className: 'q-txt' }, f.content),
            h('div', { className: 'q-foot' },
              h('span', null, t('game.quest.planted', { n: f.planted || 0 })),
              h('span', null, t('game.quest.gap', { n: f.gapChapters || 0 })),
              h('span', null, f.revealedToReader ? t('game.quest.revealed') : t('game.quest.hidden')),
            ),
          )
        })) : h('div', { className: 'nv-hint' }, t('game.quest.empty')),
      )
    }

    // ── 导演台（章节级排片 + 对账）───────────────────────────────
    function DirectorDesk(props) {
      const { chapter, game, apiCall, onChanged } = props
      const [showForm, setShowForm] = useState(false)
      const [form, setForm] = useState({ kind: 'wound', entity: '', detail: '', checkWords: '' })
      const [busy, setBusy] = useState(false)
      const [err, setErr] = useState(null)
      const [recon, setRecon] = useState(null)
      const plans = game?.plans || []
      const summary = game?.summary || { total: 0, applied: 0, pending: 0 }
      const kinds = game?.kinds || {}
      const refresh = async () => { await onChanged() }
      const doAdd = async () => {
        if (!form.detail.trim()) { setErr('事件内容不能为空'); return }
        setBusy(true); setErr(null)
        try {
          await apiCall('planAdd', { chapter, kind: form.kind, entity: form.entity.trim(),
                                    detail: form.detail.trim(), checkWords: form.checkWords.trim() })
          setForm({ kind: form.kind, entity: '', detail: '', checkWords: '' })
          setShowForm(false); await refresh()
        } catch (e) { setErr(e.message) } finally { setBusy(false) }
      }
      const doDelete = async id => {
        setBusy(true); setErr(null)
        try { await apiCall('planDelete', { chapter, id }); await refresh() }
        catch (e) { setErr(e.message) } finally { setBusy(false) }
      }
      const doMark = async (id, applied) => {
        setBusy(true); setErr(null)
        try { await apiCall('planSetApplied', { chapter, id, applied }); await refresh() }
        catch (e) { setErr(e.message) } finally { setBusy(false) }
      }
      const doRecon = async () => {
        setBusy(true); setErr(null)
        try {
          const r = await apiCall('planReconcile', { chapter })
          setRecon(r); if (r.checked) await refresh()
        } catch (e) { setErr(e.message) } finally { setBusy(false) }
      }
      return h('div', null,
        h('div', { className: 'nv-desk-summary' }, t('game.desk.subtitle', { n: chapter })),
        h('div', { className: 'nv-row', style: { marginBottom: 8 } },
          h('button', { className: 'nv-btn nv-primary', disabled: busy,
                        onClick: () => setShowForm(v => !v) },
            showForm ? t('game.desk.cancel') : '＋ ' + t('game.desk.add')),
          h('button', { className: 'nv-btn', disabled: busy, onClick: () => void doRecon() },
            busy ? t('game.desk.reconciling') : '⟳ ' + t('game.desk.reconcile')),
        ),
        plans.length ? h('div', null, ...plans.map(p =>
          h('div', { className: 'nv-plan ' + (p.applied ? 's-applied' : 's-pending'), key: p.id },
            h('div', { className: 'p-top' },
              h('span', { className: 'p-kind' }, p.kind_label || kinds[p.kind] || p.kind),
              p.entity_name ? h('span', { className: 'nv-chip' }, p.entity_name) : null,
              h('span', { className: 'p-status ' + (p.applied ? 'ok' : 'no') },
                p.applied ? '✓ ' + t('game.desk.applied') : '○ ' + t('game.desk.pending')),
            ),
            h('div', { className: 'p-detail' }, p.detail),
            h('div', { className: 'p-actions' },
              h('button', { className: 'nv-mini', disabled: busy, onClick: () => void doMark(p.id, !p.applied) },
                p.applied ? t('game.desk.markPending') : t('game.desk.markApplied')),
              h('button', { className: 'nv-mini nv-del', disabled: busy, onClick: () => void doDelete(p.id) },
                t('game.desk.delete')),
            ),
          ))) : h('p', { className: 'nv-hint' }, t('game.desk.empty')),
        showForm ? h('div', { className: 'nv-form' },
          h('label', null, t('game.desk.kind'),
            h('select', { value: form.kind, onChange: e => setForm(f => ({ ...f, kind: e.target.value })) },
              ...(Object.keys(kinds).length ? Object.keys(kinds).map(k => h('option', { key: k, value: k }, kinds[k]))
                : ['wound','gain','lose','status','equip','foreshadow','event'].map(k => h('option', { key: k, value: k }, k))))),
          h('label', null, t('game.desk.entity'),
            h('input', { className: 'nv-input', value: form.entity, placeholder: t('game.desk.entityPh'),
                         onChange: e => setForm(f => ({ ...f, entity: e.target.value })) })),
          h('label', null, t('game.desk.detail'),
            h('input', { className: 'nv-input', value: form.detail, placeholder: t('game.desk.detailPh'),
                         onChange: e => setForm(f => ({ ...f, detail: e.target.value })) })),
          h('label', null, t('game.desk.words'),
            h('input', { className: 'nv-input', value: form.checkWords, placeholder: t('game.desk.wordsPh'),
                         onChange: e => setForm(f => ({ ...f, checkWords: e.target.value })) })),
          h('div', { className: 'nv-row' },
            h('button', { className: 'nv-btn nv-primary', disabled: busy, onClick: () => void doAdd() },
              t('game.desk.submit'))),
        ) : null,
        recon ? h('div', { className: 'nv-note' },
          recon.checked ? t('game.desk.reconDone', { a: recon.summary.applied, t: recon.summary.total, p: recon.summary.pending })
            : t('game.desk.reconFail', { e: recon.error })) : null,
        err ? h('div', { className: 'nv-err' }, err) : null,
        h('div', { className: 'nv-note' }, t('game.desk.injectNote')),
        h('div', { className: 'nv-note' }, t('game.desk.reconNote')),
      )
    }

    // ── 中栏：章节正文阅读器（★ 17px / 1.9 / 720px，第一优先级）──
    function ChapterReader(props) {
      const { chapter, apiCall, onPickChapter, chapterNumbers, guideOpen, onCloseGuide, noBooks } = props
      const [doc, setDoc] = useState(null)
      const [loading, setLoading] = useState(false)
      const [readErr, setReadErr] = useState(null)
      useEffect(() => {
        if (noBooks) { setDoc(null); return }
        let alive = true
        setLoading(true); setReadErr(null)
        ;(async () => {
          try {
            const r = await apiCall('read', { chapter })
            if (alive) setDoc(r)
          } catch (e) { if (alive) { setDoc(null); setReadErr(e.message) } }
          finally { if (alive) setLoading(false) }
        })()
        return () => { alive = false }
      }, [chapter, apiCall, noBooks])

      // 游戏模式保留（用户明确要留：读书方便）。
      // 引导从 4 条压到 2 条：原来第 3、4 条指向的「导演台排片」「创作流水线」
      // 在新架构下已不是主要入口，说太多反而让人以为要先点那些。
      const guide = guideOpen ? h('div', { className: 'nv-guide-inline' },
        h('div', { className: 'nv-guide-card' },
          h('h3', null, '⌘ ' + t('game.guide.title')),
          h('ol', null,
            h('li', null, t('game.guide.1')), h('li', null, t('game.guide.2'))),
          h('div', { className: 'nv-row', style: { marginTop: 8 } },
            h('button', { className: 'nv-btn', onClick: onCloseGuide }, t('game.guide.close'))),
        )) : null

      if (noBooks) {
        return h('div', { className: 'nv-reader-empty' },
          h('h2', null, t('panel.empty')),
          h('p', null, t('panel.emptyHint')),
          guide,
        )
      }
      const paras = (doc?.text || '').split(/\n\s*\n/).filter(s => s.trim())
      const title = (paras[0] || '').replace(/^#+\s*/, '').split('\n')[0] || `第 ${chapter} 章`
      const bodyParas = paras.slice(1)
      const prev = Math.max(1, chapter - 1)
      const hasPrev = chapterNumbers.some(c => c.chapter === prev)
      const hasNext = chapterNumbers.some(c => c.chapter === chapter + 1)

      return h('div', { className: 'nv-reader' },
        guide,
        h('div', { className: 'nv-reader-head' },
          h('h1', null, title),
          h('span', { className: 'nv-chmeta' },
            doc?.chineseChars ? `${(doc.chineseChars / 1000).toFixed(1)}k 字` : '',
            doc?.file ? ` · ${doc.file}` : ''),
        ),
        loading && !doc ? h('div', { className: 'nv-reader-empty' }, h('p', null, t('panel.loading')))
          : readErr ? h('div', { className: 'nv-reader-empty' },
              h('h2', null, `第 ${chapter} 章`),
              h('p', null, readErr),
              h('p', null, '可用顶部「创作流水线」→ 全流程 先产出这一章。'))
          : bodyParas.length
            ? h('div', { className: 'nv-reader-body' },
                ...bodyParas.map((s, i) => h('p', { key: i }, s.replace(/\n/g, ' '))))
            : h('div', { className: 'nv-reader-empty' },
                h('h2', null, `第 ${chapter} 章`),
                h('p', null, '这一章还没有正文。切到「创作流水线」→ 全流程 生成。')),
        h('div', { className: 'nv-reader-nav' },
          h('button', { className: 'nv-btn', disabled: !hasPrev, onClick: () => onPickChapter(prev) },
            '‹ ' + `第 ${prev} 章`),
          h('span', { className: 'nv-muted' }, `第 ${chapter} 章`),
          h('button', { className: 'nv-btn', disabled: !hasNext, onClick: () => onPickChapter(chapter + 1) },
            `第 ${chapter + 1} 章` + ' ›'),
        ),
      )
    }

    // ── 左栏：书单 / 模式 / 章节 / 路径C占位 ─────────────────────
    function NvNav(props) {
      const { book, books, chapter, chapterNumbers, onPickChapter, onBack, onSwitchBook,
              onNewBook, onPathC } = props
      const bookList = books?.books || []
      return h('div', { className: 'nv-nav' },
        h('div', { className: 'nv-nav-group' },
          h('div', { className: 'nv-nav-label' }, '书籍'),
          ...bookList.map(b => h('button', {
            key: b.name, className: 'nv-nav-item' + (b.name === book ? ' nv-on' : ''),
            onClick: () => onSwitchBook(b.name),
          }, '· ' + b.name, b.active ? h('span', { className: 'nv-tag' }, '当前') : null)),
          // 2026-11-11：新建书改走 DSH 会话，这里保留一个引导入口
          // （不是表单，点了只弹说明），避免用户找不到"从哪开始"。
          h('button', {
            className: 'nv-nav-item',
            onClick: () => alert(t('empty.howTitle') + '\n\n' + t('empty.howBody')),
          }, '＋ ' + t('book.new')),
        ),
        h('div', { className: 'nv-nav-group' },
          h('div', { className: 'nv-nav-label' }, '模式'),
          h('button', { className: 'nv-nav-item nv-on' }, '● ' + t('mode.game')),
          h('button', { className: 'nv-nav-item', onClick: onBack }, '○ ' + t('mode.pipeline')),
        ),
        h('div', { className: 'nv-nav-group' },
          h('div', { className: 'nv-nav-label' }, '章节'),
          h('div', { className: 'nv-nav-chaps' },
            ...chapterNumbers.map(c => h('button', {
              key: c.chapter,
              className: 'nv-chap' + (c.chapter === chapter ? ' nv-on' : ''),
              onClick: () => onPickChapter(c.chapter),
              title: c.final ? t('chapters.final') : t('chapters.draft'),
            }, String(c.chapter)))),
          chapterNumbers.length ? null : h('span', { className: 'nv-hint' }, t('chapters.empty')),
        ),
        h('div', { className: 'nv-nav-group' },
          h('div', { className: 'nv-nav-label' }, '规划中'),
          h('button', { className: 'nv-phc', onClick: onPathC }, '▢ 对话式改设定（将来）'),
        ),
        h('div', { className: 'nv-nav-foot' }, '小说工坊 v3 · 阅读优先工作台'),
      )
    }

    // ── 主面板：三栏工作台（替代旧 GamePanel）─────────────────────
    function GamePanel(props) {
      const { book, chapter, apiCall, onBack, books, chapters, onSwitchBook,
              onNewBook, onPickChapter, onPathC } = props
      const [game, setGame] = useState(null)
      const [err, setErr] = useState(null)
      const [loading, setLoading] = useState(true)
      const [selected, setSelected] = useState(null)
      const [entityDetail, setEntityDetail] = useState(null)
      const [timeline, setTimeline] = useState([])
      const [guideOpen, setGuideOpen] = useState(true)
      const [readingChapter, setReadingChapter] = useState(chapter)

      const chapterNumbers = useMemo(() => {
        const set = new Map()
        for (const c of chapters || []) {
          const prev = set.get(c.chapter) ?? { chapter: c.chapter, final: false, draft: false }
          if (c.kind === 'final') prev.final = true
          if (c.kind === 'draft') prev.draft = true
          set.set(c.chapter, prev)
        }
        return [...set.values()].sort((a, b) => a.chapter - b.chapter)
      }, [chapters])
      const noBooks = !!(books && books.books.length === 0)

      const load = useCallback(async () => {
        if (noBooks) { setLoading(false); return }
        try {
          const g = await apiCall('gameState', { chapter })
          setGame(g); setErr(null)
          if (!selected) {
            const first = (g.nodes || []).find(n => n.kind === 'character')
            if (first) setSelected(first)
          }
        } catch (e) { setErr(e.message) }
        finally { setLoading(false) }
      }, [chapter, apiCall, selected, noBooks])
      useEffect(() => { void load() }, [chapter, noBooks]) // eslint-disable-line

      useEffect(() => {
        if (!selected) return
        let alive = true
        ;(async () => {
          if (!selected.ghost) {
            try {
              const d = await apiCall('entity', selected.code ? { code: selected.code } : { name: selected.name })
              if (alive) setEntityDetail(d.entity || null)
            } catch { if (alive) setEntityDetail(null) }
          } else if (alive) setEntityDetail(null)
          try {
            const tl = await apiCall('planTimeline', { entity: selected.name })
            if (alive) setTimeline(tl.events || [])
          } catch { if (alive) setTimeline([]) }
        })()
        return () => { alive = false }
      }, [selected, apiCall])

      const charCount = (game?.nodes || []).filter(n => n.kind === 'character' || n.ghost).length
      const questCount = (game?.foreshadows || []).length
      const activeQuests = (game?.foreshadows || []).filter(f => f.status !== 'resolved' && f.status !== 'abandoned').length
      const s = game?.summary || { total: 0, applied: 0, pending: 0 }

      const top = h('div', { className: 'nv-top' },
        h('div', { className: 'nv-brand' },
          h('span', { className: 'nv-sigil' }, '◈'),
          h('span', { className: 'nv-book' }, book || t('panel.title')),
          h('span', { className: 'nv-genre' }, t('mode.game')),
        ),
        h('span', { className: 'nv-spacer' }),
        h('div', { className: 'nv-switch' },
          h('button', { onClick: onBack }, t('mode.pipeline')),
          h('button', { className: 'nv-on' }, t('mode.game')),
        ),
      )

      const nav = h(NvNav, {
        book, books, chapter: readingChapter, chapterNumbers,
        onPickChapter: n => { setReadingChapter(n); if (onPickChapter) onPickChapter(n) },
        onBack, onSwitchBook, onNewBook, onPathC,
      })

      const main = h('div', { className: 'nv-main' },
        h(ChapterReader, {
          chapter: readingChapter, apiCall, chapterNumbers, noBooks,
          guideOpen, onCloseGuide: () => setGuideOpen(false),
          onPickChapter: n => setReadingChapter(n),
        }),
      )

      const side = h('div', { className: 'nv-side' },
        h(NvPanel, { id: 'roster', title: t('game.roster'), summary: `${charCount} 名` },
          h(Roster, { nodes: game?.nodes || [], selected, onPick: n => {
            setSelected(n); setEntityDetail(null); setTimeline([])
          } }),
          selected ? h('div', { style: { marginTop: 10, paddingTop: 10, borderTop: '1px solid var(--nv-hairline)' } },
            h(CharDetail, { node: selected, game: game || {}, entityDetail, timeline })) : null,
        ),
        h(NvPanel, { id: 'quests', title: t('game.quest.title'), summary: `${activeQuests} 进行中 / ${questCount} 总` },
          h(QuestLog, { foreshadows: game?.foreshadows || [] }),
        ),
        h(NvPanel, { id: 'desk', title: t('game.desk.title'), summary: `第 ${chapter} 章 · 落实 ${s.applied}/${s.total}` },
          h(DirectorDesk, { chapter, game, apiCall, onChanged: async () => { await load() } }),
        ),
        h(NvPanel, { id: 'pathc', title: '对话式改设定', summary: '规划中' },
          h('p', { className: 'nv-hint' },
            '路径 C：用一句话改角色/设定（如「让秦烈更冲动」），Agent 先给方案、确认后写入。'),
          h('button', { className: 'nv-phc', onClick: onPathC }, '▢ 入口占位 · 待导演台跑通后开放'),
        ),
      )

      const body = h('div', { className: 'nv-cols' }, nav, main, side)

      return h('div', { className: 'ns-panel nv-root' },
        h('style', null, CSS),
        top,
        loading && !game && !noBooks
          ? h('div', { className: 'nv-reader-empty' }, h('p', null, t('panel.loading')))
          : err && !noBooks
            ? h('div', { className: 'nv-reader-empty' }, h('p', { className: 'nv-err' }, err), body)
            : body,
      )
    }


    // ── 模式记忆（2026-11-09）：离开时什么模式，再进来还是什么模式 ──
    // 用 localStorage 持久化；纯普通函数，不新增 hook（避免打乱渲染自检
    // 里按序号预置的 state slots）。localStorage 在 DSH WebView 里可用，
    // 读写都 try/catch —— 隐私模式/禁用存储时静默退回「默认游戏模式」。
    const MODE_KEY = 'dsh-novel-studio:mode'
    function readMode() {
      try {
        const v = window.localStorage.getItem(MODE_KEY)
        if (v === 'pipeline') return false
        if (v === 'game') return true
      } catch { /* 存储不可用 → 用默认 */ }
      return true
    }
    function persistMode(isGame) {
      try { window.localStorage.setItem(MODE_KEY, isGame ? 'game' : 'pipeline') }
      catch { /* 忽略：不影响本次会话内的切换 */ }
    }

    function NovelPanel(props) {
      // 默认游戏模式；若上次离开时在流水线，则恢复为流水线（readMode）。
      const [gameMode, setGameModeState] = useState(readMode)
      // 包装 setter：切模式时同步落盘，下次进来能恢复
      const setGameMode = v => { setGameModeState(v); persistMode(v) }
      const [books, setBooks] = useState(null)
      const [status, setStatus] = useState(null)
      const [chapters, setChapters] = useState(null)
      const [book, setBook] = useState('')
      const [error, setError] = useState(null)
      const [loading, setLoading] = useState(true)
      const [job, setJob] = useState(null)
      const [jobError, setJobError] = useState(null)
      const [outlineState, setOutlineState] = useState(null)
      const [hostStale, setHostStale] = useState(false)
      const [health, setHealth] = useState(null)
      const [healthBusy, setHealthBusy] = useState(false)
      const [world, setWorld] = useState(null)
      const [entityDetail, setEntityDetail] = useState(null)
      const [editing, setEditing] = useState(null)
      const [snapshots, setSnapshots] = useState(null)
      const [historyBusy, setHistoryBusy] = useState(false)
      const [relOpen, setRelOpen] = useState(false)
      const [fsOpen, setFsOpen] = useState(false)
      const [bookMgrOpen, setBookMgrOpen] = useState(false)
      const [editBusy, setEditBusy] = useState(false)
      const [logsIndex, setLogsIndex] = useState(null)
      const [viewLog, setViewLog] = useState(null)
      const [factsData, setFactsData] = useState(null)
      const [factsFilter, setFactsFilter] = useState('')
      const [readingDoc, setReadingDoc] = useState(null)
      const [modelCfgOpen, setModelCfgOpen] = useState(false)   // 放在所有原有 state 之后，不打乱自检 slot 序号
      const logRef = useRef(null)
      const cursorRef = useRef(0)
      const failCount = useRef(0)   // 任务轮询连续失败次数（≥3 判定失联并停轮询）
      const ui = useUi()
      const state = ui.get()

      // 首次加载：书单 + 状态 + 章节
      const loadAll = useCallback(
        async targetBook => {
          setLoading(true)
          setError(null)
          try {
            const bookList = await call({ action: 'books' })
            setBooks(bookList)
            const pick =
              targetBook ||
              (bookList.active && bookList.books.some(b => b.name === bookList.active)
                ? bookList.active
                : bookList.books[0]?.name || '')
            setBook(pick)
            if (!pick) {
              setStatus(null)
              setChapters(null)
              setLoading(false)
              return
            }
            const [statusData, chapterData, outlineData, healthData, worldData, factsAll] = await Promise.all([
              call({ action: 'status', book: pick }),
              call({ action: 'chapters', book: pick }),
              call({ action: 'outlineState', book: pick }).catch(err => {
                  if (/unknown action/i.test(err.message)) setHostStale(true)
                  return null
                }),
              call({ action: 'health', book: pick }).catch(() => null),
              call({ action: 'world', book: pick }).catch(() => null),
              call({ action: 'facts', book: pick, limit: 500 }).catch(() => null),
            ])
            setStatus(statusData)
            setOutlineState(outlineData)
          setHealth(healthData)
          setWorld(worldData)
          setFactsData(factsAll)
            setHealth(healthData)
          setWorld(worldData)
          setFactsData(factsAll)
            setWorld(worldData)
            setFactsData(factsAll)
            setChapters(chapterData.chapters ?? [])
          } catch (err) {
            setError(err.message)
          } finally {
            setLoading(false)
          }
        },
        [],
      )

      useEffect(() => {
        void loadAll()
      }, [loadAll])

      // 切书
      const switchBook = useCallback(
        async name => {
          setBook(name)
          try {
            const [statusData, chapterData, outlineData, healthData, worldData, factsAll] = await Promise.all([
              call({ action: 'status', book: name }),
              call({ action: 'chapters', book: name }),
              call({ action: 'outlineState', book: name }).catch(err => {
                  if (/unknown action/i.test(err.message)) setHostStale(true)
                  return null
                }),
              call({ action: 'health', book: name }).catch(() => null),
              call({ action: 'world', book: name }).catch(() => null),
              call({ action: 'facts', book: name, limit: 500 }).catch(() => null),
            ])
            setStatus(statusData)
            setOutlineState(outlineData)
          setHealth(healthData)
          setWorld(worldData)
          setFactsData(factsAll)
            setHealth(healthData)
          setWorld(worldData)
          setFactsData(factsAll)
            setWorld(worldData)
            setFactsData(factsAll)
            setChapters(chapterData.chapters ?? [])
          } catch (err) {
            setError(err.message)
          }
        },
        [],
      )

      // 刷新当前书的状态（不重载书单）
      const refresh = useCallback(async () => {
        if (!book) return
        try {
          // 六个请求一起发。注意：world/facts/health 必须在这里真的被请求，
          // 否则下面 setWorld(worldData)/setFactsData(factsAll) 拿到的是
          // undefined —— 表现就是「图谱和记忆区一会儿消失一会儿出现」：
          // 自动刷新每 15 秒把它们清空，下一次手动加载又填回来。
          const [statusData, chapterData, outlineData, healthData,
                 worldData, factsAll] = await Promise.all([
            call({ action: 'status', book }),
            call({ action: 'chapters', book }),
            call({ action: 'outlineState', book }).catch(err => {
              if (/unknown action/i.test(err.message)) setHostStale(true)
              return null
            }),
            call({ action: 'health', book }).catch(() => null),
            call({ action: 'world', book }).catch(() => null),
            call({ action: 'facts', book, limit: 500 }).catch(() => null),
          ])
          setStatus(statusData)
          setOutlineState(outlineData)
          // health/world/facts 请求失败时保留上一次的数据，不要清空
          if (healthData) setHealth(healthData)
          if (worldData) setWorld(worldData)
          if (factsAll) setFactsData(factsAll)
          setChapters(chapterData.chapters ?? [])
          setError(null)
        } catch (err) {
          setError(err.message)
        }
      }, [book])

      // 重进面板时接管「还在跑」的任务（2026-11-10）
      //
      // 问题：任务在后台跑着，用户切走会话再回来，React 组件重新挂载、
      // job state 丢了 —— 界面显示「还没有运行日志」、进度条消失、
      // 也不会再刷新 outlineState，看起来像"任务没在跑/没生成"。
      // 后端 jobs.json 里有记录，这里主动认领最近一条 running 的任务继续轮询。
      useEffect(() => {
        let alive = true
        call({ action: 'jobList', book })
          .then(async r => {
            if (!alive) return
            const running = (r?.jobs ?? []).find(j => j.status === 'running')
            if (!running?.id) return
            // ★ 必须先探测这个任务是否真的还能查到再接管。
            // 只信 jobList 里的 status 是不够的：Host 重启过、或任务记录是上次
            // 遗留的 running，接管后轮询 jobStatus 会一直抛「找不到任务」，
            // 每 2 秒一次 → 状态错乱甚至白屏（实测踩过）。
            try {
              const probe = await call({ action: 'jobStatus', id: running.id, since: 0 })
              if (!alive || !probe?.id) return
              if (probe.status !== 'running') return   // 已结束，不必接管
              cursorRef.current = 0
              setJob({ ...probe, log: probe.log ?? [] })
            } catch {
              /* 任务已不存在 —— 不接管，界面保持干净的「无任务」状态 */
            }
          })
          .catch(() => { /* Host 旧版没有 jobList，忽略 */ })
        return () => { alive = false }
        // 只在书切换时跑一次；job 变化不重触发（否则会打断正在跑的任务）
        // eslint-disable-next-line react-hooks/exhaustive-deps
      }, [book])

      // 自动刷新：只在没有任务在跑时刷（跑任务时进度已经够频繁了）
      useEffect(() => {
        if (!book) return undefined
        const ms = AUTO_REFRESH_MS
        if (!ms) return undefined
        if (job && job.status === 'running') return undefined
        const timer = setInterval(() => {
          if (!uiStore.get().readingChapter && !uiStore.get().creating) void refresh()
        }, ms)
        return () => clearInterval(timer)
      }, [book, refresh, job])

      // 任务轮询
      useEffect(() => {
        if (!job || job.status !== 'running') return undefined
        let alive = true
        const tick = async () => {
          try {
            const next = await call({
              action: 'jobStatus',
              id: job.id,
              since: cursorRef.current,
            })
            if (!alive) return
            cursorRef.current = next.logCursor ?? cursorRef.current
            setJob(prev => ({
              ...prev,
              ...next,
              log: [...(prev?.log ?? []), ...(next.log ?? [])],
            }))
            if (next.status !== 'running') {
              void refresh()
            }
          } catch (err) {
            if (!alive) return
            // 任务已不存在（Host 重启过 / 记录是遗留的）→ 停止轮询，
            // 否则每 JOB_POLL_MS 抛一次错，界面一直报错且永远不刷新。
            // 连续失败 3 次判定为失联，标记中断并触发一次 refresh。
            failCount.current += 1
            if (failCount.current >= 3) {
              alive = false
              clearInterval(timer)
              setJob(prev => prev
                ? { ...prev, status: 'interrupted', error: err.message }
                : prev)
              void refresh()
              return
            }
            setJobError(err.message)
          }
          // 成功一次就清零
          if (alive) failCount.current = 0
        }
        const timer = setInterval(tick, JOB_POLL_MS)
        failCount.current = 0
        void tick()
        return () => {
          alive = false
          clearInterval(timer)
        }
      }, [job?.id, job?.status, refresh])

      // 日志自动滚到底
      useEffect(() => {
        const el = logRef.current
        if (el) el.scrollTop = el.scrollHeight
      }, [job?.log?.length])

      const startJob = useCallback(
        async (action, chapter) => {
          setJobError(null)
          cursorRef.current = 0
          try {
            const started = await call({ action, book, chapter })
            setJob({ id: started.id, status: 'running', percent: 0, log: [], label: '', step: '' })
          } catch (err) {
            setJobError(err.message)
          }
        },
        [book],
      )

      const cancelJob = useCallback(async () => {
        if (!job?.id) return
        try {
          await call({ action: 'jobCancel', id: job.id })
        } catch (err) {
          setJobError(err.message)
        }
      }, [job?.id])

      // 通用：把后端返回的 job 交给主面板进度条（给新建书弹窗等子组件用）
      const reportJob = useCallback((started, label) => {
        setJobError(null)
        cursorRef.current = 0
        setJob({ id: started.id, status: 'running', percent: 0,
                 log: [], label: label || '', step: '' })
      }, [])

      // 总纲：生成 / 采用
      //
      // ★ 2026-11-11 架构纠偏：插件不再发起 LLM 请求。
      // 总纲生成改到 DSH 会话里做（会话自带上下文压缩与长期记忆，
      // 比插件串行调 API 更快更稳），生成后由会话调 novel_save_outline 存进书库。
      // 这里保留按钮，但改成「引导」而不是「执行」。
      const startOutline = useCallback(async regen => {
        setJobError(null)
        alert(t('legacy.outlineGuide'))
      }, [])

      // 总纲：采用某一版
      //
      // 采用动作本身是纯文件操作（把候选复制成定稿），不需要 LLM，
      // 但卷纲/卷弧生成需要 LLM —— 所以整体改到会话里做。
      const pickOutline = useCallback(async cand => {
        alert(t('legacy.pickGuide', { c: cand }))
      }, [])

      // 统一的后端调用入口，给子组件用（避免它们各自拼 fetch）
      const apiCall = useCallback(async (action, payload = {}) => {
        const r = await call({ action, book, ...payload })
        return r
      }, [book])

      // 编辑保存后：重读世界状态/事实/状态（图谱与记忆区要跟着变）
      const reloadAfterEdit = useCallback(async () => {
        setEditing(null)
        setEntityDetail(null)
        await refresh()
        try {
          const [w, f, hlt] = await Promise.all([
            call({ action: 'world', book }).catch(() => null),
            call({ action: 'facts', book, limit: 500 }).catch(() => null),
            call({ action: 'health', book }).catch(() => null),
          ])
          setWorld(w)
          setFactsData(f)
          setHealth(hlt)
        } catch { /* 刷新失败不阻塞 */ }
      }, [book, refresh])

      const openHistory = useCallback(async () => {
        try {
          const r = await call({ action: 'snapshots', book })
          setSnapshots(r.snapshots ?? [])
        } catch (err) {
          setJobError(err.message)
        }
      }, [book])

      const doRestore = useCallback(async stamp => {
        if (!confirm(t('history.confirm', { s: stamp }))) return
        setHistoryBusy(true)
        try {
          await call({ action: 'restore', book, stamp })
          setSnapshots(null)
          await reloadAfterEdit()
        } catch (err) {
          setJobError(err.message)
        } finally {
          setHistoryBusy(false)
        }
      }, [book, reloadAfterEdit])

      // 关系：增 / 删
      const saveRelation = useCallback(async rel => {
        setEditBusy(true)
        try {
          await call({ action: 'editRelation', book, op: 'upsert', ...rel })
          await reloadAfterEdit()
        } catch (err) {
          setJobError(err.message)
        } finally {
          setEditBusy(false)
        }
      }, [book, reloadAfterEdit])

      const deleteRelation = useCallback(async code => {
        if (!confirm(t('rel.confirmDelete'))) return
        setEditBusy(true)
        try {
          await call({ action: 'editRelation', book, op: 'delete', code })
          await reloadAfterEdit()
        } catch (err) {
          setJobError(err.message)
        } finally {
          setEditBusy(false)
        }
      }, [book, reloadAfterEdit])

      // 伏笔：批量改状态
      const saveForeshadows = useCallback(async drafts => {
        setEditBusy(true)
        try {
          for (const [code, status] of Object.entries(drafts)) {
            await call({ action: 'editForeshadow', book, code,
                         patch: { status } })
          }
          setFsOpen(false)
          await reloadAfterEdit()
        } catch (err) {
          setJobError(err.message)
        } finally {
          setEditBusy(false)
        }
      }, [book, reloadAfterEdit])

      // 书：切换 / 删除
      const doSwitchBook = useCallback(async name => {
        setEditBusy(true)
        try {
          await call({ action: 'switchBook', name })
          setBookMgrOpen(false)
          await loadAll(name)
        } catch (err) {
          setJobError(err.message)
        } finally {
          setEditBusy(false)
        }
      }, [loadAll])

      const doDeleteBook = useCallback(async (name, purge) => {
        setEditBusy(true)
        try {
          const r = await call({ action: 'deleteBook', book: name,
                                 confirm: name, purge })
          setBookMgrOpen(false)
          setJobError(null)
          await loadAll(r.switchedTo || '')
        } catch (err) {
          setJobError(err.message)
        } finally {
          setEditBusy(false)
        }
      }, [loadAll])

      // 日志：列历史 / 读全文
      //
      // 两个来源合并（2026-11-10）：
      //   1. logsIndex —— <书>/.logs/ 下的原始日志文件（完整、无截断）
      //   2. jobList  —— JobRunner 内存/落盘的任务记录（含中文 label 与状态）
      // 以前只有 (1)，而 logDir 一直没传 → 永远是空列表；现在两者都列，
      // 即使某次任务没留下原始文件，也能从 jobList 看到它跑过。
      const openLogs = useCallback(async () => {
        try {
          const [idx, jobs] = await Promise.all([
            call({ action: 'logsIndex', book }).catch(() => ({ logs: [] })),
            call({ action: 'jobList', book }).catch(() => ({ jobs: [] })),
          ])
          const fromFiles = (idx.logs ?? []).map(f => ({
            jobId: f.jobId || f.id || f.name,
            label: f.label || f.name || f.jobId || f.id,
            status: f.status || 'done',
            startedAt: f.startedAt || f.mtime || 0,
            source: 'file',
          }))
          const haveIds = new Set(fromFiles.map(f => f.jobId))
          const fromJobs = (jobs.jobs ?? [])
            .filter(j => j.id && !haveIds.has(j.id))
            .map(j => ({
              jobId: j.id,
              label: j.label || j.kind || j.id,
              status: j.status,
              startedAt: j.startedAt || 0,
              source: 'job',
            }))
          const merged = [...fromFiles, ...fromJobs]
            .sort((a, b) => (b.startedAt || 0) - (a.startedAt || 0))
            .slice(0, 10)          // 只留最近 10 条，符合"保留近 10 条"的要求
          setLogsIndex(merged)
        } catch (err) {
          setJobError(err.message)
        }
      }, [book])

      const openLogFile = useCallback(async jobId => {
        try {
          const r = await call({ action: 'jobLog', book, jobId })
          setViewLog(r.found ? { jobId, text: (r.lines ?? []).join('\n') } : null)
        } catch (err) {
          setJobError(err.message)
        }
      }, [book])

      // 点图谱节点 → 查该实体详情（属性/关系/伏笔/事实）
      const openEntity = useCallback(async nd => {
        try {
          const args = nd.code
            ? { action: 'entity', book, code: nd.code }
            : { action: 'entity', book, name: nd.name }
          const d = await call(args)
          setEntityDetail(d.entity)
        } catch (err) {
          setJobError(err.message)
        }
      }, [book])

      // 清理中断残件（.part / 空文件）
      const cleanPartials = useCallback(async () => {
        setHealthBusy(true)
        try {
          const r = await call({ action: 'cleanPartials', book })
          setJobError(null)
          const n = (r.removedPartials ?? 0) + (r.removedEmpty ?? 0)
          if (n === 0) setJobError(t('health.nothingCleaned'))
          const h2 = await call({ action: 'health', book }).catch(() => null)
          setHealth(h2)
        } catch (err) {
          setJobError(err.message)
        } finally {
          setHealthBusy(false)
        }
      }, [book])

      // 读总纲类文档（候选/评审/定稿/卷纲），复用阅读弹窗样式
      const openDoc = useCallback(async req => {
        try {
          const doc = await call({
            action: 'readOutline',
            book,
            kind: req.kind,
            cand: req.cand ?? '',
          })
          setReadingDoc(doc)
        } catch (err) {
          setJobError(err.message)
        }
      }, [book])

      // ------------------------------------------------------------- 渲染
      const nextChapter = status?.progress?.nextChapter ?? 1

      // ⚠️ Hooks 铁律：下面这个 useMemo 必须在任何 return 之前调用。
      // 曾经把 `if (gameMode) return ...` 放在它前面 → 默认游戏模式时
      // useMemo 不执行、切回流水线时执行，React 判定「两次渲染 hooks 数量
      // 不一致」直接抛错 → 点「创作流水线」白屏。所有 hooks 必须无条件执行。
      const foreshadowRows = status?.foreshadows ?? []
      const running = job?.status === 'running'
      const finalChapters = (chapters ?? []).filter(c => c.kind === 'final')
      const draftChapters = (chapters ?? []).filter(c => c.kind === 'draft')
      const chapterNumbers = useMemo(() => {
        const set = new Map()
        for (const c of chapters ?? []) {
          const prev = set.get(c.chapter) ?? { chapter: c.chapter, final: false, draft: false }
          if (c.kind === 'final') prev.final = true
          if (c.kind === 'draft') prev.draft = true
          set.set(c.chapter, prev)
        }
        return [...set.values()].sort((a, b) => a.chapter - b.chapter)
      }, [chapters])

      // 工坊 v3：三栏工作台是默认视图，用整块 GamePanel 顶替流水线布局。
      // 放在所有 hooks 之后，避免上面那条「hooks 数量不一致」的白屏。
      //
      // 空书库也照常进工作台：v3 的 ChapterReader 会显示「书库为空」引导，
      // 左栏 NvNav 自带「＋ 新建书」，GamePanel 空库时跳过 gameState 请求，
      // 三处都不会报错。曾经加过 `!noBooks` 守卫把空库回退到旧流水线布局，
      // 结果用户看到的还是旧界面（误以为重构没生效），已移除。
      if (gameMode) {
        return h(GamePanel, {
          book, chapter: nextChapter, apiCall, books, chapters,
          onBack: () => setGameMode(false),
          onSwitchBook: n => void switchBook(n),
          onNewBook: () => alert(t('empty.howTitle') + '\n\n' + t('empty.howBody')),
          onPickChapter: n => ui.set(s => ({ ...s, readingChapter: n })),
          onPathC: () => setJobError('对话式改设定（路径 C）规划中：导演台章节级排片跑通后开放'),
        })
      }

      const head = h(
        'div',
        { className: 'ns-head' },
        h(
          'div',
          { className: 'ns-head-inner' },
          h('div', { className: 'ns-head-title' },
            // 书名做主角：你的心理是「在写这本书」，不是「在用小说工坊」
            h('h1', null, book || t('panel.title')),
            h('div', { className: 'ns-sub' },
              status?.meta?.genre
                ? `${status.meta.genre}${status.meta.protagonist ? ` · ${status.meta.protagonist}` : ''}`
                : t('panel.subtitle')),
          ),
          h('span', { className: 'ns-spacer' }),
          books && books.books.length
            ? h(
                'select',
                {
                  className: 'ns-select',
                  value: book,
                  onChange: event => void switchBook(event.target.value),
                  title: t('book.pick'),
                },
                ...books.books.map(b => h('option', { key: b.name, value: b.name }, b.name)),
              )
            : null,
          h('button', {
            className: 'ns-btn',
            onClick: () => void loadAll(book),
            disabled: loading,
          }, loading ? t('panel.loading') : t('panel.refresh')),
          h('button', {
            className: 'ns-btn',
            onClick: () => void openHistory(),
            title: t('history.title'),
          }, t('history.button')),
          h('button', {
            className: 'ns-btn',
            onClick: () => void openLogs(),
            title: t('logs.title'),
          }, t('logs.button')),
          h('button', {
            className: 'ns-btn',
            onClick: () => setBookMgrOpen(true),
            title: t('bookMgr.title'),
          }, t('bookMgr.button')),
          h('button', {
            className: 'ns-btn',
            onClick: () => setModelCfgOpen(true),
            title: t('modelCfg.title'),
          }, t('modelCfg.button')),
          // 2026-11-11：新建书表单已移除（改走 DSH 会话）。
          // 按钮保留但只弹引导，不再打开 NewBookOverlay。
          h('button', {
            className: 'ns-btn',
            onClick: () => alert(t('empty.howTitle') + '\n\n' + t('empty.howBody')),
            title: t('empty.howTitle'),
          }, t('book.new')),
          h('button', {
            className: 'ns-btn ns-primary',
            onClick: () => setGameMode(true),
            title: t('mode.game'),
          }, '◈ ' + t('mode.game')),
        ),
      )

      if (error) {
        return h(
          'div',
          { className: 'ns-panel' },
          h('style', null, CSS),
          head,
          h(
            'div',
            { className: 'ns-body' },
            h('div', { className: 'ns-err' }, `${t('panel.error')}: ${error}`),
            h('button', {
              className: 'ns-btn',
              style: { marginTop: 10 },
              onClick: () => void loadAll(book),
            }, t('panel.retry')),
          ),
          h(ReaderOverlay, null),
        )
      }

      if (!loading && books && books.books.length === 0) {
        return h(
          'div',
          { className: 'ns-panel' },
          h('style', null, CSS),
          head,
          h(
            'div',
            { className: 'ns-body' },
            h(Section, { title: t('panel.empty'), span: true },
              h(EmptyLibraryPanel, null),
            ),
          ),
          h(ReaderOverlay, null),
        )
      }

      const body = h(
        'div',
        { className: 'ns-body' },
        // 自适应网格：宽屏 3 列、中屏 2 列、窄屏 1 列，
        // 每张卡片填满自己的格子（参照 dsh-context 上下文洞察页）
        h(
        'div',
        { className: 'ns-grid' },

        // ── 进度：突出「下一步」这个唯一行动项，其余降为辅助 ──────────
        h(
          'div',
          { className: 'ns-hero ns-col-span' },
          h(
            'div',
            { className: 'ns-hero-main' },
            h('div', { className: 'ns-hero-label' }, t('progress.next')),
            h('div', { className: 'ns-hero-value' },
              t('progress.nextValue', { n: nextChapter })),
            h('div', { className: 'ns-hero-sub' },
              t('progress.finalShort', { n: status?.progress?.latestChapter ?? 0 })),
          ),
          h(
            'div',
            { className: 'ns-hero-side' },
            h(Stat, {
              value: status?.facts?.current ?? '—',
              label: t('stats.facts'),
            }),
            h(Stat, { value: status?.entities ?? '—', label: t('stats.entities') }),
            h(Stat, {
              value: (status?.foreshadows ?? []).filter(f => f.risk === 'high' || f.risk === 'medium').length,
              label: t('stats.risk'),
            }),
          ),
        ),

        // ── 中断残件提示（干净时不渲染）──────────────────────────
        h(HealthBar, {
          health,
          busy: healthBusy,
          onClean: () => void cleanPartials(),
        }),

        // ── 关系图谱：人物/地点/物品的连接 ────────────────────────
        h(RelationGraph, {
          world,
          span: true,
          onPick: nd => void openEntity(nd),
          onEdit: () => setRelOpen(true),
        }),

        // ── 记忆区：事实库浏览 ────────────────────────────────────
        h(MemorySection, {
          facts: factsData,
          world,
          onEditEntity: name => {
            const nd = (world?.nodes ?? []).find(n => n.name === name)
            setEditing(nd ?? { name, code: '', ghost: true, orphan: true,
                               kind: 'character', type: '', attrs: {} })
          },
          onPickEntity: name => {
            const nd = (world?.nodes ?? []).find(n => n.name === name)
            if (nd) void openEntity(nd)
          },
          onJumpChapter: n => ui.set(s2 => ({ ...s2, readingChapter: n })),
        }),

        // ── 总纲：写新书的第一道门 ────────────────────────────────
        h(OutlineSection, {
          span: true,
          state: outlineState,
          hostStale,
          book,
          running,
          // ★ 必须把 regen 透传下去：写成 () => startOutline() 会把 true 丢掉，
          // 结果「重新生成」走成普通生成 → 后端幂等把已有候选全跳过（实测踩过）。
          onStart: regen => void startOutline(regen),
          onPick: cand => void pickOutline(cand),
          onRead: req => void openDoc(req),
          apiCall,
          onJob: (started, label) => {
            setJobError(null)
            cursorRef.current = 0
            setJob({ id: started.id, status: 'running', percent: 0,
                     log: [], label, step: '' })
          },
        }),

        // ── 步骤条：让「卡在哪一步」一眼可见 ────────────────────────
        h(
          Section,
          { title: `${t('action.title')} · ${t('progress.nextValue', { n: nextChapter })}` },
          h(StepBar, {
            state: status?.progress?.nextState ?? null,
            chapter: nextChapter,
            running,
          }),
          h(
            'div',
            { className: 'ns-row' },
            // ★ 2026-11-11 架构纠偏：插件不再跑串行流水线。
            // 正文写作改到 DSH 会话里（会话自带上下文压缩/长期记忆，
            // 通过 novel_snapshot + novel_save_chapter 读写资产）。
            // 这里保留按钮但改成引导，避免点了没反应。
            h('button', {
              className: 'ns-btn ns-primary',
              onClick: () => alert(t('legacy.pipelineGuide')),
            }, t('action.pipeline')),
            h('button', {
              className: 'ns-btn',
              onClick: () => alert(t('legacy.outlineGuide')),
            }, t('action.outline')),
            h('button', {
              className: 'ns-btn',
              onClick: () => alert(t('legacy.writeGuide')),
            }, t('action.write')),
            h('button', {
              className: 'ns-btn',
              onClick: () => void startJob('check', nextChapter),
            }, t('action.check')),
            running
              ? h('button', { className: 'ns-btn ns-danger', onClick: () => void cancelJob() },
                  t('log.cancel'))
              : null,
          ),
          jobError ? h('div', { className: 'ns-err' }, jobError) : null,
        ),

        // 任务进度与日志
        job
          ? h(
              Section,
              { title: t('log.title'), span: true },
              // 六步进度条自己会画进度条、状态行、消息、百分比，
              // 所以下面不要再写一遍 ns-bar —— 那是它的上一版实现，
              // 留着会显示两条重复的进度条（用户截图里就是这个现象）。
              h(PipelineProgress, { job }),
              job.error ? h('div', { className: 'ns-err' }, job.error) : null,
              h(
                'div',
                { className: 'ns-log', ref: logRef },
                ...(job.log && job.log.length
                  // 只渲染尾部若干行：日志可能上千行，全量渲染会让面板卡。
                  // 注意不能写 slice(-x ?? -200)——`??` 的优先级低于负号，
                  // 那样等价于 slice(-x)，-200 永远不会生效。
                  ? job.log.slice(-LOG_TAIL).map((entry, index) =>
                      h('div', { key: index }, entry.text))
                  : [h('div', { key: 'empty', className: 'ns-muted' }, t('log.empty'))]),
              ),
            )
          : null,

        // 伏笔风险（折叠：默认只显示高/中风险）
        h(
          Section,
          { title: `${t('foreshadow.title')} · ${status?.foreshadows?.length ?? 0}` },
          h('div', { className: 'ns-muted', style: { marginBottom: 8, fontSize: 11 } },
            t('foreshadow.countHint', { n: status?.foreshadows?.length ?? 0 })),
          h(ForeshadowList, { items: status?.foreshadows ?? [] }),
          h('div', { className: 'ns-row', style: { marginTop: 8 } },
            h('button', {
              className: 'ns-mini',
              onClick: () => setFsOpen(true),
            }, t('fs.edit')),
          ),
        ),

        // 待人工裁决
        status?.meta?.pendingDecisions?.length
          ? h(
              Section,
              { title: t('pending.title') },
              h(
                'div',
                { className: 'ns-list' },
                ...status.meta.pendingDecisions.map((text, index) =>
                  h('div', { className: 'ns-item', key: index },
                    h('span', { className: 'ns-code' }, '•'),
                    h('span', { className: 'ns-text' }, text))),
              ),
            )
          : null,

        // 章节（带字数，信息量比只有章号大）
        h(
          Section,
          { title: `${t('chapters.title')} · ${chapterNumbers.length}` },
          chapterNumbers.length
            ? h(
                'div',
                { className: 'ns-chaps' },
                ...chapterNumbers.map(c => {
                  const chars = c.final
                    ? (finalChapters.find(x => x.chapter === c.chapter)?.chineseChars ?? 0)
                    : (draftChapters.find(x => x.chapter === c.chapter)?.chineseChars ?? 0)
                  return h(
                    'button',
                    {
                      key: c.chapter,
                      className: `ns-chap${c.final ? ' ns-final' : ''}`,
                      onClick: () => ui.set(s => ({ ...s, readingChapter: c.chapter })),
                      title: `${c.final ? t('chapters.final') : t('chapters.draft')} · ${t('reader.chars', { n: chars })}`,
                    },
                    h('span', { className: 'ns-chap-n' }, `${c.chapter}`),
                    chars
                      ? h('span', { className: 'ns-chap-w' }, `${(chars / 1000).toFixed(1)}k`)
                      : null,
                  )
                }),
              )
            : h('div', { className: 'ns-muted' }, t('chapters.empty')),
        ),
        ),
      )

      return h(
        'div',
        { className: 'ns-panel' },
        h('style', null, CSS),
        head,
        loading && !status ? h('div', { className: 'ns-body' },
          h('div', { className: 'ns-muted' }, t('panel.loading'))) : body,
        h(ReaderOverlay, null),
        h(DocOverlay, { doc: readingDoc, onClose: () => setReadingDoc(null) }),
        h(EntityOverlay, {
          entity: entityDetail,
          onClose: () => setEntityDetail(null),
          onEdit: ent => setEditing(ent),
        }),
        h(EntityEditor, {
          entity: editing,
          api: apiCall,
          onClose: () => setEditing(null),
          onSaved: () => void reloadAfterEdit(),
          onError: msg => setJobError(msg),
        }),
        relOpen ? h(RelationEditor, {
          rows: world?.edges ?? [],
          busy: editBusy,
          onSave: rel => void saveRelation(rel),
          onDelete: code => void deleteRelation(code),
          onClose: () => setRelOpen(false),
        }) : null,
        fsOpen ? h(ForeshadowEditor, {
          rows: foreshadowRows,
          busy: editBusy,
          onSave: d => void saveForeshadows(d),
          onClose: () => setFsOpen(false),
        }) : null,
        bookMgrOpen ? h(BookManagerOverlay, {
          books: books?.books ?? [],
          active: book,
          busy: editBusy,
          onSwitch: n => void doSwitchBook(n),
          onDelete: (n, p) => void doDeleteBook(n, p),
          onClose: () => setBookMgrOpen(false),
        }) : null,
        modelCfgOpen ? h(ModelConfigOverlay, {
          apiCall,
          onClose: () => setModelCfgOpen(false),
        }) : null,
        logsIndex ? h(LogsOverlay, {
          logs: logsIndex,
          viewed: viewLog,
          onOpen: id => void openLogFile(id),
          onClose: () => { setLogsIndex(null); setViewLog(null) },
        }) : null,
        h(HistoryOverlay, {
          snapshots,
          busy: historyBusy,
          onRestore: stamp => void doRestore(stamp),
          onClose: () => setSnapshots(null),
        }),
      )
    }

    // ── 空书库引导（2026-11-10）──────────────────────────────────────
    // 以前空库只显示一句「书库为空」，正文区一大片空白、没有下一步。
    // 现在给一个明确的「从这里开始」：三步流程 + 主行动按钮 + 世界观上游说明。
    // 独立组件、无内部 hook，不影响 NovelPanel 的 hook 计数。
    // ── 空书库引导（2026-11-11 二改：不再由插件建书）──
    //
    // 用户定案：新建书以后都走 DSH 会话（会话调 novel_save_outline 存世界观，
    // 建书骨架也由会话完成），插件不再提供「新建书」弹窗 —— 那个流程要填
    // 一堆问卷、还绑着已废弃的骨架生成逻辑。
    // 所以这里改成纯引导：告诉用户去哪、说什么。
    function EmptyLibraryPanel() {
      return h(
        'div',
        { className: 'ns-empty' },
        h('h2', { className: 'ns-empty-title' }, t('empty.title')),
        h('p', { className: 'ns-muted', style: { marginBottom: 14 } },
          t('empty.leadNew')),
        h('div', { className: 'ns-empty-steps' },
          h('div', { className: 'ns-empty-step' },
            h('strong', null, t('empty.howTitle')),
            h('div', { className: 'ns-hint' }, t('empty.howBody')))),
        h('div', { className: 'ns-hint', style: { marginTop: 14 } },
          t('empty.afterNote')),
      )
    }

    // ── 世界观栏（方案 A：上游，优先于总纲）──────────────────────────
    // 独立子组件：自己管输入框状态，不占 OutlineSection 的 hook 位，
    // 避免动到渲染自检里按序号预置的 state slots。
    // 两种来源：导入外部 WorldBook md（调研/作家产出）/ 从 book.json 生成。
    function WorldBookBar(props) {
      const { state, apiCall, onJob, onRead, onDone, hostStale } = props
      const [file, setFile] = useState('')
      const [msg, setMsg] = useState(null)
      const [busy, setBusy] = useState(false)
      const [wbList, setWbList] = useState([])
      const [reloadKey, setReloadKey] = useState(0)
      const ready = !!state?.hasWorldBible

      // 拉可选 WorldBook 列表：组件挂载 + 点「刷新」时各拉一次。
      // 之前这里只有手填输入框，调研重新产出母本后用户不知道该填什么路径。
      useEffect(() => {
        let alive = true
        apiCall('listWorldBooks')
          .then(r => { if (alive) setWbList(r?.worldBooks ?? []) })
          .catch(() => { if (alive) setWbList([]) })
        return () => { alive = false }
      }, [apiCall, reloadKey])

      const run = async (action, payload, label) => {
        if (busy) return
        setBusy(true); setMsg(null)
        try {
          const started = await apiCall(action, payload)
          if (started && started.id) {
            onJob(started, label)          // 长任务：交给主面板进度条
          } else {
            setMsg(label)
            if (onDone) onDone()
          }
        } catch (err) {
          setMsg(err.message)
        } finally {
          setBusy(false)
        }
      }
      const doImport = () => {
        if (!file.trim()) { setMsg(t('world.needFile')); return }
        // ★ 2026-11-11 架构纠偏：importWorldBook 走旧 outline_pipeline，已移除。
        // 新做法：把 WorldBook 路径告诉调研会话/作家会话，
        // 由会话读原文后调 novel_save_outline(kind="worldbook") 存进来。
        alert(t('legacy.worldbookGuide', { file: file.trim() }))
      }
      const doGenerate = () => {
        // worldBible 也走旧流水线（直调 API），已移除。
        alert(t('legacy.worldGuide'))
      }

      return h(
        'div',
        { className: 'ns-worldbar', style: { marginBottom: 12 } },
        h('div', { className: 'ns-row', style: { marginBottom: 6 } },
          h('strong', null, t('world.title')),
          h('span', { className: ready ? 'ns-badge ns-ok' : 'ns-badge ns-mid' },
            ready ? t('world.ready') : t('world.missing')),
          h('span', { style: { flex: 1 } }),
          ready && onRead
            ? h('button', { className: 'ns-btn', onClick: () => onRead({ kind: 'worldbible' }) },
                t('world.read'))
            : null,
        ),
        h('div', { className: 'ns-hint', style: { marginBottom: 8 } }, t('world.hint')),
        hostStale
          ? h('div', { className: 'ns-err' }, t('world.stale'))
          : h('div', null,
              // 下拉：直接选工作区里已有的母本（调研重新产出后点刷新即可看到）
              h('div', { className: 'ns-row', style: { flexWrap: 'wrap', gap: 6, marginBottom: 6 } },
                h('select', {
                  className: 'ns-input',
                  style: { flex: '1 1 280px', minWidth: 200 },
                  value: wbList.some(w => w.file === file) ? file : '',
                  onChange: e => { if (e.target.value) setFile(e.target.value) },
                },
                  h('option', { value: '' },
                    wbList.length ? t('world.pickHint') : t('world.noList')),
                  ...wbList.map(w =>
                    h('option', { key: w.file, value: w.file },
                      `${w.dir}/${w.name}（${Math.round(w.chars / 1000)}k）`)),
                ),
                h('button', { className: 'ns-btn', onClick: () => setReloadKey(k => k + 1),
                  title: t('world.reload') }, '⟳'),
              ),
              // 手填路径（自定义位置 / 下拉里没有时）
              h('div', { className: 'ns-row', style: { flexWrap: 'wrap', gap: 6 } },
                h('input', {
                  className: 'ns-input',
                  style: { flex: '1 1 260px', minWidth: 200 },
                  value: file,
                  placeholder: t('world.filePlaceholder'),
                  onChange: e => setFile(e.target.value),
                }),
                h('button', { className: 'ns-btn', disabled: busy, onClick: doImport },
                  t('world.importBtn')),
                h('button', { className: 'ns-btn', disabled: busy, onClick: doGenerate },
                  t('world.generate')),
              ),
            ),
        msg ? h('div', { className: 'ns-hint', style: { marginTop: 6 } }, msg) : null,
      )
    }

    // --------------------------------------------------- 组件：总纲区
    //
    // 「从 0 到有总纲」是写新书的第一步，之前只能在命令行跑。
    // 三个阶段对应三块 UI：
    //   没有候选 → 「生成三版总纲」按钮
    //   有候选没定稿 → 三张卡片（A/B/C）+ 评审推荐高亮 + 「采用」
    //   已定稿 → 显示定稿 + 卷纲入口
    function OutlineSection(props) {
      const { state, book, running, onStart, onPick, onRead, hostStale, span,
              apiCall, onJob } = props
      const [expanded, setExpanded] = useState(null)

      // 世界观栏（上游）：三个渲染分支都放最上面，随时能导入/生成/查看。
      const worldBar = h(WorldBookBar, {
        state, apiCall, onJob, onRead, hostStale,
        onDone: () => {},   // 长任务由进度条统一刷新 outlineState
      })

      // Host 半没有热加载：改了 service.js 要重启 DSH 才生效。
      // 若前端已经认识 outlineState 但 Host 还返回 unknown action，
      // 这里要说清楚「要重启」，而不是永远转圈显示「读取中…」。
      if (hostStale) {
        return h(
          Section,
          { title: t('outline.title'), span },
          h('div', { className: 'ns-err' }, t('outline.hostStale')),
        )
      }

      if (!state) {
        return h(Section, { title: t('outline.title'), span },
          h('div', { className: 'ns-muted' }, t('panel.loading')))
      }

      const cands = state.candidates ?? []
      const anyCand = cands.some(c => c.exists)

      // 2026-11-10 修：判断顺序错了会导致「重新生成后看不到选择」。
      // 原来 hasFinal 分支在「有候选待裁决」前面，而总纲定稿一旦存在就永远为真，
      // 于是重新生成出的新候选被"已定稿"视图挡掉，用户以为没生成/没让选。
      // 新规则：**只要有候选，且候选比定稿新（或还没定稿），就优先显示选择卡**。
      // 定稿时间由后端 finalExcerpt/mtime 提供；这里用 state.candidates 里
      // 是否有 exists + 是否 pendingPick 判断：后端 inspect_outline 现在会带
      // pendingPick（候选比定稿新时为 true）。
      const pendingPick = state.pendingPick != null
        ? !!state.pendingPick
        : (anyCand && !state.hasFinal)     // 兼容旧后端

      // ── 阶段 1：还没生成过 ──
      if (!anyCand && !state.hasFinal) {
        return h(
          Section,
          { title: t('outline.title'), span },
          worldBar,
          h('div', { className: 'ns-muted', style: { marginBottom: 10 } },
            t('outline.noCandHint')),
          h(
            'div',
            { className: 'ns-row' },
            h('button', {
              className: 'ns-btn ns-primary',
              disabled: running,
              onClick: () => onStart(),
            }, running ? t('action.running') : t('outline.generate')),
          ),
        )
      }

      // ── 阶段 3：已定稿（且没有更新待裁决的候选）──
      if (state.hasFinal && !pendingPick) {
        return h(
          Section,
          { title: t('outline.title'), span },
          worldBar,
          h('div', { className: 'ns-row', style: { marginBottom: 8 } },
            h('span', { className: 'ns-badge ns-lo' }, t('outline.finalized')),
            state.hasVolume
              ? h('span', { className: 'ns-badge ns-ok' }, t('outline.hasVolume'))
              : h('span', { className: 'ns-badge ns-mid' }, t('outline.noVolume')),
            h('span', { style: { flex: 1 } }),
            h('button', {
              className: 'ns-btn',
              onClick: () => onRead({ kind: 'final' }),
            }, t('outline.readFinal')),
            state.hasVolume
              ? h('button', {
                  className: 'ns-btn',
                  onClick: () => onRead({ kind: 'volume' }),
                }, t('outline.readVolume'))
              : null,
            // 重新生成三版总纲：定稿后仍要能重来（换世界观/换方向时用）
            h('button', {
              className: 'ns-btn',
              disabled: running,
              title: t('outline.regenHint'),
              onClick: () => onStart(true),
            }, t('outline.regen')),
          ),
          state.finalExcerpt
            ? h('div', { className: 'ns-excerpt' }, state.finalExcerpt.slice(0, 260) + '…')
            : null,
        )
      }

      // ── 阶段 2：有候选，待裁决 ──
      return h(
        Section,
        { title: `${t('outline.title')} · ${t('outline.pickHint')}`, span },
        worldBar,
        state.recommend
          ? h('div', { className: 'ns-muted', style: { marginBottom: 10 } },
              t('outline.recommend', { c: state.recommend }))
          : null,
        h(
          'div',
          { className: 'ns-cands' },
          ...cands.map(c =>
            h(
              'div',
              {
                key: c.id,
                className: `ns-cand${state.recommend === c.id ? ' ns-cand-best' : ''}`,
              },
              h('div', { className: 'ns-cand-head' },
                h('strong', null, c.id),
                state.recommend === c.id
                  ? h('span', { className: 'ns-badge ns-lo' }, t('outline.best'))
                  : null,
                h('span', { style: { flex: 1 } }),
                c.exists
                  ? h('span', { className: 'ns-muted' }, `${(c.chars / 1000).toFixed(1)}k`)
                  : h('span', { className: 'ns-muted' }, t('outline.missing')),
              ),
              h('div', { className: 'ns-cand-angle' }, c.angle),
              h('div', { className: 'ns-row', style: { marginTop: 8 } },
                h('button', {
                  className: 'ns-btn',
                  disabled: !c.exists,
                  onClick: () => onRead({ kind: 'cand', cand: c.id }),
                }, t('outline.readCand')),
                h('button', {
                  className: 'ns-btn ns-primary',
                  disabled: !c.exists || running,
                  onClick: () => onPick(c.id),
                }, t('outline.pick')),
              ),
            ),
          ),
        ),
        state.hasReport
          ? h('button', {
              className: 'ns-more',
              onClick: () => onRead({ kind: 'report' }),
            }, t('outline.readReport'))
          : null,
      )
    }

    // --------------------------------------------------- 组件：文档弹窗
    //
    // 读总纲候选 / 评审报告 / 定稿 / 卷纲。与章节阅读共用 .ns-modal 样式，
    // 但内容是「文档」而不是「章节」，标题也不同。
    function DocOverlay(props) {
      const doc = props.doc
      if (!doc) return null
      const titles = {
        cand: t('doc.candTitle', { c: doc.cand }),
        report: t('doc.reportTitle'),
        final: t('doc.finalTitle'),
        volume: t('doc.volumeTitle'),
        research: t('doc.researchTitle'),
      }
      return h(
        'div',
        {
          className: 'ns-overlay',
          onClick: event => {
            if (event.target === event.currentTarget) props.onClose()
          },
        },
        h(
          'div',
          { className: 'ns-modal', style: { width: 'min(820px, 100%)' } },
          h(
            'div',
            { className: 'ns-modal-head' },
            h('strong', null, titles[doc.kind] ?? doc.file),
            h('span', { className: 'ns-muted' },
              t('reader.chars', { n: doc.chineseChars })),
            h('span', { style: { flex: 1 } }),
            h('button', { className: 'ns-btn', onClick: props.onClose }, t('reader.close')),
          ),
          h('div', { className: 'ns-modal-body' }, doc.text),
        ),
      )
    }

    // --------------------------------------------------- 组件：健康检查条
    //
    // 取消任务 = SIGKILL，进程来不及清理。这里把后果暴露出来：
    // 有残件/空文件就亮一条黄条，点一下清掉。
    // 干净时不占地方（只渲染 null）。
    function HealthBar(props) {
      const { health, onClean, busy } = props
      if (!health || health.clean) return null

      const total = health.totalIssues ?? 0
      const broken = (health.brokenJson ?? []).length
      return h(
        'div',
        { className: 'ns-health' },
        h('div', { className: 'ns-health-text' },
          h('strong', null, t('health.title')),
          h('span', null, ' ' + t('health.detail', { n: total })),
          broken
            ? h('span', { className: 'ns-health-bad' },
                ' ' + t('health.brokenJson', { n: broken }))
            : null,
        ),
        h('button', {
          className: 'ns-btn',
          disabled: busy,
          onClick: onClean,
        }, busy ? t('panel.loading') : t('health.clean')),
      )
    }

    // --------------------------------------------------- 组件：关系图谱
    //
    // 力导向布局自己算（不引第三方库：插件只能 require('react')）。
    // 算法：Fruchterman-Reingold 的简化版——
    //   1. 斥力：所有节点两两相斥，距离越近越强
    //   2. 引力：有边相连的节点互相吸引
    //   3. 冷却：每轮位移上限递减，避免永远抖动
    // 只跑一次（useMemo），不放进 requestAnimationFrame，省电且结果稳定。
    function layoutGraph(nodes, edges, width, height) {
      const n = nodes.length
      if (!n) return []

      const idx = new Map(nodes.map((nd, i) => [nd.name, i]))
      // 初始位置：圆环铺开，确定性（同样的数据每次画一样，便于对照）
      const pos = nodes.map((nd, i) => {
        const angle = (i / n) * Math.PI * 2
        const radius = Math.min(width, height) * 0.34
        return {
          x: width / 2 + Math.cos(angle) * radius,
          y: height / 2 + Math.sin(angle) * radius,
        }
      })

      const links = []
      for (const e of edges) {
        const a = idx.get(e.from)
        const b = idx.get(e.to)
        if (a === undefined || b === undefined) continue
        links.push([a, b])
      }

      const k = Math.sqrt((width * height) / Math.max(n, 1)) * 0.62
      let temp = width / 8

      for (let iter = 0; iter < 220; iter++) {
        const disp = pos.map(() => ({ x: 0, y: 0 }))

        // 斥力
        for (let i = 0; i < n; i++) {
          for (let j = i + 1; j < n; j++) {
            let dx = pos[i].x - pos[j].x
            let dy = pos[i].y - pos[j].y
            let d2 = dx * dx + dy * dy
            if (d2 < 0.01) {
              // 完全重合时给一个确定性的微小偏移，避免除零
              dx = (i - j) * 0.1 + 0.05
              dy = (j - i) * 0.1 + 0.05
              d2 = dx * dx + dy * dy
            }
            const d = Math.sqrt(d2)
            const force = (k * k) / d
            const ux = dx / d
            const uy = dy / d
            disp[i].x += ux * force
            disp[i].y += uy * force
            disp[j].x -= ux * force
            disp[j].y -= uy * force
          }
        }

        // 引力（只对有边的）
        for (const [a, b] of links) {
          let dx = pos[a].x - pos[b].x
          let dy = pos[a].y - pos[b].y
          const d = Math.max(Math.sqrt(dx * dx + dy * dy), 0.01)
          const force = (d * d) / k
          const ux = dx / d
          const uy = dy / d
          disp[a].x -= ux * force
          disp[a].y -= uy * force
          disp[b].x += ux * force
          disp[b].y += uy * force
        }

        // 向心力：把整体拉回画布中央，防止飘出去。
        //
        // 按度数加权，且权重差距要拉大：斥力会把连接多的节点（主角）
        // 往四周推得更远（它跟谁都连着），如果向心力只是微弱加权，
        // 主角反而比孤立路人更靠边——图看起来完全反直觉。
        // 实测：等权时林渊(度6)离中心 140px，度2 的沈孤鸿只有 62px。
        // 加权到 0.5~3.6 倍后才把主角拽回中心。
        const maxDeg = Math.max(1, ...nodes.map(nd => nd.degree || 0))
        for (let i = 0; i < n; i++) {
          const weight = 0.5 + ((nodes[i].degree || 0) / maxDeg) * 3.1
          disp[i].x += (width / 2 - pos[i].x) * weight
          disp[i].y += (height / 2 - pos[i].y) * weight
        }

        // 按温度限幅移动
        for (let i = 0; i < n; i++) {
          const d = Math.max(Math.sqrt(disp[i].x ** 2 + disp[i].y ** 2), 0.01)
          const limited = Math.min(d, temp)
          pos[i].x += (disp[i].x / d) * limited
          pos[i].y += (disp[i].y / d) * limited
          // 留出边距，别贴边
          pos[i].x = Math.max(56, Math.min(width - 56, pos[i].x))
          pos[i].y = Math.max(40, Math.min(height - 40, pos[i].y))
        }
        temp *= 0.955
      }

      return nodes.map((nd, i) => ({ ...nd, x: pos[i].x, y: pos[i].y }))
    }

    function RelationGraph(props) {
      const { world, onPick, span, onEdit } = props
      const W = 720
      const H = 420
      const [hover, setHover] = useState(null)
      const ui = useUi()
      const state = ui.get()

      const laid = useMemo(() => {
        if (!world) return []
        // 只画有连接的节点 + 所有角色：孤立的路人/地点会把图撑散
        const connected = new Set()
        for (const e of world.edges ?? []) {
          connected.add(e.from)
          connected.add(e.to)
        }
        const keep = (world.nodes ?? []).filter(
          nd => connected.has(nd.name) || nd.kind === 'character',
        )
        return layoutGraph(keep, world.edges ?? [], W, H)
      }, [world])

      if (!world) {
        return h(Section, { title: t('world.title'), span: true },
          h('div', { className: 'ns-muted' }, t('panel.loading')))
      }
      if (!laid.length) {
        return h(Section, { title: t('world.title'), span: true },
          h('div', { className: 'ns-muted' }, t('world.empty')))
      }

      const byName = new Map(laid.map(nd => [nd.name, nd]))
      const radius = nd => (nd.kind === 'character' ? 13 + Math.min(nd.degree, 8) * 1.9 : 9)

      // 边按关系性质着色：敌对红、盟友绿、其它灰
      const edgeClass = relation => {
        if (/敌|仇|对立/.test(relation)) return 'ns-edge-bad'
        if (/盟|善|庇护|信任/.test(relation)) return 'ns-edge-good'
        return 'ns-edge-mid'
      }

      return h(
        Section,
        {
          title: t('world.title'),
          summary: `${laid.length} 节点 / ${(world.edges ?? []).length} 关系`,
          span: true,
          collapsible: true,
          defaultOpen: false,
        },
        h(
          'div',
          { className: 'ns-graph-wrap' },
          h(
            'svg',
            {
              className: 'ns-graph',
              viewBox: `0 0 ${W} ${H}`,
              preserveAspectRatio: 'xMidYMid meet',
            },
            // 先画边，节点压在上面
            ...(world.edges ?? []).map(e => {
              const a = byName.get(e.from)
              const b = byName.get(e.to)
              if (!a || !b) return null
              const midX = (a.x + b.x) / 2
              const midY = (a.y + b.y) / 2
              const active = hover === e.from || hover === e.to
              return h(
                'g',
                { key: e.id || `${e.from}-${e.to}` },
                h('line', {
                  x1: a.x, y1: a.y, x2: b.x, y2: b.y,
                  className: `ns-edge ${edgeClass(e.relation)}${active ? ' ns-edge-on' : ''}`,
                }),
                active
                  ? h('text', {
                      x: midX, y: midY - 4,
                      className: 'ns-edge-label',
                      textAnchor: 'middle',
                    }, e.relation)
                  : null,
              )
            }),
            // 节点
            ...laid.map(nd => {
              const r = radius(nd)
              const cls = [
                'ns-node',
                `ns-node-${nd.kind}`,
                nd.ghost ? 'ns-node-ghost' : '',
                hover === nd.name ? 'ns-node-on' : '',
                state.readingEntity === nd.name ? 'ns-node-sel' : '',
              ].filter(Boolean).join(' ')
              return h(
                'g',
                {
                  key: nd.id || nd.name,
                  className: cls,
                  onMouseEnter: () => setHover(nd.name),
                  onMouseLeave: () => setHover(null),
                  onClick: () => onPick(nd),
                  style: { cursor: 'pointer' },
                },
                h('circle', { cx: nd.x, cy: nd.y, r }),
                h('text', {
                  x: nd.x,
                  y: nd.y + r + 13,
                  textAnchor: 'middle',
                  className: 'ns-node-label',
                }, nd.name),
              )
            }),
          ),
        ),
        h('div', { className: 'ns-legend' },
          onEdit
            ? h('button', { className: 'ns-mini', onClick: onEdit }, t('rel.edit'))
            : null,
          h('span', { className: 'ns-legend-i' }, '角色'),
          h('span', { className: 'ns-legend-i' }, '地点/物品'),
          h('span', { className: 'ns-legend-i' }, '线条粗细=关系'),
          h('span', { className: 'ns-muted' }, t('world.hint')),
        ),
      )
    }

    // --------------------------------------------------- 组件：实体详情
    function EntityOverlay(props) {
      const entity = props.entity
      if (!entity) return null
      const close = props.onClose
      return h(
        'div',
        {
          className: 'ns-overlay',
          onClick: e => { if (e.target === e.currentTarget) close() },
        },
        h(
          'div',
          { className: 'ns-modal', style: { width: 'min(640px, 100%)' } },
          h(
            'div',
            { className: 'ns-modal-head' },
            h('strong', null, entity.name),
            h('span', { className: 'ns-badge ns-ok' }, entity.type || entity.kind),
            h('span', { className: 'ns-muted' },
              t('entity.span', { a: entity.first, b: entity.last })),
            h('span', { style: { flex: 1 } }),
            h('button', {
              className: 'ns-btn',
              onClick: () => props.onEdit(entity),
            }, t('edit.open')),
            h('button', { className: 'ns-btn', onClick: close }, t('reader.close')),
          ),
          h(
            'div',
            { className: 'ns-modal-body', style: { whiteSpace: 'normal' } },

            // 属性
            Object.keys(entity.attrs || {}).length
              ? h('div', { key: 'attrs' },
                  h('h3', { className: 'ns-h3' }, t('entity.attrs')),
                  h('div', { className: 'ns-kv' },
                    ...Object.entries(entity.attrs).map(([k, v]) =>
                      h('div', { className: 'ns-kv-row', key: k },
                        h('span', { className: 'ns-kv-k' }, k),
                        h('span', { className: 'ns-kv-v' }, String(v)))))) 
              : null,

            // 关系
            (entity.relations || []).length
              ? h('div', { key: 'rels' },
                  h('h3', { className: 'ns-h3' }, t('entity.relations')),
                  h('div', { className: 'ns-list' },
                    ...entity.relations.map((r, i) =>
                      h('div', { className: 'ns-item', key: r.code || i },
                        h('span', { className: 'ns-code' }, `${r.from} → ${r.to}`),
                        h('span', { className: 'ns-text' }, r.relation),
                        h('span', { className: 'ns-muted' }, t('entity.chapter', { n: r.chapter })))))) 
              : null,

            // 相关伏笔
            (entity.foreshadows || []).length
              ? h('div', { key: 'fs' },
                  h('h3', { className: 'ns-h3' }, t('entity.foreshadows')),
                  h('div', { className: 'ns-list' },
                    ...entity.foreshadows.map(f =>
                      h('div', { className: 'ns-item', key: f.id },
                        h('span', { className: 'ns-code' }, f.id),
                        h('span', { className: 'ns-text', title: f.content }, f.content),
                        h('span', { className: 'ns-muted' }, t('foreshadow.gap', { n: f.planted })))))) 
              : null,

            // 事实库记录
            (entity.facts || []).length
              ? h('div', { key: 'facts' },
                  h('h3', { className: 'ns-h3' }, t('entity.facts')),
                  h('div', { className: 'ns-list' },
                    ...entity.facts.map((f, i) =>
                      h('div', { className: 'ns-item', key: i },
                        h('span', { className: 'ns-code' }, f.attribute),
                        h('span', { className: 'ns-text' }, f.value),
                        f.current
                          ? h('span', { className: 'ns-badge ns-lo' }, t('entity.current'))
                          : null))))
              : null,
          ),
        ),
      )
    }

    // --------------------------------------------------- 组件：记忆区
    //
    // 你查的是「林渊有哪些设定」，不是「库里第 37 条是什么」，
    // 所以按实体分组而不是平铺列表。
    //
    // 数据里有一半是 appears_in 这种「出现在第几章」的占位事实
    // （35 条里 18 条）。默认隐藏——它们不是设定，是索引噪音。
    function MemorySection(props) {
      const { facts, world, onPickEntity, onJumpChapter, onEditEntity } = props
      const [query, setQuery] = useState('')
      const [typeFilter, setTypeFilter] = useState('')
      const [catFilter, setCatFilter] = useState('')
      const [showPlaceholder, setShowPlaceholder] = useState(false)
      const [collapsed, setCollapsed] = useState({})

      if (!facts) {
        return h(Section, { title: t('memory.title'), span: true },
          h('div', { className: 'ns-muted' }, t('panel.loading')))
      }

      const groups = facts.groups ?? []
      const q = query.trim().toLowerCase()

      const filtered = groups
        .filter(g => {
          if (!showPlaceholder && g.placeholderOnly) return false
          if (typeFilter && g.entityType !== typeFilter) return false
          if (q) {
            const inName = g.entity.toLowerCase().includes(q)
            const inFacts = g.facts.some(
              f => (f.attribute + f.value).toLowerCase().includes(q))
            if (!inName && !inFacts) return false
          }
          if (catFilter) {
            if (!g.facts.some(f => f.category === catFilter)) return false
          }
          return true
        })

      // 应用分类筛选后，只显示匹配的那些事实行
      const shownGroups = filtered.map(g => ({
        ...g,
        facts: catFilter ? g.facts.filter(f => f.category === catFilter) : g.facts,
      }))

      const types = Object.keys(facts.entityTypes ?? {})
      const typeLabel = {
        character: t('memory.typeCharacter'),
        location: t('memory.typeLocation'),
        item: t('memory.typeItem'),
        event: t('memory.typeEvent'),
        relationship: t('memory.typeRelation'),
      }

      const headChildren = [
        h('div', { className: 'ns-row', style: { marginBottom: 10 }, key: 'row' },
          h('input', {
            className: 'ns-input ns-search',
            placeholder: t('memory.search'),
            value: query,
            onChange: e => setQuery(e.target.value),
          }),
          h('select', {
            className: 'ns-select',
            value: typeFilter,
            onChange: e => setTypeFilter(e.target.value),
          },
            h('option', { value: '' }, t('memory.allTypes')),
            ...types.map(ty => h('option', { key: ty, value: ty },
              `${typeLabel[ty] ?? ty} (${facts.entityTypes[ty]})`)),
          ),
          h('select', {
            className: 'ns-select',
            value: catFilter,
            onChange: e => setCatFilter(e.target.value),
          },
            h('option', { value: '' }, t('memory.allCats')),
            h('option', { value: 'mainline' },
              `${t('memory.catMainline')} (${facts.categories?.mainline ?? 0})`),
            h('option', { value: 'subplot' },
              `${t('memory.catSubplot')} (${facts.categories?.subplot ?? 0})`),
            h('option', { value: 'permanent' },
              `${t('memory.catPermanent')} (${facts.categories?.permanent ?? 0})`),
          ),
          h('label', { className: 'ns-check', key: 'ph' },
            h('input', {
              type: 'checkbox',
              checked: showPlaceholder,
              onChange: e => setShowPlaceholder(e.target.checked),
            }),
            t('memory.showPlaceholder'),
          ),
        ),
      ]

      if (!shownGroups.length) {
        headChildren.push(
          h('div', { className: 'ns-muted', key: 'empty' },
            q || typeFilter || catFilter ? t('memory.noMatch') : t('memory.empty')),
        )
      }

      return h(
        Section,
        {
          title: t('memory.title'),
          summary: `${facts.total ?? 0} 条现行事实`,
          span: true,
          collapsible: true,
          defaultOpen: true,
        },
        ...headChildren,
        // 列表限高滚动：25 组全展开会把下面的卡片全推走
        h(
          'div',
          { className: 'ns-mem-scroll' },
          ...shownGroups.map(g => {
          const isCollapsed = collapsed[g.entity]
          return h(
            'div',
            { className: 'ns-mem-group', key: g.entity },
            h(
              'div',
              {
                className: 'ns-mem-head',
                onClick: () => setCollapsed(c => ({ ...c, [g.entity]: !c[g.entity] })),
              },
              h('span', { className: 'ns-mem-caret' }, isCollapsed ? '▸' : '▾'),
              h('strong', { className: 'ns-mem-name' }, g.entity),
              h('span', { className: 'ns-badge ns-ok' },
                typeLabel[g.entityType] ?? g.entityType),
              h('span', { className: 'ns-muted' },
                t('memory.count', { n: g.facts.length })),
              h('span', { style: { flex: 1 } }),
              // 若有对应图谱节点，点名字可跳回去
              h('button', {
                className: 'ns-mini',
                onClick: e => {
                  e.stopPropagation()
                  onEditEntity(g.entity)
                },
              }, t('edit.open')),
              world && (world.nodes ?? []).some(n => n.name === g.entity)
                ? h('button', {
                    className: 'ns-mini',
                    onClick: e => {
                      e.stopPropagation()
                      onPickEntity(g.entity)
                    },
                  }, t('memory.viewGraph'))
                : null,
            ),
            isCollapsed
              ? null
              : h(
                  'div',
                  { className: 'ns-mem-body' },
                  ...g.facts.map((f, i) =>
                    h(
                      'div',
                      { className: 'ns-mem-row', key: i },
                      h('span', { className: 'ns-mem-attr' }, f.attribute),
                      h('span', { className: 'ns-mem-val' }, f.value),
                      f.chapter
                        ? h('button', {
                            className: 'ns-mini',
                            title: t('memory.jumpChapter'),
                            onClick: () => onJumpChapter(f.chapter),
                          }, `第${f.chapter}章`)
                        : null,
                    ),
                  ),
                ),
          )
        }),
        ),
      )
    }

    // --------------------------------------------------- 组件：实体编辑器
    //
    // 能改：类型、属性（增/改/删逐条）、并给幽灵节点分配正式编号。
    // 每次保存都是一次独立的后端调用，后端先拍快照再改——
    // 所以这里不需要前端做「撤销栈」，统一在「历史」里回滚。
    function EntityEditor(props) {
      const { entity, onClose, onSaved, onError } = props
      const [draftType, setDraftType] = useState(entity?.type ?? '')
      const [draftKind, setDraftKind] = useState(entity?.kind ?? 'character')
      const [attrs, setAttrs] = useState([])
      const [busy, setBusy] = useState(false)
      const [newAttr, setNewAttr] = useState({ k: '', v: '' })

      // entity 变了要重建草稿（弹窗重复打开时不能沿用上次）
      useEffect(() => {
        if (!entity) return
        setDraftType(entity.type ?? '')
        setDraftKind(entity.kind ?? 'character')
        setAttrs(Object.entries(entity.attrs ?? {}).map(([k, v]) => ({ k, v: String(v) })))
      }, [entity?.code, entity?.name])

      if (!entity) return null

      const isOrphan = !!entity.orphan || (!entity.code && entity.ghost)

      const save = async () => {
        setBusy(true)
        try {
          const attributes = {}
          for (const a of attrs) {
            if (a.k.trim()) attributes[a.k.trim()] = a.v
          }
          if (isOrphan) {
            // 幽灵 → 正式实体，分配编号
            await props.api('editEntity', {
              op: 'register',
              name: entity.name,
              kind: draftKind,
              entityType: draftType,
              attributes,
            })
          } else {
            await props.api('editEntity', {
              op: 'update',
              code: entity.code,
              name: entity.name,
              patch: { type: draftType, kind: draftKind, attributes },
            })
          }
          onSaved()
        } catch (err) {
          onError(err.message)
        } finally {
          setBusy(false)
        }
      }

      return h(
        'div',
        {
          className: 'ns-overlay',
          onClick: e => { if (e.target === e.currentTarget) onClose() },
        },
        h(
          'div',
          { className: 'ns-modal', style: { width: 'min(560px, 100%)' } },
          h(
            'div',
            { className: 'ns-modal-head' },
            h('strong', null, t('edit.entityTitle', { n: entity.name })),
            isOrphan
              ? h('span', { className: 'ns-badge ns-mid' }, t('edit.orphanHint'))
              : h('span', { className: 'ns-badge ns-ok' }, entity.code || t('edit.noCode')),
            h('span', { style: { flex: 1 } }),
            h('button', { className: 'ns-btn', onClick: onClose }, t('reader.close')),
          ),
          h(
            'div',
            { className: 'ns-modal-body', style: { whiteSpace: 'normal' } },

            isOrphan
              ? h('div', { className: 'ns-muted', style: { marginBottom: 12 } },
                  t('edit.orphanBody'))
              : null,

            h('div', { className: 'ns-field' },
              h('label', null, t('edit.kind')),
              h('select', {
                className: 'ns-select',
                value: draftKind,
                onChange: e => setDraftKind(e.target.value),
              },
                h('option', { value: 'character' }, t('memory.typeCharacter')),
                h('option', { value: 'location' }, t('memory.typeLocation')),
                h('option', { value: 'artifact' }, t('memory.typeItem')),
              ),
            ),

            h('div', { className: 'ns-field' },
              h('label', null, t('edit.type')),
              h('input', {
                className: 'ns-input',
                value: draftType,
                placeholder: t('edit.typePlaceholder'),
                onChange: e => setDraftType(e.target.value),
              }),
            ),

            h('h3', { className: 'ns-h3' }, t('entity.attrs')),
            ...attrs.map((a, i) =>
              h(
                'div',
                { className: 'ns-attr-row', key: i },
                h('input', {
                  className: 'ns-input ns-attr-k',
                  value: a.k,
                  placeholder: t('edit.attrKey'),
                  onChange: e => {
                    const next = [...attrs]
                    next[i] = { ...next[i], k: e.target.value }
                    setAttrs(next)
                  },
                }),
                h('input', {
                  className: 'ns-input',
                  style: { flex: 1, minWidth: 0 },
                  value: a.v,
                  placeholder: t('edit.attrValue'),
                  onChange: e => {
                    const next = [...attrs]
                    next[i] = { ...next[i], v: e.target.value }
                    setAttrs(next)
                  },
                }),
                h('button', {
                  className: 'ns-mini',
                  onClick: () => setAttrs(attrs.filter((_, j) => j !== i)),
                }, '×'),
              ),
            ),
            h(
              'div',
              { className: 'ns-attr-row', style: { marginTop: 6 } },
              h('input', {
                className: 'ns-input ns-attr-k',
                value: newAttr.k,
                placeholder: t('edit.attrKey'),
                onChange: e => setNewAttr({ ...newAttr, k: e.target.value }),
              }),
              h('input', {
                className: 'ns-input',
                style: { flex: 1, minWidth: 0 },
                value: newAttr.v,
                placeholder: t('edit.attrValue'),
                onChange: e => setNewAttr({ ...newAttr, v: e.target.value }),
              }),
              h('button', {
                className: 'ns-mini',
                disabled: !newAttr.k.trim(),
                onClick: () => {
                  setAttrs([...attrs, { k: newAttr.k.trim(), v: newAttr.v }])
                  setNewAttr({ k: '', v: '' })
                },
              }, t('edit.addAttr')),
            ),

            h('div', { className: 'ns-hint', style: { marginTop: 14 } },
              t('edit.snapshotNote')),

            h(
              'div',
              { className: 'ns-row', style: { marginTop: 14 } },
              h('button', {
                className: 'ns-btn ns-primary',
                onClick: save,
                disabled: busy,
              }, busy ? t('panel.loading') : t('edit.save')),
              h('button', { className: 'ns-btn', onClick: onClose }, t('edit.cancel')),
            ),
          ),
        ),
      )
    }

    // --------------------------------------------------- 组件：历史快照
    function HistoryOverlay(props) {
      const { snapshots, onRestore, onClose, busy } = props
      if (!snapshots) return null
      return h(
        'div',
        {
          className: 'ns-overlay',
          onClick: e => { if (e.target === e.currentTarget) onClose() },
        },
        h(
          'div',
          { className: 'ns-modal', style: { width: 'min(560px, 100%)' } },
          h(
            'div',
            { className: 'ns-modal-head' },
            h('strong', null, t('history.title')),
            h('span', { className: 'ns-muted' }, t('history.keep')),
            h('span', { style: { flex: 1 } }),
            h('button', { className: 'ns-btn', onClick: onClose }, t('reader.close')),
          ),
          h(
            'div',
            { className: 'ns-modal-body', style: { whiteSpace: 'normal' } },
            snapshots.length === 0
              ? h('div', { className: 'ns-muted' }, t('history.empty'))
              : h(
                  'div',
                  { className: 'ns-list' },
                  ...snapshots.map(s =>
                    h(
                      'div',
                      { className: 'ns-hist-row', key: s.stamp },
                      h('div', { style: { flex: 1, minWidth: 0 } },
                        h('div', { className: 'ns-hist-reason' },
                          s.reason || t('history.noReason')),
                        h('div', { className: 'ns-muted' },
                          // 容错：快照记录缺 at 字段时不能直接 .replace（会白屏）
                          `${s.at ? String(s.at).replace('T', ' ') : (s.stamp || '—')} · ${s.sizeKb ?? 0}KB`),
                      ),
                      h('button', {
                        className: 'ns-mini',
                        disabled: busy,
                        onClick: () => onRestore(s.stamp),
                      }, t('history.restore')),
                    ),
                  ),
                ),
          ),
        ),
      )
    }

    // --------------------------------------------------- 组件：关系编辑器
    //
    // 图谱只读，改动走这里：加一条关系 / 改关系性质 / 删关系。
    // 关系是双向标注的（A→B 与 B→A 是两条），所以这里明确写方向。
    function RelationEditor(props) {
      const { rows, onSave, onDelete, onClose, busy } = props
      const [draft, setDraft] = useState({ from: '', to: '', relation: '', chapter: 0 })

      return h(
        'div',
        {
          className: 'ns-overlay',
          onClick: e => { if (e.target === e.currentTarget) onClose() },
        },
        h(
          'div',
          { className: 'ns-modal', style: { width: 'min(600px, 100%)' } },
          h(
            'div',
            { className: 'ns-modal-head' },
            h('strong', null, t('rel.title')),
            h('span', { className: 'ns-muted' }, t('rel.count', { n: (rows ?? []).length })),
            h('span', { style: { flex: 1 } }),
            h('button', { className: 'ns-btn', onClick: onClose }, t('reader.close')),
          ),
          h(
            'div',
            { className: 'ns-modal-body', style: { whiteSpace: 'normal' } },

            h('h3', { className: 'ns-h3' }, t('rel.existing')),
            (rows ?? []).length === 0
              ? h('div', { className: 'ns-muted' }, t('rel.empty'))
              : h('div', { className: 'ns-list' },
                  ...rows.map(r =>
                    h('div', { className: 'ns-rel-row', key: r.code },
                      h('span', { className: 'ns-rel-from' }, r.from),
                      h('span', { className: 'ns-rel-arrow' }, '→'),
                      h('span', { className: 'ns-rel-to' }, r.to),
                      h('span', { className: 'ns-rel-kind' }, r.relation),
                      h('span', { className: 'ns-muted' },
                        t('entity.chapter', { n: r.chapter })),
                      h('span', { style: { flex: 1 } }),
                      h('button', {
                        className: 'ns-mini',
                        disabled: busy,
                        onClick: () => onDelete(r.code),
                      }, '×'),
                    ),
                  ),
                ),

            h('h3', { className: 'ns-h3' }, t('rel.addNew')),
            h('div', { className: 'ns-attr-row' },
              h('input', {
                className: 'ns-input', style: { flex: 1, minWidth: 0 },
                placeholder: t('rel.from'), value: draft.from,
                onChange: e => setDraft({ ...draft, from: e.target.value }),
              }),
              h('span', { className: 'ns-rel-arrow' }, '→'),
              h('input', {
                className: 'ns-input', style: { flex: 1, minWidth: 0 },
                placeholder: t('rel.to'), value: draft.to,
                onChange: e => setDraft({ ...draft, to: e.target.value }),
              }),
            ),
            h('div', { className: 'ns-attr-row' },
              h('input', {
                className: 'ns-input', style: { flex: 1, minWidth: 0 },
                placeholder: t('rel.kind'), value: draft.relation,
                onChange: e => setDraft({ ...draft, relation: e.target.value }),
              }),
              h('input', {
                className: 'ns-input ns-attr-k', type: 'number',
                placeholder: t('rel.chapter'), value: draft.chapter || '',
                onChange: e => setDraft({ ...draft, chapter: Number(e.target.value) || 0 }),
              }),
              h('button', {
                className: 'ns-btn ns-primary',
                disabled: busy || !draft.from.trim() || !draft.to.trim() || !draft.relation.trim(),
                onClick: () => {
                  onSave({ ...draft,
                           from: draft.from.trim(), to: draft.to.trim(),
                           relation: draft.relation.trim() })
                  setDraft({ from: '', to: '', relation: '', chapter: 0 })
                },
              }, t('rel.add')),
            ),
          ),
        ),
      )
    }

    // --------------------------------------------------- 组件：伏笔编辑器
    function ForeshadowEditor(props) {
      const { rows, onSave, onClose, busy } = props
      const [drafts, setDrafts] = useState({})

      // 只有改过的才提交，避免把没动的也算一次修改
      const changed = Object.keys(drafts).length > 0
      const statusOf = code => drafts[code] ?? (rows ?? []).find(r => r.id === code)?.status ?? ''

      const STATUS = ['active', 'mentioned', 'resolved', 'abandoned']

      return h(
        'div',
        {
          className: 'ns-overlay',
          onClick: e => { if (e.target === e.currentTarget) onClose() },
        },
        h(
          'div',
          { className: 'ns-modal', style: { width: 'min(680px, 100%)' } },
          h(
            'div',
            { className: 'ns-modal-head' },
            h('strong', null, t('fs.title')),
            h('span', { className: 'ns-muted' }, t('fs.count', { n: (rows ?? []).length })),
            h('span', { style: { flex: 1 } }),
            h('button', { className: 'ns-btn', onClick: onClose }, t('reader.close')),
          ),
          h(
            'div',
            { className: 'ns-modal-body', style: { whiteSpace: 'normal' } },
            h('div', { className: 'ns-hint', style: { marginBottom: 10 } }, t('fs.hint')),
            ...(rows ?? []).map(r =>
              h(
                'div',
                { className: 'ns-fs-row', key: r.id },
                h('span', { className: 'ns-code' }, r.id),
                h('span', { className: 'ns-text', title: r.content }, r.content),
                h('select', {
                  className: 'ns-select ns-fs-select',
                  value: statusOf(r.id),
                  onChange: e => setDrafts({ ...drafts, [r.id]: e.target.value }),
                },
                  ...STATUS.map(s => h('option', { key: s, value: s }, t(`fs.status.${s}`))),
                ),
              ),
            ),
            h(
              'div',
              { className: 'ns-row', style: { marginTop: 14 } },
              h('button', {
                className: 'ns-btn ns-primary',
                disabled: busy || !changed,
                onClick: () => onSave(drafts),
              }, busy ? t('panel.loading') : t('fs.save')),
              changed
                ? h('span', { className: 'ns-muted' },
                    t('fs.changed', { n: Object.keys(drafts).length }))
                : null,
            ),
          ),
        ),
      )
    }

    // ── 模型配置弹窗（按 Agent 分配降级链）────────────────────────────
    // 学 dsh-llm-fallbacks：每个身份一张卡，卡里一条有序「供应商/模型」链，
    // 每行两个下拉级联、可增删、可上下移，个数不限。
    // 选项来自 DSH 原生模型目录（dshCatalog.groups），不是我们写死的模型。
    // chain 里存的是 codex_api_config.yaml 的 provider key（后端只认它）；
    // 下拉选中 DSH 模型后取其 targetKeys[0] 写到该位置。
    function ModelConfigOverlay(props) {
      const { apiCall, onClose } = props
      const [data, setData] = useState(null)
      const [draft, setDraft] = useState({})
      const [openAgent, setOpenAgent] = useState(null)
      const [busy, setBusy] = useState(false)
      const [msg, setMsg] = useState(null)
      const [err, setErr] = useState(null)

      useEffect(() => {
        let alive = true
        apiCall('modelConfigGet').then(r => {
          if (!alive) return
          setData(r)
          const d = {}
          for (const a of (r?.agents || [])) d[a.key] = [...(a.chain || [])]
          setDraft(d)
          if (r?.agents?.length) setOpenAgent(r.agents[0].key)
        }).catch(e => { if (alive) setErr(e.message || t('modelCfg.loadErr')) })
        return () => { alive = false }
      }, [apiCall])

      const groups = data?.dshCatalog?.groups || []

      // chain 项格式：'providerKey||modelId'（老数据可能只有 providerKey）
      const splitEntry = e => {
        const s = String(e || '')
        const i = s.indexOf('||')
        return i < 0 ? { gid: s, mid: '' } : { gid: s.slice(0, i), mid: s.slice(i + 2) }
      }
      const entryLabel = e => {
        const { gid, mid } = splitEntry(e)
        const g = groups.find(x => x.id === gid)
        const m = (g?.models || []).find(x => x.id === mid)
        // 供应商用中文名，模型单独显示 —— 不再拼「供应商 + 模型」那种冗余串
        if (!g) return gid.replace(/^env:/, '')
        return `${g.name} · ${m ? m.name : (mid || '（未选模型）')}`
      }

      const setChain = (agentKey, fn) => setDraft(d => ({ ...d, [agentKey]: fn(d[agentKey] || []) }))
      const addRow = agentKey => {
        // 默认取第一个账号的第一个模型
        const g = groups[0]
        const m = g?.models?.[0]
        if (!g || !m) return
        setChain(agentKey, c => [...c, `${g.id}||${m.id}`])
      }
      const removeRow = (agentKey, i) => setChain(agentKey, c => c.filter((_, j) => j !== i))
      const moveRow = (agentKey, i, delta) => setChain(agentKey, c => {
        const j = i + delta
        if (j < 0 || j >= c.length) return c
        const n = [...c]; const tmp = n[i]; n[i] = n[j]; n[j] = tmp; return n
      })
      const changeProvider = (agentKey, i, gid) => {
        const g = groups.find(x => x.id === gid)
        const m = g?.models?.[0]
        if (!g || !m) return
        setChain(agentKey, c => c.map((x, j) => j === i ? `${gid}||${m.id}` : x))
      }
      const changeModel = (agentKey, i, modelId) => {
        // 只改该行的模型部分，账号(provider)保持不变
        setChain(agentKey, c => c.map((x, j) => {
          if (j !== i) return x
          const { gid } = splitEntry(x)
          return `${gid}||${modelId}`
        }))
      }

      const save = async () => {
        setBusy(true); setMsg(null)
        try {
          const r = await apiCall('modelConfigSet', { chains: draft })
          if (!r?.ok) {
            setMsg(r?.error || 'save failed')
            return
          }
          // 保存成功后重拉一次完整配置：保证 groups/agents 与后端一致，
          // 避免「保存后下拉变空、模型名退化成原始 id」的错乱。
          try {
            const fresh = await apiCall('modelConfigGet')
            setData(fresh)
            const d = {}
            for (const a of (fresh?.agents || [])) d[a.key] = [...(a.chain || [])]
            setDraft(d)
          } catch { /* 刷新失败不影响已保存的事实 */ }
          setMsg(t('modelCfg.saved'))
        } catch (e) { setMsg(e.message) }
        finally { setBusy(false) }
      }

      const chainRow = (agentKey, entry, i, total) => {
        const { gid, mid } = splitEntry(entry)
        const g = groups.find(x => x.id === gid)
        const models = g?.models || []
        return h('div', { className: 'ns-mc-row', key: i },
          h('span', { className: 'ns-mc-idx' }, String(i + 1)),
          h('select', {
            className: 'ns-input ns-mc-sel',
            value: gid,
            title: gid,
            onChange: e => changeProvider(agentKey, i, e.target.value),
          },
            h('option', { value: '' }, t('modelCfg.pickProvider')),
            ...groups.map(x => h('option', { key: x.id, value: x.id }, x.name)),
          ),
          h('select', {
            className: 'ns-input ns-mc-sel',
            value: mid,
            title: mid,
            onChange: e => changeModel(agentKey, i, e.target.value),
          },
            h('option', { value: '' }, t('modelCfg.pickModel')),
            ...models.map(m => h('option', { key: m.id, value: m.id }, m.name)),
            // 当前值不在列表里（历史数据）也显示，别丢
            mid && !models.some(m => m.id === mid)
              ? h('option', { key: '_cur', value: mid }, mid) : null,
          ),
          h('button', { className: 'ns-mini', disabled: i === 0,
            onClick: () => moveRow(agentKey, i, -1) }, '↑'),
          h('button', { className: 'ns-mini', disabled: i === total - 1,
            onClick: () => moveRow(agentKey, i, 1) }, '↓'),
          h('button', { className: 'ns-mini ns-danger-text',
            onClick: () => removeRow(agentKey, i) }, '×'),
        )
      }

      return h(
        'div',
        { className: 'ns-overlay', onClick: e => { if (e.target === e.currentTarget) onClose() } },
        h('div', { className: 'ns-modal', style: { width: 'min(860px, 100%)' } },
          h('div', { className: 'ns-modal-head' },
            h('strong', null, t('modelCfg.title')),
            h('span', { style: { flex: 1 } }),
            h('button', { className: 'ns-btn ns-primary', disabled: busy || !data, onClick: save },
              busy ? t('panel.loading') : t('modelCfg.save')),
            h('button', { className: 'ns-btn', onClick: onClose }, t('reader.close')),
          ),
          h('div', { className: 'ns-modal-body' },
            h('div', { className: 'ns-hint', style: { marginBottom: 12 } }, t('modelCfg.lead')),
            !groups.length ? h('div', { className: 'ns-hint' }, t('modelCfg.noCatalog')) : null,
            err ? h('div', { className: 'ns-err' }, err) : null,
            !data && !err ? h('div', { className: 'ns-muted' }, t('panel.loading')) : null,
            ...(data?.agents || []).map(a => {
              const ch = draft[a.key] || []
              const open = openAgent === a.key
              return h('div', { className: 'ns-mc-card', key: a.key },
                h('div', { className: 'ns-mc-head', onClick: () => setOpenAgent(open ? null : a.key) },
                  h('span', { className: 'ns-mc-caret' }, open ? '▾' : '▸'),
                  h('strong', null, a.label),
                  h('span', { className: 'ns-muted' }, ` · ${a.key}`),
                  h('span', { style: { flex: 1 } }),
                  h('span', { className: 'ns-badge ns-lo' }, t('modelCfg.chainCount', { n: ch.length })),
                ),
                open ? h('div', { className: 'ns-mc-body' },
                  ch.length
                    ? ch.map((k, i) => chainRow(a.key, k, i, ch.length))
                    : h('div', { className: 'ns-hint' }, t('modelCfg.empty')),
                  h('div', { className: 'ns-row', style: { marginTop: 8 } },
                    h('button', { className: 'ns-btn', onClick: () => addRow(a.key) }, t('modelCfg.add')),
                    h('span', { className: 'ns-hint' }, `chain: ${ch.map(entryLabel).join(' → ') || '—'}`),
                  ),
                ) : null,
              )
            }),
            msg ? h('div', { className: 'ns-hint', style: { marginTop: 10 } }, msg) : null,
          ),
        ),
      )
    }

    // --------------------------------------------------- 组件：书管理
    function BookManagerOverlay(props) {
      const { books, active, onSwitch, onDelete, onClose, busy } = props
      const [confirmName, setConfirmName] = useState('')
      const [target, setTarget] = useState(null)
      const [purge, setPurge] = useState(false)

      return h(
        'div',
        {
          className: 'ns-overlay',
          onClick: e => { if (e.target === e.currentTarget) onClose() },
        },
        h(
          'div',
          { className: 'ns-modal', style: { width: 'min(560px, 100%)' } },
          h(
            'div',
            { className: 'ns-modal-head' },
            h('strong', null, t('bookMgr.title')),
            h('span', { className: 'ns-muted' }, t('bookMgr.count', { n: (books ?? []).length })),
            h('span', { style: { flex: 1 } }),
            h('button', { className: 'ns-btn', onClick: onClose }, t('reader.close')),
          ),
          h(
            'div',
            { className: 'ns-modal-body', style: { whiteSpace: 'normal' } },

            target
              ? h('div', null,
                  h('h3', { className: 'ns-h3' }, t('bookMgr.deleteTitle', { n: target })),
                  h('div', { className: 'ns-hint', style: { marginBottom: 10 } },
                    t('bookMgr.deleteHint')),
                  h('div', { className: 'ns-field' },
                    h('label', null, t('bookMgr.typeToConfirm', { n: target })),
                    h('input', {
                      className: 'ns-input',
                      value: confirmName,
                      placeholder: target,
                      onChange: e => setConfirmName(e.target.value),
                    }),
                  ),
                  h('label', { className: 'ns-check' },
                    h('input', {
                      type: 'checkbox',
                      checked: purge,
                      onChange: e => setPurge(e.target.checked),
                    }),
                    t('bookMgr.purge'),
                  ),
                  h('div', { className: 'ns-row', style: { marginTop: 12 } },
                    h('button', {
                      className: 'ns-btn ns-danger',
                      disabled: busy || confirmName !== target,
                      onClick: () => onDelete(target, purge),
                    }, t('bookMgr.confirmDelete')),
                    h('button', {
                      className: 'ns-btn',
                      onClick: () => { setTarget(null); setConfirmName(''); setPurge(false) },
                    }, t('edit.cancel')),
                  ),
                )
              : h('div', { className: 'ns-list' },
                  ...(books ?? []).map(b =>
                    h('div', { className: 'ns-book-row', key: b.name },
                      h('span', { className: 'ns-book-n' }, b.name),
                      b.name === active
                        ? h('span', { className: 'ns-badge ns-lo' }, t('bookMgr.current'))
                        : h('button', {
                            className: 'ns-mini',
                            disabled: busy,
                            onClick: () => onSwitch(b.name),
                          }, t('bookMgr.switch')),
                      h('span', { style: { flex: 1 } }),
                      h('button', {
                        className: 'ns-mini ns-danger-text',
                        // 2026-11-09 修：原来 `|| (books ?? []).length <= 1` 会在
                        // 「书库只有一本」时禁用删除 —— 用户想删测试书时点了没反应。
                        // 后端 action_delete_book 已处理删光的情况（remaining=[] →
                        // 清 active_book.json、切空书库），前端不该再挡。
                        disabled: busy,
                        onClick: () => setTarget(b.name),
                      }, t('bookMgr.delete')),
                    ),
                  ),
                ),
          ),
        ),
      )
    }

    // --------------------------------------------------- 组件：日志列表
    function LogsOverlay(props) {
      const { logs, onOpen, onClose, viewed } = props
      if (!logs) return null

      if (viewed) {
        return h(
          'div',
          { className: 'ns-overlay', onClick: e => { if (e.target === e.currentTarget) onClose() } },
          h(
            'div',
            { className: 'ns-modal', style: { width: 'min(900px, 100%)' } },
            h(
              'div',
              { className: 'ns-modal-head' },
              h('strong', null, t('logs.viewing', { id: viewed.jobId })),
              h('span', { style: { flex: 1 } }),
              h('button', { className: 'ns-btn', onClick: onClose }, t('reader.close')),
            ),
            h('div', { className: 'ns-modal-body' },
              h('pre', { className: 'ns-log-full' }, viewed.text)),
          ),
        )
      }

      return h(
        'div',
        { className: 'ns-overlay', onClick: e => { if (e.target === e.currentTarget) onClose() } },
        h(
          'div',
          { className: 'ns-modal', style: { width: 'min(620px, 100%)' } },
          h(
            'div',
            { className: 'ns-modal-head' },
            h('strong', null, t('logs.title')),
            h('span', { className: 'ns-muted' }, t('logs.count', { n: logs.length })),
            h('span', { style: { flex: 1 } }),
            h('button', { className: 'ns-btn', onClick: onClose }, t('reader.close')),
          ),
          h(
            'div',
            { className: 'ns-modal-body', style: { whiteSpace: 'normal' } },
            logs.length === 0
              ? h('div', { className: 'ns-muted' }, t('logs.empty'))
              : h('div', { className: 'ns-list' },
                  ...logs.map(l => {
                    // 容错：日志列表现在来自两个来源（原始文件 + jobList），字段不统一。
                    // 直接 l.mtime.replace(...) 在 mtime 缺失时抛 TypeError，
                    // 冒泡到 React → 整个面板白屏（实测踩过）。
                    const time = l.mtime
                      ? String(l.mtime).replace('T', ' ')
                      : (l.startedAt ? new Date(l.startedAt).toLocaleString('zh-CN', { hour12: false }) : '—')
                    const meta = l.lines != null
                      ? `${l.lines} 行 · ${((l.bytes || 0) / 1024).toFixed(1)}KB`
                      : (l.status || '')
                    return h('div', { className: 'ns-hist-row', key: l.jobId },
                      h('div', { style: { flex: 1, minWidth: 0 } },
                        h('div', { className: 'ns-hist-reason' }, l.label || l.jobId),
                        h('div', { className: 'ns-muted' }, `${time} · ${meta}`)),
                      h('button', {
                        className: 'ns-mini',
                        onClick: () => onOpen(l.jobId),
                      }, t('logs.open')),
                    )
                  }),
                ),
          ),
        ),
      )
    }

    // --------------------------------------------------- 组件：生产进度
    //
    // 一次全流程 5-20 分钟，只有一个百分比数字看不出「现在在干什么」。
    // 这里把 hermes_pipeline 上报的六步画成横向步骤条：
    //   ① 细纲 ✓  ② 正文 ⟳  ③ 质检 ○  ④ 润色 ○  ⑤ 归档 ○  ⑥ 追踪 ○
    //
    // 进度来源：job.step 形如 "2/6"（由 __NOVEL__ 事件里的 step 字段填充），
    // job.percent 是百分比。
    const PIPE_STEPS = [
      { n: 1, key: 'pipeline.s1' },
      { n: 2, key: 'pipeline.s2' },
      { n: 3, key: 'pipeline.s3' },
      { n: 4, key: 'pipeline.s4' },
      { n: 5, key: 'pipeline.s5' },
      { n: 6, key: 'pipeline.s6' },
    ]

    function PipelineProgress(props) {
      const { job } = props
      if (!job) return null

      // job.step 可能是 "2/6"，也可能是一段日志文字（从 [N/M] 猜的）
      const m = /^(\d)\/(\d)$/.exec(String(job.step ?? '').trim())
      const current = m ? Number(m[1]) : 0
      const running = job.status === 'running'
      const failed = job.status === 'failed'
      const done = job.status === 'done'

      return h(
        'div',
        { className: 'ns-pipe' },
        h(
          'div',
          { className: 'ns-pipe-steps' },
          ...PIPE_STEPS.map(st => {
            let cls = 'ns-pipe-step'
            if (done) cls += ' ns-pipe-done'
            else if (current > st.n) cls += ' ns-pipe-done'
            else if (current === st.n) cls += failed ? ' ns-pipe-fail' : ' ns-pipe-cur'
            return h(
              'div',
              { className: cls, key: st.n },
              h('span', { className: 'ns-pipe-dot' },
                done || current > st.n ? '✓'
                  : current === st.n ? (failed ? '!' : String(st.n))
                  : String(st.n)),
              h('span', { className: 'ns-pipe-lbl' }, t(st.key)),
            )
          }),
        ),
        h(
          'div',
          { className: 'ns-bar', style: { marginTop: 10 } },
          h('i', { style: { width: `${job.percent ?? 0}%` } }),
        ),
        h(
          'div',
          { className: 'ns-pipe-meta' },
          h('span', null,
            running ? t('pipeline.running')
              : done ? t('pipeline.done')
              : failed ? t('pipeline.failed')
              : t('pipeline.stopped')),
          current
            ? h('span', { className: 'ns-muted' },
                ` · ${t('pipeline.at', { n: current })}`)
            : null,
          job.message
            ? h('span', { className: 'ns-muted' }, ` · ${job.message}`)
            : null,
          h('span', { style: { flex: 1 } }),
          h('span', { className: 'ns-muted' }, `${job.percent ?? 0}%`),
        ),
      )
    }

    // ------------------------------------------------------------ 注册
    //
    // inject 是硬要求，不是可选字段。
    //
    // 2026-11-07 事故：这里原本只写 `return { apply(ctx) {...} }`，没声明
    // inject。apply 里直接调 ctx.slots.inject()，而客户端插件框架靠 inject
    // 声明决定「等这些服务就绪再调用 apply」。没声明就等于在依赖未就绪时
    // 使用它，入口停在 loading 永不激活，整个 web boot 判定
    //
    //   Error: web boot: 1 entry did not activate
    //   dsh-novel-studio: loading
    //
    // 应用直接起不来（崩溃日志见
    // %APPDATA%\@deepseek-ai\dsh-desktop\logs\crash-*-web-boot.log）。
    //
    // 只声明真正用到的：slots（侧栏图标与主面板都走它）。
    // locale 用不上——本文件自带内联中英字典，没有走 ctx.locale.bind()。
    // 声明用不到的 inject 反而会让 apply 拖到不必要的等待上。
    return {
      inject: ['slots'],
      /**
       * @param {any} ctx 客户端插件上下文
       */
      apply(ctx) {
        if (typeof document !== 'undefined') {
          const id = 'novel-studio-styles'
          if (!document.getElementById(id)) {
            const style = document.createElement('style')
            style.id = id
            style.textContent = CSS
            document.head.appendChild(style)
          }
        }

        // 侧栏行由「entry metadata」构建，不是由组件内容决定：
        //   行的文字 = options.label，图标 = 组件 renderSlot 的结果。
        // 所以 label 必须给，否则得到一个空白但可点的按钮（不是没有按钮）。
        // label 是函数，宿主在需要时调用它取当前语言的文案。
        ctx.slots.inject('sidebar.panellist', () =>
          ctx.slots.register(
            {
              name: 'sidebar.panellist',
              id: 'novel-studio',
              order: 26,
              label: () => t('panel.title'),
            },
            NovelIcon,
          ),
        )

        ctx.slots.inject('main', () =>
          ctx.slots.register(
            { name: 'main', key: 'novel-studio' },
            NovelPanel,
          ),
        )
      },
    }
  },
})
