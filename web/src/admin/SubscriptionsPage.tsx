/** 订阅推送管理：通知渠道（声明驱动表单）、报告订阅、每日简报、公网地址设置。 */

import { useEffect, useState } from "react";
import { del, get, patch, post, put } from "../api";
import { t } from "../i18n";
import { channelLabel } from "./fields";
import { adminMessage } from "./messages";
import { AdminSection, CredentialFields, fmtTime, run, useMessage } from "./shared";
import DailyBrief from "./DailyBrief";
import type { AppRow, ChannelRow, ChannelType, SubscriptionRow } from "./types";

const CADENCE_LABEL: Record<string, string> = {
  weekly: t("Weekly", "周报"),
  monthly: t("Monthly", "月报"),
};

function defaultSchedule(cadence: string) {
  return cadence === "weekly"
    ? t("Default · Mondays at 13:00", "留空用默认（周一 13:00）")
    : t("Default · 2nd of each month, 13:30", "留空用默认（每月 2 日 13:30）");
}

export default function SubscriptionsPage() {
  const [types, setTypes] = useState<ChannelType[]>([]);
  const [channels, setChannels] = useState<ChannelRow[]>([]);
  const [subs, setSubs] = useState<SubscriptionRow[]>([]);
  const [apps, setApps] = useState<AppRow[]>([]);
  const { show, node: msgNode } = useMessage();

  // 渠道表单
  const [newType, setNewType] = useState("bark");
  const [creating, setCreating] = useState<string | null>(null);   // channel type key
  const [editing, setEditing] = useState<number | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [name, setName] = useState("");
  const [testing, setTesting] = useState<number | null>(null);

  // 订阅表单
  const [subChannel, setSubChannel] = useState<number | "">("");
  const [subApp, setSubApp] = useState<number | "">("");
  const [subCadence, setSubCadence] = useState("weekly");
  const [subCron, setSubCron] = useState("");
  const [sending, setSending] = useState<number | null>(null);
  const [editingSub, setEditingSub] = useState<number | null>(null);
  const [editCron, setEditCron] = useState("");

  // 公网地址
  const [publicUrl, setPublicUrl] = useState("");

  const reload = () => Promise.all([
    get<ChannelRow[]>("/api/notify/channels").then(setChannels),
    get<SubscriptionRow[]>("/api/notify/subscriptions").then(setSubs),
  ]);

  useEffect(() => {
    get<ChannelType[]>("/api/notify/channel-types").then(setTypes);
    get<AppRow[]>("/api/apps").then(setApps);
    get<{ public_url: string }>("/api/notify/settings").then((s) => setPublicUrl(s.public_url));
    reload();
  }, []);

  const typeOf = (key: string) => types.find((type) => type.key === key);

  const startCreate = () => {
    setCreating(newType);
    setEditing(null);
    setForm({});
    setName(channelLabel(newType, typeOf(newType)?.name ?? newType));
  };

  const startEdit = (ch: ChannelRow) => {
    setEditing(ch.id);
    setCreating(null);
    setForm({ ...ch.config });
    setName(ch.name);
  };

  const submitChannel = () => run(show, async () => {
    if (creating) {
      await post("/api/notify/channels", { type: creating, name, config: form });
    } else if (editing !== null) {
      await patch(`/api/notify/channels/${editing}`, { name, config: form });
    }
    setCreating(null);
    setEditing(null);
    await reload();
  });

  const testChannel = (id: number) => {
    setTesting(id);
    post<{ ok: boolean; message: string }>(`/api/notify/channels/${id}/test`)
      .then((r) => show(r.ok ? "ok" : "err", r.message), (e: Error) => show("err", e.message))
      .finally(() => setTesting(null));
  };

  const removeChannel = (ch: ChannelRow) => {
    const count = ch.subscription_count;
    const extra = count ? t(
      ` This also deletes ${count} ${count === 1 ? "subscription" : "subscriptions"}.`,
      `其下 ${count} 条订阅会一并删除。`,
    ) : "";
    if (!window.confirm(t(`Delete “${ch.name}”?`, `删除渠道「${ch.name}」？`) + extra)) return;
    run(show, async () => { await del(`/api/notify/channels/${ch.id}`); await reload(); }, t("Deleted", "已删除"));
  };

  const addSub = () => run(show, async () => {
    if (subChannel === "" || subApp === "") throw new Error(t("Choose a channel and an app first.", "先选择渠道和 App"));
    await post("/api/notify/subscriptions", {
      channel_id: subChannel, app_id: subApp, cadence: subCadence,
      cron: subCron.trim() || null,
    });
    setSubCron("");
    await reload();
  }, t("Subscription added", "已订阅"));

  const toggleSub = (s: SubscriptionRow) => run(show, async () => {
    await patch(`/api/notify/subscriptions/${s.id}`, { enabled: !s.enabled });
    await reload();
  }, s.enabled ? t("Disabled", "已停用") : t("Enabled", "已启用"));

  const startEditCron = (s: SubscriptionRow) => {
    setEditingSub(s.id);
    setEditCron(s.cron ?? "");
  };

  const saveCron = (s: SubscriptionRow) => run(show, async () => {
    await patch(`/api/notify/subscriptions/${s.id}`, { cron: editCron });
    setEditingSub(null);
    await reload();
  }, t("Schedule updated", "发送时间已更新"));

  const removeSub = (s: SubscriptionRow) => {
    const label = `${s.app_name} ${CADENCE_LABEL[s.cadence]} → ${s.channel_name}`;
    if (!window.confirm(t(`Delete the subscription “${label}”?`, `删除「${label}」的订阅？`))) return;
    run(show, async () => { await del(`/api/notify/subscriptions/${s.id}`); await reload(); }, t("Deleted", "已删除"));
  };

  const sendNow = (s: SubscriptionRow) => {
    setSending(s.id);
    post<{ message: string }>(`/api/notify/subscriptions/${s.id}/send`)
      .then((r) => {
        show("ok", r.message);
        // 发送在后台跑（聚合 + 推送是秒级到十秒级），稍后自动刷新一次看结果
        setTimeout(() => { reload(); }, 4000);
      }, (e: Error) => show("err", e.message))
      .finally(() => setSending(null));
  };

  const saveSettings = () => run(show, async () => {
    const r = await put<{ public_url: string }>("/api/notify/settings",
                                                { public_url: publicUrl });
    setPublicUrl(r.public_url);
  });

  const formOpen = creating !== null || editing !== null;
  const formType = creating ?? channels.find((c) => c.id === editing)?.type;
  const spec = formType ? typeOf(formType) : undefined;

  return (
    <>
      {msgNode}
      <AdminSection
        title={t("Notification channels", "通知渠道")}
        actions={
          <span className="admin-actions">
            <select value={newType} onChange={(e) => setNewType(e.target.value)}>
              {types.map((type) => (
                <option key={type.key} value={type.key}>{channelLabel(type.key, type.name)}</option>
              ))}
            </select>
            <button className="btn" onClick={startCreate}>{t("＋ Add", "＋ 添加")}</button>
          </span>
        }
      >
        <p className="hint">
          {t(
            "Add a channel and send a test before subscribing to reports. AppDials encrypts and masks saved credentials.",
            "添加渠道后先点「测试」确认能收到消息，再创建周报或月报订阅。配置加密存储，脱敏显示。",
          )}
        </p>
        {channels.map((ch) => (
          <div className="conn-row" key={ch.id}>
            <div className="conn-main">
              <span className="src-chip">{channelLabel(ch.type, ch.type_name)}</span>
              <b>{ch.name}</b>
              <span className="conn-test">
                {!ch.enabled && <em>{t("Disabled", "已停用")}</em>}
                {ch.enabled && (ch.subscription_count
                  ? t(
                    `${ch.subscription_count} ${ch.subscription_count === 1 ? "subscription" : "subscriptions"}`,
                    `${ch.subscription_count} 条订阅在用`,
                  )
                  : t("No subscriptions", "还没有订阅"))}
              </span>
            </div>
            <div className="conn-actions">
              <button className="btn" disabled={testing === ch.id} onClick={() => testChannel(ch.id)}>
                {testing === ch.id ? t("Sending…", "发送中…") : t("Test", "测试")}
              </button>
              <button className="btn" onClick={() => startEdit(ch)}>{t("Edit", "编辑")}</button>
              <button className="btn danger" onClick={() => removeChannel(ch)}>{t("Delete", "删除")}</button>
            </div>
          </div>
        ))}
        {!channels.length && <p className="empty">{t("Choose a channel type above to get started.", "还没有渠道——右上角选类型添加第一个。")}</p>}
      </AdminSection>

      {formOpen && spec && (
        <AdminSection title={creating
          ? `${t("New channel", "添加渠道")} · ${channelLabel(spec.key, spec.name)}`
          : `${t("Edit channel", "编辑渠道")} · ${name}`}>
          <label className="admin-field">
            <span className="af-label">{t("Name", "名称")}</span>
            <input value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <CredentialFields
            type={spec.key}
            fields={spec.fields}
            values={form}
            onChange={(k, v) => setForm((old) => ({ ...old, [k]: v }))}
            isEdit={editing !== null}
          />
          <div className="admin-actions">
            <button className="btn primary" onClick={submitChannel}>{t("Save", "保存")}</button>
            <button className="btn" onClick={() => { setCreating(null); setEditing(null); }}>{t("Cancel", "取消")}</button>
          </div>
        </AdminSection>
      )}

      <AdminSection title={t("Report subscriptions", "报告订阅")}>
        <p className="hint">
          {t(
            "By default, weekly reports go out on Mondays at 13:00 and monthly reports on the second day of the month at 13:30 (server time). Set a public URL below to include links.",
            "按服务时区，周报默认周一 13:00 发送，月报默认每月 2 日 13:30 发送。在下方配置公网地址后，消息将包含「查看详情」链接。",
          )}
        </p>
        <div className="admin-inline-form">
          <select value={subChannel} onChange={(e) => setSubChannel(e.target.value ? Number(e.target.value) : "")}>
            <option value="">{t("Select a channel…", "选择渠道…")}</option>
            {channels.filter((c) => c.enabled).map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
          <select value={subApp} onChange={(e) => setSubApp(e.target.value ? Number(e.target.value) : "")}>
            <option value="">{t("Select an app…", "选择 App…")}</option>
            {apps.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
          <select value={subCadence} onChange={(e) => setSubCadence(e.target.value)}>
            <option value="weekly">{CADENCE_LABEL.weekly}</option>
            <option value="monthly">{CADENCE_LABEL.monthly}</option>
          </select>
          <input
            value={subCron}
            onChange={(e) => setSubCron(e.target.value)}
            placeholder={t("Custom cron (optional)", "自定义 cron（留空用默认节奏）")}
            style={{ width: 220, maxWidth: "100%" }}
          />
          <button className="btn primary" onClick={addSub}>{t("＋ Subscribe", "＋ 订阅")}</button>
        </div>

        {subs.map((s) => (
          <div className="conn-row" key={s.id}>
            <div className="conn-main">
              <span className={`src-chip ${s.cadence === "weekly" ? "ios" : "play"}`}>
                {CADENCE_LABEL[s.cadence] ?? s.cadence}
              </span>
              <b>{s.app_name}</b>
              <span>→ {s.channel_name}</span>
              <span className="conn-test">
                <code>{s.effective_cron}</code>
                {!s.enabled && <em> · {t("Disabled", "已停用")}</em>}
                {s.last_status === "ok" && ` · ✔ ${t("Last sent", "上次发送")} ${fmtTime(s.last_sent_at)}`}
                {s.last_status === "failed" && <em> · ✘ {adminMessage(s.last_error ?? "")}</em>}
                {!s.last_status && t(" · Never sent", " · 还没发送过")}
              </span>
            </div>
            <div className="conn-actions">
              <button className="btn" disabled={sending === s.id} onClick={() => sendNow(s)}>
                {sending === s.id ? t("Sending…", "发送中…") : t("Send now", "立即发送")}
              </button>
              <button className="btn" onClick={() => startEditCron(s)}>{t("Edit schedule", "改时间")}</button>
              <button className="btn" onClick={() => toggleSub(s)}>{s.enabled ? t("Disable", "停用") : t("Enable", "启用")}</button>
              <button className="btn danger" onClick={() => removeSub(s)}>{t("Delete", "删除")}</button>
            </div>
            {editingSub === s.id && (
              <div className="admin-inline-form sub-cron-edit">
                <input
                  autoFocus
                  value={editCron}
                  onChange={(e) => setEditCron(e.target.value)}
                  placeholder={defaultSchedule(s.cadence)}
                  style={{ width: 260, maxWidth: "100%" }}
                />
                <span className="af-help">{t("Cron uses the server time zone (minute, hour, day of month, month, day of week).", "5 段 cron：分 时 日 月 周，按系统时区执行")}</span>
                <button className="btn primary" onClick={() => saveCron(s)}>{t("Save", "保存")}</button>
                <button className="btn" onClick={() => setEditingSub(null)}>{t("Cancel", "取消")}</button>
              </div>
            )}
          </div>
        ))}
        {!subs.length && <p className="empty">{t("No subscriptions yet.", "还没有订阅。")}</p>}
      </AdminSection>

      <DailyBrief channels={channels} show={show} />

      <AdminSection title={t("Delivery settings", "发送设置")}>
        <label className="admin-field">
          <span className="af-label">{t("Public URL", "公网地址")}</span>
          <input
            value={publicUrl}
            onChange={(e) => setPublicUrl(e.target.value)}
            placeholder="https://metrics.example.com"
          />
          <span className="af-help">
            {t(
              "Enter an AppDials URL that recipients can open. Each signed link grants access to one report without signing in. Leave blank to omit links.",
              "填写收件人可以打开的 AppDials 地址。每个签名链接仅允许免登录查看当期报告。留空则消息不带链接。",
            )}
          </span>
        </label>
        <div className="admin-actions">
          <button className="btn primary" onClick={saveSettings}>{t("Save", "保存")}</button>
        </div>
      </AdminSection>
    </>
  );
}
