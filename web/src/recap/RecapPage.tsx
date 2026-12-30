import { useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type Dispatch, type SetStateAction } from "react";
import { api } from "../api";
import { DateField, Select } from "../components/controls";
import { Icon } from "../components/Icon";
import { DetailSkeleton, Skeleton, StaleOverlay } from "../components/Loading";
import { AppsContext } from "../data";
import { isEnglish, t } from "../i18n";
import type { LocalReport } from "../importer/parse";
import type { BoardApp, Metrics } from "../types";
import { draw, formats, type Design, type Format } from "./artwork";
import { localMetrics, localPeriod, localPeriods } from "./local";
import {
  caption, formatStat, metrics, milestone, period, releases, series, shift, stories, titles, today,
  type Card, type Field, type Language, type Stat, type Story,
} from "./data";
import "./recap.css";

interface StoreSubsSeries {
  latest: number;
  trials: number | null;
  asOf: string;
  byDate: Map<string, number>;
}

interface ActiveSubsBundle {
  ios: StoreSubsSeries | null;
  play: StoreSubsSeries | null;
}

function summarizeStoreSubs(sources: { byDate: Map<string, number>; trialsByDate?: Map<string, number> }[]): StoreSubsSeries | null {
  const valid = sources.filter(src => src.byDate.size > 0);
  if (!valid.length) return null;
  let latestTotal = 0;
  let trialsTotal = 0;
  let hasTrials = false;
  let latestDate = "";
  const allDates = new Set<string>();
  for (const src of valid) {
    const dates = [...src.byDate.keys()].sort();
    const last = dates.at(-1)!;
    latestTotal += src.byDate.get(last)!;
    const trialVal = src.trialsByDate?.get(last);
    if (typeof trialVal === "number" && Number.isFinite(trialVal)) {
      trialsTotal += trialVal;
      hasTrials = true;
    }
    if (!latestDate || last > latestDate) latestDate = last;
    for (const day of dates) allDates.add(day);
  }
  const byDate = new Map<string, number>();
  for (const day of allDates) {
    let total = 0;
    let complete = true;
    for (const src of valid) {
      const value = src.byDate.get(day);
      if (value === undefined) {
        complete = false;
        break;
      }
      total += value;
    }
    if (complete) byDate.set(day, total);
  }
  return { latest: latestTotal, trials: hasTrials ? trialsTotal : null, asOf: latestDate, byDate };
}

async function fetchActiveSubs(targets: BoardApp[], signal: AbortSignal): Promise<ActiveSubsBundle> {
  const iosTargets = new Map<string, BoardApp>();
  const playTargets = new Map<string, BoardApp>();
  for (const item of targets) {
    const appleId = item.app?.apple_id;
    const playPkg = item.app?.play_package;
    if (appleId && !iosTargets.has(appleId)) iosTargets.set(appleId, item);
    if (playPkg && !playTargets.has(playPkg)) playTargets.set(playPkg, item);
  }
  const iosSources: { byDate: Map<string, number>; trialsByDate: Map<string, number> }[] = [];
  const playSources: { byDate: Map<string, number> }[] = [];

  const iosList = [...iosTargets.values()];
  for (let i = 0; i < iosList.length; i += 4) {
    signal.throwIfAborted();
    const batch = await Promise.all(iosList.slice(i, i + 4).map(target =>
      api<Partial<Metrics>>(`/api/boards/revenue?${new URLSearchParams({ app: target.key })}`, { signal })
        .catch(() => null),
    ));
    for (const board of batch) {
      const byDate = new Map<string, number>();
      const trialsByDate = new Map<string, number>();
      for (const row of board?.apple_subscriptions?.daily ?? []) {
        if (row.date && typeof row.active_paid === "number" && Number.isFinite(row.active_paid)) {
          byDate.set(row.date, Math.trunc(row.active_paid));
          if (typeof row.free_trial === "number" && Number.isFinite(row.free_trial)) {
            trialsByDate.set(row.date, Math.trunc(row.free_trial));
          }
        }
      }
      if (byDate.size) iosSources.push({ byDate, trialsByDate });
    }
  }

  const playList = [...playTargets.values()];
  for (let i = 0; i < playList.length; i += 4) {
    signal.throwIfAborted();
    const batch = await Promise.all(playList.slice(i, i + 4).map(target =>
      api<Partial<Metrics>>(`/api/boards/play-revenue?${new URLSearchParams({ app: target.key })}`, { signal })
        .catch(() => null),
    ));
    for (const board of batch) {
      const byDate = new Map<string, number>();
      for (const row of board?.play_commerce?.subscriptions_daily ?? []) {
        if (row.date && typeof row.active === "number" && Number.isFinite(row.active)) {
          byDate.set(row.date, Math.trunc(row.active));
        }
      }
      if (byDate.size) playSources.push({ byDate });
    }
  }

  return {
    ios: summarizeStoreSubs(iosSources),
    play: summarizeStoreSubs(playSources),
  };
}

const uiLanguage = isEnglish ? "en" : "zh";
const accents = ["#393fff", "#09856c", "#eb5827", "#cc3f86", "#8051df", "#245065"];
const themes = [
  { value: "light", label: t("Paper", "浅色") },
  { value: "gradient", label: t("Glow", "渐变") },
  { value: "dark", label: t("Night", "深色") },
] as const;

function useRequest<T>(request: ((signal: AbortSignal) => Promise<T>) | null) {
  const [response, setResponse] = useState<{ request: typeof request; data?: T; error?: string }>();
  const [lastData, setLastData] = useState<T>();
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!request) return;
    const controller = new AbortController();
    request(controller.signal).then(data => {
      if (!controller.signal.aborted) {
        setLastData(data);
        setResponse({ request, data });
      }
    }, error => {
      if (!controller.signal.aborted) setResponse({ request, error: String(error) });
    });
    return () => controller.abort();
  }, [request, attempt]);
  const current = response?.request === request ? response : undefined;
  return {
    data: current?.data,
    lastData,
    loading: !!request && !current,
    error: current?.error && <p role="alert">{current.error} <button className="btn" onClick={() => {
      setResponse(undefined);
      setAttempt(value => value + 1);
    }}>{t("Retry", "重试")}</button></p>,
  };
}

function Preview({ card, design }: { card: Card; design: Design }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [feedback, setFeedback] = useState("");
  const [manual, setManual] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [downloaded, setDownloaded] = useState(false);
  const text = caption(card);
  const [width, height] = formats[design.format];
  useLayoutEffect(() => {
    const target = canvas.current!;
    draw(target, card, design);
    if (document.fonts.status === "loaded") return;
    let active = true;
    document.fonts.ready.then(() => { if (active) draw(target, card, design); });
    return () => { active = false; };
  }, [card, design]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setFeedback(t("Caption copied.", "文案已复制。"));
    } catch {
      setManual(true);
    }
  }

  function download() {
    const target = canvas.current;
    if (!target || exporting) return;
    setFeedback("");
    setExporting(true);
    target.toBlob(blob => {
      // A change of app, caption or privacy options replaces the preview.
      if (target !== canvas.current) return;
      setExporting(false);
      if (!blob) {
        setFeedback(t("PNG export failed. Please retry.", "导出失败，请重试。"));
        return;
      }
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.download = `appdials-${design.format.replace(":", "x")}.png`;
      link.href = url;
      link.click();
      setDownloaded(true);
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    }, "image/png");
  }

  return <>
    <div className="recap-stage">
      <canvas ref={canvas} role="img" aria-label={text} style={{ maxWidth: 610 * width / height }} />
    </div>
    <div className="recap-actions">
      <small>{width} × {height} px</small>
      <button className="btn" onClick={copy}>{t("Copy caption", "复制文案")}</button>
      <button className="btn primary" onClick={download} disabled={exporting} aria-busy={exporting}>
        {exporting ? t("Exporting…", "导出中…") : t("Download PNG", "下载 PNG")} <Icon name="upload" size={15} />
      </button>
    </div>
    {manual && <textarea readOnly aria-label={t("Caption", "分享文案")} rows={6}
      value={text} onFocus={e => e.target.select()} />}
    {feedback && <p role="status">{feedback}</p>}
    {downloaded && <p className="recap-feedback">
      <a href="https://github.com/TNT-Likely/AppDials/issues/new?template=recap-feedback.yml"
        target="_blank" rel="noreferrer">
        {t("Give feedback on GitHub", "在 GitHub 反馈使用体验")} ↗
      </a>
      {" "}{t("Keep your reports and private figures out of public issues.", "请勿在公开反馈中附上报表或敏感数字。")}
    </p>}
  </>;
}

function Appearance({ design, update, identity }: {
  design: Design; update: Dispatch<SetStateAction<Design>>; identity: boolean;
}) {
  const [hex, setHex] = useState(design.accent);
  const [error, setError] = useState("");
  const latest = useRef(0);
  const setAccent = (accent: string) => {
    setHex(accent);
    if (/^#[a-f0-9]{6}$/i.test(accent)) update({ ...design, accent });
  };

  async function readIcon(file: File) {
    const id = ++latest.current;
    setError("");
    if (file.size > 5 * 1024 * 1024 || !["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
      setError(t("Choose a PNG, JPEG or WebP up to 5 MB.", "请选择不超过 5 MB 的 PNG、JPEG 或 WebP 图片。"));
      return;
    }
    const url = URL.createObjectURL(file);
    try {
      const image = new Image();
      image.src = url;
      await image.decode();
      if (latest.current === id) update(current => ({ ...current, icon: image }));
    } catch {
      if (latest.current === id) setError(t("Could not open this image.", "无法读取这张图片。"));
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  return <>
    <div className="recap-style">
      {themes.map(theme => <button key={theme.value} aria-pressed={theme.value === design.theme}
        onClick={() => update({ ...design, theme: theme.value })}>
        <span className={theme.value} style={{ color: design.accent }} />{theme.label}
      </button>)}
    </div>
    <div className="recap-swatches">
      {accents.map(color => <button key={color} aria-label={color} aria-pressed={color === design.accent}
        style={{ background: color }} onClick={() => setAccent(color)} />)}
      <input className="ui-field" aria-label={t("Custom accent hex", "自定义色值")} value={hex}
        maxLength={7} onChange={e => setAccent(e.target.value)} onBlur={() => setHex(design.accent)} />
    </div>
    <div className="recap-buttons" role="group" aria-label={t("Aspect ratio", "图片比例")}>
      {(Object.keys(formats) as Format[]).map(format => <button key={format}
        aria-pressed={design.format === format} onClick={() => update({ ...design, format })}>{format}</button>)}
    </div>
    {identity && <div className="recap-upload">
      <label className="btn">
        <Icon name="upload" size={15} />{design.icon ? t("Replace icon", "替换图标") : t("Upload icon", "上传图标")}
        <input type="file" accept="image/png,image/jpeg,image/webp" onChange={e => {
          const file = e.target.files?.[0];
          if (file) void readIcon(file);
          e.target.value = "";
        }} />
      </label>
      {design.icon && <button className="btn" onClick={() => {
        latest.current++;
        update({ ...design, icon: undefined });
      }}>{t("Remove", "移除")}</button>}
    </div>}
    {error && <p role="alert">{error}</p>}
  </>;
}

type EditorProps = { demo: boolean } & (
  | { app: BoardApp; apps: BoardApp[]; report?: never }
  | { report: LocalReport; app?: never; apps?: never }
);

function Editor({ app, apps, demo, report }: EditorProps) {
  const months = useMemo(() => report && localPeriods(report), [report]);
  const earliest = report?.days[0]?.date ?? "2008-01-01";
  const now = report?.days.at(-1)?.date ?? (demo ? app?.built_at?.slice(0, 10) ?? today() : today());
  const [story, setStory] = useState<Story>(report ? "year" : "month");
  const [month, setMonth] = useState((app?.app?.data_through || now).slice(0, 7));
  const [year, setYear] = useState(now.slice(0, 4));
  const [from, setFrom] = useState(() => {
    const initial = shift(now, report ? -365 : -89);
    return initial < earliest ? earliest : initial;
  });
  const [through, setThrough] = useState(now);
  const [releaseId, setReleaseId] = useState("");
  const [language, setLanguage] = useState<Language>(uiLanguage);
  const [primary, setPrimary] = useState<Field>("ios_downloads");
  const [identity, setIdentity] = useState(true);
  // A Play CSV often only identifies the app by its package. Never use an
  // identifier as the default public name, or write the alias to local storage.
  const [alias, setAlias] = useState(() => report && report.name !== report.id
    ? Array.from(report.name.replace(/\s+/g, " ")).slice(0, 64).join("") : "");
  const [totals, setTotals] = useState(true);
  const [revenue, setRevenue] = useState(false);
  const [includeSubs, setIncludeSubs] = useState(false);
  const [credit, setCredit] = useState(true);
  const [design, setDesign] = useState<Design>({ theme: "gradient", format: "1:1", accent: accents[0] });
  const portfolio = story === "portfolio";
  const releaseStory = story === "release";
  const custom = story === "milestone";
  const yearly = story === "year";
  const openSource = story === "github";
  const en = language === "en";
  const releaseData = useRequest(useMemo(() => app && releaseStory
    ? (signal: AbortSignal) => releases(app.key, demo, signal) : null, [releaseStory, app, demo]));
  const options = (releaseData.data ?? releaseData.lastData ?? []).filter(item => item.date <= now).map(item => ({
    ...item, value: item.source + "/" + item.version,
    label: `${item.source === "ios" ? "iOS" : "Play"} · ${item.version} · ${item.date}`,
  }));
  const release = options.find(item => item.value === releaseId) ?? options[0];
  const start = custom ? from : yearly ? year + "-01-01" : releaseStory ? release?.date : month + "-01";
  const [monthYear, number] = month.split("-").map(Number);
  const monthEnd = new Date(Date.UTC(monthYear, number, 0)).toISOString().slice(0, 10);
  const boundary = custom ? through : yearly ? year + "-12-31"
    : releaseStory && start ? shift(start, 6) : monthEnd;
  const lastReport = app?.app?.data_through;
  const limit = story === "month" && lastReport && lastReport.startsWith(month) && lastReport < now
    ? lastReport : now;
  // Keep a full calendar denominator even if only a few days were imported.
  // Plot and label only the actual interval, with gaps for missing days inside.
  const end = !report && boundary > limit ? limit : boundary;
  const requested = useMemo(() => start && end && start <= end ? period(start, end) : null, [start, end]);
  const valid = requested && requested.length <= 366 &&
    (report && !custom || requested.start >= earliest && requested.end <= now);
  const range = useMemo(() => report && valid
    ? localPeriod(report, requested.start, requested.end) : requested, [report, requested, valid]);
  const data = useRequest(useMemo(() => app && valid && range
    ? (signal: AbortSignal) => series(portfolio ? apps : [app], range, demo, signal)
    : null, [valid, portfolio, apps, app, range, demo]));
  const subsRequest = useMemo(() => app && !openSource
    ? (signal: AbortSignal) => fetchActiveSubs(portfolio ? apps : [app], signal)
    : null, [app, apps, portfolio, openSource]);
  const subsData = useRequest(subsRequest);
  const effectiveSubs = useMemo(() => {
    if (report || openSource || !subsData.data) return null;
    const ios = releaseStory && release?.source === "play" ? null : subsData.data.ios;
    const play = releaseStory && release?.source === "ios" ? null : subsData.data.play;
    if (!ios && !play) return null;
    const total = (ios?.latest ?? 0) + (play?.latest ?? 0);
    if (total <= 0) return null;
    const asOf = ios && play ? (ios.asOf >= play.asOf ? ios.asOf : play.asOf) : (ios?.asOf ?? play!.asOf);
    return { ios, play, total, asOf };
  }, [report, openSource, subsData.data, releaseStory, release]);
  const hasActiveSubs = effectiveSubs !== null;
  const available = useMemo(() => {
    if (!valid || !range) return [];
    if (report) return localMetrics(report, range);
    return data.data ? metrics(data.data, range) : [];
  }, [report, data.data, range, valid]);
  const visible = available.filter(item => {
    if (openSource) return item.field === "github_stars";
    if (releaseStory) {
      if (!item.field.startsWith(release?.source + "_")) return false;
    }
    return revenue || item.field !== "ios_proceeds_usd";
  });
  const lead = visible.find(item => item.field === primary) ?? visible[0];
  function makeCard(): Card | null {
    if (!lead || !range || !requested) return null;
    const stat = (metric: typeof lead) => formatStat(metric, requested.length, language, totals);
    const primaryStat = stat(lead);
    const goal = custom ? milestone(lead, range, language, totals) : null;
    if (goal) primaryStat.delta = "";
    const subsStat: Stat | null = (() => {
      if (report || openSource || !includeSubs || !effectiveSubs) return null;
      const numLocale = en ? "en-US" : "zh-CN";
      const fmtNum = (n: number) => n.toLocaleString(numLocale);
      let delta = "";
      const iosInRange = !effectiveSubs.ios || (effectiveSubs.ios.asOf >= range.start && effectiveSubs.ios.asOf <= range.end);
      const playInRange = !effectiveSubs.play || (effectiveSubs.play.asOf >= range.start && effectiveSubs.play.asOf <= range.end);
      if (iosInRange && playInRange) {
        const baselineDate = shift(range.start, -1);
        const iosPrior = effectiveSubs.ios ? effectiveSubs.ios.byDate.get(baselineDate) : 0;
        const playPrior = effectiveSubs.play ? effectiveSubs.play.byDate.get(baselineDate) : 0;
        if (iosPrior !== undefined && playPrior !== undefined) {
          const prior = iosPrior + playPrior;
          if (prior > 0) {
            const pct = Math.round((effectiveSubs.total / prior - 1) * 1000) / 10;
            delta = (pct > 0 ? "+" : "") + pct + "%";
          }
        }
      }
      const amount = totals ? fmtNum(effectiveSubs.total) : "";
      if (!amount && !delta) return null;
      let coverage: string;
      if (totals && effectiveSubs.ios && effectiveSubs.play) {
        coverage = `iOS ${fmtNum(effectiveSubs.ios.latest)} · Play ${fmtNum(effectiveSubs.play.latest)}`;
      } else if (totals && effectiveSubs.ios && effectiveSubs.ios.trials && effectiveSubs.ios.trials > 0) {
        coverage = en
          ? `${effectiveSubs.asOf} · +${fmtNum(effectiveSubs.ios.trials)} trials`
          : `${effectiveSubs.asOf} · +${fmtNum(effectiveSubs.ios.trials)} 试用`;
      } else {
        coverage = (en ? "As of " : "截至 ") + effectiveSubs.asOf;
      }
      return {
        label: en ? "Active subscribers" : "活跃付费订阅",
        amount,
        delta,
        coverage,
      };
    })();
    const baseDetails = custom ? [] : visible.filter(item => item !== lead).map(stat)
      .filter(item => item.amount || item.delta);
    const details = subsStat ? [...baseDetails.slice(0, 2), subsStat] : baseDetails.slice(0, 3);
    const compared = [primaryStat, ...details].some(item => item.delta);
    let comparison = compared
      ? (en ? `vs. preceding ${range.length} days` : `对比前 ${range.length} 天`)
      : (en ? "Reported dates only" : "按已收报表统计");
    if (report && !custom && lead.covered < requested.length) {
      const date = today();
      const current = range.start === requested.start && lead.covered === range.length
        && range.end >= shift(date, -1) && range.end <= date && requested.end >= date;
      const partial = current
        ? yearly ? (en ? "Year to date" : "年初至今") : (en ? "Month to date" : "月初至今")
        : yearly ? (en ? "Partial year" : "年度数据不完整") : (en ? "Partial month" : "月度数据不完整");
      const coverage = lead.covered + "/" + requested.length + (en ? " days" : " 天");
      comparison = partial + " · " + (compared ? comparison : coverage);
    }
    let title = stories[story][language];
    if (report && yearly) title = year + (en ? " in review" : " 年度回顾");
    if (releaseStory && release && identity) title += " · " + release.version;
    const name = report ? alias.trim() || (en ? "My app" : "我的应用")
      : portfolio ? (en ? "My portfolio" : "我的应用") : app.name;
    return {
      name: identity ? name : "",
      title, dates: range.start + " — " + range.end,
      primary: primaryStat, details, points: goal?.points ?? lead.points, comparison: goal?.note ?? comparison,
      attribution: credit ? (en ? "Made with AppDials" : "由 AppDials 生成") : "",
      demo: demo ? (en ? "Sample data" : "示例数据") : "",
    };
  }
  const card = makeCard();
  const lastCardRef = useRef<Card | null>(null);
  useEffect(() => {
    if (card) lastCardRef.current = card;
  });
  const periods = months ? [...new Set(months.map(value => value.slice(0, 4)))]
    : Array.from({ length: Number(now.slice(0, 4)) - 2007 }, (_, i) => String(Number(now.slice(0, 4)) - i));
  const choices = (Object.keys(stories) as Story[]).filter(key => {
    if (report) return key === "year" || key === "month" || key === "milestone";
    if (key === "portfolio") return apps.length > 1;
    if (key === "github") return !!app.app?.main_repo;
    if (key === "release") return !!(app.app?.apple_id || app.app?.play_package);
    return true;
  });
  const failure = releaseStory && releaseData.error || data.error;
  const noRelease = releaseStory && releaseData.data && !release;
  const loading = !report && ((releaseStory && releaseData.loading) || (!!valid && data.loading));
  const displayCard = card ?? (loading ? lastCardRef.current : null);
  const appLabel = portfolio ? t("Portfolio name", "作品集名称") : t("App name and icon", "应用名称与图标");
  const subtitle = report && custom
    ? t("Counts accumulate on reported days. Active devices show the latest reported balance.",
      "仅累计有报表的日期。活跃设备按最近一次上报的数量展示。")
    : report
    ? t("Dates span the first and last reports. Coverage counts days in the full calendar period. Gaps indicate missing reports.",
      "图中显示首尾报表日期，覆盖天数按完整自然年或自然月计算。缺报处留空。")
    : custom
    ? t("Counts accumulate from the start date. Stars and active devices show balances. Milestones use reported days only.",
      "从开始日期累计，Star 和活跃设备按当日存量展示。里程碑仅依据已报日期计算。")
    : portfolio
    ? t("Totals use dates reported by every linked app on each platform. GitHub stars are excluded.",
      "各平台仅汇总全部关联应用均已上报的日期，作品集不计入 GitHub Star。")
    : releaseStory
      ? t("App-wide metrics for the first seven days from the rollout date, through today.",
        "从放量日起的前七天，最晚截至今天，按整个应用统计。")
      : t("Changes compare equal periods. Missing dates leave gaps in the chart.",
        "仅对比等长周期，图中留空表示缺报。");

  return <section className="recap">
    <div className="recap-toolbar">
      <Select aria-label={t("Template", "成绩单模板")} value={story}
        options={choices.map(value => ({ value, label: stories[value][uiLanguage] }))}
        onChange={v => setStory(v as Story)} />
      {releaseStory ? <Select aria-label={t("Release", "版本")} value={release?.value ?? ""}
        disabled={!options.length} options={options} onChange={setReleaseId} />
        : custom ? <div className="recap-dates">
          <DateField aria-label={t("Start date", "开始日期")} value={from} min={earliest} max={through || now} onChange={setFrom} />
          <span>–</span>
          <DateField aria-label={t("End date", "结束日期")} value={through} min={from || earliest} max={now} onChange={setThrough} />
        </div> : <>
          <Select aria-label={t("Year", "年份")} value={yearly ? year : String(monthYear)}
            options={periods.map(value => ({ value, label: value }))} onChange={value => {
              if (months) {
                setYear(value);
                const next = value + month.slice(4);
                setMonth(months.includes(next) ? next : months.find(entry => entry.startsWith(value))!);
              } else if (yearly) setYear(value);
              else {
                const next = value + month.slice(4);
                setMonth(next > now.slice(0, 7) ? now.slice(0, 7) : next);
              }
            }} />
          {!yearly && <Select aria-label={t("Month", "月份")} value={number} options={
            Array.from({ length: 12 }, (_, i) => ({
              value: i + 1,
              label: new Date(monthYear, i, 1).toLocaleDateString(t("en-US", "zh-CN"), { month: "long" }),
              disabled: Date.UTC(monthYear, i, 1) > Date.parse(now),
            })).filter(({ value }) => !months || months.includes(monthYear + "-" + String(value).padStart(2, "0")))}
            onChange={v => setMonth(monthYear + "-" + v.padStart(2, "0"))} />}
        </>}
      {visible.length > 1 && <Select className="recap-metric" aria-label={t("Main metric", "主指标")} value={lead.field}
        options={visible.map(({ field }) => ({ value: field, label: titles[field][uiLanguage] }))}
        onChange={v => setPrimary(v as Field)} />}
    </div>
    <div className="recap-grid">
      <StaleOverlay loading={loading} className="recap-preview-wrap">
        <section className="card recap-preview">
          {failure || (displayCard ? <Preview key={caption(displayCard)} card={displayCard} design={design} />
            : loading ? (
              <>
                <div className="recap-stage recap-skel" aria-busy="true" aria-label={t("Preparing recap…", "正在生成成绩单…")}>
                  <Skeleton width="min(460px, 100%)" height={420} radius={10} />
                </div>
                <div className="recap-actions">
                  <Skeleton width={90} height={14} style={{ marginRight: "auto" }} />
                  <Skeleton width={104} height={34} radius={10} />
                  <Skeleton width={128} height={34} radius={10} />
                </div>
              </>
            )
            : noRelease ? <p className="empty">{t("No published versions yet.", "暂无已发布版本。")}</p>
            : !valid ? <p role="alert">{report
              ? t("Choose up to 366 days within the report dates.", "请在报表范围内选择最多 366 天。")
              : t("Choose up to 366 days through today.", "请选择截至今天、最多 366 天的区间。")}</p>
            : <p className="empty">{t("No visible metrics for these dates. Try another period or check your sharing options.",
              "所选日期暂无可显示指标，请更改周期或检查分享选项。")}</p>)}
        </section>
      </StaleOverlay>
      <section className="card recap-editor">
        <h2>{t("Appearance", "外观")}</h2>
        <Appearance design={design} update={setDesign} identity={identity} />
        <div className="recap-buttons" role="group" aria-label={t("Card language", "卡片语言")}>
          {(["en", "zh"] as const).map(lang => <button key={lang} aria-pressed={language === lang}
            onClick={() => setLanguage(lang)}>{lang === "en" ? "English" : "简体中文"}</button>)}
        </div>
        <h2>{t("Include on card", "展示内容")}</h2>
        <label><input type="checkbox" checked={identity} onChange={e => setIdentity(e.target.checked)} />{appLabel}</label>
        {report && identity && <label className="recap-alias">
          {t("Display name on this card", "本次成绩单显示名")}
          <input className="ui-field" autoComplete="off" spellCheck={false} value={alias} maxLength={64}
            placeholder={en ? "My app" : "我的应用"} onChange={e => setAlias(e.target.value)} />
        </label>}
        <label><input type="checkbox" checked={totals} onChange={e => setTotals(e.target.checked)} />
          {t("Exact figures", "具体数值")}</label>
        {!openSource && (portfolio || app?.app?.apple_id) && (!releaseStory || release?.source === "ios") &&
          <label><input type="checkbox" checked={revenue} onChange={e => setRevenue(e.target.checked)} />
            {t("iOS proceeds in USD", "iOS 开发者收益（美元）")}</label>}
        {!report && !openSource && hasActiveSubs &&
          <label><input type="checkbox" checked={includeSubs} onChange={e => setIncludeSubs(e.target.checked)} />
            {t("Include active subscribers", "显示活跃订阅数")}</label>}
        <label><input type="checkbox" checked={credit} onChange={e => setCredit(e.target.checked)} />
          {t("Made with AppDials", "由 AppDials 生成")}</label>
        <p>{subtitle}</p>
        {revenue && !openSource && <p>{t("Proceeds include only finalized purchase reports.", "收益仅计入已确认的购买报表。")}</p>}
        {includeSubs && hasActiveSubs && !openSource &&
          <p>{t("Active subscribers show the latest paid snapshot across connected stores.",
            "活跃订阅数按已连接商店的最新在订付费快照展示。")}</p>}
      </section>
    </div>
  </section>;
}

export function LocalRecap({ report, sample }: { report: LocalReport; sample: boolean }) {
  return <Editor key={`${sample}:${report.platform}:${report.id}`} report={report} demo={sample} />;
}

interface Props { appKey: string; demo?: boolean }

export default function RecapPage({ appKey, demo = false }: Props) {
  const linked = useContext(AppsContext);
  const fallback = useRequest(useMemo(() => demo || linked.length ? null
    : (signal: AbortSignal) => api<BoardApp[]>("/api/boards/apps", { signal }), [demo, linked.length]));
  const apps = linked.length ? linked : fallback.data ?? [];
  const app = apps.find(item => item.key === appKey);
  if (fallback.error) return fallback.error;
  if (!demo && !linked.length && !fallback.data) return <DetailSkeleton />;
  if (!app) return <p className="empty">{t("Select an app to create a recap.", "选择应用以创建成绩单。")}</p>;
  return <Editor key={app.key} app={app} apps={apps} demo={demo} />;
}
