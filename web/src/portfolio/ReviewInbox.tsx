import { useCallback, useContext, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError, api, get, post, put } from "../api";
import { AppsContext } from "../data";
import { demo } from "../demo/mode";
import { t } from "../i18n";
import { Select } from "../components/controls";
import { Icon } from "../components/Icon";
import { InboxSkeleton, StaleOverlay } from "../components/Loading";
import { Drawer, InfoTip } from "../components/ui";
import "./inbox.css";

const pageSize = 20;
const PLAY_REPLY_MAX = 350;
const IOS_REPLY_MAX = 5970;
const MAX_TEMPLATES = 20;
const EMAIL_RE = /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g;

const statuses = {
  open: t("Open", "待处理"), later: t("Later", "稍后处理"), done: t("Done", "已处理"), all: t("All", "全部"),
};
type Status = keyof typeof statuses;
interface Review {
  id: string;
  app: string;
  app_key?: string;
  name: string;
  source: "ios" | "play";
  external_id: string;
  review_id?: string;
  external_review_id?: string;
  response_id?: string | null;
  date: string;
  title: string;
  text: string;
  version: string;
  build: string;
  rating: number | null;
  language: string;
  territory: string;
  device?: string;
  responded: boolean;
  reply: string;
  reply_text?: string;
  response_date?: string;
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
interface ReplyTemplate {
  id: string;
  title: string;
  body: string;
}
interface ReplySuccess {
  ok: boolean;
  app: string;
  app_key?: string;
  source: "ios" | "play";
  external_id: string;
  id: string;
  review_id?: string;
  responded: boolean;
  reply: string;
  reply_text?: string;
  response_id?: string | null;
  response_date?: string | null;
}
interface IssueDraftResponse {
  created: false;
  repo: string | null;
  title: string;
  body: string;
  labels: string[];
  create_url: string | null;
  can_create_direct: boolean;
}
interface IssueCreatedResponse {
  created: true;
  repo: string;
  number: number;
  url: string;
  title: string;
}

const DEFAULT_TEMPLATES: ReplyTemplate[] = [
  {
    id: "thanks",
    title: "感谢支持 / Thank you",
    body: "感谢您的支持与好评！我们会继续打磨体验，欢迎随时反馈建议。\nThank you for your support! We'll keep improving the app.",
  },
  {
    id: "fixed",
    title: "已修复 / Fixed in update",
    body: "感谢反馈！我们已在新版本中修复了该问题，请更新后重试；如仍有异常欢迎随时告知。\nThanks for reporting! This issue has been fixed in the latest update—please update and try again.",
  },
  {
    id: "investigating",
    title: "排查中 / Investigating",
    body: "感谢反馈，非常抱歉带来不便！我们正在定位该问题，如方便请提供触发步骤或设备型号以便尽快修复。\nSorry for the trouble! We're investigating this issue and will work on a fix soon.",
  },
  {
    id: "feature",
    title: "需求已记录 / Feature noted",
    body: "感谢您的建议！我们已记录到后续规划中，会在后续版本评估支持。\nThanks for the suggestion! We've logged your feedback for future updates.",
  },
];

const sources = [
  { value: "ios", label: "App Store" }, { value: "play", label: "Google Play" },
];
const ratings = [
  { value: "low", label: t("1–2 stars", "1–2 星") },
  ...[5, 4, 3, 2, 1].map(n => ({ value: String(n), label: t(`${n} ★`, `${n} 星`) })),
];
const values = (items: string[]) => items.map(value => ({ value, label: value }));

function errorText(err: unknown) {
  return err instanceof Error ? err.message : String(err);
}

function redactEmails(text: string) {
  return text.replace(EMAIL_RE, "[redacted-email]").trim();
}

function formatVersion(review: Review) {
  return review.build && review.build !== review.version
    ? `${review.version} (${review.build})`
    : review.version;
}

function parseLabels(raw: string): string[] {
  return [...new Set(raw.split(/[,，]/).map(item => item.trim()).filter(Boolean))];
}

function buildPrefilledIssueUrl(
  draft: IssueDraftResponse | null,
  title: string,
  body: string,
  labels: string[],
): string | null {
  if (!draft) return null;
  const base = draft.repo ? `https://github.com/${draft.repo}/issues/new` : draft.create_url;
  if (!base) return null;
  try {
    const url = new URL(base);
    url.searchParams.delete("title");
    url.searchParams.delete("body");
    url.searchParams.delete("labels");
    if (title.trim()) url.searchParams.set("title", title.trim());
    if (body.trim()) url.searchParams.set("body", body.trim().slice(0, 4000));
    if (labels.length) url.searchParams.set("labels", labels.join(","));
    return url.toString();
  } catch {
    return draft.create_url;
  }
}

function buildDemoIssueDraft(review: Review, repo: string | null): IssueDraftResponse {
  const platformShort = review.source === "ios" ? "iOS" : "Play";
  const platformLabel = review.source === "ios" ? "App Store (iOS)" : "Google Play (Android)";
  const ratingStr = review.rating ? `${review.rating}★ (${review.rating}/5)` : "N/A";
  const cleanTitle = redactEmails(review.title || "");
  const cleanText = redactEmails(review.text || "");
  const versionStr = formatVersion(review);

  let title: string;
  if (cleanTitle) {
    title = `[${platformShort}] ${cleanTitle.slice(0, 80)}`;
  } else if (cleanText) {
    const firstLine = cleanText.split(/\r?\n/).map(line => line.trim()).find(Boolean) ?? "";
    const snippet = firstLine.length > 72 ? `${firstLine.slice(0, 72)}…` : firstLine;
    title = snippet ? `[${platformShort}] ${snippet}` : `[${platformShort}] Store review feedback`;
  } else {
    title = `[${platformShort}] Store review feedback (${ratingStr})`;
  }

  const metaLines = [
    `- **App**: ${review.name}`,
    `- **Store**: ${platformLabel}`,
    `- **Rating**: ${ratingStr}`,
  ];
  if (versionStr) metaLines.push(`- **Version**: ${versionStr}`);
  if (review.device) metaLines.push(`- **Device**: ${review.device}`);
  if (review.date) metaLines.push(`- **Date**: ${review.date}`);
  if (review.territory) metaLines.push(`- **Territory**: ${review.territory}`);
  if (review.language) metaLines.push(`- **Language**: ${review.language}`);
  if (review.tags.length) metaLines.push(`- **Tags**: ${review.tags.join(", ")}`);
  if (review.fixed_in) metaLines.push(`- **Target Fix**: ${review.fixed_in}`);

  const quoteLines: string[] = [];
  if (cleanTitle) {
    quoteLines.push(`> **${cleanTitle}**`);
    if (cleanText) quoteLines.push(">");
  }
  if (cleanText) {
    for (const line of cleanText.split(/\r?\n/)) {
      quoteLines.push(line.trim() ? `> ${line}` : ">");
    }
  }
  if (!quoteLines.length) quoteLines.push("> *(No review text)*");

  const body = [
    "## Store Review Feedback (Anonymized)",
    "",
    ...metaLines,
    "",
    "### Review",
    "",
    ...quoteLines,
    "",
    "---",
    "*Anonymized draft generated by AppDials (reviewer identity omitted).*",
  ].join("\n");

  const draft: IssueDraftResponse = {
    created: false,
    repo,
    title,
    body,
    labels: [],
    create_url: null,
    can_create_direct: false,
  };
  draft.create_url = buildPrefilledIssueUrl(draft, title, body, []);
  return draft;
}

async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* fallback below */
  }
  try {
    const area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(area);
    return ok;
  } catch {
    return false;
  }
}

const drawerFieldStyle = {
  width: "100%",
  minWidth: 0,
  padding: "8px 10px",
  borderRadius: 8,
  border: "1px solid var(--rule-strong)",
  background: "var(--surface-sunk)",
  color: "var(--ink)",
  fontSize: 13,
  lineHeight: 1.5,
} as const;

function ReplyDrawer({
  review,
  templates,
  templatesLoading,
  onTemplatesChange,
  onReplied,
  onClose,
}: {
  review: Review;
  templates: ReplyTemplate[];
  templatesLoading: boolean;
  onTemplatesChange: (next: ReplyTemplate[]) => void;
  onReplied: (res: ReplySuccess) => void;
  onClose: () => void;
}) {
  const existingReply = review.reply || review.reply_text || "";
  const maxLen = review.source === "play" ? PLAY_REPLY_MAX : IOS_REPLY_MAX;
  const [body, setBody] = useState(existingReply);
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const [manageOpen, setManageOpen] = useState(false);
  const [draftTemplates, setDraftTemplates] = useState<ReplyTemplate[]>(templates);
  const [savingTemplates, setSavingTemplates] = useState(false);
  const [tplStatus, setTplStatus] = useState("");
  const [tplError, setTplError] = useState("");

  useEffect(() => {
    if (!submitted) return;
    const id = window.setTimeout(onClose, 550);
    return () => window.clearTimeout(id);
  }, [submitted, onClose]);

  const charCount = body.length;
  const overLimit = charCount > maxLen;
  const version = formatVersion(review);

  function toggleManage() {
    if (!manageOpen) {
      setDraftTemplates(templates.map(item => ({ ...item })));
      setTplError("");
      setTplStatus("");
    }
    setManageOpen(prev => !prev);
  }

  function updateDraftTemplate(index: number, field: "title" | "body", value: string) {
    setDraftTemplates(prev => prev.map((item, i) => (i === index ? { ...item, [field]: value } : item)));
    setTplError("");
    setTplStatus("");
  }

  function addDraftTemplate() {
    if (draftTemplates.length >= MAX_TEMPLATES) return;
    setDraftTemplates(prev => [
      ...prev,
      { id: `tpl-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`, title: "", body: "" },
    ]);
    setTplError("");
    setTplStatus("");
  }

  function removeDraftTemplate(index: number) {
    setDraftTemplates(prev => prev.filter((_, i) => i !== index));
    setTplError("");
    setTplStatus("");
  }

  async function saveTemplates() {
    if (demo) return;
    const cleaned = draftTemplates.map(item => ({
      id: item.id.trim(),
      title: item.title.trim(),
      body: item.body.trim(),
    }));
    if (cleaned.length > MAX_TEMPLATES) {
      setTplError(t(`At most ${MAX_TEMPLATES} templates are allowed.`, `最多只能保存 ${MAX_TEMPLATES} 个模板。`));
      return;
    }
    if (cleaned.some(item => !item.title || item.title.length > 60)) {
      setTplError(t("Each template title must be 1–60 characters.", "每个模板标题需为 1–60 个字符。"));
      return;
    }
    if (cleaned.some(item => !item.body || item.body.length > 2000)) {
      setTplError(t("Each template body must be 1–2000 characters.", "每个模板正文需为 1–2000 个字符。"));
      return;
    }
    setSavingTemplates(true);
    setTplError("");
    setTplStatus("");
    try {
      const res = await put<{ templates: ReplyTemplate[] }>("/api/inbox/templates", { templates: cleaned });
      onTemplatesChange(res.templates);
      setDraftTemplates(res.templates.map(item => ({ ...item })));
      setTplStatus(t("Templates saved", "模板已保存"));
    } catch (e) {
      setTplError(errorText(e));
    } finally {
      setSavingTemplates(false);
    }
  }

  async function submitReply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (demo || submitting || submitted || overLimit || !body.trim()) return;
    setSubmitting(true);
    setSubmitError("");
    try {
      const res = await post<ReplySuccess>("/api/inbox/reply", {
        app: review.app,
        source: review.source,
        id: review.id,
        external_id: review.external_id,
        body: body.trim(),
      });
      onReplied(res);
      setSubmitted(true);
    } catch (e) {
      setSubmitError(errorText(e));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div style={{ display: "grid", gap: 16 }}>
      <div
        style={{
          padding: "12px 14px",
          borderRadius: 12,
          border: "1px solid var(--rule)",
          background: "var(--surface-sunk)",
          display: "grid",
          gap: 6,
        }}
      >
        <div className="inbox-line" style={{ gap: 6 }}>
          <strong>{review.name}</strong>
          <span className={`src-chip ${review.source}`}>
            {review.source === "ios" ? "App Store" : "Google Play"}
          </span>
          {review.rating && (
            <span className={`inbox-rating${review.rating <= 2 ? " low" : ""}`}>★ {review.rating}</span>
          )}
        </div>
        <div className="inbox-meta" style={{ margin: 0 }}>
          {[review.date || "—", version, review.device, review.territory, review.language].filter(Boolean).join(" · ")}
        </div>
        {review.title && <strong style={{ fontSize: 13.5 }}>{review.title}</strong>}
        <p style={{ margin: 0, fontSize: 13, color: "var(--ink-2)", whiteSpace: "pre-line" }}>
          {review.text || (!review.title ? t("Rating only", "仅评分") : "")}
        </p>
        {existingReply && (
          <div style={{ marginTop: 4, paddingTop: 8, borderTop: "1px solid var(--rule)" }}>
            <div className="inbox-meta" style={{ margin: "0 0 4px" }}>
              {t("Current store reply", "当前商店回复")}
              {review.response_date ? ` · ${review.response_date.slice(0, 10)}` : ""}
            </div>
            <blockquote
              style={{
                margin: 0,
                padding: "4px 10px",
                borderLeft: "2px solid var(--rule-strong)",
                fontSize: 12.5,
                color: "var(--ink-2)",
                whiteSpace: "pre-line",
              }}
            >
              {existingReply}
            </blockquote>
          </div>
        )}
      </div>

      <div style={{ display: "grid", gap: 8 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
          <span style={{ fontSize: 12.5, fontWeight: 600, color: "var(--ink-2)" }}>
            {t("Quick templates", "快捷回复模板")}
            {templatesLoading && <span className="inbox-meta" style={{ marginLeft: 6 }}>{t("Loading…", "加载中…")}</span>}
          </span>
          <button
            type="button"
            className="inbox-edit"
            aria-expanded={manageOpen}
            disabled={templatesLoading}
            onClick={toggleManage}
          >
            {t("Manage templates", "管理模板")} <Icon name="chevron" size={13} />
          </button>
        </div>

        <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
          {templates.map(tpl => (
            <button
              key={tpl.id}
              type="button"
              title={tpl.body}
              disabled={submitting || submitted}
              onClick={() => {
                setBody(tpl.body);
                setSubmitError("");
              }}
              style={{
                padding: "4px 10px",
                borderRadius: 99,
                border: "1px solid var(--rule-strong)",
                background: "var(--surface-sunk)",
                color: "var(--ink)",
                fontSize: 12,
                lineHeight: 1.4,
              }}
            >
              {tpl.title}
            </button>
          ))}
          {!templates.length && !templatesLoading && (
            <span className="inbox-meta" style={{ margin: 0 }}>{t("No templates yet.", "暂无模板。")}</span>
          )}
        </div>

        {manageOpen && (
          <div
            style={{
              padding: 12,
              borderRadius: 12,
              border: "1px solid var(--rule)",
              background: "var(--surface-sunk)",
              display: "grid",
              gap: 10,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
              <span style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-2)" }}>
                {t("Edit templates", "编辑回复模板")} ({draftTemplates.length}/{MAX_TEMPLATES})
              </span>
              <button
                type="button"
                className="btn"
                disabled={draftTemplates.length >= MAX_TEMPLATES || savingTemplates}
                onClick={addDraftTemplate}
                style={{ padding: "4px 10px", fontSize: 12 }}
              >
                + {t("Add", "新增")}
              </button>
            </div>

            {draftTemplates.map((tpl, index) => (
              <div
                key={tpl.id || index}
                style={{
                  display: "grid",
                  gap: 6,
                  padding: 10,
                  borderRadius: 9,
                  border: "1px solid var(--rule)",
                  background: "var(--surface)",
                }}
              >
                <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                  <input
                    value={tpl.title}
                    maxLength={60}
                    disabled={savingTemplates}
                    onChange={e => updateDraftTemplate(index, "title", e.target.value)}
                    placeholder={t("Template title (1–60 chars)", "模板标题（1–60 字）")}
                    aria-label={t("Template title", "模板标题")}
                    style={{ ...drawerFieldStyle, padding: "6px 8px", flex: 1 }}
                  />
                  <button
                    type="button"
                    className="btn danger"
                    disabled={savingTemplates}
                    onClick={() => removeDraftTemplate(index)}
                    style={{ padding: "5px 9px", fontSize: 12 }}
                  >
                    {t("Delete", "删除")}
                  </button>
                </div>
                <textarea
                  rows={2}
                  value={tpl.body}
                  maxLength={2000}
                  disabled={savingTemplates}
                  onChange={e => updateDraftTemplate(index, "body", e.target.value)}
                  placeholder={t("Reply text (1–2000 chars)", "模板正文（1–2000 字）")}
                  aria-label={t("Template body", "模板正文")}
                  style={{ ...drawerFieldStyle, padding: "6px 8px", resize: "vertical" }}
                />
              </div>
            ))}

            {tplError && <div className="alert critical" role="alert"><span className="txt">{tplError}</span></div>}
            <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn primary"
                disabled={demo || savingTemplates}
                onClick={() => void saveTemplates()}
              >
                {savingTemplates ? t("Saving…", "保存中…") : t("Save templates", "保存模板")}
              </button>
              {demo && (
                <span className="inbox-meta" style={{ margin: 0 }}>
                  {t("Demo mode is read-only", "演示模式不可保存")}
                </span>
              )}
              {tplStatus && (
                <span role="status" style={{ fontSize: 12.5, color: "var(--good-text)", fontWeight: 600 }}>
                  {tplStatus}
                </span>
              )}
            </div>
          </div>
        )}
      </div>

      <form onSubmit={submitReply} style={{ display: "grid", gap: 10 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
          <label htmlFor="inbox-reply-body" style={{ fontSize: 13, fontWeight: 600 }}>
            {t("Reply message", "回复内容")}
          </label>
          <span
            style={{
              fontSize: 12,
              fontVariantNumeric: "tabular-nums",
              color: overLimit ? "var(--critical)" : "var(--ink-3)",
              fontWeight: overLimit ? 650 : 400,
            }}
          >
            {charCount} / {maxLen}
          </span>
        </div>
        <textarea
          id="inbox-reply-body"
          rows={6}
          value={body}
          disabled={submitting || submitted}
          onChange={e => {
            setBody(e.target.value);
            if (submitError) setSubmitError("");
          }}
          placeholder={review.source === "play"
            ? t("Write a reply for Google Play (max 350 characters)…", "输入要发布到 Google Play 的回复（最多 350 字）…")
            : t("Write a reply for the App Store…", "输入要发布到 App Store 的回复…")}
          style={{
            ...drawerFieldStyle,
            borderColor: overLimit ? "var(--critical)" : "var(--rule-strong)",
            resize: "vertical",
          }}
        />
        {overLimit && (
          <div style={{ fontSize: 12, color: "var(--critical)" }} role="alert">
            {t(
              `Exceeds ${review.source === "play" ? "Google Play" : "App Store"} limit by ${charCount - maxLen} characters.`,
              `已超出 ${review.source === "play" ? "Google Play" : "App Store"} 字数上限 ${charCount - maxLen} 字。`,
            )}
          </div>
        )}

        {submitError && (
          <div className="alert critical" role="alert">
            <span className="txt">{submitError}</span>
          </div>
        )}
        {submitted && (
          <div className="alert good" role="status">
            <span className="txt">{t("Store reply submitted.", "商店回复已提交。")}</span>
          </div>
        )}

        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", marginTop: 2 }}>
          <button
            type="submit"
            className="btn primary"
            disabled={demo || submitting || submitted || !body.trim() || overLimit}
          >
            {submitting
              ? t("Sending…", "提交中…")
              : review.source === "ios" && review.responded
                ? t("Update store reply", "更新商店回复")
                : t("Send store reply", "提交商店回复")}
          </button>
          <button type="button" className="btn" disabled={submitting} onClick={onClose}>
            {t("Cancel", "取消")}
          </button>
        </div>
        {demo && (
          <p className="inbox-meta" style={{ margin: 0 }}>
            {t("Demo mode is read-only — replies cannot be submitted to the store.", "演示模式不可提交到商店。")}
          </p>
        )}
      </form>
    </div>
  );
}

function IssueDrawer({
  review,
  fallbackRepo,
}: {
  review: Review;
  fallbackRepo: string | null;
}) {
  const [draft, setDraft] = useState<IssueDraftResponse | null>(() =>
    demo ? buildDemoIssueDraft(review, fallbackRepo) : null,
  );
  const [loading, setLoading] = useState(!demo);
  const [loadError, setLoadError] = useState("");
  const [reloadNonce, setReloadNonce] = useState(0);
  const [title, setTitle] = useState(() => (draft ? draft.title : ""));
  const [labelsInput, setLabelsInput] = useState(() => (draft ? draft.labels.join(", ") : ""));
  const [body, setBody] = useState(() => (draft ? draft.body : ""));
  const [copied, setCopied] = useState(false);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState("");
  const [createdIssue, setCreatedIssue] = useState<IssueCreatedResponse | null>(null);

  useEffect(() => {
    if (demo) return;
    let active = true;
    setLoading(true);
    setLoadError("");
    post<IssueDraftResponse>("/api/inbox/github-issue", {
      app: review.app,
      source: review.source,
      id: review.id,
      external_id: review.external_id,
      mode: "draft",
    }).then(
      res => {
        if (!active) return;
        setDraft(res);
        setTitle(res.title);
        setLabelsInput((res.labels ?? []).join(", "));
        setBody(res.body);
        setLoading(false);
      },
      err => {
        if (!active) return;
        setLoadError(errorText(err));
        setLoading(false);
      },
    );
    return () => { active = false; };
  }, [review.app, review.source, review.id, review.external_id, reloadNonce]);

  useEffect(() => {
    if (!copied) return;
    const id = window.setTimeout(() => setCopied(false), 2000);
    return () => window.clearTimeout(id);
  }, [copied]);

  const parsedLabels = useMemo(() => parseLabels(labelsInput), [labelsInput]);
  const prefilledUrl = useMemo(
    () => buildPrefilledIssueUrl(draft, title, body, parsedLabels),
    [draft, title, body, parsedLabels],
  );

  async function handleCopy() {
    const markdown = title.trim() ? `# ${title.trim()}\n\n${body}` : body;
    const ok = await copyText(markdown);
    if (ok) setCopied(true);
    else setCreateError(t("Unable to access clipboard.", "无法访问剪贴板，请手动复制。"));
  }

  async function handleCreate() {
    if (!draft?.can_create_direct || demo || creating || createdIssue) return;
    if (!title.trim()) {
      setCreateError(t("Issue title is required.", "请填写 Issue 标题。"));
      return;
    }
    if (parsedLabels.length > 10 || parsedLabels.some(label => label.length > 50)) {
      setCreateError(t("Use up to 10 labels of 50 characters each.", "最多 10 个标签，每个不超过 50 个字符。"));
      return;
    }
    setCreating(true);
    setCreateError("");
    try {
      const res = await post<IssueCreatedResponse>("/api/inbox/github-issue", {
        app: review.app,
        source: review.source,
        id: review.id,
        external_id: review.external_id,
        mode: "create",
        title: title.trim(),
        body: body.trim(),
        labels: parsedLabels,
      });
      setCreatedIssue(res);
    } catch (e) {
      setCreateError(errorText(e));
    } finally {
      setCreating(false);
    }
  }

  if (loading) {
    return <p className="inbox-meta">{t("Preparing anonymized GitHub issue draft…", "正在生成脱敏 GitHub Issue 草稿…")}</p>;
  }
  if (loadError) {
    return (
      <div className="alert critical" role="alert">
        <div className="txt" style={{ display: "grid", gap: 8 }}>
          <span>{loadError}</span>
          <div>
            <button type="button" className="btn" onClick={() => setReloadNonce(n => n + 1)}>
              {t("Retry", "重试")}
            </button>
          </div>
        </div>
      </div>
    );
  }
  if (!draft) return null;

  return (
    <div style={{ display: "grid", gap: 14 }}>
      <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
        <span
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 5,
            fontSize: 12,
            fontWeight: 600,
            padding: "3px 10px",
            borderRadius: 99,
            color: "var(--good-text)",
            background: "color-mix(in oklab, var(--good) 14%, transparent)",
            border: "1px solid color-mix(in oklab, var(--good) 35%, transparent)",
          }}
        >
          <Icon name="check" size={13} />
          {t("Reviewer identity & emails stripped", "已自动脱敏昵称与邮箱")}
        </span>
        {draft.repo && <span className="src-chip github">{draft.repo}</span>}
      </div>

      <label style={{ display: "grid", gap: 5, fontSize: 13, fontWeight: 600 }}>
        <span>{t("Title", "标题")}</span>
        <input
          value={title}
          maxLength={256}
          disabled={creating}
          onChange={e => setTitle(e.target.value)}
          style={drawerFieldStyle}
        />
      </label>

      <label style={{ display: "grid", gap: 5, fontSize: 13, fontWeight: 600 }}>
        <span>{t("Labels", "标签")}</span>
        <input
          value={labelsInput}
          disabled={creating}
          onChange={e => setLabelsInput(e.target.value)}
          placeholder={t("bug, store-review (comma separated)", "bug, store-review（逗号分隔）")}
          style={drawerFieldStyle}
        />
      </label>

      <label style={{ display: "grid", gap: 5, fontSize: 13, fontWeight: 600 }}>
        <span>{t("Markdown body", "Markdown 正文")}</span>
        <textarea
          rows={12}
          value={body}
          disabled={creating}
          onChange={e => setBody(e.target.value)}
          style={{
            ...drawerFieldStyle,
            fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
            fontSize: 12.5,
            resize: "vertical",
          }}
        />
      </label>

      {createError && (
        <div className="alert critical" role="alert">
          <span className="txt">{createError}</span>
        </div>
      )}

      {createdIssue && (
        <div className="alert good" role="status">
          <span className="txt">
            {t("Created GitHub Issue ", "已创建 GitHub Issue ")}
            <a href={createdIssue.url} target="_blank" rel="noreferrer">
              <b>#{createdIssue.number}</b>
            </a>
            {` · ${createdIssue.repo}`}
          </span>
        </div>
      )}

      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <button type="button" className="btn" onClick={() => void handleCopy()}>
          {copied ? t("Copied", "已复制") : t("Copy Markdown", "复制 Markdown")}
        </button>

        {prefilledUrl && (
          <a
            className="btn"
            href={prefilledUrl}
            target="_blank"
            rel="noreferrer"
            style={{ textDecoration: "none", display: "inline-flex", alignItems: "center", gap: 5 }}
          >
            <Icon name="open" size={14} />
            {t("Open prefilled on GitHub", "跳转 GitHub 预填")}
          </a>
        )}

        {draft.can_create_direct && !demo && (
          <button
            type="button"
            className="btn primary"
            disabled={creating || Boolean(createdIssue) || !title.trim()}
            onClick={() => void handleCreate()}
          >
            {creating
              ? t("Creating…", "创建中…")
              : createdIssue
                ? t("Issue created", "已创建")
                : t("Create Issue directly", "直接创建 Issue")}
          </button>
        )}
      </div>

      {!draft.can_create_direct && (
        <p className="inbox-meta" style={{ margin: 0 }}>
          {demo
            ? t("Demo mode: copy Markdown or open a prefilled draft.", "演示模式：可复制 Markdown 或跳转预填草稿。")
            : draft.repo
              ? t("Configure a GitHub token with Issues write access to create issues directly.", "配置带 Issues 写权限的 GitHub Token 后可直接创建 Issue。")
              : t("Bind a GitHub repository to this app to open prefilled links or create issues directly.", "为该应用绑定 GitHub 仓库后可跳转预填或直接创建 Issue。")}
        </p>
      )}
    </div>
  );
}

function ReviewRow({
  review,
  today,
  refresh,
  onReply,
  onIssue,
}: {
  review: Review;
  today: string;
  refresh: () => void;
  onReply: (review: Review) => void;
  onIssue: (review: Review) => void;
}) {
  const [tags, setTags] = useState(review.tags.join(", "));
  const [fixedIn, setFixedIn] = useState(review.fixed_in);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(false);
  const [stale, setStale] = useState(false);
  const query = new URLSearchParams({ app: review.app });
  const date = review.date || "—";
  const version = formatVersion(review);
  const replyText = review.reply || review.reply_text || "";
  const replyLabel = review.responded
    ? (review.source === "ios" ? t("Edit reply", "修改回复") : t("View / Reply", "查看 / 回复"))
    : t("Reply", "回复商店");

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
      <span className="inbox-meta">
        {[date, version, review.device, review.territory, review.language].filter(Boolean).join(" · ")}
      </span>
    </div>
    <div className="inbox-content">
      <div className="inbox-line">
        {review.rating && <span className={`inbox-rating${review.rating <= 2 ? " low" : ""}`}>★ {review.rating}</span>}
        <strong>{review.title || (!review.text && t("Rating only", "仅评分"))}</strong>
        <span className="inbox-meta">
          {review.responded ? t("Store reply sent", "商店已回复") : t("No store reply", "商店未回复")}
          {review.responded && review.response_date ? ` · ${review.response_date.slice(0, 10)}` : ""}
        </span>
      </div>
      {review.text && <p>{review.text}</p>}
      {replyText && <blockquote>{replyText}</blockquote>}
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
    <div className="inbox-actions" style={{ maxWidth: 280 }}>
      <button type="button" className="btn" disabled={busy || stale} onClick={() => onReply(review)}>
        {replyLabel}
      </button>
      <button type="button" className="btn" disabled={busy || stale} onClick={() => onIssue(review)}>
        {t("GitHub Issue", "生成 Issue")}
      </button>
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

function patchRepliedReview(data: Results | undefined, res: ReplySuccess): Results | undefined {
  if (!data) return data;
  const replyText = res.reply ?? res.reply_text ?? "";
  const responseDate = res.response_date ?? "";
  return {
    ...data,
    items: data.items.map(item =>
      item.app === res.app &&
      item.source === res.source &&
      item.id === res.id &&
      item.external_id === res.external_id
        ? {
            ...item,
            responded: res.responded,
            reply: replyText,
            reply_text: replyText,
            response_id: res.response_id !== undefined ? res.response_id : item.response_id,
            response_date: responseDate || item.response_date,
          }
        : item,
    ),
  };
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
  const [replyTarget, setReplyTarget] = useState<Review | null>(null);
  const [issueTarget, setIssueTarget] = useState<Review | null>(null);
  const [templates, setTemplates] = useState<ReplyTemplate[] | null>(() => (demo ? DEFAULT_TEMPLATES : null));
  const [templatesLoading, setTemplatesLoading] = useState(false);
  const [notice, setNotice] = useState("");
  const mountedRef = useRef(true);
  const templatesStartedRef = useRef(demo);
  const closeReply = useCallback(() => setReplyTarget(null), []);
  const closeIssue = useCallback(() => setIssueTarget(null), []);
  const current = response?.key === key && response?.revision === revision ? response : undefined;
  const isFetching = !current;
  const result = current?.result ?? lastResult;
  const error = current?.error;
  const refresh = () => setRevision(value => value + 1);

  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  useEffect(() => {
    if (!notice) return;
    const id = window.setTimeout(() => setNotice(""), 4000);
    return () => window.clearTimeout(id);
  }, [notice]);

  useEffect(() => {
    if (!replyTarget || demo || templatesStartedRef.current) return;
    templatesStartedRef.current = true;
    setTemplatesLoading(true);
    get<{ templates: ReplyTemplate[] }>("/api/inbox/templates").then(
      data => {
        if (!mountedRef.current) return;
        setTemplates(Array.isArray(data?.templates) ? data.templates : DEFAULT_TEMPLATES);
        setTemplatesLoading(false);
      },
      () => {
        if (!mountedRef.current) return;
        setTemplates(DEFAULT_TEMPLATES);
        setTemplatesLoading(false);
      },
    );
  }, [replyTarget]);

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

  function handleReplied(res: ReplySuccess) {
    setLastResult(prev => patchRepliedReview(prev, res));
    setResponse(prev => (prev?.result ? { ...prev, result: patchRepliedReview(prev.result, res) } : prev));
    setNotice(t("Store reply submitted and synced.", "商店回复已提交并更新。"));
  }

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
  const issueFallbackRepo = issueTarget
    ? (apps.find(item => item.key === issueTarget.app)?.app?.main_repo ?? null)
    : null;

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
    {notice && (
      <div className="alert good" role="status" style={{ marginTop: 12 }}>
        <span className="txt">{notice}</span>
      </div>
    )}
    {error ? <p role="alert" className="inbox-list">{error} <button className="btn" onClick={() => {
      setParams({}); refresh();
    }}>{t("Reset and retry", "重置并重试")}</button></p> : !result ? (
      <div className="inbox-list">
        <InboxSkeleton rows={5} />
      </div>
    ) : (
      <StaleOverlay loading={isFetching} className="inbox-list">
        {result.items.map(review => <ReviewRow key={JSON.stringify([review.app, review.source, review.external_id, review.id, review.revision])}
          review={review} today={result.today} refresh={refresh}
          onReply={setReplyTarget} onIssue={setIssueTarget} />)}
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
    <Drawer
      open={Boolean(replyTarget)}
      title={replyTarget?.source === "ios" && replyTarget.responded
        ? t("Edit App Store reply", "修改 App Store 回复")
        : t("Reply to store review", "回复商店评论")}
      onClose={closeReply}
    >
      {replyTarget && (
        <ReplyDrawer
          key={`${replyTarget.app}/${replyTarget.source}/${replyTarget.external_id}/${replyTarget.id}`}
          review={replyTarget}
          templates={templates ?? DEFAULT_TEMPLATES}
          templatesLoading={templatesLoading}
          onTemplatesChange={setTemplates}
          onReplied={handleReplied}
          onClose={closeReply}
        />
      )}
    </Drawer>
    <Drawer
      open={Boolean(issueTarget)}
      title={t("Create GitHub Issue", "生成 GitHub Issue")}
      onClose={closeIssue}
    >
      {issueTarget && (
        <IssueDrawer
          key={`${issueTarget.app}/${issueTarget.source}/${issueTarget.external_id}/${issueTarget.id}`}
          review={issueTarget}
          fallbackRepo={issueFallbackRepo}
        />
      )}
    </Drawer>
  </section>;
}
