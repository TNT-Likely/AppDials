import { useContext, useEffect, useState } from "react";
import { adminMessage } from "../admin/messages";
import type { RunRow } from "../admin/types";
import { api, ApiError, post } from "../api";
import { invalidateBoards, RefreshBoardContext } from "../data";
import { t } from "../i18n";

export function useRefreshRuns(app?: string, collector?: string) {
  const refreshBoard = useContext(RefreshBoardContext);
  const [submitting, setSubmitting] = useState(false);
  const [runIds, setRunIds] = useState<number[]>([]);
  const [results, setResults] = useState<RunRow[]>([]);
  const [error, setError] = useState("");
  const busy = submitting || (runIds.length > 0 && !error);

  useEffect(() => {
    if (runIds.length === 0 || error) return;
    const controller = new AbortController();
    const completed = new Map<number, RunRow>();
    let timer: number;

    async function poll() {
      try {
        const pending = runIds.filter(id => !completed.has(id));
        const runs = await Promise.all(pending.map(id =>
          api<RunRow>(`/api/runs/${id}`, { signal: controller.signal })));
        if (controller.signal.aborted) return;
        for (const run of runs) {
          if (run.status !== "running") completed.set(run.id, run);
        }
        if (completed.size < runIds.length) {
          timer = window.setTimeout(poll, 2500);
          return;
        }
        const finished = Array.from(completed.values());
        if (finished.some(run => run.rebuild_status === "ok")) {
          invalidateBoards();
          refreshBoard();
        }
        setResults(finished);
        setRunIds([]);
      } catch (err) {
        if (!controller.signal.aborted) setError(adminMessage((err as Error).message));
      }
    }

    void poll();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [runIds, error, refreshBoard]);

  async function refresh() {
    if (!app || busy) return;
    setError("");
    if (runIds.length > 0) return;
    setSubmitting(true);
    setResults([]);
    try {
      const query = new URLSearchParams({ app });
      if (collector) query.set("collector", collector);
      const result = await post<{ run_ids: number[] }>(`/api/data/refresh?${query}`);
      setRunIds(result.run_ids);
    } catch (err) {
      setError(err instanceof ApiError && err.status === 403
        ? t("Live refresh is unavailable in sample instances.", "示例实例无法连接平台刷新。")
        : adminMessage((err as Error).message));
    } finally {
      setSubmitting(false);
    }
  }

  return { busy, error, refresh, results, tracking: runIds.length > 0 };
}
