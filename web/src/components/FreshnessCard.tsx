import { Link } from "react-router-dom";
import { adminMessage } from "../admin/messages";
import { displayText, t } from "../i18n";
import type { Metrics } from "../types";
import { Card, type SourceKey } from "./ui";
import { useRefreshRuns } from "./useRefreshRuns";

const PLAT_SRC: Record<string, SourceKey> = { iOS: "ios", Android: "play", GitHub: "github" };
const COLLECTOR_NAMES: Record<string, string> = {
  "apple.sales": "苹果销售报告",
  "apple.analytics": "苹果 Analytics",
  "play.gcs_reports": "Play 批量报告",
  "play.reviews": "Play 评论",
  "github.repos": "仓库快照",
};

export default function FreshnessCard({ app, rows }: { app?: string; rows: Metrics["freshness"] }) {
  const { busy, error, refresh, results, tracking } = useRefreshRuns(app);
  const issues = results.filter(run => run.status !== "ok" || run.rebuild_status === "failed");

  return (
    <Card
      className="span-7"
      title={t("Data freshness", "各数据线的新鲜度")}
      info={t(
        "Publishing schedules vary by report. Refresh checks the sources linked to this app. The dates advance when providers publish newer data.",
        "各报告的发布时间不同。刷新会检查当前应用接入的数据源，日期随平台出报更新。",
      )}
      action={app && (
        <button type="button" className="btn" disabled={busy} onClick={refresh}>
          {busy ? t("Refreshing…", "刷新中…") : tracking
            ? t("Check progress", "查看进度") : t("Refresh now", "立即刷新")}
        </button>
      )}
    >
      {busy && <p className="hint" role="status">{t("Checking connected sources…", "正在检查已接入的数据源…")}</p>}
      {error && <p className="repair-error" role="alert">{error}</p>}
      {results.length > 0 && (
        <p className="hint" role="status">
          {issues.length > 0
            ? t("Check finished. Review the collector issues below.", `检查结束，${issues.length} 项采集需要查看。`)
            : t("Check complete. Dates reflect the latest available reports.", "检查完成，日期以平台已发布的最新报告为准。")}
          {" "}<Link to="/admin/runs">{t("Run history", "执行记录")}</Link>
        </p>
      )}
      {issues.length > 0 && (
        <ul className="freshness-issues">
          {issues.map(run => (
            <li key={run.id}>
              {displayText(COLLECTOR_NAMES[run.collector_key] ?? run.collector_key)} · {run.rebuild_status === "failed"
                ? t("Dashboard rebuild failed", "看板重建失败")
                : run.error ? adminMessage(run.error) : t("Check run history", "查看执行记录")}
            </li>
          ))}
        </ul>
      )}
      <div className="fresh-rows">
        {rows.map(r => (
          <div className={`fresh-row ${r.late ? "late" : r.lag_days === null ? "" : "ok"}`} key={`${r.platform}-${r.metric}`}>
            <span className={`src-chip ${PLAT_SRC[r.platform] ?? ""}`}>{r.platform}</span>
            <span className="fr-metric">{displayText(r.metric)}</span>
            <span className="fr-date">{r.latest ?? t("No data", "无数据")}</span>
            <span className="fr-lag">
              {r.lag_days === null ? "—" : r.lag_days === 0 ? t("Today", "当天") : t(`${r.lag_days}d ago`, `落后 ${r.lag_days} 天`)}
            </span>
            <span className="fr-src">{displayText(r.source)} · {t(`Expected ≤ ${r.expected}d`, `预期 ≤ ${r.expected} 天`)}</span>
          </div>
        ))}
      </div>
    </Card>
  );
}
