import { useContext, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError, api, put } from "../api";
import { AppsContext } from "../data";
import { t } from "../i18n";
import { Select } from "../components/controls";
import { Icon } from "../components/Icon";
import { InboxSkeleton, StaleOverlay } from "../components/Loading";
import { InfoTip } from "../components/ui";
import "./inbox.css";

const pageSize = 20;
const statuses = {
  open: t("Open", "待处理"), later: t("Later", "稍后处理"), done: t("Done", "已处理"), all: t("All", "全部"),
};
type Status = keyof typeof statuses;
interface Review {
  id: string;
  app: string;
  name: string;
  source: "ios" | "play";
  external_id: string;
  date: string;
  title: string;
  text: string;
  version: string;
  build: string;
  rating: number | null;
  language: string;
  territory: string;
  responded: boolean;
  reply: string;
  state: Exclude<Status, "all">;
  snoozed_until: string | null;
  fixed_in: string;
  tags: string[];
  revision: number;
}
interface Results {
  today: string;
  counts: Record<Status, number>;
  languages: string[];
  versions: string[];
  tags: string[];
  items: Review[];
}

const sources = [
  { value: "ios", label: "App Store" }, { value: "play", label: "Google Play" },
];
const ratings = [
  { value: "low", label: t("1–2 stars", "1–2 星") },
  ...[5, 4, 3, 2, 1].map(n => ({ value: String(n), label: t(`${n} ★`, `${n} 星`) })),
];
const values = (items: string[]) => items.map(value => ({ value, label: value }));

function ReviewRow({ review, today, refresh }: { review: Review; today: string; refresh: () => void }) {
  const [tags, setTags] = useState(review.tags.join(", "));
  const [fixedIn, setFixedIn] = useState(review.fixed_in);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(false);
  const [stale, setStale] = useState(false);
  const query = new URLSearchParams({ app: review.app });
  const date = review.date || "—";
  const version = review.build && review.build !== review.version
    ? `${review.version} (${review.build})` : review.version;

  async function save(state: Review["state"]) {
    const labels = [...new Set(tags.split(/[,，]/).map(tag => tag.trim()).filter(Boolean))];
    if (labels.length > 8 || labels.some(tag => tag.length > 32)) {
      setError(t("Use up to 8 tags of 32 characters each.", "最多 8 个标签，每个不超过 32 个字符。"));
      return;
    }
    const tomorrow = new Date(Date.parse(today) + 86400000).toISOString().slice(0, 10);
    setBusy(true);
    setError("");
    try {
      await put("/api/inbox", {
        app: review.app, external_id: review.external_id, source: review.source, id: review.id,
        revision: review.revision, tags: labels, fixed_in: fixedIn.trim(), state,
        snoozed_until: state === "later" ? review.snoozed_until ?? tomorrow : null,
      });
      setEditing(false);
      refresh();
    } catch (e) {
      const conflict = e instanceof ApiError && (e.status === 404 || e.status === 409);
      setStale(conflict);
      setError(conflict ? t("This review has changed.", "这条评论已更新。") : (e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <article className="inbox-review">
    <div className="inbox-origin">
      <Link to={`/${review.source === "ios" ? "reputation" : "play-ratings"}?${query}`}>{review.name}</Link>
      <span className={`src-chip ${review.source}`}>{review.source === "ios" ? "iOS" : "Play"}</span>
      <span className="inbox-meta">{[date, version, review.territory, review.language].filter(Boolean).join(" · ")}</span>
    </div>
    <div className="inbox-content">
      <div className="inbox-line">
        {review.rating && <span className={`inbox-rating${review.rating <= 2 ? " low" : ""}`}>★ {review.rating}</span>}
        <strong>{review.title || (!review.text && t("Rating only", "仅评分"))}</strong>
        <span className="inbox-meta">{review.responded ? t("Store reply sent", "商店已回复") : t("No store reply", "商店未回复")}</span>
      </div>
      {review.text && <p>{review.text}</p>}
      {review.reply && <blockquote>{review.reply}</blockquote>}
      <div className="inbox-line">
        {review.state === "later" && <span className="inbox-meta">
          {t(`Returns ${review.snoozed_until} UTC`, `于 ${review.snoozed_until}（UTC）回到待处理`)}
        </span>}
        {review.state === "done" && <span className="inbox-done"><Icon name="check" size={14} />{statuses.done}</span>}
        {review.tags.map(tag => <span className="inbox-tag" key={tag}>{tag}</span>)}
        {review.fixed_in && <span className="inbox-tag">{t("Fixed in ", "修复版本 ")}{review.fixed_in}</span>}
        <button className="inbox-edit" aria-expanded={editing} onClick={() => setEditing(!editing)}>
          {t("Tags & fix version", "标签与修复版本")} <Icon name="chevron" size={13} />
        </button>
      </div>
      {editing && <form className="inbox-editor" onSubmit={e => { e.preventDefault(); void save(review.state); }}>
        <label>{t("Tags", "标签")}<input value={tags} onChange={e => setTags(e.target.value)}
          placeholder={t("Separate with commas", "用逗号分隔")} maxLength={272} disabled={busy} /></label>
        <label>{t("Fixed in", "修复版本")}<input value={fixedIn} onChange={e => setFixedIn(e.target.value)}
          maxLength={80} disabled={busy} /></label>
        <button className="btn primary" disabled={busy || stale}>{t("Save", "保存")}</button>
      </form>}
      {error && <p role="alert">{error} {stale && <button className="btn" onClick={refresh}>{t("Reload", "重新加载")}</button>}</p>}
    </div>
    <div className="inbox-actions">
      {review.state === "open" && <button className="btn" disabled={busy || stale} onClick={() => save("later")}>
        <Icon name="clock" size={14} />{t("Tomorrow", "明天处理")}
      </button>}
      {review.state !== "open" && <button className="btn" disabled={busy || stale} onClick={() => save("open")}>
        {t("Reopen", "重新打开")}
      </button>}
      {review.state !== "done" && <button className="btn" disabled={busy || stale} onClick={() => save("done")}>
        <Icon name="check" size={14} />{t("Mark done", "标记已处理")}
      </button>}
    </div>
  </article>;
}

export default function ReviewInbox() {
  const apps = useContext(AppsContext);
  const [url, setParams] = useSearchParams();
  const params = new URLSearchParams(url);
  const requested = params.get("state");
  if (requested !== null && !Object.hasOwn(statuses, requested)) params.delete("state");
  const start = Number(params.get("offset"));
  if (!Number.isSafeInteger(start) || start < pageSize) params.delete("offset");
  else params.set("offset", String(start - start % pageSize));
  const status = (params.get("state") ?? "open") as Status;
  const offset = Number(params.get("offset"));
  const key = params.toString();
  useEffect(() => {
    if (key !== url.toString()) setParams(key, { replace: true });
  }, [key, url, setParams]);
  const [search, setSearch] = useState(params.get("q") ?? "");
  const [more, setMore] = useState(() => ["version", "tag", "language", "days", "reply"].some(key => params.has(key)));
  const [revision, setRevision] = useState(0);
  const [response, setResponse] = useState<{ key: string; revision: number; result?: Results; error?: string }>();
  const [lastResult, setLastResult] = useState<Results>();
  const current = response?.key === key && response?.revision === revision ? response : undefined;
  const isFetching = !current;
  const result = current?.result ?? lastResult;
  const error = current?.error;
  const refresh = () => setRevision(value => value + 1);
  useEffect(() => {
    const controller = new AbortController();
    const query = new URLSearchParams(key);
    query.set("limit", String(pageSize));
    api<Results>(`/api/inbox?${query}`, { signal: controller.signal }).then(data => {
      if (controller.signal.aborted) return;
      if (offset && !data.items.length) {
        query.delete("limit");
        query.set("offset", String(Math.max(0, Math.floor((data.counts[status] - 1) / pageSize) * pageSize)));
        setParams(query, { replace: true });
      } else {
        setLastResult(data);
        setResponse({ key, revision, result: data });
      }
    }).catch((e: Error) => {
      if (!controller.signal.aborted) setResponse({ key, revision, error: e.message });
    });
    return () => controller.abort();
  }, [key, revision, offset, status, setParams]);

  function update(field: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(field, value);
    else next.delete(field);
    if (field !== "offset") next.delete("offset");
    if (field === "source" || field === "app") {
      for (const name of ["version", "language", "tag"]) next.delete(name);
    }
    setParams(next, { replace: field === "q" });
  }

  const keyword = params.get("q") ?? "";
  useEffect(() => { setSearch(keyword); }, [keyword]);
  useEffect(() => {
    if (search === keyword) return;
    const id = setTimeout(() => update("q", search), 275);
    return () => clearTimeout(id);
  }, [search, keyword, key]);

  function filter(field: string, label: string, options: { value: string; label: string }[]) {
    const value = params.get(field) ?? "";
    const missing = value && !options.some(o => o.value === value);
    return <Select value={value} aria-label={label} onChange={v => update(field, v)}
      options={[{ value: "", label }, ...options, ...(missing ? [{ value, label: value }] : [])]} />;
  }

  const total = result?.counts[status] ?? 0;
  const filtered = [...params.keys()].some(name => !["state", "offset"].includes(name));
  return <section className="card inbox">
    <div className="inbox-tools">
      <div className="inbox-tools-main">
        <div className="rc-seg" role="group" aria-label={t("Local status", "本地状态")}>
          {(Object.keys(statuses) as Status[]).map(tab => (
            <button key={tab} className={status === tab ? "active" : ""} aria-pressed={status === tab}
              onClick={() => update("state", tab)}>
              {statuses[tab]} {result && <span>{result.counts[tab]}</span>}
            </button>
          ))}
        </div>
        <InfoTip
          label={t("About review status", "关于评论状态")}
          text={t("Status and tags are saved locally. Store replies sync with reviews.",
            "处理状态和标签保存在本地。商店回复随评论同步。")}
        />
      </div>
      <label className="inbox-search">
        <Icon name="search" />
        <input type="search" value={search} onChange={e => setSearch(e.target.value)}
          aria-label={t("Search reviews", "搜索评论")} placeholder={t("Search reviews", "搜索评论")} />
      </label>
    </div>
    <div className="inbox-filters">
      {filter("app", t("All apps", "全部应用"), apps.map(app => ({ value: app.key, label: app.name })))}
      {filter("source", t("Both stores", "全部商店"), sources)}
      {filter("rating", t("All ratings", "全部星级"), ratings)}
      <button className="btn" aria-expanded={more} onClick={() => setMore(!more)}>
        {t("Filters", "更多筛选")} <Icon name="chevron" size={13} />
      </button>
      {filtered && <button className="inbox-edit" onClick={() => {
        setSearch(""); setParams({ state: status });
      }}>{t("Clear filters", "清空筛选")}</button>}
    </div>
    {more && <div className="inbox-filters">
      {filter("reply", t("Store reply", "商店回复"), [
        { value: "yes", label: t("Replied", "已回复") }, { value: "no", label: t("Unanswered", "未回复") },
      ])}
      {filter("days", t("All dates", "全部日期"), [7, 30, 90].map(n => ({
        value: String(n), label: t(`Last ${n} days`, `近 ${n} 天`),
      })))}
      {filter("version", t("All versions", "全部版本"), values(result?.versions ?? []))}
      {filter("language", t("All languages", "全部语言"), values(result?.languages ?? []))}
      {filter("tag", t("All tags", "全部标签"), values(result?.tags ?? []))}
    </div>}
    {error ? <p role="alert" className="inbox-list">{error} <button className="btn" onClick={() => {
      setParams({}); refresh();
    }}>{t("Reset and retry", "重置并重试")}</button></p> : !result ? (
      <div className="inbox-list">
        <InboxSkeleton rows={5} />
      </div>
    ) : (
      <StaleOverlay loading={isFetching} className="inbox-list">
        {result.items.map(review => <ReviewRow key={JSON.stringify([review.app, review.source, review.external_id, review.id, review.revision])}
          review={review} today={result.today} refresh={refresh} />)}
        {!total && !isFetching && <p className="empty">{t("No reviews in this view.", "当前条件下没有评论。")}</p>}
        {total > pageSize && offset < total && <div className="inbox-pages">
          <button className="btn" disabled={!offset || isFetching} onClick={() => update("offset", String(offset - pageSize))}>
            {t("Previous", "上一页")}
          </button>
          <span>{offset + 1}–{Math.min(total, offset + pageSize)} / {total}</span>
          <button className="btn" disabled={offset + pageSize >= total || isFetching} onClick={() => update("offset", String(offset + pageSize))}>
            {t("Next", "下一页")}
          </button>
        </div>}
      </StaleOverlay>
    )}
  </section>;
}
