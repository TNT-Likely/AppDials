/** 订阅推送管理：报告订阅、每日简报、通知渠道与公网设置（分页签 + 抽屉表单）。 */

import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { del, get, patch, post, put } from "../api";
import { Select, useConfirm } from "../components/controls";
import { AdminSkeleton } from "../components/Loading";
import { Drawer, InfoTip, PageTabs } from "../components/ui";
import { t } from "../i18n";
import { channelLabel } from "./fields";
import { adminMessage } from "./messages";
import { AdminSection, CredentialFields, fmtTime, run, useMessage } from "./shared";
import DailyBrief from "./DailyBrief";
import type { AppRow, ChannelRow, ChannelType, SubscriptionRow } from "./types";

type SubTab = "subs" | "brief" | "channels";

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
  const confirm = useConfirm();
  const [params, setParams] = useSearchParams();
  const rawSection = params.get("section");
  const activeTab: SubTab = rawSection === "brief" || rawSection === "channels" ? rawSection : "subs";

  const [types, setTypes] = useState<ChannelType[]>([]);
  const [channels, setChannels] = useState<ChannelRow[] | null>(null);
  const [subs, setSubs] = useState<SubscriptionRow[] | null>(null);
  const [apps, setApps] = useState<AppRow[]>([]);
  const { show, node: msgNode } = useMessage();

  // 渠道表单（抽屉）
  const [newType, setNewType] = useState("bark");
  const [creating, setCreating] = useState<string | null>(null);   // channel type key
  const [editing, setEditing] = useState<number | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [name, setName] = useState("");
  const [testing, setTesting] = useState<number | null>(null);

  // 订阅表单（抽屉）
  const [creatingSub, setCreatingSub] = useState(false);
  const [subChannel, setSubChannel] = useState<number | "">("");
  const [subApp, setSubApp] = useState<number | "">("");
  const [subCadence, setSubCadence] = useState("weekly");
  const [subCron, setSubCron] = useState("");
  const [sending, setSending] = useState<number | null>(null);
  const [editingSub, setEditingSub] = useState<number | null>(null);
  const [editCron, setEditCron] = useState("");

  // 公网地址
  const [publicUrl, setPublicUrl] = useState("");

  const setTab = (next: SubTab) => {
    const updated = new URLSearchParams(params);
    if (next === "subs") updated.delete("section");
    else updated.set("section", next);
    setParams(updated, { replace: true });
  };

  const reload = () => Promise.all([
    get<ChannelRow[]>("/api/notify/channels").then(setChannels),
    get<SubscriptionRow[]>("/api/notify/subscriptions").then(setSubs),
  ]);

  useEffect(() => {
    let mounted = true;
    Promise.all([
      get<ChannelType[]>("/api/notify/channel-types"),
      get<AppRow[]>("/api/apps"),
      get<{ public_url: string }>("/api/notify/settings"),
      get<ChannelRow[]>("/api/notify/channels"),
      get<SubscriptionRow[]>("/api/notify/subscriptions"),
    ]).then(([tList, aList, settings, cList, sList]) => {
      if (!mounted) return;
      setTypes(tList);
      setApps(aList);
      setPublicUrl(settings.public_url);
      setChannels(cList);
      setSubs(sList);
    }, (e: Error) => {
      if (!mounted) return;
      show("err", e.message);
      setChannels([]);
      setSubs([]);
    });
    return () => { mounted = false; };
  }, []);

  const channelList = channels ?? [];
  const subList = subs ?? [];
  const loaded = channels !== null && subs !== null;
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

  const closeChannelForm = () => {
    setCreating(null);
    setEditing(null);
  };

  const submitChannel = () => run(show, async () => {
    if (creating) {
      await post("/api/notify/channels", { type: creating, name, config: form });
    } else if (editing !== null) {
      await patch(`/api/notify/channels/${editing}`, { name, config: form });
    }
    closeChannelForm();
    await reload();
  });

  const testChannel = (id: number) => {
    setTesting(id);
    post<{ ok: boolean; message: string }>(`/api/notify/channels/${id}/test`)
      .then((r) => show(r.ok ? "ok" : "err", r.message), (e: Error) => show("err", e.message))
      .finally(() => setTesting(null));
  };

  const removeChannel = async (ch: ChannelRow) => {
    const count = ch.subscription_count;
    const extra = count ? t(
      ` This also deletes ${count} ${count === 1 ? "subscription" : "subscriptions"}.`,
      `其下 ${count} 条订阅会一并删除。`,
    ) : "";
    if (!await confirm({
      title: t(`Delete “${ch.name}”?`, `删除渠道「${ch.name}」？`),
      message: t("Notifications to this channel will stop.", "发往此渠道的通知将停止。") + extra,
      action: t("Delete channel", "删除渠道"),
    })) return;
    run(show, async () => { await del(`/api/notify/channels/${ch.id}`); await reload(); }, t("Deleted", "已删除"));
  };

  const openNewSub = () => {
    setSubCron("");
    setCreatingSub(true);
  };

  const addSub = () => run(show, async () => {
    if (subChannel === "" || subApp === "") throw new Error(t("Choose a channel and an app first.", "先选择渠道和 App"));
    await post("/api/notify/subscriptions", {
      channel_id: subChannel, app_id: subApp, cadence: subCadence,
      cron: subCron.trim() || null,
    });
    setSubCron("");
    setCreatingSub(false);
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

  const removeSub = async (s: SubscriptionRow) => {
    const label = `${s.app_name} ${CADENCE_LABEL[s.cadence]} → ${s.channel_name}`;
    if (!await confirm({
      title: t("Delete subscription?", "删除订阅？"),
      message: t(`Stop sending “${label}” and revoke its shared links.`, `停止发送「${label}」，同时撤销此订阅的分享链接。`),
      action: t("Delete subscription", "删除订阅"),
    })) return;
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
  const formType = creating ?? channelList.find((c) => c.id === editing)?.type;
  const spec = formType ? typeOf(formType) : undefined;
  const enabledChannels = channelList.filter((c) => c.enabled);

  return (
    <>
      {msgNode}
      <div className="admin-tabs-bar">
        <PageTabs
          ariaLabel={t("Subscription sections", "订阅推送分区")}
          value={activeTab}
          onChange={setTab}
          items={[
            { key: "subs", label: t("Report subscriptions", "报告订阅"), badge: subs?.length },
            { key: "brief", label: t("Daily brief", "每日简报") },
            { key: "channels", label: t("Channels & delivery", "通知渠道与公网设置"), badge: channels?.length },
          ]}
        />
      </div>

      {!loaded ? (
        <AdminSkeleton rows={4} />
      ) : activeTab === "subs" ? (
        <AdminSection
          title={t("Report subscriptions", "报告订阅")}
          actions={
            <button className="btn primary" onClick={openNewSub}>
              {t("＋ New subscription", "＋ 新建订阅")}
            </button>
          }
        >
          <p className="hint admin-hint-row">
            <span>
              {t(
                "Send weekly or monthly reports to your notification channels automatically.",
                "按服务时区自动推送周报或月报至通知渠道。",
              )}
            </span>
            <InfoTip
              label={t("Default schedule details", "默认发送节奏说明")}
              text={t(
                "By default, weekly reports go out on Mondays at 13:00 and monthly reports on the second day of the month at 13:30 (server time). Set a public URL under Channels & delivery to include links.",
                "按服务时区，周报默认周一 13:00 发送，月报默认每月 2 日 13:30 发送。在「通知渠道与公网设置」配置公网地址后，消息将包含「查看详情」链接。",
              )}
            />
          </p>

          {subList.map((s) => (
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
          {!subList.length && (
            <p className="empty">
              {enabledChannels.length
                ? t("No subscriptions yet. Click “+ New subscription” to create one.", "还没有订阅——点右上角「新建订阅」添加第一条。")
                : t("Add a notification channel first under Channels & delivery, then subscribe to reports.", "请先到「通知渠道与公网设置」添加通知渠道，再创建报告订阅。")}
            </p>
          )}
        </AdminSection>
      ) : activeTab === "brief" ? (
        <DailyBrief channels={channelList} show={show} />
      ) : (
        <div className="w-grid">
          <div className="span-8">
            <AdminSection
              title={t("Notification channels", "通知渠道")}
              actions={
                <span className="admin-actions">
                  <Select value={newType} onChange={setNewType} aria-label={t("Channel type", "渠道类型")}
                    options={types.map(type => ({ value: type.key, label: channelLabel(type.key, type.name) }))} />
                  <button className="btn primary" onClick={startCreate}>{t("＋ Add", "＋ 添加")}</button>
                </span>
              }
            >
              <p className="hint">
                {t(
                  "Add a channel and send a test before subscribing to reports. AppDials encrypts and masks saved credentials.",
                  "添加渠道后先点「测试」确认能收到消息，再创建周报或月报订阅。配置加密存储，脱敏显示。",
                )}
              </p>
              {channelList.map((ch) => (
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
              {!channelList.length && (
                <p className="empty">
                  {t("Choose a channel type above to get started.", "还没有渠道——右上角选类型添加第一个。")}
                </p>
              )}
            </AdminSection>
          </div>

          <div className="span-4">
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
                    "Enter a URL recipients can open. Weekly links expire after 7 days, monthly links after 30. Revoke links under Reports. Leave blank to omit links.",
                    "填写收件人可以打开的 AppDials 地址。周报链接 7 天到期，月报链接 30 天到期，可在周报月报中撤销。留空则消息不带链接。",
                  )}
                </span>
              </label>
              <div className="admin-actions">
                <button className="btn primary" onClick={saveSettings}>{t("Save", "保存")}</button>
              </div>
            </AdminSection>
          </div>
        </div>
      )}

      <Drawer
        open={creatingSub}
        title={t("New subscription", "新建订阅")}
        onClose={() => setCreatingSub(false)}
      >
        {!enabledChannels.length && (
          <div className="alert" style={{ marginBottom: 14 }}>
            <span className="txt">
              {t("No active notification channels yet. ", "还没有启用的通知渠道。")}
              <button
                type="button"
                className="btn"
                style={{ marginLeft: 8 }}
                onClick={() => { setCreatingSub(false); setTab("channels"); }}
              >
                {t("Add a channel", "前往添加渠道")}
              </button>
            </span>
          </div>
        )}
        <div className="admin-field">
          <span className="af-label">{t("Channel", "通知渠道")}<em>*</em></span>
          <Select
            value={subChannel}
            onChange={id => setSubChannel(id ? Number(id) : "")}
            aria-label={t("Subscription channel", "订阅渠道")}
            options={[
              { value: "", label: t("Select a channel…", "选择渠道…") },
              ...enabledChannels.map(c => ({ value: c.id, label: c.name })),
            ]}
          />
        </div>
        <div className="admin-field">
          <span className="af-label">{t("App", "应用")}<em>*</em></span>
          <Select
            value={subApp}
            onChange={id => setSubApp(id ? Number(id) : "")}
            aria-label={t("Subscription app", "订阅应用")}
            options={[
              { value: "", label: t("Select an app…", "选择应用…") },
              ...apps.map(a => ({ value: a.id, label: a.name })),
            ]}
          />
        </div>
        <div className="admin-field">
          <span className="af-label">{t("Frequency", "频率")}</span>
          <Select
            value={subCadence}
            onChange={setSubCadence}
            aria-label={t("Frequency", "频率")}
            options={Object.entries(CADENCE_LABEL).map(([value, label]) => ({ value, label }))}
          />
        </div>
        <label className="admin-field">
          <span className="af-label">{t("Custom cron (optional)", "自定义 cron（可选）")}</span>
          <input
            value={subCron}
            onChange={(e) => setSubCron(e.target.value)}
            placeholder={defaultSchedule(subCadence)}
          />
          <span className="af-help">
            {t(
              "5-field cron in the server time zone (minute, hour, day of month, month, day of week). Leave blank for the default cadence.",
              "5 段 cron（分 时 日 月 周），按服务时区执行。留空跟随默认节奏。",
            )}
          </span>
        </label>
        <div className="admin-actions drawer-form-actions">
          <button
            className="btn primary"
            disabled={subChannel === "" || subApp === ""}
            onClick={addSub}
          >
            {t("＋ Subscribe", "＋ 订阅")}
          </button>
          <button className="btn" onClick={() => setCreatingSub(false)}>{t("Cancel", "取消")}</button>
        </div>
      </Drawer>

      <Drawer
        open={formOpen && !!spec}
        title={
          spec
            ? creating
              ? `${t("New channel", "添加渠道")} · ${channelLabel(spec.key, spec.name)}`
              : `${t("Edit channel", "编辑渠道")} · ${name}`
            : ""
        }
        onClose={closeChannelForm}
      >
        {spec && (
          <>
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
            <div className="admin-actions drawer-form-actions">
              <button className="btn primary" onClick={submitChannel}>{t("Save", "保存")}</button>
              <button className="btn" onClick={closeChannelForm}>{t("Cancel", "取消")}</button>
            </div>
          </>
        )}
      </Drawer>
    </>
  );
}
