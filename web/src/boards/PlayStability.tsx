import { AreaChart, BarsH } from "../components/charts";
import { Card, DataTable, KpiRow, PlatformSubNav } from "../components/ui";
import { fmt, useMetrics } from "../data";
import { t } from "../i18n";

export default function PlayStability() {
  const d = useMetrics();
  const q = d.app.key ? `?app=${encodeURIComponent(d.app.key)}` : "";
  const rows = d.play_crashes_daily ?? [];
  const dimsRaw = d.play_crash_dimensions ?? {};
  const byDevice = dimsRaw.device ?? [];
  const byVersion = dimsRaw.app_version ?? [];
  const byOs = dimsRaw.os_version ?? [];

  const totalCrashes = rows.reduce((s, x) => s + x.crashes, 0);
  const totalAnrs = rows.reduce((s, x) => s + x.anrs, 0);
  const last90 = rows.slice(-90);
  const crash90 = last90.reduce((s, x) => s + x.crashes, 0);
  const daysSince = (() => {
    const idx = rows.map((x) => x.crashes > 0).lastIndexOf(true);
    return idx < 0 ? null : rows.length - 1 - idx;
  })();

  const peak = rows.reduce<(typeof rows)[number] | null>(
    (best, x) => (x.rate_pct !== null && (best?.rate_pct == null || x.rate_pct > best.rate_pct) ? x : best),
    null,
  );
  const missingRate = rows.filter((x) => x.crashes > 0 && x.rate_pct === null).length;

  const topDevice = byDevice[0];
  const deviceShare = totalCrashes && topDevice ? (topDevice.value / totalCrashes) * 100 : null;
  const hasVersions = byVersion.length > 0;

  return (
    <>
      <PlatformSubNav
        src="play"
        label={t("Google Play · Crash reports", "Google Play · 稳定性")}
        note={t(`${rows.length} days of crash history from Google Cloud Storage.`, `来自 Google Cloud Storage crashes 批量报告，共 ${rows.length} 天历史数据。`)}
        items={[
          { to: `/play-stability${q}`, label: t("Stability", "稳定性") },
          { to: `/play-ratings${q}`, label: t("Ratings", "评分") },
        ]}
      />

      <KpiRow
        tiles={[
          {
            label: t("Crashes · 90 days", "近 90 天崩溃"),
            platform: "Android",
            value: last90.length ? crash90 : null,
            primary: true,
            spark: last90.map((x) => x.crashes),
            note: t(`${fmt(totalCrashes)} crashes in all reports`, `历史累计 ${fmt(totalCrashes)} 次`),
          },
          {
            label: t("Since last crash", "距上次崩溃"),
            platform: "Android",
            value: daysSince,
            unit: t(" days", " 天"),
            note: t("Consecutive crash-free days", "无崩溃记录的连续天数"),
          },
          {
            label: t("Peak crash rate", "历史峰值率"),
            platform: "Android",
            value: peak?.rate_pct ?? null,
            unit: "%",
            note: peak?.date ?? "—",
          },
          {
            label: "ANR",
            platform: "Android",
            value: rows.length ? totalAnrs : null,
            note: t("App not responding events", "应用无响应次数"),
          },
        ]}
      />

      <div className="grid2">
        <Card
          title={t("Crashes per active device", "崩溃率走势")}
          source="play"
          info={t(
            "Daily crashes divided by active devices. Google Play uses a different denominator for its user-perceived crash rate.",
            "按每日崩溃次数除以活跃设备数计算，与 Google Play 用户感知崩溃率的统计口径不同。",
          )}
        >
          <AreaChart
            points={rows
              .filter((x) => x.rate_pct !== null)
              .map((x) => ({ x: x.date.slice(5), y: x.rate_pct ?? 0, label: x.date }))}
            color="var(--critical)"
            height={220}
            yFmt={(n) => `${n.toFixed(2)}%`}
          />
          {missingRate > 0 && (
            <p className="foot-note">
              {t(
                `Days with crashes but no active device count: ${missingRate}. These crashes appear in the totals only.`,
                `有 ${missingRate} 天记录了崩溃但缺少活跃设备数，这些崩溃仅计入次数统计。`,
              )}
            </p>
          )}
        </Card>

        <Card
          title={t("Daily crashes", "每日崩溃次数")}
          source="play"
          info={t("Days without a crash report are shown as zero.", "缺少崩溃记录的日期按零显示。")}
        >
          <AreaChart
            points={rows.map((x) => ({ x: x.date.slice(5), y: x.crashes, label: x.date }))}
            color="var(--series-2)"
            height={220}
          />
        </Card>
      </div>

      {(topDevice || hasVersions) && (
        <div className={topDevice && hasVersions ? "w-grid" : undefined}>
          {topDevice && (
            <Card
              className={hasVersions ? "span-7" : undefined}
              title={t("Crash breakdown", "崩溃归因")}
              source="play"
              hint={deviceShare !== null && (
                <>
                  <code>{topDevice.name}</code> · {fmt(topDevice.value)} / {fmt(totalCrashes)} {t("crashes", "次崩溃")} ({deviceShare.toFixed(1)}%)
                </>
              )}
            >
              <div className="grid2">
                <div>
                  <h4 className="sub">{t("By device", "按机型")}</h4>
                  <BarsH items={byDevice.slice(0, 8)} color="var(--critical)" suffix={t("", " 次")} />
                </div>
                <div>
                  <h4 className="sub">{t("By OS version", "按系统版本")}</h4>
                  <BarsH items={byOs.slice(0, 8)} color="var(--critical)" suffix={t("", " 次")} />
                </div>
              </div>
            </Card>
          )}

          {hasVersions && (
            <Card
              className={topDevice ? "span-5" : undefined}
              title={t("Crashes by app version", "按 App 版本")}
              source="play"
              info={t("Crashes grouped by Android version code.", "按 Android 应用版本号分组统计崩溃次数。")}
            >
              <DataTable
                open
                columns={["versionCode", t("Crashes", "崩溃次数"), t("Share", "占比")]}
                rows={byVersion.map((v) => [
                  v.name,
                  fmt(v.value),
                  `${totalCrashes ? ((v.value / totalCrashes) * 100).toFixed(1) : 0}%`,
                ])}
              />
            </Card>
          )}
        </div>
      )}
    </>
  );
}
