import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";
import "./dashboard.css";
import App from "./App";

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
    <App />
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
