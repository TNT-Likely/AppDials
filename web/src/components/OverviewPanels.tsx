import { t, displayText } from "../i18n";
import { Fragment, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { fmt, round } from "../data";
import type { Metrics, NamedValue } from "../types";
import { Sparkline } from "./charts";
import { aggregate, changePercent, ComparisonChart, Delta, shortDate, type Sample } from "./ComparisonChart";
import { Icon } from "./Icon";
import { InfoTip } from "./ui";

interface Metric {
  label: string;
  chart: string;
  source: string;
  style: "dots" | "blue" | "bars" | "ink";
  rows: Sample[];
  average?: boolean;
}

function metricWindows(metrics: Metric[], days: number) {
  return metrics.flatMap(metric => {
    const valid = metric.rows.filter(row => row.value != null);
    const series = new Map(valid.map(row => [row.date, row.value]));
    const end = valid.at(-1)?.date;
    if (!end) return [];
    // 对齐自然日，缺报保留为空。平台数据各有延迟，分别取各自可用的末日。
    const last = Date.parse(end);
    const rows = Array.from({ length: days * 2 }, (_, i) => {
      const date = new Date(last - (days * 2 - 1 - i) * 86400000).toISOString().slice(0, 10);
      return { date, value: series.get(date) ?? null };
    });
    const current = rows.slice(days), previous = rows.slice(0, days);
    return [{
      ...metric, end, current, previous,
      total: aggregate(current, metric.average), prior: aggregate(previous, metric.average),
      covered: current.filter(row => row.value != null).length,
      previousCovered: previous.filter(row => row.value != null).length,
    }];
  });
}

function MiniTrend({ metric }: { metric: ReturnType<typeof metricWindows>[number] }) {
  const count = Math.min(12, metric.current.length);
  const offset = (i: number) => Math.floor(i * metric.current.length / count);
  const values = Array.from({ length: count }, (_, i) =>
    aggregate(metric.current.slice(offset(i), offset(i + 1)), true));
  const valid = values.filter(v => v !== null);
  if (valid.length < 2) return null;
  if (metric.style === "blue" || metric.style === "ink") {
    return <Sparkline values={values} color={metric.style === "ink" ? "var(--ink)" : "var(--series-1)"} />;
  }
  const low = Math.min(...valid), high = Math.max(...valid);
  return (
    <div className={`mini-bars ${metric.style}`} aria-hidden="true">
      {values.map((value, i) => {
        if (value == null) return <i key={i} style={{ opacity: 0 }} />;
        const ratio = (value - low) / (high - low || 1);
        const height = metric.style === "dots" ? (2 + Math.round(4 * ratio)) * 5 : 5 + 25 * ratio;
        return <i key={i} style={{ height, opacity: ratio === 1 ? 1 : .23 + .37 * ratio }} />;
      })}
    </div>
  );
}

function sourceLabel(name: string) {
  switch (name.toLowerCase()) {
    case "app store search": return t("Search", "商店搜索");
    case "app store browse": return t("Browse", "商店浏览");
    case "app referrer": return t("App referral", "App 引荐");
    case "web referrer": return t("Web referral", "网页引荐");
    default: return t(displayText(name), name.replace("App Store ", "商店").replace("引荐来源", "引荐"));
  }
}

function SourcePanel({ rows, downloads }: { rows: NamedValue[]; downloads: boolean }) {
  const [selected, setSelected] = useState(0);
  const [hovered, setHovered] = useState<number | null>(null);
  const total = rows.reduce((sum, row) => sum + row.value, 0);
  const active = hovered ?? selected;
  const colors = ["var(--series-1)", "var(--ink)", "var(--series-2)", "var(--axis)"];
  const description = downloads
    ? t("All download events in the available App Store reports, including updates.", "已采集的 App Store 下载事件（含更新）。")
    : t("Average daily unique devices by source, from the baseline snapshot.", "按来源统计的日均去重设备数（基线快照）。");
  let offset = 0;
  return (
    <section className="card source-panel">
      <div className="panel-heading">
        <h2>
          {downloads ? t("iOS sources", "iOS 下载来源") : t("iOS discovery", "iOS 产品页来源")}{" "}
          <InfoTip text={description} />
        </h2>
        <span>{downloads ? t("Download events", "下载事件") : t("Daily devices", "日均设备 · 基线")}</span>
      </div>
      <div className="source-distribution">
        <div className="ring">
          <svg viewBox="0 0 100 100" role="img" aria-label={t("Traffic share", "来源占比")} onPointerLeave={() => setHovered(null)}>
            {rows.map((row, i) => {
              const start = offset;
              const length = row.value / total * 100;
              offset += length;
              const gap = rows.length === 1 ? 0 : Math.min(5, length * .85);
              return <circle key={row.name} cx="50" cy="50" r="43" pathLength="100" fill="none"
                stroke={colors[i]} strokeWidth={i === active ? 11 : 9.5} strokeLinecap="round"
                strokeDasharray={`${length - gap} 100`} strokeDashoffset={-start - gap / 2}
                transform="rotate(-90 50 50)" onPointerEnter={() => setHovered(i)} onClick={() => setSelected(i)} />;
            })}
          </svg>
          <div>
            <strong>{(rows[active].value / total * 100).toFixed(1)}%</strong>
            <span>{sourceLabel(rows[active].name)}</span>
          </div>
        </div>
        <div className="source-list">
          {rows.map((row, i) => (
            <button key={row.name} aria-pressed={selected === i} title={displayText(row.name)}
              onClick={() => setSelected(i)} onPointerEnter={() => setHovered(i)} onPointerLeave={() => setHovered(null)}
              onFocus={() => setHovered(i)} onBlur={() => setHovered(null)}>
              <i style={{ background: colors[i] }} />
              <span>{sourceLabel(row.name)}</span><span>{fmt(row.value)}</span>
              <b>{Math.round(row.value / total * 100)}%</b>
            </button>
          ))}
        </div>
      </div>
    </section>
  );
}

function VersionPanel({ releases, query }: { releases: Metrics["recent_releases"]; query: string }) {
  const ios = releases.some(row => row.source === "ios");
  const items = releases.filter(row => row.source === (ios ? "ios" : "play"));
  const max = Math.max(1, ...items.map(row => row.after.count ?? 0));
  return (
    <section className="card version-panel">
      <div className="panel-heading">
        <h2>{t("Releases", "版本复盘")}</h2>
        <Link className="icon-btn" to={`/releases?${query}`} aria-label={t("Review releases", "查看版本复盘")}><Icon name="open" size={15} /></Link>
      </div>
      <div className="version-list">
        {items.map(row => {
          const count = row.after.count;
          const change = changePercent(count, row.before.count);
          const color = change !== null && change < 0 ? "var(--series-2)" : count === max ? "var(--series-1)" : "var(--ink)";
          return (
            <Link key={row.version + row.date}
              title={t(`${row.date} · ${fmt(row.before.count)} in the previous week · ${row.after.coverage}/7 days after`, `${row.date} · 前 7 天 ${fmt(row.before.count)} 次 · 后 7 天覆盖 ${row.after.coverage}/7 天`)}
              to={`/releases?${query}&source=${row.source}&version=${encodeURIComponent(row.version)}`}>
              <span>{row.version}</span>
              <span className="version-track"><i style={{ backgroundColor: color, width: `${(count ?? 0) / max * 100}%` }} /></span>
              <b>{fmt(count)}</b>
              <Delta value={change} />
            </Link>
          );
        })}
      </div>
      <span>{ios ? t("iOS downloads", "iOS 首次下载 · 版本创建") : t("Play installs", "Play 安装 · 首次观测")}{t(" · 7 days before vs. after", "后 7 天与前 7 天对比")}</span>
    </section>
  );
}

function QuickLinks({ query, hasMultipleApps, standalone = false }: {
  query: string;
  hasMultipleApps: boolean;
  standalone?: boolean;
}) {
  return (
    <div className={`overview-quicklinks${standalone ? " standalone" : ""}`}>
      <Link to={`/reports?${query}`}>{t("Weekly report →", "查看周报 →")}</Link>
      {hasMultipleApps && <Link to="/portfolio">{t("All apps →", "全部应用 →")}</Link>}
    </div>
  );
}

export function OverviewPanels({
  data,
  days,
  query,
  insights,
  lowRatings,
  hasMultipleApps = false,
}: {
  data: Metrics;
  days: number;
  query: string;
  insights?: ReactNode;
  lowRatings?: ReactNode;
  hasMultipleApps?: boolean;
}) {
  const [selected, setSelected] = useState(0);
  const daily = data.daily_downloads ?? [];
  const installs = data.play_installs_daily ?? [];
  const metrics: Metric[] = [];
  if (data.app.apple_id) {
    metrics.push(
      { label: t("iOS downloads", "iOS 首次下载"), chart: t("Download", "首次下载"), source: "App Store", style: "dots", rows: daily },
      { label: t("iOS sessions", "iOS 会话"), chart: t("Session", "会话数"), source: t("App Store · Opt-in devices", "App Store · 参与分析的设备"), style: "blue",
        rows: (data.sessions_daily ?? []).map(row => ({ date: row.date, value: row.sessions })) },
    );
  }
  if (data.app.play_package) {
    metrics.push(
      { label: t("Play installs", "Play 安装"), chart: t("Install", "安装量"), source: "Google Play", style: "bars",
        rows: installs.map(row => ({ date: row.date, value: row.installs })) },
      { label: t("Play daily active", "Play 日均活跃"), chart: t("Active device", "活跃设备"), source: "Google Play", style: "ink", average: true,
        rows: installs.map(row => ({ date: row.date, value: row.active_devices })) },
    );
  }
  const periods = metricWindows(metrics, days);
  const active = periods[selected] ?? periods[0];

  const baseline = (data.sources ?? []).filter(row => row.value > 0);
  const sources = baseline.length ? [...baseline] : (data.download_dimensions?.source ?? []).filter(row => row.value > 0);
  sources.sort((a, b) => b.value - a.value);
  if (sources.length > 4) {
    const rest = sources.splice(3);
    sources.push({ name: t("Other", "其他"), value: rest.reduce((sum, row) => sum + row.value, 0) });
  }
  const channels = [
    { platform: "iOS", label: "累计首次下载", name: "App Store", path: "/trends" },
    { platform: "Android", label: "安装量", name: "Google Play", path: "/play" },
    { platform: "GitHub", label: "Release 下载", name: "GitHub", path: "/community" },
  ].flatMap(channel => {
    const tile = data.kpi?.find(k => k.platform === channel.platform && k.label === channel.label);
    return tile?.value != null ? [{ ...channel, value: tile.value, note: tile.note }] : [];
  });

  const channelsCard = channels.length > 0 ? (
    <section className="card channels" key="channels">
      <div className="panel-heading"><h2>{t("Channels", "渠道快照")}</h2><span>{t("All time", "累计")}</span></div>
      <div className="channel-list">
        {channels.map(channel => (
          <Link to={`${channel.path}?${query}`} key={channel.name} title={channel.note && displayText(channel.note)}>
            <span>{channel.name}<small>{displayText(channel.label.replace("累计", ""))}</small></span>
            <strong>{typeof channel.value === "number" ? fmt(channel.value) : channel.value}</strong>
          </Link>
        ))}
      </div>
      <QuickLinks query={query} hasMultipleApps={hasMultipleApps} />
    </section>
  ) : (
    <section className="card" key="quicklinks">
      <QuickLinks query={query} hasMultipleApps={hasMultipleApps} standalone />
    </section>
  );

  const secondaryCards: ReactNode[] = [];
  if (sources.length > 0 && data.app.apple_id) {
    secondaryCards.push(<SourcePanel key="sources" rows={sources} downloads={!baseline.length} />);
  }
  if (data.recent_releases?.length) {
    secondaryCards.push(<VersionPanel key="versions" releases={data.recent_releases} query={query} />);
  }
  if (lowRatings) {
    secondaryCards.push(<Fragment key="low-ratings">{lowRatings}</Fragment>);
  }
  if (!active) {
    if (insights) secondaryCards.unshift(<Fragment key="insights">{insights}</Fragment>);
    secondaryCards.unshift(channelsCard);
  }

  const mean = active ? aggregate(active.current, true) : null;
  const unit = active?.average ? t(" devices", "台") : t("", "次");
  const note = active ? [
    active.source,
    mean === null ? t(`Coverage ${active.covered}/${days} days`, `已覆盖 ${active.covered}/${days} 天`) : t(`Daily average ${fmt(round(mean))}`, `日均 ${fmt(round(mean))} ${unit}`),
    active.previousCovered < days && t(`Previous ${active.previousCovered}/${days} days`, `上期 ${active.previousCovered}/${days} 天`),
  ].filter(Boolean).join(" · ") : "";

  return (
    <div className="overview-panels">
      {active && (
        <>
          <section className="metric-strip" aria-label={t("Select a metric", "切换趋势指标")}>
            {periods.map((metric, index) => (
              <button key={metric.label} className="metric-card" aria-pressed={metric === active}
                onClick={() => setSelected(index)}
                title={t(`${metric.source} · ${metric.current[0].date} to ${metric.end} · Previous ${fmt(round(metric.prior))}`, `${metric.source} · ${metric.current[0].date} 至 ${metric.end} · 上期 ${fmt(round(metric.prior))}`)}>
                <span className="metric-label">{metric.label}<small> · {shortDate(metric.end)}</small></span>
                <strong className={fmt(round(metric.total, 0)).length > 7 ? "long-count" : ""}>{fmt(round(metric.total, 0))}</strong>
                {metric.total === null
                  ? <span className="coverage-note">{metric.covered}/{days} {t("d", "天")}</span>
                  : <Delta value={changePercent(metric.total, metric.prior)} />}
                <MiniTrend metric={metric} />
              </button>
            ))}
          </section>
          <div className="w-grid">
            <div className="span-8 w-stack">
              <ComparisonChart key={active.label + days} title={active.chart + t(" trend", "趋势")} unit={unit}
                current={active.current} previous={active.previous} average={active.average} note={note}
                groupSize={days === 90 ? 10 : days === 30 ? 3 : 1} />
            </div>
            <div className="span-4 w-stack">
              {insights}
              {channelsCard}
            </div>
          </div>
        </>
      )}
      {secondaryCards.length === 1 && secondaryCards[0]}
      {secondaryCards.length === 2 && <div className="grid2">{secondaryCards}</div>}
      {secondaryCards.length >= 3 && <div className="grid3">{secondaryCards}</div>}
    </div>
  );
}
