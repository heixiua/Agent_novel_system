# DB-05 dist100 失败项逐条判定

- 总失败项：45（FAIL 20 / ERROR 25）
- 分类：HARNESS_NAV 23；HARNESS_FOLD 6；KNOWN_P3_404 1；P3_NOOP 11；HARNESS_PROXY_502 1；KNOWN_P3_TAB 3

| 类别 | 判定 | 屏 | 状态 | 控件 |
|---|---|---|---|---|
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | books | ERROR | 悬疑 核心路径测试书 起草中 最近编辑 22 小时前 |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | books | ERROR | 都市 审计测试书 起草中 最近编辑 22 小时前 |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | books | ERROR | 继续写 新建一本 标题 · 题材，建好即可开写 |
| HARNESS_FOLD | 折叠按钮只改视觉，检测不到文本变化 | ws_write | FAIL | 第一卷 21 章 |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | ws_write | ERROR | 01 未命名 0 0% |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | ws_write | ERROR | 章节操作：第1章 |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | ws_write | ERROR | 02 未命名 0 0% |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | ws_write | ERROR | 15 未命名 0 0% |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | ws_write | ERROR | 章节操作：第15章 |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | ws_write | ERROR | 16 未命名 0 0% |
| HARNESS_FOLD | 折叠按钮只改视觉，检测不到文本变化 | ws_catalog | FAIL | 第一卷 25 章 |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | ws_catalog | ERROR | 章节操作：第4章 |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | ws_catalog | ERROR | 15 未命名 0 0% |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | ws_catalog | ERROR | 章节操作：第25章 |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | ws_search | ERROR | 017-第17章 未命名 |
| KNOWN_P3_404 | 空档案 404（已知 P3 噪音） | ws_search | ERROR | 沈砚 |
| P3_NOOP | 空态/加载中点击无反馈（P3 观察项） | ws_search | FAIL | 体检 |
| HARNESS_PROXY_502 | 静态代理端口耗尽；直连后端 200 | ws_structure | ERROR | 新建章节 |
| HARNESS_FOLD | 折叠按钮只改视觉，检测不到文本变化 | ws_structure | FAIL | 第一卷 28 章 |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | ws_structure | ERROR | 章节操作：第9章 |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | ws_structure | ERROR | 章节操作：第20章 |
| HARNESS_FOLD | 折叠按钮只改视觉，检测不到文本变化 | ws_tasks | FAIL | 第一卷 30 章 |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | ws_tasks | ERROR | 11 未命名 0 0% |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | ws_tasks | ERROR | 章节操作：第21章 |
| P3_NOOP | 空态/加载中点击无反馈（P3 观察项） | ws_tasks | FAIL | 刷新 |
| P3_NOOP | 空态/加载中点击无反馈（P3 观察项） | ws_tasks | FAIL | 体检 |
| P3_NOOP | 空态/加载中点击无反馈（P3 观察项） | ws_focus | FAIL | 整章生成 / 一键下一章（当前章出草稿；下一章自动修复并写入） |
| HARNESS_FOLD | 折叠按钮只改视觉，检测不到文本变化 | chat | FAIL | 第一卷 32 章 |
| P3_NOOP | 空态/加载中点击无反馈（P3 观察项） | chat | FAIL | 01 未命名 0 0% |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | chat | ERROR | 章节操作：第3章 |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | chat | ERROR | 14 未命名 0 0% |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | chat | ERROR | 25 未命名 0 0% |
| P3_NOOP | 空态/加载中点击无反馈（P3 观察项） | chat | FAIL | 续写本章 |
| P3_NOOP | 空态/加载中点击无反馈（P3 观察项） | chat | FAIL | 会话历史 |
| HARNESS_FOLD | 折叠按钮只改视觉，检测不到文本变化 | inspector | FAIL | 第一卷 34 章 |
| P3_NOOP | 空态/加载中点击无反馈（P3 观察项） | inspector | FAIL | 01 未命名 0 0% |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | inspector | ERROR | 章节操作：第4章 |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | inspector | ERROR | 15 未命名 0 0% |
| HARNESS_NAV | 导航后控件卸载（点击进入新页面，元素自然消失） | inspector | ERROR | 章节操作：第25章 |
| P3_NOOP | 空态/加载中点击无反馈（P3 观察项） | inspector | FAIL | 文风检查 |
| KNOWN_P3_TAB | 全书档案 tab 只改选中态（已知 P3） | whole_archive | FAIL | 现状 |
| KNOWN_P3_TAB | 全书档案 tab 只改选中态（已知 P3） | whole_archive | FAIL | 随章变化 |
| KNOWN_P3_TAB | 全书档案 tab 只改选中态（已知 P3） | whole_archive | FAIL | 数值 |
| P3_NOOP | 空态/加载中点击无反馈（P3 观察项） | tasks_page | FAIL | 刷新 |
| P3_NOOP | 空态/加载中点击无反馈（P3 观察项） | tasks_page | FAIL | 失败 db05_restart_probe — 0% 12-07 06:34 |
