import { useState } from "react";
import { Link, NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { BoardLinkPrefix, MetricsContext, useMetrics } from "../data";
import { LanguageSwitch, t } from "../i18n";
import { ControlsProvider } from "../components/controls";
import { Icon } from "../components/Icon";
import Overview, { OverviewPeriod } from "../boards/Overview";
import Releases from "../boards/Releases";
import Health from "../boards/Health";
import Trends from "../boards/Trends";
import PlayInstalls from "../boards/PlayInstalls";
import Engagement from "../boards/Engagement";
import Community from "../boards/Community";
import { Card } from "../components/ui";
import { FeedbackList } from "../components/FeedbackList";
import { createDemoData, createDemoObservation } from "./demoData";
import "./onboarding.css";

function DemoReviews() {
  const d = useMetrics();
  return <Card title={t("Release feedback", "发版反馈")}>
    <FeedbackList items={d.summary.low} />
  </Card>;
}

export function DemoPage() {
  return <ControlsProvider><DemoBoards /></ControlsProvider>;
}

function DemoBoards() {
  const { pathname } = useLocation();
  const [data] = useState(createDemoData);
  const [dark, setDark] = useState(document.documentElement.dataset.theme === "dark");
  function toggleTheme() {
    const next = dark ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("appdials-theme", next);
    setDark(!dark);
  }
  return (
    <BoardLinkPrefix value="/demo">
      <MetricsContext value={data}>
        <div className="wrap onboarding-demo">
          <header className="onboarding-header">
            <Link className="brand" to="/demo/overview"><span className="dial-mark" />AppDials</Link>
            <div className="onboarding-actions">
              <LanguageSwitch />
              <button type="button" className="icon-btn" onClick={toggleTheme}
                aria-label={dark ? t("Switch to light mode", "切换浅色") : t("Switch to dark mode", "切换深色")}>
                <Icon name={dark ? "sun" : "moon"} />
              </button>
              <Link className="btn" to="/overview">{t("Exit demo", "退出演示")}</Link>
            </div>
          </header>
          <div className="onboarding-demo-title">
            <div className="onboarding-heading">
              <h1>Orbit Notes</h1>
              <p>{t("Read-only demo with synthetic app data", "只读演示 · 使用合成应用数据")}</p>
            </div>
            <Link className="btn primary" to="/setup">{t("Connect your app", "接入你的应用")}</Link>
          </div>
          <div className="onboarding-demo-toolbar">
            <nav className="primary-nav" aria-label={t("Demo dashboards", "演示看板")}>
              <NavLink to="/demo/overview"><Icon name="overview" />{t("Overview", "总览")}</NavLink>
              <NavLink to="/demo/releases"><Icon name="releases" />{t("Releases", "版本复盘")}</NavLink>
              <NavLink to="/demo/health"><Icon name="health" />{t("Data health", "数据健康")}</NavLink>
            </nav>
            {pathname === "/demo/overview" && <OverviewPeriod />}
          </div>
          <main className="workspace">
            <Routes>
              <Route path="overview" element={<Overview />} />
              <Route path="releases" element={<Releases demoObservation={createDemoObservation} />} />
              <Route path="health" element={<Health />} />
              <Route path="trends" element={<Trends />} />
              <Route path="engagement" element={<Engagement />} />
              <Route path="play" element={<PlayInstalls />} />
              <Route path="play-installs" element={<PlayInstalls />} />
              <Route path="community" element={<Community />} />
              <Route path="reputation" element={<DemoReviews />} />
              <Route path="*" element={<Navigate replace to="/demo/overview" />} />
            </Routes>
          </main>
        </div>
      </MetricsContext>
    </BoardLinkPrefix>
  );
}
