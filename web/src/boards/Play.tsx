import { AreaChart, BarsH } from "../components/charts";
import { Card, DataTable, KpiRow, PlatformSubNav } from "../components/ui";
import { fmt, useMetrics } from "../data";
import { displayText, isEnglish, t } from "../i18n";

const STATE_TEXT: Record<string, string> = {
  ok: t("Connected", "已接入"),
  covered: t("Covered by another source", "空通道，指标另有来源"),
  waiting: t("Waiting for data", "等数据"),
  off: t("Not configured", "未配置"),
};

// Play 侧四条通道的状态，在这一页集中交代
const PLAY_SOURCES = ["Play 商店页", "Play 评论", "Play 批量报告", "Play 崩溃（vitals API）"];

export default function Play() {
  const d = useMetrics();
  const q = d.app.key ? `?app=${encodeURIComponent(d.app.key)}` : "";
  const zh = d.ratings?.play?.["zh-CN"];
  const en = d.ratings?.play?.["en-US"];
  const releaseDownloads = d.github?.latest?.[d.app?.main_repo ?? ""]?.release_downloads_total;
  const reach = d.android_reach;
  // KPI 的 value 可能是 "1,000+" 这类档位文本，取数前先过一道类型守卫
  const num = (label: string): number | null => {
    const v = (d.kpi ?? []).find((k) => k.label === label)?.value;
    return typeof v === "number" ? v : null;
  };
  const playMau = num("月活跃用户");
  const installed = num("当前安装用户");

  const installsDaily = d.play_installs_daily ?? [];
  const activeDevices = installsDaily.at(-1)?.active_devices ?? null;
  const installs30 = installsDaily.slice(-30).reduce((s, x) => s + (x.installs ?? 0), 0);
  const traffic30 = (d.play_traffic_daily ?? []).slice(-30);
  const v30 = traffic30.reduce((s, x) => s + x.visitors, 0);
  const cvr30 = v30 ? (traffic30.reduce((s, x) => s + x.acquisitions, 0) / v30) * 100 : null;

  const primary = isEnglish ? en : zh;
  const fallback = isEnglish ? zh : en;
  const dist = primary?.star_distribution ?? fallback?.star_distribution;
  const installRange = primary?.installs_text ?? fallback?.installs_text ?? null;
  const bars = dist
    ? [5, 4, 3, 2, 1].map((s) => ({ name: t(`${s} ★`, `${s} 星`), value: dist[String(s)] ?? 0 }))
    : [];

  const hasDist = playMau !== null || installed !== null || reach?.github_active_floor != null;
  const hasFeatureSeries = (reach?.github_direct_series?.length ?? 0) > 0;

  return (
    <>
      <PlatformSubNav
        src="play"
        label="Google Play"
        note={t("Public store listings, Play Console metrics and release downloads.", "商店页公开数据、Play Console 指标和发版下载量。")}
        items={[
          { to: `/play${q}`, label: t("Overview", "概况") },
          { to: `/play-acquisition${q}`, label: t("Acquisition", "获客") },
        ]}
      />

      <KpiRow
        tiles={[
          ...[
            { label: t("English listing", "评分（英文区）"), listing: en },
            { label: t("Chinese listing", "评分（中文区）"), listing: zh },
          ].map(({ label, listing }) => ({
            label,
            platform: "Android",
            value: listing?.rating ?? null,
            unit: "★",
            note: listing?.ratings_total != null
              ? t(`${fmt(listing.ratings_total)} ratings`, `${fmt(listing.ratings_total)} 个评分`)
              : t("Store listing", "商店页"),
          })),
          {
            label: t("Install range", "安装量档位"),
            platform: "Android",
            value: installRange,
            note: t("Public store listing", "商店页公开档位"),
          },
          {
            label: t("Active devices", "活跃设备"),
            platform: "Android",
            value: activeDevices,
            note: t("Play bulk reports", "Play 批量报告"),
          },
          {
            label: t("Installs · 30 days", "近 30 天安装"),
            platform: "Android",
            value: installsDaily.length ? installs30 : null,
            note: t("Google Play installs", "来自 Google Play 的安装"),
          },
          {
            label: t("Conversion · 30 days", "近 30 天转化率"),
            platform: "Android",
            value: cvr30 === null ? null : Number(cvr30.toFixed(1)),
            unit: "%",
            note: t("Listing visitors who installed", "商店页访问 → 安装转化率"),
          },
        ]}
      />

      {(hasDist || hasFeatureSeries) && (
        <div className={hasDist && hasFeatureSeries ? "w-grid" : undefined}>
          {hasFeatureSeries && (
            <Card
              className={hasDist ? "span-7" : undefined}
              title={t("Downloads by feature release", "各功能版下载量")}
              source="github"
              info={t(
                "Hollow points mark the latest release and releases superseded within 7 days.",
                "空心点标记最新版和上线不足 7 天就被下一版替代的版本。",
              )}
            >
              <div className="legend">
                <span className="item">
                  <span className="swatch" style={{ background: "var(--src-github)" }} />
                  {t("Downloads", "下载次数")}
                </span>
                <span className="item">
                  <span className="hollow" style={{ borderColor: "var(--src-github)" }} />
                  {t("Latest or under 7 days", "最新版或上线不足 7 天")}
                </span>
              </div>
              <AreaChart
                color="var(--src-github)"
                points={(reach?.github_direct_series ?? []).map((r) => ({
                  x: r.tag,
                  y: r.downloads,
                  label: `${r.tag} (${r.date} · ${r.days_live}${t(" days", " 天")})`,
                  estimated: !r.mature,
                }))}
              />
              <DataTable
                columns={[t("Feature release", "功能版"), t("Release date", "发布日"), t("Downloads", "下载次数"), t("Days live", "在线天数"), t("Comparable", "可比")]}
                rows={(reach?.github_direct_series ?? [])
                  .slice()
                  .reverse()
                  .map((r) => [r.tag, r.date, fmt(r.downloads), r.days_live, r.mature ? "✓" : "✗"])}
              />
            </Card>
          )}

          {hasDist && (
            <Card
              className={hasFeatureSeries ? "span-5" : undefined}
              title={t("Android distribution", "Android 分发渠道")}
              info={t("Play counts users. GitHub counts downloads, including repeat downloads.", "Play 统计用户数，GitHub 统计下载次数，包含重复下载。")}
            >
              <div className="hbars">
                <div className="hbar plat-row plat-head">
                  <span>{t("Channel", "渠道")}</span>
                  <span>{t("Metric", "依据")}</span>
                  <span>{t("Value", "数值")}</span>
                  <span>{t("Details", "说明")}</span>
                </div>
                {(playMau !== null || installed !== null) && (
                  <div className="hbar plat-row">
                    <span className="hb-name">Play Console</span>
                    <span className="plat-cell">{t("28-day active users", "近 28 天活跃用户")}</span>
                    <span className="plat-cell">
                      <b>{fmt(playMau)}</b>
                    </span>
                    <span className="plat-note">
                      {t("Installed audience", "当前安装用户")} · <b>{fmt(installed)}</b>
                    </span>
                  </div>
                )}
                {reach?.github_active_floor != null && (
                  <div className="hbar plat-row">
                    <span className="hb-name">GitHub Releases</span>
                    <span className="plat-cell">{t("Median release downloads", "功能版下载量中位数")}</span>
                    <span className="plat-cell">
                      <b>{fmt(reach.github_active_floor)}</b>
                    </span>
                    <span className="plat-note">
                      {t("Up to 5 recent comparable releases (x.y.0)", "近 5 个可比功能版（x.y.0）")}
                      {" · "}{t("All downloads", "累计下载")} <b>{fmt(reach.github_total_downloads)}</b>
                    </span>
                  </div>
                )}
              </div>
              {(reach?.github_feature_releases?.length ?? 0) > 0 && (
                <DataTable
                  columns={[t("Feature release", "功能版"), t("Release date", "发布日"), t("Downloads", "下载次数")]}
                  rows={(reach?.github_feature_releases ?? []).map((r) => [r.tag, r.date, fmt(r.downloads)])}
                />
              )}
            </Card>
          )}
        </div>
      )}

      <div className="w-grid">
        <div className="span-5 w-stack">
          <Card
            title={t("Rating distribution", "评分分布")}
            source="play"
            info={t("Daily snapshots from the public Play Store listing.", "商店页公开数据，每天留一份历史快照。")}
          >
            <BarsH items={bars} color="var(--src-play)" suffix={t("", " 条")} />
          </Card>

          {releaseDownloads != null && (
            <Card
              title={t("GitHub release downloads", "GitHub 发版下载量")}
              source="github"
              info={t("The total includes repeat downloads and updates.", "累计下载包含重复下载和更新。")}
            >
              <p className="hint" style={{ marginBottom: 0 }}>
                {t("All releases", "所有版本")} · <b>{fmt(releaseDownloads)}</b>
                {installRange && <> · {t("Play install range", "Play 安装量档位")} {installRange}</>}
              </p>
            </Card>
          )}
        </div>

        <Card
          className="span-7"
          title={t("Data sources", "接入进度")}
          source="play"
          info={t("Store listings, reviews, bulk reports and Android vitals sync independently.", "商店页、评论、批量报告和 Android vitals 独立同步。")}
        >
          <DataTable
            open
            columns={[t("Source", "通道"), t("Status", "状态"), t("Details", "说明")]}
            rows={PLAY_SOURCES.map((key) => {
              const s = d.source_status?.[key];
              return [displayText(key), s ? (STATE_TEXT[s.state] ?? s.state) : "—", displayText(s?.detail ?? "—")];
            })}
          />
        </Card>
      </div>
    </>
  );
}
