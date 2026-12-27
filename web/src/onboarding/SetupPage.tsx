import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { get, post, patch } from "../api";
import { LanguageSwitch, t } from "../i18n";
import { collectorLabel, localField } from "../admin/fields";
import { adminMessage } from "../admin/messages";
import { CredentialFields, fmtTime } from "../admin/shared";
import type { AppRow, CollectorRow, Connection, Provider, TargetRow, TestResult } from "../admin/types";
import "./onboarding.css";

interface SetupData {
  providers: Provider[];
  apps: AppRow[];
  connections: Connection[];
}

interface Binding {
  app: AppRow;
  target: TargetRow;
}

const initialCollectors: Record<string, string[]> = {
  github: ["github.repos"],
  apple: ["apple.sales", "apple.analytics", "apple.versions", "apple.reviews"],
  play: ["play.gcs_reports", "play.public_listing", "play.reviews"],
};

const setupKey = (name: string) => name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 100).replace(/-$/, "");

export function FirstRun({ appKey }: { appKey?: string }) {
  const start = appKey ? `/setup?app=${encodeURIComponent(appKey)}` : "/setup";
  return (
    <section className="card onboarding-first">
      <h2>{t("Start with your app", "从你的应用开始")}</h2>
      <p>{t("Connect a store account or a public GitHub repository. You can explore the example dashboard without any credentials.", "接入商店账号或公开的 GitHub 仓库。无需凭据也可以先体验示例看板。")}</p>
      <div className="onboarding-actions">
        <Link className="btn primary" to={start}>{t("Connect an app", "接入应用")}</Link>
        <Link className="btn" to="/demo/overview">{t("Explore demo", "体验演示")}</Link>
      </div>
    </section>
  );
}

export function SetupPage() {
  const [params, setParams] = useSearchParams();
  const requestedApp = params.get("app");
  const requestedTarget = Number(params.get("target"));
  const [setup, setSetup] = useState<SetupData>();
  const [providerKey, setProviderKey] = useState("github");
  const [connectionId, setConnectionId] = useState(0);
  const [savedConnection, setSavedConnection] = useState<Connection>();
  const attemptedConnectionKey = useRef<string | undefined>(undefined);
  const [connectionName, setConnectionName] = useState("");
  const [credentials, setCredentials] = useState<Record<string, string>>({});
  const [connectionCheck, setConnectionCheck] = useState<TestResult>();
  const [check, setCheck] = useState<TestResult>();
  const [identifier, setIdentifier] = useState("");
  const [appId, setAppId] = useState(0);
  const [name, setName] = useState("");
  const [key, setKey] = useState("");
  const [allowRequests, setAllowRequests] = useState(false);
  const [binding, setBinding] = useState<Binding>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let mounted = true;
    Promise.all([get<Provider[]>("/api/system/providers"), get<AppRow[]>("/api/apps"), get<Connection[]>("/api/connections")])
      .then(([providers, apps, connections]) => {
        if (!mounted) return;
        setSetup({ providers, apps, connections });
        const app = apps.find(app => app.enabled && app.key === requestedApp);
        const target = app?.targets.find(target => target.enabled && target.id === requestedTarget);
        setBinding(app && target ? { app, target } : undefined);
        setAppId(app?.id ?? 0);
        setConnectionId(connections.find(conn => conn.enabled && conn.provider === "github")?.id ?? 0);
      }, e => { if (mounted) setError(String(e.message || e)); });
    return () => { mounted = false; };
  }, [requestedApp, requestedTarget]);

  const provider = setup?.providers.find(item => item.key === providerKey);
  const connections = setup?.connections.filter(conn => conn.provider === providerKey && conn.enabled) ?? [];
  const discovered = (connectionCheck?.detail.apps ?? []) as { id: string; name: string | null; bundle_id: string | null }[];
  const selectedName = discovered.find(app => app.id === identifier)?.name;
  const canChangeConnection = !!connectionCheck;

  function resetConnection() {
    setSavedConnection(undefined);
    attemptedConnectionKey.current = undefined;
    setConnectionCheck(undefined);
    setCheck(undefined);
    setIdentifier("");
    setCredentials({});
    setConnectionName("");
    setAllowRequests(false);
    setError("");
  }

  function pickProvider(value: string) {
    resetConnection();
    setProviderKey(value);
    setConnectionId(setup?.connections.find(conn => conn.enabled && conn.provider === value)?.id ?? 0);
  }

  function enterIdentifier(value: string) {
    setIdentifier(value);
    setCheck(undefined);
    setError("");
  }

  async function perform(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      setError(adminMessage(e instanceof Error ? e.message : String(e)));
    } finally {
      setBusy(false);
    }
  }

  const verifyConnection = (event: FormEvent) => {
    event.preventDefault();
    if (!provider || !setup || busy) return;
    return perform(async () => {
      let conn = connections.find(item => item.id === connectionId) ?? savedConnection;
      const defaultName = providerKey === "github" ? "GitHub" : provider.name;
      if (!connectionId) {
        if (conn) {
          if (Object.keys(credentials).length) {
            conn = await patch<Connection>(`/api/connections/${conn.id}`, { credentials });
          }
        } else {
          const label = connectionName.trim() || defaultName;
          const stem = setupKey(label) || providerKey;
          const available = await get<Connection[]>("/api/connections");
          const connKey = attemptedConnectionKey.current ??
            (available.some(item => item.provider === provider.key && item.key === "default") ? `setup-${stem}` : "default");
          const existing = available.find(item => item.provider === provider.key && item.key === connKey);
          if (existing && attemptedConnectionKey.current === connKey && existing.enabled && existing.name === label) {
            conn = await patch<Connection>(`/api/connections/${existing.id}`, { credentials });
          } else if (existing) {
            setSetup({ ...setup, connections: available });
            throw new Error(t("A connection with this name already exists. Select it or enter a different name.",
              "已有同名连接，请选择已有连接或改用其他名称。"));
          } else {
            attemptedConnectionKey.current = connKey;
            conn = await post<Connection>("/api/connections", { provider: provider.key, key: connKey, name: label, credentials });
          }
        }
      }
      if (!conn) throw new Error(t("Choose a connection.", "请选择连接。"));
      setSavedConnection(conn);
      const current = conn;
      setSetup(old => old && ({ ...old, connections: [...old.connections.filter(item => item.id !== current.id), current] }));
      const result = await post<TestResult>(`/api/connections/${conn.id}/test`);
      if (!result.ok) throw new Error(result.message);
      setConnectionCheck(result);
      setCredentials({});
    });
  };

  const verifyApp = (event: FormEvent) => {
    event.preventDefault();
    if (!savedConnection || busy || !identifier.trim()) return;
    return perform(async () => {
      const result = await post<TestResult>(`/api/connections/${savedConnection.id}/test-target`, {
        external_id: identifier,
      });
      if (!result.ok) throw new Error(result.message);
      setCheck(result);
      const matches = (value: string) => providerKey === "github"
        ? value.toLowerCase() === String(result.detail.external_id).toLowerCase()
        : value === result.detail.external_id;
      const linked = setup?.apps.find(app => app.enabled && app.targets.some(target =>
        target.connection_id === savedConnection.id && matches(target.external_id)));
      if (linked) setAppId(linked.id);
      if (!name) {
        const foundName = typeof result.detail.name === "string" ? result.detail.name : selectedName ?? identifier;
        setName(foundName);
        setKey(setupKey(foundName));
      }
    });
  };

  const bindApp = (event: FormEvent) => {
    event.preventDefault();
    if (!savedConnection || !check || busy) return;
    return perform(async () => {
      const saved = await post<Binding>("/api/apps/setup", {
        connection_id: savedConnection.id,
        external_id: check.detail.external_id,
        config: { create_analytics_requests: allowRequests },
        app_id: appId || null,
        app_key: key,
        app_name: name,
      });
      setBinding(saved);
      setParams({ app: saved.app.key, target: String(saved.target.id) }, { replace: true });
    });
  };

  return (
    <div className="wrap onboarding-wrap">
      <header className="onboarding-header">
        <Link className="brand" to="/overview"><span className="dial-mark" />AppDials</Link>
        <LanguageSwitch />
      </header>
      <main className="onboarding-main">
        <div className="onboarding-heading">
          <h1>{t("Connect an app", "接入应用")}</h1>
          <p>{t("Choose a platform, verify access, then fetch your first data.", "选择平台并验证访问权限，然后采集首批数据。")}</p>
        </div>
        {error && <div role="alert" className="alert critical">{error}</div>}
        {!setup && !error && <p role="status">{t("Loading connection options…", "正在加载接入选项…")}</p>}
        {binding ? <CollectionProgress binding={binding} /> : provider && (
          <>
            <section className="card onboarding-step">
              <h2>{t("Platform connection", "平台连接")}</h2>
              {canChangeConnection ? (
                <div className="onboarding-actions">
                  <span>{provider.name} · {savedConnection?.name} · {t("Verified", "已验证")}</span>
                  <button className="btn" type="button" disabled={busy} onClick={() => {
                    setConnectionId(savedConnection?.id ?? 0);
                    resetConnection();
                  }}>{t("Change connection", "更换连接")}</button>
                </div>
              ) : (
                <form onSubmit={verifyConnection}>
                  <label className="admin-field">
                    <span className="af-label">{t("Platform", "平台")}</span>
                    <select value={providerKey} disabled={busy} onChange={e => pickProvider(e.target.value)}>
                      {setup?.providers.map(item => <option key={item.key} value={item.key}>{item.name}</option>)}
                    </select>
                  </label>
                  {!!connections.length && (
                    <label className="admin-field">
                      <span className="af-label">{t("Connection", "连接")}</span>
                      <select value={connectionId} disabled={busy} onChange={e => {
                        resetConnection();
                        setConnectionId(Number(e.target.value));
                      }}>
                        {connections.map(conn => <option key={conn.id} value={conn.id}>{conn.name}</option>)}
                        <option value={0}>{t("Add a new connection", "添加新连接")}</option>
                      </select>
                    </label>
                  )}
                  {!connectionId && <fieldset disabled={busy}>
                    <label className="admin-field">
                      <span className="af-label">{t("Connection name (optional)", "连接名称（可选）")}</span>
                      <input value={connectionName} disabled={!!savedConnection} maxLength={120}
                        placeholder={provider.name} onChange={e => {
                          attemptedConnectionKey.current = undefined;
                          setConnectionName(e.target.value);
                        }} />
                    </label>
                    <CredentialFields key={provider.key} type={provider.key} fields={provider.credential_fields}
                      values={credentials} onChange={(field, value) => setCredentials(old => ({ ...old, [field]: value }))}
                      isEdit={!!savedConnection} />
                  </fieldset>}
                  <button className="btn primary" disabled={busy || (!connectionId && !savedConnection &&
                    provider.credential_fields.some(field => field.required && !credentials[field.key]?.trim()))}>
                    {busy ? t("Checking…", "正在验证…") : t("Check connection", "验证连接")}
                  </button>
                </form>
              )}
            </section>
            {canChangeConnection && <section className="card onboarding-step">
              <h2>{t("App access", "应用访问权限")}</h2>
              <form onSubmit={verifyApp}>
                {!!discovered.length && <label className="admin-field">
                  <span className="af-label">{t("Apps found on this account", "此账号下的应用")}</span>
                  <select value={discovered.some(app => app.id === identifier) ? identifier : ""}
                    disabled={busy} onChange={e => enterIdentifier(e.target.value)}>
                    <option value="">{t("Choose an app or enter its ID", "选择应用或输入 ID")}</option>
                    {discovered.map(app => <option value={app.id} key={app.id}>{app.name ?? app.bundle_id ?? app.id} · {app.id}</option>)}
                  </select>
                </label>}
                <label className="admin-field">
                  <span className="af-label">{localField(provider.target_field, provider.key).label}</span>
                  <input placeholder={providerKey === "github" ? "https://github.com/owner/repo" : provider.target_field.placeholder}
                    value={identifier} disabled={busy} required onChange={e => enterIdentifier(e.target.value)} />
                </label>
                <button className="btn primary" disabled={busy || !identifier.trim()}>
                  {busy && !check ? t("Checking…", "正在验证…") : t("Verify app access", "验证应用权限")}
                </button>
              </form>
              {check && <CheckDetails check={check} provider={providerKey} />}
            </section>}
            {check && <section className="card onboarding-step">
              <h2>{t("Link to a dashboard", "关联应用看板")}</h2>
              <form onSubmit={bindApp}>
                {!!setup?.apps.some(app => app.enabled) && <label className="admin-field">
                  <span className="af-label">{t("App", "应用")}</span>
                  <select value={appId} disabled={busy} onChange={e => setAppId(Number(e.target.value))}>
                    <option value={0}>{t("Create an app", "新建应用")}</option>
                    {setup.apps.filter(app => app.enabled).map(app => (
                      <option key={app.id} value={app.id}>{app.name}</option>
                    ))}
                  </select>
                </label>}
                {!appId && <div className="onboarding-pair">
                  <label className="admin-field">
                    <span className="af-label">{t("Display name", "显示名称")}</span>
                    <input required maxLength={120} value={name} disabled={busy} onChange={e => setName(e.target.value)} />
                  </label>
                  <label className="admin-field">
                    <span className="af-label">{t("App key", "应用标识")}</span>
                    <input required maxLength={120} value={key} disabled={busy} placeholder="orbit-notes"
                      pattern="[a-z0-9](?:[a-z0-9\-]*[a-z0-9])?" onChange={e => setKey(e.target.value)} />
                  </label>
                </div>}
                {providerKey === "apple" && <label className="admin-field">
                  <span className="af-inline">
                    <input type="checkbox" checked={allowRequests} disabled={busy} onChange={e => setAllowRequests(e.target.checked)} />
                    {t("Allow AppDials to create missing Apple Analytics report requests", "允许 AppDials 创建缺少的 Apple Analytics 报表请求")}
                  </span>
                  <span className="af-help">{t("By default AppDials reads existing reports. Creating requests requires an Admin role, and the first report can take 24–48 hours.", "默认仅读取现有报表。创建请求需要管理员权限，首份报表可能需要 24–48 小时。")}</span>
                </label>}
                <button className="btn primary" disabled={busy}>{t("Save and review collection", "保存并查看采集")}</button>
              </form>
            </section>}
          </>
        )}
        <footer className="onboarding-actions">
          <Link to="/overview">{t("Back to dashboard", "返回看板")}</Link>
          <Link to="/demo/overview">{t("Explore demo", "体验演示")}</Link>
          <Link to="/admin/connections">{t("Manage connections", "管理连接")}</Link>
        </footer>
      </main>
    </div>
  );
}

function CheckDetails({ check, provider }: { check: TestResult; provider: string }) {
  const status = (v: unknown) => {
    if (v === "available" || v === "readable") return t("Access verified", "已验证访问权限");
    if (v === "waiting") return t("Waiting for reports. Verify the identifier if none arrive.", "等待平台报表。若持续无数据，请检查应用标识。");
    if (v === "invalid_vendor") return t("Check the vendor number in Sales and Trends.", "请核对「销售和趋势」中的 Vendor Number。");
    if (v === "denied") return t("The key cannot read these reports. Check access in App Store Connect.", "当前密钥无法读取报表，请检查 App Store Connect 权限。");
    if (v === "no_request") return t("No active request. Create one in App Store Connect or enable request creation below.", "暂无有效报表请求。可前往 App Store Connect 创建，或在下方启用创建权限。");
    return t("Could not verify report access. Check credentials and retry.", "未能验证报表访问权限。检查凭据后可重试。");
  };
  if (provider === "github") return <p role="status">{t("Repository is accessible.", "仓库可访问。")}</p>;
  return <ul className="onboarding-checks" aria-live="polite">
    {provider === "apple" ? <>
      <li><b>{t("Sales reports", "销售报告")}</b> {status(check.detail.sales)}</li>
      <li><b>Analytics</b> {status(check.detail.analytics)}</li>
    </> : <li><b>{t("Bulk reports", "批量报告")}</b> {status(check.detail.reports)}</li>}
  </ul>;
}

function jobState(row: CollectorRow) {
  if (row.last_status === "running") return t("Collecting", "采集中");
  if (row.last_status === "failed") return t("Failed", "失败");
  if (row.last_status === "partial") return t("Partial success", "部分成功");
  if (row.last_rebuild_status === "failed") return t("Dashboard rebuild failed", "看板重建失败");
  if (row.last_status === "skipped") return t("Skipped", "已跳过");
  if (!row.last_status) return t("Ready", "待运行");
  if (row.last_stats?.requests_missing) return t("No Analytics request", "暂无 Analytics 请求");
  if (row.last_stats?.awaiting || (row.collector_key === "play.gcs_reports" && row.last_stats?.bucket_files === 0)) {
    return t("Waiting for platform reports", "等待平台报表");
  }
  if (row.last_stats?.total === 0 && row.collector_key.endsWith(".reviews")) return t("No reviews yet", "暂无评论");
  return row.last_fetched ? t("Data collected", "已采集数据") : t("Checked for updates", "已检查更新");
}

function CollectionProgress({ binding }: { binding: Binding }) {
  const endpoint = `/api/collectors?target_id=${binding.target.id}`;
  const [rows, setRows] = useState<CollectorRow[]>();
  const [requested, setRequested] = useState<Record<number, { when: number; prior: number | null }>>({});
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    let requestPending = false;
    async function refresh() {
      if (requestPending) return;
      requestPending = true;
      try {
        const next = await get<CollectorRow[]>(endpoint);
        if (active) {
          setRows(next);
          setRequested(old => Object.fromEntries(Object.entries(old).filter(([id, request]) => {
            const row = next.find(item => item.id === Number(id));
            return performance.now() - request.when < 30000 && row?.last_run_id === request.prior;
          })));
        }
      } catch (e) {
        if (active) setError(adminMessage(e instanceof Error ? e.message : String(e)));
      } finally {
        requestPending = false;
      }
    }
    void refresh();
    const timer = window.setInterval(refresh, 2000);
    return () => { active = false; window.clearInterval(timer); };
  }, [endpoint]);

  const starting = (row: CollectorRow) => Boolean(requested[row.id]) || row.last_status === "running";
  const retryable = (row: CollectorRow) => row.last_status === "failed" || row.last_status === "partial"
    || row.last_rebuild_status === "failed" || row.last_status === "skipped";
  const ready = (rows ?? []).filter(row => row.enabled && !starting(row) && (!row.last_status || retryable(row))
    && initialCollectors[binding.target.provider]?.includes(row.collector_key));
  async function runCollectors(items: CollectorRow[]) {
    const when = performance.now();
    setError("");
    setRequested(old => ({ ...old, ...Object.fromEntries(items.map(row => [row.id, { when, prior: row.last_run_id }])) }));
    const results = await Promise.allSettled(items.map(row => post(`/api/collectors/${row.id}/run`)));
    const failed = results.flatMap((r, i) => r.status === "rejected" ? [items[i].id] : []);
    if (failed.length) {
      setError(t("Some jobs could not start. Retry those jobs below.", "部分任务未能启动，请重试相应任务。"));
      setRequested(old => Object.fromEntries(Object.entries(old).filter(([id]) => !failed.includes(Number(id)))));
    }
  }

  const board = binding.target.provider === "github" ? "community" : "overview";
  return <section className="card onboarding-step">
    <h2>{t("Collection progress", "采集进度")} · {binding.app.name}</h2>
    <p className="hint">{t("Store reports can arrive later. You can leave this page while collection runs.", "商店报表可能延时到达。离开此页后，采集仍会继续。")}</p>
    {error && <p className="alert critical" role="alert">{error}</p>}
    <div className="onboarding-actions">
      {!!ready.length && <button className="btn primary" onClick={() => void runCollectors(ready)}>
        {t("Collect first data", "采集首批数据")}
      </button>}
      <Link className="btn" to={`/${board}?app=${encodeURIComponent(binding.app.key)}`}>{t("Open dashboard", "打开看板")}</Link>
      <Link to={`/setup?app=${encodeURIComponent(binding.app.key)}`}>{t("Connect another platform", "接入其他平台")}</Link>
      <Link to="/admin/runs">{t("Run history", "执行记录")}</Link>
    </div>
    {!rows && <p role="status">{t("Loading scheduled collectors…", "正在加载采集任务…")}</p>}
    {rows && <ul className="onboarding-jobs">
      {rows.map(row => {
        const active = starting(row);
        return <li key={row.id}>
          <div>
            <b>{collectorLabel(row.collector_key, row.name)}</b>
            <span aria-live="polite">{active ? t("Collecting", "采集中") : jobState(row)}</span>
            {row.last_error && <p className="onboarding-job-error">{adminMessage(row.last_error)}</p>}
            <p className="hint">{t("Next scheduled run", "下次运行")} {fmtTime(row.next_run_at)}</p>
          </div>
          <button className="btn" disabled={active || !row.enabled} onClick={() => void runCollectors([row])}>
            {retryable(row) ? t("Retry", "重试") : t("Run now", "立即采集")}
          </button>
        </li>;
      })}
    </ul>}
  </section>;
}
