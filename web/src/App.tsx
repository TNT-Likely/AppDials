import { demo, site } from "./demo/mode";
import { t, LanguageSwitch, SourceLink } from "./i18n";
import { lazy, Suspense, useEffect, useReducer, useRef, useState, type ReactElement } from "react";
import { Link, NavLink, Navigate, Route, Routes, useLocation, useSearchParams } from "react-router-dom";
import { ApiError, get } from "./api";
import { useAuth } from "./auth";
import { AppsContext, MetricsContext, RefreshBoardContext, loadBoard, peekBoard, prefetchBoard } from "./data";
import type { BoardApp, Metrics } from "./types";
import type { SourceKey } from "./components/ui";
import { AdminSkeleton, DashboardSkeleton, DetailSkeleton, InboxSkeleton, StaleOverlay } from "./components/Loading";
import Overview, { OverviewPeriod } from "./boards/Overview";
import { Icon } from "./components/Icon";
import { ControlsProvider, Select } from "./components/controls";
import Releases from "./boards/Releases";
import Trends from "./boards/Trends";
import Engagement from "./boards/Engagement";
import Devices from "./boards/Devices";
import Cohort from "./boards/Cohort";
import Reputation from "./boards/Reputation";
import Play from "./boards/Play";
import PlayAcquisition from "./boards/PlayAcquisition";
import PlayInstalls from "./boards/PlayInstalls";
import PlayDevices from "./boards/PlayDevices";
import PlayStability from "./boards/PlayStability";
import PlayRatings from "./boards/PlayRatings";
import Community from "./boards/Community";
import Health from "./boards/Health";
import PortfolioPage, { PortfolioStatus } from "./portfolio/PortfolioPage";
import type { Portfolio } from "./portfolio/types";
import { FirstRun, SetupPage } from "./onboarding/SetupPage";

const RecapPage = lazy(() => import("./recap/RecapPage"));
const ProfilesPage = lazy(() => import("./profiles/ProfilesPage"));
const ImportPage = lazy(() => import("./importer/ImportPage"));
const tools = [
  { path: "/recap", name: t("Growth recap", "增长成绩单"), icon: "reports" },
  { path: "/profile", name: t("Public profile", "公开主页"), icon: "open" },
  { path: "/import", name: t("Local import", "本地导入"), icon: "apps" },
] as const;

const Acquisition = lazy(() => import("./boards/Acquisition"));
const Revenue = lazy(() => import("./boards/Revenue"));
const PlayRevenue = lazy(() => import("./boards/PlayRevenue"));
const ConnectionsPage = lazy(() => import("./admin/ConnectionsPage"));
const AppsPage = lazy(() => import("./admin/AppsPage"));
const CollectorsPage = lazy(() => import("./admin/CollectorsPage"));
const RunsPage = lazy(() => import("./admin/RunsPage"));
const SubscriptionsPage = lazy(() => import("./admin/SubscriptionsPage"));
const SystemPage = lazy(() => import("./admin/SystemPage"));
const ReviewInbox = lazy(() => import("./portfolio/ReviewInbox"));
const ReportsPage = lazy(() => import("./reports/ReportsPage"));

interface BoardDef {
  path: string;
  name: string;
  el: ReactElement;
  /** 合并到侧栏同一入口的次级路径（点击父项进入主路径，访问次级路径时父项保持高亮）。 */
  aliases?: string[];
  /** 若为 true，不单独在侧栏展开，由同组页顶 PlatformSubNav 切换。 */
  hiddenInNav?: boolean;
  navName?: string;
}
interface GroupDef {
  label: string | null;
  src?: SourceKey;
  boards: BoardDef[];
}

// 导航按数据源分组，并把高度相关的子看板合并为页内标签切换，既减少侧栏条目，又 100% 保留所有既有路由。
const GROUPS: GroupDef[] = [
  {
    label: null,
    boards: [
      { path: "/overview", name: t("Overview", "总览"), el: <Overview /> },
      { path: "/releases", name: t("Releases", "版本复盘"), el: <Releases /> },
    ],
  },
  {
    label: "App Store",
    src: "ios",
    boards: [
      { path: "/trends", name: t("Trends", "趋势"), navName: t("Traffic & acquisition", "流量与获客"), aliases: ["/acquisition"], el: <Trends /> },
      { path: "/acquisition", name: t("Acquisition", "获客"), hiddenInNav: true, el: <Acquisition /> },
      { path: "/revenue", name: t("Revenue", "收入分析"), el: <Revenue /> },
      { path: "/engagement", name: t("Engagement", "活跃留存"), navName: t("Activity & retention", "活跃与留存"), aliases: ["/cohort"], el: <Engagement /> },
      { path: "/cohort", name: t("Cohorts", "留存 Cohort"), hiddenInNav: true, el: <Cohort /> },
      { path: "/reputation", name: t("Ratings & reviews", "评分评论"), navName: t("Ratings & devices", "评分与设备"), aliases: ["/devices"], el: <Reputation /> },
      { path: "/devices", name: t("Devices", "设备版本"), hiddenInNav: true, el: <Devices /> },
    ],
  },
  {
    label: "Google Play",
    src: "play",
    boards: [
      { path: "/play", name: t("Overview", "概况"), navName: t("Overview & acquisition", "概况与获客"), aliases: ["/play-acquisition"], el: <Play /> },
      { path: "/play-acquisition", name: t("Acquisition", "获客"), hiddenInNav: true, el: <PlayAcquisition /> },
      { path: "/play-revenue", name: t("Revenue", "收入分析"), el: <PlayRevenue /> },
      { path: "/play-installs", name: t("Installs & activity", "安装活跃"), navName: t("Installs & devices", "安装与设备"), aliases: ["/play-devices"], el: <PlayInstalls /> },
      { path: "/play-devices", name: t("Devices", "设备版本"), hiddenInNav: true, el: <PlayDevices /> },
      { path: "/play-stability", name: t("Stability", "稳定性"), navName: t("Stability & ratings", "稳定性与评分"), aliases: ["/play-ratings"], el: <PlayStability /> },
      { path: "/play-ratings", name: t("Ratings", "评分"), hiddenInNav: true, el: <PlayRatings /> },
    ],
  },
  { label: "GitHub", src: "github", boards: [{ path: "/community", name: t("Community", "社区"), el: <Community /> }] },
  { label: null, boards: [{ path: "/health", name: t("Data health", "数据健康"), el: <Health /> }] },
];

const ADMIN_PAGES: (BoardDef & { icon: "open" | "apps" | "sliders" | "clock" | "inbox" | "settings" })[] = [
  { path: "connections", name: t("Connections", "平台连接"), icon: "open", el: <ConnectionsPage /> },
  { path: "apps", name: t("Apps", "应用管理"), icon: "apps", el: <AppsPage /> },
  { path: "collectors", name: t("Collectors", "采集器"), icon: "sliders", el: <CollectorsPage /> },
  { path: "runs", name: t("Run history", "执行记录"), icon: "clock", el: <RunsPage /> },
  { path: "subscriptions", name: t("Subscriptions", "订阅推送"), icon: "inbox", el: <SubscriptionsPage /> },
  { path: "system", name: t("System", "系统设置"), icon: "settings", el: <SystemPage /> },
];


function ThemeToggle() {
  const [dark, setDark] = useState(() => document.documentElement.dataset.theme === "dark");
  const label = dark ? t("Switch to light mode", "切换浅色") : t("Switch to dark mode", "切换深色");
  const toggle = () => {
    const theme = dark ? "light" : "dark";
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("appdials-theme", theme);
    setDark(!dark);
  };
  return (
    <button className="icon-btn" aria-label={label} title={label} onClick={toggle}>
      <Icon name={dark ? "sun" : "moon"} />
    </button>
  );
}

const PORTFOLIO = "/portfolio";
const INBOX = "/inbox";
const isGlobal = (path: string) => path === PORTFOLIO || path === INBOX || path === "/import";
const mainLinks = [
  { path: PORTFOLIO, name: t("All apps", "全部应用"), icon: "apps" },
  { path: "/overview", name: t("Overview", "数据总览"), icon: "overview" },
  { path: "/releases", name: t("Releases", "版本复盘"), icon: "releases" },
  { path: INBOX, name: t("Inbox", "收件箱"), icon: "inbox" },
  { path: "/reports", name: t("Reports", "周报月报"), icon: "reports" },
] as const;
/** 「全部应用」要凑够两个应用才有东西可比；只有一个应用时不出现，该地址直接跳到总览。 */
const primaryLinks = (allApps: boolean) =>
  allApps ? mainLinks : mainLinks.filter(item => item.path !== PORTFOLIO);

function LogoutButton() {
  const { logout } = useAuth();
  const label = t("Sign out", "退出登录");
  return <button className="icon-btn" title={label} aria-label={label} onClick={logout}><Icon name="logout" /></button>;
}

function DashboardNav({ groups, app, link, home, sidebar, allApps }: {
  groups: GroupDef[];
  app?: BoardApp;
  link: (path: string) => string;
  home: string;
  sidebar: boolean;
  allApps: boolean;
}) {
  const { pathname } = useLocation();
  const [opened, setOpened] = useState(false);
  const menu = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const pending = app?.pending ?? 0;
  const dates = [
    [t("iOS", "iOS"), app?.summary?.downloads?.end],
    [t("Play", "Play"), app?.summary?.installs?.end],
    ["GitHub", app?.app?.github_through],
  ];
  const onToolPage = tools.some(item => item.path === pathname);
  useEffect(() => {
    setOpened(false);
  }, [pathname, sidebar, app?.key]);
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname, app?.key]);
  useEffect(() => {
    if (!opened) return;
    const dismiss = (event: Event) => {
      if (event.target instanceof Node && !menu.current?.contains(event.target)) setOpened(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpened(false);
        trigger.current?.focus();
      }
    };
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("focusin", dismiss);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("focusin", dismiss);
      document.removeEventListener("keydown", escape);
    };
  }, [opened]);

  const warm = (path: string) => () => {
    const key = path.slice(1);
    if (["overview", "releases", "trends", "acquisition", "revenue", "engagement", "cohort",
      "devices", "reputation", "play", "play-acquisition", "play-revenue", "play-installs", "play-devices",
      "play-stability", "play-ratings", "community", "health"].includes(key)) {
      prefetchBoard(key, app);
    }
  };

  return (
    <header className="dashboard-nav">
      <Link to={home} className="brand"><span className="dial-mark" />AppDials</Link>
      <nav className="primary-nav" aria-label={t("Analytics", "运营看板")}>
        {primaryLinks(allApps).map(item => (
          <NavLink
            to={isGlobal(item.path) ? item.path : link(item.path)}
            key={item.path}
            onPointerEnter={warm(item.path)}
            onFocus={warm(item.path)}
          >
            <Icon name={item.icon} />{item.name}
          </NavLink>
        ))}
      </nav>
      <div className="more-nav" ref={menu}>
        {!sidebar && (
          <button ref={trigger} aria-expanded={opened} aria-controls="more-boards" aria-label={t("More boards and settings", "更多看板和设置")}
            className="icon-btn" onClick={() => setOpened(!opened)}>
            <Icon name={opened ? "close" : "more"} />
          </button>
        )}
        {(sidebar || opened) && (
          <div id="more-boards">
            <nav className="source-nav" aria-label={t("Browse by platform", "按来源查看")} onClick={event => {
              if ((event.target as Element).closest("a")) setOpened(false);
            }}>
              <span className="nav-section-label">{t("Platforms", "平台分析")}</span>
              {groups.filter(g => g.src).map(group => {
                const active = group.boards.some(b => b.path === pathname);
                const visibleBoards = group.boards.filter(b => !b.hiddenInNav);
                const source = <><i className={`g-dot ${group.src}`} />{group.label}</>;
                if (visibleBoards.length === 1) {
                  const only = visibleBoards[0];
                  return (
                    <NavLink key={group.label} to={link(only.path)} onPointerEnter={warm(only.path)}>
                      {source}
                    </NavLink>
                  );
                }
                return (
                  <details key={group.label} open={active || !sidebar}>
                    <summary>{source}
                      {group.src === "ios" && pending > 0 && <span className="pending-count">{pending}</span>}
                      <Icon name="chevron" size={14} />
                    </summary>
                    {visibleBoards.map(b => {
                      const isAliasActive = b.aliases?.includes(pathname) ?? false;
                      return (
                        <NavLink
                          key={b.path}
                          to={link(b.path)}
                          className={({ isActive }) => (isActive || isAliasActive ? "active" : "")}
                          onPointerEnter={warm(b.path)}
                          onFocus={warm(b.path)}
                        >
                          {b.navName ?? b.name}{b.path === "/reputation" && pending > 0 && ` · ${pending}`}
                        </NavLink>
                      );
                    })}
                  </details>
                );
              })}

              <span className="nav-section-label">{t("Tools & Ops", "工具与运维")}</span>
              <details open={onToolPage || !sidebar}>
                <summary>
                  <Icon name="reports" size={15} />{t("Share & import", "分享与导入")}
                  <Icon name="chevron" size={14} />
                </summary>
                {tools.filter(item => app || item.path === "/import").map(item => (
                  <NavLink key={item.path} to={isGlobal(item.path) ? item.path : link(item.path)}>
                    {item.name}
                  </NavLink>
                ))}
              </details>
              <NavLink to={link("/health")} onPointerEnter={warm("/health")}>
                <Icon name="health" size={15} />{t("Data health", "数据健康")}
                {!!app?.summary?.late?.length && <span className="pending-count">{app.summary.late.length}</span>}
              </NavLink>
            </nav>

            {dates.some(([, date]) => date) && (
              <div className="feed-dates">
                <span>{t("Latest data", "数据截至")}</span>
                {dates.map(([name, date]) => date && (
                  <div key={name}>{name}<time dateTime={date} title={date}>{date.slice(5, 10).replace("-", ".")}</time></div>
                ))}
              </div>
            )}
            {demo ? <div className="nav-links onboarding-nav">
              <a href={site ? "#/guide?section=docker" : "#/setup"}>{t("Connect your app", "接入你的应用")} ↗</a>
            </div> : <div className="nav-links onboarding-nav">
              <Link to={app ? `/setup?app=${encodeURIComponent(app.key)}` : "/setup"}>{t("Connect an app", "接入应用")}</Link>
              <Link to="/demo/overview">{t("Try demo", "体验演示")}</Link>
            </div>}
            <div className="nav-settings">
              {demo ? <a href="#/">{t("Exit demo", "退出演示")} ↗</a> :
                <Link to="/admin/connections"><Icon name="settings" size={15} />{t("Settings", "管理")}</Link>}
              <ThemeToggle />
              {!demo && <LogoutButton />}
            </div>
            <div className="nav-links"><SourceLink /><LanguageSwitch /></div>
          </div>
        )}
      </div>
    </header>
  );
}

/** 按板取数：命中缓存则零闪烁直出；切换应用或后台重建时保留旧画面并用顶部进度条提示刷新。 */
function BoardData({ boardKey, app, children }: { boardKey: string; app: BoardApp; children: ReactElement }) {
  const [state, setState] = useState<{ key: string; data: Metrics } | null>(() => {
    const cached = peekBoard(boardKey, app);
    return cached ? { key: `${app.key}/${boardKey}`, data: cached } : null;
  });
  const [loading, setLoading] = useState(() => !peekBoard(boardKey, app));
  const [error, setError] = useState<{ status?: number; message: string } | null>(null);
  const [revision, refreshBoard] = useReducer(value => value + 1, 0);

  useEffect(() => {
    const targetKey = `${app.key}/${boardKey}`;
    const cached = peekBoard(boardKey, app);
    if (cached && revision === 0) {
      setState({ key: targetKey, data: cached });
      setLoading(false);
      setError(null);
      return;
    }
    setError(null);
    setLoading(true);
    let active = true;
    loadBoard(boardKey, app).then(value => {
      if (!active) return;
      setState({ key: targetKey, data: value });
      setLoading(false);
    }, (err: unknown) => {
      if (!active) return;
      setLoading(false);
      if (err instanceof ApiError) setError({ status: err.status, message: err.message });
      else setError({ message: String(err) });
    });
    return () => { active = false; };
  }, [app.key, app.built_at, boardKey, revision]);

  if (error?.status === 428) {
    return <FirstRun appKey={app.key} />;
  }
  if (error && !state?.data) {
    return (
      <div className="alerts">
        <div className="alert critical">
          <span className="ico">⚠️</span>
          <span className="txt">{error.message}</span>
        </div>
      </div>
    );
  }
  if (!state?.data) return <DashboardSkeleton />;
  return (
    <StaleOverlay loading={loading}>
      {error && (
        <div className="alerts">
          <div className="alert critical">
            <span className="ico">⚠️</span>
            <span className="txt">{error.message}</span>
          </div>
        </div>
      )}
      <RefreshBoardContext value={refreshBoard}>
        <MetricsContext value={state.data}>{children}</MetricsContext>
      </RefreshBoardContext>
    </StaleOverlay>
  );
}

function DashboardShell() {
  const [layout, setLayout] = useState(() => localStorage.getItem("appdials-layout"));
  const [width, setWidth] = useState(window.innerWidth);
  useEffect(() => {
    const resize = () => setWidth(window.innerWidth);
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, []);
  const sidebar = width >= 711 && (layout ? layout === "side" : width > 1040);
  const layoutLabel = sidebar ? t("Use top navigation", "切换至顶部导航") : t("Use sidebar", "切换至侧栏导航");
  const toggleLayout = () => {
    const next = sidebar ? "top" : "side";
    localStorage.setItem("appdials-layout", next);
    setLayout(next);
  };
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const [apps, setApps] = useState<BoardApp[] | null>(null);
  const [error, setError] = useState("");
  // 「全部应用」页交上来的数据，只用来在标题旁画那行状态
  const [portfolioStatus, setPortfolioStatus] = useState<Portfolio | null>(null);
  useEffect(() => {
    let active = true;
    let sequence = 0;
    const refresh = () => {
      if (document.hidden) return;
      const id = ++sequence;
      get<BoardApp[]>("/api/boards/apps").then(rows => {
        if (!active || id !== sequence) return;
        setApps(old => JSON.stringify(old) === JSON.stringify(rows) ? old : rows);
        setError("");
      }, (err: Error) => {
        if (active && id === sequence) setError(err.message);
      });
    };
    refresh();
    if (demo) return () => { active = false; };
    const timer = window.setInterval(refresh, 30000);
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      active = false;
      clearInterval(timer);
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, []);
  const selected = params.get("app") ?? (demo ? null : localStorage.getItem("appdials-app"));
  const app = apps?.find(a => a.key === selected) ?? apps?.[0];
  const appKey = app?.key;
  const link = (path: string) => appKey ? `${path}?app=${encodeURIComponent(appKey)}` : path;
  const meta = app?.app;
  const enabled = (src?: SourceKey) => {
    if (!src || !meta) return true;
    return Boolean({ ios: meta.apple_id, play: meta.play_package, github: meta.main_repo }[src]);
  };
  const groups = GROUPS.filter(group => enabled(group.src));
  const boards = groups.flatMap(group => group.boards);
  const group = groups.find(g => g.boards.some(b => b.path === location.pathname));
  const allApps = (apps?.length ?? 0) > 1;
  const primary = primaryLinks(allApps).find(item => item.path === location.pathname);
  const title = primary?.name ?? tools.find(item => item.path === location.pathname)?.name ?? boards.find(b => b.path === location.pathname)?.name;
  const globalPage = isGlobal(location.pathname);
  // 有多个应用时首页是「全部应用」
  const home = allApps ? PORTFOLIO : link("/overview");
  const status = location.pathname === PORTFOLIO ? <PortfolioStatus data={portfolioStatus} /> : null;
  useEffect(() => {
    // The fallback route owns navigation until we have a valid board.
    if (globalPage || !appKey || !title) return;
    if (!demo) localStorage.setItem("appdials-app", appKey);
    if (params.get("app") !== appKey) {
      const next = new URLSearchParams(params);
      next.set("app", appKey);
      setParams(next, { replace: true });
    }
  }, [appKey, title, globalPage, params, setParams]);

  const dateText = meta?.data_through_oldest && meta.data_through_oldest !== meta.data_through
    ? t(`${meta.data_through_oldest} – ${meta.data_through}`, `${meta.data_through_oldest} 至 ${meta.data_through}`) : meta?.data_through;

  const suspenseFallback = location.pathname === INBOX
    ? <section className="card"><InboxSkeleton /></section>
    : ["/reports", "/recap", "/profile"].includes(location.pathname)
      ? <DetailSkeleton />
      : <DashboardSkeleton />;

  return (
    <div className={`dashboard ${sidebar ? "side" : "horizontal"}`}>
      <DashboardNav groups={groups} app={app} link={link} home={home} sidebar={sidebar} allApps={allApps} />
      <div className="workspace-tools">
        <div className={globalPage ? "workspace-title title-only" : "workspace-title"}>
          {!globalPage && (apps && apps.length > 1 ? (
            <Select aria-label={t("Select app", "选择应用")} className="app-picker" value={appKey ?? ""}
              options={apps.map(a => ({ value: a.key, label: a.name }))}
              onChange={value => {
                const q = new URLSearchParams(location.search);
                q.set("app", value);
                q.delete("version");
                q.delete("source");
                q.delete("evidence");
                q.delete("day");
                q.delete("rt");
                setParams(q);
              }} />
          ) : <strong title={app?.name}>{app?.name}</strong>)}
          {sidebar && <h1>{group?.label && `${group.label} · `}{title}</h1>}
        </div>
        {sidebar && status}
        {location.pathname === "/overview" && (meta?.apple_id || meta?.play_package) && <OverviewPeriod />}
        {width >= 711 && (
          <button className="icon-btn layout-toggle" title={layoutLabel} aria-label={layoutLabel}
            aria-pressed={sidebar} onClick={toggleLayout}><Icon name="sidebar" /></button>
        )}
      </div>
      <main className="workspace">
        {globalPage && !sidebar && title && (
          <div className="board-title-row"><h1 className="board-title">{title}</h1>{status}</div>
        )}
        {!sidebar && !globalPage && !primary && title && <h1 className="board-title">{group?.label && `${group.label} · `}{title}</h1>}
        {error && <div className="alert critical">{error}</div>}
        {!apps && !error && <DashboardSkeleton />}
        {demo && <div className="demo-notice">
          <span>{location.pathname === "/import"
            ? t("Local reports · No uploads", "本地报表 · 文件不会上传")
            : t("Live demo · Fictional apps", "在线演示 · 虚构应用")}</span>
          {location.pathname === "/recap"
            ? <Link to="/import">{t("Use your own report", "用自己的报表生成")} →</Link>
            : location.pathname === "/import" && site
            ? <a href="#/guide?section=import">{t("Report guide", "导入指南")} →</a>
            : <a href={site ? "#/guide?section=docker" : "#/setup"}>{t("Get started", "开始使用")} →</a>}
          <a href="#/">{t("Exit demo", "退出演示")}</a>
        </div>}
        <Suspense fallback={suspenseFallback}>
          {location.pathname === "/import" && <ImportPage demo={demo} />}
          {apps?.length === 0 && location.pathname !== "/import" && <FirstRun />}
          {app && apps && location.pathname !== "/import" && (
            <AppsContext value={apps}>
              <Routes>
                <Route path="/recap" element={<RecapPage appKey={app.key} demo={demo} />} />
                <Route path="/profile" element={<ProfilesPage appKey={app.key} demo={demo} />} />
                {demo && <Route path="/admin/runs" element={<p className="empty">
                  {t("Sample collection failed for Hex Notes. Check the GitHub connection and retry in a self-hosted instance.",
                     "Hex Notes 示例采集失败。在自托管实例中可检查 GitHub 连接后重试。")}
                  {" "}<Link to="/health?app=hex-notes">{t("Data health", "数据健康")} →</Link>
                </p>} />}
                <Route path={INBOX} element={<ReviewInbox />} />
                <Route path={PORTFOLIO} element={allApps
                  ? <PortfolioPage onStatus={setPortfolioStatus} />
                  : <Navigate to={link("/overview")} replace />} />
                {boards.map(b => (
                  <Route key={b.path} path={b.path}
                    element={<BoardData key={b.path} app={app} boardKey={b.path.slice(1)}>{b.el}</BoardData>} />
                ))}
                <Route path="/reports" element={<ReportsPage key={app.key} selectedApp={app.key} revision={app.built_at} />} />
                <Route path="*" element={<Navigate to={home} replace />} />
              </Routes>
            </AppsContext>
          )}
        </Suspense>

        <footer className="foot">
          {dateText && !globalPage && <Link to={link("/health")}>{t("Data through", "各指标数据截至")} {dateText}</Link>}
          <span>AppDials v{__APP_VERSION__}</span>
        </footer>
      </main>
    </div>
  );
}

function AdminShell() {
  const { logout } = useAuth();
  const { pathname } = useLocation();
  const [width, setWidth] = useState(window.innerWidth);
  useEffect(() => {
    const resize = () => setWidth(window.innerWidth);
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, []);
  const sidebar = width >= 900;
  const activePage = ADMIN_PAGES.find(p => pathname === `/admin/${p.path}`);

  if (!sidebar) {
    return (
      <div className="wrap admin-wrap">
        <header className="top admin-top">
          <h1 className="brand"><span className="dial-mark" />AppDials <span className="admin-badge">{t("Settings", "管理控制台")}</span></h1>
          <span style={{ flex: 1 }} />
          <Link className="theme-toggle admin-entry" to="/overview">{t("Back to analytics", "返回看板")}</Link>
          <LanguageSwitch />
          <ThemeToggle />
          <button className="theme-toggle" onClick={logout}>{t("Sign out", "退出")}</button>
        </header>

        <nav className="boards admin-nav">
          {ADMIN_PAGES.map((b) => (
            <NavLink key={b.path} to={`/admin/${b.path}`}
                     className={({ isActive }) => (isActive ? "active" : "")}>
              {b.name}
            </NavLink>
          ))}
        </nav>

        <Suspense fallback={<AdminSkeleton />}>
          <Routes>
            {ADMIN_PAGES.map((b) => (
              <Route key={b.path} path={b.path} element={b.el} />
            ))}
            <Route path="*" element={<Navigate to="/admin/connections" replace />} />
          </Routes>
        </Suspense>

        <footer className="foot">
          {t("Changes apply immediately. Credentials are encrypted and masked. · v", "配置改动即时生效（调度器热重载）· 凭据加密存储，回显一律脱敏 · v")}{__APP_VERSION__} · <SourceLink />
        </footer>
      </div>
    );
  }

  return (
    <div className="dashboard side admin-shell">
      <header className="dashboard-nav">
        <Link to="/overview" className="brand"><span className="dial-mark" />AppDials</Link>
        <Link className="nav-back-link" to="/overview">
          <Icon name="prev" size={14} />{t("Back to analytics", "返回数据看板")}
        </Link>
        <span className="nav-section-label">{t("Admin console", "管理控制台")}</span>
        <nav className="primary-nav" style={{ marginTop: 4 }} aria-label={t("Settings", "管理控制台")}>
          {ADMIN_PAGES.map((b) => (
            <NavLink key={b.path} to={`/admin/${b.path}`}
              className={({ isActive }) => (isActive ? "active" : "")}>
              <Icon name={b.icon} size={16} />{b.name}
            </NavLink>
          ))}
        </nav>
        <div className="nav-settings">
          <ThemeToggle />
          <LogoutButton />
        </div>
        <div className="nav-links"><SourceLink /><LanguageSwitch /></div>
      </header>
      <div className="workspace-tools">
        <div className="workspace-title">
          <strong>{t("Settings", "管理控制台")}</strong>
          {activePage && <h1>{activePage.name}</h1>}
        </div>
      </div>
      <main className="workspace">
        <Suspense fallback={<AdminSkeleton />}>
          <Routes>
            {ADMIN_PAGES.map((b) => (
              <Route key={b.path} path={b.path} element={b.el} />
            ))}
            <Route path="*" element={<Navigate to="/admin/connections" replace />} />
          </Routes>
        </Suspense>
        <footer className="foot">
          <span>{t("Changes apply immediately. Credentials are encrypted and masked.", "配置改动即时生效（调度器热重载）· 凭据加密存储，回显一律脱敏")}</span>
          <span>AppDials v{__APP_VERSION__}</span>
        </footer>
      </main>
    </div>
  );
}

export default function App() {
  const { search } = useLocation();
  return (
    <ControlsProvider>
      <Routes>
        {!demo && <Route path="/admin/*" element={<AdminShell />} />}
        {!demo && <Route path="/setup" element={<SetupPage key={search} />} />}
        <Route path="/*" element={<DashboardShell />} />
      </Routes>
    </ControlsProvider>
  );
}
