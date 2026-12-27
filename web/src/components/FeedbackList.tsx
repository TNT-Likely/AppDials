import { t } from "../i18n";
import type { Feedback } from "../types";

export function FeedbackList({ items }: { items: Feedback[] }) {
  return <div className="feedback-list">
    {items.map(r => (
      <details key={`${r.source}-${r.id}`}>
        <summary>
          <span className={`src-chip ${r.source}`}>{r.source === "ios" ? "iOS" : "Play"}</span>
          <span>{r.date} · {r.rating} {t("★", "星")} {r.version && `· ${r.version}`}</span>
          <b>{r.title || r.text?.slice(0, 80) || t("Rating only", "仅评分")}</b>
        </summary>
        <p>{r.text || t("No written review", "无文字评论")}</p>
        {r.device && <span className="hint">{r.device}</span>}
      </details>
    ))}
  </div>;
}
