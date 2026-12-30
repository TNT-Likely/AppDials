import { AreaChart, BarsH } from "../components/charts";
import { Card, DataTable, KpiRow, PlatformSubNav, SectionHeading } from "../components/ui";
import { fmt, useMetrics } from "../data";
import { t } from "../i18n";
import type { PlayVitalsDay } from "../types";

type VitalsMetricKey =
  | "crash_rate_pct"
  | "user_perceived_crash_rate_pct"
  | "anr_rate_pct"
  | "slow_start_pct"
  | "slow_rendering_pct"
  | "excessive_wakeup_pct"
  | "stuck_wakelock_pct"
  | "lmk_rate_pct";

/** Official Google Play bad-behavior thresholds (exceeding these can reduce store visibility). */
const PLAY_VITALS_THRESHOLDS = {
  crash: 1.09,
  anr: 0.47,
  excessiveWakeup: 10.0,
  stuckWakelock: 0.1,
} as const;

function latestVital(rows: PlayVitalsDay[], field: VitalsMetricKey): { value: number; date: string } | null {
  for (let i = rows.length - 1; i >= 0; i--) {
    const val = rows[i][field];
    if (val !== null && val !== undefined) return { value: val, date: rows[i].date };
  }
  return null;
}

function latestCrashVital(rows: PlayVitalsDay[]): { value: number; date: string; isUserPerceived: boolean } | null {
  for (let i = rows.length - 1; i >= 0; i--) {
    const userPerceived = rows[i].user_perceived_crash_rate_pct;
    if (userPerceived !== null && userPerceived !== undefined) {
      return { value: userPerceived, date: rows[i].date, isUserPerceived: true };
    }
    const rawCrash = rows[i].crash_rate_pct;
    if (rawCrash !== null && rawCrash !== undefined) {
      return { value: rawCrash, date: rows[i].date, isUserPerceived: false };
    }
  }
  return null;
}

function formatDateSpan(start: string | null, end: string | null): string {
  if (start && end) return start === end ? start : `${start} – ${end}`;
  return start || end || "—";
}

function formatVersionSpan(first: string | null, last: string | null): string {
  if (first && last) return first === last ? first : `${first}–${last}`;
  return first || last || "—";
}

export default function PlayStability() {
  const d = useMetrics();
  const q = d.app.key ? `?app=${encodeURIComponent(d.app.key)}` : "";
  const rows = d.play_crashes_daily ?? [];
  const vitals = d.play_vitals_daily ?? [];
  const anomalies = d.play_vitals_anomalies ?? [];
  const issues = d.play_error_issues ?? [];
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

  const latestCrashRate = latestCrashVital(vitals);
  const latestAnrRate = latestVital(vitals, "anr_rate_pct");
  const latestSlowStart = latestVital(vitals, "slow_start_pct");
  const latestSlowRender = latestVital(vitals, "slow_rendering_pct");
  const latestExcessiveWakeup = latestVital(vitals, "excessive_wakeup_pct");
  const latestStuckWakelock = latestVital(vitals, "stuck_wakelock_pct");
  const latestLmkRate = latestVital(vitals, "lmk_rate_pct");
  const fmtPct = (v: number | null | undefined) => (v == null ? "—" : `${v.toFixed(2)}%`);

  const crashBreached = latestCrashRate != null && latestCrashRate.value > PLAY_VITALS_THRESHOLDS.crash;
  const anrBreached = latestAnrRate != null && latestAnrRate.value > PLAY_VITALS_THRESHOLDS.anr;
  const wakeupBreached =
    latestExcessiveWakeup != null && latestExcessiveWakeup.value > PLAY_VITALS_THRESHOLDS.excessiveWakeup;
  const wakelockBreached =
    latestStuckWakelock != null && latestStuckWakelock.value > PLAY_VITALS_THRESHOLDS.stuckWakelock;

  const thresholdBreaches: { label: string; value: number; threshold: number; date: string }[] = [];
  if (crashBreached && latestCrashRate) {
    thresholdBreaches.push({
      label: latestCrashRate.isUserPerceived
        ? t("User-perceived crash rate", "用户感知崩溃率")
        : t("Crash rate", "崩溃率"),
      value: latestCrashRate.value,
      threshold: PLAY_VITALS_THRESHOLDS.crash,
      date: latestCrashRate.date,
    });
  }
  if (anrBreached && latestAnrRate) {
    thresholdBreaches.push({
      label: t("ANR rate", "ANR 率"),
      value: latestAnrRate.value,
      threshold: PLAY_VITALS_THRESHOLDS.anr,
      date: latestAnrRate.date,
    });
  }
  if (wakeupBreached && latestExcessiveWakeup) {
    thresholdBreaches.push({
      label: t("Excessive wakeups", "异常唤醒率"),
      value: latestExcessiveWakeup.value,
      threshold: PLAY_VITALS_THRESHOLDS.excessiveWakeup,
      date: latestExcessiveWakeup.date,
    });
  }
  if (wakelockBreached && latestStuckWakelock) {
    thresholdBreaches.push({
      label: t("Stuck background wakelocks", "后台锁滞留率"),
      value: latestStuckWakelock.value,
      threshold: PLAY_VITALS_THRESHOLDS.stuckWakelock,
      date: latestStuckWakelock.date,
    });
  }

  const hasExcessiveWakeup = vitals.some((row) => row.excessive_wakeup_pct != null);
  const hasStuckWakelock = vitals.some((row) => row.stuck_wakelock_pct != null);
  const hasLmkRate = vitals.some((row) => row.lmk_rate_pct != null);
  const hasBatteryMemoryVitals = hasExcessiveWakeup || hasStuckWakelock || hasLmkRate;
  const batteryMemoryChartCount =
    (hasExcessiveWakeup ? 1 : 0) + (hasStuckWakelock ? 1 : 0) + (hasLmkRate ? 1 : 0);

  return (
    <>
      <PlatformSubNav
        src="play"
        label={t("Google Play · Stability", "Google Play · 稳定性")}
        note={vitals.length > 0
          ? t(
              `${rows.length} days from GCS crash reports and ${vitals.length} days from Android Vitals API.`,
              `来自 GCS crashes 批量报告（${rows.length} 天）与 Android Vitals 官方接口（${vitals.length} 天）。`,
            )
          : t(
              `${rows.length} days of crash history from Google Cloud Storage.`,
              `来自 Google Cloud Storage crashes 批量报告，共 ${rows.length} 天历史数据。`,
            )}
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

      <SectionHeading
        src="play"
        title={t("Android Vitals", "Android Vitals（官方接口）")}
        note={vitals.length > 0
          ? t(`${vitals.length} days · Play Developer Reporting API`, `共 ${vitals.length} 天 · Play Developer Reporting API`)
          : t("Play Developer Reporting API", "Play Developer Reporting API")}
      />

      {thresholdBreaches.length > 0 && (
        <div className="alerts" style={{ marginBottom: "var(--gap)" }}>
          <div className="alert critical">
            <span className="ico">⚠️</span>
            <span className="txt">
              <b>{t("Above Play threshold — may affect store visibility", "超过 Play 降权红线")}</b>
              {" · "}
              {thresholdBreaches
                .map((item) =>
                  t(
                    `${item.label} ${item.value.toFixed(2)}% (Threshold <= ${item.threshold.toFixed(2)}%, ${item.date})`,
                    `${item.label} ${item.value.toFixed(2)}%（红线 ≤ ${item.threshold.toFixed(2)}%，${item.date}）`,
                  ),
                )
                .join(" · ")}
            </span>
          </div>
        </div>
      )}

      {vitals.length > 0 ? (
        <>
          <KpiRow
            dense
            tiles={[
              {
                label: latestCrashRate?.isUserPerceived
                  ? t("User-perceived crash rate", "用户感知崩溃率")
                  : t("Crash rate", "崩溃率"),
                platform: "Android",
                value: latestCrashRate?.value ?? null,
                unit: "%",
                note: latestCrashRate
                  ? crashBreached
                    ? t(
                        `${latestCrashRate.date} · Above <= ${PLAY_VITALS_THRESHOLDS.crash.toFixed(2)}%`,
                        `${latestCrashRate.date} · 超过 ≤ ${PLAY_VITALS_THRESHOLDS.crash.toFixed(2)}% 红线`,
                      )
                    : t(
                        `${latestCrashRate.date} · Threshold <= ${PLAY_VITALS_THRESHOLDS.crash.toFixed(2)}%`,
                        `${latestCrashRate.date} · 红线 ≤ ${PLAY_VITALS_THRESHOLDS.crash.toFixed(2)}%`,
                      )
                  : undefined,
              },
              {
                label: t("ANR rate", "ANR 率"),
                platform: "Android",
                value: latestAnrRate?.value ?? null,
                unit: "%",
                note: latestAnrRate
                  ? anrBreached
                    ? t(
                        `${latestAnrRate.date} · Above <= ${PLAY_VITALS_THRESHOLDS.anr.toFixed(2)}%`,
                        `${latestAnrRate.date} · 超过 ≤ ${PLAY_VITALS_THRESHOLDS.anr.toFixed(2)}% 红线`,
                      )
                    : t(
                        `${latestAnrRate.date} · Threshold <= ${PLAY_VITALS_THRESHOLDS.anr.toFixed(2)}%`,
                        `${latestAnrRate.date} · 红线 ≤ ${PLAY_VITALS_THRESHOLDS.anr.toFixed(2)}%`,
                      )
                  : undefined,
              },
              {
                label: t("Slow cold start", "冷启动慢"),
                platform: "Android",
                value: latestSlowStart?.value ?? null,
                unit: "%",
                note: latestSlowStart?.date,
              },
              {
                label: t("Slow rendering", "慢渲染"),
                platform: "Android",
                value: latestSlowRender?.value ?? null,
                unit: "%",
                note: latestSlowRender?.date,
              },
            ]}
          />

          <div className="w-grid">
            <Card
              className="span-6"
              title={t("Crash & ANR rate", "崩溃率与 ANR 率")}
              source="play"
              action={
                crashBreached || anrBreached ? (
                  <span
                    className="src-chip"
                    style={{
                      color: "var(--critical)",
                      borderColor: "color-mix(in oklab, var(--critical) 40%, transparent)",
                      background: "color-mix(in oklab, var(--critical) 10%, transparent)",
                    }}
                  >
                    {t("Above Play threshold", "超过 Play 降权红线")}
                  </span>
                ) : latestCrashRate || latestAnrRate ? (
                  <span className="src-chip play">{t("Within Play thresholds", "符合 Play 红线")}</span>
                ) : undefined
              }
              info={t(
                "Official daily crash and ANR rates from the Play Developer Reporting API. Google Play bad-behavior thresholds: crash rate <= 1.09%, ANR rate <= 0.47%.",
                "来自 Play Developer Reporting API 的官方每日崩溃率与 ANR 率。Google Play 降权红线：崩溃率 ≤ 1.09%、ANR 率 ≤ 0.47%。",
              )}
            >
              <div className="legend">
                <span className="item">
                  <span className="swatch" style={{ background: "var(--critical)" }} />
                  {t("Crash rate", "崩溃率")}
                </span>
                <span className="item">
                  <span className="swatch" style={{ background: "var(--warning)" }} />
                  {t("ANR rate", "ANR 率")}
                </span>
              </div>
              <AreaChart
                label={t("Crash rate", "崩溃率")}
                points={vitals.map((row) => ({ x: row.date.slice(5), y: row.crash_rate_pct, label: row.date }))}
                color="var(--critical)"
                height={220}
                yFmt={(n) => `${n.toFixed(2)}%`}
                overlay={{
                  label: t("ANR rate", "ANR 率"),
                  color: "var(--warning)",
                  points: vitals.map((row) => ({ x: row.date.slice(5), y: row.anr_rate_pct, label: row.date })),
                }}
              />
              <DataTable
                columns={[t("Date", "日期"), t("Crash rate", "崩溃率"), t("ANR rate", "ANR 率"), t("Distinct users", "统计用户")]}
                rows={vitals
                  .slice()
                  .reverse()
                  .slice(0, 120)
                  .map((row) => [row.date, fmtPct(row.crash_rate_pct), fmtPct(row.anr_rate_pct), fmt(row.distinct_users)])}
              />
            </Card>

            <Card
              className="span-6"
              title={t("Slow start & slow rendering", "冷启动慢与慢渲染")}
              source="play"
              info={t(
                "Percentage of slow cold starts and slow-rendering sessions from Android Vitals.",
                "来自 Android Vitals 的冷启动慢与慢渲染会话占比。",
              )}
            >
              <div className="legend">
                <span className="item">
                  <span className="swatch" style={{ background: "var(--series-1)" }} />
                  {t("Slow cold start", "冷启动慢")}
                </span>
                <span className="item">
                  <span className="swatch" style={{ background: "var(--series-2)" }} />
                  {t("Slow rendering", "慢渲染")}
                </span>
              </div>
              <AreaChart
                label={t("Slow cold start", "冷启动慢")}
                points={vitals.map((row) => ({ x: row.date.slice(5), y: row.slow_start_pct, label: row.date }))}
                color="var(--series-1)"
                height={220}
                yFmt={(n) => `${n.toFixed(2)}%`}
                overlay={{
                  label: t("Slow rendering", "慢渲染"),
                  color: "var(--series-2)",
                  points: vitals.map((row) => ({ x: row.date.slice(5), y: row.slow_rendering_pct, label: row.date })),
                }}
              />
              <DataTable
                columns={[t("Date", "日期"), t("Slow cold start", "冷启动慢"), t("Slow rendering", "慢渲染")]}
                rows={vitals
                  .slice()
                  .reverse()
                  .slice(0, 120)
                  .map((row) => [row.date, fmtPct(row.slow_start_pct), fmtPct(row.slow_rendering_pct)])}
              />
            </Card>

            {hasBatteryMemoryVitals && (
              <Card
                className="span-12"
                title={t("Battery & memory vitals", "后台耗电与内存杀进程")}
                source="play"
                action={
                  wakeupBreached || wakelockBreached ? (
                    <span
                      className="src-chip"
                      style={{
                        color: "var(--critical)",
                        borderColor: "color-mix(in oklab, var(--critical) 40%, transparent)",
                        background: "color-mix(in oklab, var(--critical) 10%, transparent)",
                      }}
                    >
                      {t("Above Play threshold", "超过 Play 降权红线")}
                    </span>
                  ) : hasExcessiveWakeup || hasStuckWakelock ? (
                    <span className="src-chip play">{t("Within Play thresholds", "符合 Play 红线")}</span>
                  ) : undefined
                }
                info={t(
                  "Background battery and low-memory killer (LMK) metrics from Android Vitals. Google Play thresholds: excessive wakeups <= 10.0%, stuck background wakelocks <= 0.10%.",
                  "来自 Android Vitals 的后台耗电与内存杀进程（LMK）指标。Google Play 降权红线：异常唤醒率 ≤ 10.0%、后台锁滞留率 ≤ 0.10%。",
                )}
              >
                <KpiRow
                  dense
                  tiles={[
                    {
                      label: t("Excessive wakeups", "异常唤醒率"),
                      platform: "Android",
                      value: latestExcessiveWakeup?.value ?? null,
                      unit: "%",
                      note: latestExcessiveWakeup
                        ? wakeupBreached
                          ? t(
                              `${latestExcessiveWakeup.date} · Above <= ${PLAY_VITALS_THRESHOLDS.excessiveWakeup.toFixed(1)}%`,
                              `${latestExcessiveWakeup.date} · 超过 ≤ ${PLAY_VITALS_THRESHOLDS.excessiveWakeup.toFixed(1)}% 红线`,
                            )
                          : t(
                              `${latestExcessiveWakeup.date} · Threshold <= ${PLAY_VITALS_THRESHOLDS.excessiveWakeup.toFixed(1)}%`,
                              `${latestExcessiveWakeup.date} · 红线 ≤ ${PLAY_VITALS_THRESHOLDS.excessiveWakeup.toFixed(1)}%`,
                            )
                        : undefined,
                    },
                    {
                      label: t("Stuck background wakelocks", "后台锁滞留率"),
                      platform: "Android",
                      value: latestStuckWakelock?.value ?? null,
                      unit: "%",
                      note: latestStuckWakelock
                        ? wakelockBreached
                          ? t(
                              `${latestStuckWakelock.date} · Above <= ${PLAY_VITALS_THRESHOLDS.stuckWakelock.toFixed(2)}%`,
                              `${latestStuckWakelock.date} · 超过 ≤ ${PLAY_VITALS_THRESHOLDS.stuckWakelock.toFixed(2)}% 红线`,
                            )
                          : t(
                              `${latestStuckWakelock.date} · Threshold <= ${PLAY_VITALS_THRESHOLDS.stuckWakelock.toFixed(2)}%`,
                              `${latestStuckWakelock.date} · 红线 ≤ ${PLAY_VITALS_THRESHOLDS.stuckWakelock.toFixed(2)}%`,
                            )
                        : undefined,
                    },
                    {
                      label: t("Low-memory kills (LMK)", "内存杀进程（LMK）"),
                      platform: "Android",
                      value: latestLmkRate?.value ?? null,
                      unit: "%",
                      note: latestLmkRate?.date,
                    },
                  ]}
                />

                <div
                  className={
                    batteryMemoryChartCount >= 3 ? "grid3" : batteryMemoryChartCount === 2 ? "grid2" : undefined
                  }
                  style={{ marginBottom: 0 }}
                >
                  {hasExcessiveWakeup && (
                    <div>
                      <h4 className="sub">
                        {t("Excessive wakeups", "异常唤醒率")} (≤ {PLAY_VITALS_THRESHOLDS.excessiveWakeup.toFixed(1)}%)
                      </h4>
                      <AreaChart
                        label={t("Excessive wakeups", "异常唤醒率")}
                        points={vitals.map((row) => ({
                          x: row.date.slice(5),
                          y: row.excessive_wakeup_pct ?? null,
                          label: row.date,
                        }))}
                        color="var(--warning)"
                        height={200}
                        yFmt={(n) => `${n.toFixed(2)}%`}
                      />
                    </div>
                  )}

                  {hasStuckWakelock && (
                    <div>
                      <h4 className="sub">
                        {t("Stuck background wakelocks", "后台锁滞留率")} (≤ {PLAY_VITALS_THRESHOLDS.stuckWakelock.toFixed(2)}%)
                      </h4>
                      <AreaChart
                        label={t("Stuck background wakelocks", "后台锁滞留率")}
                        points={vitals.map((row) => ({
                          x: row.date.slice(5),
                          y: row.stuck_wakelock_pct ?? null,
                          label: row.date,
                        }))}
                        color="var(--critical)"
                        height={200}
                        yFmt={(n) => `${n.toFixed(2)}%`}
                      />
                    </div>
                  )}

                  {hasLmkRate && (
                    <div>
                      <h4 className="sub">{t("Low-memory killer (LMK) rate", "内存杀进程（LMK）率")}</h4>
                      <AreaChart
                        label={t("LMK rate", "LMK 率")}
                        points={vitals.map((row) => ({
                          x: row.date.slice(5),
                          y: row.lmk_rate_pct ?? null,
                          label: row.date,
                        }))}
                        color="var(--series-1)"
                        height={200}
                        yFmt={(n) => `${n.toFixed(2)}%`}
                      />
                    </div>
                  )}
                </div>

                <DataTable
                  columns={[
                    t("Date", "日期"),
                    t("Excessive wakeups", "异常唤醒率"),
                    t("Stuck wakelocks", "后台锁滞留率"),
                    t("LMK rate", "LMK 率"),
                  ]}
                  rows={vitals
                    .filter(
                      (row) =>
                        row.excessive_wakeup_pct != null ||
                        row.stuck_wakelock_pct != null ||
                        row.lmk_rate_pct != null,
                    )
                    .slice()
                    .reverse()
                    .slice(0, 120)
                    .map((row) => [
                      row.date,
                      fmtPct(row.excessive_wakeup_pct),
                      fmtPct(row.stuck_wakelock_pct),
                      fmtPct(row.lmk_rate_pct),
                    ])}
                />
              </Card>
            )}
          </div>
        </>
      ) : (
        <div className="alerts">
          <div className="alert info">
            <span className="ico">ℹ️</span>
            <span className="txt">
              <b>{t("Official Android Vitals not enabled yet", "尚未获取到官方 Android Vitals 数据")}</b>
              {" · "}
              {t(
                "Enable the Play Developer Reporting API on your Google Cloud project and service account to unlock official Android Vitals curves (Crash, ANR, Slow cold start, Slow rendering) and top error clusters.",
                "为服务账号启用 Google Cloud 的 Play Developer Reporting API 后，即可解锁官方 Android Vitals 曲线（崩溃率、ANR 率、冷启动慢、慢渲染）与高频错误聚类。",
              )}
            </span>
          </div>
        </div>
      )}

      {anomalies.length > 0 && (
        <Card
          title={t("Google-detected vitals anomalies", "Google 官方 Vitals 异常检测")}
          source="play"
          action={
            <span
              className="src-chip"
              style={{
                color: "var(--warning)",
                borderColor: "color-mix(in oklab, var(--warning) 40%, transparent)",
                background: "color-mix(in oklab, var(--warning) 10%, transparent)",
              }}
            >
              {t(`${anomalies.length} detected`, `检测到 ${anomalies.length} 条异常`)}
            </span>
          }
          info={t(
            "Official quality anomalies flagged automatically by the Google Play Developer Reporting API.",
            "由 Google Play Developer Reporting API 自动识别并告警的官方质量异常事件。",
          )}
        >
          <div className="alerts" style={{ marginBottom: 0 }}>
            {anomalies.map((anomaly, index) => {
              const dimEntries = Object.entries(anomaly.dimensions ?? {});
              return (
                <div className="alert" key={anomaly.name || `${anomaly.metric_set}-${anomaly.metric}-${index}`}>
                  <span className="ico">🚨</span>
                  <div className="txt" style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "6px 8px" }}>
                      {anomaly.metric_set && <span className="src-chip play">{anomaly.metric_set}</span>}
                      <b>{anomaly.metric || t("Vitals anomaly", "质量异常")}</b>
                      <span style={{ color: "var(--ink-3)", fontSize: 12, fontFamily: "var(--mono)" }}>
                        {formatDateSpan(anomaly.start_date, anomaly.end_date)}
                      </span>
                    </div>
                    {dimEntries.length > 0 && (
                      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 6 }}>
                        {dimEntries.map(([dimKey, dimVal]) => (
                          <span
                            key={`${dimKey}=${dimVal}`}
                            style={{
                              display: "inline-block",
                              fontSize: 11.5,
                              fontFamily: "var(--mono)",
                              color: "var(--ink-2)",
                              background: "var(--surface-sunk)",
                              border: "1px solid var(--rule)",
                              borderRadius: 5,
                              padding: "1px 7px",
                            }}
                          >
                            {dimKey}={dimVal}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </Card>
      )}

      {(issues.length > 0 || vitals.length > 0) && (
        <Card
          title={t("Top error clusters", "高频错误聚类")}
          source="play"
          info={t(
            "Grouped crash and ANR clusters reported by the Play Developer Reporting API.",
            "由 Play Developer Reporting API 聚合上报的高频崩溃与 ANR 错误聚类。",
          )}
        >
          {issues.length > 0 ? (
            <div className="scroll-x">
              <table className="data">
                <thead>
                  <tr>
                    <th>{t("Type", "类型")}</th>
                    <th style={{ textAlign: "left" }}>{t("Cause & Location", "原因与位置")}</th>
                    <th>{t("Affected users", "影响用户")}</th>
                    <th>{t("Reports", "报错次数")}</th>
                    <th>{t("Versions", "涉及版本")}</th>
                  </tr>
                </thead>
                <tbody>
                  {issues.map((issue) => (
                    <tr key={issue.id || `${issue.type}-${issue.cause}-${issue.location}`}>
                      <td style={{ whiteSpace: "nowrap" }}>
                        <span className="src-chip play">{issue.type || "—"}</span>
                      </td>
                      <td style={{ textAlign: "left", fontFamily: "inherit", overflowWrap: "anywhere" }}>
                        <div style={{ fontWeight: 560, color: "var(--ink)" }}>{issue.cause || "—"}</div>
                        {issue.location && (
                          <div style={{ fontSize: 11.5, color: "var(--ink-3)", fontFamily: "var(--mono)" }}>
                            {issue.location}
                          </div>
                        )}
                      </td>
                      <td>{fmt(issue.distinct_users)}</td>
                      <td>{fmt(issue.error_reports)}</td>
                      <td style={{ whiteSpace: "nowrap" }}>
                        {formatVersionSpan(issue.first_version, issue.last_version)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="empty">
              {t("No error clusters reported in this window.", "当前窗口内暂无高频错误聚类。")}
            </p>
          )}
        </Card>
      )}
    </>
  );
}
