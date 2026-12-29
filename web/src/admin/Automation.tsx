import { useEffect, useState } from "react";
import { get, post, put } from "../api";
import { Select, Stepper, TimeField } from "../components/controls";
import { AdminSkeleton } from "../components/Loading";
import { InfoTip } from "../components/ui";
import { locale, t } from "../i18n";
import { adminMessage } from "./messages";
import { AdminSection, useMessage } from "./shared";

interface Policy {
  enabled: boolean;
  time: string;
  destination: string;
  retain: number;
  channel_id: number | null;
}
interface Backup {
  ok: boolean;
  time: string;
  name: string;
  bytes?: number;
  sha256?: string;
  error?: string;
}
interface Status {
  policy: Policy;
  history: Backup[];
  running: boolean;
  alerts: { error?: string; time?: string; active?: Record<string, string> };
}
interface Channel { id: number; name: string; enabled: boolean }

const endpoint = "/api/system/automation";
const local = (time: string) => new Date(time).toLocaleString(locale);

function backupResult(backup: Backup) {
  if (backup.ok) return t("Verified", "校验通过");
  return backup.error ? adminMessage(backup.error) : t("Backup failed", "备份失败");
}

export default function Automation() {
  const [channels, setChannels] = useState<Channel[]>([]);
  const [status, setStatus] = useState<Status | null>(null);
  const [policy, setPolicy] = useState<Policy | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [busy, setBusy] = useState(false);
  const { show, node } = useMessage();

  useEffect(() => {
    let mounted = true;
    get<Status>(endpoint).then(
      s => { if (mounted) { setStatus(s); setPolicy(s.policy); } },
      (e: Error) => { if (mounted) { setLoadError(true); show("err", e.message); } },
    );
    get<Channel[]>("/api/notify/channels").then(
      c => { if (mounted) setChannels(c); },
      (e: Error) => { if (mounted) show("err", e.message); },
    );
    return () => { mounted = false; };
  }, []);

  useEffect(() => {
    if (!status?.running) return;
    const timer = window.setInterval(() => {
      get<Status>(endpoint).then(setStatus, (e: Error) => show("err", e.message));
    }, 5000);
    return () => clearInterval(timer);
  }, [status?.running]);

  if (!policy || !status) {
    return loadError ? node : <>{node}<AdminSkeleton rows={3} /></>;
  }
  const save = async () => {
    setBusy(true);
    try {
      const saved = await put<Status>(endpoint, policy);
      setStatus(saved);
      setPolicy(saved.policy);
      show("ok", t("Backup and alert settings saved", "已更新备份与通知设置"));
    } catch (e) {
      show("err", (e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const backup = async () => {
    setBusy(true);
    try {
      const result = await post<Backup>("/api/system/backup");
      setStatus(await get<Status>(endpoint));
      if (result.ok) show("ok", t("Backup completed and verified", "备份已完成，回读校验通过"));
      else show("err", backupResult(result));
    } catch (e) {
      show("err", (e as Error).message);
      get<Status>(endpoint).then(setStatus, () => {});
    } finally {
      setBusy(false);
    }
  };
  const alertCount = Object.keys(status.alerts.active ?? {}).length;
  const changed = JSON.stringify(policy) !== JSON.stringify(status.policy);

  return <AdminSection title={t("Scheduled backups and alerts", "定时备份与运营提醒")}>
    {node}
    <fieldset className="automation" disabled={busy || status.running}>
      <label className="af-inline" style={{ marginBottom: 12 }}>
        <input type="checkbox" checked={policy.enabled}
          onChange={e => setPolicy({ ...policy, enabled: e.target.checked })} />
        {t("Back up daily", "每天自动备份")}
      </label>
      <div className="automation-fields">
        <label className="admin-field">
          <span className="af-label">{t("Backup destination", "备份目录")}</span>
          <input type="text" value={policy.destination} placeholder={t("nas:appdials or /backups", "nas:appdials 或 /backups")}
            onChange={e => setPolicy({ ...policy, destination: e.target.value })} />
        </label>
        <div className="admin-field">
          <span className="af-label">{t("Time (server time zone)", "执行时间（服务时区）")}</span>
          <TimeField aria-label={t("Backup time", "备份时间")} value={policy.time} disabled={busy || status.running}
            onChange={time => setPolicy({ ...policy, time })} />
        </div>
        <div className="admin-field">
          <span className="af-label">{t("Backups to keep", "保留份数")}</span>
          <Stepper min={1} max={90} value={policy.retain} disabled={busy || status.running}
            aria-label={t("Backups to keep", "保留份数")}
            onChange={retain => setPolicy({ ...policy, retain })} />
        </div>
      </div>
      <p className="hint admin-hint-row">
        <span>
          {t(
            "Use a mounted directory or rclone remote. Verified before rotating old backups.",
            "使用已挂载的独立目录或 rclone 远端，回读校验通过后再轮转。",
          )}
        </span>
        <InfoTip
          label={t("Backup details", "备份说明")}
          text={t(
            "Use a dedicated mounted directory or a configured rclone remote. AppDials verifies each new backup before removing older ones. Store the master key separately for restores.",
            "使用已挂载的独立目录或已配置的 rclone 远端。归档回读校验通过后轮转，恢复时需单独保管的主密钥。",
          )}
        />
      </p>
      <div className="admin-field">
        <span className="af-label">{t("Alert channel", "运营提醒渠道")}</span>
        <Select value={policy.channel_id ?? ""} aria-label={t("Alert channel", "运营提醒渠道")}
          disabled={busy || status.running} onChange={id => setPolicy({ ...policy, channel_id: Number(id) || null })}
          options={[{ value: "", label: t("Off", "关闭") },
            ...channels.filter(c => c.enabled).map(c => ({ value: c.id, label: c.name }))]} />
      </div>
      <p className="hint admin-hint-row">
        <span>
          {t(
            "Checks every 15 minutes for failures, delays, low ratings and anomalies.",
            "每 15 分钟检查采集失败、数据滞后、低分评论与异常波动。",
          )}
        </span>
        <InfoTip
          label={t("Alert rules", "提醒规则")}
          text={t(
            "Every 15 minutes, AppDials checks for repeated collector failures, failed rebuilds or backups, delayed data, new low ratings, and unusual downloads or crashes. It groups alerts and sends recovery updates. Add channels under Subscriptions.",
            "每 15 分钟检查连续采集失败、看板重建失败、数据滞后、新增低分评论、下载或崩溃异常和备份失败。合并推送并通知恢复。可在「订阅推送」添加渠道。",
          )}
        />
      </p>
      <div className="admin-actions">
        <button className="btn primary" disabled={!changed || !policy.time || !Number.isInteger(policy.retain) || policy.retain < 1 ||
          policy.retain > 90 || (policy.enabled && !policy.destination.trim())} onClick={save}>{t("Save settings", "保存设置")}</button>
        <button className="btn" disabled={changed || !policy.destination} onClick={backup}>
          {status.running || (busy && !changed) ? t("Backing up…", "备份中…") : t("Back up and verify", "立即备份并校验")}</button>
      </div>
    </fieldset>
    {status.alerts.time && (
      <p className="hint" style={{ marginTop: 12, marginBottom: 0 }}>
        {t("Last check", "上次检查")} {local(status.alerts.time)} ·{" "}
        {status.alerts.error
          ? adminMessage(status.alerts.error)
          : t(`Active alerts · ${alertCount}`, `当前 ${alertCount} 条提醒`)}
      </p>
    )}
    {Object.entries(status.alerts.active ?? {}).map(([id, text]) => <p key={id}>{adminMessage(text)}</p>)}
    {!!status.history.length && (
      <details className="backup-history">
        <summary>
          {t("Latest backup", "最近备份")} · {local(status.history[0].time)} · {backupResult(status.history[0])}
        </summary>
        {status.history.map(b => (
          <p key={b.name}>{local(b.time)} · {backupResult(b)} · {b.name}
            {b.bytes != null && <> · {(b.bytes / 1048576).toFixed(2)} MB</>}
            {b.sha256 && <><br />SHA-256 {b.sha256}</>}</p>
        ))}
      </details>
    )}
  </AdminSection>;
}
