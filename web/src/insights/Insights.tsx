import { Link } from "react-router-dom";
import { fmt } from "../data";
import { t } from "../i18n";
import type { Portfolio } from "../portfolio/types";
import type { Metrics } from "../types";
import { dailyChange, portfolioChange } from "./rules";
import "./insights.css";

const metrics = [
  {
    key: "downloads", feed: "downloads_daily", late: "每日下载（销售报告）",
    name: t("iOS downloads", "iOS 下载"), path: "/trends",
    action: t("Check daily downloads", "核对每日下载"),
  },
  {
    key: "installs", feed: "installs_daily", late: "装机 / 活跃设备",
    name: t("Play installs", "Play 安装"), path: "/play-installs",
    action: t("Compare installs and uninstalls", "对照安装和卸载"),
  },
] as const;

interface Insight {
  title: string;
  detail: string;
  action: string;
  href: string;
}

const signed = (value: number) => (value > 0 ? "+" : "") + fmt(value);

function Insights({ rows, days, compact = false }: { rows: Insight[]; days: number; compact?: boolean }) {
  if (!rows.length) return null;
  return (
    <section className={`card insights${compact ? " insight-compact" : ""}`}>
      <div className="panel-heading">
        <h2>{t("Acquisition insights", "获客洞察")}</h2>
        <span>{compact
          ? t(`${days}D vs. prior`, `近 ${days} 天对比上期`)
          : t(`${days} days vs. previous ${days}`, `近 ${days} 天对比前 ${days} 天`)}</span>
      </div>
      {rows.map(row => (
        <div className="insight-row" key={row.title}>
          <div><strong>{row.title}</strong><p>{row.detail}</p></div>
          <Link to={row.href}>{row.action} →</Link>
        </div>
      ))}
    </section>
  );
}

export function AppInsights({ data, days, query, compact = false }: {
  data: Metrics;
  days: number;
  query: string;
  compact?: boolean;
}) {
  const rows: Insight[] = [];
  const steady: string[] = [];
  for (const metric of metrics) {
    const ios = metric.key === "downloads";
    if (!(ios ? data.app.apple_id : data.app.play_package)) continue;
    const series = ios ? data.daily_downloads ?? [] :
      (data.play_installs_daily ?? []).map(row => ({ date: row.date, value: row.installs }));
    const result = dailyChange(series, days);
    const delayed = data.summary.late.includes(metric.late);
    if (!result || delayed || result.covered < days || result.priorCovered < days) {
      const current = result?.covered ?? 0;
      const prior = result?.priorCovered ?? 0;
      const through = result ? t(`Through ${result.end} · `, `截至 ${result.end} · `) : "";
      rows.push({
        title: metric.name + " · " + (delayed ? t("Report delayed", "报告延迟") : t("Incomplete history", "数据未齐")),
        detail: through + t(`Current ${current}/${days} days, previous ${prior}/${days}. Comparison paused.`,
          `本期 ${current}/${days} 天，上期 ${prior}/${days} 天，暂缓比较。`),
        action: t("Check report dates", "核对报告日期"),
        href: `/health?${query}`,
      });
      continue;
    }
    const { change, end, reference } = result;
    if (!change) {
      steady.push(metric.name);
      continue;
    }
    const { lead, aligned, net } = change;
    const direction = net > 0 ? t("Higher", "增加") : t("Lower", "减少");
    rows.push({
      title: `${metric.name} ${signed(net)} · ${t(`through ${end}`, `截至 ${end}`)}`,
      detail: t(`${direction} on ${aligned} of ${days} days. Largest ${net > 0 ? "gain" : "drop"} on ${lead.key}: ${fmt(lead.current)} vs. ${fmt(lead.previous)} on ${reference}.`,
        `${days} 天中有 ${aligned} 天${direction}，${lead.key} ${direction}最多（${fmt(lead.current)}，对比 ${reference} 的 ${fmt(lead.previous)}）。`),
      action: metric.action,
      href: `${metric.path}?${query}`,
    });
  }
  if (!rows.length && steady.length) {
    if (compact) {
      return (
        <section className="card insights insight-compact is-quiet">
          <div className="panel-heading">
            <h2>{t("Acquisition insights", "获客洞察")}</h2>
            <span className="insight-status">{t("Steady", "平稳")}</span>
          </div>
          <p className="insight-quiet-copy">
            <strong>{steady.join(" / ")}</strong> · {t(
              `Both ${days}-day periods complete. No change reached both 20% and 10 events.`,
              `两期各 ${days} 天数据完整，变化未同时达到 20% 和 10 次。`)}
          </p>
        </section>
      );
    }
    return (
      <p className="insight-quiet">
        <strong>{t("Acquisition insights", "获客洞察")}</strong> · {steady.join(" / ")} · {t(
          `Both ${days}-day periods complete. No change reached both 20% and 10 events.`,
          `两期各 ${days} 天数据完整，变化未同时达到 20% 和 10 次。`)}
      </p>
    );
  }
  return <Insights rows={rows} days={days} compact={compact} />;
}

export function PortfolioInsights({ data }: { data: Portfolio }) {
  const rows: Insight[] = [];
  for (const metric of metrics) {
    const delayed = new Set(data.apps.filter(app =>
      app.feeds.some(feed => feed.key === metric.feed && feed.late)).map(app => app.key));
    const change = portfolioChange(data.ranking[metric.key], delayed);
    if (!change) continue;
    const { lead, net, rest, compared, total, end } = change;
    const app = data.apps.find(item => item.key === lead.key);
    if (!app) continue;
    const ownWeek = app.weeks[metric.key]?.end === end;
    const query = new URLSearchParams({ app: app.key });
    if (ownWeek) query.set("days", "7");
    const contribution = signed(lead.current - lead.previous);
    rows.push({
      title: `${metric.name} ${signed(net)} · ${t(`week ending ${end}`, `截至 ${end} 的一周`)}`,
      detail: t(`${compared}/${total} apps comparable. ${app.name} ${contribution}, the rest ${signed(rest)}.`,
        `${compared}/${total} 款应用可比。${app.name} ${contribution}，其余可比应用合计 ${signed(rest)}。`),
      action: ownWeek ? t(`Inspect ${app.name}`, `查看 ${app.name} 洞察`) : metric.action,
      href: `${ownWeek ? "/overview" : metric.path}?${query}`,
    });
  }
  return <Insights rows={rows} days={7} />;
}
