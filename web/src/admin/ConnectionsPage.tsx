/** 连接（凭据）管理：声明驱动的表单、测试连接、脱敏回显。 */

import { useEffect, useState } from "react";
import { del, get, patch, post } from "../api";
import { useConfirm } from "../components/controls";
import { AdminSkeleton } from "../components/Loading";
import { Drawer, InfoTip } from "../components/ui";
import { t } from "../i18n";
import { adminMessage } from "./messages";
import { AdminSection, CredentialFields, fmtTime, run, useMessage } from "./shared";
import type { Connection, Provider, TestResult } from "./types";


export default function ConnectionsPage() {
  const confirm = useConfirm();
  const [providers, setProviders] = useState<Provider[]>([]);
  const [connections, setConnections] = useState<Connection[] | null>(null);
  const [creating, setCreating] = useState<string | null>(null);   // provider key
  const [editing, setEditing] = useState<number | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [name, setName] = useState("");
  const [testing, setTesting] = useState<number | null>(null);
  const [testResult, setTestResult] = useState<Record<number, TestResult>>({});
  const { show, node: msgNode } = useMessage();

  const reload = () => get<Connection[]>("/api/connections").then(setConnections);

  useEffect(() => {
    let mounted = true;
    Promise.all([
      get<Provider[]>("/api/system/providers"),
      get<Connection[]>("/api/connections"),
    ]).then(([p, c]) => {
      if (!mounted) return;
      setProviders(p);
      setConnections(c);
    }, (e: Error) => {
      if (!mounted) return;
      show("err", e.message);
      setConnections([]);
    });
    return () => { mounted = false; };
  }, []);

  const providerOf = (key: string) => providers.find((p) => p.key === key);

  const startCreate = (provider: string) => {
    setCreating(provider);
    setEditing(null);
    setForm({});
    setName(providerOf(provider)?.name ?? provider);
  };

  const startEdit = (conn: Connection) => {
    setEditing(conn.id);
    setCreating(null);
    setForm({ ...conn.credentials });
    setName(conn.name);
  };

  const closeForm = () => {
    setCreating(null);
    setEditing(null);
  };

  const submit = () => run(show, async () => {
    if (creating) {
      await post("/api/connections", { provider: creating, name, credentials: form });
    } else if (editing !== null) {
      await patch(`/api/connections/${editing}`, { name, credentials: form });
    }
    closeForm();
    await reload();
  });

  const test = (id: number) => {
    setTesting(id);
    post<TestResult>(`/api/connections/${id}/test`)
      .then((r) => {
        setTestResult((old) => ({ ...old, [id]: r }));
        show(r.ok ? "ok" : "err", r.message);
      }, (e: Error) => show("err", e.message))
      .finally(() => { setTesting(null); reload(); });
  };

  const remove = async (conn: Connection) => {
    if (!await confirm({
      title: t(`Delete “${conn.name}”?`, `删除连接「${conn.name}」？`),
      message: t("This deletes all its targets and schedules. Run history stays available.",
        "对应的目标与调度配置将一并删除。历史执行记录会保留。"),
      action: t("Delete connection", "删除连接"),
    })) return;
    run(show, async () => { await del(`/api/connections/${conn.id}`); await reload(); }, t("Deleted", "已删除"));
  };

  const list = connections ?? [];
  const formOpen = creating !== null || editing !== null;
  const formProvider = creating ?? list.find((c) => c.id === editing)?.provider;
  const spec = formProvider ? providerOf(formProvider) : undefined;

  return (
    <>
      {msgNode}
      {connections === null ? (
        <AdminSkeleton rows={4} />
      ) : (
        <AdminSection
          title={t("Platform connections", "平台连接")}
          actions={
            <span className="admin-actions">
              {providers.map((p) => (
                <button key={p.key} className="btn" onClick={() => startCreate(p.key)}>
                  ＋ {p.name}
                </button>
              ))}
            </span>
          }
        >
          <p className="hint admin-hint-row">
            <span>
              {t(
                "Add one connection per account, then link app IDs, package names and repositories under Apps.",
                "每个账号对应一个连接，添加后在「应用」页关联 App ID、包名和仓库。",
              )}
            </span>
            <InfoTip
              label={t("Credential storage details", "凭据说明")}
              text={
                <>
                  {t(
                    "Enter account settings such as the vendor number or Cloud Storage bucket here. AppDials encrypts saved credentials and displays them as ",
                    "在这里填写 Vendor Number、GCS 桶名等账号配置。凭据加密存储，已配置的凭据显示为 ",
                  )}
                  <code>******</code>
                  {t(".", "。")}
                </>
              }
            />
          </p>

          {list.map((conn) => (
            <div className="conn-row" key={conn.id}>
              <div className="conn-main">
                <span className={`src-chip ${conn.provider === "apple" ? "ios" : conn.provider}`}>
                  {providerOf(conn.provider)?.name ?? conn.provider}
                </span>
                <b>{conn.name}</b>
                <span className="conn-test">
                  {conn.last_test_ok === true && `✔ ${t("Test passed", "测试通过")} ${fmtTime(conn.last_test_at)}`}
                  {conn.last_test_ok === false && <em>✘ {adminMessage(conn.last_test_error ?? "")}</em>}
                  {conn.last_test_ok === null && t("Untested", "尚未测试")}
                </span>
              </div>
              <div className="conn-actions">
                <button className="btn" disabled={testing === conn.id} onClick={() => test(conn.id)}>
                  {testing === conn.id ? t("Testing…", "测试中…") : t("Test connection", "测试连接")}
                </button>
                <button className="btn" onClick={() => startEdit(conn)}>{t("Edit", "编辑")}</button>
                <button className="btn danger" onClick={() => remove(conn)}>{t("Delete", "删除")}</button>
              </div>
              {testResult[conn.id]?.detail?.apps != null && (
                <div className="conn-discovered">
                  {t("Apps found · ", "账号下的 App：")}
                  {(testResult[conn.id].detail.apps as { id: string; name: string }[])
                    .map((a) => `${a.name} (${a.id})`).join(" · ")}
                  {t(" · Add these as targets under Apps.", " · 在「应用」页添加为目标。")}
                </div>
              )}
            </div>
          ))}
          {!list.length && (
            <p className="empty">
              {t("Choose a platform above to connect your first account.", "还没有连接——点上方按钮添加第一个平台账号。")}
            </p>
          )}
        </AdminSection>
      )}

      <Drawer
        open={formOpen && !!spec}
        title={
          spec
            ? creating
              ? `${t("New connection", "新建连接")} · ${spec.name}`
              : `${t("Edit connection", "编辑连接")} · ${name}`
            : ""
        }
        onClose={closeForm}
      >
        {spec && (
          <>
            <label className="admin-field">
              <span className="af-label">{t("Name", "名称")}</span>
              <input value={name} onChange={(e) => setName(e.target.value)} />
            </label>
            <CredentialFields
              type={spec.key}
              fields={spec.credential_fields}
              values={form}
              onChange={(k, v) => setForm((old) => ({ ...old, [k]: v }))}
              isEdit={editing !== null}
            />
            <div className="admin-actions drawer-form-actions">
              <button className="btn primary" onClick={submit}>{t("Save", "保存")}</button>
              <button className="btn" onClick={closeForm}>{t("Cancel", "取消")}</button>
            </div>
          </>
        )}
      </Drawer>
    </>
  );
}
