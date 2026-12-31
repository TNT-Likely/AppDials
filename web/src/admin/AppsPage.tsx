/** 应用与 Target：一个 App 横跨多个平台（Apple App ID / Play 包名 / GitHub 仓库）。 */

import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { del, get, patch, post } from "../api";
import { Select, useConfirm } from "../components/controls";
import { AdminSkeleton } from "../components/Loading";
import { Drawer } from "../components/ui";
import { t } from "../i18n";
import { localField } from "./fields";
import { AdminSection, run, useMessage } from "./shared";
import type { AppRow, Connection, Provider, TargetRow } from "./types";

const PACKAGE_TYPES = ["container", "npm", "maven", "rubygems", "docker", "nuget"] as const;
const PACKAGE_OWNERS = ["org", "user", "self"] as const;
const PACKAGE_LIMIT = 5;

type PackageBinding = {
  name: string;
  type: typeof PACKAGE_TYPES[number];
  owner_type: typeof PACKAGE_OWNERS[number];
};

function packageBindings(config: Record<string, unknown>): PackageBinding[] {
  if (!Array.isArray(config.packages)) return [];
  return config.packages.flatMap((value): PackageBinding[] => {
    if (!value || typeof value !== "object" || typeof value.name !== "string") return [];
    const type = PACKAGE_TYPES.find(kind => kind === value.type) ?? "container";
    const owner_type = PACKAGE_OWNERS.find(owner => owner === value.owner_type) ?? "org";
    return [{ name: value.name, type, owner_type }];
  }).slice(0, PACKAGE_LIMIT);
}

function PackageSettings({ target, saved, close }: {
  target: TargetRow; saved: () => Promise<unknown>; close: () => void;
}) {
  const [items, setItems] = useState(() => packageBindings(target.config).map((row, id) => ({ ...row, id })));
  const next = useRef(items.length);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const nameValid = (name: string) => /^[-A-Za-z0-9@._+/]+$/.test(name.trim())
    && name.trim().split("/").every(part => part && part !== "." && part !== "..");
  const update = (id: number, values: Partial<PackageBinding>) => {
    setItems(rows => rows.map(row => row.id === id ? { ...row, ...values } : row));
  };

  const save = async () => {
    setSaving(true);
    setError("");
    try {
      await patch(`/api/apps/targets/${target.id}`, {
        github_packages: items.map(({ name, type, owner_type }) => ({ name: name.trim(), type, owner_type })),
      });
      await saved();
      close();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("Saving failed.", "保存失败。"));
    } finally {
      setSaving(false);
    }
  };

  return <>
    <p className="hint">{t("Link up to five GitHub packages per repository to read their versions and tags.",
      "每个仓库可绑定最多五个 GitHub 软件包，用于查看版本和标签。")}</p>
    {items.map((row, index) => (
      <fieldset className="admin-field" key={row.id} disabled={saving}>
        <legend>{t(`Package ${index + 1}`, `软件包 ${index + 1}`)}</legend>
        <label className="admin-field">
          <span className="af-label">{t("Package name", "软件包名称")}</span>
          <input value={row.name} placeholder="appdials" maxLength={250}
            spellCheck={false} autoCapitalize="none" onChange={event => update(row.id, { name: event.target.value })} />
        </label>
        <div className="admin-field">
          <span className="af-label">{t("Registry type", "仓库类型")}</span>
          <Select aria-label={t("Registry type", "仓库类型")} value={row.type}
            options={PACKAGE_TYPES.map(type => ({ value: type, label: type === "container" ? "Container (GHCR)" : type }))}
            onChange={type => update(row.id, { type: type as PackageBinding["type"] })} />
        </div>
        <div className="admin-field">
          <span className="af-label">{t("Package owner", "软件包所有者")}</span>
          <Select aria-label={t("Package owner", "软件包所有者")} value={row.owner_type}
            options={[
              { value: "org", label: t("Repository organization", "仓库所属组织") },
              { value: "user", label: t("Repository user (public package)", "仓库所属用户（公开包）") },
              { value: "self", label: t("Authenticated user", "Token 对应用户") },
            ]}
            onChange={owner_type => update(row.id, { owner_type: owner_type as PackageBinding["owner_type"] })} />
        </div>
        <button type="button" className="btn" onClick={() => setItems(rows => rows.filter(item => item.id !== row.id))}>
          {t("Remove package", "移除软件包")}
        </button>
      </fieldset>
    ))}
    {error && <p role="alert" className="admin-msg err">{error}</p>}
    <div className="admin-actions drawer-form-actions">
      <button type="button" className="btn" disabled={saving || items.length >= PACKAGE_LIMIT} onClick={() => {
        const id = next.current++;
        setItems(rows => [...rows, { name: "", type: "container", owner_type: "org", id }]);
      }}>{t("Add package", "添加软件包")}</button>
      <button type="button" className="btn primary" disabled={saving || items.some(row => !nameValid(row.name))}
        onClick={save}>{saving ? t("Saving…", "保存中…") : t("Save", "保存")}</button>
    </div>
  </>;
}

function WebhookSettings({ target }: { target: TargetRow }) {
  const [appleConfig, setAppleConfig] = useState<{ path: string; secret: string } | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const apple = target.provider === "apple";
  const path = apple ? `/api/events/apple/${target.id}` : `/api/events/github/${target.connection_id}`;

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      setAppleConfig(await get<{ path: string; secret: string }>(`${path}/configuration`));
    } catch (err) {
      setError(err instanceof Error ? err.message : t("Setup unavailable.", "暂时无法查看配置。"));
    } finally {
      setLoading(false);
    }
  };

  return <>
    <p className="hint">{t("Use the public HTTPS address of your webhook receiver with this path.",
      "使用回调接收端的公开 HTTPS 地址，加上下方路径。")}</p>
    <label className="admin-field">
      <span className="af-label">{t("Callback path", "回调路径")}</span>
      <input readOnly value={appleConfig?.path ?? path} onFocus={event => event.currentTarget.select()} />
    </label>
    {apple ? <>
      <p className="hint">{t("Set the base webhook secret in Connections. Then copy the app-specific signing phrase into this app’s webhook in App Store Connect.",
        "先在平台连接里填写 Webhook 基础密钥，再将此应用专用的签名短语填到 App Store Connect 的应用回调配置中。")}</p>
      {appleConfig ? <label className="admin-field">
        <span className="af-label">{t("App signing phrase", "应用签名短语")}</span>
        <input value={appleConfig.secret} readOnly spellCheck={false} autoComplete="off"
          onFocus={event => event.currentTarget.select()} />
      </label> : <button type="button" className="btn" disabled={loading} onClick={load}>
        {loading ? t("Loading…", "读取中…") : t("Show signing phrase", "查看签名短语")}
      </button>}
    </> : <p className="hint">{t("In the repository’s webhook settings, choose application/json and use the same secret as the GitHub connection.",
      "在 GitHub 仓库的回调设置中选择 application/json，并填写与 GitHub 平台连接相同的密钥。")}</p>}
    {error && <p role="alert" className="admin-msg err">{error}</p>}
  </>;
}

export default function AppsPage() {
  const confirm = useConfirm();
  const [apps, setApps] = useState<AppRow[] | null>(null);
  const [connections, setConnections] = useState<Connection[]>([]);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [creatingApp, setCreatingApp] = useState(false);
  const [newApp, setNewApp] = useState({ key: "", name: "" });
  const [addingTarget, setAddingTarget] = useState<number | null>(null);   // app id
  const [target, setTarget] = useState({ connection_id: 0, external_id: "", main: false });
  const [packageTarget, setPackageTarget] = useState<TargetRow | null>(null);
  const [webhookTarget, setWebhookTarget] = useState<TargetRow | null>(null);
  const { show, node: msgNode } = useMessage();

  const reload = () => get<AppRow[]>("/api/apps").then(setApps);
  useEffect(() => {
    let mounted = true;
    Promise.all([
      get<AppRow[]>("/api/apps"),
      get<Connection[]>("/api/connections"),
      get<Provider[]>("/api/system/providers"),
    ]).then(([a, c, p]) => {
      if (!mounted) return;
      setApps(a);
      setConnections(c);
      setProviders(p);
    }, (e: Error) => {
      if (!mounted) return;
      show("err", e.message);
      setApps([]);
    });
    return () => { mounted = false; };
  }, []);

  const createApp = () => run(show, async () => {
    await post("/api/apps", newApp);
    setNewApp({ key: "", name: "" });
    setCreatingApp(false);
    await reload();
  }, t("App created", "App 已创建"));

  const openAddTarget = (appId: number) => {
    setTarget({ connection_id: 0, external_id: "", main: false });
    setAddingTarget(appId);
  };

  const addTarget = (appId: number) => run(show, async () => {
    await post(`/api/apps/${appId}/targets`, {
      connection_id: target.connection_id,
      external_id: target.external_id.trim(),
      config: connection?.provider === "github" && target.main ? { main: true } : {},
    });
    setAddingTarget(null);
    setTarget({ connection_id: 0, external_id: "", main: false });
    await reload();
  }, t("Target added. Its collectors are ready.", "已添加目标并自动配置采集器"));

  const removeTarget = async (id: number) => {
    if (!await confirm({
      title: t("Remove target?", "删除目标？"),
      message: t("Its collection schedules will be removed. Historical data stays available.",
        "对应的采集计划将一并删除，历史数据会保留。"),
      action: t("Remove", "删除"),
    })) return;
    run(show, async () => { await del(`/api/apps/targets/${id}`); await reload(); }, t("Deleted", "已删除"));
  };

  const setTargetEnabled = (id: number, enabled: boolean) =>
    run(show, async () => {
      await patch(`/api/apps/targets/${id}`, { enabled });
      await reload();
    }, enabled ? t("Target resumed", "已恢复目标") : t("Target paused. History is preserved.", "目标已停用，历史数据仍保留。"));

  const setAnalyticsRequests = (id: number, allowed: boolean) =>
    run(show, async () => {
      await patch(`/api/apps/targets/${id}`, { create_analytics_requests: allowed });
      await reload();
    });

  const removeApp = async (app: AppRow) => {
    if (!await confirm({
      title: t(`Delete “${app.name}”?`, `删除「${app.name}」？`),
      message: t("This deletes the dashboard, derived data and shared reports. Original files stay in raw/.",
        "看板、派生数据和分享的报告将一并删除。原始文件会保留在 raw/。"),
      action: t("Delete app", "删除应用"),
    })) return;
    run(show, async () => { await del(`/api/apps/${app.id}`); await reload(); }, t("Deleted", "已删除"));
  };

  const list = apps ?? [];
  const providerName = (key: string) => providers.find((p) => p.key === key)?.name ?? key;
  const connection = connections.find((c) => c.id === target.connection_id);
  const provider = providers.find((p) => p.key === connection?.provider);
  const targetField = provider && localField(provider.target_field, provider.key);
  const targetApp = addingTarget !== null ? list.find((a) => a.id === addingTarget) : undefined;

  return (
    <>
      {msgNode}
      <div className="admin-toolbar">
        <div className="admin-actions">
          <Link className="btn primary" to="/setup">{t("Connect an app", "接入应用")}</Link>
          <button className="btn" onClick={() => setCreatingApp(true)}>{t("＋ New app", "＋ 新建 App")}</button>
        </div>
        <span className="admin-toolbar-note">
          {t(
            "Link platform targets under each app to create collectors automatically.",
            "在应用下添加平台目标后，对应的采集任务会自动出现在「采集器」页。",
          )}
        </span>
      </div>

      {apps === null ? (
        <AdminSkeleton rows={4} />
      ) : list.length === 0 ? (
        <AdminSection title={t("Apps", "应用")}>
          <p className="empty">
            {t("No apps yet. Connect an app or create one above.", "还没有应用——点上方「接入应用」或「新建 App」开始。")}
          </p>
        </AdminSection>
      ) : (
        list.map((app) => (
          <AdminSection
            key={app.id}
            title={`${app.icon ?? "📱"} ${app.name} · ${app.key}`}
            actions={
              <span className="admin-actions">
                <button className="btn" onClick={() => openAddTarget(app.id)}>{t("＋ Add target", "＋ 添加目标")}</button>
                <button className="btn danger" onClick={() => removeApp(app)}>{t("Delete app", "删除 App")}</button>
              </span>
            }
          >
            {["apple", "play"].filter(key => app.targets.filter(row =>
              row.provider === key && row.enabled && connections.some(conn => conn.id === row.connection_id && conn.enabled)).length > 1
            ).map(key => (
              <div className="alert" key={key}>{t(
                `More than one active ${providerName(key)} target. The dashboard uses the oldest active binding. Pause the others to select a different target and keep their history.`,
                `${providerName(key)} 有多个目标启用。看板会读取最早启用的绑定。停用其余目标可切换取数对象并保留历史。`,
              )}</div>
            ))}
            {app.targets.length === 0 ? (
              <p className="empty">
                {t("No targets linked yet. Add a target to start collecting data.", "还没有关联目标——点右上角「添加目标」开始采集。")}
              </p>
            ) : (
              <div className="scroll-x">
                <table className="data">
                  <thead>
                    <tr>
                      <th>{t("Platform", "平台")}</th>
                      <th>{t("Connection", "连接")}</th>
                      <th>{t("Identifier", "标识")}</th>
                      <th>{t("Settings", "配置")}</th>
                      <th></th>
                    </tr>
                  </thead>
                  <tbody>
                    {app.targets.map((row) => (
                      <tr key={row.id}>
                        <td>{providerName(row.provider)}</td>
                        <td>{row.connection_name}</td>
                        <td><code>{row.external_id}</code></td>
                        <td>
                          {!row.enabled && <span className="hint">{t("Paused", "已停用")}</span>}
                          {row.enabled && row.config.main ? t("Primary", "主仓") : ""}
                          {row.provider === "apple" && (
                            <label className="af-inline">
                              <input type="checkbox" checked={row.config.create_analytics_requests !== false}
                                onChange={e => setAnalyticsRequests(row.id, e.target.checked)} />
                              {t("Create missing Analytics requests", "创建缺少的 Analytics 请求")}
                            </label>
                          )}
                        </td>
                        <td className="admin-actions">
                          {row.provider === "github" && (
                            <button className="btn" onClick={() => setPackageTarget(row)}>
                              {t("Packages", "软件包")}
                            </button>
                          )}
                          {row.enabled && (row.provider === "apple" || row.provider === "github") && (
                            <button className="btn" onClick={() => setWebhookTarget(row)}>
                              {t("Webhook", "平台回调")}
                            </button>
                          )}
                          <button className="btn" onClick={() => setTargetEnabled(row.id, !row.enabled)}>
                            {row.enabled ? t("Pause", "停用") : t("Resume", "恢复")}
                          </button>
                          <button className="btn danger" onClick={() => removeTarget(row.id)}>{t("Delete", "删除")}</button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </AdminSection>
        ))
      )}

      <Drawer
        open={creatingApp}
        title={t("New app", "新建 App")}
        onClose={() => setCreatingApp(false)}
      >
        <p className="hint">
          {t(
            "After creating an app, add a target by choosing a connection and entering the platform ID. AppDials sets up the corresponding collectors automatically.",
            "创建应用后，选择连接并填写平台标识来添加目标。对应的采集任务会自动出现在「采集器」页。",
          )}
        </p>
        <label className="admin-field">
          <span className="af-label">{t("App key", "应用标识")}<em>*</em></span>
          <input
            placeholder={t("e.g. orbit (used in URLs)", "用于网址，如 orbit")}
            value={newApp.key}
            autoCapitalize="none"
            spellCheck={false}
            onChange={(e) => setNewApp({ ...newApp, key: e.target.value })}
          />
        </label>
        <label className="admin-field">
          <span className="af-label">{t("Display name", "显示名称")}<em>*</em></span>
          <input
            placeholder={t("Display name", "显示名称")}
            value={newApp.name}
            onChange={(e) => setNewApp({ ...newApp, name: e.target.value })}
          />
        </label>
        <div className="admin-actions drawer-form-actions">
          <button className="btn primary" disabled={!newApp.key.trim() || !newApp.name.trim()} onClick={createApp}>
            {t("Create", "创建")}
          </button>
          <button className="btn" onClick={() => setCreatingApp(false)}>{t("Cancel", "取消")}</button>
        </div>
      </Drawer>

      <Drawer
        open={addingTarget !== null}
        title={targetApp ? `${t("Add target", "添加目标")} · ${targetApp.name}` : t("Add target", "添加目标")}
        onClose={() => setAddingTarget(null)}
      >
        <div className="admin-field">
          <span className="af-label">{t("Connection", "连接")}<em>*</em></span>
          <Select
            aria-label={t("Connection", "连接")}
            value={target.connection_id}
            onChange={id => setTarget({ ...target, connection_id: Number(id) })}
            options={[
              { value: 0, label: t("Select a connection…", "选择连接…") },
              ...connections.map(c => ({ value: c.id, label: `${providerName(c.provider)} · ${c.name}` })),
            ]}
          />
        </div>
        <label className="admin-field">
          <span className="af-label">{targetField?.label || t("Identifier", "标识")}<em>*</em></span>
          <input
            placeholder={targetField?.placeholder || targetField?.label || t("Identifier", "标识")}
            value={target.external_id}
            autoCapitalize="none"
            spellCheck={false}
            onChange={(e) => setTarget({ ...target, external_id: e.target.value })}
          />
          {targetField?.help && <span className="af-help">{targetField.help}</span>}
        </label>
        {provider?.key === "github" && (
          <label className="af-inline" style={{ marginBottom: 12 }}>
            <input
              type="checkbox"
              checked={target.main}
              onChange={(e) => setTarget({ ...target, main: e.target.checked })}
            />
            {t("Primary repository for stars and direct downloads", "主仓库（看板的 Star 和直装数据来自这里）")}
          </label>
        )}
        <div className="admin-actions drawer-form-actions">
          <button
            className="btn primary"
            disabled={!target.connection_id || !target.external_id.trim() || addingTarget === null}
            onClick={() => addingTarget !== null && addTarget(addingTarget)}
          >
            {t("Add", "添加")}
          </button>
          <button className="btn" onClick={() => setAddingTarget(null)}>{t("Cancel", "取消")}</button>
        </div>
      </Drawer>
      <Drawer
        open={packageTarget !== null}
        title={packageTarget ? `GitHub Packages · ${packageTarget.external_id}` : "GitHub Packages"}
        onClose={() => setPackageTarget(null)}
      >
        {packageTarget && <PackageSettings key={packageTarget.id} target={packageTarget}
          saved={reload} close={() => setPackageTarget(null)} />}
      </Drawer>
      <Drawer
        open={webhookTarget !== null}
        title={webhookTarget ? `${t("Webhook", "平台回调")} · ${webhookTarget.external_id}` : t("Webhook", "平台回调")}
        onClose={() => setWebhookTarget(null)}
      >
        {webhookTarget && <WebhookSettings key={webhookTarget.id} target={webhookTarget} />}
      </Drawer>
    </>
  );
}
