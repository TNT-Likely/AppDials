import { Card, DataTable, KpiRow, SourceBadges } from "../components/ui";
import type { SourceKey } from "../components/ui";
import { fmt, useMetrics } from "../data";
import { displayText, t } from "../i18n";

const STATE_TEXT: Record<string, string> = {
  ok: t("Connected", "已接入"),
  covered: t("Covered by another source", "空通道，指标另有来源"),
  waiting: t("Waiting for data", "等对方产出数据"),
  off: t("Not configured", "未配置"),
};

const PLAT_SRC: Record<string, SourceKey> = { iOS: "ios", Android: "play", GitHub: "github" };

export default function Health() {
  const d = useMetrics();
  const fresh = d.freshness ?? [];
  const worst = fresh.reduce((m, r) => Math.max(m, r.lag_days ?? 0), 0);
  const c = d.coverage ?? {};
  const recoverable = c.daily_missing_still_recoverable ?? [];
  const lost = c.daily_missing_past_apple_window ?? [];

  return (
    <>
      <SourceBadges />

      {d.app.apple_id && <KpiRow
        tiles={[
          { label: t("Days with data", "有数据的天数"), value: c.daily_days_with_data ?? null, note: t("Daily sales reports", "每日销售报告") },
          { label: t("Days requested", "已请求的天数"), value: c.daily_days_recorded ?? null,
            note: t("Includes days without a report", "含未返回报告的日期") },
          { label: t("Monthly reports", "月报告"), value: c.monthly_recorded ?? null },
          { label: t("Weekly reports", "周报告"), value: c.weekly_recorded ?? null },
          {
            label: t("Recoverable gaps", "还能补的缺口"),
            value: recoverable.length,
            note: recoverable.length ? t("Retry on next run", "下次 collect 会自动补") : t("No gaps", "无缺口"),
          },
          {
            label: t("Longest delay", "最大滞后"),
            value: fresh.some(r => r.lag_days !== null) ? worst : null,
            unit: t(" days", " 天"),
            note: t("Across all reports", "各数据线里最旧的一条，见下表"),
          },
          {
            label: t("Expired gaps", "已永久丢失"),
            value: lost.length,
            note: lost.length ? t("Outside the download window", "超过报告下载期限") : t("None", "无"),
          },
        ]}
      />}

      <Card
        title={t("Data freshness", "各数据线的新鲜度")}
        hint={t("Publishing schedules vary across providers and reports. Check the latest date before comparing periods.",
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
        title={t("Source status", "数据源接入状态")}
        hint={t("Set up unconfigured sources in Settings. A report may take time to arrive or be covered by another source.",
          "未配置的数据源可在管理页接入。尚未生成的报告需要等待，也可能已有其他通道覆盖同一指标。")}
      >
        <DataTable
          columns={[t("Source", "数据源"), t("Status", "状态"), t("Details", "说明")]}
          rows={Object.entries(d.source_status ?? {}).map(([label, s]) => [
            displayText(label),
            STATE_TEXT[s.state] ?? s.state,
            displayText(s.detail),
          ])}
        />
      </Card>

      {d.app.apple_id && <Card
        title={t("Local coverage", "本地历史覆盖")}
        hint={t("Reports outside the provider’s download window are only available from your saved copies.",
          "超过平台下载期限的报告只能从已保存的副本中恢复。")}
      >
        <DataTable
          columns={[t("Metric", "项"), t("Value", "值")]}
          rows={[
            [t("First date", "最早有数据"), c.daily_earliest ?? "—"],
            [t("Last date", "最新有数据"), c.daily_latest ?? "—"],
            [t("Last check", "体检时间"), (c.checked_at ?? "—").replace("T", " ").replace("+00:00", " UTC")],
            [t("Recoverable gaps", "还能补的缺口"), recoverable.length ? fmt(recoverable.length) + t(" days", " 天") : t("None", "无")],
            [t("Expired gaps", "已过期的缺口"), lost.length
              ? t(`${lost.length} days (earliest: ${lost[0]})`, `${lost.length} 天（最早 ${lost[0]}）`)
              : t("None", "无")],
          ]}
        />
      </Card>}

      {recoverable.length > 0 && (
        <Card title={t("Pending dates", "待补的日期")}
          hint={t("The next collection will retry these dates.", "下次采集将自动重试这些日期。")}>
          <DataTable columns={[t("Date", "日期")]} rows={recoverable.slice(0, 100).map((day) => [day])} />
          {recoverable.length > 100 && (
            <p className="hint">{t(`Showing the first 100 of ${fmt(recoverable.length)} days.`, `仅列出前 100 条，共 ${fmt(recoverable.length)} 条。`)}</p>
          )}
        </Card>
      )}
    </>
  );
}
