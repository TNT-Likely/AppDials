import { useContext, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { get, post } from "../api";
import { adminMessage } from "../admin/messages";
import type { RunRow } from "../admin/types";
import { invalidateBoards, RefreshBoardContext } from "../data";
import { demo } from "../demo/mode";
import { locale, t } from "../i18n";
import { DateField, Select } from "./controls";
import { Icon } from "./Icon";
import { Skeleton, StaleOverlay } from "./Loading";
import { Card } from "./ui";
import "./data-tools.css";

const statuses = {
  ready: t("Received", "已收到"),
  download: t("Can retry", "可补采"),
  local: t("Saved locally", "可从本地恢复"),
  expired: t("Expired", "已过期"),
  waiting: t("Not due", "待出报"),
};

interface Preview {
  binding: string;
  connection: string;
  month: string;
  days: Record<string, keyof typeof statuses>;
  has_analytics: boolean;
  sample: boolean;
  latest: RunRow | null;
}

function monthOf(day: string) {
  return day.slice(0, 7) + "-01";
}

function shiftMonth(month: string, offset: number) {
  const date = new Date(month);
  date.setUTCMonth(date.getUTCMonth() + offset);
  return date.toISOString().slice(0, 10);
}

function Result({ run }: { run: RunRow }) {
  const labels: Record<string, string> = {
    ok: t("Completed", "已完成"), failed: t("Failed", "失败"), partial: t("Partly completed", "部分完成"),
    skipped: t("Skipped", "已跳过"), running: t("In progress", "进行中"),
  };
  const unavailable = run.stats.unavailable;
  return <div role="status" className="repair-result">
    <Link to={`/admin/runs?collector=${run.collector_key}`}>{t("Run", "执行记录")} #{run.id}</Link>
    <span>{run.trigger === "replay" ? "Analytics" : t("Daily sales", "销售日报")} · {labels[run.status]}</span>
    {run.trigger === "backfill" && run.status !== "running" &&
      <span>{t(`Reports filled: ${run.fetched}`, `已补齐 ${run.fetched} 份`)}</span>}
    {Array.isArray(unavailable) && unavailable.length > 0 &&
      <span>{t("No report returned", "平台暂未返回报告")} · {unavailable.join(", ")}</span>}
    {run.rebuild_status === "failed" && <strong>{t("Dashboard rebuild failed", "看板重建失败")}</strong>}
    {run.error && <strong>{adminMessage(run.error)}</strong>}
  </div>;
}

function RepairSkeleton() {
  return (
    <div className="repair-columns" aria-busy="true" aria-label={t("Checking local reports", "正在检查本地报表")}>
      <div>
        <div className="repair-month">
          <Skeleton width={30} height={30} radius="50%" />
          <Skeleton width={120} height={18} />
          <Skeleton width={30} height={30} radius="50%" />
        </div>
        <div className="repair-days repair-skel-days">
          {Array.from({ length: 7 }, (_, i) => (
            <Skeleton key={`w-${i}`} width="60%" height={12} style={{ margin: "0 auto 4px" }} />
          ))}
          {Array.from({ length: 35 }, (_, i) => (
            <Skeleton key={`d-${i}`} width="100%" height={36} radius={8} />
          ))}
        </div>
      </div>
      <div className="repair-actions repair-skel-actions">
        <Skeleton width="52%" height={18} />
        <Skeleton width="92%" height={14} />
        <Skeleton width="76%" height={14} />
        <Skeleton width="46%" height={16} style={{ marginTop: 6 }} />
        <div className="repair-buttons">
          <Skeleton width={124} height={34} radius={10} />
          <Skeleton width={96} height={34} radius={10} />
        </div>
      </div>
    </div>
  );
}

function Repair({ app, recentGap }: { app: string; recentGap?: string }) {
  const current = monthOf(new Date().toISOString());
  const [params, setParams] = useSearchParams();
  const requested = params.get("month") ?? "";
  const month = /^(?!0000)\d{4}-(0[1-9]|1[0-2])-01$/.test(requested) && requested < current ? requested : current;
  const setMonth = (value: string) => {
    const next = new URLSearchParams(params);
    if (value === current) next.delete("month");
    else next.set("month", value);
    setParams(next, { replace: true });
  };
  const refreshBoard = useContext(RefreshBoardContext);
  const [plan, setPlan] = useState<Preview | null>(null);
  const [loadingPlan, setLoadingPlan] = useState(true);
  const [selected, setSelected] = useState<string[]>([]);
  const [refresh, setRefresh] = useState(0);
  const [pending, setPending] = useState(false);
  const [runId, setRunId] = useState<number | null>(null);
  const [error, setError] = useState("");
  const busy = pending || runId !== null;
  const isInitialLoad = loadingPlan && plan === null;
  const isSwitchingMonth = loadingPlan && plan !== null;

  useEffect(() => {
    let active = true;
    setSelected([]);
    setLoadingPlan(true);
    setError("");
    const query = new URLSearchParams({ app, month });
    get<Preview>(`/api/data/repair?${query}`).then(data => {
      if (!active) return;
      setPlan(data);
      setLoadingPlan(false);
      if (data.latest?.status === "running") setRunId(data.latest.id);
    }, err => {
      if (!active) return;
      setError(err.message);
      setLoadingPlan(false);
    });
    return () => { active = false; };
  }, [app, month, refresh]);

  useEffect(() => {
    if (!runId) return;
    let active = true;
    let timer: number;
    function poll() {
      get<RunRow>(`/api/runs/${runId}`).then(run => {
        if (!active) return;
        if (run.status === "running") {
          timer = window.setTimeout(poll, 1800);
          return;
        }
        if (run.rebuild_status === "ok") {
          invalidateBoards();
          refreshBoard();
        }
        setRunId(null);
        setRefresh(value => value + 1);
      }, err => {
        if (!active) return;
        setError(err.message);
        setRunId(null);
      });
    }
    poll();
    return () => { active = false; window.clearTimeout(timer); };
  }, [runId, refreshBoard]);

  const repair = async (source: "sales" | "analytics") => {
    if (!plan || busy || isSwitchingMonth) return;
    const days = source === "sales" ? Object.fromEntries(selected.map(day => [day, plan.days[day]])) : {};
    setPending(true);
    setError("");
    try {
      const result = await post<{ run_id: number }>("/api/data/repair", { app, binding: plan.binding, source, days });
      setRunId(result.run_id);
    } catch (err) {
      setError(adminMessage((err as Error).message));
    } finally {
      setPending(false);
    }
  };

  const shownMonth = plan?.month ?? month;
  const entries = Object.entries(plan?.days ?? {});
  const eligible = entries.filter(([, status]) => status === "download" || status === "local").map(([day]) => day);
  const downloads = selected.filter(day => plan?.days[day] === "download").length;
  const local = selected.length - downloads;
  const allSelected = selected.length === eligible.length;
  const heading = new Date(shownMonth).toLocaleDateString(locale, { year: "numeric", month: "long", timeZone: "UTC" });
  const weekdays = t("Mo Tu We Th Fr Sa Su", "一 二 三 四 五 六 日").split(" ");
  const start = (new Date(shownMonth).getUTCDay() + 6) % 7;
  const toggle = (day: string) => setSelected(days =>
    days.includes(day) ? days.filter(value => value !== day) : [...days, day]);

  return <Card title={t("Repair history", "历史补采")} source="ios">
    {error && <p className="repair-error" role="alert">{error}{" "}
      <button className="btn" onClick={() => setRefresh(value => value + 1)}>{t("Refresh preview", "刷新预览")}</button>
    </p>}
    {isInitialLoad && !error && <RepairSkeleton />}
    {plan && (
      <StaleOverlay loading={isSwitchingMonth}>
        <div className="repair-columns">
          <div>
            <div className="repair-month">
              <button className="icon-btn" aria-label={t("Previous month", "上个月")} disabled={busy || isSwitchingMonth || month === "0001-01-01"}
                onClick={() => setMonth(shiftMonth(month, -1))}><Icon name="prev" /></button>
              <b aria-live="polite">{heading}</b>
              <button className="icon-btn" aria-label={t("Next month", "下个月")} disabled={busy || isSwitchingMonth || month >= current}
                onClick={() => setMonth(shiftMonth(month, 1))}><Icon name="next" /></button>
            </div>
            <div className="repair-days" role="group" aria-label={t("Sales reports", "销售日报")}>
              {weekdays.map(day => <span key={day}>{day}</span>)}
              {entries.map(([day, status], index) => {
                const label = `${day} · ${statuses[status]}`;
                return <button key={day} title={label} aria-label={label} data-state={status}
                  style={index === 0 ? { gridColumnStart: start + 1 } : undefined}
                  disabled={busy || isSwitchingMonth || !eligible.includes(day)} aria-pressed={selected.includes(day)}
                  onClick={() => toggle(day)}>{Number(day.slice(-2))}</button>;
              })}
            </div>
            <div className="repair-legend">
              {Object.entries(statuses).map(([state, label]) =>
                <span key={state} data-state={state}>{label}</span>)}
            </div>
          </div>

          <div className="repair-actions">
            <h3>{t("Daily sales", "销售日报")} · {plan.connection}</h3>
            <p className="hint">{t(
              "Select gaps on the calendar. Sales reports cover all apps on this account. Saved copies are used first.",
              "在日历中选择缺口。销售日报覆盖该账号下的所有应用，优先从本地原件恢复。")}</p>
            <div className="repair-selection" aria-live="polite">
              <strong>{t(`${selected.length} selected`, `已选 ${selected.length} 天`)}</strong>
              <span>{t(`${local} local · ≈ ${downloads} Apple request${downloads === 1 ? "" : "s"}`,
                `本地 ${local} 份 · 预计请求 Apple ${downloads} 次`)}</span>
            </div>
            <div className="repair-buttons">
              <button className="btn primary" disabled={busy || isSwitchingMonth || !selected.length || (plan.sample && downloads > 0)}
                onClick={() => repair("sales")}>{t("Fill selected gaps", "补齐所选日期")}</button>
              {eligible.length > 0 && <button className="btn" disabled={busy || isSwitchingMonth}
                onClick={() => setSelected(allSelected ? [] : eligible)}>
                {allSelected ? t("Clear", "清空") : t("Select all gaps", "全选缺口")}
              </button>}
              {month !== current && <button className="btn" disabled={busy || isSwitchingMonth}
                onClick={() => setMonth(current)}>{t("This month", "本月")}</button>}
              {recentGap && monthOf(recentGap) !== month && <button className="btn" disabled={busy || isSwitchingMonth}
                onClick={() => setMonth(monthOf(recentGap))}>{t("Latest gap", "最近缺口")}</button>}
            </div>
            {plan.sample && <p className="hint">{t("Sample data · Online collection disabled", "样例数据 · 在线采集已关闭")}</p>}

            <h3 className="repair-offline">{t("Apple Analytics replay", "Apple Analytics 离线重算")}</h3>
            <p className="hint">{plan.has_analytics ? t(
              "Rebuild this app from all complete local Analytics files. No Apple requests.",
              "使用该应用全部已保存的完整 Analytics 原件重算，向 Apple 请求 0 次。")
              : t("No saved Analytics files for this app.", "此应用暂无本地 Analytics 原件。")}</p>
            {plan.has_analytics && <button className="btn" disabled={busy || isSwitchingMonth} onClick={() => repair("analytics")}>
              {t("Replay local files", "从本地重算")}
            </button>}
          </div>
        </div>
        {busy ? <div className="repair-result" role="status">
          {t("Repair in progress…", "正在修复…")} {runId && `#${runId}`}
        </div> : plan.latest && <Result run={plan.latest} />}
      </StaleOverlay>
    )}
  </Card>;
}

function Export({ app, apple }: { app: string; apple: boolean }) {
  const today = new Date().toISOString().slice(0, 10);
  const [start, setStart] = useState(() => new Date(Date.parse(today) - 29 * 86400000).toISOString().slice(0, 10));
  const [end, setEnd] = useState(today);
  const [dataset, setDataset] = useState("daily");
  const query = new URLSearchParams({ app, start, end, dataset });
  const valid = !!start && !!end && start <= end && end <= today;
  const from = t("From", "开始日期");
  const to = t("To", "结束日期");
  const data = t("Data", "导出内容");
  return <Card title={t("Export data", "导出数据")}
    info={dataset === "daily"
      ? t("Daily metrics for this app, including revenue when available. Missing values stay blank.",
          "导出该应用的每日指标，包含已有收入。缺失数据留空。")
      : t("One row per product per day, with sales, proceeds and refunds in USD. Replay older files to recover product detail.",
          "按日期和商品导出销售额、收益与退款（美元）。历史商品明细可通过离线重算补齐。")}>
    <div className="data-export">
      {apple && <div><span>{data}</span><Select aria-label={data} value={dataset} onChange={setDataset}
        options={[{ value: "daily", label: t("Daily metrics", "每日指标") },
          { value: "products", label: t("Products", "商品明细") }]} /></div>}
      <div><span>{from}</span><DateField aria-label={from} value={start} max={today} required onChange={setStart} /></div>
      <div><span>{to}</span><DateField aria-label={to} value={end} max={today} required onChange={setEnd} /></div>
      <div className="repair-buttons">
        {["csv", "json"].map(format => (
          <a className={format === "csv" ? "btn primary" : "btn"} download key={format} aria-disabled={!valid}
            href={valid ? `/api/data/export?${query}&format=${format}` : undefined}>
            {format.toUpperCase()}
          </a>
        ))}
      </div>
    </div>
    {!valid && <p className="repair-error" role="alert">{t("Select a valid date range through today.", "请选择截至今天的有效日期范围。")}</p>}
  </Card>;
}

interface PurgeLegacyResult {
  purged_baselines: number;
  deleted_keys: string[];
  rebuilt_apps: number;
  replay_run_ids: number[];
}

function LegacyPurge() {
  const refreshBoard = useContext(RefreshBoardContext);
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<PurgeLegacyResult | null>(null);
  const [error, setError] = useState("");

  const purge = async () => {
    if (pending) return;
    setPending(true);
    setError("");
    try {
      const res = await post<PurgeLegacyResult>("/api/data/purge-legacy");
      setResult(res);
      invalidateBoards();
      refreshBoard();
    } catch (err) {
      setError(adminMessage((err as Error).message));
    } finally {
      setPending(false);
    }
  };

  const summary = result
    ? (() => {
      const { purged_baselines, rebuilt_apps, replay_run_ids } = result;
      const replayCount = replay_run_ids.length;
      if (purged_baselines > 0) {
        return t(
          `Cleaned ${purged_baselines} legacy baseline ${purged_baselines === 1 ? "record" : "records"}, rebuilt ${rebuilt_apps} ${rebuilt_apps === 1 ? "app" : "apps"}${replayCount > 0 ? `, queued ${replayCount} replay ${replayCount === 1 ? "run" : "runs"}` : ""}.`,
          `已清理 ${purged_baselines} 条历史静态基线记录，重建 ${rebuilt_apps} 个应用看板${replayCount > 0 ? `，已排队 ${replayCount} 个离线重算任务` : ""}。`,
        );
      }
      return t(
        `No legacy baseline records found; rebuilt ${rebuilt_apps} ${rebuilt_apps === 1 ? "app" : "apps"}${replayCount > 0 ? `, queued ${replayCount} replay ${replayCount === 1 ? "run" : "runs"}` : ""}.`,
        `未发现历史静态基线记录；已重建 ${rebuilt_apps} 个应用看板${replayCount > 0 ? `，已排队 ${replayCount} 个离线重算任务` : ""}。`,
      );
    })()
    : "";

  return (
    <Card
      title={t("Legacy baseline maintenance", "历史静态基线维护")}
      info={t(
        "Applies to all enabled apps in this instance. Original raw report files are untouched.",
        "作用于当前实例的所有应用，不会删除本地原始报告文件。",
      )}
    >
      <p className="hint">
        {t(
          "Legacy manual baseline snapshots (apple:*:baseline / play:*:baseline) are retired in favor of live API data. Cleaning removes any remaining baseline records, queues offline Analytics replay, and rebuilds all app dashboards.",
          "历史静态基线快照（apple:*:baseline / play:*:baseline）已退役，现全部采用平台 API 实测数据。点击将清理所有遗留基线记录、排队本地 Analytics 离线重算并重建全部应用看板。",
        )}
      </p>
      <div className="repair-buttons">
        <button type="button" className="btn" disabled={pending} onClick={() => void purge()}>
          {pending
            ? t("Cleaning & rebuilding…", "正在清理并重算…")
            : t("Clean legacy baselines & rebuild", "清理历史静态基线并重算")}
        </button>
      </div>
      {error && <p className="repair-error" role="alert">{error}</p>}
      {result && (
        <div role="status" className="repair-result">
          <span>{summary}</span>
          {result.replay_run_ids.length > 0 && (
            <Link to="/admin/runs">
              {t(
                `Replay runs: ${result.replay_run_ids.map((id) => `#${id}`).join(", ")}`,
                `离线重算任务：${result.replay_run_ids.map((id) => `#${id}`).join("、")}`,
              )}
            </Link>
          )}
          {result.deleted_keys.length > 0 && (
            <span>
              {t("Removed keys:", "已删除键：")} <code>{result.deleted_keys.join(", ")}</code>
            </span>
          )}
        </div>
      )}
    </Card>
  );
}

export default function DataTools({ app, apple, recentGap }: { app: string; apple: boolean; recentGap?: string }) {
  return <>
    {apple && <Repair app={app} recentGap={recentGap} />}
    <Export app={app} apple={apple} />
    {!demo && <LegacyPurge />}
  </>;
}
