import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { get, post, patch } from "../api";
import { Select } from "../components/controls";
import { AdminSkeleton, Skeleton } from "../components/Loading";
import { LanguageSwitch, t } from "../i18n";
import { collectorLabel, localField } from "../admin/fields";
import { adminMessage } from "../admin/messages";
import { CredentialFields, fmtTime } from "../admin/shared";
import type { AppRow, CollectorRow, Connection, Provider, TargetRow, TestResult } from "../admin/types";
import "./onboarding.css";
import "./setup.css";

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

function validPackage(id: string) {
  return id.length <= 255 && /^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$/i.test(id);
}

function storeIdentifier(provider: string, input: string) {
  const value = input.trim();
  if (provider === "github" || !/^https?:\/\//i.test(value)) return value;
  try {
    const url = new URL(value);
    if (provider === "apple" && url.hostname === "apps.apple.com") {
      return url.pathname.match(/\/app\/(?:[^/]+\/)?id([0-9]{1,24})\/?$/)?.[1] ?? "";
    }
    if (provider === "play" && url.hostname === "play.google.com" && /^\/store\/apps\/details\/?$/.test(url.pathname)) {
      const id = url.searchParams.get("id") ?? "";
      return validPackage(id) ? id : "";
    }
  } catch {
    return "";
  }
  return "";
}

async function checkTarget(connectionId: number, identifier: string) {
  const result = await post<TestResult>("/api/connections/" + connectionId + "/test-target", {
    external_id: identifier,
  });
  if (!result.ok) throw new Error(result.message);
  return result;
}

export function FirstRun({ appKey }: { appKey?: string }) {
  const navigate = useNavigate();
  const [repo, setRepo] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const apiParams = new URLSearchParams({ mode: "api" });
  if (appKey) apiParams.set("app", appKey);

  async function connect(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setError("");
    const value = repo.trim();
    const slug = /^https:\/\/github\.com\//i.test(value)
      ? value.slice("https://github.com/".length).split(/[?#]/)[0].replace(/\/$/, "").replace(/\.git$/, "")
      : value;
    if (!/^[a-z\d][a-z\d-]{0,38}\/[a-z\d_.-]{1,100}$/i.test(slug) || /\/\.{1,2}$/.test(slug)) {
      setError(t("Paste the repository’s main URL or enter owner/repo.", "请粘贴仓库主页链接或输入 owner/repo。"));
      return;
    }
    setBusy(true);
    try {
      const [connections, apps] = await Promise.all([get<Connection[]>("/api/connections"), get<AppRow[]>("/api/apps")]);
      const app = apps.find(item => item.enabled && item.key === appKey);
      if (appKey && !app) throw new Error(t("Choose an active app in the dashboard.", "请在看板中选择已启用的应用。"));
      const publicConnections = connections.filter(item => item.enabled && item.provider === "github" && !item.credentials.GITHUB_TOKEN);
      const matches = (target: TargetRow) => publicConnections.some(conn => conn.id === target.connection_id)
        && target.external_id.toLowerCase() === slug.toLowerCase();
      const linked = apps.find(item => item.targets.some(matches));
      const existing = linked?.targets.find(matches);
      let conn = publicConnections.find(item => item.id === existing?.connection_id) ?? publicConnections[0];
      if (!conn) {
        const used = new Set(connections.filter(item => item.provider === "github").map(item => item.key));
        let key = "setup-public";
        for (let suffix = 2; used.has(key); suffix++) key = "setup-public-" + suffix;
        conn = await post<Connection>("/api/connections", { provider: "github", key, name: "GitHub Public" });
      }
      const result = await checkTarget(conn.id, slug);
      const saved = await post<Binding>("/api/apps/setup", {
        connection_id: conn.id,
        external_id: result.detail.external_id,
        app_id: app?.id ?? linked?.id ?? null,
        app_name: slug.split("/")[1],
        app_key: setupKey(slug),
      });
      const query = new URLSearchParams({ app: saved.app.key, target: String(saved.target.id) });
      navigate("/setup?" + query);
    } catch (e) {
      setError(adminMessage(e instanceof Error ? e.message : String(e)));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card onboarding-first setup-start">
      <h2>{t("Connect a public GitHub repository", "接入公开 GitHub 仓库")}</h2>
      <p>{t("Track stars, forks and release downloads. No token required.", "跟踪星标、分叉和版本下载量，无需令牌。")}</p>
      <form className="setup-repo" onSubmit={connect}>
        <label className="admin-field">
          <span className="af-label">{t("Repository URL or owner/repo", "仓库链接或 owner/repo")}</span>
          <input value={repo} placeholder="https://github.com/owner/repo" autoCapitalize="none" spellCheck={false}
            disabled={busy} required onChange={event => { setRepo(event.target.value); setError(""); }} />
        </label>
        <button className="btn primary" disabled={busy || !repo.trim()}>
          {busy ? t("Connecting…", "正在接入…") : t("Connect repository", "接入仓库")}
        </button>
      </form>
      {error && <div role="alert" className="alert critical">{error} {t("Retry or use API setup to choose a connection and dashboard.", "请重试，或通过 API 接入选择连接和看板。")}</div>}
      <nav className="setup-paths">
        <Link to={"/setup?" + apiParams}>
          <strong>{t("Set up API access", "完整 API 接入")}</strong>
          <span>App Store Connect · Google Play · GitHub</span>
        </Link>
        <Link to="/import">
          <strong>{t("Import local reports", "导入本地报表")}</strong>
          <span>{t("Use files you already downloaded.", "使用已下载的报表文件。")}</span>
        </Link>
        <Link to="/demo/portfolio">
          <strong>{t("Explore sample data", "体验样例数据")}</strong>
          <span>{t("Browse a sample app portfolio.", "浏览多款示例应用的看板。")}</span>
        </Link>
      </nav>
    </section>
  );
}

function AccessGuide({ provider }: { provider: string }) {
  return <div className="setup-guide">
    {provider === "apple" && <>
      <p>{t("In App Store Connect → Users and Access → Integrations, create a team key with access to your apps, Sales and Trends, and Analytics. Save the .p8 file and both IDs.", "在 App Store Connect → 用户和访问 → 集成中创建团队密钥，授予应用、销售和趋势及分析的读取权限。保存 .p8 文件、Issuer ID 和 Key ID。")}</p>
      <p>{t("Find the vendor number in Sales and Trends. For a 403, check the key’s role. Creating missing Analytics requests requires Admin.", "从「销售和趋势」复制供应商编号。遇到 403 请核对密钥角色，创建缺少的分析报表请求需要管理员权限。")}</p>
    </>}
    {provider === "play" && <>
      <p>{t("Create a Google Cloud service account and download its JSON key. Invite its email in Play Console → Users and permissions with “View app information and download bulk reports”.", "创建 Google Cloud 服务账号并下载 JSON 密钥。在 Play Console → 用户和权限中邀请服务账号邮箱，授予「查看应用信息和批量下载报告」权限。")}</p>
      <p>{t("Copy the pubsite_prod_ bucket from Download reports. For a 403, check the bucket name and allow up to 24 hours for permissions to sync.", "从「下载报告」复制 pubsite_prod_ 开头的桶名。遇到 403 请核对桶名，权限同步可能需要 24 小时。")}</p>
    </>}
    {provider === "github" && <p>{t("Public repositories need no token. For private repositories or higher rate limits, create a token in GitHub Settings → Developer settings → Personal access tokens with read access to the repository. Traffic metrics require push access.", "公开仓库无需令牌。访问私有仓库或提高请求额度时，在 GitHub Settings → Developer settings → Personal access tokens 创建可读取该仓库的令牌。流量指标需要推送权限。")}</p>}
  </div>;
}

export function SetupPage() {
  const [params, setParams] = useSearchParams();
  const requestedApp = params.get("app");
  const requestedTarget = Number(params.get("target"));
  const mode = params.get("mode");
  const quick = !requestedTarget && (mode === "quick" || (!requestedApp && mode !== "api"));
  const errorRef = useRef<HTMLDivElement>(null);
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
    if (error) errorRef.current?.scrollIntoView({ block: "nearest" });
  }, [error]);

  useEffect(() => {
    if (quick) return;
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
  }, [quick, requestedApp, requestedTarget]);

  const provider = setup?.providers.find(item => item.key === providerKey);
  const connections = setup?.connections.filter(conn => conn.provider === providerKey && conn.enabled) ?? [];
  const discovered = (connectionCheck?.detail.apps ?? []) as { id: string; name: string | null; bundle_id: string | null }[];
  const targetId = storeIdentifier(providerKey, identifier);
  const selectedName = discovered.find(app => app.id === targetId)?.name;
  const storeHint = providerKey === "apple"
    ? t("Paste an apps.apple.com app link or enter its numeric Apple ID.", "粘贴 apps.apple.com 应用链接或输入数字 Apple ID。")
    : t("Paste a Google Play listing link or enter the package name. This checks the reports bucket for matching install files.", "粘贴 Google Play 详情页链接或输入包名。将检查报表桶中是否有匹配的安装报表。");
  const canChangeConnection = !!connectionCheck;

  function resetConnection() {
    setSavedConnection(undefined);
    attemptedConnectionKey.current = undefined;
    setConnectionCheck(undefined);
    enterIdentifier("");
    setCredentials({});
    setConnectionName("");
    setAllowRequests(false);
  }

  function pickProvider(value: string) {
    resetConnection();
    setProviderKey(value);
    setConnectionId(setup?.connections.find(conn => conn.enabled && conn.provider === value)?.id ?? 0);
  }

  function enterIdentifier(value: string) {
    setIdentifier(value);
    setName("");
    setKey("");
    setAppId(setup?.apps.find(app => app.enabled && app.key === requestedApp)?.id ?? 0);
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
      if (providerKey === "apple" && !/^\d{1,24}$/.test(targetId)) throw new Error(storeHint);
      if (providerKey === "play" && !validPackage(targetId)) throw new Error(storeHint);
      const result = await checkTarget(savedConnection.id, targetId);
      setCheck(result);
      const matches = (value: string) => providerKey === "github"
        ? value.toLowerCase() === String(result.detail.external_id).toLowerCase()
        : value === result.detail.external_id;
      const linked = setup?.apps.find(app => app.enabled && app.targets.some(target =>
        target.connection_id === savedConnection.id && matches(target.external_id)));
      if (linked && !requestedApp) setAppId(linked.id);
      if (!name) {
        const foundName = typeof result.detail.name === "string" ? result.detail.name : selectedName ?? targetId;
        setName(foundName.slice(0, 120));
        setKey(setupKey(foundName) || setupKey(providerKey + "-" + targetId));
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
      <main className="onboarding-main setup-main">
        <div className="onboarding-heading">
          <h1>{t("Connect an app", "接入应用")}</h1>
          {requestedApp && <p>{t("Dashboard", "看板")} · {setup?.apps.find(app => app.key === requestedApp)?.name ?? requestedApp}</p>}
        </div>
        {quick && <FirstRun appKey={requestedApp ?? undefined} />}
        {error && <div ref={errorRef} role="alert" className="alert critical">
          {error} {!setup ? <button className="btn" onClick={() => window.location.reload()}>{t("Retry", "重试")}</button>
            : check ? <Link to="/admin/apps">{t("Review linked apps", "检查应用绑定")}</Link>
              : <Link to="/admin/connections">{t("Review credentials", "检查凭据")}</Link>}
        </div>}
        {!quick && !setup && !error && (
          <div role="status" aria-label={t("Loading connection options…", "正在加载接入选项…")}>
            <AdminSkeleton rows={3} />
          </div>
        )}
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
                  <div className="admin-field">
                    <span className="af-label">{t("Platform", "平台")}</span>
                    <Select value={providerKey} disabled={busy} onChange={pickProvider} aria-label={t("Platform", "平台")}
                      options={(setup?.providers ?? []).map(item => ({ value: item.key, label: item.name }))} />
                  </div>
                  <AccessGuide provider={providerKey} />
                  {!!connections.length && (
                    <div className="admin-field">
                      <span className="af-label">{t("Connection", "连接")}</span>
                      <Select value={connectionId} disabled={busy} aria-label={t("Connection", "连接")} onChange={id => {
                        resetConnection();
                        setConnectionId(Number(id));
                      }} options={[...connections.map(conn => ({ value: conn.id, label: conn.name })),
                        { value: 0, label: t("Add a new connection", "添加新连接") }]} />
                    </div>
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
                {!!discovered.length && <div className="admin-field">
                  <span className="af-label">{t("Apps found on this account", "此账号下的应用")}</span>
                  <Select value={discovered.some(app => app.id === targetId) ? targetId : ""}
                    aria-label={t("Apps found on this account", "此账号下的应用")} disabled={busy} onChange={enterIdentifier}
                    options={[{ value: "", label: t("Choose an app or enter its ID", "选择应用或输入 ID") },
                      ...discovered.map(app => ({ value: app.id, label: `${app.name ?? app.bundle_id ?? app.id} · ${app.id}` }))]} />
                </div>}
                <label className="admin-field">
                  <span className="af-label">{localField(provider.target_field, provider.key).label}</span>
                  <input placeholder={providerKey === "github" ? "https://github.com/owner/repo" : provider.target_field.placeholder}
                    autoCapitalize="none" spellCheck={false} value={identifier} disabled={busy} required onChange={e => enterIdentifier(e.target.value)} />
                  {providerKey !== "github" && <span className="af-help">{storeHint}</span>}
                  {targetId && targetId !== identifier.trim() && <span className="af-note" role="status">
                    {t("Detected", "已识别")} · {targetId}
                  </span>}
                </label>
                <button className="btn primary" disabled={busy || !identifier.trim()}>
                  {busy && !check ? t("Checking…", "正在验证…") : providerKey === "play" ? t("Check reports", "检查报表") : t("Verify app access", "验证应用权限")}
                </button>
              </form>
              {check && <CheckDetails check={check} provider={providerKey} />}
            </section>}
            {check && <section className="card onboarding-step">
              <h2>{t("Link to a dashboard", "关联应用看板")}</h2>
              <form onSubmit={bindApp}>
                {!!setup?.apps.some(app => app.enabled) && <div className="admin-field">
                  <span className="af-label">{t("App", "应用")}</span>
                  <Select value={appId} disabled={busy} aria-label={t("App", "应用")} onChange={id => setAppId(Number(id))}
                    options={[{ value: 0, label: t("Create an app", "新建应用") },
                      ...setup.apps.filter(app => app.enabled).map(app => ({ value: app.id, label: app.name }))]} />
                </div>}
                {!appId && <div className="onboarding-pair">
                  <label className="admin-field">
                    <span className="af-label">{t("Display name", "显示名称")}</span>
                    <input required maxLength={120} value={name} disabled={busy} onChange={e => setName(e.target.value)} />
                  </label>
                  <label className="admin-field">
                    <span className="af-label">{t("App key", "应用标识")}</span>
                    <input required maxLength={120} value={key} disabled={busy} placeholder="orbit-notes"
                      autoCapitalize="none" spellCheck={false}
                      pattern="[a-z0-9](?:[a-z0-9\-]*[a-z0-9])?" onChange={e => setKey(e.target.value)} />
                    <span className="af-help">{t("Use lowercase letters, numbers and hyphens.", "使用小写英文字母、数字和连字符。")}</span>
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
          {!quick && <>
            <Link to={requestedApp ? "/setup?mode=quick&app=" + encodeURIComponent(requestedApp) : "/setup"}>{t("Quick setup", "快速接入")}</Link>
            <Link to="/import">{t("Import local reports", "导入本地报表")}</Link>
            <Link to="/demo/portfolio">{t("Explore sample data", "体验样例数据")}</Link>
          </>}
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
  const [refreshError, setRefreshError] = useState("");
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
          setRefreshError("");
          setRows(next);
          setRequested(old => Object.fromEntries(Object.entries(old).filter(([id, request]) => {
            const row = next.find(item => item.id === Number(id));
            return performance.now() - request.when < 30000 && row?.last_run_id === request.prior;
          })));
        }
      } catch (e) {
        if (active) setRefreshError(adminMessage(e instanceof Error ? e.message : String(e)));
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
    <p className="hint">{binding.target.provider === "github"
      ? t("Collection updates all repositories on this connection. You can leave while it runs.", "采集会更新此连接下的所有仓库。任务启动后可离开此页。")
      : t("Store reports can arrive later. You can leave this page while collection runs.", "商店报表可能延时到达。离开此页后，采集仍会继续。")}</p>
    {refreshError && <p className="alert critical" role="alert">{refreshError} {t("Retrying automatically…", "正在自动重试…")}</p>}
    {error && <p className="alert critical" role="alert">{error}</p>}
    <div className="onboarding-actions">
      {!!ready.length && <button className="btn primary" onClick={() => void runCollectors(ready)}>
        {t("Collect first data", "采集首批数据")}
      </button>}
      <Link className="btn" to={`/${board}?app=${encodeURIComponent(binding.app.key)}`}>{t("Open dashboard", "打开看板")}</Link>
      <Link to={`/setup?mode=api&app=${encodeURIComponent(binding.app.key)}`}>{t("Connect another platform", "接入其他平台")}</Link>
      <Link to="/admin/runs">{t("Run history", "执行记录")}</Link>
    </div>
    {!rows && (
      <div className="ad-skel-col" role="status" aria-busy="true" aria-label={t("Loading scheduled collectors…", "正在加载采集任务…")} style={{ marginTop: 14 }}>
        {[0, 1, 2].map(i => (
          <div className="ad-skel-admin-row" key={i}>
            <div className="ad-skel-col" style={{ flex: 1 }}>
              <Skeleton width="38%" height={15} radius={6} />
              <Skeleton width="56%" height={12} radius={6} />
            </div>
            <Skeleton width={82} height={32} radius={10} />
          </div>
        ))}
      </div>
    )}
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
