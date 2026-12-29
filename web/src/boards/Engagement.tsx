import { useState } from "react";
import { displayText, t } from "../i18n";
import { AreaChart, BarsH, BenchmarkRow, GranularityChart, regionLabel } from "../components/charts";
import { Card, DataTable, KpiRow, PlatformSubNav } from "../components/ui";
import { fmt, pct, useMetrics } from "../data";

export default function Engagement() {
  const d = useMetrics();
  const q = d.app.key ? `?app=${encodeURIComponent(d.app.key)}` : "";
  const [showEstimateDetail, setShowEstimateDetail] = useState(false);
  const e = d.engagement ?? {};
  const bench = (d.benchmarks ?? []).filter((b) => b.metric !== "转化率");
  const pick = (name: string) => (d.benchmarks ?? []).find((b) => b.metric === name)?.value ?? null;
  const crashes = Object.entries(d.crashes_by_version ?? {})
    .map(([name, value]) => ({ name, value }))
    .sort((a, b) => b.value - a.value);
  const est = e.real_mau_estimate;
  const sessions = d.sessions_daily ?? [];
  const churn = d.install_delete_daily ?? [];
  const territories = (e.by_territory ?? []).map((x) => ({ ...x, name: regionLabel(x.name) }));
  const baselineNote = [t("Manual baseline", "人工基线"), e.baseline_as_of].filter(Boolean).join(" · ");
  const estimate = est && (est.estimate_low > est.estimate_high
    ? t("No overlap", "区间无交集")
    : est.estimate_low === est.estimate_high
      ? fmt(est.estimate_low)
      : `${fmt(est.estimate_low)}–${fmt(est.estimate_high)}`);
  const optInNote = (
    <>
      {t(
        "Activity data covers devices that share analytics with Apple. Opt-in behavior may affect the sample.",
        "活跃数据仅覆盖同意向 Apple 分享分析数据的设备，结果可能存在抽样偏差。",
      )}
      {e.optin_rate_pct != null && t(` Opt-in rate · ${e.optin_rate_pct}%.`, ` 同意率 · ${e.optin_rate_pct}%。`)}
    </>
  );

  const hasSessions = sessions.length > 0;
  const hasChurn = churn.length > 0;
  const hasRetention = (d.retention ?? []).length > 0;
  const hasBench = bench.length > 0;

  return (
    <>
      <PlatformSubNav
        src="ios"
        label="App Store Connect · iOS"
        note={optInNote}
        items={[
          { to: `/engagement${q}`, label: t("Engagement", "活跃留存") },
          { to: `/cohort${q}`, label: t("Cohorts", "留存 Cohort") },
        ]}
      />

      <KpiRow
        tiles={[
          {
            label: t("Daily active devices", "日活跃设备 DAU"), value: e.dau_optin ?? null,
            note: e.dau_source === "api" ? t("90-day average · Analytics", "90 天日均 · Analytics 实测") : t("90-day average · manual baseline", "90 天日均 · 人工基线"),
          },
          {
            label: t("Monthly active devices", "月活跃设备 MAU"), value: e.mau_optin ?? null,
            note: [t("30-day baseline", "近 30 天人工基线"), e.mau_as_of].filter(Boolean).join(" · "),
          },
          {
            label: t("Estimated MAU", "月活推算"),
            value: estimate ?? null,
            note: t("Estimated active devices", "推算活跃设备数"),
            primary: true,
          },
          {
            label: t("DAU / MAU", "粘性 DAU/MAU"), value: e.stickiness_pct ?? null, unit: "%",
            note: t("Daily / monthly active devices", "日活跃设备数除以月活跃设备数"),
          },
          { label: t("Day 1 retention", "第 1 天留存"), value: pick("第 1 天留存"), unit: "%", note: baselineNote },
          { label: t("Day 7 retention", "第 7 天留存"), value: pick("第 7 天留存"), unit: "%", note: baselineNote },
          { label: t("Crash rate", "崩溃率"), value: pick("崩溃率"), unit: "%", note: baselineNote },
        ]}
      />

      {(hasSessions || hasChurn) && (
        <div className={hasSessions && hasChurn ? "grid2" : undefined}>
          {hasSessions && (
            <Card
              title={t("App sessions", "App 会话")}
              source="ios"
              info={t("Session counts from App Store Connect Analytics.", "来自 App Store Connect Analytics 的会话次数。")}
            >
              <GranularityChart
                daily={sessions.map((s) => ({ date: s.date, value: s.sessions }))}
                weekly={d.sessions_weekly ?? []}
                monthly={d.sessions_monthly ?? []}
                height={220}
                unit={t(" (sessions)", "（会话）")}
              />
            </Card>
          )}

          {hasChurn && (
            <Card
              title={t("Installs and deletions", "安装与卸载")}
              source="ios"
              info={t("Net change is installs minus deletions.", "净增等于安装次数减去删除次数。")}
            >
              <div className="legend">
                <span className="item">
                  <span className="swatch" style={{ background: "var(--series-1)" }} />
                  {t("Installs", "安装")}
                </span>
                <span className="item">
                  <span className="swatch" style={{ background: "var(--series-2)" }} />
                  {t("Deletions", "删除")}
                </span>
              </div>
              <AreaChart
                points={churn.map((c) => ({ x: c.date.slice(5), y: c.install, label: c.date }))}
                height={200}
                overlay={{
                  label: t("Deletions", "删除"),
                  points: churn.map((c) => ({ x: c.date.slice(5), y: c.delete, label: c.date })),
                }}
              />
              <DataTable
                columns={[t("Date", "日期"), t("Installs", "安装"), t("Deletions", "删除"), t("Net change", "净增")]}
                rows={churn
                  .slice()
                  .reverse()
                  .map((c) => [c.date, fmt(c.install), fmt(c.delete), fmt(c.install - c.delete)])}
              />
            </Card>
          )}
        </div>
      )}

      <div className="grid2">
        <Card title={t("Active devices by region", "活跃设备分布")} info={t("Daily average over 90 days.", "90 天日均，按地区。")}>
          <BarsH items={territories} suffix={t(" / day", " /天")} />
          <DataTable
            columns={[t("Region", "地区"), t("Daily active devices", "日均活跃设备")]}
            rows={territories.map((x) => [x.name, fmt(x.value)])}
          />
        </Card>

        <Card title={t("Crashes by version", "崩溃次数 — 按版本")} info={t("Opt-in sample over 90 days.", "近 90 天，opt-in 抽样。")}>
          <BarsH items={crashes} color="var(--series-2)" suffix={t("", " 次")} />
        </Card>
      </div>

      {(hasRetention || hasBench) && (
        <div className={hasRetention && hasBench ? "grid2" : undefined}>
          {hasRetention && (
            <Card
              title={t("Retention over time", "留存曲线")}
              info={t("Average retention across daily cohorts. Small cohorts can produce large swings.", "各下载日群组的平均留存率，样本较小时波动可能较大。")}
            >
              <AreaChart
                points={(d.retention ?? []).map((r) => ({
                  x: `D${r.day}`,
                  y: r.value,
                  label: t(`Day ${r.day}`, `第 ${r.day} 天`),
                }))}
                yFmt={(v) => `${v}%`}
                height={200}
              />
              <DataTable
                columns={[t("Day", "天"), t("Retention", "留存率")]}
                rows={(d.retention ?? []).map((r) => [`D${r.day}`, `${r.value}%`])}
              />
            </Card>
          )}

          {hasBench && (
            <Card
              title={t("Retention and stability benchmarks", "留存与稳定性的同类对比")}
              info={t("Peer group from the app’s App Store baseline.", "对等组以当前应用的 App Store 基线为准。")}
            >
              <div className="bench">
                {bench.map((b) => (
                  <BenchmarkRow
                    key={b.metric}
                    metric={displayText(b.metric)}
                    value={b.value}
                    p25={b.p25}
                    p50={b.p50}
                    p75={b.p75}
                    lowerIsBetter={b.lower_is_better}
                  />
                ))}
              </div>
              <DataTable
                columns={[t("Metric", "指标"), t("This app", "我们"), "P25", "P50", "P75"]}
                rows={bench.map((b) => [displayText(b.metric), `${b.value}%`, pct(b.p25), pct(b.p50), pct(b.p75)])}
              />
            </Card>
          )}
        </div>
      )}

      {est && (
        <Card
          title={t("Monthly active device estimate", "月活跃设备推算")}
          source="ios"
          info={t("The estimate uses release updates and opt-in coverage when available. Devices that skip updates can affect this estimate.", "根据可用的版本更新数据和分析数据同意率推算月活跃设备数。设备跳过更新会影响估算结果。")}
          action={
            <button
              type="button"
              className="btn"
              aria-expanded={showEstimateDetail}
              onClick={() => setShowEstimateDetail((v) => !v)}
            >
              {showEstimateDetail ? t("Hide breakdown", "收起推算明细") : t("Calculation breakdown", "查看推算明细")}
            </button>
          }
        >
          <p className="hint" style={{ marginBottom: showEstimateDetail ? 12 : 0 }}>
            {t("Estimated range:", "估算区间：")} <b>{estimate}</b>
            {est.installed_base_wave != null && <> · {t("Release updates", "更新波峰法")} ≈ <b>{fmt(est.installed_base_wave)}</b></>}
            {est.optin_scaled_low != null && est.optin_scaled_high != null && (
              <> · {t("Opt-in scaling", "opt-in 折算法")} ≈ <b>{fmt(est.optin_scaled_low)}–{fmt(est.optin_scaled_high)}</b></>
            )}
          </p>
          {showEstimateDetail && (
            <div className="hbars">
              <div className="hbar plat-row plat-head">
                <span>{t("Method", "方法")}</span>
                <span>{t("Calculation", "计算")}</span>
                <span>{t("Result", "结果")}</span>
                <span>{t("Details", "说明")}</span>
              </div>
              {est.installed_base_wave != null && (
                <div className="hbar plat-row">
                  <span className="hb-name">{t("Release updates", "更新波峰法")}</span>
                  <span className="plat-cell">
                    {t(`${fmt(est.updates_30d)} updates ÷ ${est.releases_30d} release days`, `近 30 天更新 ${fmt(est.updates_30d)} 次 ÷ ${est.releases_30d} 个发版日`)}
                  </span>
                  <span className="plat-cell">≈ {fmt(est.installed_base_wave)}{t(" devices", " 台")}</span>
                  <span className="plat-note">
                    {t("Updates per release day approximate the installed base over 30 days.", "按近 30 天每个发版日的平均更新量估算在装设备数。")}
                  </span>
                </div>
              )}
              {est.optin_scaled_low != null && est.optin_scaled_high != null && (
                <div className="hbar plat-row">
                  <span className="hb-name">{t("Opt-in scaling", "opt-in 折算法")}</span>
                  <span className="plat-cell">
                    {fmt(e.mau_optin)} ÷ {e.optin_rate_pct ? `${e.optin_rate_pct}% ± 3 ${t("pp", "个百分点")}` : "20–30%"}
                  </span>
                  <span className="plat-cell">
                    ≈ {fmt(est.optin_scaled_low)}–{fmt(est.optin_scaled_high)}
                  </span>
                  <span className="plat-note">
                    {e.optin_rate_pct
                      ? t("Based on the App Opt In report.", "采用 App Opt In 报告的同意率。")
                      : t("Uses an assumed range when coverage is unknown.", "同意率未知时使用假设区间。")}
                  </span>
                </div>
              )}
              <div className="hbar plat-row">
                <span className="hb-name">{t("Estimate", "估算结果")}</span>
                <span className="plat-cell" />
                <span className="plat-cell">
                  <b>{estimate}</b>
                </span>
                <span className="plat-note">
                  {t("Devices that skip updates can affect this estimate.", "设备跳过更新会影响估算结果。")}
                </span>
              </div>
            </div>
          )}
        </Card>
      )}
    </>
  );
}
