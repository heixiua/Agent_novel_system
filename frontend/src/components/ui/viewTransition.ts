import { flushSync } from "react-dom";

type ViewTransitionDocument = Document & {
  startViewTransition?: (callback: () => void) => { finished: Promise<void> };
};

/**
 * 三张设定卡的最大化/还原：有 View Transition 时走共享元素，
 * 不支持时瞬时切换（不假装有动画）。
 *
 * 注意：回调里必须 flushSync，否则 React 会把 DOM 更新推迟到
 * startViewTransition 的快照之后，新旧两帧就抓不到卡片几何差。
 */
export function toggleWithViewTransition(update: () => void, el?: HTMLElement | null) {
  const doc = document as ViewTransitionDocument;
  if (typeof doc.startViewTransition !== "function") {
    update();
    return;
  }

  if (el) el.dataset.motion = "view-transition";
  const transition = doc.startViewTransition(() => {
    flushSync(update);
  });
  void transition.finished.finally(() => {
    if (el) delete el.dataset.motion;
  });
}
