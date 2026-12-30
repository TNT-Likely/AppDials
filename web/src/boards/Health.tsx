import { useSearchParams } from "react-router-dom";
import { Card, DataTable, KpiRow, PageTabs } from "../components/ui";
import type { SourceKey } from "../components/ui";
import DataTools from "../components/DataTools";
import { demo } from "../demo/mode";
import { fmt, useMetrics } from "../data";
import { displayText, t } from "../i18n";

const STATE_TEXT: Record<string, string> = {
  ok: t("Connected", "已接入"),
  covered: t("Covered by another source", "空通道，指标另有来源"),
  waiting: t("Waiting for data", "等对方产出数据"),
  off: t("Not configured", "未配置"),
};

const PLAT_SRC: Record<string, SourceKey> = { iOS: "ios", Android: "play", GitHub: "github" };

type HealthTab = "status" | "tools";

export default function Health() {
  const d = useMetrics();
  const [params, setParams] = useSearchParams();
  const fresh = d.freshness ?? [];
  const worst = fresh.reduce((m, r) => Math.max(m, r.lag_days ?? 0), 0);
  const c = d.coverage ?? {};
  const hasCoverage = Boolean(d.app.apple_id && (c.checked_at || c.daily_days_recorded != null));
  const recoverable = c.daily_missing_still_recoverable ?? [];
  const lost = c.daily_missing_past_apple_window ?? [];
  const sources = Object.entries(d.source_status ?? {});

  const showTools = !demo && Boolean(d.app.key);
  const hasLegacyBaseline = showTools && (
    fresh.some((row) => /人工基线|manual baseline/i.test(row.source ?? "")) ||
    sources.some(([, status]) => /人工基线|manual baseline/i.test(`${status.detail ?? ""} ${status.hint ?? ""}`))
  );
  const activeTab: HealthTab = showTools && params.get("tab") === "tools" ? "tools" : "status";
  const setTab = (nextTab: HealthTab) => {
    const next = new URLSearchParams(params);
    if (nextTab === "status") next.delete("tab");
    else next.set("tab", nextTab);
    setParams(next, { replace: true });
  };

  return (
    <>
      {showTools && (
        <div className="health-tabs">
          <PageTabs<HealthTab>
            ariaLabel={t("Data health views", "数据健康视图")}
            value={activeTab}
            onChange={setTab}
            items={[
              { key: "status", label: t("Sync status", "同步状态") },
              {
                key: "tools",
                label: t("Repair & export", "补采与导出"),
                badge: recoverable.length > 0 ? recoverable.length : undefined,
              },
            ]}
          />
        </div>
      )}

      {activeTab === "tools" && showTools && d.app.key ? (
        <DataTools app={d.app.key} key={d.app.key} apple={!!d.app.apple_id} recentGap={recoverable[0]} />
      ) : (
        <>
          {hasLegacyBaseline && (
            <div className="alert info" style={{ marginBottom: "var(--gap)", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" }}>
              <span className="txt">
                <b>{t("Legacy manual baseline records detected.", "检测到历史静态基线记录。")}</b>{" "}
                {t(
                  "Clean retired baseline snapshots and rebuild dashboards using live API data.",
                  "可前往清理退役的静态基线快照并基于平台 API 数据重算看板。",
                )}
              </span>
              <button type="button" className="btn" onClick={() => setTab("tools")}>
                {t("Clean & rebuild →", "去清理并重算 →")}
              </button>
            </div>
          )}
          {hasCoverage && (
            <div className="health-stats">
              <KpiRow dense tiles={[
                { label: t("Days with data", "有数据的天数"), value: c.daily_days_with_data ?? null, note: t("Daily sales reports", "每日销售报告") },
                {
                  label: t("Unrequested days", "未请求的天数"),
                  value: c.daily_missing_still_recoverable?.length ?? null,
                  note: t("Within the download window", "仍在下载期限内"),
                },
                {
                  label: t("Longest delay", "最大滞后"),
                  value: fresh.some(r => r.lag_days !== null) ? worst : null,
                  unit: t(" days", " 天"),
                  note: t("Across all reports", "所有报告"),
                },
                {
                  label: t("Expired gaps", "已过下载期限"),
                  value: c.daily_missing_past_apple_window?.length ?? null,
                  note: t("Outside the download window", "超过报告下载期限"),
                },
              ]} />
            </div>
          )}

          <div className="w-grid">
            <Card
              className="span-7"
              title={t("Data freshness", "各数据线的新鲜度")}
              info={t("Publishing schedules vary across providers and reports. Check the latest date before comparing periods.",
                "各平台和报告的发布节奏不同。跨平台比较时，请先查看各自的最新日期。")}
            >
              <div className="fresh-rows">
                {fresh.map((r) => (
                  <div className={`fresh-row ${r.late ? "late" : r.lag_days === null ? "" : "ok"}`} key={`${r.platform}-${r.metric}`}>
                    <span className={`src-chip ${PLAT_SRC[r.platform] ?? ""}`}>{r.platform}</span>
                    <span className="fr-metric">{displayText(r.metric)}</span>
                    <span className="fr-date">{r.latest ?? t("No data", "无数据")}</span>
                    <span className="fr-lag">
                      {r.lag_days === null ? "—" : r.lag_days === 0 ? t("Today", "当天") : t(`${r.lag_days}d ago`, `落后 ${r.lag_days} 天`)}
                    </span>
                    <span className="fr-src">{displayText(r.source)} · {t(`Expected ≤ ${r.expected}d`, `预期 ≤ ${r.expected} 天`)}</span>
                  </div>
                ))}
              </div>
            </Card>

            <Card
              className="span-5"
              title={t("Source status", "数据源接入状态")}
              info={t("Set up unconfigured sources in Settings. A report may take time to arrive or be covered by another source.",
                "未配置的数据源可在管理页接入。尚未生成的报告需要等待，也可能已有其他通道覆盖同一指标。")}
            >
              {sources.length === 0 ? (
                <p className="empty">{t("No sources configured.", "暂无数据源状态记录。")}</p>
              ) : (
                <div className="source-status-list">
                  {sources.map(([label, s]) => (
                    <div className="source-status-row" key={label}>
                      <div className="source-status-head">
                        <span className={`badge ${s.state}`}>
                          <span className="dot" />
                          {displayText(label)}
                        </span>
                        <span className="source-status-state">{STATE_TEXT[s.state] ?? s.state}</span>
                      </div>
                      {(s.detail || s.hint) && (
                        <p className="source-status-detail">
                          {displayText(s.detail || s.hint || "")}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </Card>
          </div>

          {(hasCoverage || recoverable.length > 0) && (
            <div className={hasCoverage && recoverable.length > 0 ? "grid2" : undefined}>
              {hasCoverage && (
                <Card
                  title={t("Local coverage", "本地历史覆盖")}
                  info={t("Reports outside the provider’s download window are only available from your saved copies.",
                    "超过平台下载期限的报告只能从已保存的副本中恢复。")}
                >
                  <DataTable
                    open
                    columns={[t("Metric", "项"), t("Value", "值")]}
                    rows={[
                      [t("First date", "最早有数据"), c.daily_earliest ?? "—"],
                      [t("Last date", "最新有数据"), c.daily_latest ?? "—"],
                      [t("Last check", "体检时间"), (c.checked_at ?? "—").replace("T", " ").replace("+00:00", " UTC")],
                      [t("Days requested (including empty reports)", "已请求的天数（含未返回报告的日期）"), fmt(c.daily_days_recorded)],
                      [t("Monthly reports", "月报告"), fmt(c.monthly_recorded)],
                      [t("Weekly reports", "周报告"), fmt(c.weekly_recorded)],
                      [t("Unrequested days in the download window", "仍在下载期限内的未请求天数"), fmt(c.daily_missing_still_recoverable?.length)],
                      [t("Expired gaps", "已过期的缺口"), lost.length
                        ? t(`${lost.length} days (earliest: ${lost[0]})`, `${lost.length} 天（最早 ${lost[0]}）`)
                        : fmt(c.daily_missing_past_apple_window?.length)],
                    ]}
                  />
                </Card>
              )}

              {recoverable.length > 0 && (
                <Card
                  title={t("Pending dates", "待补的日期")}
                  info={t("Daily sales reports still inside the download window.", "仍在下载期限内、尚未请求的销售日报。")}
                  action={showTools ? (
                    <button type="button" className="btn" onClick={() => setTab("tools")}>
                      {t("Repair gaps →", "去补采 →")}
                    </button>
                  ) : undefined}
                >
                  <DataTable open columns={[t("Date", "日期")]} rows={recoverable.slice(0, 100).map((day) => [day])} />
                  {recoverable.length > 100 && (
                    <p className="foot-note">{t(`Showing the first 100 of ${fmt(recoverable.length)} days.`, `仅列出前 100 条，共 ${fmt(recoverable.length)} 条。`)}</p>
                  )}
                </Card>
              )}
            </div>
          )}
        </>
      )}
    </>
  );
}
