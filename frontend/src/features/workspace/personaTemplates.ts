/**
 * 官方 Persona 模板（5 个）—— 抽屉展示用的元数据与默认绑定 Agent。
 *
 * 口径：提示词正文的单一真源在后端 persona_service.OFFICIAL_PERSONAS，
 * 由 GET /books/{id}/chat/personas 随官方模板一起返回；这里只放展示信息，
 * 避免前后端各存一份提示词产生漂移。
 */
export type PersonaTemplateMeta = {
  id: string;
  title: string;
  desc: string;
  /** 该模板主要绑定的 Agent key（与后端 PERSONA_AGENTS 对齐） */
  agent: string;
};

export const PERSONA_TEMPLATES: PersonaTemplateMeta[] = [
  {
    id: "official_deai_master",
    title: "去AI味大师",
    desc: "只做减法：清模板句、空泛总结与排比堆砌，不改剧情",
    agent: "deai",
  },
  {
    id: "official_tomato_style",
    title: "番茄文风",
    desc: "快节奏、短段落、强钩子，每章一次小兑现",
    agent: "writer",
  },
  {
    id: "official_zhihu_style",
    title: "知乎文风",
    desc: "第一人称、冷静克制、用信息差做反转",
    agent: "writer",
  },
  {
    id: "official_golden_three",
    title: "黄金三章",
    desc: "开篇立冲突，第二章付代价，第三章兑现并抛悬念",
    agent: "opening",
  },
  {
    id: "official_blend_imitation",
    title: "融合仿写",
    desc: "拆骨架→换处境→重写句子→查撞车→留差异",
    agent: "continue",
  },
];

/** 会话面板 4 个技能快捷入口 → 后端 Agent key（后端 PERSONA_AGENTS 的子集） */
export const SKILL_AGENT: Record<string, string> = {
  open_book: "opening",
  continue_sync: "continue",
  deai: "deai",
  diagnose: "diagnose",
};

/** 注入顺序日志的人话标签（与后端 compose_injection 的 kind 对齐） */
export const INJECTION_KIND_LABEL: Record<string, string> = {
  persona: "人设",
  agent_prompt: "系统提示词",
  docs: "关联文档",
};