import { Link } from "react-router-dom";
import { AreaChart } from "../components/charts";
import { Card, DataTable, KpiRow, SourceBanner } from "../components/ui";
import { fmt, useMetrics } from "../data";
import { t } from "../i18n";

export default function Trends() {
  const d = useMetrics();
  const daily = d.daily_downloads ?? [];
  const weekly = d.weekly_downloads ?? [];
  const ma = d.moving_average_7d ?? [];
  const periods = d.period_compare ?? [];
  const impact = d.release_impact ?? [];

  const windowed = daily.slice(-120);
  const inWindow = new Set(windowed.map((p) => p.date));

  return (
    <>
      <SourceBanner src="ios" label="App Store Connect · iOS" />

      <KpiRow
        tiles={periods.map((p) => ({
          label: t(`Downloads · ${p.period.replace(/^近 (\d+) 天$/, "$1 days")}`, `${p.period}下载`),
          platform: "iOS",
          value: p.current,
          delta: p.delta_pct,
          primary: true,
          note: t(`Previous ${fmt(p.previous)} · Daily average ${p.daily_avg}`, `上期 ${fmt(p.previous)} · 日均 ${p.daily_avg}`),
        }))}
      />

      <Card
        title={t("Weekly downloads", "每周下载与环比")}
        hint={t("Only complete weeks are included.", "只统计完整的周。")}
      >
        <AreaChart
          points={weekly.map((w) => ({ x: w.week_start.slice(5), y: w.value, label: w.week_start }))}
        />
        <DataTable
          columns={[t("Week of", "周起始"), t("Downloads", "下载"), t("Change", "环比"), t("Updates", "更新次数")]}
          rows={weekly
            .slice()
            .reverse()
            .map((w) => [
              w.week_start,
              fmt(w.value),
              w.wow_pct === null || w.wow_pct === undefined
                ? "—"
                : `${w.wow_pct >= 0 ? "+" : ""}${w.wow_pct}%`,
              fmt(w.updates),
            ])}
        />
      </Card>

      <Card
        title={t("Daily downloads", "日下载与 7 日移动平均")}
        hint={t("The seven-day average smooths out weekday and weekend differences.", "7 日移动平均可平滑工作日和周末的差异。")}
      >
        <div className="legend">
          <span className="item">
            <span className="swatch" style={{ background: "var(--series-1)" }} />
            {t("Downloads", "每日下载")}
          </span>
          <span className="item">
            <span className="swatch" style={{ background: "var(--series-2)" }} />
            {t("7-day average", "7 日移动平均")}
          </span>
        </div>
        <AreaChart
          points={windowed.map((p) => ({ x: p.date.slice(5), y: p.value, label: p.date }))}
          height={240}
          overlay={{
            label: t("7-day average", "7 日移动平均"),
            points: ma
              .filter((p) => inWindow.has(p.date))
              .map((p) => ({ x: p.date.slice(5), y: p.value, label: p.date })),
          }}
        />
      </Card>

      <Card
        title={t("Release comparison", "发版效果")}
        hint={t("Compares seven days before and after version creation. Rollout can start later, and nearby releases can affect both windows.",
          "比较版本创建日前后各 7 天的下载量。实际放量可能更晚，观察窗口重叠时也会受相邻版本影响。")}
      >
        <Link className="review-link" to={`/releases?app=${encodeURIComponent(d.app.key ?? "")}&source=ios`}>{t("View conversion, updates and reviews by release →", "按版本查看转化、更新和评论 →")}</Link>
        <DataTable
          columns={[t("Version", "版本"), t("Date", "日期"), t("7 days before", "前 7 天"), t("7 days after", "后 7 天"), t("Change", "变化"), t("Window", "归因可靠性")]}
          rows={impact.map((r) => [
            r.version,
            r.date,
            fmt(r.before),
            fmt(r.after),
            r.delta_pct === null ? "—" : `${r.delta_pct >= 0 ? "+" : ""}${r.delta_pct}%`,
            r.overlapped ? t("Overlapping", "窗口重叠，仅参考") : t("Independent", "窗口独立"),
          ])}
        />
        {impact.length === 0 && (
          <p className="empty">{t("No release has two complete seven-day windows yet.", "还没有前后 7 天都有完整数据的版本")}</p>
        )}
        {impact.length > 0 && impact.every((r) => r.overlapped) && (
          <p className="hint" style={{ marginTop: 12, marginBottom: 0 }}>
            {t("Every window overlaps another release. Changes may reflect multiple updates.", "当前版本的观察窗口均有重叠，变化可能同时受到相邻版本影响。")}
          </p>
        )}
      </Card>

      <Card title={t("Monthly downloads", "每月下载")} hint={t("Daily reports aggregated by complete month.", "长期走势。数据来自日报告聚合，只统计完整月份。")}>
        <AreaChart
          points={(d.monthly_downloads ?? [])
            .filter((m) => m.value !== null)
            .map((m) => ({
              x: m.month.slice(2),
              y: m.value as number,
              label: m.month,
              estimated: m.estimated,
            }))}
        />
      </Card>
    </>
  );
}
