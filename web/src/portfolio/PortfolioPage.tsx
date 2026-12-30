/** 全部应用：今天各应用要处理的事，以及每个应用各自最新的一组数字。 */
import { demo } from "../demo/mode";
import { PortfolioInsights } from "../insights/Insights";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { get } from "../api";
import { Delta, shortDate } from "../components/ComparisonChart";
import { FeedbackList } from "../components/FeedbackList";
import { Icon } from "../components/Icon";
import { Skeleton, StaleOverlay, TableSkeleton } from "../components/Loading";
import { Select } from "../components/controls";
import { InfoTip } from "../components/ui";
import { fmt } from "../data";
import { displayText, isEnglish, locale, t } from "../i18n";
import type {
  Digest, Exclusion, Portfolio, PortfolioApp, PortfolioCommercial, PortfolioTotals,
  RankMetric, RankRow, Ranking, ReviewItem, Signal, Source,
} from "./types";
import "./portfolio.css";

/** 超过这个行数就先收起，只让今天最要紧的几件先被看到。 */
const DIGEST_LIMIT = 6;

/** types.ts 里 ReviewItem 的 source 比 FeedbackList 收的宽（含 github）；低分评论只来自两家商店。 */
type StoreReview = ReviewItem & { source: "ios" | "play" };
const storeReviews = (items: ReviewItem[]): StoreReview[] =>
  items.filter((item): item is StoreReview => item.source !== "github");

const appLink = (path: string, key: string) => `${path}?app=${encodeURIComponent(key)}`;
const two = (n: number) => String(n).padStart(2, "0");
/** 后端时间都带时区，按浏览器本地时间显示。 */
const clock = (date: Date) => `${two(date.getHours())}:${two(date.getMinutes())}`;
const localDate = (date: Date) => `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`;
/** 浏览器本地日历日，用来分辨「今天」和「明天」。 */
const dayNumber = (date: Date) => Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / 86400000;
/** 英文有单复数（1 alert / 2 alerts），中文的量词由调用方给出。 */
const plural = (n: number, noun: string) => `${n} ${noun}${n === 1 ? "" : "s"}`;
const count = (n: number, noun: string, zh: string) => t(plural(n, noun), `${n} ${zh}`);
/** 拼类名；没有就返回 undefined，免得渲染出空的 class。 */
const cls = (...names: (string | false | undefined)[]) => names.filter(Boolean).join(" ") || undefined;

const fmtUsd = (value: number) => {
  const sign = value < 0 ? "-" : "";
  return `${sign}$${Math.abs(value).toLocaleString(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
};
const fmtCurrencyAmount = (value: number) =>
  value.toLocaleString(locale, { maximumFractionDigits: 2 });
const fmtCompact = (value: number) => {
  const abs = Math.abs(value);
  if (abs >= 1_000_000) return `${Number((value / 1_000_000).toFixed(1))}M`;
  if (abs >= 1_000) return `${Number((value / 1_000).toFixed(1))}k`;
  return value.toLocaleString(locale);
};

function hasCommercialData(commercial?: PortfolioCommercial): boolean {
  if (!commercial) return false;
  return (
    commercial.ios_proceeds_30d_usd !== null
    || commercial.play_proceeds_30d_usd !== null
    || Object.keys(commercial.play_currencies_30d ?? {}).length > 0
    || commercial.ios_active_subs !== null
    || commercial.play_active_subs !== null
    || commercial.ios_wau !== null
    || commercial.ios_mau !== null
    || commercial.github_views_14d !== null
  );
}

const SOURCE_LABEL: Record<Source, string> = { ios: "iOS", play: "Play", github: "GitHub" };
const ABSENT: Record<Source, string> = {
  ios: t("Not on the App Store", "未上架 App Store"),
  play: t("Not on Google Play", "未上架 Google Play"),
  github: t("No repository", "未绑定仓库"),
};
/** 数据截至一行一个平台。数据线里的 Android 就是 Play。 */
const PLATFORMS = (["ios", "play", "github"] as const).map(source => ({
  source, label: SOURCE_LABEL[source], platform: { ios: "iOS", play: "Android", github: "GitHub" }[source],
}));
function sentence(signal: Signal, name = signal.app_name) {
  let text = isEnglish ? signal.text_en : signal.text_zh;
  // The same text goes into plain-text notifications. These labels are already on the chips.
  const prefix = name && `${name} · `;
  if (prefix && text.startsWith(prefix)) text = text.slice(prefix.length);
  if (signal.category === "review") text = text.replace(/^(App Store|Google Play) · /, "");
  return text;
}

// ── 标题右侧的状态 ──────────────────────────────────────────────────────

function nextBrief(next: string | null, now: Date) {
  if (!next) return null;
  const at = new Date(next);
  if (isNaN(at.getTime())) return null;
  // 已过发送时间、还在等下一次调度检查时，服务端把「下一次」写成此刻，秒数不为零。
  if (at.getSeconds() !== 0 || at <= now) return t("Daily brief · due now", "每日简报 · 等待发送");
  const time = clock(at);
  const ahead = dayNumber(at) - dayNumber(now);
  if (ahead <= 0) return t(`Daily brief · next ${time}`, `每日简报 · 下次 ${time}`);
  if (ahead === 1) return t(`Daily brief · next tomorrow ${time}`, `每日简报 · 明天 ${time}`);
  const date = shortDate(localDate(at));
  return t(`Daily brief · next ${date} ${time}`, `每日简报 · 下次 ${date} ${time}`);
}

/** 安静的一行：数据更新时间，加上每日简报的安排。外壳把它放在页面标题的右侧。 */
export function PortfolioStatus({ data }: { data: Portfolio | null }) {
  if (!data) return null;
  const generated = new Date(data.generated_at);
  const { brief } = data;
  const settings = "/admin/subscriptions?section=brief";
  const parts: ReactNode[] = [];
  if (!isNaN(generated.getTime())) {
    parts.push(<time key="updated" dateTime={data.generated_at}>
      {t(`Updated ${clock(generated)}`, `更新于 ${clock(generated)}`)}
    </time>);
  }
  if (brief.enabled) {
    const next = nextBrief(brief.next_run, isNaN(generated.getTime()) ? new Date() : generated);
    if (next) parts.push(<Link key="next" to={settings}>{next}</Link>);
  }
  const last = brief.last;
  if (last && last.date === data.today && (last.status === "sent" || last.status === "failed")) {
    const time = clock(new Date(last.time));
    parts.push(
      <Link key="last" to={settings} className={last.status === "failed" ? "failed" : undefined}>
        {last.status === "sent"
          ? t(`Brief sent ${time} · ${plural(last.count, "item")}`, `简报已发送 ${time} · ${last.count} 条`)
          : t(`Brief failed ${time}`, `简报发送失败 ${time}`)}
      </Link>,
    );
  }
  if (!demo && !brief.enabled) {
    parts.push(<Link key="setup" className="setup" to={settings}>{t("Set up daily brief →", "设置每日简报 →")}</Link>);
  }
  return <span className="title-status">{parts}</span>;
}

// ── 今日简报 ───────────────────────────────────────────────────────────

function DigestRow({ item, apps }: { item: Signal; apps: Map<string, PortfolioApp> }) {
  const evidence = t("View evidence", "查看依据");
  const name = (key: string) => apps.get(key)?.name ?? key;
  const shown = item.apps.slice(0, 2);
  const rest = item.apps.slice(2);
  // 几条数据线一起延迟合并成一行；几个采集器因同一个连接失败也合并成一行。
  const parts = item.category === "delay" ? "report" : "collector";
  const reviews = item.items ? storeReviews(item.items) : [];
  return (
    <li className={`digest-row level-${item.level}`}>
      <i className="g-dot" role="img" aria-label={item.level === "alert" ? t("Alert", "提醒") : t("Notice", "提示")} />
      <div className="digest-body">
        <p className="digest-text">
          {shown.map(key => (
            <Link className="app-chip" key={key} to={appLink("/overview", key)}>{name(key)}</Link>
          ))}
          {rest.length > 0 && (
            <span className="app-chip more" title={rest.map(name).join(isEnglish ? ", " : "、")}>+{rest.length}</span>
          )}
          {item.source && <span className={`src-chip ${item.source}`}>{SOURCE_LABEL[item.source]}</span>}
          <span className="sentence">{sentence(item, item.apps.length === 1 ? name(item.apps[0]) : undefined)}</span>
        </p>
        {item.children && (
          <details className="digest-detail">
            <summary>{t(`Show ${plural(item.children.length, parts)}`, `查看 ${item.children.length} 项`)}</summary>
            <ul className="digest-children">
              {item.children.map(child => (
                <li key={child.key}>
                  <span className="sentence">{sentence(child)}</span>
                  <Link className="icon-btn" to={child.href} aria-label={evidence} title={evidence}>
                    <Icon name="open" size={14} />
                  </Link>
                </li>
              ))}
            </ul>
          </details>
        )}
        {reviews.length > 0 && (
          <details className="digest-detail">
            <summary>{t(`Show ${plural(reviews.length, "review")}`, `查看 ${reviews.length} 条评论`)}</summary>
            <FeedbackList items={reviews} />
            <Link className="inbox-link" to={`/inbox?${new URLSearchParams({
              app: item.apps[0], source: reviews[0].source, state: "all", days: "7", rating: "low",
            })}`}>{t("Open in inbox", "在收件箱中处理")} →</Link>
          </details>
        )}
      </div>
      <Link className="icon-btn" to={item.href} aria-label={evidence} title={evidence}>
        <Icon name="open" size={15} />
      </Link>
    </li>
  );
}

function DigestCard({ digest, apps, appCount, generatedAt }: {
  digest: Digest; apps: Map<string, PortfolioApp>; appCount: number; generatedAt: string;
}) {
  const [expanded, setExpanded] = useState(false);
  const rows = digest.groups.flatMap(group => group.items.map(item => ({ group, item })));
  const shown = expanded ? rows : rows.slice(0, DIGEST_LIMIT);
  const hidden = rows.length - shown.length;
  const checked = new Date(generatedAt);
  return (
    <section className="card digest span-5">
      <div className="panel-heading">
        <h2>{t("Today's brief", "今日简报")}</h2>
        {digest.total > 0 && (
          <span className="digest-counts">
            <span className="alert-count">{count(digest.alert_count, "alert", "条提醒")}</span>
            <span className="notice-count">{count(digest.notice_count, "notice", "条提示")}</span>
          </span>
        )}
      </div>
      {digest.total === 0 ? (
        <p className="empty digest-empty">
          {t(`Nothing needs attention across ${plural(appCount, "app")}.`,
            `${appCount} 款应用今天没有需要处理的提醒。`)}
          {!isNaN(checked.getTime()) && " " + t(`Checked ${clock(checked)}`, `检查于 ${clock(checked)}`)}
        </p>
      ) : (
        <>
          {digest.groups.map(group => {
            const items = shown.filter(row => row.group === group);
            if (!items.length) return null;
            return (
              <section className="digest-group" key={group.category}>
                <h3 className="digest-label">
                  {isEnglish ? group.label_en : group.label_zh}
                  <span className="count">{group.items.length}</span>
                </h3>
                <ul className="digest-list">
                  {items.map(({ item }) => <DigestRow key={item.key} item={item} apps={apps} />)}
                </ul>
              </section>
            );
          })}
          {hidden > 0 && (
            <button className="digest-more" onClick={() => setExpanded(true)}>
              {t(`Show ${hidden} more`, `再显示 ${hidden} 条`)}
            </button>
          )}
        </>
      )}
    </section>
  );
}

// ── 商业与流量汇总条 ───────────────────────────────────────────────────

function CommercialSummaryStrip({ totals, apps }: { totals?: PortfolioTotals; apps: PortfolioApp[] }) {
  if (!totals) return null;
  const hasProceeds = totals.combined_proceeds_30d_usd !== null;
  const hasSubs = totals.active_subs !== null;
  const hasViews = totals.github_views_14d !== null;
  if (!hasProceeds && !hasSubs && !hasViews) return null;

  const cloneVals = apps
    .map(app => app.commercial?.github_clones_14d)
    .filter((v): v is number => typeof v === "number" && Number.isFinite(v));
  const totalClones = cloneVals.length ? cloneVals.reduce((sum, v) => sum + v, 0) : null;

  const proceedsBreakdown = (() => {
    const ios = totals.ios_proceeds_30d_usd;
    const play = totals.play_proceeds_30d_usd;
    if (ios !== null && play !== null) return `iOS ${fmtUsd(ios)} · Play ${fmtUsd(play)}`;
    if (ios !== null) return `iOS ${fmtUsd(ios)}`;
    if (play !== null) return `Play ${fmtUsd(play)}`;
    return null;
  })();

  return (
    <div className="stat-row" aria-label={t("Portfolio commercial summary", "全部应用商业与流量汇总")}>
      {hasProceeds && (
        <section className="card">
          <span>{t("30d Combined Proceeds (USD)", "近 30 天双端收益 (USD)")}</span>
          <div><strong>{fmtUsd(totals.combined_proceeds_30d_usd!)}</strong></div>
          {proceedsBreakdown && <small>{proceedsBreakdown}</small>}
        </section>
      )}
      {hasSubs && (
        <section className="card">
          <span>{t("Active Paid Subscribers", "在订付费订阅")}</span>
          <div><strong>{fmt(totals.active_subs)}</strong></div>
          <small>
            {totals.free_trials !== null && totals.free_trials > 0
              ? t(`+${fmt(totals.free_trials)} trials`, `+${fmt(totals.free_trials)} 试用中`)
              : t("Latest paid snapshot", "最新在订快照")}
          </small>
        </section>
      )}
      {hasViews && (
        <section className="card">
          <span>{t("GitHub Views (14d)", "GitHub 近 14 天访问")}</span>
          <div><strong>{fmt(totals.github_views_14d)}</strong></div>
          <small>
            {totalClones !== null && totalClones > 0
              ? t(`${fmt(totalClones)} clones (14d)`, `${fmt(totalClones)} 次克隆（近 14 天）`)
              : t("Across linked repositories", "已关联仓库近 14 天合计")}
          </small>
        </section>
      )}
    </div>
  );
}

// ── 全部应用 ───────────────────────────────────────────────────────────

type Column = "app" | "downloads" | "ios_rating" | "installs" | "play_rating" | "stars" | "commercial" | "reviews" | "data";
/** order：按提醒数；window：要有一周所有参与的应用都报齐才能比；snapshot：直接比最新值。 */
type SortKind = "order" | "window" | "snapshot";
interface Sort { metric: RankMetric; kind: SortKind; label: string; column: Column }

const SORTS: Sort[] = [
  { metric: "attention", kind: "order", label: t("Attention", "提醒"), column: "app" },
  { metric: "downloads", kind: "window", label: t("iOS downloads", "iOS 下载"), column: "downloads" },
  { metric: "installs", kind: "window", label: t("Play installs", "Play 安装"), column: "installs" },
  { metric: "ios_rating", kind: "snapshot", label: t("iOS rating", "iOS 评分"), column: "ios_rating" },
  { metric: "play_rating", kind: "snapshot", label: t("Play rating", "Play 评分"), column: "play_rating" },
  { metric: "stars", kind: "snapshot", label: t("Stars", "Star"), column: "stars" },
];

const COLUMNS: { key: Column; label: string }[] = [
  { key: "app", label: t("App", "应用") },
  { key: "downloads", label: t("iOS downloads", "iOS 下载") },
  { key: "ios_rating", label: t("iOS rating", "iOS 评分") },
  { key: "installs", label: t("Play installs", "Play 安装") },
  { key: "play_rating", label: t("Play rating", "Play 评分") },
  { key: "stars", label: t("Stars", "Star") },
  { key: "commercial", label: t("Commercial", "商业与活跃") },
  { key: "reviews", label: t("Reviews", "评论") },
  { key: "data", label: t("Data", "数据") },
];

type WeekMetric = "downloads" | "installs";
const WEEKS: Record<WeekMetric, { path: string; platform: Source }> = {
  downloads: { path: "/trends", platform: "ios" },
  installs: { path: "/play-installs", platform: "play" },
};

/** 没能参与排名的理由。既是表格上方的说明，也是带 † 的那个格子的提示。 */
function exclusionText(row: Exclusion, apps: Map<string, PortfolioApp>) {
  const name = apps.get(row.key)?.name ?? row.key;
  if (row.reason === "empty") return t(`${name} has no data for this metric yet.`, `${name} 暂无这项数据。`);
  if (row.reason === "stale") {
    return t(
      `${name} is not ranked: its data ends ${shortDate(row.latest)}, ${plural(row.behind, "day")} behind the others.`,
      `${name} 未参与排名：数据止于 ${shortDate(row.latest)}，落后其他应用 ${row.behind} 天。`,
    );
  }
  const days = row.days.map(shortDate);
  const list = isEnglish ? days.join(", ").replace(/, ([^,]*)$/, " and $1") : days.join("、");
  return t(`${name} is not ranked: missing ${list}.`, `${name} 未参与排名：缺少 ${list} 的数据。`);
}

function captionText(sort: Sort, ranking: Ranking) {
  if (sort.kind === "order") return t("Apps with more alerts come first.", "提醒多的应用排在前面。");
  if (sort.kind === "snapshot") return t("Latest reported value per app.", "各应用最新上报的数值。");
  const window = ranking.window;
  if (!window) {
    return t("No week yet that every app on this platform reported in full.",
      "还没有这一平台的各应用都报齐的完整一周。");
  }
  return t(
    `Shared week ${shortDate(window.start)} – ${shortDate(window.end)} · every ranked app reported all ${window.days} days`,
    `共同完整周 ${shortDate(window.start)} – ${shortDate(window.end)} · 参与排名的应用每天都有数据`,
  );
}

const absent = (app: PortfolioApp, source: Source) => (app.platforms[source] ? undefined : ABSENT[source]);

function Attention({ app }: { app: PortfolioApp }) {
  const { alerts, notices } = app.attention;
  if (alerts > 0) return <span className="attention alert-count">{count(alerts, "alert", "条提醒")}</span>;
  if (notices > 0) return <span className="attention notice-count">{count(notices, "notice", "条提示")}</span>;
  return null;
}

/**
 * 一周的量。平时各应用显示自己最新的一周；按窗口指标排序时，被排序的那一列改读排名：
 * 参与排名的应用显示共同的那一周，被排除的照旧显示自己的一周，但压暗并打 †，也不给环比
 * ——和上面几行不是同一周，不能并排看。
 */
function WeekCell({ app, metric, rank, exclusion, weekEnd, sorted }: {
  app: PortfolioApp; metric: WeekMetric; rank?: RankRow; exclusion?: string; weekEnd: string | null;
  sorted: boolean;
}) {
  const spec = WEEKS[metric];
  if (!app.platforms[spec.platform]) {
    return <td className={cls("num muted", sorted && "sorted")} title={ABSENT[spec.platform]}>—</td>;
  }
  const own = app.weeks[metric];
  const value = rank ? rank.value : own?.current ?? null;
  const delta = exclusion ? null : (rank ? rank.delta : own?.delta) ?? null;
  const end = rank && weekEnd ? weekEnd : own?.end ?? null;
  if (value === null) {
    return (
      <td className={cls("num muted", sorted && "sorted")}
        title={exclusion ?? t("No complete week yet", "还没有完整的一周")}>—</td>
    );
  }
  return (
    <td className={cls("num", exclusion && "unranked", sorted && "sorted")}>
      <Link className="week" to={appLink(spec.path, app.key)} title={exclusion}>
        <span className="week-value">
          {fmt(value)}
          {delta !== null && <Delta value={delta} />}
          {exclusion && <span className="mark" aria-hidden="true">†</span>}
        </span>
        {end && <span className="week-end">· {shortDate(end)}</span>}
        {exclusion && <span className="sr-only"> {exclusion}</span>}
      </Link>
    </td>
  );
}

/** 最新快照：评分保留两位小数，Star 是整数。 */
function SnapshotCell({ app, source, value, path, format, sorted, exclusion }: {
  app: PortfolioApp; source: Source; value: number | null; path: string;
  format: (value: number) => string; sorted: boolean; exclusion?: string;
}) {
  // 没有数值时说明原因：不在这个平台上，或者被排除在排名之外（和一周的量那一列一致）
  if (value === null) {
    return <td className={cls("num muted", sorted && "sorted")} title={exclusion ?? absent(app, source)}>—</td>;
  }
  return <td className={cls("num", sorted && "sorted")}><Link to={appLink(path, app.key)}>{format(value)}</Link></td>;
}

function CommercialCell({ app }: { app: PortfolioApp }) {
  const c = app.commercial;
  if (!c || !hasCommercialData(c)) return <td className="num muted">—</td>;

  const nonUsd = Object.entries(c.play_currencies_30d ?? {})
    .filter(([, amount]) => typeof amount === "number" && Number.isFinite(amount));
  const hasSubs = c.ios_active_subs !== null || c.play_active_subs !== null;
  const totalSubs = (c.ios_active_subs ?? 0) + (c.play_active_subs ?? 0);
  const subsTip = [
    c.ios_active_subs !== null ? `iOS ${fmt(c.ios_active_subs)}` : null,
    c.play_active_subs !== null ? `Play ${fmt(c.play_active_subs)}` : null,
    c.ios_free_trials !== null && c.ios_free_trials > 0
      ? t(`+${fmt(c.ios_free_trials)} trials`, `+${fmt(c.ios_free_trials)} 试用中`)
      : null,
  ].filter(Boolean).join(" · ");

  const hasActivity = c.ios_wau !== null || c.ios_mau !== null;
  const activityLabel = [
    c.ios_wau !== null ? `WAU ${fmtCompact(c.ios_wau)}` : null,
    c.ios_mau !== null ? `MAU ${fmtCompact(c.ios_mau)}` : null,
  ].filter(Boolean).join(" · ");
  const activityTip = t(
    `iOS opt-in active devices: ${[
      c.ios_wau !== null ? `WAU ${fmt(c.ios_wau)}` : null,
      c.ios_mau !== null ? `MAU ${fmt(c.ios_mau)}` : null,
    ].filter(Boolean).join(" · ")}`,
    `iOS 同意分享数据活跃设备：${[
      c.ios_wau !== null ? `WAU ${fmt(c.ios_wau)}` : null,
      c.ios_mau !== null ? `MAU ${fmt(c.ios_mau)}` : null,
    ].filter(Boolean).join(" · ")}`,
  );

  const viewsTip = c.github_views_14d !== null
    ? [
      t(`GitHub 14d traffic: ${fmt(c.github_views_14d)} views`, `GitHub 近 14 天流量：${fmt(c.github_views_14d)} 次访问`),
      c.github_clones_14d !== null ? t(`${fmt(c.github_clones_14d)} clones`, `${fmt(c.github_clones_14d)} 次克隆`) : null,
    ].filter(Boolean).join(" · ")
    : undefined;

  const chipStyle = { lineHeight: "17px" } as const;

  return (
    <td className="num" style={{ whiteSpace: "normal" }}>
      <div style={{ display: "inline-flex", flexWrap: "wrap", justifyContent: "flex-end", gap: 4, maxWidth: 300 }}>
        {c.ios_proceeds_30d_usd !== null && (
          <Link className="src-chip ios" style={chipStyle} to={appLink("/revenue", app.key)}
            title={t("iOS 30d finalized proceeds (USD)", "iOS 近 30 天已确认收益 (USD)")}>
            iOS {fmtUsd(c.ios_proceeds_30d_usd)}
          </Link>
        )}
        {c.play_proceeds_30d_usd !== null && (
          <Link className="src-chip play" style={chipStyle} to={appLink("/play-revenue", app.key)}
            title={t("Google Play 30d explicit USD proceeds", "Google Play 近 30 天美元收益")}>
            Play {fmtUsd(c.play_proceeds_30d_usd)}
          </Link>
        )}
        {nonUsd.map(([code, amount]) => (
          <Link key={code} className="src-chip play" style={chipStyle} to={appLink("/play-revenue", app.key)}
            title={t(`Google Play 30d proceeds in ${code} (native currency, no FX conversion)`,
              `Google Play 近 30 天 ${code} 收益（原币种展示，不做汇率换算）`)}>
            {code} {fmtCurrencyAmount(amount)}
          </Link>
        ))}
        {hasSubs && (
          <Link className="app-chip" to={appLink(c.ios_active_subs !== null ? "/revenue" : "/play-revenue", app.key)}
            title={subsTip || t("Active paid subscribers", "活跃付费订阅")}>
            {t(`Subs: ${fmt(totalSubs)}`, `在订 ${fmt(totalSubs)}`)}
          </Link>
        )}
        {hasActivity && (
          <Link className="app-chip" to={appLink("/engagement", app.key)} title={activityTip}>
            {activityLabel}
          </Link>
        )}
        {c.github_views_14d !== null && (
          <Link className="src-chip github" style={chipStyle} to={appLink("/community", app.key)} title={viewsTip}>
            {t(`${fmtCompact(c.github_views_14d)} views`, `${fmtCompact(c.github_views_14d)} 访问`)}
          </Link>
        )}
      </div>
    </td>
  );
}

function ReviewsCell({ app }: { app: PortfolioApp }) {
  const low = app.low.ios + app.low.play;
  if (!low && !app.pending) {
    const missing = (["ios", "play"] as const).filter(source => !app.platforms[source]).map(source => ABSENT[source]);
    return <td className="num muted" title={missing.length === 2 ? missing.join(" · ") : undefined}>—</td>;
  }
  const link = appLink("/inbox", app.key);
  return (
    <td className="num reviews">
      {low > 0 && (
        <Link to={`${link}&rating=low&days=7&state=all`} title={t("Low ratings in the last 7 days", "近 7 天的低分评论")}>
          {t(`${low} low`, `${low} 低分`)}
        </Link>
      )}
      {app.pending > 0 && <Link to={appLink("/reputation", app.key)}>{t(`${app.pending} to reply`, `${app.pending} 条待回复`)}</Link>}
    </td>
  );
}

function DataCell({ app }: { app: PortfolioApp }) {
  const lines = PLATFORMS.flatMap(platform => {
    const through = app.through[platform.source];
    const late = app.feeds.filter(feed => feed.platform === platform.platform && feed.late);
    return through || late.length ? [{ ...platform, through, late }] : [];
  });
  if (!lines.length) return <td className="num muted">—</td>;
  return (
    <td className="num">
      <Link className="through" to={appLink("/health", app.key)}>
        {lines.map(line => (
          <span className="data-line" key={line.source}>
            <span className="platform">{line.label}</span> {line.through ? shortDate(line.through) : "—"}
            {line.late.length > 0 && (
              <span className="late" title={line.late.map(feed => displayText(feed.metric)).join(isEnglish ? ", " : "、")}>
                {" "}· {t(`${line.late.length} delayed`, `${line.late.length} 项延迟`)}
              </span>
            )}
          </span>
        ))}
      </Link>
    </td>
  );
}

function AppsCard({ apps, ranking }: { apps: PortfolioApp[]; ranking: Portfolio["ranking"] }) {
  const [metric, setMetric] = useState<RankMetric>("attention");
  const sort = SORTS.find(option => option.metric === metric) ?? SORTS[0];
  const rank = ranking[sort.metric];
  const byKey = useMemo(() => new Map(apps.map(app => [app.key, app])), [apps]);
  // 排名只在按窗口指标排序时才改写表格：被排序的那一列读共同的那一周。
  const ranked = useMemo(() => new Map<string, RankRow>(sort.kind === "window" ? rank.rows.map(row => [row.key, row]) : []),
    [sort.kind, rank]);
  const excluded = useMemo(() => new Map(rank.excluded.map(row => [row.key, exclusionText(row, byKey)])), [rank, byKey]);
  const order = useMemo(() => {
    // 名次 → 被排除的（服务端已按配置顺序排好）→ 不在这个平台上的应用。
    const seen = new Set<string>();
    const keys: string[] = [];
    for (const row of [...rank.rows, ...rank.excluded, ...apps]) {
      if (!seen.has(row.key)) {
        seen.add(row.key);
        keys.push(row.key);
      }
    }
    return keys.flatMap(key => (byKey.has(key) ? [byKey.get(key)!] : []));
  }, [apps, byKey, rank.rows, rank.excluded]);
  const window = sort.kind === "window" ? rank.window : null;
  const on = (column: Column) => column === sort.column;
  const showCommercial = useMemo(() => apps.some(app => hasCommercialData(app.commercial)), [apps]);
  const visibleColumns = useMemo(
    () => (showCommercial ? COLUMNS : COLUMNS.filter(column => column.key !== "commercial")),
    [showCommercial],
  );

  return (
    <section className="card apps span-12">
      <div className="panel-heading apps-toolbar">
        <h2 className="apps-heading">
          {t("All apps", "全部应用")}
          <InfoTip
            label={t("Sorting and comparison note", "排序与统计口径说明")}
            text={t(
              "Each app shows its own latest reported week. Sorting compares apps on one platform over one week that every ranked app reported in full.",
              "各应用按各自最新的一周显示。排序只在同平台内比较，并且要求参与排名的应用在同一周内每天都有数据。",
            )}
          />
        </h2>
        <div className="sort-by">
          {t("Sort by", "排序方式")}
          <Select value={metric} aria-label={t("Sort by", "排序方式")}
            options={SORTS.map(option => ({ value: option.metric, label: option.label }))}
            onChange={value => setMetric(value as RankMetric)} />
        </div>
      </div>
      <p className="hint apps-caption">
        {captionText(sort, rank)}
        {rank.excluded.map(row => <span className="excluded" key={row.key}>{excluded.get(row.key)}</span>)}
      </p>
      <div className="scroll-x">
        <table className="data apps-table">
          <thead>
            <tr>
              {visibleColumns.map(column => (
                <th scope="col" key={column.key} className={cls(on(column.key) && "sorted")}
                  aria-sort={on(column.key) ? "descending" : undefined}>
                  {column.label}
                  {on(column.key) && window && (
                    <small className="week-range">{shortDate(window.start)} – {shortDate(window.end)}</small>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {order.map(app => {
              // 排名只改写被排序的那一列；其余列始终是应用自己的最新一周 / 最新值。
              const reason = (column: Column) => (on(column) ? excluded.get(app.key) : undefined);
              const week = (column: Column, metric: WeekMetric) => (on(column)
                ? <WeekCell app={app} metric={metric} sorted rank={ranked.get(app.key)}
                    exclusion={reason(column)} weekEnd={window?.end ?? null} />
                : <WeekCell app={app} metric={metric} weekEnd={null} sorted={false} />);
              return (
                <tr key={app.key}>
                  <th scope="row" className={cls(on("app") && "sorted")}>
                    <Link className="app-name" to={appLink("/overview", app.key)} title={app.name}>
                      {app.icon && <span className="app-icon" aria-hidden="true">{app.icon}</span>}
                      <span className="name">{app.name}</span>
                    </Link>
                    <Attention app={app} />
                  </th>
                  {week("downloads", "downloads")}
                  <SnapshotCell app={app} source="ios" value={app.ratings.ios} path="/reputation"
                    format={value => value.toFixed(2)} sorted={on("ios_rating")} exclusion={reason("ios_rating")} />
                  {week("installs", "installs")}
                  <SnapshotCell app={app} source="play" value={app.ratings.play} path="/play-ratings"
                    format={value => value.toFixed(2)} sorted={on("play_rating")} exclusion={reason("play_rating")} />
                  <SnapshotCell app={app} source="github" value={app.stars} path="/community"
                    format={fmt} sorted={on("stars")} exclusion={reason("stars")} />
                  {showCommercial && <CommercialCell app={app} />}
                  <ReviewsCell app={app} />
                  <DataCell app={app} />
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

// ── 页面 ───────────────────────────────────────────────────────────────

function PortfolioSkeleton() {
  return (
    <div className="ad-skel-stack" aria-busy="true" aria-label={t("Loading data…", "加载数据中…")}>
      <div className="w-grid" style={{ marginBottom: 0 }}>
        <div className="card span-5 ad-skel-card">
          <div className="ad-skel-row">
            <Skeleton width={120} height={20} />
            <Skeleton width={96} height={14} />
          </div>
          <Skeleton width="100%" height={40} radius={8} />
          <Skeleton width="92%" height={40} radius={8} />
          <Skeleton width="84%" height={40} radius={8} />
        </div>
        <div className="card span-7 ad-skel-card">
          <div className="ad-skel-row">
            <Skeleton width={150} height={20} />
            <Skeleton width={110} height={14} />
          </div>
          <Skeleton width="100%" height={56} radius={10} />
          <Skeleton width="90%" height={56} radius={10} />
        </div>
      </div>
      <TableSkeleton rows={5} cols={6} />
    </div>
  );
}

/** `onStatus`：把数据交给外壳，由它画在页面标题的右侧。 */
export default function PortfolioPage({ onStatus }: { onStatus?: (data: Portfolio | null) => void }) {
  const [data, setData] = useState<Portfolio | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const sequence = useRef(0);
  const load = useCallback(() => {
    const id = ++sequence.current;
    setLoading(true);
    setError(null);
    get<Portfolio>("/api/portfolio").then(
      next => {
        if (id === sequence.current) {
          setData(next);
          setLoading(false);
        }
      },
      (err: unknown) => {
        if (id === sequence.current) {
          setError(err instanceof Error ? err.message : String(err));
          setLoading(false);
        }
      },
    );
  }, []);
  useEffect(() => { load(); }, [load]);

  useEffect(() => { onStatus?.(data); }, [onStatus, data]);
  useEffect(() => () => onStatus?.(null), [onStatus]);

  const alertBanner = error && (
    <div className="alerts">
      <div className="alert critical" role="alert">
        <span className="ico">⚠️</span>
        <span className="txt">
          {error}{" "}
          <button className="btn" onClick={load}>{t("Retry", "重试")}</button>
        </span>
      </div>
    </div>
  );

  if (error && !data) return alertBanner;
  if (!data) return <PortfolioSkeleton />;
  if (!data.apps.length) {
    return (
      <StaleOverlay loading={loading}>
        {alertBanner}
        <p className="empty">{t("No apps yet.", "还没有应用。")}</p>
      </StaleOverlay>
    );
  }
  const apps = new Map(data.apps.map(app => [app.key, app]));
  return (
    <StaleOverlay loading={loading}>
      {alertBanner}
      <CommercialSummaryStrip totals={data.totals} apps={data.apps} />
      <div className="portfolio w-grid">
        <DigestCard digest={data.digest} apps={apps} appCount={data.apps.length} generatedAt={data.generated_at} />
        <div className="portfolio-insights span-7">
          <PortfolioInsights data={data} />
        </div>
        <AppsCard apps={data.apps} ranking={data.ranking} />
      </div>
    </StaleOverlay>
  );
}
