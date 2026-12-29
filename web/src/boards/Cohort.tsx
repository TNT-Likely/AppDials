import { BarsH } from "../components/charts";
import { Card, DataTable, KpiRow, PlatformSubNav } from "../components/ui";
import { fmt, useMetrics } from "../data";
import { t } from "../i18n";

const ageLabels: Record<string, string> = {
  "当天": t("Same day", "当天"),
  "1-6 天": t("1–6 days", "1–6 天"),
  "7-13 天": t("7–13 days", "7–13 天"),
  "14-29 天": t("14–29 days", "14–29 天"),
  "30-35 天": t("30–35 days", "30–35 天"),
  "35 天前（含更早）": t("Earlier / unknown", "更早或未知"),
};
const ageKeys = Object.keys(ageLabels);

export default function Cohort() {
  const d = useMetrics();
  const q = d.app.key ? `?app=${encodeURIComponent(d.app.key)}` : "";
  const cohorts = (d.cohorts ?? []).filter((c) => c.download_date !== "unknown");
  const aging = d.active_aging ?? [];
  const latest = aging.at(-1);

  // Only cohorts with a day-zero count have a valid retention denominator.
  const built = cohorts.map((c) => {
    const cells: { day: number; value: number }[] = [];
    for (const p of c.days) {
      const n = Math.round(
        (new Date(p.date).getTime() - new Date(c.download_date).getTime()) / 86400000,
      );
      if (n >= 0) cells.push({ day: n, value: p.devices_sum });
    }
    const size = cells.find((x) => x.day === 0)?.value ?? 0;
    return {
      downloadDate: c.download_date,
      size,
      cells: cells.map((x) => ({ ...x, rate: size ? x.value / size : 0 })),
    };
  });
  const skipped = built.filter((r) => r.size === 0).length;
  const matrix = built
    .filter((r) => r.size > 0)
    .sort((a, b) => (a.downloadDate < b.downloadDate ? 1 : -1));

  const maxDay = Math.max(0, ...matrix.flatMap((r) => r.cells.map((c) => c.day)));
  const cols = Array.from({ length: Math.min(maxDay + 1, 15) }, (_, i) => i);

  const agingBars = latest
    ? ageKeys.filter((k) => latest[k] !== undefined).map((k) => ({
        name: ageLabels[k],
        value: Number(latest[k] ?? 0),
      }))
    : [];
  const agingTotal = agingBars.reduce((s, x) => s + x.value, 0);
  const undated = Number(latest?.["35 天前（含更早）"] ?? 0);

  return (
    <>
      <PlatformSubNav
        src="ios"
        label="App Store Connect · iOS"
        note={t(
          "App Sessions grouped by download date. Session history starts when reporting begins and covers roughly 35 days; devices without a date are grouped separately and excluded from daily retention.",
          "按下载日期分组的 App Sessions 数据。从创建会话报告之日起累积，下载日期可回溯约 35 天；缺少日期的设备单独分组，不参与按天留存计算。",
        )}
        items={[
          { to: `/engagement${q}`, label: t("Engagement", "活跃留存") },
          { to: `/cohort${q}`, label: t("Cohorts", "留存 Cohort") },
        ]}
      />

      <KpiRow
        tiles={[
          {
            label: t("Earlier / unknown", "更早或未知"),
            platform: "iOS",
            value: agingTotal ? Number(((undated / agingTotal) * 100).toFixed(1)) : null,
            unit: "%",
            primary: true,
            note: t(`${fmt(undated)} devices without a download date`, `${fmt(undated)} 台设备缺少下载日期`),
          },
          {
            label: t("Active devices", "当日活跃设备"),
            platform: "iOS",
            value: agingTotal || null,
            note: t("Sum across sources", "各来源求和"),
          },
          { label: t("Download dates", "可追踪的下载日"), platform: "iOS", value: cohorts.length || null },
          { label: t("Days on record", "已累积天数"), platform: "iOS", value: aging.length || null },
        ]}
      />

      <div className={agingBars.length > 0 ? "w-grid" : undefined}>
        {agingBars.length > 0 && (
          <Card
            className="span-4"
            title={t("Time since download", "距首次下载的时间")}
            source="ios"
            info={t(`Active devices on ${latest?.date}, grouped by time since download.`, `按下载时长分组统计 ${latest?.date} 的活跃设备。`)}
          >
            <BarsH items={agingBars} suffix={t(" devices", " 台")} />
            <DataTable
              columns={[t("Date", "日期"), ...Object.values(ageLabels)]}
              rows={aging
                .slice()
                .reverse()
                .map((a) => [a.date, ...ageKeys.map((k) => fmt(Number(a[k] ?? 0)))])}
            />
          </Card>
        )}

        <Card
          className={agingBars.length > 0 ? "span-8" : undefined}
          title={t("Cohort retention", "留存矩阵")}
          info={
            <>
              {t(
                "Each row tracks a download date. Hover over a day to see device counts. Devices can appear in multiple sources, so totals may include duplicates.",
                "行表示下载日，列表示下载后天数，悬停可查看设备数。同一设备可能出现在多个来源中，合计可能重复。",
              )}
              {skipped > 0 && t(
                ` Download dates excluded because day-zero data is missing: ${skipped}.`,
                ` 另有 ${skipped} 个下载日缺少 D0 数据，已排除。`,
              )}
            </>
          }
          source="ios"
        >
          {matrix.length === 0 ? (
            <p className="empty">{t("Waiting for day-zero sessions to calculate retention.", "等待下载当天的会话数据以计算留存率。")}</p>
          ) : (
            <div className="cohort-wrap">
              <table className="cohort">
                <thead>
                  <tr>
                    <th>{t("Download date", "下载日")}</th>
                    <th>{t("Size", "规模")}</th>
                    {cols.map((c) => (
                      <th key={c}>D{c}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {matrix.map((r) => (
                    <tr key={r.downloadDate}>
                      <td>{r.downloadDate}</td>
                      <td>{fmt(r.size)}</td>
                      {cols.map((c) => {
                        const cell = r.cells.find((x) => x.day === c);
                        if (!cell) return <td key={c} style={{ color: "var(--ink-3)" }}>—</td>;
                        return (
                          <td
                            key={c}
                            className="cell"
                            style={{
                              background: `color-mix(in oklab, var(--series-1) ${Math.round(
                                Math.min(cell.rate, 1) * 55,
                              )}%, transparent)`,
                            }}
                            title={`${fmt(cell.value)}${t(" devices", " 台")} · ${(cell.rate * 100).toFixed(0)}%`}
                          >
                            {(cell.rate * 100).toFixed(0)}%
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
    </>
  );
}
