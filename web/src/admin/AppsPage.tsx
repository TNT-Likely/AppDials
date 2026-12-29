/** 应用与 Target：一个 App 横跨多个平台（Apple App ID / Play 包名 / GitHub 仓库）。 */

import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { del, get, patch, post } from "../api";
import { Select, useConfirm } from "../components/controls";
import { AdminSkeleton } from "../components/Loading";
import { Drawer } from "../components/ui";
import { t } from "../i18n";
import { localField } from "./fields";
import { AdminSection, run, useMessage } from "./shared";
import type { AppRow, Connection, Provider } from "./types";


export default function AppsPage() {
  const confirm = useConfirm();
  const [apps, setApps] = useState<AppRow[] | null>(null);
  const [connections, setConnections] = useState<Connection[]>([]);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [creatingApp, setCreatingApp] = useState(false);
  const [newApp, setNewApp] = useState({ key: "", name: "" });
  const [addingTarget, setAddingTarget] = useState<number | null>(null);   // app id
  const [target, setTarget] = useState({ connection_id: 0, external_id: "", main: false });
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
    </>
  );
}
