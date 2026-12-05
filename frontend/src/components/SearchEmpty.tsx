import { IconSearch } from "@/components/icons";

/** 空搜索：说明没有结果 + 给一个明确出口，不放插画。 */
export function SearchEmpty({
  query,
  hint,
  onClear,
}: {
  query: string;
  hint: string;
  onClear: () => void;
}) {
  return (
    <div className="search-empty" role="status">
      <span className="search-empty-icon" aria-hidden="true">
        <IconSearch size={17} />
      </span>
      <p className="search-empty-title" title={query}>
        没有找到“{query}”
      </p>
      <p className="search-empty-hint">{hint}</p>
      <button type="button" className="btn-ghost search-empty-action" onClick={onClear}>
        清除搜索
      </button>
    </div>
  );
}
