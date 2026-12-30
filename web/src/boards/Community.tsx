import { AreaChart, BarsH } from "../components/charts";
import { Card, DataTable, InfoTip, KpiRow, SectionHeading } from "../components/ui";
import { fmt, useMetrics } from "../data";
import { t } from "../i18n";

const PLATFORM_ORDER = ["macOS", "Windows", "Linux", "Android APK", "iOS", "Other"];

function platformLabel(name: string): string {
  return name === "Other" ? t("Other", "其他") : name;
}

function formatCloseTime(hours: number | null | undefined): string {
  if (hours === null || hours === undefined || !Number.isFinite(hours)) return "—";
  if (hours < 24) return `${hours.toFixed(1)}h`;
  return `${(hours / 24).toFixed(1)}d`;
}

export default function Community() {
  const d = useMetrics();
  const MAIN = d.app?.main_repo ?? "";
  const repos = Object.entries(d.github?.latest ?? {});
  const main = d.github?.latest?.[MAIN];
  const history = d.github?.stars_history ?? [];
  const starHist = d.star_history?.series ?? [];
  const lifetimeRaw = (d.kpi ?? []).find((k) => k.label === "累计首次下载")?.value ?? null;
  const lifetimeIos = typeof lifetimeRaw === "number" ? lifetimeRaw : null; // 安装量档位是字符串，除法前过滤掉

  const byTag = Object.entries(main?.release_downloads_by_tag ?? {})
    .map(([name, value]) => ({ name, value }))
    .sort((a, b) => b.value - a.value)
    .slice(0, 12);

  const rawByPlatform = main?.release_downloads_by_platform ?? {};
  const byPlatform = Object.entries(rawByPlatform)
    .filter(([, count]) => typeof count === "number" && count > 0)
    .sort(([aKey, aVal], [bKey, bVal]) => {
      if (bVal !== aVal) return bVal - aVal;
      const ia = PLATFORM_ORDER.indexOf(aKey);
      const ib = PLATFORM_ORDER.indexOf(bKey);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || aKey.localeCompare(bKey);
    });
  const totalPlatformDownloads = byPlatform.reduce((acc, [, val]) => acc + val, 0);

  const platformByTagEntries = Object.entries(main?.release_platform_by_tag ?? {}).filter(
    ([, counts]) => counts && Object.values(counts).some((val) => val > 0),
  );
  const observedPlatforms = (() => {
    const seen = new Set<string>();
    for (const [, counts] of platformByTagEntries) {
      for (const [plat, val] of Object.entries(counts)) {
        if (val > 0) seen.add(plat);
      }
    }
    return [...seen].sort((a, b) => {
      const diff = (rawByPlatform[b] ?? 0) - (rawByPlatform[a] ?? 0);
      if (diff !== 0) return diff;
      const ia = PLATFORM_ORDER.indexOf(a);
      const ib = PLATFORM_ORDER.indexOf(b);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.localeCompare(b);
    });
  })();

  const pulse = main?.community_pulse;

  const traffic = d.github_traffic;
  const trafficDaily = traffic?.daily ?? [];
  const referrers = traffic?.referrers ?? [];
  const paths = traffic?.paths ?? [];
  const hasTrafficData =
    trafficDaily.length > 0 || traffic?.views_14d != null || traffic?.clones_14d != null;
  const trafficRestricted = traffic?.status === "anonymous" || traffic?.status === "denied";

  return (
    <>
      <div className="platform-subnav">
        <div className="platform-subnav-left">
          <span className="src-chip github">GitHub</span>
          <InfoTip text={t("Repository activity and release asset downloads.", "仓库动态和版本附件下载量。")} />
        </div>
      </div>

      <KpiRow
        tiles={[
          { label: t("Stars", "Star"), value: main?.stars ?? null, note: MAIN },
          { label: t("Forks", "Fork"), value: main?.forks ?? null },
          { label: t("Open issues", "未关闭 issue"), value: main?.open_issues ?? null },
          {
            label: t("Release downloads", "Release 累计下载"),
            value: main?.release_downloads_total ?? null,
            note:
              main?.release_downloads_total && lifetimeIos
                ? t(`${(main.release_downloads_total / lifetimeIos).toFixed(1)}× first-time iOS downloads`,
                    `约为 iOS 首次下载的 ${(main.release_downloads_total / lifetimeIos).toFixed(1)} 倍`)
                : t("All release assets", "全部版本附件"),
          },
          { label: t("Releases", "发布版本数"), value: main?.release_count ?? null },
        ]}
      />

      <div className="w-grid">
        {starHist.length >= 2 ? (
          <Card
            className="span-7"
            title={t("Stars over time", "Star 走势（建仓至今）")}
            source="github"
            info={t(
              `Weekly estimates from stargazer timestamps. Recorded events: ${fmt(d.star_history.events_total)}. Current stars: ${fmt(d.star_history.net_stars_now)}. Removed stars and changes during collection can affect the total.`,
              `根据加星时间按周统计，累计 ${fmt(d.star_history.events_total)} 次。取消加星和采集期间的变动可能产生差异，当前为 ${fmt(d.star_history.net_stars_now)} 个 star。`,
            )}
          >
            <AreaChart
              points={starHist.map((h) => ({ x: h.date.slice(2, 7), y: h.stars, label: h.date }))}
            />
          </Card>
        ) : (
          <Card
            className="span-7"
            title={t("Stars over time", "Star 走势")}
            source="github"
            info={
              history.length >= 2
                ? t("Based on daily snapshots.", "根据每日快照统计。")
                : t("Collect snapshots on two different days to see the trend.", "采集至少两个不同日期的快照后即可显示趋势。")
            }
          >
            <AreaChart
              points={history.map((h) => ({ x: h.date.slice(5), y: h.value, label: h.date }))}
              emptyText={t("Waiting for two daily snapshots.", "Star 走势需要至少两天的快照")}
            />
            <DataTable
              columns={[t("Date", "日期"), t("Total stars", "Star 合计")]}
              rows={history.slice().reverse().map((h) => [h.date, fmt(h.value)])}
            />
          </Card>
        )}

        <Card
          className="span-5"
          title={t("Repositories", "各仓库")}
          info={t("Repositories linked to this app.", "当前应用绑定的仓库。")}
        >
          <div className="repo-list">
            {repos.map(([name, r]) => (
              <div className="repo" key={name}>
                <span className="n">{name}{r.stale
                  && <small className="hint"> · {t("Refresh failed", "刷新失败")}{r.collected_at
                    && " · " + t("Last snapshot ", "上次快照 ") + r.collected_at.slice(0, 10)}</small>}</span>
                <span className="s">
                  <span>★ {fmt(r.stars)}</span>
                  <span>{t("Forks", "Fork")} {fmt(r.forks)}</span>
                  <span>{t("Open issues", "未关闭 issue")} {fmt(r.open_issues)}</span>
                  <span>{t("Release downloads", "版本下载")} {fmt(r.release_downloads_total)}{r.releases_stale
                    && <small className="hint"> · {t("Previous snapshot", "上次快照")}</small>}</span>
                </span>
              </div>
            ))}
          </div>
        </Card>
      </div>

      {byTag.length > 0 && (
        <Card
          title={t("Release downloads by tag", "各版本 Release 下载量")}
          info={t("Top 12 tags by download count.", "按下载量排序的前 12 个标签。")}
        >
          <BarsH items={byTag} color="var(--series-3)" suffix={t("", " 次")} />
          <DataTable
            columns={[t("Version", "版本"), t("Downloads", "下载次数")]}
            rows={byTag.map((tag) => [tag.name, fmt(tag.value)])}
          />
        </Card>
      )}

      {(byPlatform.length > 0 || platformByTagEntries.length > 0) && (
        <Card
          title={t("Multi-platform release distribution", "跨平台安装包分发拆解")}
          source="github"
          info={t(
            "Release asset downloads classified by target OS installer filename (checksums, signatures, and metadata files excluded).",
            "按 GitHub Release 资产文件名归类的各平台安装包下载分布（已自动排除校验和、签名与元数据文件）。",
          )}
        >
          {byPlatform.length > 0 && platformByTagEntries.length > 0 ? (
            <div className="w-grid" style={{ marginBottom: 0 }}>
              <div className="span-5">
                <h4 className="sub">{t("Total downloads by platform", "各平台累计下载")}</h4>
                <BarsH
                  items={byPlatform.map(([name, value]) => ({ name: platformLabel(name), value }))}
                  color="var(--series-1)"
                  valueFmt={(val) => {
                    const share = totalPlatformDownloads > 0 ? ((val / totalPlatformDownloads) * 100).toFixed(1) : "0.0";
                    return `${fmt(val)} (${share}%)`;
                  }}
                />
              </div>
              <div className="span-7">
                <h4 className="sub">{t("Recent releases by platform", "近期版本分平台下载")}</h4>
                <DataTable
                  open
                  columns={[t("Tag", "版本"), ...observedPlatforms.map(platformLabel), t("Total", "合计")]}
                  rows={platformByTagEntries.map(([tag, counts]) => {
                    const rowTotal = observedPlatforms.reduce((sum, plat) => sum + (counts[plat] ?? 0), 0);
                    return [
                      tag,
                      ...observedPlatforms.map((plat) => (counts[plat] ? fmt(counts[plat]) : "—")),
                      fmt(rowTotal),
                    ];
                  })}
                />
              </div>
            </div>
          ) : byPlatform.length > 0 ? (
            <BarsH
              items={byPlatform.map(([name, value]) => ({ name: platformLabel(name), value }))}
              color="var(--series-1)"
              valueFmt={(val) => {
                const share = totalPlatformDownloads > 0 ? ((val / totalPlatformDownloads) * 100).toFixed(1) : "0.0";
                return `${fmt(val)} (${share}%)`;
              }}
            />
          ) : (
            <DataTable
              open
              columns={[t("Tag", "版本"), ...observedPlatforms.map(platformLabel), t("Total", "合计")]}
              rows={platformByTagEntries.map(([tag, counts]) => {
                const rowTotal = observedPlatforms.reduce((sum, plat) => sum + (counts[plat] ?? 0), 0);
                return [
                  tag,
                  ...observedPlatforms.map((plat) => (counts[plat] ? fmt(counts[plat]) : "—")),
                  fmt(rowTotal),
                ];
              })}
            />
          )}
        </Card>
      )}

      {pulse && (
        <>
          <SectionHeading
            src="github"
            title={t("Community pulse", "社区响应与迭代脉搏")}
            note={t(
              `${MAIN ? `${MAIN} · ` : ""}Issues only (PRs excluded) · Median close time over 90d`,
              `${MAIN ? `${MAIN} · ` : ""}仅统计 Issue（不含 PR）· 关闭中位耗时取近 90 天`,
            )}
          />
          <KpiRow
            dense
            tiles={[
              {
                label: t("Open bugs", "待修 Bug"),
                platform: "GitHub",
                value: pulse.open_bugs,
                note: t("Open bug / crash issues", "含 bug / crash 等标签"),
              },
              {
                label: t("Open feature requests", "功能需求"),
                platform: "GitHub",
                value: pulse.open_features,
                note: t("Open enhancement / feature issues", "含 enhancement / feature 等标签"),
              },
              {
                label: t("Opened (30d)", "近 30 天新增"),
                platform: "GitHub",
                value: pulse.opened_30d,
                note: t("Issues opened in last 30 days", "近 30 天新建 Issue"),
              },
              {
                label: t("Closed (30d)", "近 30 天关闭"),
                platform: "GitHub",
                value: pulse.closed_30d,
                note: pulse.opened_30d > 0
                  ? t(
                      `${Math.round((pulse.closed_30d / pulse.opened_30d) * 100)}% of 30d opened`,
                      `为近 30 天新增的 ${Math.round((pulse.closed_30d / pulse.opened_30d) * 100)}%`,
                    )
                  : t("Issues closed in last 30 days", "近 30 天已关闭 Issue"),
              },
              {
                label: t("Median close time", "关闭中位耗时"),
                platform: "GitHub",
                value: formatCloseTime(pulse.median_close_hours),
                note: pulse.median_close_hours == null
                  ? t("No closed issues in last 90d", "近 90 天无关闭记录")
                  : t("Median issue resolution (90d)", "近 90 天关闭中位数"),
              },
            ]}
          />
        </>
      )}

      <SectionHeading
        src="github"
        title={t("Traffic & clones archive", "访问与克隆归档（突破 14 天限制）")}
        note={traffic?.repo
          ? `${traffic.repo}${traffic.updated_at ? ` · ${traffic.updated_at.slice(0, 10)}` : ""}`
          : t("GitHub Traffic API archive", "GitHub Traffic API 永久归档")}
      />

      {trafficRestricted && (
        <div className="alerts">
          <div className="alert info">
            <span className="ico">🔑</span>
            <span className="txt">
              <b>{t("GitHub token with traffic permission required", "需要具备仓库流量权限的 GITHUB_TOKEN")}</b>
              {" · "}
              {t(
                "GitHub’s Traffic API requires a GITHUB_TOKEN with repository Push or Administration/Traffic access. Configuring one also raises the 60/hr anonymous rate limit so full stargazer history works for repositories with >500 stars.",
                "GitHub Traffic API 需要具备仓库 Push / Administration / Traffic 权限的 GITHUB_TOKEN。配置后还可解除 60 次/小时的匿名限速，支持为超过 500 Star 的仓库完整回填 Star 历史。",
              )}
            </span>
          </div>
        </div>
      )}

      {traffic?.status === "error" && (
        <div className="alerts">
          <div className="alert">
            <span className="ico">⚠️</span>
            <span className="txt">
              <b>{t("Latest GitHub traffic sync failed", "最近一次 GitHub 流量同步失败")}</b>
              {" · "}
              {t("Check run logs under Settings → Run history.", "请在「管理 → 执行记录」查看错误详情。")}
            </span>
          </div>
        </div>
      )}

      {hasTrafficData ? (
        <>
          <KpiRow
            dense
            tiles={[
              {
                label: t("14d views", "近 14 天访问"),
                platform: "GitHub",
                value: traffic?.views_14d ?? null,
                note: traffic?.views_14d_uniques != null
                  ? t(`${fmt(traffic.views_14d_uniques)} unique`, `${fmt(traffic.views_14d_uniques)} 独立访客`)
                  : undefined,
              },
              {
                label: t("14d clones", "近 14 天克隆"),
                platform: "GitHub",
                value: traffic?.clones_14d ?? null,
                note: traffic?.clones_14d_uniques != null
                  ? t(`${fmt(traffic.clones_14d_uniques)} unique`, `${fmt(traffic.clones_14d_uniques)} 独立克隆者`)
                  : undefined,
              },
              {
                label: t("Archived days", "已永久归档天数"),
                platform: "GitHub",
                value: trafficDaily.length > 0 ? trafficDaily.length : null,
                unit: t(" days", " 天"),
                note: trafficDaily.length > 0
                  ? `${trafficDaily[0].date} – ${trafficDaily.at(-1)!.date}`
                  : undefined,
              },
            ]}
          />

          {trafficDaily.length > 0 && (
            <div className="w-grid">
              <Card
                className="span-6"
                title={t("Daily views", "每日访问趋势")}
                source="github"
                info={t(
                  "GitHub retains only 14 days of traffic. AppDials appends each sync into a permanent local archive.",
                  "GitHub 官方仅保留 14 天流量数据，AppDials 每次采集自动增量归档到本地。",
                )}
              >
                <div className="legend">
                  <span className="item">
                    <span className="swatch" style={{ background: "var(--series-1)" }} />
                    {t("Views", "访问次数")}
                  </span>
                  <span className="item">
                    <span className="swatch" style={{ background: "var(--series-3)" }} />
                    {t("Unique visitors", "独立访客")}
                  </span>
                </div>
                <AreaChart
                  label={t("Views", "访问次数")}
                  points={trafficDaily.map((row) => ({ x: row.date.slice(5), y: row.views, label: row.date }))}
                  color="var(--series-1)"
                  height={220}
                  overlay={{
                    label: t("Unique visitors", "独立访客"),
                    color: "var(--series-3)",
                    points: trafficDaily.map((row) => ({
                      x: row.date.slice(5),
                      y: row.views_uniques,
                      label: row.date,
                    })),
                  }}
                />
                <DataTable
                  columns={[t("Date", "日期"), t("Views", "访问次数"), t("Unique", "独立访客")]}
                  rows={trafficDaily
                    .slice()
                    .reverse()
                    .slice(0, 120)
                    .map((row) => [row.date, fmt(row.views), fmt(row.views_uniques)])}
                />
              </Card>

              <Card
                className="span-6"
                title={t("Daily clones", "每日克隆趋势")}
                source="github"
                info={t(
                  "Daily git clone count and unique cloners archived over time.",
                  "永久归档的每日 git clone 次数与独立克隆者数。",
                )}
              >
                <div className="legend">
                  <span className="item">
                    <span className="swatch" style={{ background: "var(--series-2)" }} />
                    {t("Clones", "克隆次数")}
                  </span>
                  <span className="item">
                    <span className="swatch" style={{ background: "var(--src-github)" }} />
                    {t("Unique cloners", "独立克隆者")}
                  </span>
                </div>
                <AreaChart
                  label={t("Clones", "克隆次数")}
                  points={trafficDaily.map((row) => ({ x: row.date.slice(5), y: row.clones, label: row.date }))}
                  color="var(--series-2)"
                  height={220}
                  overlay={{
                    label: t("Unique cloners", "独立克隆者"),
                    color: "var(--src-github)",
                    points: trafficDaily.map((row) => ({
                      x: row.date.slice(5),
                      y: row.clones_uniques,
                      label: row.date,
                    })),
                  }}
                />
                <DataTable
                  columns={[t("Date", "日期"), t("Clones", "克隆次数"), t("Unique", "独立克隆者")]}
                  rows={trafficDaily
                    .slice()
                    .reverse()
                    .slice(0, 120)
                    .map((row) => [row.date, fmt(row.clones), fmt(row.clones_uniques)])}
                />
              </Card>
            </div>
          )}

          {(referrers.length > 0 || paths.length > 0) && (
            <div className="w-grid">
              <Card
                className="span-6"
                title={t("Top referrers", "来源排行")}
                source="github"
                info={t("Top referring sites over the last 14 days.", "近 14 天引流最多的外部来源站点。")}
              >
                {referrers.length > 0 ? (
                  <DataTable
                    open
                    columns={[t("Referrer", "来源"), t("Views", "访问"), t("Unique", "独立访客")]}
                    rows={referrers.map((item) => [item.referrer, fmt(item.count), fmt(item.uniques)])}
                  />
                ) : (
                  <p className="empty">{t("No referrers recorded in the last 14 days.", "近 14 天暂无来源数据。")}</p>
                )}
              </Card>

              <Card
                className="span-6"
                title={t("Popular paths", "热门路径")}
                source="github"
                info={t("Most visited repository pages over the last 14 days.", "近 14 天访问量最高的仓库页面路径。")}
              >
                {paths.length > 0 ? (
                  <div className="scroll-x">
                    <table className="data">
                      <thead>
                        <tr>
                          <th>{t("Path", "路径")}</th>
                          <th style={{ textAlign: "left" }}>{t("Title", "页面标题")}</th>
                          <th>{t("Views", "访问")}</th>
                          <th>{t("Unique", "独立访客")}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {paths.map((item) => (
                          <tr key={item.path}>
                            <td style={{ overflowWrap: "anywhere", fontFamily: "var(--mono)", fontSize: 12 }}>
                              {item.path}
                            </td>
                            <td style={{ textAlign: "left", fontFamily: "inherit", overflowWrap: "anywhere", color: "var(--ink-2)" }}>
                              {item.title || "—"}
                            </td>
                            <td>{fmt(item.count)}</td>
                            <td>{fmt(item.uniques)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="empty">{t("No popular paths recorded in the last 14 days.", "近 14 天暂无热门路径数据。")}</p>
                )}
              </Card>
            </div>
          )}
        </>
      ) : (
        !trafficRestricted && traffic?.status !== "error" && (
          <Card title={t("Traffic archive", "流量归档")} source="github">
            <p className="empty">
              {t(
                "Run the GitHub collector with a GITHUB_TOKEN that has repository Push/Administration permission to start archiving daily views, clones, referrers, and popular paths beyond GitHub’s 14-day window.",
                "配置具备仓库 Push / Administration 权限的 GITHUB_TOKEN 并运行 GitHub 采集器后，即可持续归档突破 14 天限制的访问量、克隆量、来源与热门路径数据。",
              )}
            </p>
          </Card>
        )
      )}
    </>
  );
}
