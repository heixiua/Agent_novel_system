import { useRef, type RefObject } from "react";
import { IconClose, IconSearch } from "@/components/icons";

/**
 * 左栏搜索条（界面设计，不是动效）：
 * - 放大镜是真实按钮，点击回到输入框（不再只是装饰图标）
 * - 有内容时右侧出现清除键；空态显示 Ctrl K 提示
 * - 外层负责纸面凹槽与聚焦光圈，输入框本身不再画第二层边框
 */
export function SearchField({
  value,
  onChange,
  placeholder,
  ariaLabel,
  inputRef,
  hint = "Ctrl K",
  className = "",
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder: string;
  ariaLabel: string;
  inputRef?: RefObject<HTMLInputElement | null>;
  hint?: string;
  className?: string;
}) {
  const localRef = useRef<HTMLInputElement>(null);
  const ref = inputRef ?? localRef;
  const hasValue = value.length > 0;

  return (
    <div className={"search-box " + className} data-filled={hasValue}>
      <button
        type="button"
        className="search-box-go"
        aria-label={ariaLabel}
        title={ariaLabel}
        onClick={() => ref.current?.focus()}
      >
        <IconSearch size={14} />
      </button>
      <input
        ref={ref}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape" && hasValue) {
            e.preventDefault();
            e.stopPropagation();
            onChange("");
            requestAnimationFrame(() => ref.current?.focus());
          }
        }}
        placeholder={placeholder}
        aria-label={ariaLabel}
        aria-keyshortcuts="Control+K"
        className="search-box-input"
      />
      {hasValue ? (
        <button
          type="button"
          className="search-box-clear"
          aria-label="清除搜索"
          title="清除搜索（Esc）"
          onClick={() => {
            onChange("");
            requestAnimationFrame(() => ref.current?.focus());
          }}
        >
          <IconClose size={11} />
        </button>
      ) : (
        <kbd className="search-box-kbd" aria-hidden="true">
          {hint}
        </kbd>
      )}
    </div>
  );
}
