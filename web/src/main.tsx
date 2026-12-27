import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";
import "./dashboard.css";
import { HashRouter, Route, Routes, useLocation, useSearchParams } from "react-router-dom";
import { AuthProvider, LoginPage, useAuth } from "./auth";
import { t } from "./i18n";

const App = lazy(() => import("./App"));
const Demo = lazy(() => import("./onboarding/DemoPage").then(m => ({ default: m.DemoPage })));
const PublicReport = lazy(() => import("./reports/ReportsPage").then(m => ({ default: m.PublicReportShell })));

function Gate() {
  const { status } = useAuth();
  const { pathname, search } = useLocation();
  const [params] = useSearchParams();
  const rt = params.get("rt");
  if (pathname === "/reports" && rt) {
    return <PublicReport key={search} share={{
      rt, app: params.get("app") ?? "", cadence: params.get("cadence") ?? "weekly",
      period: params.get("period") ?? "",
    }} />;
  }
  if (status === "checking") return <p className="empty">{t("Checking session…", "检查登录状态…")}</p>;
  return status === "out" ? <LoginPage /> : <App />;
}

// Reuse local display preferences after upgrading an existing instance.
for (const key of ["app", "theme", "layout"]) {
  const previous = localStorage.getItem(`beemetrics-${key}`);
  if (previous && !localStorage.getItem(`appdials-${key}`)) {
    localStorage.setItem(`appdials-${key}`, previous);
  }
}
document.documentElement.dataset.theme = localStorage.getItem("appdials-theme") === "dark" ? "dark" : "light";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <HashRouter>
      <Suspense fallback={<p className="empty">{t("Loading…", "加载中…")}</p>}>
        <Routes>
          <Route path="/demo/*" element={<Demo />} />
          <Route path="/*" element={<AuthProvider><Gate /></AuthProvider>} />
        </Routes>
      </Suspense>
    </HashRouter>
  </StrictMode>,
);

// PWA：仅生产构建注册。SW 要求安全上下文（https / localhost）——
// NAS 走 http 内网地址时这里静默跳过，页面照常工作，只是没有离线壳与安装提示
// （iOS 的"添加到主屏幕"不依赖 SW，仍然可用）。
if (import.meta.env.PROD && "serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {
      /* http 环境注册失败是预期行为，不打扰 */
    });
  });
}
