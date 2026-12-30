import { AreaChart, BarsH } from "../components/charts";
import { Card, DataTable, KpiRow, PlatformSubNav } from "../components/ui";
import { fmt, useMetrics } from "../data";
import { displayText, t } from "../i18n";

const downloadLabels: Record<string, string> = {
  "Auto-update": t("Automatic updates", "自动更新"),
  "Manual update": t("Manual updates", "手动更新"),
  "First-time download": t("First-time downloads", "首次下载"),
  Redownload: t("Redownloads", "重新下载"),
};

/** Group platform versions by major version. */
function majorVersions(items: { name: string; value: number }[]) {
  const agg: Record<string, number> = {};
  for (const it of items) {
    const m = it.name.match(/^(\D*)\s*(\d+)/);
    const key = m ? `${m[1].trim() || "iOS"} ${m[2]}` : it.name;
    agg[key] = (agg[key] ?? 0) + it.value;
  }
  return Object.entries(agg)
    .map(([name, value]) => ({ name, value }))
    .sort((a, b) => b.value - a.value);
}

export default function Devices() {
  const d = useMetrics();
  const q = d.app.key ? `?app=${encodeURIComponent(d.app.key)}` : "";
  const dims = d.download_dimensions ?? {};
  const byType = d.download_type_daily ?? [];
  const perfAll = d.install_perf_daily ?? [];
  const installPerf = perfAll.slice(-120);
  const perfSuccess = perfAll.reduce((sum, row) => sum + row.success, 0);
  const perfFailure = perfAll.reduce((sum, row) => sum + row.failure, 0);
  const perfTotal = perfSuccess + perfFailure;
  const perfRate = perfTotal > 0 ? ((perfSuccess / perfTotal) * 100).toFixed(2) : null;
  const installChannels = (d.install_channels ?? []).map((row) => ({ ...row, name: displayText(row.name) }));
  const total = (arr?: { value: number }[]) => (arr ?? []).reduce((s, x) => s + x.value, 0);

  const devices = (dims.device ?? []).map((x) => ({ ...x, name: displayText(x.name) }));
  const platform = (dims.platform ?? []).map((x) => ({ ...x, name: displayText(x.name) }));
  const types = dims.download_type ?? [];
  const majors = majorVersions(platform.filter((x) => /\d/.test(x.name)));

  const devTotal = total(devices);
  const ipad = devices.find((x) => x.name === "iPad")?.value ?? 0;
  const typeTotal = total(types);
  const pick = (n: string) => types.find((x) => x.name === n)?.value ?? 0;

  // Accumulate downloads from the oldest known OS version upward.
  const majorTotal = total(majors);
  const oldest = [...majors].sort((a, b) => {
    const na = parseInt(a.name.match(/\d+/)?.[0] ?? "0", 10);
    const nb = parseInt(b.name.match(/\d+/)?.[0] ?? "0", 10);
    return na - nb;
  });
  let cum = 0;
  const cutoff = oldest.map((m) => {
    cum += m.value;
    return {
      name: m.name,
      value: m.value,
      share: majorTotal ? (m.value / majorTotal) * 100 : 0,
      dropIfRaised: majorTotal ? (cum / majorTotal) * 100 : 0,
    };
  });

  return (
    <>
      <PlatformSubNav
        src="ios"
        label="App Store Connect · iOS"
        note={t("Download counts from App Store Connect Analytics.", "来自 Analytics 下载报告，按下载次数统计。")}
        items={[
          { to: `/reputation${q}`, label: t("Ratings & reviews", "评分评论") },
          { to: `/devices${q}`, label: t("Devices", "设备版本") },
        ]}
      />

      <KpiRow
        tiles={[
          {
            label: t("iPad share", "iPad 占比"),
            platform: "iOS",
            value: devTotal ? Number(((ipad / devTotal) * 100).toFixed(1)) : null,
            unit: "%",
            note: t(`${fmt(ipad)} downloads`, `${fmt(ipad)} 次下载`),
          },
          {
            label: t("Auto-update share", "自动更新占比"),
            platform: "iOS",
            value: typeTotal ? Number(((pick("Auto-update") / typeTotal) * 100).toFixed(1)) : null,
            unit: "%",
            note: t("Share of all downloads", "占全部下载次数的比例"),
          },
          {
            label: t("First-time downloads", "首次下载"),
            platform: "iOS",
            value: pick("First-time download") || null,
          },
          {
            label: t("Redownloads", "重新下载"),
            platform: "iOS",
            value: pick("Redownload") || null,
          },
          { label: t("iOS versions", "iOS 版本种类"), platform: "iOS", value: platform.length || null },
        ]}
      />

      <div className="grid2">
        <Card title={t("Downloads by device", "各类设备下载量")} source="ios">
          <BarsH items={devices} suffix={t("", " 次")} />
        </Card>

        <Card
          title={t("Download type", "下载类型")}
          source="ios"
        >
          <BarsH
            items={types.map((x) => ({ ...x, name: downloadLabels[x.name] ?? displayText(x.name) }))}
            color="var(--series-3)"
            suffix={t("", " 次")}
          />
        </Card>
      </div>

      <div className="grid2">
        <Card
          title={t("Minimum OS version coverage", "最低系统版本覆盖情况")}
          source="ios"
          info={t(
            "Cumulative share includes all downloads on this version or earlier, among downloads with a known OS version.",
            "在系统版本已知的下载记录中，累计占比包含当前版本和更早版本的下载次数。",
          )}
        >
          <DataTable
            open
            columns={[t("Major version", "系统大版本"), t("Downloads", "下载次数"), t("Share", "占比"), t("Cumulative share", "累计占比")]}
            rows={cutoff.map((c) => [
              c.name,
              fmt(c.value),
              `${c.share.toFixed(1)}%`,
              `${c.dropIfRaised.toFixed(1)}%`,
            ])}
          />
        </Card>

        <Card
          title={t("OS versions", "系统版本明细")}
          source="ios"
          info={t("Includes minor releases.", "完整分布，含小版本。")}
        >
          <BarsH items={platform.slice(0, 15)} suffix={t("", " 次")} />
          <DataTable
            columns={[t("OS version", "系统版本"), t("Downloads", "下载次数")]}
            rows={platform.map((x) => [x.name, fmt(x.value)])}
          />
        </Card>
      </div>

      {byType.length > 0 && (
        <Card
          title={t("First-time downloads and automatic updates", "首次下载 vs 自动更新走势")}
          source="ios"
          info={t("Compare first-time downloads with automatic updates around releases.", "对比发版前后的首次下载和自动更新次数。")}
        >
          <div className="legend">
            <span className="item">
              <span className="swatch" style={{ background: "var(--series-1)" }} />
              {t("First-time downloads", "首次下载")}
            </span>
            <span className="item">
              <span className="swatch" style={{ background: "var(--series-2)" }} />
              {t("Automatic updates", "自动更新")}
            </span>
          </div>
          <AreaChart
            label={t("First-time downloads", "首次下载")}
            points={byType.slice(-120).map((x) => ({
              x: x.date.slice(5),
              y: Number(x["First-time download"] ?? 0),
              label: x.date,
            }))}
            height={220}
            overlay={{
              label: t("Automatic updates", "自动更新"),
              points: byType.slice(-120).map((x) => ({
                x: x.date.slice(5),
                y: Number(x["Auto-update"] ?? 0),
                label: x.date,
              })),
            }}
          />
        </Card>
      )}

      <div className="w-grid">
        <Card
          className="span-7"
          title={t("Install performance", "安装成功率与性能")}
          source="ios"
          hint={perfRate != null
            ? t(
                `Overall success rate: ${perfRate}% (${fmt(perfSuccess)} succeeded · ${fmt(perfFailure)} failed).`,
                `累计安装成功率：${perfRate}%（成功 ${fmt(perfSuccess)} 次 · 失败 ${fmt(perfFailure)} 次）。`,
              )
            : undefined}
          info={t(
            "Daily app installation successes vs failures from App Store Connect Analytics.",
            "来自 App Install Performance 报表的每日安装成功与失败次数。",
          )}
        >
          {installPerf.length > 0 && (
            <div className="legend">
              <span className="item">
                <span className="swatch" style={{ background: "var(--series-1)" }} />
                {t("Success", "安装成功")}
              </span>
              <span className="item">
                <span className="swatch" style={{ background: "var(--series-2)" }} />
                {t("Failure", "安装失败")}
              </span>
            </div>
          )}
          <AreaChart
            label={t("Success", "安装成功")}
            points={installPerf.map((row) => ({
              x: row.date.slice(5),
              y: row.success,
              label: row.date,
            }))}
            height={210}
            overlay={{
              label: t("Failure", "安装失败"),
              color: "var(--series-2)",
              points: installPerf.map((row) => ({
                x: row.date.slice(5),
                y: row.failure,
                label: row.date,
              })),
            }}
            emptyText={t("Waiting for App Install Performance reports.", "等待 App Install Performance 报表数据。")}
          />
          <DataTable
            columns={[t("Date", "日期"), t("Success", "成功"), t("Failure", "失败"), t("Success rate", "成功率")]}
            rows={installPerf
              .slice()
              .reverse()
              .map((row) => {
                const sum = row.success + row.failure;
                return [
                  row.date,
                  fmt(row.success),
                  fmt(row.failure),
                  sum > 0 ? `${((row.success / sum) * 100).toFixed(1)}%` : "—",
                ];
              })}
          />
        </Card>

        <Card
          className="span-5"
          title={t("Install channels", "安装渠道分布")}
          source="ios"
          info={t(
            "App Store, TestFlight, and other installation channels from Platform App Installs.",
            "来自 Platform App Installs 报表的安装渠道分布（含 App Store、TestFlight 等）。",
          )}
        >
          {installChannels.length > 0 ? (
            <>
              <BarsH items={installChannels} color="var(--series-3)" suffix={t("", " 次")} />
              <DataTable
                columns={[t("Channel", "安装渠道"), t("Installs", "安装次数")]}
                rows={installChannels.map((row) => [row.name, fmt(row.value)])}
              />
            </>
          ) : (
            <p className="empty">{t("Waiting for Platform App Installs reports.", "等待 Platform App Installs 报表数据。")}</p>
          )}
        </Card>
      </div>
    </>
  );
}
