import { Link } from "react-router-dom";
import { AreaChart } from "../components/charts";
import { Card, DataTable, KpiRow, SourceBanner } from "../components/ui";
import { fmt, useBoardLinkPrefix, useMetrics } from "../data";
import { t } from "../i18n";

const DAY = 86_400_000;

export default function Trends() {
  const d = useMetrics();
  const prefix = useBoardLinkPrefix();
  const daily = d.daily_downloads ?? [];
  const weekly = d.weekly_downloads ?? [];
  const ma = d.moving_average_7d ?? [];
  const periods = d.period_compare ?? [];
  const impact = d.release_impact ?? [];

  const first = Date.parse(daily[0]?.date ?? "");
  const last = Date.parse(daily.at(-1)?.date ?? "");
  const days = daily.length ? Math.min(120, Math.round((last - first) / DAY) + 1) : 0;
  const dates = Array.from({ length: days }, (_, i) =>
    new Date(last - (days - 1 - i) * DAY).toISOString().slice(0, 10));
  const byDate = new Map(daily.map(row => [row.date, row]));
  const averageByDate = new Map(ma.map(row => [row.date, row.value]));
  const points = (series: ReadonlyMap<string, number | null>) =>
    dates.map(date => ({ x: date.slice(5), label: date, y: series.get(date) ?? null }));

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
        hint={t("The seven-day average uses consecutive calendar days. Missing reports leave a gap.", "7 日移动平均按连续自然日计算。缺报日期留空。")}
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
          points={points(new Map(daily.map(row => [row.date, row.value])))}
          height={240}
          overlay={{
            label: t("7-day average", "7 日移动平均"),
            points: points(averageByDate),
          }}
        />
        <DataTable
          columns={[t("Date", "日期"), t("First downloads", "首次下载"),
            t("Redownloads", "重新下载"), t("Updates", "更新"), t("Other product types", "其他产品类型")]}
          rows={dates.slice().reverse().map(date => {
            const row = byDate.get(date);
            const other = Object.entries(row?.unknown_by_type ?? {}).map(([code, count]) =>
              `${code || t("No code", "无代码")} × ${fmt(count)}`);
            return [date, fmt(row?.value), fmt(row?.redownloads), fmt(row?.updates), other.join(" · ") || "—"];
          })}
        />
      </Card>

      <Card
        title={t("Release comparison", "发版效果")}
        hint={t("Compares seven days on either side of the confirmed rollout date or platform estimate. Nearby releases can affect both windows.",
          "按已确认的放量日或平台估计日期比较前后各 7 天的下载量。相邻版本可能影响观察窗口。")}
      >
        <Link className="review-link" to={`${prefix}/releases?app=${encodeURIComponent(d.app.key ?? "")}&source=ios`}>{t("View conversion, updates and reviews by release →", "按版本查看转化、更新和评论 →")}</Link>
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
