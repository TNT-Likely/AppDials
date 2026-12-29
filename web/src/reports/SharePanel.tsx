import { demo } from "../demo/mode";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { ApiError, del, get, post, put } from "../api";
import { Select, useConfirm } from "../components/controls";
import { DetailSkeleton, Skeleton, StaleOverlay } from "../components/Loading";
import { locale, t } from "../i18n";
import type { Report } from "./ReportsPage";
import "./sharing.css";

const endpoint = "/api/reports/shares";
const language = t("en", "zh");
const durations = [1, 7, 30, 90].map(days => ({
  value: days, label: t(`${days} ${days === 1 ? "day" : "days"}`, `${days} 天`),
}));
const formatTime = (value: string) => new Date(value).toLocaleString(locale, {
  dateStyle: "medium", timeStyle: "short",
});

interface ReportLink {
  id: string;
  name: string;
  subscription_id: number | null;
  period: string;
  created_at: string;
  expires_at: string;
  sections: string[];
  include_trends: boolean;
  url: string;
}

interface Access {
  links: ReportLink[];
  legacy_until: string | null;
}

interface ShareProps {
  report: Report;
  preview: (data: Report) => ReactNode;
}

interface Preview {
  revision: string;
  report: Report;
}

export default function SharePanel({ report, preview }: ShareProps) {
  const [manage, setManage] = useState(false);
  const [created, setCreated] = useState<ReportLink | null>(null);
  const [saving, setSaving] = useState(false);

  return (
    <>
      <div className="share-header">
        <h2>{report.app_name}{!manage && ` · ${report.period}`}</h2>
        <span className="rc-seg">
          <button className={!manage ? "active" : ""} aria-pressed={!manage}
            onClick={() => { setManage(false); setCreated(null); }}>{t("New link", "新建链接")}</button>
          <button className={manage ? "active" : ""} aria-pressed={manage} disabled={saving}
            onClick={() => setManage(true)}>{t("Active links", "有效链接")}</button>
        </span>
      </div>
      {manage
        ? <ActiveLinks app={report.app} created={created} />
        : <ShareEditor report={report} preview={preview} saving={saving} setSaving={setSaving}
            onCreated={link => { setCreated(link); setManage(true); }} />}
    </>
  );
}

function ShareEditor({ report, preview, saving, setSaving, onCreated }: ShareProps & {
  saving: boolean;
  setSaving: (value: boolean) => void;
  onCreated: (link: ReportLink) => void;
}) {
  const fields = report.share_fields ?? [];
  const [sections, setSections] = useState(() => fields.filter(field => field.selected).map(field => field.key));
  const [trends, setTrends] = useState(false);
  const [days, setDays] = useState("7");
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const canShowTrends = fields.some(field => field.trends && sections.includes(field.key));
  const selection = useMemo(() => ({
    app: report.app, cadence: report.cadence, period: report.period,
    sections, include_trends: canShowTrends && trends,
  }), [report, sections, canShowTrends, trends]);
  const [result, setResult] = useState<(Preview & { selection: typeof selection }) | null>(null);
  const [refresh, setRefresh] = useState(0);
  const ready = result?.selection === selection;

  useEffect(() => { setError(""); }, [selection]);

  useEffect(() => {
    if (!selection.sections.length) return;
    let active = true;
    const timer = setTimeout(() => {
      post<Preview>(`${endpoint}/preview?lang=${language}`, selection).then(
        data => { if (active) setResult({ selection, ...data }); },
        (e: Error) => { if (active) setError(e.message); },
      );
    }, 120);
    return () => { active = false; clearTimeout(timer); };
  }, [selection, refresh]);

  async function create() {
    if (!ready) return;
    setSaving(true);
    setError("");
    try {
      const link = await post<ReportLink>(`${endpoint}?lang=${language}`, {
        ...selection, days: Number(days), name, preview_revision: result.revision,
      });
      onCreated(link);
    } catch (e) {
      setError((e as Error).message);
      if (e instanceof ApiError && e.status === 409) {
        setResult(null);
        setRefresh(count => count + 1);
      }
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <section className="card share-editor">
        <h2>{t("Shared sections", "分享内容")}</h2>
        <p className="hint">
          {t("Anyone with the link can read this snapshot until it expires or you revoke it.",
             "拿到链接的人都可查看这份快照，直到链接到期或被撤销。")}
        </p>
        <div className="share-fields">
          {fields.map(field => (
            <label key={field.key}>
              <input type="checkbox" checked={sections.includes(field.key)} disabled={saving}
                onChange={e => setSections(e.target.checked
                  ? [...sections, field.key] : sections.filter(key => key !== field.key))} />
              {field.key === "play_store"
                ? t("Android · Store, stability and review counts", "Android · 商店、稳定性与评论数")
                : field.title}
            </label>
          ))}
        </div>
        {canShowTrends && (
          <label className="share-trends">
            <input type="checkbox" checked={trends} disabled={saving} onChange={e => setTrends(e.target.checked)} />
            {report.cadence === "weekly"
              ? t("Include 8-week trends for selected metrics", "附上已选指标近 8 周趋势")
              : t("Include 6-month trends for selected metrics", "附上已选指标近 6 个月趋势")}
          </label>
        )}
        <div className="share-form">
          <label>{t("Private label (optional)", "私密标记（选填）")}
            <input className="ui-field" maxLength={80} value={name} disabled={saving}
              placeholder={t("Team update", "团队同步")} onChange={e => setName(e.target.value)} />
          </label>
          <div>
            <span>{t("Expires in", "有效期")}</span>
            <Select aria-label={t("Expires in", "有效期")} value={days} options={durations}
              disabled={saving} onChange={setDays} />
          </div>
          <button className="btn primary" disabled={demo || !ready || saving} onClick={create}>
            {demo ? t("Preview only", "仅供预览") : saving ? t("Creating…", "创建中…") : t("Create link", "创建链接")}
          </button>
        </div>
        {error && <p className="share-error" role="alert">
          {error}
          {!ready && sections.length > 0 && <button className="btn" onClick={() => {
            setError("");
            setRefresh(count => count + 1);
          }}>{t("Retry", "重试")}</button>}
        </p>}
      </section>
      <div className="share-preview">
        <h3>{t("Recipient preview", "收件人预览")}</h3>
        {!sections.length
          ? <p className="empty">{t("Choose a section to share.", "请至少选择一项分享内容。")}</p>
          : result
            ? <StaleOverlay loading={!ready && !error}>{preview(result.report)}</StaleOverlay>
            : !error && <DetailSkeleton />}
      </div>
    </>
  );
}

function ActiveLinks({ app, created }: { app: string; created: ReportLink | null }) {
  const confirm = useConfirm();
  const [access, setAccess] = useState<Access | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState(created ? t("Link created.", "链接已创建。") : "");
  const [manual, setManual] = useState("");
  useEffect(() => {
    let active = true;
    get<Access>(`${endpoint}?app=${encodeURIComponent(app)}&lang=${language}`).then(
      data => { if (active) setAccess(data); },
      (e: Error) => { if (active) setError(e.message); },
    );
    return () => { active = false; };
  }, [app]);

  async function copy(link: ReportLink) {
    const url = link.url.startsWith("#") ? `${location.origin}${location.pathname}${link.url}` : link.url;
    setFeedback("");
    setManual("");
    try {
      await navigator.clipboard.writeText(url);
      setFeedback(t("Link copied.", "链接已复制。"));
    } catch {
      // The clipboard is unavailable on plain HTTP installations.
      setManual(url);
    }
  }

  async function revoke(link: ReportLink) {
    if (!access || !await confirm({
      title: t("Revoke link?", "撤销此链接？"),
      message: t(`Recipients will lose access to ${link.name || link.period} immediately.`,
                 `收件人将立即失去对「${link.name || link.period}」的访问权限。`),
      action: t("Revoke", "撤销"),
    })) return;
    setBusy(true);
    setError("");
    setManual("");
    setFeedback("");
    try {
      await del(`${endpoint}/${link.id}`);
      setAccess({ ...access, links: access.links.filter(item => item.id !== link.id) });
      setFeedback(t("Link revoked.", "链接已撤销。"));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function changeLegacy(value: string) {
    const days = Number(value);
    if (!access || !await confirm({
      title: t("Update older links for all apps?", "更改所有应用的旧链接？"),
      message: days
        ? t(`All links from before 0.8 will work for the next ${days} days, including disabled links.`,
            `所有 0.8 之前的链接将在接下来 ${days} 天内可用，包括之前已停用的旧链接。`)
        : t("All links from before 0.8 will stop working immediately.", "所有 0.8 之前的链接将立即失效。"),
      action: t("Apply", "应用"),
    })) return;
    setBusy(true);
    setError("");
    setFeedback("");
    try {
      const update = await put<Pick<Access, "legacy_until">>(`${endpoint}/legacy`, { days });
      setAccess({ ...access, ...update });
      setFeedback(t("Older links updated.", "旧链接设置已更新。"));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card share-manager">
      {error && <p role="alert" className="share-error">{error}</p>}
      {feedback && <p role="status" className="share-feedback">{feedback}</p>}
      {manual && <div className="report-share-fallback">
        <label htmlFor="report-link">{t("Select and copy the link.", "选中并复制链接。")}</label>
        <input id="report-link" readOnly value={manual} onFocus={e => e.target.select()} />
      </div>}
      {!access && !error && (
        <div className="ad-skel-col" aria-busy="true" aria-label={t("Loading links…", "正在读取链接…")}>
          {[0, 1].map(i => (
            <div className="share-entry" key={i}>
              <div className="share-detail ad-skel-col">
                <Skeleton width="42%" height={16} />
                <Skeleton width="68%" height={12} />
                <Skeleton width="54%" height={12} />
              </div>
              <div className="share-buttons">
                <Skeleton width={88} height={32} radius={10} />
                <Skeleton width={68} height={32} radius={10} />
              </div>
            </div>
          ))}
        </div>
      )}
      {access && <>
        {!access.links.length && <p className="empty">{t("No active links for this app.", "此应用暂无有效链接。")}</p>}
        {access.links.map(link => (
          <div className="share-entry" key={link.id}>
            <div className="share-detail">
              <strong>{link.period}{link.name && ` · ${link.name}`}</strong>
              {link.subscription_id && <span className="src-chip">{t("Subscription", "订阅")}</span>}
              <p>{t("Created", "创建于")} {formatTime(link.created_at)} · {t("Expires", "到期时间")} {formatTime(link.expires_at)}</p>
              <p>{link.sections.join(" · ")}{link.include_trends && t(" · Trends", " · 趋势")}</p>
            </div>
            <div className="share-buttons">
              <button className="btn" disabled={busy} onClick={() => copy(link)}>{t("Copy link", "复制链接")}</button>
              <button className="btn danger" disabled={busy} onClick={() => revoke(link)}>{t("Revoke", "撤销")}</button>
            </div>
          </div>
        ))}
        <div className="share-legacy">
          <div className="share-detail">
            <strong>{t("Links from before 0.8 · All apps", "0.8 之前的链接 · 所有应用")}</strong>
            <p>{access.legacy_until
              ? t(`Summary access until ${formatTime(access.legacy_until)}`, `汇总访问权限有效至 ${formatTime(access.legacy_until)}`)
              : t("Disabled", "已停用")}</p>
          </div>
          <Select aria-label={t("Older links", "旧链接访问权限")} value="" disabled={busy}
            options={[
              { value: "", label: t("Change access", "调整访问权限"), disabled: true },
              { value: "0", label: t("Disable now", "立即停用"), disabled: !access.legacy_until },
              ...durations,
            ]} onChange={changeLegacy} />
        </div>
      </>}
    </section>
  );
}
