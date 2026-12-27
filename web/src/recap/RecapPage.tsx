import { useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type Dispatch, type SetStateAction } from "react";
import { api } from "../api";
import { DateField, Select } from "../components/controls";
import { Icon } from "../components/Icon";
import { AppsContext } from "../data";
import { isEnglish, t } from "../i18n";
import type { BoardApp } from "../types";
import { draw, formats, type Design, type Format } from "./artwork";
import {
  caption, formatStat, metrics, milestone, period, releases, series, shift, stories, titles, today,
  type Card, type Field, type Language, type Story,
} from "./data";
import "./recap.css";

const uiLanguage = isEnglish ? "en" : "zh";
const accents = ["#393fff", "#09856c", "#eb5827", "#cc3f86", "#8051df", "#245065"];
const themes = [
  { value: "light", label: t("Paper", "浅色") },
  { value: "gradient", label: t("Glow", "渐变") },
  { value: "dark", label: t("Night", "深色") },
] as const;

function useRequest<T>(request: ((signal: AbortSignal) => Promise<T>) | null) {
  const [response, setResponse] = useState<{ request: typeof request; data?: T; error?: string }>();
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!request) return;
    const controller = new AbortController();
    request(controller.signal).then(data => {
      if (!controller.signal.aborted) setResponse({ request, data });
    }, error => {
      if (!controller.signal.aborted) setResponse({ request, error: String(error) });
    });
    return () => controller.abort();
  }, [request, attempt]);
  // Never show a previous app's or period's card while fetching the next one.
  const current = response?.request === request ? response : undefined;
  return {
    data: current?.data,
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
  const text = caption(card);
  const [width, height] = formats[design.format];
  useLayoutEffect(() => {
    const target = canvas.current!;
    draw(target, card, design);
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
    canvas.current?.toBlob(blob => {
      if (!blob) {
        setFeedback(t("PNG export failed. Please retry.", "导出失败，请重试。"));
        return;
      }
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.download = `appdials-${design.format.replace(":", "x")}.png`;
      link.href = url;
      link.click();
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
      <button className="btn primary" onClick={download}>
        {t("Download PNG", "下载 PNG")} <Icon name="upload" size={15} />
      </button>
    </div>
    {manual && <textarea readOnly aria-label={t("Caption", "分享文案")} rows={6}
      value={text} onFocus={e => e.target.select()} />}
    {feedback && <p role="status">{feedback}</p>}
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

interface Props { appKey: string; demo?: boolean }

function Editor({ app, apps, demo }: { app: BoardApp; apps: BoardApp[]; demo: boolean }) {
  const now = demo ? app.built_at?.slice(0, 10) ?? today() : today();
  const [story, setStory] = useState<Story>("month");
  const [month, setMonth] = useState((app.app?.data_through || now).slice(0, 7));
  const [year, setYear] = useState(now.slice(0, 4));
  const [from, setFrom] = useState(shift(now, -89));
  const [through, setThrough] = useState(now);
  const [releaseId, setReleaseId] = useState("");
  const [language, setLanguage] = useState<Language>(uiLanguage);
  const [primary, setPrimary] = useState<Field>("ios_downloads");
  const [identity, setIdentity] = useState(true);
  const [totals, setTotals] = useState(true);
  const [revenue, setRevenue] = useState(false);
  const [credit, setCredit] = useState(true);
  const [design, setDesign] = useState<Design>({ theme: "gradient", format: "1:1", accent: accents[0] });
  const portfolio = story === "portfolio";
  const releaseStory = story === "release";
  const custom = story === "milestone";
  const yearly = story === "year";
  const openSource = story === "github";
  const en = language === "en";
  const releaseData = useRequest(useMemo(() => releaseStory
    ? (signal: AbortSignal) => releases(app.key, demo, signal) : null, [releaseStory, app.key, demo]));
  const options = (releaseData.data ?? []).filter(item => item.date <= now).map(item => ({
    ...item, value: item.source + "/" + item.version,
    label: `${item.source === "ios" ? "iOS" : "Play"} · ${item.version} · ${item.date}`,
  }));
  const release = options.find(item => item.value === releaseId) ?? options[0];
  const start = custom ? from : yearly ? year + "-01-01" : releaseStory ? release?.date : month + "-01";
  const [monthYear, number] = month.split("-").map(Number);
  const monthEnd = new Date(Date.UTC(monthYear, number, 0)).toISOString().slice(0, 10);
  const boundary = custom ? through : yearly ? year + "-12-31"
    : releaseStory && start ? shift(start, 6) : monthEnd;
  const lastReport = app.app?.data_through;
  const limit = story === "month" && lastReport && lastReport.startsWith(month) && lastReport < now
    ? lastReport : now;
  const end = boundary > limit ? limit : boundary;
  const range = useMemo(() => start && end && start <= end ? period(start, end) : null, [start, end]);
  const valid = range && range.length <= 366 && start >= "2008-01-01";
  const data = useRequest(useMemo(() => valid
    ? (signal: AbortSignal) => series(portfolio ? apps : [app], range, demo, signal)
    : null, [valid, portfolio, apps, app, range, demo]));
  const available = useMemo(() => data.data && range ? metrics(data.data, range) : [], [data.data, range]);
  const visible = available.filter(item => {
    if (openSource) return item.field === "github_stars";
    if (releaseStory) {
      if (!item.field.startsWith(release?.source + "_")) return false;
    }
    return revenue || item.field !== "ios_proceeds_usd";
  });
  const lead = visible.find(item => item.field === primary) ?? visible[0];
  function makeCard(): Card | null {
    if (!lead || !range) return null;
    const stat = (metric: typeof lead) => formatStat(metric, range.length, language, totals);
    const primaryStat = stat(lead);
    const goal = custom ? milestone(lead, range, language, totals) : null;
    if (goal) primaryStat.delta = "";
    const details = custom ? [] : visible.filter(item => item !== lead).map(stat)
      .filter(item => item.amount || item.delta).slice(0, 3);
    const compared = [primaryStat, ...details].some(item => item.delta);
    const comparison = compared
      ? (en ? `vs. preceding ${range.length} days` : `对比前 ${range.length} 天`)
      : (en ? "Reported dates only" : "按已收报表统计");
    let title = stories[story][language];
    if (releaseStory && release && identity) title += " · " + release.version;
    return {
      name: identity ? (portfolio ? (en ? "My portfolio" : "我的应用") : app.name) : "",
      title, dates: range.start + " — " + range.end,
      primary: primaryStat, details, points: goal?.points ?? lead.points, comparison: goal?.note ?? comparison,
      attribution: credit ? (en ? "Made with AppDials" : "由 AppDials 生成") : "",
      demo: demo ? (en ? "Sample data" : "示例数据") : "",
    };
  }
  const card = makeCard();
  const periods = Array.from({ length: Number(now.slice(0, 4)) - 2007 }, (_, i) =>
    String(Number(now.slice(0, 4)) - i));
  const choices = (Object.keys(stories) as Story[]).filter(key => {
    if (key === "portfolio") return apps.length > 1;
    if (key === "github") return !!app.app?.main_repo;
    if (key === "release") return !!(app.app?.apple_id || app.app?.play_package);
    return true;
  });
  const failure = releaseStory && releaseData.error || data.error;
  const noRelease = releaseStory && releaseData.data && !release;
  const loading = releaseStory && !releaseData.data || valid && !data.data;
  const appLabel = portfolio ? t("Portfolio name", "作品集名称") : t("App name and icon", "应用名称与图标");
  const subtitle = custom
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
          <DateField aria-label={t("Start date", "开始日期")} value={from} min="2008-01-01" max={through || now} onChange={setFrom} />
          <span>–</span>
          <DateField aria-label={t("End date", "结束日期")} value={through} min={from || "2008-01-01"} max={now} onChange={setThrough} />
        </div> : <>
          <Select aria-label={t("Year", "年份")} value={yearly ? year : String(monthYear)}
            options={periods.map(value => ({ value, label: value }))} onChange={value => {
              if (yearly) setYear(value);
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
            }))} onChange={v => setMonth(monthYear + "-" + v.padStart(2, "0"))} />}
        </>}
      {visible.length > 1 && <Select aria-label={t("Main metric", "主指标")} value={lead.field}
        options={visible.map(({ field }) => ({ value: field, label: titles[field][uiLanguage] }))}
        onChange={v => setPrimary(v as Field)} />}
    </div>
    <div className="recap-grid">
      <section className="card recap-preview">
        {failure || (loading ? <p className="empty">{t("Preparing recap…", "正在生成成绩单…")}</p>
          : noRelease ? <p className="empty">{t("No published versions yet.", "暂无已发布版本。")}</p>
          : !valid ? <p role="alert">{t("Choose up to 366 days through today.", "请选择截至今天、最多 366 天的区间。")}</p>
          : card ? <Preview key={caption(card)} card={card} design={design} />
          : <p className="empty">{t("No visible metrics for these dates. Try another period or check your sharing options.",
            "所选日期暂无可显示指标，请更改周期或检查分享选项。")}</p>)}
      </section>
      <section className="card recap-editor">
        <h2>{t("Appearance", "外观")}</h2>
        <Appearance design={design} update={setDesign} identity={identity} />
        <div className="recap-buttons" role="group" aria-label={t("Card language", "卡片语言")}>
          {(["en", "zh"] as const).map(lang => <button key={lang} aria-pressed={language === lang}
            onClick={() => setLanguage(lang)}>{lang === "en" ? "English" : "简体中文"}</button>)}
        </div>
        <h2>{t("Include on card", "展示内容")}</h2>
        <label><input type="checkbox" checked={identity} onChange={e => setIdentity(e.target.checked)} />{appLabel}</label>
        <label><input type="checkbox" checked={totals} onChange={e => setTotals(e.target.checked)} />
          {t("Exact figures", "具体数值")}</label>
        {!openSource && (portfolio || app.app?.apple_id) && (!releaseStory || release?.source === "ios") &&
          <label><input type="checkbox" checked={revenue} onChange={e => setRevenue(e.target.checked)} />
            {t("iOS proceeds in USD", "iOS 开发者收益（美元）")}</label>}
        <label><input type="checkbox" checked={credit} onChange={e => setCredit(e.target.checked)} />
          {t("Made with AppDials", "由 AppDials 生成")}</label>
        <p>{subtitle}</p>
        {revenue && !openSource && <p>{t("Proceeds include only finalized purchase reports.", "收益仅计入已确认的购买报表。")}</p>}
      </section>
    </div>
  </section>;
}

export default function RecapPage({ appKey, demo = false }: Props) {
  const linked = useContext(AppsContext);
  const fallback = useRequest(useMemo(() => demo || linked.length ? null
    : (signal: AbortSignal) => api<BoardApp[]>("/api/boards/apps", { signal }), [demo, linked.length]));
  const apps = linked.length ? linked : fallback.data ?? [];
  const app = apps.find(item => item.key === appKey);
  if (fallback.error) return fallback.error;
  if (!demo && !linked.length && !fallback.data) return <p className="empty">{t("Loading…", "加载中…")}</p>;
  if (!app) return <p className="empty">{t("Select an app to create a recap.", "选择应用以创建成绩单。")}</p>;
  return <Editor key={app.key} app={app} apps={apps} demo={demo} />;
}
