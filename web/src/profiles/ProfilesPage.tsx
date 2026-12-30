import { useContext, useEffect, useState } from "react";
import { ApiError, del, get, put } from "../api";
import { Sparkline } from "../components/charts";
import { useConfirm } from "../components/controls";
import { DetailSkeleton } from "../components/Loading";
import { AppsContext } from "../data";
import { LanguageSwitch, locale, t } from "../i18n";
import type { BoardApp, Metrics } from "../types";
import "./profiles.css";

const labels = {
  downloads: t("iOS downloads", "iOS 首次下载"),
  installs: t("Play installs", "Play 安装"),
  proceeds: t("iOS proceeds · USD", "iOS 收益 · 美元"),
  play_proceeds: t("Play proceeds (30d USD)", "Play 近 30 天收益 (USD)"),
  active_subs: t("Active subscribers", "活跃付费订阅"),
  ios_rating: t("App Store rating", "App Store 评分"),
  play_rating: t("Google Play rating", "Google Play 评分"),
  stars: "GitHub Stars",
  github_views: t("GitHub views (14d)", "GitHub 近 14 天访问"),
};
type Metric = keyof typeof labels;
const keys = Object.keys(labels) as Metric[];
const OPT_IN_DEFAULT_OFF = new Set<Metric>(["proceeds", "play_proceeds", "active_subs"]);
const SPARK_COLOR: Partial<Record<Metric, string>> = {
  downloads: "var(--series-1)",
  installs: "var(--series-3)",
  proceeds: "var(--series-2)",
  play_proceeds: "var(--src-play)",
};
type Card = { value: number | null; values?: (number | null)[]; through?: string; days?: number };
type Release = { date: string; source: string; version: string };
type Details = { description: string; website: string | null };
type Content = { name: string; metrics: Partial<Record<Metric, Card>>; releases?: Release[] };
type Draft = Details & { metrics: Metric[]; releases: boolean };
type Editor = {
  revision: string;
  publication: (Draft & { slug: string }) | null;
  base: string;
  preview: Content;
};

function formatted(key: Metric, card: Card) {
  if (card.value === null) return "—";
  if (key === "proceeds" || key === "play_proceeds") {
    const sign = card.value < 0 ? "-" : "";
    return `${sign}$${Math.abs(card.value).toLocaleString(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  }
  if (key.endsWith("_rating")) return card.value.toFixed(2) + " ★";
  return card.value.toLocaleString(locale);
}

function ProfileView({ content }: { content: Content & Details }) {
  const { name, description, website, metrics, releases } = content;
  return <article className="pf-view">
    <header>
      <div className="pf-monogram" aria-hidden="true">{Array.from(name)[0]?.toUpperCase()}</div>
      <h1>{name}</h1>
      {description && <p>{description}</p>}
      {website && <a href={website} rel="noopener noreferrer" target="_blank">{t("Visit website", "访问官网")} ↗</a>}
    </header>
    <div className="pf-grid">
      {keys.map((key, index) => {
        const card = metrics[key];
        const color = SPARK_COLOR[key] ?? `var(--series-${(index % 3) + 1})`;
        return card && <div className="pf-stat" key={key}>
          <span>{labels[key]}</span>
          <strong>{formatted(key, card)}</strong>
          {card.values && <Sparkline values={card.values} color={color} />}
          {card.through && <small>{card.days}/30 {t("days through", "天有数据 · 截至")} {card.through}</small>}
          {!card.through && card.value !== null && key === "github_views" && <small>{t("14d total", "近 14 天合计")}</small>}
          {!card.through && card.value !== null && key === "active_subs" && <small>{t("Latest paid snapshot", "最新在订快照")}</small>}
          {card.value === null && <small>{t("Awaiting data", "等待数据")}</small>}
        </div>;
      })}
    </div>
    {releases && releases.length > 0 && <div className="pf-releases">
      <h2>{t("Recent releases", "近期版本")}</h2>
      {releases.map((row, index) => <div key={index}>
        <span>{row.source === "ios" ? "iOS" : "Google Play"}</span>
        <b>{row.version}</b><time>{row.date}</time>
      </div>)}
    </div>}
    <footer><a href="https://github.com/TNT-Likely/AppDials" target="_blank" rel="noreferrer">
      {t("Powered by AppDials", "由 AppDials 提供支持")} ↗</a></footer>
  </article>;
}

export function PublicProfile({ slug }: { slug: string }) {
  const [profile, setProfile] = useState<Content & Details>();
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    setProfile(undefined);
    setError("");
    get<Content & Details>("/api/public/" + encodeURIComponent(slug)).then(data => {
      if (active) setProfile(data);
    }).catch(() => {
      if (active) setError(t("This profile is unavailable.", "此公开主页暂不可用。"));
    });
    return () => { active = false; };
  }, [slug]);
  return <div className="pf-public">
    <div className="pf-bar"><LanguageSwitch /></div>
    {profile ? <ProfileView content={profile} /> : error ? <p className="empty">{error}</p> : <DetailSkeleton />}
  </div>;
}

async function demoEditor(app: BoardApp): Promise<Editor> {
  const { demoDaily, demoReleases } = await import("../demo/sample");
  const encoded = encodeURIComponent(app.key);
  const [rows, releaseRows, revenueBoard, playRevenueBoard, communityBoard] = await Promise.all([
    demoDaily(app.key) as Promise<Record<string, number | string | boolean | null>[]>,
    demoReleases(app.key),
    get<Partial<Metrics>>(`/api/boards/revenue?app=${encoded}`).catch(() => null),
    get<Partial<Metrics>>(`/api/boards/play-revenue?app=${encoded}`).catch(() => null),
    get<Partial<Metrics>>(`/api/boards/community?app=${encoded}`).catch(() => null),
  ]);
  function daily(field: string): Card {
    let last = rows.length - 1;
    while (last >= 0 && typeof rows[last][field] !== "number") last--;
    if (last < 0) return { value: null };
    const values = rows.slice(Math.max(0, last - 29), last + 1).map(row => {
      const value = row[field];
      return typeof value === "number" ? value : null;
    });
    const known = values.filter(n => n !== null);
    return { values, value: Math.round(known.reduce((sum, n) => sum + n, 0) * 100) / 100, days: known.length, through: String(rows[last].date) };
  }
  function playProceedsCard(): Card {
    const known = new Map<string, number>();
    for (const row of playRevenueBoard?.play_commerce?.daily ?? []) {
      const raw = row.proceeds_by_currency && "USD" in row.proceeds_by_currency
        ? row.proceeds_by_currency.USD
        : row.proceeds_usd;
      if (row.date && typeof raw === "number" && Number.isFinite(raw)) known.set(row.date, raw);
    }
    if (!known.size) return { value: null };
    const end = [...known.keys()].sort().at(-1)!;
    const endMs = Date.parse(end);
    const values = Array.from({ length: 30 }, (_, i) => {
      const day = new Date(endMs - (29 - i) * 86_400_000).toISOString().slice(0, 10);
      return known.get(day) ?? null;
    });
    const observed = values.filter((n): n is number => n !== null);
    return {
      values,
      value: Math.round(observed.reduce((sum, n) => sum + n, 0) * 100) / 100,
      days: observed.length,
      through: end,
    };
  }
  function latestInt<T extends { date?: string }>(items: T[] | undefined, pick: (item: T) => number | undefined): number | null {
    let latestDay = "";
    let latestVal: number | null = null;
    for (const item of items ?? []) {
      const val = pick(item);
      if (item.date && typeof val === "number" && Number.isFinite(val) && (!latestDay || item.date >= latestDay)) {
        latestDay = item.date;
        latestVal = Math.trunc(val);
      }
    }
    return latestVal;
  }
  const iosSubs = latestInt(revenueBoard?.apple_subscriptions?.daily, row => row.active_paid);
  const playSubs = latestInt(playRevenueBoard?.play_commerce?.subscriptions_daily, row => row.active);
  const activeSubsValue = iosSubs === null && playSubs === null ? null : (iosSubs ?? 0) + (playSubs ?? 0);
  const githubViews = communityBoard?.github_traffic?.views_14d;
  const metrics: Partial<Record<Metric, Card>> = {
    downloads: daily("ios_downloads"),
    installs: daily("play_installs"),
    proceeds: daily("ios_proceeds_usd"),
    play_proceeds: playProceedsCard(),
    active_subs: { value: activeSubsValue },
    ios_rating: { value: app.summary?.ios_rating ?? null },
    play_rating: { value: app.summary?.play_rating ?? null },
    stars: { value: app.summary?.stars ?? null },
    github_views: { value: typeof githubViews === "number" && Number.isFinite(githubViews) ? Math.trunc(githubViews) : null },
  };
  return { revision: "", publication: null, base: "", preview: {
    name: app.name, metrics, releases: releaseRows.slice(0, 6),
  } };
}

function ShareLinks({ editor }: { editor: Editor }) {
  const [copied, setCopied] = useState("");
  const [manual, setManual] = useState("");
  const publication = editor.publication;
  if (!publication) return null;
  const base = editor.base || location.origin;
  const link = base + "/#/public/" + publication.slug;
  async function copy(text: string) {
    setManual("");
    setCopied("");
    try {
      await navigator.clipboard.writeText(text);
      setCopied(text);
    } catch {
      setManual(text);
    }
  }
  const caption = (value: string, text: string) => copied === value ? t("Copied", "已复制") : text;
  return <section className="card pf-share">
    <div className="pf-actions">
      <a href={link} className="btn" target="_blank" rel="noreferrer">{t("View page", "打开主页")} ↗</a>
      <button className="btn" onClick={() => copy(link)}>{caption(link, t("Copy link", "复制链接"))}</button>
    </div>
    <h2>{t("Live badges", "动态徽章")}</h2>
    <p className="hint">{t("Use a publicly reachable server for README badges. External sites may cache images.",
      "README 徽章需要公网可访问的服务地址，外部站点可能缓存图片。")}</p>
    {keys.filter(key => publication.metrics.includes(key)).map(key => {
      const path = "/api/public/" + publication.slug + "/badges/" + key + ".svg";
      const markdown = `[![${labels[key]}](${base + path})](${link})`;
      return <div className="pf-badge" key={key}>
        <img src={path + "?v=" + editor.revision} alt={labels[key]} />
        <button className="btn" onClick={() => copy(base + path)}>{caption(base + path, t("Copy URL", "复制地址"))}</button>
        <button className="btn" onClick={() => copy(markdown)}>{caption(markdown, t("Copy Markdown", "复制 Markdown"))}</button>
      </div>;
    })}
    {manual && <textarea readOnly aria-label={t("Copy manually", "手动复制")} value={manual} autoFocus onFocus={e => e.currentTarget.select()} />}
  </section>;
}

function ProfileEditor({ appKey, demo }: { appKey: string; demo: boolean }) {
  const apps = useContext(AppsContext);
  const sample = demo ? apps.find(a => a.key === appKey) : undefined;
  const confirm = useConfirm();
  const url = "/api/profiles?app=" + encodeURIComponent(appKey);
  const [editor, setEditor] = useState<Editor>();
  const [draft, setDraft] = useState<Draft>({ description: "", website: "", releases: false, metrics: [] });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);
  useEffect(() => {
    let active = true;
    if (demo && !sample) return;
    const loading = sample ? demoEditor(sample) : get<Editor>(url);
    loading.then(data => {
      if (!active) return;
      setEditor(data);
      const saved = data.publication;
      setDraft({ description: saved?.description ?? "", website: saved?.website ?? "", releases: saved?.releases ?? demo,
        metrics: saved?.metrics ?? (demo ? keys.filter(k => !OPT_IN_DEFAULT_OFF.has(k) && data.preview.metrics[k]?.value != null) : []) });
      setError("");
    }).catch(() => {
      if (active) setError(t("Could not load profile.", "加载主页失败。"));
    });
    return () => { active = false; };
  }, [url, demo, sample, reload]);

  async function save(revoke: boolean) {
    if (demo || !editor || busy) return;
    const action = revoke ? t("Unpublish", "撤销发布") : editor.publication ? t("Update page", "更新主页") : t("Publish", "发布");
    if (!await confirm({ title: action, action, message: revoke
      ? t("The current link and badges will stop working. Publishing again creates a new link.",
        "当前链接和徽章会立即失效，再次发布会生成新链接。")
      : t("Anyone with the link can see this preview, including daily trends and future updates. Check the selected data before publishing.",
        "所有获得链接的人都能看到预览中的内容，包括每日趋势及后续更新，请核对所选数据。") })) return;
    setBusy(true);
    try {
      const result = revoke ? await del<Editor>(url + "&revision=" + editor.revision)
        : await put<Editor>(url, { ...draft, revision: editor.revision, website: draft.website?.trim() || null });
      setEditor(result);
      setError("");
    } catch (e) {
      setError(e instanceof ApiError && e.status === 409
        ? t("Profile changed. Reload before editing.", "主页已更改，请重新加载后编辑。")
        : t("Could not save. Check the website URL and retry.", "保存失败，请检查网址并重试。"));
    } finally {
      setBusy(false);
    }
  }

  const warning = error && <div role="alert">{error} <button className="btn" onClick={() => setReload(reload + 1)}>
    {t("Reload", "重新加载")}</button></div>;
  if (!editor) return warning || <DetailSkeleton />;
  const website = draft.website?.trim() || "";
  const parsed = /^https:\/\//i.test(website) && URL.canParse(website) ? new URL(website) : null;
  const valid = !website || (parsed?.protocol === "https:" && !parsed.username && !parsed.password);
  const preview = { ...editor.preview, description: draft.description, website: valid ? website : null,
    metrics: Object.fromEntries(draft.metrics.map(key => [key, editor.preview.metrics[key]])),
    releases: draft.releases ? editor.preview.releases : undefined };
  return <div className="pf-layout">
    <section className="card pf-editor">
      <h2>{t("Public profile", "公开主页")} · {demo ? t("Demo", "演示") : editor.publication ? t("Published", "已发布") : t("Private", "私密")}</h2>
      <p className="hint">{demo ? t("Try the preview with sample data. Publishing is disabled.", "使用示例数据体验预览，演示模式无法发布。")
        : t("The app name and selected data will be public. Trends show 30 calendar days ending on each metric’s latest report.",
          "应用名称和选中的信息将公开。趋势展示截至最新报表日期的 30 个自然日内的每日数值。")}</p>
      <fieldset disabled={busy}>
        <label>{t("Description", "简介")}<textarea rows={3} maxLength={200} value={draft.description}
          onChange={e => setDraft({ ...draft, description: e.target.value })} /></label>
        <label>{t("Website (optional)", "官网（可选）")}<input type="url" placeholder="https://" value={draft.website ?? ""}
          onChange={e => setDraft({ ...draft, website: e.target.value })} /></label>
        {!valid && <small role="alert">{t("Enter an HTTPS link without credentials.", "请填写不含登录凭据的 HTTPS 链接。")}</small>}
        <h3>{t("Visible metrics", "公开指标")}</h3>
        {keys.map(key => {
          const checked = draft.metrics.includes(key);
          return <label className="pf-choice" key={key}>
            <input type="checkbox" checked={checked} onChange={() => setDraft({ ...draft,
              metrics: checked ? draft.metrics.filter(k => k !== key) : [...draft.metrics, key] })} />
            {labels[key]}
          </label>;
        })}
        <label className="pf-choice"><input type="checkbox" checked={draft.releases}
          onChange={() => setDraft({ ...draft, releases: !draft.releases })} />
          {t("Recent releases", "近期版本")}</label>
        {!demo && <div className="pf-actions">
          <button className="btn primary" disabled={!valid || !draft.metrics.length} onClick={() => save(false)}>
            {editor.publication ? t("Update page", "更新主页") : t("Publish", "发布")}</button>
          {editor.publication && <button className="btn danger" onClick={() => save(true)}>{t("Unpublish", "撤销发布")}</button>}
        </div>}
      </fieldset>
      {warning}
    </section>
    <div className="pf-preview">
      <section className="card">
        <h2>{t("Visitor preview", "访客预览")}</h2>
        {!draft.metrics.length && <p className="hint">{t("Select at least one metric to publish.", "选择至少一个指标即可发布。")}</p>}
        <ProfileView content={preview} />
      </section>
      <ShareLinks key={editor.revision} editor={editor} />
    </div>
  </div>;
}

export default function ProfilesPage({ appKey, demo = false }: { appKey: string; demo?: boolean }) {
  return <ProfileEditor key={appKey} appKey={appKey} demo={demo} />;
}
