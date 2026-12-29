/** 执行记录：时间线 + 按 trace 串联的日志。回答「昨晚跑成功了吗」「为什么这个数字没变」。 */

import { Fragment, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Select } from "../components/controls";
import { Skeleton, StaleOverlay, TableSkeleton } from "../components/Loading";
import { api, get } from "../api";
import { t } from "../i18n";
import { adminMessage } from "./messages";
import { AdminSection, STATUS_MARK, fmtClock, fmtTime } from "./shared";
import type { RunRow } from "./types";

const statusLabels: Record<string, string> = {
  ok: t("Success", "成功"),
  partial: t("Partial success", "部分成功"),
  failed: t("Failed", "失败"),
  skipped: t("Skipped", "跳过"),
  running: t("Running", "执行中"),
};

interface LogRow { ts: string; level: string; message: string }

export default function RunsPage() {
  const [params, setParams] = useSearchParams();
  const [runs, setRuns] = useState<RunRow[] | null>(null);
  const [loading, setLoading] = useState(true);
  const collector = params.get("collector") ?? "";
  const requested = params.get("status") ?? "";
  const status = Object.hasOwn(statusLabels, requested) ? requested : "";
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const [logs, setLogs] = useState<Record<number, LogRow[]>>({});
  const [logsLoading, setLogsLoading] = useState<Record<number, boolean>>({});
  const [logsError, setLogsError] = useState<Record<number, string>>({});

  function filter(field: "collector" | "status", value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(field, value);
    else next.delete(field);
    setParams(next);
  }

  useEffect(() => {
    const controller = new AbortController();
    const q = new URLSearchParams({ limit: "150" });
    if (collector) q.set("collector", collector);
    if (status) q.set("status", status);
    setError("");
    setLoading(true);
    api<RunRow[]>(`/api/runs?${q}`, { signal: controller.signal }).then(rows => {
      if (!controller.signal.aborted) {
        setRuns(rows);
        setLoading(false);
      }
    }).catch((err: Error) => {
      if (!controller.signal.aborted) {
        setError(err.message);
        setLoading(false);
      }
    });
    return () => controller.abort();
  }, [collector, status, revision]);

  const toggleLogs = (id: number) => {
    if (open === id) { setOpen(null); return; }
    setOpen(id);
    if (!logs[id] && !logsLoading[id]) {
      setLogsLoading((old) => ({ ...old, [id]: true }));
      setLogsError((old) => ({ ...old, [id]: "" }));
      get<LogRow[]>(`/api/runs/${id}/logs`)
        .then((rows) => setLogs((old) => ({ ...old, [id]: rows })))
        .catch((err: Error) => setLogsError((old) => ({ ...old, [id]: err.message })))
        .finally(() => setLogsLoading((old) => ({ ...old, [id]: false })));
    }
  };

  if (runs === null && loading) {
    return <TableSkeleton rows={8} cols={7} />;
  }

  const list = runs ?? [];
  // 当前筛选的采集器也列出来：它可能一条记录都没有，否则下拉框会是空白
  const collectors = [...new Set([...list.map((r) => r.collector_key), collector].filter(Boolean))].sort();

  return (
    <AdminSection
      title={t("Run history", "执行记录")}
      actions={
        <span className="admin-actions">
          <Select aria-label={t("Collector", "采集器")} value={collector}
            onChange={value => filter("collector", value)}
            options={[{ value: "", label: t("All collectors", "全部采集器") },
              ...collectors.map(value => ({ value, label: value }))]} />
          <Select aria-label={t("Status", "状态")} value={status}
            onChange={value => filter("status", value)}
            options={[{ value: "", label: t("All statuses", "全部状态") },
              ...Object.entries(statusLabels).map(([value, label]) => ({ value, label }))]} />
          <button className="btn" disabled={loading} onClick={() => setRevision(value => value + 1)}>
            {loading ? t("Refreshing…", "刷新中…") : t("Refresh", "刷新")}
          </button>
        </span>
      }
    >
      <p className="hint">
        {t(
          "Select a run to view its logs. Overlapping runs are skipped. If a collector keeps fetching zero records beyond the usual reporting delay, check Data health.",
          "点击记录查看日志。上一轮仍在执行时，新触发会被跳过。如果抓取数持续为 0 且超出正常数据延迟，请检查「数据健康」页。",
        )}
      </p>
      {error && <p role="alert" className="alert critical">{error}</p>}
      <StaleOverlay loading={loading}>
        <div className="scroll-x">
          <table className="data runs">
            <thead>
              <tr>
                <th>{t("Collection", "采集")}</th><th>{t("Rebuild", "看板重建")}</th><th>{t("Collector", "采集器")}</th><th>{t("Trigger", "触发")}</th><th>{t("Started", "开始")}</th>
                <th>{t("Duration", "耗时")}</th><th>{t("Fetched", "抓取")}</th><th>{t("Skipped", "跳过")}</th><th>{t("Details", "说明")}</th>
              </tr>
            </thead>
            <tbody>
              {list.map((r) => (
                <Fragment key={r.id}>
                  <tr className={`run-row ${r.status}`}
                      onClick={() => toggleLogs(r.id)}>
                    <td><span className={`run-status ${r.status}`}>
                      {STATUS_MARK[r.status] ?? "?"} {statusLabels[r.status] ?? r.status}</span></td>
                    <td><span className={`run-status ${r.rebuild_status ?? ""}`}>
                      {statusLabels[r.rebuild_status ?? ""] ?? "—"}
                    </span></td>
                    <td>{r.collector_key}</td>
                    <td>{r.trigger}</td>
                    <td>{fmtTime(r.started_at)}</td>
                    <td>{r.duration_ms != null ? `${(r.duration_ms / 1000).toFixed(1)}s` : "—"}</td>
                    <td>{r.fetched}</td>
                    <td>{r.skipped}</td>
                    <td className="run-error">{adminMessage(r.error ?? "")}</td>
                  </tr>
                  {open === r.id && (
                    <tr className="run-logs-row" key={`logs-${r.id}`}>
                      <td colSpan={9}>
                        <div className="run-logs">
                          <div className="rl-head">{t("Trace", "跟踪 ID")} {r.trace_id}
                            {Object.keys(r.stats).length > 0 &&
                              ` · ${t("Stats", "统计")} ${JSON.stringify(r.stats)}`}
                          </div>
                          {logsLoading[r.id] ? (
                            <div className="run-logs-skel" aria-busy="true" aria-label={t("Loading logs", "正在加载日志")}>
                              <Skeleton width="78%" height={13} radius={6} />
                              <Skeleton width="62%" height={13} radius={6} />
                              <Skeleton width="86%" height={13} radius={6} />
                              <Skeleton width="48%" height={13} radius={6} />
                            </div>
                          ) : logsError[r.id] ? (
                            <div className="rl-line error">{adminMessage(logsError[r.id])}</div>
                          ) : (
                            <>
                              {(logs[r.id] ?? []).map((l, i) => (
                                <div key={i} className={`rl-line ${l.level}`}>
                                  <span className="rl-ts">{fmtClock(l.ts)}</span> {l.message}
                                </div>
                              ))}
                              {logs[r.id]?.length === 0 && (
                                <div className="rl-line">{t("No logs for this run.", "（这次执行没有产生日志）")}</div>
                              )}
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
        {!error && !list.length && <p className="empty">{t("No runs found.", "还没有执行记录。")}</p>}
      </StaleOverlay>
    </AdminSection>
  );
}
