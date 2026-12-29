/** 采集器：调度配置（cron 可改可复位）、启停、立即运行。 */

import { useEffect, useState } from "react";
import { get, patch, post } from "../api";
import { TableSkeleton } from "../components/Loading";
import { InfoTip } from "../components/ui";
import { t } from "../i18n";
import { collectorLabel } from "./fields";
import { adminMessage } from "./messages";
import { AdminSection, STATUS_MARK, fmtTime, run, useMessage } from "./shared";
import type { CollectorRow } from "./types";

const PROVIDER_LABEL: Record<string, string> = {
  apple: "App Store Connect", play: "Google Play", github: "GitHub",
};

export default function CollectorsPage() {
  const [rows, setRows] = useState<CollectorRow[] | null>(null);
  const [cronDraft, setCronDraft] = useState<Record<number, string>>({});
  const { show, node: msgNode } = useMessage();

  const reload = () => get<CollectorRow[]>("/api/collectors").then(setRows);
  useEffect(() => {
    let mounted = true;
    get<CollectorRow[]>("/api/collectors").then(
      (data) => { if (mounted) setRows(data); },
      (e: Error) => {
        if (!mounted) return;
        show("err", e.message);
        setRows([]);
      },
    );
    return () => { mounted = false; };
  }, []);

  const saveCron = (row: CollectorRow) => {
    const draft = cronDraft[row.id];
    if (draft === undefined || draft === (row.cron ?? "")) return;
    run(show, async () => {
      await patch(`/api/collectors/${row.id}`, { cron: draft });
      await reload();
    }, draft ? t("Schedule updated", "cron 已更新") : t("Default schedule restored", "已恢复默认节奏"));
  };

  const toggle = (row: CollectorRow) => run(show, async () => {
    await patch(`/api/collectors/${row.id}`, { enabled: !row.enabled });
    await reload();
  }, row.enabled ? t("Disabled", "已停用") : t("Enabled", "已启用"));

  const runNow = (row: CollectorRow) => run(show, async () => {
    await post(`/api/collectors/${row.id}/run`);
  }, t(
    `${collectorLabel(row.collector_key, row.name)} started. Check Run history for progress.`,
    `${row.name} 已开始执行，进度请看「执行记录」页。`,
  ));

  const list = rows ?? [];
  const groups = ["apple", "play", "github"]
    .map((p) => ({ provider: p, rows: list.filter((r) => r.provider === p) }))
    .filter((g) => g.rows.length);

  return (
    <>
      {msgNode}
      <p className="hint admin-hint-row" style={{ margin: "0 0 12px" }}>
        <span>
          {t(
            "Edit a 5-field cron expression (server time zone) or leave blank to use the default schedule.",
            "cron 使用系统时区（分、时、日、月、周），留空跟随默认节奏。",
          )}
        </span>
        <InfoTip
          label={t("Schedule rules", "调度说明")}
          text={t(
            "Use five cron fields (minute, hour, day of month, month, day of week) in the server time zone. Leave blank to follow the default schedule, including future updates. AppDials skips a run if the previous one is still running.",
            "cron 使用系统时区，共 5 段（分、时、日、月、周）。留空跟随默认节奏，升级后默认值的调整也会自动生效。若上一轮尚未结束，本次触发会记为「跳过」。",
          )}
        />
      </p>
      {rows === null ? (
        <TableSkeleton rows={6} cols={6} />
      ) : groups.length === 0 ? (
        <AdminSection title={t("Collectors", "采集器")}>
          <p className="empty">
            {t(
              "To create collectors, add an account under Connections, then link a target under Apps.",
              "在「连接」页配置平台账号，再到「应用」页添加目标，即可创建采集器。",
            )}
          </p>
        </AdminSection>
      ) : (
        groups.map((g) => (
          <AdminSection key={g.provider} title={PROVIDER_LABEL[g.provider] ?? g.provider}>
            <div className="scroll-x">
              <table className="data collectors">
                <thead>
                  <tr>
                    <th>{t("Collector", "采集器")}</th><th>{t("Scope", "作用域")}</th><th>cron</th>
                    <th>{t("Next run", "下次运行")}</th><th>{t("Last run", "最近一次")}</th><th></th>
                  </tr>
                </thead>
                <tbody>
                  {g.rows.map((row) => (
                    <tr key={row.id} className={row.enabled ? "" : "disabled"}>
                      <td>
                        <b>{collectorLabel(row.collector_key, row.name)}</b>
                        <span className="col-key">{row.collector_key}</span>
                      </td>
                      <td>{row.scope_label}</td>
                      <td>
                        <input
                          className="cron-input"
                          value={cronDraft[row.id] ?? row.cron ?? ""}
                          placeholder={`${t("Default", "默认")} ${row.effective_cron}`}
                          aria-label={`${row.collector_key} · ${row.scope_label} · cron`}
                          onChange={(e) =>
                            setCronDraft((old) => ({ ...old, [row.id]: e.target.value }))}
                          onBlur={() => saveCron(row)}
                        />
                      </td>
                      <td className="next-run">
                        {row.enabled
                          ? (row.next_run_at ? fmtTime(row.next_run_at) : "—")
                          : t("Disabled", "已停用")}
                      </td>
                      <td>
                        {row.last_status ? (
                          <span className={`run-status ${row.last_status}`}>
                            {STATUS_MARK[row.last_status] ?? "?"} {fmtTime(row.last_run_at)}
                            {row.last_status === "ok" && ` · ${t("Fetched", "抓取")} ${row.last_fetched}`}
                            {row.last_error && <em title={adminMessage(row.last_error)}> · {adminMessage(row.last_error).slice(0, 40)}</em>}
                          </span>
                        ) : t("No runs yet", "还没跑过")}
                      </td>
                      <td className="admin-actions">
                        <button className="btn" onClick={() => runNow(row)}>{t("Run now", "立即运行")}</button>
                        <button className="btn" onClick={() => toggle(row)}>
                          {row.enabled ? t("Disable", "停用") : t("Enable", "启用")}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </AdminSection>
        ))
      )}
    </>
  );
}
