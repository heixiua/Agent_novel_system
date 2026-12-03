import { useCallback, useEffect, useState } from "react";
import { api } from "@/api/client";
import { IconChevronDown, IconPen } from "@/components/icons";

type Arc = { code: string; name: string; start: number; end: number };
type Volume = { volume: number; arcs: Arc[] };

/**
 * 卷弧地图（对齐 ainovel-cli 的「卷弧双层滚动规划」）
 *
 * 设计：
 * - 一次只展开一卷，弧按章号区间排列
 * - 每弧显示「第X-Y章」+ 细纲覆盖情况
 * - 点某弧的「生成细纲」→ 只生成该弧缺的第一章（滚动，不一次规划全书）
 */
export function ArcMapPanel({ bookId, onOpenOutline }: { bookId: string; onOpenOutline?: (n: number) => void }) {
  const [vols, setVols] = useState<Volume[]>([]);
  const [span, setSpan] = useState<[number, number] | null>(null);
  const [openVol, setOpenVol] = useState<number | null>(1);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [busyArc, setBusyArc] = useState<string | null>(null);
  const [msg, setMsg] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await api.getArcMap(bookId);
      setVols(r.volumes);
      setSpan(r.chapter_span);
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, [bookId]);

  useEffect(() => {
    void load();
  }, [load]);

  /** 滚动生成：只生成该弧里第一个"没有细纲"的章 */
  async function rollArc(a: Arc) {
    setBusyArc(a.code);
    setMsg("");
    try {
      // 先定位该弧起始章，看是否已有细纲
      const loc = await api.locateChapter(bookId, a.start);
      if (loc.has_detail) {
        setMsg(`${a.code} 起始章已有细纲，跳过`);
        setBusyArc(null);
        return;
      }
      const r = await api.rollDetail(bookId, {
        startChapter: a.start,
        count: 1,
        instruction: `本弧为 ${a.code}《${a.name}》（第${a.start}-${a.end}章），请按弧目标写第${a.start}章细纲`,
      });
      const res = r.results?.[0];
      if (res?.ok && res.saved) {
        setMsg(`已生成 ${res.saved}（${res.chars} 字，${res.elapsed}s）`);
        onOpenOutline?.(a.start);
      } else if (res?.skipped) {
        setMsg(res.reason ?? "已存在");
      } else {
        setMsg(`失败：${res?.problems?.join("；") ?? res?.error ?? "未知"}`);
      }
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "生成失败");
    } finally {
      setBusyArc(null);
    }
  }

  if (loading) return <p className="px-3 py-2 text-sm text-ink-3">加载中…</p>;
  if (err) return <p className="px-3 py-2 text-sm text-danger">{err}</p>;

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className="shrink-0 px-3 pb-2">
        <p className="text-2xs text-ink-3">
          {vols.length} 卷 · {vols.reduce((s, v) => s + v.arcs.length, 0)} 弧
          {span && ` · 第${span[0]}–${span[1]}章`}
        </p>
        {msg && <p className="mt-1 text-2xs text-accent">{msg}</p>}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-4">
        {vols.map((v) => {
          const open = openVol === v.volume;
          return (
            <div key={v.volume} className="mb-1">
              <button
                onClick={() => setOpenVol(open ? null : v.volume)}
                className="flex w-full items-center gap-1.5 px-2 py-1.5 text-left hover:bg-line/40"
              >
                <IconChevronDown
                  size={12}
                  className={"text-ink-3 transition-transform " + (open ? "" : "-rotate-90")}
                />
                <span className="text-[13px] font-medium text-ink">第{v.volume}卷</span>
                <span className="ml-auto text-2xs text-ink-3">{v.arcs.length} 弧</span>
              </button>

              {open && (
                <ul className="pb-2">
                  {v.arcs.map((a) => (
                    <li
                      key={a.code}
                      className="flex items-center gap-2 px-2 py-1 pl-6 text-xs hover:bg-line/30"
                    >
                      <span className="shrink-0 font-mono text-2xs text-ink-3">{a.code}</span>
                      <span className="min-w-0 flex-1 truncate text-ink" title={a.name}>
                        {a.name}
                      </span>
                      <span className="shrink-0 text-2xs text-ink-3">
                        {a.start}–{a.end}
                      </span>
                      <button
                        onClick={() => void rollArc(a)}
                        disabled={busyArc !== null}
                        title="生成该弧起始章的细纲（滚动规划）"
                        className="shrink-0 rounded p-0.5 text-ink-3 hover:bg-active hover:text-accent disabled:opacity-40"
                      >
                        <IconPen size={11} />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
