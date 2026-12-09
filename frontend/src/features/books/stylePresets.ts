export type StylePreset = {
  id: string;
  name: string;
  summary: string;
};

/** 与 backend/server/prompting/style_library.py 的 id/name 保持同名。 */
export const STYLE_PRESETS: StylePreset[] = [
  { id: "fanqie_dialian", name: "番茄爽文·打脸升级流", summary: "小目标连续兑现，反派递脸，章末留钩" },
  { id: "suspense_cold", name: "悬疑压迫·冷峻专业流", summary: "用事实和代价压情绪，少解释，多反常细节" },
  { id: "city_smoke", name: "市井烟火·毒舌现实流", summary: "生活噪音+嘴硬自保，短句带刺，不升华" },
  { id: "emotion_push", name: "情绪拉扯·追读流", summary: "关系推进，每场都有得失，结尾停在决定前" },
  { id: "ensemble", name: "群像交织·多线并进流", summary: "多视角换手，事件互相咬合，不写独角戏" },
  { id: "daily_immersion", name: "日常浸没·慢热治愈流", summary: "生活细节推进关系，少冲突，余味长" },
  { id: "absurd_humor", name: "荒诞黑色幽默流", summary: "一本正经的荒谬，冷面笑点，苦味收尾" },
  { id: "system_task", name: "系统流·任务升级流", summary: "任务/奖励/代价清楚，每次升级都带新麻烦" },
];
